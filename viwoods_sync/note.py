"""Reader for the .note archive format. See spec/NOTEFILES.md."""

import hashlib
import io
import json
import zipfile
from collections.abc import Callable, Iterable
from typing import Any

INK = 1  # mainBmp_<id>.png            strokes in the alpha channel
RENDER = 2  # screenshotBmp_<pageId>.png  flattened page
AUDIO = 6  # audio/audio_<ms>.mp4
STROKES = 7  # path_<inkResourceId>.json
THUMBNAIL = 9  # Thumbnail_<pageId>.png

Record = dict[str, Any]

# The note metadata record. Excluded from the note digest: a background cloud sync
# rewrites its lastSyncTime and etag with no user edit.
NOTE_INFO = "_NoteFileInfo.json"


class UnsupportedNote(ValueError):
    """Not a .note archive. Memo sections and imported pdf/epub files reach here."""


def _digest(names: Iterable[str], read: Callable[[str], bytes | None]) -> str:
    """Content digest over the named members. Stable across repackagings, unlike zip mtimes."""
    h = hashlib.sha256()
    for name in sorted(names):
        blob = read(name)
        h.update(name.encode())
        h.update(b"\0" if blob is None else hashlib.sha256(blob).digest())
    return h.hexdigest()


class Page:
    def __init__(self, note: "Note", record: Record, resources: list[Record]) -> None:
        self.note: Note = note
        self.record: Record = record
        self.resources: list[Record] = resources
        self.id: str = record["id"]
        self.order: int = record["order"]

    def _file(self, resource_type: int) -> bytes | None:
        for r in self.resources:
            if r["resourceType"] == resource_type:
                return self.note.read(r["fileName"])
        return None

    @property
    def ink(self) -> bytes | None:
        """The authoritative strokes: 1920x2560 RGBA, RGB all zero. None on a blank page."""
        return self._file(INK)

    @property
    def render(self) -> bytes | None:
        return self._file(RENDER)

    @property
    def thumbnail(self) -> bytes | None:
        return self._file(THUMBNAIL)

    @property
    def strokes(self) -> list[list[int]]:
        """Decimated [x, y, seq] points. Too lossy to re-render from. See the spec."""
        blob = self._file(STROKES)
        return json.loads(blob) if blob else []

    @property
    def digest(self) -> str:
        return _digest([r["fileName"] for r in self.resources], self.note.read)

    def __repr__(self) -> str:
        return f"<Page {self.id[:8]} order={self.order}>"


class Audio:
    def __init__(self, note: "Note", record: Record) -> None:
        self.record: Record = record
        self.name: str = record["fileName"]
        self.nickname: str = record.get("nickname", "")
        self.data: bytes | None = note.read(self.name)

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.data).hexdigest() if self.data else ""

    def __repr__(self) -> str:
        return f"<Audio {self.name} {self.nickname!r}>"


class Note:
    def __init__(self, data: bytes) -> None:
        self.data: bytes = data
        try:
            self._zip: zipfile.ZipFile = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as e:
            raise UnsupportedNote(f"not an archive: {data[:8]!r}") from e
        self._names: set[str] = set(self._zip.namelist())
        self._by_basename: dict[str, str] = {
            n.rsplit("/", 1)[-1]: n for n in self._names
        }

        self.header: Record = self._meta("_HeaderInfo.json")
        self.info: Record = self._meta("_NoteFileInfo.json")
        resources: list[Record] = self._meta("_PageResource.json")
        records: list[Record] = self._meta("_PageListFileInfo.json")

        self.pages: list[Page] = [
            Page(self, r, [x for x in resources if x["pid"] == r["id"]])
            for r in sorted(records, key=lambda r: r["order"])
        ]
        page_ids = {p.id for p in self.pages}
        # Audio is note-scoped, so its pid is the note id, not a page id.
        self.audio: list[Audio] = [
            Audio(self, r)
            for r in resources
            if r["resourceType"] == AUDIO and r["pid"] not in page_ids
        ]

    @classmethod
    def open(cls, path: str) -> "Note":
        with open(path, "rb") as f:
            return cls(f.read())

    def _meta(self, suffix: str) -> Any:
        name = next((n for n in self._names if n.endswith(suffix)), None)
        if name is None:
            raise UnsupportedNote(f"no {suffix} in archive")
        return json.loads(self._zip.read(name))

    def read(self, name: str) -> bytes | None:
        """Bytes of an archive member, or None. A declared resource is often absent.

        PageResource declares an audio name bare, and the archive stores it under audio/,
        so fall back to the basename.
        """
        if name not in self._names:
            name = self._by_basename.get(name.rsplit("/", 1)[-1], name)
        return self._zip.read(name) if name in self._names else None

    @property
    def id(self) -> str:
        return self.info["id"]

    @property
    def name(self) -> str:
        return self.info["fileName"]

    @property
    def last_modified(self) -> int:
        return self.info["lastModifiedTime"]

    @property
    def package_name(self) -> str:
        return self.header["packageName"]

    @property
    def digest(self) -> str:
        """Content digest, minus the note record. A cloud sync rewrites that record's
        lastSyncTime and etag with no user edit. Member names are hashed, and they carry
        the note name, so a rename still moves the digest.
        """
        return _digest([n for n in self._names if not n.endswith(NOTE_INFO)], self.read)

    def __repr__(self) -> str:
        return f"<Note {self.name!r} {len(self.pages)} pages {len(self.audio)} audio>"
