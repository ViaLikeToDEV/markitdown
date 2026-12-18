"""Repo/version storage for the MarkItDown Repo GUI. No Qt here.

Layout: ROOT/<uuid>/repo.json, ROOT/<uuid>/v1.2.3/{original,markdown}/
Draft of the next version: ROOT/<uuid>/.work/ (new or edited files) + draft.json (removed names).
Stored originals are read-only so a version can never change after it is saved.
"""

import difflib
import filecmp
import json
import os
import re
import shutil
import stat
import uuid
from datetime import datetime
from pathlib import Path

ROOT = Path(os.environ.get("MDREPO_HOME", Path.home() / "MarkItDownRepos"))
FIRST_VERSION = (1, 0, 0)


def parse_version(text):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text.strip())
    if not m:
        raise ValueError(f"รูปแบบเวอร์ชันไม่ถูกต้อง: '{text}' (ต้องเป็น X.Y.Z เช่น 1.0.0)")
    return tuple(int(g) for g in m.groups())


def fmt_version(v):
    return "v%d.%d.%d" % v


def check_next_version(latest, new):
    """latest: str or None. Returns the parsed new version or raises ValueError."""
    new_v = parse_version(new)
    if latest is None:
        if new_v != FIRST_VERSION:
            raise ValueError("เวอร์ชันแรกต้องเป็น v1.0.0 เท่านั้น")
        return new_v
    latest_v = parse_version(latest)
    if new_v <= latest_v:
        raise ValueError(
            f"{fmt_version(new_v)} ต้องมากกว่า {fmt_version(latest_v)} "
            "(เลขสูงสุดที่เคยใช้ ย้อนกลับหรือใช้ซ้ำไม่ได้)"
        )
    return new_v


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _meta_path(repo_id):
    return ROOT / repo_id / "repo.json"


def load_repo(repo_id):
    return json.loads(_meta_path(repo_id).read_text(encoding="utf-8"))


def _save_repo(repo_id, meta):
    p = _meta_path(repo_id)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)  # atomic, so a crash never leaves a broken repo.json


def list_repos():
    """[(repo_id, meta)] sorted by name."""
    if not ROOT.exists():
        return []
    out = [(d.name, load_repo(d.name)) for d in ROOT.iterdir() if (d / "repo.json").exists()]
    return sorted(out, key=lambda r: r[1]["name"].lower())


def _check_name(name, skip_id=None):
    name = name.strip()
    if not name:
        raise ValueError("ชื่อ Repo ห้ามว่าง")
    for rid, meta in list_repos():
        if rid != skip_id and meta["name"].lower() == name.lower():
            raise ValueError(f"มี Repo ชื่อ '{name}' อยู่แล้ว")
    return name


def create_repo(name):
    name = _check_name(name)
    repo_id = uuid.uuid4().hex
    (ROOT / repo_id).mkdir(parents=True)
    _save_repo(repo_id, {"name": name, "created": _now(), "versions": []})
    return repo_id


def rename_repo(repo_id, name):
    meta = load_repo(repo_id)
    meta["name"] = _check_name(name, skip_id=repo_id)
    _save_repo(repo_id, meta)


def latest_version(meta):
    return meta["versions"][-1]["version"] if meta["versions"] else None


def _inside(path, folder):
    return Path(path).resolve().is_relative_to(Path(folder).resolve())


def _rmtree(path):
    """rmtree that also removes read-only files (stored originals)."""

    def retry(fn, p, _exc):
        os.chmod(p, stat.S_IWRITE)
        fn(p)

    if Path(path).exists():
        shutil.rmtree(path, onexc=retry)


def _default_convert(path):
    from markitdown import MarkItDown

    return MarkItDown().convert(str(path)).text_content


