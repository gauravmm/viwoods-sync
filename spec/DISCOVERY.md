# Viwoods AiPaper — LAN Transfer HTTP API

Reverse-engineered from `http://viwoods-aipaper:8090` (device model **SE03**, `AndServer/2.1.12`),
by reading the served Vue bundle (`/static/js/pages-main-main.*.js`) and exercising every endpoint
against the live device.

The server is the tablet's **"LAN Transfer" / h5Transfer** app (`com.wisky.lantransfer`). It is a
9-endpoint file-transfer service, not a general note API.

## Availability (read this first)

The server **only runs while the tablet is awake**. It dies without
warning: TCP connect refused, or a connection reset mid-download. Any client must treat every call
as retryable and surface "wake the tablet" to the user. There is no keepalive endpoint.

- No auth of any kind. No cookies, no tokens, no CORS restriction.
- No HTTPS. Plain HTTP on port 8090.
- Base URL is same-origin — the bundle computes it as `location.protocol + "//" + hostname + ":" + port`.

## Response envelope

All JSON endpoints return:

```json
{ "code": 200, "data": <payload>, "msg": "" }
```

Errors use a *different* envelope (note the misspelled `reguestId`, present verbatim):

```json
{ "code": 400, "msg": "Missing param [appType] for method parameter.", "reguestId": "" }
```

| Status | Meaning |
| --- | --- |
| 200 | OK |
| 400 | missing/invalid query param |
| 404 | unknown route, **or** `{"code":404,"msg":"文件不存在"}` for a bad `filePath` |
| 405 | wrong HTTP method for the route |

`code` in the body mirrors the HTTP status. Error messages are partly Chinese.

## CRUD summary

| Operation | Supported | Endpoint |
| --- | --- | --- |
| **Create** | yes | `POST /upload_chunk` (import a `.note`/pdf/image into a folder) |
| **Read** | yes | `GET /getChildFolderList`, `/preview`, `/packageFile` → `/download` |
| **Update** | **no** | no rename, no move, no edit, no in-place replace. Re-uploading creates a *duplicate* (`Name(1)`), it does not overwrite. |
| **Delete** | **no** | no delete verb exists on the device, for files, folders, or server-side packaging temp files |

Delete/update were checked two ways: (1) the bundle references exactly 9 paths and none of them
mutate-or-remove; (2) a 125-name probe sweep (`delete*`, `remove*`, `rename*`, `move*`, `create*`,
`merge*`, `clear*`, `cancel*`, snake_case and camelCase variants) returned 404 for every name.
The sweep's oracle is reliable: existing routes answer 400/405 to a bare GET, unknown routes answer
404 — verified against all 9 known routes as controls in the same run.

**Consequence for the implementation bot: a sync tool can pull and push but can never clean up.
Every failed push leaves an orphan note on the tablet that only a human can delete on-device.**

---

## Data model

### `appType` (top-level section)

`GET /getChildFolderList?appType=root&folderId=` returns the six sections:

| `appType` | UI name |
| --- | --- |
| `APP_PAPER` | Paper |
| `APP_DAILY` | Daily |
| `APP_MEETING` | Meeting |
| `APP_LEARNING` | Learning |
| `APP_PICKING` | Knowledge base |
| `APP_MEMO` | Memo |
| `APP_KNOWLEDGE_BASE` | (SE08 devices only; not present on SE03) |

`appType` is **not validated** — an unknown value silently returns the root section list.

### Navigation

The tree is walked by feeding the child's `noteId` back in as the parent's `folderId`:

```text
GET /getChildFolderList?appType=root&folderId=            → sections (items have no noteId)
GET /getChildFolderList?appType=APP_PAPER&folderId=       → Paper's children
GET /getChildFolderList?appType=APP_PAPER&folderId=<noteId of a folder>
```

Root-level section entries carry **no `noteId`** — descend into a section with `folderId=""`.

### List item shape

```json
{
  "appType": "APP_PAPER",
  "fileName": "Paper 1",
  "isFolder": false,
  "isEmptyFolder": false,
  "isScreenshot": false,
  "isSelect": false,
  "encryption": false,
  "noteId": "c83af788-046e-472f-a895-9a322fef4ebc",
  "notePId": "NOTE_USER_DIR_ID_19449",
  "parentNoteId": "NOTE_USER_DIR_ID_19449",
  "showBitmapPath": "content://com.wisky.libnotewriter.contentprovider.ScreenShotProvider/screenshot/<noteId>",
  "size": 0,
  "updateTime": 1785850039519
}
```

