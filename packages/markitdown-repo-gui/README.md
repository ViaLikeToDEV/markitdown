# MarkItDown Repo GUI

A desktop GUI (PySide6) built on top of `markitdown`. It stores documents as **Repos** with their own names, like GitHub, and gives each Repo version numbers.

- A Repo's name has nothing to do with the names of its files. You can rename a Repo at any time.
- Each version holds many files (a snapshot). It keeps the original files and the converted Markdown.
- Version numbers are `MAJOR.MINOR.PATCH`. The first version must be `1.0.0`. Every new version must be greater than the last one; versions never go back. You type the number yourself.
- Drag files onto the window to add them. A confirmation dialog always appears before the files are added.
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
