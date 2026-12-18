"""Run: python test_store.py"""

import tempfile
from pathlib import Path

import store


def raises(fn, *a):
    try:
        fn(*a)
    except ValueError:
        return True
    return False


# version rules
assert store.parse_version("v1.2.3") == (1, 2, 3)
assert raises(store.parse_version, "1.2")
assert raises(store.parse_version, "1.2.x")
assert raises(store.parse_version, "-1.0.0")
assert store.check_next_version(None, "1.0.0") == (1, 0, 0)
assert raises(store.check_next_version, None, "1.0.1")
assert store.check_next_version("1.0.0", "1.0.1") == (1, 0, 1)
assert store.check_next_version("1.9.0", "1.10.0") == (1, 10, 0)  # numeric, not string
assert store.check_next_version("1.2.9", "2.0.0") == (2, 0, 0)
assert raises(store.check_next_version, "1.2.0", "1.1.9")
assert raises(store.check_next_version, "1.0.0", "1.0.0")
assert raises(store.check_next_version, "2.0.0", "1.9.9")

with tempfile.TemporaryDirectory() as tmp:
    store.ROOT = Path(tmp) / "repos"
    src = Path(tmp) / "a.txt"
    src.write_text("hello", encoding="utf-8")

    rid = store.create_repo("สัญญาเช่า")
    assert raises(store.create_repo, "สัญญาเช่า")  # duplicate name
    assert raises(store.commit_version, rid, "1.0.0", "", [])  # no files

    # failing conversion leaves nothing behind
    def boom(p):
        raise RuntimeError("convert failed")

    try:
        store.commit_version(rid, "1.0.0", "", [src], convert=boom)
        assert False
    except RuntimeError:
        pass
    assert [d.name for d in (store.ROOT / rid).iterdir()] == ["repo.json"]
    assert store.load_repo(rid)["versions"] == []

    assert store.commit_version(rid, "1.0.0", "แรก", [src], convert=lambda p: "# md") == "v1.0.0"
    assert raises(store.commit_version, rid, "1.0.0", "", [src])  # cannot repeat
    store.commit_version(rid, "v1.1.0", "", [src], convert=lambda p: "# md2")
    meta = store.load_repo(rid)
    assert [v["version"] for v in meta["versions"]] == ["1.0.0", "1.1.0"]
    assert store.markdown_path(rid, "1.1.0", "a.txt.md").read_text(encoding="utf-8") == "# md2"
    assert (store.ROOT / rid / "v1.0.0" / "original" / "a.txt").exists()

    store.rename_repo(rid, "สัญญาเช่า 2569")
    assert store.list_repos()[0][1]["name"] == "สัญญาเช่า 2569"

    # diff
    d = store.diff_versions(rid, "1.0.0", "1.1.0")
    assert "-# md" in d and "+# md2" in d, d
    assert "ไม่มีความแตกต่าง" in store.diff_versions(rid, "1.0.0", "1.0.0")
    b = Path(tmp) / "b.txt"
    b.write_text("x", encoding="utf-8")
    store.commit_version(rid, "1.2.0", "", [b], convert=lambda p: "ค่าเช่า 5000 บาท")
    d = store.diff_versions(rid, "1.1.0", "1.2.0")
    assert "ไฟล์ถูกเอาออก: a.txt" in d and "ไฟล์ใหม่: b.txt" in d, d

    # search: content, file name, case-insensitive
    hits = store.search("ค่าเช่า")
    assert [(h["version"], h["file"]) for h in hits] == [("1.2.0", "b.txt")]
    assert hits[0]["snippet"] == "ค่าเช่า 5000 บาท"
    assert len(store.search("A.TXT")) == 2
    assert store.search("  ") == []

    # export zip
    import zipfile

    z = store.export_version(rid, "1.0.0", Path(tmp) / "out.zip")
    with zipfile.ZipFile(z) as zf:
        names = sorted(n for n in zf.namelist() if not n.endswith("/"))
    assert names == ["markdown/a.txt.md", "original/a.txt"], names

    # deleting the latest version does not free its number
    store.delete_version(rid, "1.2.0")
    assert not (store.ROOT / rid / "v1.2.0").exists()
    assert [v["version"] for v in store.load_repo(rid)["versions"]] == ["1.0.0", "1.1.0"]
    assert raises(store.commit_version, rid, "1.2.0", "", [src])
    assert raises(store.commit_version, rid, "1.1.5", "", [src])
    assert raises(store.delete_version, rid, "1.2.0")
    store.commit_version(rid, "1.2.1", "", [src], convert=lambda p: "ok")

    # stored originals are read-only, yet deletes still work
    import os, stat as st
    orig = store.ROOT / rid / "v1.2.1" / "original" / "a.txt"
    assert not os.stat(orig).st_mode & st.S_IWRITE

    # delete repo
    assert raises(store.delete_repo, "../x")
    store.delete_repo(rid)
    assert store.list_repos() == []

    # ---- draft: latest version's files + changes (git-like)
    calls = []

    def conv(p):
        calls.append(Path(p).name)
        return Path(p).read_text(encoding="utf-8")

    rid = store.create_repo("ร่าง")
    one, two = Path(tmp) / "one.txt", Path(tmp) / "two.txt"
    one.write_text("หนึ่ง", encoding="utf-8")
    two.write_text("สอง", encoding="utf-8")
    assert raises(store.commit_draft, rid, "1.0.0", "", conv)  # empty draft
    store.draft_add(rid, [one, two])
    assert {f["status"] for f in store.draft_files(rid)} == {"new"}
    one.write_text("แก้ต้นทางทีหลัง", encoding="utf-8")  # snapshot: later changes to the source don't count
    store.commit_draft(rid, "1.0.0", "", conv)
    assert sorted(calls) == ["one.txt", "two.txt"] and not (store.ROOT / rid / ".work").exists()
    st_ = lambda: {f["name"]: f["status"] for f in store.draft_files(rid)}
    assert st_() == {"one.txt": "unchanged", "two.txt": "unchanged"}
    assert not store.draft_has_changes(rid)
    assert raises(store.commit_draft, rid, "1.0.1", "", conv)  # no changes

    # open for editing: identical until saved, and writable although the original is read-only
    p = store.draft_edit(rid, "one.txt")
    assert st_()["one.txt"] == "opened" and not store.draft_has_changes(rid)
    p.write_text("หนึ่ง แก้แล้ว", encoding="utf-8")
    assert st_()["one.txt"] == "modified" and store.draft_has_changes(rid)
    assert "+หนึ่ง แก้แล้ว" in store.diff_draft(rid, conv)

    # word lock file is ignored in the list but reported
    (p.parent / "~$e.txt").write_text("x", encoding="utf-8")
    assert store.draft_word_open(rid) and "~$e.txt" not in st_()
    (p.parent / "~$e.txt").unlink()

    # remove / restore / discard
    store.draft_toggle(rid, "two.txt")
    assert st_()["two.txt"] == "removed"
    store.draft_toggle(rid, "two.txt")
    assert st_()["two.txt"] == "unchanged"
    store.draft_toggle(rid, "two.txt")

    prompt = store.review_prompt(rid, conv)
    for want in ("สิ่งที่อาจขาดตก", "คำถามที่ควรถามผู้เขียน", "+หนึ่ง แก้แล้ว", "ไฟล์ถูกเอาออก: two.txt", "### one.txt"):
        assert want in prompt, want

    # commit carries over unchanged files without converting them again
    three = Path(tmp) / "three.txt"
    three.write_text("สาม", encoding="utf-8")
    store.draft_add(rid, [three])
    store.draft_toggle(rid, "two.txt")  # bring two back
    calls.clear()
    store.commit_draft(rid, "1.1.0", "", conv)
    assert sorted(calls) == ["one.txt", "three.txt"], calls  # two.txt reused stored md
    files = store.load_repo(rid)["versions"][-1]["files"]
    assert sorted(f["name"] for f in files) == ["one.txt", "three.txt", "two.txt"]
    assert store.markdown_path(rid, "1.1.0", "two.txt.md").read_text(encoding="utf-8") == "สอง"
    assert store.markdown_path(rid, "1.1.0", "one.txt.md").read_text(encoding="utf-8") == "หนึ่ง แก้แล้ว"
    assert raises(store.draft_edit, rid, "nope.txt")
    assert raises(store.draft_add, rid, [three, three])

# ---- version stepper
S = store.step_version
assert store.default_next(None) == (1, 0, 0) and store.default_next("1.2.3") == (1, 2, 4)
assert S((1, 0, 0), 0, 1, None) is None  # first version fixed
assert S((1, 2, 4), 1, 1, "1.2.3") == (1, 3, 0)
assert S((1, 2, 4), 0, 1, "1.2.3") == (2, 0, 0)
assert S((1, 2, 4), 2, -1, "1.2.3") is None  # would equal highest
assert S((1, 2, 5), 2, -1, "1.2.3") == (1, 2, 4)
assert S((2, 0, 0), 0, -1, "1.2.3") is None  # 1.0.0 <= highest
assert S((1, 3, 0), 1, -1, "1.2.3") is None
assert S((1, 3, 0), 2, -1, "1.2.3") is None  # negative

print("all store tests passed")
