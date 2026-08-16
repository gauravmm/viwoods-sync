"""Self-check: python3 test_viwoods_sync.py. Reads samples/, no network."""

import http.client
import io
import os
import tempfile
import zipfile
from collections.abc import Iterator
from unittest.mock import patch

from viwoods_sync import (
    ADDED,
    MODIFIED,
    REMOVED,
    AudioEvent,
    Handler,
    Note,
    NoteEvent,
    PageEvent,
    sync,
)
from viwoods_sync.client import Client, DeviceError, Item

SAMPLES = os.path.join(os.path.dirname(__file__), "samples")


def sample(name: str) -> bytes:
    with open(os.path.join(SAMPLES, name), "rb") as f:
        return f.read()


def rewrite(data: bytes, suffix: str, new_bytes: bytes) -> bytes:
    """Copy a .note, replacing the first member whose name ends with suffix."""
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    hit = False
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            blob = src.read(info.filename)
            if not hit and info.filename.endswith(suffix):
                blob, hit = new_bytes, True
            dst.writestr(info.filename, blob)
    assert hit, suffix
    return out.getvalue()


class FakeDevice:
    """Stands in for Client. Serves a dict of noteId to (list item, .note bytes)."""

    def __init__(self, notes: dict[str, tuple[Item, bytes]]) -> None:
        self.notes = notes
        self.downloads = 0
        self.previews = 0

    def walk(self, app_type: str, folder_id: str = "") -> Iterator[Item]:
        for item, _ in self.notes.values():
            if item["appType"] == app_type:
                yield item

    def download_note(self, item: Item) -> bytes:
        self.downloads += 1
        return self.notes[item["noteId"]][1]

    def preview(self, item: Item, bitmap_id: str | None = None) -> bytes:
        self.previews += 1
        note = Note(self.notes[item["noteId"]][1])
        for page in note.pages:
            if page.id == bitmap_id:
                assert page.thumbnail is not None
                return page.thumbnail
        raise KeyError(bitmap_id)


def entry(
    note_id: str, data: bytes, update_time: int, app_type: str = "APP_PAPER"
) -> tuple[Item, bytes]:
    item: Item = {
        "noteId": note_id,
        "notePId": "NOTE_DEFAULT_DIR_ID_wisky_visitor_id",
        "appType": app_type,
        "fileName": Note(data).name,
        "updateTime": update_time,
        "showBitmapPath": "content://x/screenshot/" + note_id,
    }
    return item, data


class Recorder(Handler):
    def __init__(self) -> None:
        self.notes: list[tuple[str, str]] = []
        self.pages: list[tuple[str, str]] = []
        self.audio: list[tuple[str, str]] = []

    def on_note(self, event: NoteEvent) -> None:
        self.notes.append((event.change, event.name))

    def on_page(self, event: PageEvent) -> None:
        self.pages.append((event.change, event.page_id))

    def on_audio(self, event: AudioEvent) -> None:
        self.audio.append((event.change, event.name))


class FakeConn:
    """One canned answer, in place of http.client.HTTPConnection. Makes no network call."""

    def __init__(self, host: str, port: int | None = None, timeout: float = 0) -> None:
        self.status = 404

    def request(self, method: str, url: str) -> None:
        pass

    def getresponse(self) -> "FakeConn":
        return self

    def read(self) -> bytes:
        return b"not found"

    def close(self) -> None:
        pass


def test_device_error_status() -> None:
    """A 4xx is the deterministic failure a caller skips the item on, so both raise sites carry
    the status."""
    assert DeviceError("nothing knew a status").status is None

    with patch.object(http.client, "HTTPConnection", FakeConn):
        try:
            Client(retries=1).get("packageFile")
        except DeviceError as e:
            assert e.status == 404, e.status
        else:
            raise AssertionError("a non-200 response must raise")

    class Envelope(Client):
        """HTTP 200 over an error envelope, which is the second raise site."""

        def get(self, path: str, **params: str) -> bytes:
            return b'{"code": 400, "msg": "Missing param [folderId]"}'

    try:
        Envelope().api("packageFile")
    except DeviceError as e:
        assert e.status == 400, e.status
    else:
        raise AssertionError("an error envelope must raise")


def test_parsing() -> None:
    n = Note(sample("Paper 1.note"))
    assert n.name == "Paper 1" and len(n.pages) == 3 and not n.audio
    assert [p.order for p in n.pages] == [0, 1, 2]
    assert n.pages[0].ink and n.pages[0].thumbnail and n.pages[0].strokes
    assert n.digest == Note(sample("Paper 1.note")).digest

    blank = [p for p in Note(sample("Paper 2.note")).pages if not p.strokes]
    assert len(blank) == 1, "Paper 2 has one blank page"

    m = Note(sample("Mc Design review.note"))
    assert len(m.pages) == 1 and len(m.audio) == 2
    assert all(a.data and a.digest for a in m.audio)
    assert m.package_name == "com.wisky.meeting"


def test_sync() -> None:
    paper = sample("Paper 1.note")
    meeting = sample("Mc Design review.note")
    dev = FakeDevice(
        {
            "p1": entry("p1", paper, 1000),
            "m1": entry("m1", meeting, 1000, "APP_MEETING"),
        }
    )
    journal = os.path.join(tempfile.mkdtemp(), "journal.json")

    # First run: everything is new.
    r = Recorder()
    sync(r, dev, journal)
    assert sorted(r.notes) == [(ADDED, "Mc Design review"), (ADDED, "Paper 1")]
    assert len(r.pages) == 4 and all(c == ADDED for c, _ in r.pages)
    assert len(r.audio) == 2 and all(c == ADDED for c, _ in r.audio)

    # Second run with nothing moved: no download, no event.
    dev.downloads = 0
    r = Recorder()
    sync(r, dev, journal)
    assert (r.notes, r.pages, r.audio) == ([], [], [])
    assert dev.downloads == 0, "an unchanged note must not be downloaded again"
    assert dev.previews > 0, "the cheap tier must poll thumbnails"

    # A page edit that leaves updateTime alone. The thumbnail poll catches it.
    page_id = Note(paper).pages[0].id
    dev.notes["p1"] = entry(
        "p1", rewrite(paper, f"Thumbnail_{page_id}.png", b"edited"), 1000
    )
    r = Recorder()
    sync(r, dev, journal)
    assert r.notes == [(MODIFIED, "Paper 1")]
    assert r.pages == [(MODIFIED, page_id)], r.pages

    # An audio change on a note whose updateTime moved.
    audio_name = Note(meeting).audio[0].name
    dev.notes["m1"] = entry(
        "m1", rewrite(meeting, "audio/" + audio_name, b"newaudio"), 2000, "APP_MEETING"
    )
    r = Recorder()
    sync(r, dev, journal)
    assert r.notes == [(MODIFIED, "Mc Design review")]
    assert r.audio == [(MODIFIED, audio_name)], r.audio
    assert r.pages == [], "an audio edit must not report a page change"

    # A repackaging with a new updateTime but identical content is not a change.
    dev.notes["p1"] = entry("p1", dev.notes["p1"][1], 3000)
    r = Recorder()
    sync(r, dev, journal)
    assert (r.notes, r.pages, r.audio) == ([], [], [])

    # Deleted on the tablet.
    del dev.notes["p1"]
    r = Recorder()
    sync(r, dev, journal)
    assert r.notes == [(REMOVED, "Paper 1")]


if __name__ == "__main__":
    test_device_error_status()
    test_parsing()
    test_sync()
    print("ok")
