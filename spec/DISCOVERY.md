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
  "notePId": "NOTE_DEFAULT_DIR_ID_wisky_visitor_id",
  "showBitmapPath": "content://com.wisky.libnotewriter.contentprovider.ScreenShotProvider/screenshot/<noteId>",
  "size": 0,
  "updateTime": 1785850039519
}
```

- `noteId` — the item's own id. UUID for user content; a literal English string for the built-in
  pseudo-folders (`"PDF Template"`, `"PNG Template"`, `"Audio File"`, `"Meetings"`).
- `notePId` — parent folder id. Present on leaves; absent on section roots.
- `size` is **always 0** and `updateTime` is 0 for built-in folders. Do not rely on either for
  change detection except on real notes, where `updateTime` is a valid epoch-ms mtime.
- `isFolder` decides `noteId` vs `notePId` usage everywhere downstream (see `folderId` below).
- Deeper listings also embed a `parentFolder` object (same shape, one level up).
- `encryption: true` marks a locked note. Untested — no encrypted note existed on the device.

Fixed folder layouts observed:

```text
APP_PAPER   → PDF Template | Image Template (noteId "PNG Template") | Audio File | <user folders> | <notes>
APP_MEETING → Meetings | Image Template (noteId "PNG Template") | Audio File
```

Note the mismatch: `fileName` is `"Image Template"` but `noteId` is `"PNG Template"`. Always key off
`noteId`, never the display name — `fileName` is localised by the `language` param.

---

## Endpoints

### `GET /getCurrentCapacity`

| Param | Required | Notes |
| --- | --- | --- |
| `language` | yes (400 without) | `en`, `zh`, `de`, `es`, `fr`, `it`, `ja`, `ko`, `nl`, `pt`, `ru`, … |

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
(epoch ms) equals the archive's `*_NoteFileInfo.json` → `lastModifiedTime` exactly — verified on all
four samples across Paper and Meeting. One list call yields mtimes for a whole folder, no
`/packageFile` round-trip.

Caveat: it is the **note-level** timestamp. In every sample the newest *page* `lastModifiedTime`
inside the archive was **later** than it — by 2 s (Test I), 21 s (Paper 1) and 15 min (Paper 2) —
and those page times all predate the packaging run, so the export did not create them. Page saves
do not reliably propagate to the note record. Treat `updateTime` as a **lower bound**: a change in
it proves the note changed; an unchanged value does not prove it didn't. `size` is always 0, so
there is no size-based fallback; hash the downloaded archive if you need certainty.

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
`content://…/screenshot/<id>` URI returns *that page's* thumbnail; a note id returns the cover
(= page with `order` 0). Verified on a 3-page note — 14507 / 2980 / 2246 bytes, each md5-identical
to the corresponding `Thumbnail_<pageId>.png` in the archive, and stable across repeated calls.
Page ids are only obtainable from a previously downloaded archive (`*_PageListFileInfo.json`);
nothing in `/getChildFolderList` exposes them.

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
with no uniquifier, so repackaging the same note in the same format should overwrite rather than
accumulate — meaning the cost is bounded by one file per (note, format), not per call. *That is
inference from the naming scheme, not a measurement* — see Open Questions.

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

**2. Per-page thumbnail hash via `/preview` — cheap and content-derived.**
2–15 KB per page, one request each, byte-stable, byte-identical to the archive thumbnails. After an
initial download supplies the page ids, this detects edits to any known page.
Two gaps: it cannot discover a **newly added** page (page ids come only from the archive), and
*whether the thumbnail is regenerated on every edit was not verified* — it requires someone drawing
on the tablet mid-test. Confirm this before trusting it as the sole signal.

**3. `updateTime` from `/getChildFolderList` — free, but a lower bound.**
See the caveat under that endpoint: page saves do not reliably bump it.

**4. Not available:** `ETag`, `Last-Modified`, `If-Modified-Since`, and listing `size` (always 0).
`Accept-Ranges: bytes` on `/download` is real but useless for this — the leading bytes are the zip
local header, whose timestamp changes on every packaging.

Suggested layering: poll `/getChildFolderList` (`updateTime`) plus per-page `/preview` hashes as the
cheap tier; fall back to a full download + member digest to confirm, and to pick up structural
changes such as added or removed pages.

### `POST /upload_chunk` — **Create**

`multipart/form-data`, one request per 5 MiB chunk, chunks sent **sequentially**:

