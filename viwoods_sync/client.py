"""HTTP client for the AiPaper LAN Transfer server. See spec/DISCOVERY.md."""

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from typing import Any, Protocol

DEFAULT_HOST = "http://viwoods-aipaper:8090"

SECTIONS = (
    "APP_PAPER",
    "APP_DAILY",
    "APP_MEETING",
    "APP_LEARNING",
    "APP_PICKING",
    "APP_MEMO",
)

# Built-in pseudo-folders that hold non-.note assets. Key off noteId, never
# fileName: the device localizes fileName. "Meetings" holds real notes.
ASSET_FOLDERS = frozenset({"PDF Template", "PNG Template", "Audio File"})

# A /getChildFolderList entry. Left as Any: the device sends fields the spec never
# pinned down.
Item = dict[str, Any]


class Device(Protocol):
    """The three calls sync() makes. Client satisfies it, and so can a fake."""

    def walk(self, app_type: str, folder_id: str = "") -> Iterator[Item]: ...

    def preview(self, item: Item, bitmap_id: str | None = None) -> bytes: ...

    def download_note(self, item: Item) -> bytes: ...


class DeviceUnreachable(RuntimeError):
    """The server is gone. Wake the tablet and retry."""


class DeviceError(RuntimeError):
    """The device answered with a non-200 envelope."""


class Client:
    def __init__(
        self,
        host: str = DEFAULT_HOST,
        language: str = "en",
        timeout: float = 60,
        retries: int = 3,
    ) -> None:
        self.host: str = host.rstrip("/")
        self.language: str = language
        self.timeout: float = timeout
        self.retries: int = retries

    def get(self, path: str, **params: str) -> bytes:
        """Raw GET. quote_via=quote because '+' for space resets the connection."""
        query = urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
        url = f"{self.host}/{path}?{query}"
        last: Exception | None = None
        for attempt in range(self.retries):
            try:
                with urllib.request.urlopen(url, timeout=self.timeout) as r:
                    return r.read()
            except urllib.error.HTTPError as e:
                raise DeviceError(f"{e.code} {path}: {e.read()[:200]!r}") from e
            except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
                last = e
                time.sleep(2**attempt)
        raise DeviceUnreachable(f"{path}: {last} (is the tablet awake?)")

    def api(self, path: str, **params: str) -> Any:
        body: dict[str, Any] = json.loads(self.get(path, **params))
        if body.get("code") != 200:
            raise DeviceError(f"{path}: {body.get('msg')}")
        return body["data"]

    def capacity(self) -> dict[str, Any]:
        return self.api("getCurrentCapacity", language=self.language)

    def list_folder(self, app_type: str, folder_id: str = "") -> list[Item]:
        return self.api(
            "getChildFolderList",
            appType=app_type,
            folderId=folder_id,
            language=self.language,
        )

    def walk(self, app_type: str, folder_id: str = "") -> Iterator[Item]:
        """Yield every note item under a section, depth-first, skipping asset folders."""
        for item in self.list_folder(app_type, folder_id):
            if item.get("isFolder"):
                if item["noteId"] not in ASSET_FOLDERS:
                    yield from self.walk(app_type, item["noteId"])
            else:
                yield item

    def preview(self, item: Item, bitmap_id: str | None = None) -> bytes:
        """Thumbnail PNG for a note (cover) or, with bitmap_id, one of its pages.

        Content-Type says jpeg and lies. The bytes are the archive Thumbnail_*.png.
        """
        url: str = item["showBitmapPath"]
        if bitmap_id:
            url = url.rsplit("/", 1)[0] + "/" + bitmap_id
        return self.get(
            "preview", appType=item["appType"], folderId=item["notePId"], imageUrl=url
        )

    def download_note(self, item: Item) -> bytes:
        """packageFile then download. Leaves a copy on device storage that nothing can delete."""
        path: str = self.api(
            "packageFile",
            appType=item["appType"],
            fileUrl=item["noteId"],
            folderId=item["notePId"],
            isFolder="false",
            fileName=item["fileName"] + ".note",
            fileFormat="note",
            childFileFormat="note",
        )
        return self.get("download", filePath=path)