def commit_version(repo_id, version, note, paths, convert=_default_convert):
    """Convert every file and save them as one new version. All or nothing."""
    paths = [Path(p) for p in paths]
    if not paths:
        raise ValueError("ยังไม่มีไฟล์ที่จะบันทึก")
    names = [p.name for p in paths]
    dup = {n for n in names if names.count(n) > 1}
    if dup:
        raise ValueError("มีไฟล์ชื่อซ้ำกัน: " + ", ".join(sorted(dup)))

    meta = load_repo(repo_id)
    v = check_next_version(highest_version(meta), version)
    vname = fmt_version(v)
    repo_dir = ROOT / repo_id
    final = repo_dir / vname
    tmp = repo_dir / f".tmp-{uuid.uuid4().hex}"
    files = []
    try:
        (tmp / "original").mkdir(parents=True)
        (tmp / "markdown").mkdir()
        for p in paths:
            stored_md = p.parent.parent / "markdown" / (p.name + ".md")
            if p.parent.name == "original" and _inside(p, repo_dir) and stored_md.exists():
                md = stored_md.read_text(encoding="utf-8")  # unchanged file carried over: no re-convert
            else:
                md = convert(p)
            shutil.copy2(p, tmp / "original" / p.name)
            (tmp / "markdown" / (p.name + ".md")).write_text(md, encoding="utf-8")
            files.append({"name": p.name, "md": p.name + ".md"})
        for f in (tmp / "original").iterdir():
            os.chmod(f, stat.S_IREAD)
        os.rename(tmp, final)
    except BaseException:
        _rmtree(tmp)
        raise
    meta["versions"].append(
        {"version": "%d.%d.%d" % v, "note": note.strip(), "created": _now(), "files": files}
    )
    meta["highest"] = "%d.%d.%d" % v
    _save_repo(repo_id, meta)
    return vname


def highest_version(meta):
    """Highest number ever used, even if that version was deleted, so numbers never go back."""
    return meta.get("highest") or latest_version(meta)


def version_dir(repo_id, version):
    return ROOT / repo_id / fmt_version(parse_version(version))


def markdown_path(repo_id, version, md_name):
    return version_dir(repo_id, version) / "markdown" / md_name


def _find_version(meta, version):
    want = parse_version(version)
    for v in meta["versions"]:
        if parse_version(v["version"]) == want:
            return v
    raise ValueError(f"ไม่พบเวอร์ชัน {fmt_version(want)}")


def delete_version(repo_id, version):
    """Remove one version. Its number stays used: the next version must still be higher."""
    meta = load_repo(repo_id)
    v = _find_version(meta, version)
    meta["highest"] = highest_version(meta)
    meta["versions"].remove(v)
    _save_repo(repo_id, meta)  # record first: a leftover folder is harmless, a missing one is not
    _rmtree(version_dir(repo_id, version))


def delete_repo(repo_id):
    path = ROOT / repo_id
    if path.parent != ROOT or not (path / "repo.json").exists():
        raise ValueError("ไม่พบ Repo")
    _rmtree(path)


def export_version(repo_id, version, dest):
    """Zip one version (original/ + markdown/) to dest. Returns the zip path."""
    _find_version(load_repo(repo_id), version)
    dest = Path(dest)
    base = dest.with_suffix("") if dest.suffix.lower() == ".zip" else dest
    return Path(shutil.make_archive(str(base), "zip", root_dir=version_dir(repo_id, version)))


def _read_md(repo_id, version, files):
    return {f["name"]: markdown_path(repo_id, version, f["md"]).read_text(encoding="utf-8") for f in files}


def _diff(a, b, la, lb):
    """Unified diff of {name: markdown} dicts. Empty string when equal."""
    out = []
    for name in sorted(a.keys() | b.keys()):
        if name not in b:
            out.append(f"--- ไฟล์ถูกเอาออก: {name}")
        elif name not in a:
            out.append(f"+++ ไฟล์ใหม่: {name}")
        if name in a and name in b and a[name] == b[name]:
            continue
        out.extend(
            difflib.unified_diff(
                a.get(name, "").splitlines(), b.get(name, "").splitlines(),
                f"{la}/{name}", f"{lb}/{name}", lineterm="",
            )
        )
        out.append("")
    return "\n".join(out)


def diff_versions(repo_id, old, new):
    """Unified diff of the Markdown of every file between two versions."""
    meta = load_repo(repo_id)
    a = _read_md(repo_id, old, _find_version(meta, old)["files"])
    b = _read_md(repo_id, new, _find_version(meta, new)["files"])
    va, vb = fmt_version(parse_version(old)), fmt_version(parse_version(new))
    return _diff(a, b, va, vb) or f"{va} กับ {vb} ไม่มีความแตกต่าง"


