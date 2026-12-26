"""Turns lgogdownloader's game details into per-file state by comparing them with the disk.

The path logic mirrors gameDetails::makeFilepath in lgogdownloader, because its cache and JSON
output don't include local paths.
"""
import hashlib
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from . import bus, config, db, settings

MIB = 1 << 20
SIZE_SLACK = 2 * MIB  # GOG's API rounds file sizes to whole MiB
SLUG_RE = re.compile(r"[A-Za-z0-9_.\-]+")
NODES = (("installers", "installer"), ("extras", "extra"), ("patches", "patch"), ("languagepacks", "langpack"))
KIND_BITS = {1: "bi", 2: "be", 4: "bp", 8: "bl", 16: "di", 32: "de", 64: "dp", 128: "dl"}
CUSTOM_RE = re.compile(r"^(serials(_.+)?\.txt|changelog_.+\.html|logo_.+\.jpg|icon_.+\.png|"
                       r"product_.+\.json|game-details\.json)$")
LEFTOVER_RE = re.compile(r"\.old$")


def valid_slug(slug):
    return bool(slug) and SLUG_RE.fullmatch(slug) is not None and slug not in (".", "..")


# ---------------------------------------------------------------- paths

def _stripped(text):
    return "".join(c for c in text if c.isascii() and (c.isalnum() or c in " -_.()[]{}"))


def _platform_name(bits):
    for code, bit, _ in settings.PLATFORMS:
        if bits & bit:
            return code
    return ""


def _expand(template, *, slug, title, platform, dlc_slug="", dlc_title="", version=""):
    first = "" if not slug else ("0" if slug[0].isdigit() else slug[0])
    values = {"gamename": slug, "gamename_firstletter": first, "title": title,
              "title_stripped": _stripped(title), "dlcname": dlc_slug, "dlc_title": dlc_title,
              "dlc_title_stripped": _stripped(dlc_title), "platform": platform, "version": version}
    for key, value in values.items():
        template = template.replace(f"%{key}%", value)
    return re.sub(r"/+", "/", template)


def file_relpath(f, conf):
    sub = {"installer": conf["subdir_installers"], "extra": conf["subdir_extras"],
           "patch": conf["subdir_patches"], "langpack": conf["subdir_language_packs"]}[f["type"]]
    if f["dlc"]:
        sub = conf["subdir_dlc"] + "/" + sub
    template = f"{conf['subdir_game']}/{sub}/{f['name_on_disk']}"
    platform = _platform_name(f["platform"])
    if not platform and "%gamename%/%platform%" not in template:
        platform = "no_platform"
    path = _expand(template, slug=f["base_slug"], title=f["base_title"], platform=platform,
                   dlc_slug=f["owner"] if f["dlc"] else "", dlc_title=f["owner_title"] if f["dlc"] else "",
                   version=f["version"])
    return path.strip("/")


def _inside(rel):
    """Absolute path for a relative one, or None if it leaves the download folder."""
    if not rel or rel.startswith("/") or ".." in Path(rel).parts:
        return None
    target = config.DOWNLOAD_DIR / rel
    real = Path(os.path.realpath(target.parent)) / target.name
    try:
        real.relative_to(config.DOWNLOAD_DIR)
    except ValueError:
        return None
    return target


def game_roots(slug, title, conf):
    """Folders belonging to one game. %platform% in the game folder yields several."""
    roots = []
    for platform in ("windows", "mac", "linux", "no_platform", ""):
        rel = _expand(conf["subdir_game"], slug=slug, title=title, platform=platform).strip("/")
        path = _inside(rel)
        if path and path != config.DOWNLOAD_DIR and path not in roots:
            roots.append(path)
    return roots


# ---------------------------------------------------------------- files