- `noteId` — the item's own id. UUID for user content; a literal English string for the built-in
  pseudo-folders (`"PNG Template"`, `"Audio File"`, `"Pickings"`, `"Screenshot"`, `"AiNotes"`,
  `"Reading Notes"`).
- `notePId` — parent folder id. It is **account-scoped, not a constant**: `NOTE_USER_DIR_ID_<userId>`
  on a signed-in device, `NOTE_DEFAULT_DIR_ID_wisky_visitor_id` when signed out. Never hardcode it.
  Empty string on loose Learning and Memo items.
- `parentNoteId` — a second parent id the web UI never reads. On a note it repeats `notePId`; on a
  folder it holds a **display grouping** (`"Papers"`, `"Meetings"`) that is not a listable
  `folderId`. Prefer `notePId`.
- `size` is **always 0**. `updateTime` is 0 on built-in folders only; user folders and notes carry a
  real epoch-ms mtime.
- `isEmptyFolder` is **unreliable** — empty user folders report `false`. List the folder to tell.
- `isFolder` decides `noteId` vs `notePId` usage everywhere downstream (see `folderId` below).
- Deeper listings also embed a `parentFolder` object (same shape, one level up).
- `encryption: true` marks a locked note. Untested — no encrypted note existed on the device.

Fixed folder layouts observed:

```text
APP_PAPER   → Image templates (noteId "PNG Template") | Audio files (noteId "Audio File") | <user folders> | <notes>
APP_MEETING → Image templates | Audio files | <notes>
APP_LEARNING→ Reading Notes | <loose pdf/epub items>
APP_PICKING → PickNotes (noteId "Pickings") | VisualNotes (noteId "Screenshot") | AiNotes
```

Every built-in name mismatches its id, so always key off `noteId` — `fileName` is localised by the
`language` param. There is no `PDF Template` folder, and `Meetings` is not listed: Meeting notes sit
at the section root carrying `parentNoteId: "Meetings"`.

Loose Learning items (an imported pdf) use a different provider and carry no parent:
`content://com.wisky.moduleprovider.ImageProvider/image/<md5>`, `notePId: ""`.

---

## Endpoints

### `GET /getCurrentCapacity`

| Param | Required | Notes |
| --- | --- | --- |
| `language` | no | `en`, `zh`, `de`, `es`, `fr`, `it`, `ja`, `ko`, `nl`, `pt`, `ru`, … |

```json
{"code":200,"data":{
  "current":23729250304,"currentStr":"23.73 GB",
  "free":104270749696,"freeStr":"104 GB",
  "total":128000000000,"totalStr":"128 GB",
  "deviceModel":"SE03"},"msg":""}
```

`deviceModel` matters: the UI branches on `SE08`/`SE08C` for download-format rules.

### `GET /getChildFolderList` — **Read (list)**

| Param | Required | Notes |
| --- | --- | --- |
| `appType` | yes | see table above; unvalidated |
| `folderId` | yes | `""` for a section root |
| `language` | yes | localises `fileName` of built-in folders |

Returns `data: [ <list item>, … ]`; `data: []` for an empty folder.

**This is the only way to get a modification time without downloading a note.** `updateTime`
(epoch ms) equals the archive's `*_NoteFileInfo.json` → `lastModifiedTime` exactly. One list call
yields mtimes for a whole folder, no `/packageFile` round-trip.

`updateTime` tracks page-level work. Measured live on a one-page note: an ink stroke moved it
`…686431` → `…650475`, and adding a page moved it `…650475` → `…074523`, which also matched the new
page's own `lastModifiedTime`. Older samples showed the note record lagging the newest page by up to
15 min, so treat a **rise as proof of change** and prefer a digest when you need proof of *no*
change. `size` is always 0, so there is no size-based fallback.

The web UI also sends a `sign: <timestamp>` **request header** and discards responses whose echoed
header doesn't match — pure client-side race-cancellation. The server ignores it; skip it.

### `GET /preview` — **Read (thumbnail)**

| Param | Required |
| --- | --- |
| `appType` | yes |
| `folderId` | yes — the item's `notePId` |
| `imageUrl` | yes — the item's `showBitmapPath`, URL-encoded |

Returns raw image bytes. `Content-Type: image/jpeg` is **wrong** — the bytes are the PNG thumbnail
(byte-identical to the `Thumbnail_<pageId>.png` inside the note archive). Sniff, don't trust the header.

**`imageUrl` accepts a page id as well as a note id.** Substituting a page id into the
`content://…/screenshot/<id>` URI returns *that page's* thumbnail. Each is md5-identical to the
corresponding `Thumbnail_<pageId>.png` in the archive and stable across repeated calls.
Page ids are only obtainable from a previously downloaded archive (`*_PageListFileInfo.json`);
nothing in `/getChildFolderList` exposes them.

