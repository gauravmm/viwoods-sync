# viwoods-sync

Pull notes off a viwoods AiPaper over its LAN Transfer HTTP server, and report what changed since the last run. Stdlib only. `spec/` documents the protocol and the file format.

```python
from viwoods_sync import Handler, sync

class Save(Handler):
    def on_note(self, event):    # event.change: added, modified or removed
        print(event.change, event.name)

    def on_page(self, event):
        if event.page:
            open(f"{event.page_id}.png", "wb").write(event.page.render)   # or .ink, .thumbnail

    def on_audio(self, event):
        if event.audio:
            open(event.name, "wb").write(event.audio.data)

sync(Save())          # Client() defaults to http://viwoods-aipaper:8090
```

`sync()` keeps `viwoods-journal.json` and downloads a note only when its `updateTime` moved or one of its page thumbnails changed. The device serves no ETag, no `Last-Modified`, and a `size` of 0, so that pair is the cheapest honest signal. Pass `check_thumbnails=False` to trust `updateTime` alone. That costs one request per note instead of one per page, and it misses a page edit that leaves the note record alone.

Read a `.note` on its own:

```python
from viwoods_sync import Note

note = Note.open("samples/Paper1.note")
note.name, note.pages, note.audio, note.pages[0].strokes
```

`python3 test_viwoods_sync.py` runs the self-check against `samples/`.

Not implemented: upload, PDF and folder-zip export, encrypted notes. The device has no delete, so anything uploaded stays until a human removes it on the tablet.