# ---- version stepper (the ↑/↓ buttons)

def default_next(highest):
    if highest is None:
        return FIRST_VERSION
    a, b, c = parse_version(highest)
    return (a, b, c + 1)


def step_version(v, part, delta, highest):
    """↑ adds 1 to one part and zeroes the parts to its right (semver); ↓ subtracts 1.
    Returns None when the result is not allowed (first version is fixed at 1.0.0)."""
    if highest is None:
        return None
    parts = list(v)
    parts[part] += delta
    if delta > 0:
        parts[part + 1:] = [0] * (2 - part)
    new = tuple(parts)
    return new if min(new) >= 0 and new > parse_version(highest) else None


# ---- draft of the next version (latest version's files + changes)

def _work(repo_id):
    return ROOT / repo_id / ".work"


def _draft_meta(repo_id):
    p = ROOT / repo_id / "draft.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"removed": []}


def _save_draft(repo_id, d):
    (ROOT / repo_id / "draft.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


def _base_files(repo_id):
    """{name: path of stored original} of the latest version."""
    meta = load_repo(repo_id)
    latest = latest_version(meta)
    if latest is None:
        return {}
    folder = version_dir(repo_id, latest) / "original"
    return {f["name"]: folder / f["name"] for f in _find_version(meta, latest)["files"]}


def _unremove(repo_id, names):
    d = _draft_meta(repo_id)
    d["removed"] = [n for n in d["removed"] if n not in names]
    _save_draft(repo_id, d)


def _copy_writable(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    os.chmod(dst, stat.S_IREAD | stat.S_IWRITE)  # copy2 keeps read-only bits of stored originals


def draft_files(repo_id):
    """[{name, path, status}] with status: unchanged | opened | modified | new | removed.
    'opened' = copied for editing but still identical to the base."""
    base = _base_files(repo_id)
    removed = set(_draft_meta(repo_id)["removed"])
    work = {}
    if _work(repo_id).exists():
        work = {p.name: p for p in _work(repo_id).iterdir() if p.is_file() and not p.name.startswith("~$")}
    out = []
    for name in sorted(base.keys() | work.keys(), key=str.lower):
        if name in work:
            if name not in base:
                status = "new"
            elif filecmp.cmp(work[name], base[name], shallow=True):
                status = "opened"
            else:
                status = "modified"
            out.append({"name": name, "path": work[name], "status": status})
        else:
            out.append({"name": name, "path": base[name], "status": "removed" if name in removed else "unchanged"})
    return out


def draft_has_changes(repo_id):
    return any(f["status"] in ("new", "modified", "removed") for f in draft_files(repo_id))


def draft_add(repo_id, paths):
    """Snapshot dropped files into the draft (like git add). Same name replaces the base file."""
    paths = [Path(p) for p in paths]
    names = [p.name for p in paths]
    dup = {n for n in names if names.count(n) > 1}
    if dup:
        raise ValueError("มีไฟล์ชื่อซ้ำกัน: " + ", ".join(sorted(dup)))
    for p in paths:
        _copy_writable(p, _work(repo_id) / p.name)
    _unremove(repo_id, names)


def draft_edit(repo_id, name):
    """Copy a base file into the draft for editing (once) and return the path to open."""
    dst = _work(repo_id) / name
    if not dst.exists():
        base = _base_files(repo_id)
        if name not in base:
            raise ValueError(f"ไม่พบไฟล์ {name} ในเวอร์ชันล่าสุด")
        _copy_writable(base[name], dst)
    _unremove(repo_id, [name])
    return dst


def draft_toggle(repo_id, name):
    """Edited/new file: discard the draft copy. Unchanged: remove from next version.
    Removed: bring it back."""
    dst = _work(repo_id) / name
    if dst.exists():
        dst.unlink()  # PermissionError while Word has it open
        return
    d = _draft_meta(repo_id)
    if name in d["removed"]:
        d["removed"].remove(name)
    elif name in _base_files(repo_id):
        d["removed"].append(name)
    _save_draft(repo_id, d)


def draft_word_open(repo_id):
    """Word keeps a ~$ owner file next to a document while it is open."""
    w = _work(repo_id)
    return w.exists() and any(p.name.startswith("~$") for p in w.iterdir())


def draft_clear(repo_id):
    _rmtree(_work(repo_id))
    (ROOT / repo_id / "draft.json").unlink(missing_ok=True)


def commit_draft(repo_id, version, note, convert=_default_convert):
    if not draft_has_changes(repo_id):
        raise ValueError("ร่างยังไม่มีการเปลี่ยนแปลงจากเวอร์ชันล่าสุด")
    paths = [f["path"] for f in draft_files(repo_id) if f["status"] != "removed"]
    vname = commit_version(repo_id, version, note, paths, convert)
    try:
        draft_clear(repo_id)
    except OSError:
        pass  # a file still open in Word stays behind; it equals the new base, so it shows as 'opened'
    return vname


def _base_md(repo_id):
    meta = load_repo(repo_id)
    latest = latest_version(meta)
    return _read_md(repo_id, latest, _find_version(meta, latest)["files"]) if latest else {}


def _draft_md(repo_id, convert):
    base = _base_md(repo_id)
    return {
        f["name"]: base[f["name"]] if f["status"] in ("unchanged", "opened") else convert(f["path"])
        for f in draft_files(repo_id)
        if f["status"] != "removed"
    }


def _base_label(repo_id):
    latest = latest_version(load_repo(repo_id))
    return fmt_version(parse_version(latest)) if latest else "(ว่าง)"


def diff_draft(repo_id, convert=_default_convert):
    text = _diff(_base_md(repo_id), _draft_md(repo_id, convert), _base_label(repo_id), "ร่าง")
    return text or "ร่างไม่มีความแตกต่างจากเวอร์ชันล่าสุด"


def review_prompt(repo_id, convert=_default_convert):
    """Ready-to-paste prompt asking an AI assistant to review the draft (one-shot)."""
    base, draft = _base_md(repo_id), _draft_md(repo_id, convert)
    label = _base_label(repo_id)
    diff = _diff(base, draft, label, "ร่าง")
    if not diff:
        raise ValueError("ร่างยังไม่มีการเปลี่ยนแปลงจากเวอร์ชันล่าสุด")
    changed = [n for n in sorted(draft) if base.get(n) != draft[n]]
    full = "\n\n".join(f"### {n}\n\n````markdown\n{draft[n]}\n````" for n in changed)
    name = load_repo(repo_id)["name"]
    return f"""คุณคือผู้ช่วยตรวจทานเอกสาร ช่วยตรวจ "ร่างเวอร์ชันใหม่" ของเอกสาร "{name}" เทียบกับเวอร์ชัน {label}
ตอบเป็นภาษาไทย แบ่งเป็นหัวข้อดังนี้:
1. สิ่งที่อาจขาดตกหรือยังไม่ครบถ้วน
2. จุดที่ขัดแย้ง ไม่สอดคล้อง หรืออาจผิดพลาด (เช่น ตัวเลข วันที่ ชื่อ การอ้างอิงถึงส่วนอื่น)
3. คำถามที่ควรถามผู้เขียนเกี่ยวกับส่วนที่แก้ไขหรือเพิ่มเข้ามา
4. ข้อเสนอแนะอื่น ๆ (ถ้ามี)

## สิ่งที่เปลี่ยน (unified diff: บรรทัด - คือของเดิม, + คือของใหม่)

````diff
{diff}
````

## เนื้อหาเต็มของไฟล์ที่เปลี่ยน

{full or "(มีแค่การเอาไฟล์ออก)"}
"""


def search(query):
    """Find text in file names and Markdown across all Repos and versions.
    Returns [{repo_id, repo, version, file, md, snippet}]."""
    # shortcut: reads every Markdown file per query; add an index if Repos grow to thousands of files
    q = query.strip().lower()
    if not q:
        return []
    hits = []
    for rid, meta in list_repos():
        for v in meta["versions"]:
            for f in v["files"]:
                text = markdown_path(rid, v["version"], f["md"]).read_text(encoding="utf-8")
                line = next((ln.strip() for ln in text.splitlines() if q in ln.lower()), None)
                if line is None and q not in f["name"].lower():
                    continue
                hits.append({
                    "repo_id": rid, "repo": meta["name"], "version": v["version"],
                    "file": f["name"], "md": f["md"], "snippet": (line or "")[:120],
                })
    return hits