A **note id does not return `order` 0**. On a 2-page note it returned the `order` 1 thumbnail, which
was also the most recently modified page — one note cannot separate those two rules. Do not assume
the cover is a specific page; ask for a page id when you need a known one.

No `ETag` and no `Last-Modified` on this route — only `Cache-Control: private`.

### `GET /packageFile` — **Read (step 1 of 3: ask device to build the export)**

| Param | Value for a **note** | Value for a **folder** |
| --- | --- | --- |
| `appType` | e.g. `APP_PAPER` | same |
| `fileUrl` | item's `noteId` | item's `noteId` |
| `folderId` | item's **`notePId`** | item's **`noteId`** |
| `isFolder` | `false` | `true` |
| `fileName` | `<name>.note` | `<name>.zip` |
| `fileFormat` | `note` or `pdf` | `zip` |
| `childFileFormat` | `note` or `pdf` | format of the notes inside the zip |

`fileUrl` is the note id for everything **except** Image-Template items, where the UI passes
`showBitmapPath` instead.

Working `fileFormat` values for a Paper note on SE03: `note`, `pdf`, `png`. The bundle also offers
`txt` and `html`, but both answer `{"code":404,"msg":"文件不存在"}` here — they are gated to
device/section combinations this hardware does not have.

Returns the on-device absolute path of the packaged file:

```json
{"code":200,"data":"/storage/emulated/0/Android/data/com.wisky.lantransfer/files/download/paper/NOTE_DEFAULT_DIR_ID_wisky_visitor_id/Paper 1.note","msg":""}
```

For a single note this is **synchronous** — the file is ready on return (~1–3 s). For a folder it
returns immediately and packaging continues in the background; poll `/packageFolderProgress`.

The path contains **literal spaces and non-ASCII**. Percent-encode it (`%20`); a `+` for space
causes the server to reset the connection rather than 404.

### Where packaged files land

```text
/storage/emulated/0/Android/data/com.wisky.lantransfer/files/download/<section>/<folderId>/<fileName>
```

`<section>` is the lowercased app name (`paper`, `meeting`, …); `<folderId>` is the `folderId` you
passed; `<fileName>` is the `fileName` you passed. Observed:

```text
…/files/download/paper/NOTE_DEFAULT_DIR_ID_wisky_visitor_id/Paper 1.note
…/files/download/meeting/NOTE_DEFAULT_DIR_ID_wisky_visitor_id/Mc Design review.note
…/files/download/meeting/Meetings/Meetings.zip
```

`/packageFolderProgress` reports the same location as a `file://` URI in `packageFileUriStr` — strip
the scheme before passing it to `/download`.

**There is no endpoint to remove these.** The path is fully determined by the request parameters
with no uniquifier, and repackaging overwrites: two `/packageFile` calls with identical params
returned the identical path. Formats are siblings, not replacements — `Paper 4.note` (126 736 B),
`Paper 4.pdf` (272 524 B) and `Paper 4.png` (70 757 B) all existed at once. **The leak is bounded at
one file per (note, format), not per call.**

Because the directory is under `Android/data/<pkg>/`, clearing the LAN Transfer app's storage on the
tablet deletes every packaged file. That is the only cleanup path, and it is manual.

### `GET /packageFolderProgress` — folder packaging poll

| Param | Notes |
| --- | --- |
| `appType` | |
| `fileUrl` | the folder's `noteId` |

```json
{"code":200,"data":{
  "appTypeStr":"APP_MEETING","noteId":"Meetings",
  "childCompleteCount":1,"childTotal":1,
  "packageFileUriStr":"file:///storage/.../Meetings/Meetings.zip"},"msg":""}
```

Client logic to replicate (from the bundle, poll every 5 s):

- `childCompleteCount >= childTotal` → done.
- `packageFileUriStr` set but count < total → **partial** success; `data.failList` names the failures.
- `childCompleteCount == 0 && childTotal == 0` three polls in a row → treat as an empty folder, done.

### `GET /cancelPackageFolder`

