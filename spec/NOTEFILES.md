# The `.note` file format

Derived from four files pulled off the device via `/packageFile` + `/download` (see `DISCOVERY.md`),
kept in `samples/`:

| Sample | Section | App | Contents |
| --- | --- | --- | --- |
| `Paper1.note` | Paper | `com.wisky.notewriter` 1.6.5, dbVersion 16 | 3 pages, all inked |
| `Paper2.note` | Paper | same | 4 pages, **one blank** |
| `TestI.note` | Paper | same | 1 page |
| `McDesignReview.note` | Meeting | `com.wisky.meeting` 1.6.0, dbVersion 3 | 1 page + 2 audio recordings + templates |

## Container

A plain **ZIP** (deflate), flat except for an `audio/` subdirectory. No archive-level comment, but
**every entry carries the same per-entry ZIP comment**, a copy of the header JSON:

```json
{"appVersion": "1.6.5", "dbVersion": 16, "packageName": "com.wisky.notewriter"}
```

Ignore it — the same JSON is a real file in the archive. It just makes `unzip -l` noisy.

Entry names are prefixed with the note's display name and a space is legal in them
(`Mc Design review_NoteFileInfo.json`), so **never parse metadata out of filenames** — read the JSON.

## Layout

```text
<Name>_HeaderInfo.json           app + schema version   (always)
<Name>_NoteFileInfo.json         the note itself        (always)
<Name>_PageListFileInfo.json     ordered pages          (always)
<Name>_FolderFileInfo.json       containing folder      (always)
<Name>_FolderTreeFileInfo.json   ancestor chain         (Paper only)
<Name>_PageResource.json         every asset, per page  (always)
<Name>_NoteTemplateResource.json note-level template    (Meeting only)
<Name>_PageTemplateResource.json per-page template      (Meeting only)

mainBmp_<resId>.png              ink layer      1920x2560 RGBA
screenshotBmp_<pageId>.png       flattened page 1920x2560 RGBA
Thumbnail_<pageId>.png           thumbnail      426x568   RGBA
path_<resId>.json                stroke points
audio/audio_<epoch_ms>.mp4       recordings (Meeting)
```

`<Name>` is the note's `fileName`. `<resId>` and `<pageId>` are UUIDs — see the wiring section.

**Files listed in `PageResource.json` may not exist in the archive.** Two kinds are always declared
and never shipped: `order_<pageId>.txt` (`resourceType` 8) and
`browsingHistory_<epoch_ms>.browsingHistory` (`resourceType` 11). A blank page also declares its
`mainBmp` and `path` without including them. A reader must tolerate every referenced file being
absent.

## The metadata JSONs

`NoteFileInfo`, `FolderFileInfo`, `FolderTreeFileInfo` and each element of `PageListFileInfo` share
one record type, distinguished only by `fileType`:

| `fileType` | Meaning | Example `id` |
| --- | --- | --- |
| 2 | user root dir | `NOTE_USER_DIR_ID_19449`, `NOTE_USER_DIR_ID_wisky_visitor_id` |
| 3 | folder | `NOTE_DEFAULT_DIR_ID_wisky_visitor_id` |
| 20 | note | UUID |
| 30 | page | UUID |

The account id in a root-dir id is the signed-in user's, so these strings are not constants.
A page record identifies itself with `id`; there is no `pageId` key.

```json
{
  "id": "c83af788-046e-472f-a895-9a322fef4ebc",
  "pid": "NOTE_DEFAULT_DIR_ID_wisky_visitor_id",
  "fileName": "Paper 1",
  "fileType": 20,
  "fileState": 1,
  "order": 0,
  "creationTime": 1785419408507,
  "lastModifiedTime": 1785850039519,
  "lastSyncTime": 0,
  "author": "wisky_visitor_id",
  "userId": "wisky_visitor_id",
  "description": "", "fileParentName": "", "uniqueId": "",
  "iconResource": 0, "catalogueTab": 0, "totalPageSize": 0,
  "page": [], "resource": [], "outlinks": [],
  "isChecked": false, "isShowMenu": false
}
```

Fields that actually carry information:

- `id` / `pid` — the whole graph is built from these.
- `fileName` — for a note this is **the name the device will use on import**, not the uploaded
  filename. For a page it's a throwaway `page_<another UUID>` unrelated to any id used elsewhere.
- `order` — page ordering, 0-based, dense. `PageListFileInfo` happened to arrive in order in all
  four samples, but sort by `order` anyway.
