#!/usr/bin/env python3
"""Stand-in for lgogdownloader used by DEMO=1 and the tests.

Prints what the real program prints (formats copied from its source) for a fixed catalogue, and
creates sparse files, so large "downloads" take no disk space. It never contacts GOG.
"""
import argparse
import hashlib
import json
import os
import random
import re
import signal
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
CONF = Path(os.environ.get("XDG_CONFIG_HOME", "/config")) / "lgogdownloader"
CACHE = Path(os.environ.get("XDG_CACHE_HOME", "/config/cache")) / "lgogdownloader"
STATE = CONF / "demo-state.json"
SPEED = float(os.environ.get("DEMO_SPEED", "140")) * (1 << 20)
MIB = 1 << 20
PBIT = {"windows": 1, "mac": 2, "osx": 2, "linux": 4}
LANGS = "en de fr pl ru cn cz es hu it jp tr pt ko nl sv no da fi br sk bl uk es_mx ar ro he th".split()
ALIAS = {"cs": "cz", "zh": "cn", "ja": "jp", "pt-BR": "br", "pt_BR": "br", "bg": "bl", "es-MX": "es_mx", "es_mx": "es_mx"}
CODES = {"bi": 1, "be": 2, "bp": 4, "bl": 8, "di": 16, "de": 32, "dp": 64, "dl": 128}


def state():
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {"release": 0}


def digest(text):
    return int(hashlib.md5(text.encode()).hexdigest(), 16)


def bumped(slug, release):
    """Which games have a newer release out, per simulated release round."""
    return sum(1 for r in range(1, release + 1) if digest(f"{slug}:{r}") % 100 < 14)


def exact_size(rounded, name):
    return max(1, rounded - digest(name) % (MIB - 1)) if rounded else 4096


def catalogue():
    release = state()["release"]
    out = []

    def node(p, base):
        slug = p["slug"]
        n = {"gamename": slug, "gamename_basegame": base["slug"] if base else "", "product_id": str(p["id"]),
             "title": p["title"], "title_basegame": base["title"] if base else "", "icon": "https:" + (p["icon"] or ""),
             "serials": f"DEMO-{digest(slug) % 10**8:08d}\n" if digest(slug) % 9 == 0 else "", "changelog": p["changelog"]}
        bump = bumped((base or p)["slug"], release)
        for group, key, kind in (("installers", "installers", 1), ("patches", "patches", 4),
                                 ("language_packs", "languagepacks", 8), ("bonus_content", "extras", 2)):
            files = []
            for item in p["downloads"].get(group, []):
                version = item.get("version") or ("1.0" if kind != 2 else "")
                if bump and kind == 1:
                    version = f"{version}.{bump}"
                lang = ALIAS.get(item.get("language"), item.get("language"))
                for i, f in enumerate(item["files"]):
                    osname = item.get("os") or "windows"
                    clean = re.sub(r"[^A-Za-z0-9.]+", "_", version)
                    build = digest(slug + version) % 90000 + 10000
                    suffix = "" if lang in ("en", None) else f"_{lang}"
                    if kind == 2:
                        name = re.sub(r"[^a-z0-9]+", "_", f"{slug}_{item['name']}".lower()).strip("_") + ".zip"
                    else:
                        ext = {"windows": ".exe" if i == 0 else f"-{i}.bin", "mac": ".pkg", "osx": ".pkg", "linux": ".sh"}[osname]
                        name = f"{'setup' if kind == 1 else 'patch'}_{slug}{suffix}_{clean}_({build}){ext}"
                    bit = 1 << LANGS.index(lang) if lang in LANGS else 1
                    files.append({
                        "updated": 0, "id": str(f["id"]), "name": item["name"], "path": f"/{slug}/{name}", "size": str(f["size"]),
                        "platform": 1 if kind == 2 else PBIT[osname], "language": 1 if kind == 2 else bit, "silent": 0,
                        "gamename": slug, "title": p["title"], "gamename_basegame": n["gamename_basegame"],
                        "title_basegame": n["title_basegame"], "type": kind << 4 if base else kind,
                        "galaxy_downlink_json_url": "", **({"version": version} if version else {})})
            merged = {}
            for f in files:
                if f["path"] in merged:
                    merged[f["path"]]["language"] |= f["language"]
                else:
                    merged[f["path"]] = f
            if merged:
                n[key] = list(merged.values())
        dlcs = [node(d, p) for d in p.get("dlcs", [])]
        if dlcs:
            n["dlcs"] = dlcs
        return n

    for p in json.loads((HERE / "catalog.json").read_text()):
        out.append(node(p, None))
    return sorted(out, key=lambda g: g["gamename"])


def config_file():
    conf = {}
    try:
        for line in (CONF / "config.cfg").read_text().splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                conf[k.strip()] = v.strip()
    except OSError:
        pass
    return conf