Params: `appType`, `fileUrl` (the folder's `noteId`). Aborts a background folder packaging job.
Does **not** delete anything already written.

### `GET /checkDownloadFile` — **Read (step 2: confirm the export exists)**

| Param | Notes |
| --- | --- |
| `filePath` | the path returned by `/packageFile`, percent-encoded |

```json
{"code":200,"data":{"fileName":"Paper 1.note","fileSize":"246544"},"msg":""}
```

`fileSize` is a **string**. A missing path gives `{"code":404,"msg":"文件不存在"}`.
Optional in practice but a cheap way to get the expected byte count before downloading.

### `GET /download` — **Read (step 3: fetch the bytes)**

| Param | Notes |
| --- | --- |
| `filePath` | same path, percent-encoded |

Returns the raw file. Verified: 246 544 bytes for `Paper 1.note`, matching `checkDownloadFile`.

Response headers: `Content-disposition` (with both plain and RFC 5987 `filename*`),
`Accept-Ranges: bytes`, and a misspelled `Accept-Length`. **No `ETag`, no `Last-Modified`.**

---

## Change detection

Ranked by reliability. There is no conditional-request support anywhere, so all of this is polling.

**1. Content digest over archive members — authoritative.**
Do **not** hash the downloaded `.note` itself: packaging is non-deterministic. Repackaging an
unmodified note produced a different md5 (`1b14e9fe…` vs `49800cb7…`) at an identical 246 544 bytes,
because each zip entry's timestamp is set to packaging time. All 18 members were byte-identical.
So digest the *contents*:

```python
h = hashlib.sha256()
for name in sorted(z.namelist()):
    h.update(name.encode()); h.update(hashlib.sha256(z.read(name)).digest())
```

Stable across packagings. Costs a full `/packageFile` + `/download`, and each `/packageFile` writes
a copy to device storage that no endpoint can remove, so do not use this as a poll.

Background **cloud sync** rewrites `lastSyncTime` and `etag` inside `*_NoteFileInfo.json` with no
user edit, which changes both the archive bytes and the member digest. A digest change therefore
proves the *file* changed, not that a human drew anything. Exclude `*_NoteFileInfo.json`, or accept
the false positives.

**2. Per-page thumbnail hash via `/preview` — cheap and content-derived.**
2–15 KB per page, one request each, byte-stable, byte-identical to the archive thumbnails. The
thumbnail **is** regenerated on edit: one stroke took a page from 7632 to 8911 bytes, while an
untouched page stayed byte-identical across the same interval. After an initial download supplies
the page ids, this reliably detects edits to any known page.
Remaining gap: it cannot discover a **newly added** page, because page ids come only from the
archive. Pair it with `updateTime`.

**3. `updateTime` from `/getChildFolderList` — free, and it moves for both edits and new pages.**
Verified live for a stroke and for an added page. This is the trigger for "re-download to re-learn
the page list".

**4. Not available:** `ETag`, `Last-Modified`, `If-Modified-Since`, and listing `size` (always 0).
`Accept-Ranges: bytes` on `/download` is real but useless for this — the leading bytes are the zip
local header, whose timestamp changes on every packaging.

Suggested layering: poll `/getChildFolderList` (`updateTime`) plus per-page `/preview` hashes as the
cheap tier; fall back to a full download + member digest to confirm, and to pick up structural
changes such as added or removed pages.

### `POST /upload_chunk` — **Create**

`multipart/form-data`, one request per 2 MiB chunk, chunks sent **sequentially**, each retried
twice with a 300 s timeout:

| Field | Value |
| --- | --- |
| `file` | the chunk bytes (2 097 152 B slices) |
| `chunkIndex` | 0-based |
| `totalChunks` | `ceil(size / 2097152)` |
| `fileMd5` | MD5 of the **whole** file, hex (the UI uses SparkMD5 over 2 MiB reads) |
| `fileId` | `fileMd5 + <random int 0–10000>` — per-upload session id |
| `fileName` | display name, e.g. `MyNote.note` |
| `appType` | destination section |
| `folderId` | destination folder id — **must be non-empty**, `""` gives 400 |

Response per chunk:

- intermediate chunk → `{"code":200,"data":"<fileName>_<fileId>_<chunkIndex>_chunk_success"}`
- final chunk → `{"code":200,"data":"<new noteId>"}` — the note now exists.

Match the suffix, not the whole string: the web UI only tests `endsWith("_chunk_success")`.

Verified round-trip on this build, single- and multi-chunk: a 126 736 B `.note` in one chunk and a
3 126 791 B one in two chunks both returned a fresh UUID and appeared in the listing at once.

- The device **re-packages from its own database** on import. An unknown archive entry
  (`padding.bin`) was accepted at upload and absent from the re-exported note.
- The imported note keeps the archive's `creationTime` and `lastModifiedTime`, so its `updateTime`
  is the *original* mtime, not the import time. A sync tool that pushes and then polls will not see
  a new timestamp.
- The imported note's `etag` is empty until the device syncs it.

**The `fileName` field is ignored for naming.** The device names the note from the `fileName` inside
the archive's `*_NoteFileInfo.json`, and de-duplicates by appending `(1)`, `(2)`… So uploading a
file as `ApiProbe.note` whose archive says `"fileName": "Test I"` creates a note called `Test I(1)`.
To control the name on the tablet, rewrite the archive's internal JSON before uploading.

Client-side validation the device does *not* enforce (replicate it to get good error messages):

| Code | Condition |
| --- | --- |
| `-1` | file version incompatible with the app |
| `-6` | `.note` exported by a *different* app (Paper `.note` ≠ Meeting `.note`) |
| `-101` | > 300 files in one batch |
| `-102` | single file > 1 GiB |
| `-103` | batch total > 10 GiB |
| `-104` | basename longer than 125 chars |
| `-106` | device free space below 2 GB |
| `-107` | extension not allowed for the destination folder |

`-100`, `-105` and `-109` also appear in the bundle with no reachable message; meaning unknown.

Allowed extensions per destination:

| Destination | Extensions |
| --- | --- |
| Paper/Meeting → Image Template | `png` `jpg` `jpeg` |
| Paper → PDF Template | `pdf` `note` |
| Learning folders | `pdf` `epub` `mobi` `azw3` `azw` `note` |
| Knowledge base → screenshots | `png` `jpg` `jpeg` `note` |
| everything else | `note` only |

Import is also blocked entirely in some places: the UI hides the import button at section-root
level, and in `Audio File` folders.

---

## Reference client flows

**Download a note as `.note`:**

```text
1. GET /getChildFolderList  → find the item, keep noteId + notePId
2. GET /packageFile?appType=…&fileUrl=<noteId>&folderId=<notePId>
        &fileName=<name>.note&fileFormat=note&childFileFormat=note&isFolder=false
   → data = device path
3. GET /download?filePath=<percent-encoded path>
```

**Download a whole folder as a zip of `.note`s:**

```text
1. GET /packageFile?…&fileUrl=<folderNoteId>&folderId=<folderNoteId>&isFolder=true
        &fileName=<name>.zip&fileFormat=zip&childFileFormat=note
2. poll GET /packageFolderProgress?appType=…&fileUrl=<folderNoteId> every 5s
3. GET /download?filePath=<packageFileUriStr minus the file:// scheme>
```

**Upload:** chunk at 2 MiB, POST each chunk, last response is the new note id.

## Gotchas

1. **Never send `Connection: close`.** The device answers `/download` with a truncated body (~10.6 KB
   of a 126 KB file) and then a socket reset. `HTTP/1.0` fails the same way. This makes Python's
   `urllib.request.urlopen` unusable, because it always sends the header — use `http.client`
   directly. The reset is indistinguishable from the tablet sleeping, so it reads as a flaky device.
   `filePath` encoding is *not* the trigger: `%2f`, `%2F`, raw `/`, `+` and `%20` all return 200.
2. **The server disappears.** Retry with backoff and expect `ConnectionResetError` mid-body. It also
   refuses connections outright unless the LAN Transfer app is foregrounded — waking the tablet is
   not enough.
3. `fileSize` is a string; `size` in listings is always 0.
4. `/preview` lies about `Content-Type`.
5. `appType` is unvalidated — a typo silently returns the root list instead of erroring.
6. There is no delete. Nothing you create can be undone over the network.
7. Concurrency: the UI caps itself at 3 in-flight transfers and 1 in-flight download link. The
   device is a tablet on wifi (~850 ms RTT observed); do not fan out hard.

---

## Open questions

Each has a runnable check. Answers should be folded back into the sections above.

### Q1. Encrypted notes

No locked note existed on the device, so `encryption: true` is entirely untested — unknown whether
`/packageFile` refuses, returns ciphertext, or prompts on the tablet.

### Q2. What drives the cover thumbnail?

A note id passed as `imageUrl` returned the `order` 1 page of a 2-page note, which was also the most
recently modified page. Add a third page, edit `order` 0, then ask for the note id: if it returns
`order` 0 the rule is recency, if it stays on the last page the rule is position.

### Q3. Does `etag` track content once the device has synced?

`etag` is **not** a local content hash, so it is no use as a cheap signal: it is empty on every page
record and on a freshly imported note, it matches no md5 over any archive member or over the record
itself, and it moved when only `lastSyncTime` moved. It is a value the cloud assigns.
Reading it needs a full `/packageFile` + `/download`, and anything that pays that cost can digest
the members instead, so this only matters if a later firmware exposes `etag` in
`/getChildFolderList`. To settle it: one stroke, wait for a sync, then compare `etag` against the
member digest across the same interval.
