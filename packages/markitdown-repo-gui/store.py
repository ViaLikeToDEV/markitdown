"""Repo/version storage for the MarkItDown Repo GUI. No Qt here.

Layout: ROOT/<uuid>/repo.json, ROOT/<uuid>/v1.2.3/{original,markdown}/
"""

import json
import os
import re
import shutil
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
            md = convert(p)
            shutil.copy2(p, tmp / "original" / p.name)
            (tmp / "markdown" / (p.name + ".md")).write_text(md, encoding="utf-8")
            files.append({"name": p.name, "md": p.name + ".md"})
        os.rename(tmp, final)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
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
    shutil.rmtree(version_dir(repo_id, version), ignore_errors=True)


def delete_repo(repo_id):
    path = ROOT / repo_id
    if path.parent != ROOT or not (path / "repo.json").exists():
        raise ValueError("ไม่พบ Repo")
    shutil.rmtree(path)


def export_version(repo_id, version, dest):
    """Zip one version (original/ + markdown/) to dest. Returns the zip path."""
    _find_version(load_repo(repo_id), version)
    dest = Path(dest)
    base = dest.with_suffix("") if dest.suffix.lower() == ".zip" else dest
    return Path(shutil.make_archive(str(base), "zip", root_dir=version_dir(repo_id, version)))


def _read_md(repo_id, version, files):
    return {f["name"]: markdown_path(repo_id, version, f["md"]).read_text(encoding="utf-8") for f in files}


def diff_versions(repo_id, old, new):
    """Unified diff of the Markdown of every file between two versions."""
    import difflib

    meta = load_repo(repo_id)
    a = _read_md(repo_id, old, _find_version(meta, old)["files"])
    b = _read_md(repo_id, new, _find_version(meta, new)["files"])
    va, vb = fmt_version(parse_version(old)), fmt_version(parse_version(new))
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
                f"{va}/{name}", f"{vb}/{name}", lineterm="",
            )
        )
        out.append("")
    return "\n".join(out) if out else f"{va} กับ {vb} ไม่มีความแตกต่าง"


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