def err(text, end="\n"):
    sys.stderr.write(text + end)
    sys.stderr.flush()


def out(text, end="\n"):
    sys.stdout.write(text + end)
    sys.stdout.flush()


def stamp(text):
    return time.strftime("%Y-%b-%d %H:%M:%S ") + text


def logged_in():
    return (CONF / "cookies.txt").exists() and (CONF / "galaxy_tokens.json").exists()


def do_login(browser):
    if not sys.stdin.isatty():
        (CONF / "cookies.txt").unlink(missing_ok=True)
        err("Unable to read email and password")
        return 1
    if browser:
        err("Login using browser at the following url")
        err("https://auth.gog.com/auth?client_id=46899977096215655&redirect_uri=https%3A%2F%2Fembed.gog.com%2Fon_login_success"
            "%3Forigin%3Dclient&response_type=code&layout=default&brand=gog\n")
        err("Copy & paste the full url from your browser here after login is complete")
        err("URL: ", "")
        ok = "code=" in sys.stdin.readline()
    else:
        err("Email: ", "")
        sys.stdin.readline()
        err("Password: ", "")
        password = sys.stdin.readline().strip()
        err("")
        time.sleep(0.6)
        ok = password != "wrong"
        if ok:
            err("Security code: ", "")
            code = sys.stdin.readline().strip()
            if len(code) != 4:
                err("Security code must be 4 characters long")
                return 1
    if not ok:
        out("Failed to get auth code")
        err("Galaxy: Login failed")
        return 1
    (CONF / "cookies.txt").write_text("demo\n")
    (CONF / "galaxy_tokens.json").write_text("{}\n")
    err("Galaxy: Login successful")
    err("HTTP: Login successful")
    return 0


def steps(label, total, delay):
    for i in range(1, total + 1):
        err(f"\x1b[K{label} {i} / {total}\r", "")
        time.sleep(delay)
    err("")


def pick(args, conf):
    """(details, wanted files with relative paths) using the manager's own selection code."""
    from app import library, settings

    def options(value, bits, all_value):
        if value == "all":
            return list(all_value), "all"
        return re.split(r"[+,]", value), "first" if "," in value else "all"
    platforms, pm = options(args.platform or conf.get("platform", "windows"), None, settings.PLATFORM_BITS)
    languages, lm = options(args.language or conf.get("language", "en"), None, settings.LANGUAGE_BITS)
    include = args.include or conf.get("include", "all")
    flt = {"platforms": platforms, "platform_mode": pm, "languages": languages, "language_mode": lm,
           "include": list(CODES) if include == "all" else include.split(",")}
    sub = {f"subdir_{k}": conf.get(f"subdir-{k.replace('_', '-')}", d) for k, d in (
        ("game", "%gamename%"), ("installers", ""), ("extras", "extras"), ("patches", "patches"),
        ("language_packs", "languagepacks"), ("dlc", "dlc/%dlcname%"))}
    black = [re.compile(l[3:]) for l in ((CONF / "blacklist.txt").read_text().splitlines()
             if (CONF / "blacklist.txt").exists() else []) if l.startswith("Rp ")]
    for g in catalogue():
        if args.game and not re.search(args.game, g["gamename"]):
            continue
        files = library.flatten(g)
        library.mark_wanted(files, flt)
        for f in files:
            f["path"] = library.file_relpath(f, sub)
        yield g, [f for f in files if f["wanted"] and not any(b.search("/" + f["path"]) for b in black)]


def save_xml(f, size):
    d = CACHE / "xml" / f["owner"]
    d.mkdir(parents=True, exist_ok=True)
    (d / (f["name_on_disk"] + ".xml")).write_text(
        f'<file name="{f["name_on_disk"]}" chunks="1" total_size="{size}" md5="{hashlib.md5(f["name_on_disk"].encode()).hexdigest()}"/>')


def download(files, root, threads):
    todo = []
    for f in files:
        size, path = exact_size(f["size"], f["name_on_disk"]), root / f["path"]
        if path.exists() and path.stat().st_size == size:
            save_xml(f, size)
            out(stamp(f"[Thread #0] Skipping complete file: {f['name_on_disk']}"))
        else:
            todo.append((f, path, size))
    out(f"Total size: {sum(f['size'] for f in files) / 2**30:.2f} GiB")
    active = {}
    while todo or active:
        for t in range(threads):
            if t not in active and todo:
                f, path, size = todo.pop(0)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
                save_xml(f, size)
                active[t] = [f, path, size, path.stat().st_size]
        time.sleep(0.25)
        out("\x1b[J\r", "")
        lines, share = [], SPEED / max(1, len(active))
        for t, item in list(active.items()):
            f, path, size, done = item
            rate = share * random.uniform(0.75, 1.25)
            done = min(size, int(done + rate * 0.25))
            os.truncate(path, done)
            item[3] = done
            if done >= size:
                out(stamp(f"[Thread #{t}] Download complete: {f['name_on_disk']} (@ {rate / MIB:.2f}MiB/s)"))
                del active[t]
                continue
            eta = int((size - done) / rate)
            lines += [f"#{t} {f['name_on_disk']}",
                      f"{done / size * 100:3.0f}% [{'=' * int(26 * done / size):26}] {done / MIB:.2f}/{size / MIB:.2f}MiB @ "
                      f"{rate / MIB:.2f}MiB/s ETA: {eta // 60}m {eta % 60:02d}s"]
        lines.append(f"Total: {SPEED / MIB:.2f}MiB/s | Remaining: {len(todo)}")
        out("".join(l + "\n" for l in lines) + f"\x1b[{len(lines)}A\r", "")
    out(stamp("[Thread #0] Finished all tasks"))


