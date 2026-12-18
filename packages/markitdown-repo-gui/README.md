# MarkItDown Repo GUI

A desktop GUI (PySide6) built on top of `markitdown`. It stores documents as **Repos** with their own names, like GitHub, and gives each Repo version numbers.

- A Repo's name has nothing to do with the names of its files. You can rename a Repo at any time.
- Each version holds many files (a snapshot). It keeps the original files and the converted Markdown. Stored originals are read-only, so a saved version never changes.
- Version numbers are `MAJOR.MINOR.PATCH`. The first version must be `1.0.0`. Every new version must be greater than the highest number ever used; versions never go back. You pick the number with ▲/▼ buttons per part: ▲ on MAJOR/MINOR resets the parts to its right to 0, and a button is disabled when the result would not be allowed.
- **Draft of the next version** (like git): it starts as the latest version's files. Drop files to add or replace them (a confirmation dialog always appears, and the window highlights where the files will go), use "เอาออก / คืนค่า" to remove/restore, then save. Unchanged files are carried over without converting them again. The draft is kept on disk (`<repo>/.work`, `draft.json`), so closing the app loses nothing.
- **Open in Word** (.docx): edits a copy in the draft. When you press Save in Word, the app notices within ~2 s and marks the file "แก้ไขแล้ว". Before saving a version it warns if Word still has a draft file open.
- **ดู diff ร่าง**: green/red diff of the draft against the latest version.
- **Copy prompt ให้ AI ตรวจ**: copies a Thai review prompt (diff + full changed text) asking what is missing, what looks inconsistent, and what to ask about the changed parts. Paste it into Claude or ChatGPT.
- **Copy Markdown**, **เปิดต้นฉบับ** (read-only), **เปิดโฟลเดอร์** for the selected file/version.
- Shortcuts: Ctrl+S save version, Ctrl+F search, Ctrl+Shift+C copy Markdown. Window size, layout and last Repo are remembered.
- **Compare** ("เทียบกับ…"): unified diff of every file's Markdown between two versions, including files added or removed.
- **Export ZIP** of the selected version (originals + Markdown).
- **Search** text across all Repos and versions (Markdown content and file names). Double-click a result to open it.
- **Delete a version / delete a Repo** (permanent). Deleting a Repo asks you to type its name. A deleted version's number can never be reused (`highest` in repo.json).
- Conversion runs in the background, so the window stays responsive. While a save runs, dropping, deleting, renaming and closing are blocked.
- Data is stored in `~/MarkItDownRepos/`. Set the `MDREPO_HOME` environment variable to use another folder.

## Running it

```powershell
cd packages/markitdown-repo-gui
uv venv .venv --python 3.12
uv pip install --python .venv/Scripts/python.exe -r requirements.txt
.venv/Scripts/python.exe app.py
```

Test: `.venv/Scripts/python.exe test_store.py`

### Open from Windows Explorer

- Double-click `launch.bat` in this folder (no console window stays open).
- Or create "MarkItDown Repo" shortcuts on the Desktop and in the Start Menu (run again after moving the folder):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\create-shortcuts.ps1
```