def flatten(details):
    """Every file GOG offers for a game, DLC included."""
    out = []

    def walk(node, dlc):
        for group, kind in NODES:
            for f in node.get(group) or []:
                name = (f.get("path") or "").rsplit("/", 1)[-1]
                if not name or name in (".", "..") or "\x00" in name:
                    continue
                owner = node["gamename"]
                try:
                    size = int(f.get("size") or 0)
                except ValueError:
                    size = 0
                out.append({
                    "key": f"{owner}/{kind}/{f.get('id')}", "id": str(f.get("id")), "type": kind,
                    "code": ("d" if dlc else "b") + {"installer": "i", "extra": "e", "patch": "p", "langpack": "l"}[kind],
                    "label": f.get("name") or name, "name_on_disk": name, "size": size, "dlc": dlc,
                    "platform": int(f.get("platform") or 0), "language": int(f.get("language") or 0),
                    "version": f.get("version") or "", "owner": owner, "owner_title": node.get("title") or owner,
                    "base_slug": details["gamename"], "base_title": details.get("title") or details["gamename"],
                })
        for child in node.get("dlcs") or []:
            if child.get("gamename"):
                walk(child, True)

    walk(details, False)
    return out


def _score(f, flt):
    score = 0
    for mode, chosen, bits, field in (
            ("platform_mode", "platforms", settings.PLATFORM_BITS, "platform"),
            ("language_mode", "languages", settings.LANGUAGE_BITS, "language")):
        if flt[mode] == "first":
            for i, code in enumerate(flt[chosen]):
                if f[field] & bits[code]:
                    score += i
                    break
    return score


def mark_wanted(files, flt, skips=()):
    """Same selection lgogdownloader makes from --platform/--language/--include."""
    pbits = sum(settings.PLATFORM_BITS[p] for p in flt["platforms"])
    lbits = sum(settings.LANGUAGE_BITS[l] for l in flt["languages"])
    groups = {}
    for f in files:
        f["skipped"] = f["key"] in skips
        f["wanted"] = f["code"] in flt["include"] and (
            f["type"] == "extra" or bool(f["platform"] & pbits and f["language"] & lbits))
        if f["wanted"] and f["type"] != "extra":
            groups.setdefault((f["owner"], f["type"]), []).append(f)
    for group in groups.values():
        scores = [_score(f, flt) for f in group]
        best = min(scores)
        for f, s in zip(group, scores):
            f["wanted"] = s == best
    for f in files:
        f["wanted"] = f["wanted"] and not f["skipped"]


def _xml_size(owner, name):
    try:
        root = ET.parse(config.LGOG_XML / owner / (name + ".xml")).getroot()
        return int(root.get("total_size") or 0)
    except (OSError, ET.ParseError, ValueError):
        return 0


def _local_state(f, stat, rec):
    """ok, partial, changed (an older release under the same name) or missing."""
    if stat is None:
        return "missing"
    size = stat.st_size
    same_release = rec and rec["path"] == f["path"] and rec["size"] == size
    if same_release:
        api_moved = rec["api_size"] != f["size"] or rec["version"] != f["version"]
        return "changed" if api_moved else "ok"
    exact = _xml_size(f["owner"], f["name_on_disk"])
    if exact:
        return "ok" if size == exact else "partial"
    if not f["size"] or abs(size - f["size"]) < min(SIZE_SLACK, max(f["size"], 1)):
        return "ok" if size else "partial"
    return "partial"


def _signature(flt, skips):
    return hashlib.sha1(json.dumps([flt, sorted(skips)], sort_keys=True).encode()).hexdigest()


def load(slug):
    g = db.one("SELECT * FROM games WHERE slug=?", slug)
    if not g:
        return None
    g["details"] = json.loads(g["details"] or "{}")
    g["overrides"] = json.loads(g["overrides"]) if g["overrides"] else None
    g["skips"] = json.loads(g["skips"] or "[]")
    g["summary"] = json.loads(g["summary"]) if g["summary"] else None
    return g