def main():
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    ap = argparse.ArgumentParser(allow_abbrev=False)
    for flag in ("version", "login", "browser-login", "check-login-status", "update-cache", "download", "repair",
                 "status", "no-fast-status-check", "no-platform-detection"):
        ap.add_argument("--" + flag, action="store_true")
    for opt in ("list", "exclude", "game", "platform", "language", "include", "download-file"):
        ap.add_argument("--" + opt)
    a = ap.parse_args()
    conf = config_file()
    if a.version:
        out("LGOGDownloader 3.21 (demo)")
        return 0
    if a.login or a.browser_login:
        return do_login(a.browser_login)
    if a.check_login_status:
        out("Login status: " + ("Logged in" if logged_in() else "Not logged in"))
        return 0 if logged_in() else 1
    if not logged_in():
        return do_login(False)
    quick = float(os.environ.get("DEMO_DELAY", "0.03"))
    if a.update_cache:
        games = catalogue()
        steps("Getting product data", 2, quick * 5)
        steps("Getting game names", len(games), quick / 3)
        steps("Getting game info", len(games), quick)
        CACHE.mkdir(parents=True, exist_ok=True)
        (CACHE / "gamedetails.json").write_text(json.dumps(
            {"gamedetails-cache-version": 7, "date": time.strftime("%Y%m%dT%H%M%S"), "games": games}))
        return 0
    if a.list == "games":
        steps("Getting product data", 2, quick * 5)
        rel = state()["release"]
        for g in catalogue():
            slug = g["gamename"]
            if bumped(slug, rel):
                out(f"\x1b[32m{slug} [1]\x1b[0m")
            elif digest(slug) % 23 == 0:
                out(f"\x1b[01;34m{slug}\x1b[0m")
            else:
                out(slug)
        return 0
    if a.list == "json":
        out(json.dumps([g for g in catalogue() if re.search(a.game or "", g["gamename"])], indent=1))
        return 0
    root = Path(conf.get("directory", "."))
    if a.download_file:
        ids = {tuple(i.split("/")) for i in a.download_file.split(",")}
        files = []
        for g in catalogue():
            from app import library
            for f in library.flatten(g):
                if (g["gamename"], *([f["owner"]] if f["dlc"] else []), f["id"]) in ids:
                    f["path"] = library.file_relpath(f, {f"subdir_{k}": conf.get(f"subdir-{k.replace('_', '-')}", "") for k in
                                                         ("game", "installers", "extras", "patches", "language_packs", "dlc")})
                    files.append(f)
        for f in files:
            out(f"Downloading: {root / f['path']}")
            download([f], root, 1)
        return 0
    picked = list(pick(a, conf))
    if a.status:
        for _, files in picked:
            for f in files:
                path = root / f["path"]
                time.sleep(0.15)
                if not path.exists():
                    out(f"ND {f['owner']} {f['name_on_disk']}")
                else:
                    good = path.stat().st_size == exact_size(f["size"], f["name_on_disk"]) and \
                        not (path.parent / (path.name + ".damaged")).exists() and f["name_on_disk"] not in state().get("damaged", [])
                    h = hashlib.md5(f["name_on_disk"].encode()).hexdigest()
                    out(f"{'OK' if good else 'MD5'} {f['owner']} {f['name_on_disk']} {path.stat().st_size} {h}")
        return 0
    if a.repair:
        for _, files in picked:
            for f in files:
                out(f"Repairing file {root / f['path']}")
                for i in range(6):
                    out(f"\x1b[0K\rChunk {i} (10485760 bytes): OK\r", "")
                    time.sleep(quick)
                out("")
            download([f for f in files if not (root / f["path"]).exists()], root, 1)
        s = state()
        s["damaged"] = []
        STATE.write_text(json.dumps(s))
        return 0
    if a.download:
        for _, files in picked:
            download(files, root, int(conf.get("threads", 4)))
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