| Field | Value |
| --- | --- |
| `file` | the chunk bytes (5 242 880 B slices) |
| `chunkIndex` | 0-based |
| `totalChunks` | `ceil(size / 5242880)` |
| `fileMd5` | MD5 of the **whole** file, hex (the UI uses SparkMD5 over 2 MiB reads) |
| `fileId` | `fileMd5 + <random int 0–10000>` — per-upload session id |
| `fileName` | display name, e.g. `MyNote.note` |
| `appType` | destination section |
| `folderId` | destination folder id — **must be non-empty**, `""` gives 400 |

Response per chunk:

- intermediate chunk → `{"code":200,"data":"<fileMd5>_chunk_success"}`
- final chunk → `{"code":200,"data":"<new noteId>"}` — the note now exists.

Verified round-trip: a 64 720 B `.note` uploaded as one chunk to
`APP_PAPER` / `NOTE_DEFAULT_DIR_ID_wisky_visitor_id` returned a fresh UUID and appeared in the
listing immediately.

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

**Upload:** chunk at 5 MiB, POST each chunk, last response is the new note id.

## Gotchas

1. **Percent-encode `filePath`**; `+`-for-space kills the connection.
2. **The server disappears.** Retry with backoff and expect `ConnectionResetError` mid-body.
3. `fileSize` is a string; `size` in listings is always 0.
4. `/preview` lies about `Content-Type`.
5. `appType` is unvalidated — a typo silently returns the root list instead of erroring.
6. There is no delete. Nothing you create can be undone over the network.
7. Concurrency: the UI caps itself at 3 in-flight transfers and 1 in-flight download link. The
   device is a tablet on wifi (~850 ms RTT observed); do not fan out hard.

---

## Open questions

Unresolved because the tablet's server sleeps aggressively. Each has a runnable check. Answers
should be folded back into the sections above.

### Q1. Does repackaging overwrite, or accumulate? (storage-leak bound)

Decides whether a sync tool can package freely or must ration exports. If the path is identical
across calls it overwrites and the leak is bounded at one file per (note, format). Also checks
whether a `.pdf` export sits alongside the `.note` as a separate file.

```sh
B=http://viwoods-aipaper:8090
pf() { curl -s -G --max-time 120 "$B/packageFile" \
  --data-urlencode "appType=$1"  --data-urlencode "fileUrl=$2" \
  --data-urlencode "fileFormat=$3" --data-urlencode "fileName=$4.$3" \
  --data-urlencode "folderId=$5" --data-urlencode "isFolder=false" \
  --data-urlencode "childFileFormat=$3"; echo; }

N=c83af788-046e-472f-a895-9a322fef4ebc; F=NOTE_DEFAULT_DIR_ID_wisky_visitor_id
pf APP_PAPER $N note "Paper 1" $F     # 1st
pf APP_PAPER $N note "Paper 1" $F     # 2nd — same path as the 1st?
pf APP_PAPER $N pdf  "Paper 1" $F     # sibling .pdf, or does it replace the .note?
```

Expected if the overwrite theory holds: calls 1 and 2 return an identical `data` string, and call 3
returns the same path with a `.pdf` suffix.

### Q2. Is the page thumbnail regenerated on every edit?

This is load-bearing for change-detection option 2 — if the thumbnail is stale or only refreshed on
some events, per-page `/preview` hashing silently misses edits. Needs someone at the tablet.

```sh
B=http://viwoods-aipaper:8090
PG=b2754a9d-52a9-476e-8884-b5c5298e2f09      # a page id from Paper 1
prev() { curl -s -G --max-time 30 "$B/preview" \
  --data-urlencode "appType=APP_PAPER" \
  --data-urlencode "folderId=NOTE_DEFAULT_DIR_ID_wisky_visitor_id" \
  --data-urlencode "imageUrl=content://com.wisky.libnotewriter.contentprovider.ScreenShotProvider/screenshot/$PG" \
  | md5sum; }

prev                    # baseline
# → on the tablet: open Paper 1, draw one visible stroke on that page, leave the note
prev                    # changed?
```

Also worth noting alongside it: does the note's `updateTime` in `/getChildFolderList` move for the
same edit? That would settle how much the lower-bound caveat actually bites in practice.

### Q3. Does a newly added page show up anywhere without a re-download?

Page ids come only from a downloaded archive, so option 2 is blind to new pages. Add a page on the
tablet, then check whether the note's `updateTime` bumps — if it reliably does, `updateTime` is an
adequate trigger for "re-download to re-learn the page list".

### Q4. Encrypted notes

No locked note existed on the device, so `encryption: true` is entirely untested — unknown whether
`/packageFile` refuses, returns ciphertext, or prompts on the tablet.