def inspect(g, conf=None):
    """Compare one loaded game with the disk. Returns (files, local-only files, status)."""
    conf = conf or settings.get()
    flt = settings.effective_filter(g["overrides"])
    if not g["details"].get("gamename"):
        return [], [], "unavailable"
    files = flatten(g["details"])
    mark_wanted(files, flt, g["skips"])
    records = {r["key"]: r for r in db.rows("SELECT * FROM records WHERE slug=?", g["slug"])}

    found = {}
    for root in game_roots(g["slug"], g["title"], conf):
        for folder, _, names in os.walk(root):
            for name in names:
                p = Path(folder) / name
                try:
                    st = p.lstat()
                except OSError:
                    continue
                if p.is_file() and not p.is_symlink():
                    found[p.relative_to(config.DOWNLOAD_DIR).as_posix()] = st

    known = set()
    for f in files:
        f["path"] = file_relpath(f, conf)
        rec = records.get(f["key"])
        st = found.get(f["path"])
        known.add(f["path"])
        f["state"] = _local_state(f, st, rec)
        f["local_size"] = st.st_size if st else 0
        f["mtime"] = st.st_mtime if st else None
        f["had_version"] = rec["version"] if rec else None
        f["verify"] = rec["verify"] if rec else None
        f["verified_at"] = rec["verified_at"] if rec else None

    others = []
    for path, st in sorted(found.items()):
        if path in known:
            continue
        kind = "companion" if CUSTOM_RE.match(path.rsplit("/", 1)[-1]) else "old"
        others.append({"path": path, "size": st.st_size, "mtime": st.st_mtime, "kind": kind})
    return files, others, _status(g, files, others, records, found, _signature(flt, g["skips"]))


def _status(g, files, others, records, found, sig):
    wanted = [f for f in files if f["wanted"]]
    if not wanted:
        return "unavailable"
    lacking = [f for f in wanted if f["state"] != "ok"]
    if not lacking:
        return "current"
    old = [o for o in others if o["kind"] == "old"]
    # A release replaced one we have: same name but different content, a recorded file whose
    # remote name moved on, or an old installer sitting where the new one belongs.
    for f in lacking:
        if f["state"] == "changed":
            return "update"
        rec = records.get(f["key"])
        if rec and rec["path"] != f["path"] and rec["path"] in found:
            return "update"
        if f["state"] == "missing" and f["type"] == "installer":
            folder, ext = os.path.split(f["path"])[0], os.path.splitext(f["path"])[1]
            if any(os.path.split(o["path"])[0] == folder and
                   os.path.splitext(LEFTOVER_RE.sub("", o["path"]))[1] == ext for o in old):
                return "update"
    # GOG added files to a game that was complete under the same choices.
    if g["complete_sig"] == sig and records and all(r["path"] in found for r in records.values()):
        return "update"
    return "partial" if any(f["state"] in ("ok", "partial") for f in wanted) else "none"


def rescan(slug, record_complete=False, announce=True):
    """Recompute and store a game's summary. With record_complete, remember finished files."""
    g = load(slug)
    if not g:
        return None
    files, others, status = inspect(g)
    if record_complete:
        now = time.time()
        for f in files:
            if f["state"] == "ok":
                db.run("INSERT INTO records(slug,key,path,size,api_size,version,completed_at) VALUES(?,?,?,?,?,?,?) "
                       "ON CONFLICT(slug,key) DO UPDATE SET path=excluded.path, size=excluded.size, "
                       "api_size=excluded.api_size, version=excluded.version, "
                       "completed_at=CASE WHEN records.path=excluded.path AND records.size=excluded.size "
                       "THEN records.completed_at ELSE excluded.completed_at END, "
                       "verify=CASE WHEN records.path=excluded.path AND records.size=excluded.size THEN records.verify END",
                       slug, f["key"], f["path"], f["local_size"], f["size"], f["version"], now)
        files, others, status = inspect(g)
    if status == "current":
        sig = _signature(settings.effective_filter(g["overrides"]), g["skips"])
        db.run("UPDATE games SET complete_at=COALESCE(complete_at,?), complete_sig=? WHERE slug=?",
               time.time(), sig, slug)
    summary = summarise(files, others, status)
    if summary != g["summary"]:
        db.run("UPDATE games SET summary=? WHERE slug=?", json.dumps(summary), slug)
        if announce:
            bus.publish("game", slug=slug)
    return summary