- `creationTime` / `lastModifiedTime` — epoch ms.
- `pid` on a page points at the note id; `pid` on the note points at its folder.

Fields that are dead weight in every sample: `page`, `resource`, `outlinks` (always `[]`; `outlinks`
and `catalogueTab` are Paper-only — Meeting records omit both),
`totalPageSize`, `uniqueId`, `description`, `fileParentName`, `iconResource`,
`catalogueTab`, `isChecked`, `isShowMenu`. `fileState` is always 1. `author == userId`, which holds
the numeric account id when signed in and `"wisky_visitor_id"` when not.

Records from a signed-in device add cloud-sync fields: `cloudId`, `etag` (an md5-shaped hex digest),
`syncState`, `version` and `userModifiedTime`, and a populated `lastSyncTime`. **A background sync
rewrites `lastSyncTime` and `etag` without any user edit**, so a whole-archive digest reports a
change that never happened. Exclude `*_NoteFileInfo.json` from the digest.

`etag` is cloud bookkeeping, not a local checksum: page records carry an empty one, an imported note
carries an empty one until it syncs, and the note's value reproduces no md5 over the archive members
or over the record itself. Do not treat it as a content hash — see `DISCOVERY.md` Q3.

`FolderTreeFileInfo.json` is an **array**, root-first: `[user dir (fileType 2), folder (fileType 3)]`.
Only Paper notes carry it; the Meeting sample has none.

## `PageResource.json` — the asset table

An array over **all** pages of the note. Each entry:

```json
{
  "id": "e9236c9a-6ae7-4c3b-82c7-f8070a892db5",
  "pid": "b2754a9d-52a9-476e-8884-b5c5298e2f09",
  "noteId": "c83af788-046e-472f-a895-9a322fef4ebc",
  "fileName": "mainBmp_e812e0cc-b557-4dc4-b040-7f60418bee16.png",
  "nickname": "1",
  "resourceType": 1,
  "resourceState": 3,
  "order": 0,
  "left": 0, "top": 0, "right": 1920, "bottom": 2560,
  "screenWidth": 1920.0, "screenHeight": 2560.0,
  "rotate": 0.0, "scale": 0.0,
  "creationTime": 1785419408510, "lastModifiedTime": 1785419408510,
  "imageBoxPath": "", "description": "", "uniqueId": "", "lastSyncTime": 0,
  "isChecked": false
}
```

- `pid` — owning **page** id, except for note-scoped resources (audio, browsing history) where it is
  the **note** id. Check against the page list to tell them apart.
- `noteId` — always the note.

### `resourceType`

| Value | File | Present in archive | What it is |
| --- | --- | --- | --- |
| 1 | `mainBmp_<id>.png` | yes (not for blank pages) | **ink layer**: 1920×2560 RGBA, RGB channels all 0, alpha carries the strokes |
| 2 | `screenshotBmp_<pageId>.png` | yes | **flattened page render**: 1920×2560, fully opaque, template + ink |
| 6 | `audio/audio_<epoch_ms>.mp4` | yes | AAC mono 16 kHz in MP4; `nickname` is the label (`"Audio 1"`) |
| 7 | `path_<id>.json` | yes (not for blank pages) | stroke points for the matching ink layer |
| 8 | `order_<pageId>.txt` | **never** | referenced only; `order` field holds a large int (e.g. 2096) |
| 9 | `Thumbnail_<pageId>.png` | yes | 426×568 preview; byte-identical to what `/preview` serves |
| 11 | `browsingHistory_<epoch_ms>.browsingHistory` | **never** | note-scoped; `nickname` is a page id |

Types 3, 4, 5, 10, 12 did not appear — presumably inserted images, text boxes, PDF/EPUB backing
files and similar. Treat unknown types as opaque.

`resourceState` is 3 for ink layers and 1 for everything else. `order` is 0 everywhere except type 8.
`rotate`/`scale`/`imageBoxPath` are zero/empty throughout — they would matter for placed images.

### Wiring the ids together (the one non-obvious part)

The ink bitmap, its stroke data and the page are chained through **three different id fields**:

```text
page (PageListFileInfo.id)  = b2754a9d-…
  └── resource A: resourceType 1, pid = b2754a9d-…, id = e9236c9a-…
                  fileName = mainBmp_e812e0cc-….png      ← the UUID in the filename is NOT the id
  └── resource B: resourceType 7, pid = b2754a9d-…,
                  nickname = "e9236c9a-…"                ← points at resource A's id
                  fileName = path_e9236c9a-….json        ← named after resource A's id
```

