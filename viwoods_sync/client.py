"""HTTP client for the AiPaper LAN Transfer server. See spec/DISCOVERY.md."""

import http.client
import json
import time
import urllib.parse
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
    """The device answered with a non-200 envelope.

    `status` is the HTTP status, None when the raise site knows none. A 4xx is deterministic:
    the same request fails the same way, so a caller may skip that item rather than retry it.
    """

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status: int | None = status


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
        """Raw GET.

        http.client, not urllib.request: urlopen sends "Connection: close", and the
        device answers that with a truncated body and a socket reset.
        """
        query = urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
        url = urllib.parse.urlsplit(self.host)
        last: Exception | None = None
        for attempt in range(self.retries):
            conn = http.client.HTTPConnection(
                url.hostname or "", url.port, timeout=self.timeout
            )
            try:
                conn.request("GET", f"/{path}?{query}")
                response = conn.getresponse()
                body = response.read()
                if response.status != 200:
                    raise DeviceError(
                        f"{response.status} {path}: {body[:200]!r}", response.status
                    )
                return body
            except (OSError, http.client.HTTPException) as e:
                last = e
                time.sleep(2**attempt)
            finally:
                conn.close()
        raise DeviceUnreachable(f"{path}: {last} (is the tablet awake?)")

    def api(self, path: str, **params: str) -> Any:
        body: dict[str, Any] = json.loads(self.get(path, **params))
        code: Any = body.get("code")
        if code != 200:
            # The envelope code mirrors the HTTP status (spec/DISCOVERY.md), so it is what
            # `DeviceError.status` carries here.
            raise DeviceError(
                f"{path}: {body.get('msg')}", code if isinstance(code, int) else None
            )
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