def summarise(files, others, status):
    wanted = [f for f in files if f["wanted"]]
    main = next((f for f in wanted if f["code"] == "bi" and f["version"]), None) or \
        next((f for f in files if f["code"] == "bi" and f["version"]), None)
    platforms = languages = 0
    for f in files:
        if f["code"] == "bi":
            platforms |= f["platform"]
            languages |= f["language"]
    times = [f["mtime"] for f in files if f["mtime"]]
    return {
        "status": status, "size": sum(f["size"] for f in wanted),
        "missing": sum(max(0, f["size"] - (f["local_size"] if f["state"] == "partial" else 0))
                       for f in wanted if f["state"] != "ok"),
        "local": sum(f["local_size"] for f in files) + sum(o["size"] for o in others),
        "old": sum(o["size"] for o in others if o["kind"] == "old"),
        "old_count": sum(o["kind"] == "old" for o in others),
        "wanted": len(wanted), "have": sum(f["state"] == "ok" for f in wanted),
        "version": main["version"] if main else "",
        "platforms": [c for c, b, _ in settings.PLATFORMS if platforms & b],
        "languages": [c for c, b, _ in settings.LANGUAGES if languages & b],
        "dlc": len({f["owner"] for f in files if f["dlc"]}),
        "damaged": sum(f["verify"] in ("MD5", "FS") and f["state"] != "missing" for f in files),
        "names": " ".join(dict.fromkeys(f["name_on_disk"] for f in files))[:4000],
        "local_at": max(times) if times else None,
    }


def rescan_all(progress=None):
    slugs = [r["slug"] for r in db.rows("SELECT slug FROM games WHERE owned=1")]
    for i, slug in enumerate(slugs):
        rescan(slug, announce=False)
        if progress:
            progress(i + 1, len(slugs))
    bus.publish("library")


# ---------------------------------------------------------------- import from lgogdownloader

def store_details(details):
    """Save fresh details for one game. Returns a description of what changed, if anything."""
    slug = details.get("gamename")
    if not valid_slug(slug):
        return None
    old = load(slug)
    title = details.get("title") or slug
    blob = json.dumps(details, separators=(",", ":"))
    if not old:
        db.run("INSERT INTO games(slug,product_id,title,details,first_seen) VALUES(?,?,?,?,?)",
               slug, details.get("product_id"), title, blob, time.time())
        return "new"
    # A failed request can leave a game without files; keep what we knew rather than losing it.
    if not flatten(details) and old["details"] and flatten(old["details"]):
        return None
    if old["details"] == details:
        db.run("UPDATE games SET owned=1 WHERE slug=?", slug)
        return None
    before = {f["key"]: (f["version"], f["name_on_disk"]) for f in flatten(old["details"])} if old["details"] else {}
    after = {f["key"]: (f["version"], f["name_on_disk"]) for f in flatten(details)}
    changed = before != after
    db.run("UPDATE games SET product_id=?, title=?, details=?, owned=1, changed_at=CASE WHEN ? THEN ? ELSE changed_at END "
           "WHERE slug=?", details.get("product_id"), title, blob, changed, time.time(), slug)
    if not changed:
        return None
    ov = next((v for k, (v, _) in before.items() if "/installer/" in k and v), "")
    nv = next((v for k, (v, _) in after.items() if "/installer/" in k and v), "")
    return f"{ov} to {nv}" if ov and nv and ov != nv else "files changed"


