"""Incremental pull: journal what the last run saw, download only what moved."""

import hashlib
import json
import os
from dataclasses import dataclass, field
from typing import Any

from .client import SECTIONS, Client, Device, DeviceError, Item
from .note import Audio, Note, Page, UnsupportedNote

ADDED, MODIFIED, REMOVED = "added", "modified", "removed"

JournalEntry = dict[str, Any]


@dataclass
class NoteEvent:
    change: str  # added, modified or removed
    note_id: str
    name: str
    app_type: str
    item: Item = field(default_factory=lambda: Item())  # /getChildFolderList entry
    note: Note | None = None  # absent on removal


@dataclass
class PageEvent:
    change: str
    note_id: str
    page_id: str
    order: int = -1
    page: Page | None = None  # absent on removal


@dataclass
class AudioEvent:
    change: str
    note_id: str
    name: str
    audio: Audio | None = None  # absent on removal


class Handler:
    """Override the events you want. An exception ends the run and keeps the journal."""

    def on_note(self, event: NoteEvent) -> None:
        pass

    def on_page(self, event: PageEvent) -> None:
        pass

    def on_audio(self, event: AudioEvent) -> None:
        pass


def _load(path: str) -> dict[str, JournalEntry]:
    try:
        with open(path) as f:
            body: dict[str, Any] = json.load(f)
    except FileNotFoundError:
        return {}
    return body.get("notes", {})


def _save(path: str, notes: dict[str, JournalEntry]) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"version": 1, "notes": notes}, f, indent=1, sort_keys=True)
    os.replace(tmp, path)


def _record(item: Item, note: Note) -> JournalEntry:
    return {
        "appType": item["appType"],
        "notePId": item.get("notePId", ""),
        "fileName": item["fileName"],
        "updateTime": item.get("updateTime", 0),
        "digest": note.digest,
        "pages": {
            p.id: {
                "order": p.order,
                "digest": p.digest,
                "thumb": hashlib.sha256(p.thumbnail).hexdigest() if p.thumbnail else "",
            }
            for p in note.pages
        },
        "audio": {a.name: a.digest for a in note.audio},
    }


def _skipped(item: Item) -> JournalEntry:
    """Journal entry for an item this reader cannot parse.

    Keeping updateTime stops the next run from downloading it again. Empty pages make
    the thumbnail poll trivially true, so the normal skip path applies.
    """
    return {
        "appType": item["appType"],
        "notePId": item.get("notePId", ""),
        "fileName": item["fileName"],
        "updateTime": item.get("updateTime", 0),
        "unsupported": True,
        "digest": "",
        "pages": {},
        "audio": {},
    }


def _thumbnails_match(client: Device, item: Item, prev: JournalEntry) -> bool:
    """True if every known page still serves the thumbnail bytes the journal recorded.

    One /preview per page costs 2-15 KB. A download costs the whole archive and leaves a
    permanent copy on device storage. This misses a new page, because page ids come only
    from an archive. DISCOVERY Q2 also leaves it open whether the device redraws a
    thumbnail on every edit, so the caller checks updateTime first.
    """
    pages: dict[str, JournalEntry] = prev["pages"]
    for page_id, page in pages.items():
        if not page.get("thumb"):
            continue
        try:
            blob = client.preview(item, page_id)
        except (DeviceError, OSError):
            return False
        if hashlib.sha256(blob).hexdigest() != page["thumb"]:
            return False
    return True


def _dispatch(
    handler: Handler, item: Item, note: Note, prev: JournalEntry | None
) -> None:
    note_id = note.id
    handler.on_note(
        NoteEvent(
            change=MODIFIED if prev else ADDED,
            note_id=note_id,
            name=note.name,
            app_type=item["appType"],
            item=item,
            note=note,
        )
    )

    old_pages: dict[str, JournalEntry] = prev["pages"] if prev else {}
    for page in note.pages:
        was = old_pages.get(page.id)
        if was is None:
            handler.on_page(PageEvent(ADDED, note_id, page.id, page.order, page))
        elif was["digest"] != page.digest or was["order"] != page.order:
            handler.on_page(PageEvent(MODIFIED, note_id, page.id, page.order, page))
    for page_id in set(old_pages) - {p.id for p in note.pages}:
        handler.on_page(PageEvent(REMOVED, note_id, page_id))

    old_audio: dict[str, str] = prev["audio"] if prev else {}
    for audio in note.audio:
        recorded = old_audio.get(audio.name)
        if recorded is None:
            handler.on_audio(AudioEvent(ADDED, note_id, audio.name, audio))
        elif recorded != audio.digest:
            handler.on_audio(AudioEvent(MODIFIED, note_id, audio.name, audio))
    for name in set(old_audio) - {a.name for a in note.audio}:
        handler.on_audio(AudioEvent(REMOVED, note_id, name))


def sync(
    handler: Handler,
    client: Device | None = None,
    journal: str = "viwoods-journal.json",
    sections: tuple[str, ...] = SECTIONS,
    check_thumbnails: bool = True,
) -> dict[str, JournalEntry]:
    """Walk the device and report every note, page and audio change since the last run.

    The journal is written even when the tablet drops mid-run, so the next run resumes
    instead of downloading everything again.
    """
    client = client or Client()
    notes = _load(journal)
    seen: set[str] = set()
    try:
        for app_type in sections:
            for item in client.walk(app_type):
                note_id: str = item["noteId"]
                seen.add(note_id)
                prev = notes.get(note_id)

                # updateTime is a lower bound. A page save does not always bump it,
                # so a match still has to survive the thumbnail poll.
                if (
                    prev
                    and prev["updateTime"] == item.get("updateTime", 0)
                    and (not check_thumbnails or _thumbnails_match(client, item, prev))
                ):
                    continue

                try:
                    note = Note(client.download_note(item))
                except UnsupportedNote:
                    notes[note_id] = _skipped(item)
                    continue

                if prev and prev["digest"] == note.digest:
                    notes[note_id]["updateTime"] = item.get("updateTime", 0)
                    continue

                _dispatch(handler, item, note, prev)
                notes[note_id] = _record(item, note)

        for note_id in set(notes) - seen:
            gone = notes.pop(note_id)
            handler.on_note(
                NoteEvent(REMOVED, note_id, gone["fileName"], gone["appType"])
            )
    finally:
        _save(journal, notes)
    return notes