So: **`path_<X>.json` belongs to the type-1 resource whose `id` is `<X>`**, and the UUID embedded in
`mainBmp_<...>.png` is a separate, otherwise-unused identifier. Do not try to match `mainBmp` to
`path` by filename.

`screenshotBmp_<X>.png` and `Thumbnail_<X>.png` use `<X>` = the **page** id, so those match directly.

Every sample page had exactly one ink layer, but the schema clearly allows several
(`nickname: "1"` reads as a layer number).

## `path_*.json` — stroke data

A flat JSON array of `[x, y, seq]` integer triples in the 1920×2560 page coordinate space:

```json
[[718,286,349],[711,288,348],[731,288,350],[705,291,347], …]
```

- Sorted by **y**, then roughly by x — *not* by `seq`.
- `seq` is the capture order, 1-based, **with gaps** (331 points spanning seq 1–371; 1907 points
  spanning 1–2091). Values are unique within a file.
- Bounding box matches the ink layer's alpha bounding box to within the stroke width
  (path `221,286 → 766,535` vs alpha `218,283 → 761,538`), confirming the same coordinate space.
- A blank page's path file is literally `[]`.

**There are no pen-up markers, no pressure, no timestamps and no stroke grouping.** Sorting by `seq`
gives a plausible point order but consecutive points may belong to different strokes, and the gaps
mean points were dropped. This is a decimated point cloud, not a vector reconstruction.

**Consequence: `mainBmp_*.png` is the authoritative ink. Use `path_*.json` only for cheap
"is this page empty / where is the ink" checks, never to re-render.**

## Templates (Meeting only)

```json
// NoteTemplateResource.json — object, ownerId = note id
{"id": 5, "ownerId": "a6cfab13-…", "templateId": 100001,
 "templateType": "RAW_JSON", "templateFile": "", "orientation": "portrait",
 "templateState": 1, "creationTime": 1785849863352, "lastModifiedTime": 1785849863352}

// PageTemplateResource.json — array, ownerId = page id
[{"id": 6, "ownerId": "db023227-…", "templateId": 500002, …}]
```

`templateId` references a template built into the app (100001 note-level, 500002 page-level);
`templateFile` is empty, so **the template artwork is not in the archive**. It is already baked into
`screenshotBmp` — which is the only way to recover the page background.

Paper notes in these samples ship no template files at all.

## Paper vs Meeting

| | Paper | Meeting |
| --- | --- | --- |
| `packageName` | `com.wisky.notewriter` | `com.wisky.meeting` |
| `dbVersion` | 16 | 3 |
| `FolderTreeFileInfo` | present | absent |
| `*TemplateResource` | absent | present |
| `audio/` | absent in samples (Paper has an `Audio File` folder, so it can happen) | present |
| extra `NoteFileInfo` keys | `catalogueTab`, `outlinks` | neither |

Structurally identical otherwise. **The two are not interchangeable**: the importer rejects a
`.note` from a different app with error `-6`, and a mismatched `dbVersion` with `-1`. Any writer
must copy `HeaderInfo.json` from a note exported by the same app on the same device.

## Reading a note — recommended order

1. `*_HeaderInfo.json` → check `packageName` and `dbVersion` before anything else.
2. `*_NoteFileInfo.json` → note id, name, timestamps.
3. `*_PageListFileInfo.json` → sort by `order`; page ids.
4. `*_PageResource.json` → group by `pid`, then by `resourceType`.
5. Per page: render `screenshotBmp_<pageId>.png` (looks like the tablet) or composite
   `mainBmp_*.png` over your own background (ink only, transparent).
6. Note-level: `audio/*.mp4` in `nickname` order.
7. Guard every file read — declared resources are routinely missing.

## Writing a note

Only viable by **round-tripping**: download a real `.note`, edit it, upload it back. Minimum viable
edit is to change `fileName` in `*_NoteFileInfo.json` (which is what names the note on import) and
replace `mainBmp_*.png` / `screenshotBmp_*.png` at 1920×2560.

Untested territory, in rough order of risk: whether the device re-derives `screenshotBmp` on import
or trusts it; whether inconsistent `path_*.json` breaks the on-device editor; whether new page ids
must be UUIDv4; whether `order_*.txt` and `browsingHistory` are regenerated. Since there is no
delete endpoint, every failed experiment leaves an orphan note that only a human can remove on the
tablet — validate offline before uploading.