def import_cache(listed):
    """Load gamedetails.json written by --update-cache. `listed` is slug -> (updates, is_new)."""
    data = json.loads((config.LGOG_CACHE / "gamedetails.json").read_text(encoding="utf-8"))
    first_run = not db.one("SELECT 1 FROM games")
    changes, seen = [], set()
    for details in data.get("games") or []:
        slug = details.get("gamename")
        if not valid_slug(slug):
            continue
        seen.add(slug)
        what = store_details(details)
        if what and not first_run:
            changes.append((slug, details.get("title") or slug, what))
    for slug, (updates, is_new) in listed.items():
        db.run("UPDATE games SET is_new=?, gog_flag=MAX(gog_flag, ?) WHERE slug=?", int(is_new), int(updates > 0), slug)
    # Only drop games that both sources agree are gone, so a flaky run never empties the library.
    if listed and seen:
        for r in db.rows("SELECT slug FROM games WHERE owned=1"):
            if r["slug"] not in seen and r["slug"] not in listed:
                db.run("UPDATE games SET owned=0 WHERE slug=?", r["slug"])
    return changes, len(seen)


def blacklist_patterns():
    """lgogdownloader blacklist entries (Perl regexes on the full path) for skipped files."""
    out, conf = [], settings.get()
    for r in db.rows("SELECT slug FROM games WHERE skips NOT IN ('[]','')"):
        g = load(r["slug"])
        for f in flatten(g["details"]):
            if f["key"] in g["skips"]:
                path = "/" + file_relpath(f, conf)
                out.append(re.sub(r"([^A-Za-z0-9_/\- ])", r"\\\1", path) + "$")
    return out


# ---------------------------------------------------------------- disk housekeeping

def delete_paths(slug, paths):
    """Delete files that inspect() attributes to this game. Returns bytes freed."""
    g = load(slug)
    if not g:
        raise KeyError(slug)
    files, others, _ = inspect(g)
    allowed = {f["path"]: f["local_size"] for f in files if f["state"] != "missing"}
    allowed.update({o["path"]: o["size"] for o in others})
    freed = 0
    for rel in dict.fromkeys(paths):
        target = _inside(rel)
        if rel not in allowed or target is None:
            raise ValueError(f"{rel} isn't one of this game's files.")
        target.unlink(missing_ok=True)
        freed += allowed[rel]
        db.run("DELETE FROM records WHERE slug=? AND path=?", slug, rel)
        _prune(target.parent, game_roots(slug, g["title"], settings.get()))
    if any(o["path"] in paths for o in files if o["state"] != "missing"):
        # Removing wanted files is a choice, not an update waiting to happen.
        db.run("UPDATE games SET complete_at=NULL, complete_sig=NULL WHERE slug=?", slug)
    rescan(slug)
    return freed


def _prune(folder, roots):
    while any(folder == r or r in folder.parents for r in roots):
        try:
            folder.rmdir()
        except OSError:
            return
        folder = folder.parent


def delete_old(slug):
    g = load(slug)
    _, others, _ = inspect(g)
    old = [o["path"] for o in others if o["kind"] == "old"]
    return delete_paths(slug, old) if old else 0


def local_file(slug, rel):
    g = load(slug)
    target = _inside(rel)
    if not g or target is None or target.is_symlink() or not target.is_file():
        return None
    return target if any(r in target.parents for r in game_roots(slug, g["title"], settings.get())) else None


def unclaimed():
    """Top-level folders in the download directory that match no owned game."""
    conf = settings.get()
    claimed = set()
    for r in db.rows("SELECT slug,title FROM games WHERE owned=1"):
        for root in game_roots(r["slug"], r["title"], conf):
            claimed.add(root.relative_to(config.DOWNLOAD_DIR).parts[0])
    out = []
    try:
        entries = list(os.scandir(config.DOWNLOAD_DIR))
    except OSError:
        return out
    for e in entries:
        if e.name in claimed or e.name.startswith(".") or e.name == "lost+found":
            continue
        size = 0
        if e.is_dir(follow_symlinks=False):
            for folder, _, names in os.walk(e.path):
                for n in names:
                    try:
                        size += os.lstat(os.path.join(folder, n)).st_size
                    except OSError:
                        pass
        else:
            size = e.stat(follow_symlinks=False).st_size
        out.append({"name": e.name, "size": size})
    return sorted(out, key=lambda x: -x["size"])
