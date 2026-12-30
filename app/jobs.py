"""The queue: one worker thread runs jobs in order, because lgogdownloader sessions can't overlap.

Pausing stops the current process and puts its job back at the front; lgogdownloader resumes
partial files, so nothing is downloaded twice.
"""
import json
import re
import shutil
import threading
import time
import traceback
import urllib.request

from . import bus, config, db, lgog, library, settings

TYPES = {"refresh", "watch", "refresh_game", "download", "files", "verify", "repair"}
wake = threading.Event()
_stop = {"job": None, "why": None}
_live = {"job": None, "progress": None}
_guard = threading.Lock()


def paused():
    return bool(db.kv_get("paused", False))


def public(row):
    row = dict(row)
    row["params"] = json.loads(row["params"] or "{}")
    if row["id"] == _live["job"]:
        row["progress"] = _live["progress"]
    return row


def listing():
    active = db.rows("SELECT * FROM jobs WHERE state IN ('running','queued') ORDER BY state='running' DESC, position")
    recent = db.rows("SELECT * FROM jobs WHERE state NOT IN ('running','queued') ORDER BY finished DESC LIMIT 60")
    return {"paused": paused(), "active": [public(r) for r in active], "recent": [public(r) for r in recent],
            "waiting_for_window": _waiting_for_window()}


def _waiting_for_window():
    s = settings.get()
    if not s["window_enabled"] or in_window(s):
        return False
    job = db.one("SELECT trigger, type FROM jobs WHERE state='queued' AND trigger='auto' LIMIT 1")
    return bool(job)


def in_window(s, now=None):
    if not s["window_enabled"]:
        return True
    cur = now or time.strftime("%H:%M")
    start, end = s["window_start"], s["window_end"]
    if start == end:
        return True
    return start <= cur < end if start < end else (cur >= start or cur < end)


def enqueue(kind, slug=None, title="", params=None, trigger="manual", front=False):
    assert kind in TYPES
    params = params or {}
    with _guard:
        same = db.rows("SELECT * FROM jobs WHERE state='queued' AND type=? AND slug IS ?", kind, slug)
        for job in same:
            if json.loads(job["params"] or "{}") == params:
                if trigger == "manual" and job["trigger"] == "auto":
                    db.run("UPDATE jobs SET trigger='manual' WHERE id=?", job["id"])
                return job["id"]
        edge = db.one("SELECT MIN(position) lo, MAX(position) hi FROM jobs WHERE state='queued'")
        pos = (edge["lo"] or 0) - 1 if front else (edge["hi"] or 0) + 1
        job_id = db.run("INSERT INTO jobs(type,slug,title,params,state,position,trigger,created) VALUES(?,?,?,?,?,?,?,?)",
                        kind, slug, title, json.dumps(params), "queued", pos, trigger, time.time()).lastrowid
    bus.publish("jobs")
    wake.set()
    return job_id


def set_paused(value):
    db.kv_set("paused", bool(value))
    if value:
        _request_stop("pause")
    wake.set()
    bus.publish("jobs")


def _request_stop(why, job_id=None):
    with _guard:
        if _live["job"] and (job_id is None or job_id == _live["job"]):
            _stop.update(job=_live["job"], why=why)
            return True
    return False


def cancel(job_id):
    if _request_stop("cancel", job_id):
        return
    db.run("UPDATE jobs SET state='cancelled', finished=? WHERE id=? AND state='queued'", time.time(), job_id)
    bus.publish("jobs")


def cancel_queued():
    db.run("UPDATE jobs SET state='cancelled', finished=? WHERE state='queued'", time.time())
    bus.publish("jobs")


def move(job_id, before_id=None):
    """Place a queued job before another one, or last when before_id is None."""
    with _guard:
        ids = [r["id"] for r in db.rows("SELECT id FROM jobs WHERE state='queued' ORDER BY position")]
        if job_id not in ids or job_id == before_id:
            return
        ids.remove(job_id)
        ids.insert(ids.index(before_id) if before_id in ids else len(ids), job_id)
        for i, jid in enumerate(ids):
            db.run("UPDATE jobs SET position=? WHERE id=?", i + 1, jid)
    bus.publish("jobs")


def retry(job_id):
    job = db.one("SELECT * FROM jobs WHERE id=?", job_id)
    if job and job["state"] in ("failed", "cancelled"):
        enqueue(job["type"], job["slug"], job["title"], json.loads(job["params"] or "{}"))


def clear_history():
    for r in db.rows("SELECT id FROM jobs WHERE state NOT IN ('running','queued')"):
        log_path(r["id"]).unlink(missing_ok=True)
    db.run("DELETE FROM jobs WHERE state NOT IN ('running','queued')")
    bus.publish("jobs")


def log_path(job_id):
    return config.LOG_DIR / f"job-{int(job_id)}.log"


# ---------------------------------------------------------------- worker

class JobFailed(Exception):
    pass


def start():
    # Whatever was running when the container stopped goes back to the front of the queue.
    db.run("UPDATE jobs SET state='queued', position=position-100000 WHERE state='running'")
    threading.Thread(target=_loop, daemon=True, name="worker").start()


def _next():
    if paused():
        return None
    s = settings.get()
    for job in db.rows("SELECT * FROM jobs WHERE state='queued' ORDER BY position LIMIT 500"):
        if job["trigger"] == "auto" and job["type"] == "download" and not in_window(s):
            continue
        return job
    return None


def _loop():
    while True:
        try:
            job = _next()
            if job:
                _execute(job)
                continue
        except Exception:  # noqa: BLE001 - the worker must survive anything
            traceback.print_exc()
            time.sleep(5)
        wake.wait(20)
        wake.clear()


def _execute(job):
    jid = job["id"]
    with _guard:
        _live.update(job=jid, progress=None)
        _stop.update(job=None, why=None)
    db.run("UPDATE jobs SET state='running', started=?, message='' WHERE id=?", time.time(), jid)
    bus.publish("jobs")
    state, message = "done", ""
    ctx = Context(job)
    try:
        message = HANDLERS[job["type"]](ctx) or ""
    except lgog.Stopped:
        why = _stop["why"]
        state = "cancelled" if why == "cancel" else "queued"
    except lgog.NotLoggedIn:
        state, message = "failed", "GOG needs you to sign in again."
        bus.publish("login_needed")
    except JobFailed as exc:
        state, message = "failed", str(exc)
    except OSError as exc:
        state, message = "failed", f"{exc.strerror or exc}: {exc.filename or ''}".strip(": ")
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        state, message = "failed", f"Unexpected problem: {exc}"
    finally:
        ctx.close()
        with _guard:
            _live.update(job=None, progress=None)
    if job["slug"]:  # before the job counts as finished, so nobody sees it done with the old status
        try:
            library.rescan(job["slug"])
        except Exception:  # noqa: BLE001 - the job still has to end
            traceback.print_exc()
        bus.publish("game", slug=job["slug"])
    if state == "queued":
        db.run("UPDATE jobs SET state='queued', position=(SELECT COALESCE(MIN(position),0)-1 FROM jobs WHERE state='queued') "
               "WHERE id=?", jid)
    else:
        db.run("UPDATE jobs SET state=?, message=?, bytes=?, finished=? WHERE id=?",
               state, message, ctx.fetched, time.time(), jid)
    if state == "failed":
        db.event("problem", f"{job['title'] or 'Library check'}: {message}", job["slug"])
        notify(f"{job['title'] or 'Library check'} failed: {message}")
    _trim()
    bus.publish("jobs")


def _trim():
    old = db.rows("SELECT id FROM jobs WHERE state NOT IN ('running','queued') ORDER BY finished DESC LIMIT -1 OFFSET 300")
    for r in old:
        log_path(r["id"]).unlink(missing_ok=True)
        db.run("DELETE FROM jobs WHERE id=?", r["id"])


class Context:
    def __init__(self, job):
        self.job, self.slug = job, job["slug"]
        self.params = json.loads(job["params"] or "{}")
        self.fetched = 0
        self.log = open(log_path(job["id"]), "a", encoding="utf-8", errors="replace")
        self.parser = lgog.Parser()
        self._sent = 0.0
        self.extra = lambda: {}

    def close(self):
        self.log.close()

    def write(self, text):
        self.log.write(f"{time.strftime('%H:%M:%S')}  {text}\n")
        self.log.flush()

    def stopping(self):
        self.report()
        if self.job["type"] == "download" and self.job["trigger"] == "auto":
            if _stop["job"] != self.job["id"] and not in_window(settings.get()):
                _request_stop("window", self.job["id"])
        return _stop["job"] == self.job["id"]

    def report(self, force=False):
        now = time.time()
        if not force and now - self._sent < 0.9:
            return
        self._sent = now
        _live["progress"] = {**self.parser.snapshot(), **self.extra()}
        bus.publish("progress", id=self.job["id"], progress=_live["progress"])

    def run(self, args, raw=False):
        self.parser = lgog.Parser(raw)
        self.write("$ lgogdownloader " + " ".join(args))
        code, lines = lgog.session_run(args, on_line=None if raw else self.write, should_stop=self.stopping, parser=self.parser)
        if code != 0:
            self.write(f"lgogdownloader exited with code {code}")
        return code, lines


def _game(slug):
    g = library.load(slug)
    if not g or not library.valid_slug(slug):
        raise JobFailed("This game is no longer in the library.")
    return g


def _game_args(slug):
    return ["--game", "^" + re.escape(slug) + "$", "--no-platform-detection"]


def do_refresh(ctx):
    # GOG clears its "updated" flags once details are read, so collect them first.
    code, lines = ctx.run(["--list", "games", "--exclude", "d"])
    listed = lgog.parse_list(lines)
    if code != 0 or not listed:
        raise JobFailed("GOG didn't return your game list. The log has the details.")
    before = (config.LGOG_CACHE / "gamedetails.json")
    stamp = before.stat().st_mtime_ns if before.exists() else 0
    code, _ = ctx.run(["--update-cache"])
    if code != 0 or not before.exists() or before.stat().st_mtime_ns == stamp:
        raise JobFailed("lgogdownloader couldn't save the game details. The log has the details.")
    changes, count = library.import_cache(listed)
    library.rescan_all(lambda i, n: _progress_step(ctx, "Checking your files", i, n))
    db.kv_set("last_check", time.time())
    db.kv_set("last_watch", time.time())  # a full check covers the watched games too
    queued = queue_automatic({slug for slug, _, what in changes if what == "new"})
    from . import metadata, steam
    metadata.wake.set()
    steam.wake.set()
    bus.publish("library")
    _announce(changes, queued, "GOG library")
    waiting = sum(1 for r in db.rows("SELECT summary FROM games WHERE owned=1")
                  if r["summary"] and json.loads(r["summary"])["status"] == "update")
    return f"{count} games checked, {waiting} with updates to download"


def _progress_step(ctx, label, done, total):
    ctx.parser.step = {"label": label, "done": done, "total": total}
    if ctx.stopping():
        raise lgog.Stopped()


def queue_automatic(new_slugs=(), only=None):
    s = settings.get()
    n = 0
    for r in db.rows("SELECT slug,title,auto_update,summary FROM games WHERE owned=1 AND hidden=0 ORDER BY title"):
        status = json.loads(r["summary"])["status"] if r["summary"] else ""
        if only is not None and r["slug"] not in only:
            continue
        follow = s["auto_update"] if r["auto_update"] is None else bool(r["auto_update"])
        if (status == "update" and follow) or (r["slug"] in new_slugs and s["auto_new"] and status == "none"):
            enqueue("download", r["slug"], r["title"], trigger="auto")
            n += 1
    return n


def _refresh_details(ctx, slugs):
    """Read fresh details for some games in one run. Returns {slug: what changed or None}."""
    slugs = [s for s in slugs if library.valid_slug(s)]
    pattern = "^(" + "|".join(re.escape(s) for s in slugs) + ")$"
    code, lines = ctx.run(["--game", pattern, "--no-platform-detection", "--list", "json", "--platform", "all", "--language", "all", "--include", "all"],
                          raw=True)
    start = next((i for i, l in enumerate(lines) if l.startswith("[")), None)
    if start is None:
        return {}
    # stderr can interleave after the array, so decode only the first JSON value.
    try:
        data, _ = json.JSONDecoder().raw_decode("\n".join(lines[start:]))
    except ValueError:
        return {}
    return {d["gamename"]: library.store_details(d) for d in data or [] if d.get("gamename") in slugs}


def do_watch(ctx):
    """Check only the watched games, which is much quicker than reading the whole library."""
    games = {r["slug"]: r["title"] for r in db.rows("SELECT slug,title FROM games WHERE watched=1 AND owned=1 ORDER BY title")}
    if not games:
        return "No games are being watched"
    got = _refresh_details(ctx, list(games))
    if not got:
        raise JobFailed("GOG didn't return details for the watched games.")
    changes = [(slug, games[slug], what) for slug, what in got.items() if what]
    for slug in got:
        library.rescan(slug)
    db.kv_set("last_watch", time.time())
    _announce(changes, queue_automatic(only=set(got)), "Watched games")
    missed = len(games) - len(got)
    return (f"{len(got)} watched game{'s' if len(got) != 1 else ''} checked, {len(changes) or 'none'} changed"
            + (f", {missed} not returned by GOG" if missed else ""))


def _announce(changes, queued, label):
    for slug, title, what in changes:
        db.event("new" if what == "new" else "update",
                 f"{title} was added to your library" if what == "new" else f"{title} changed on GOG: {what}", slug)
    if changes:
        names = ", ".join(t for _, t, _ in changes[:6]) + (f" and {len(changes) - 6} more" if len(changes) > 6 else "")
        notify(f"{label}: {len(changes)} changed ({names})" + (f". Downloading {queued}." if queued else "."))


def do_refresh_game(ctx):
    _game(ctx.slug)
    if ctx.slug not in _refresh_details(ctx, [ctx.slug]):
        raise JobFailed("GOG didn't return details for this game.")
    return "Details are up to date"


def _need_space(missing):
    if config.DEMO:
        return  # demo files are sparse and take no space
    free = shutil.disk_usage(config.DOWNLOAD_DIR).free
    reserve = settings.get()["reserve_gb"] << 30
    if missing > free - reserve:
        raise JobFailed(f"Not enough disk space: {missing / 2**30:.1f} GB to download, "
                        f"{max(0, free) / 2**30:.1f} GB free and {reserve >> 30} GB kept in reserve.")


def _track(ctx, targets):
    """Overall progress measured on disk, which holds for every lgogdownloader mode."""
    paths = [(config.DOWNLOAD_DIR / f["path"], f["size"], f["state"] in ("ok", "partial")) for f in targets]
    started = time.time()

    def size_of(path, expected, trusted):
        try:
            st = path.stat()
        except OSError:
            return 0
        if not trusted and st.st_ctime < started - 2:
            return 0  # still the previous release, waiting to be replaced
        return min(st.st_size, expected)

    base = sum(size_of(*p) for p in paths)

    def extra():
        done = sum(size_of(*p) for p in paths)
        ctx.fetched = max(0, done - base)
        return {"bytes_done": done, "bytes_total": sum(p[1] for p in paths)}
    ctx.extra = extra


def _finish_download(ctx, targets):
    library.rescan(ctx.slug, record_complete=True)
    g = library.load(ctx.slug)
    files, _, _ = library.inspect(g)
    now = {f["key"]: f for f in files}
    return [f for f in targets if now.get(f["key"], {"state": "ok"})["state"] != "ok"]


def _problem(ctx, lacking):
    if ctx.parser.errors:
        return JobFailed("; ".join(dict.fromkeys(ctx.parser.errors[:3])))
    names = ", ".join(f["name_on_disk"] for f in lacking[:3]) + (f" and {len(lacking) - 3} more" if len(lacking) > 3 else "")
    return JobFailed(f"Didn't finish: {names}")


def _unchecked(slug):
    """New files on disk: an earlier check says nothing about them, so they go first in the next round."""
    db.run("UPDATE games SET checked_at=NULL, check_tried_at=NULL WHERE slug=?", slug)


def do_download(ctx):
    g = _game(ctx.slug)
    files, _, status = library.inspect(g)
    targets = [f for f in files if f["wanted"]]
    if not targets:
        raise JobFailed("No files match the platforms, languages and file types you chose for this game.")
    was_update = status == "update"
    before = g["summary"]["version"] if g["summary"] else ""
    _need_space(sum(max(0, f["size"] - (f["local_size"] if f["state"] == "partial" else 0))
                    for f in targets if f["state"] != "ok"))
    _track(ctx, targets)
    args = [*_game_args(ctx.slug), "--download", *settings.filter_args(settings.effective_filter(g["overrides"]))]
    ctx.run(args)
    result = ctx.parser
    ctx.extra()
    known = {f["name_on_disk"] for f in targets}
    lacking = _finish_download(ctx, targets)
    if lacking or set(result.completed) - known:
        # GOG may have published a newer release than the one we had details for.
        if _refresh_details(ctx, [ctx.slug]):
            files, _, _ = library.inspect(library.load(ctx.slug))
            lacking = _finish_download(ctx, [f for f in files if f["wanted"]])
    ctx.parser = result
    if lacking:
        raise _problem(ctx, lacking)
    db.run("UPDATE games SET gog_flag=0, is_new=0 WHERE slug=?", ctx.slug)
    if status != "current":
        _unchecked(ctx.slug)
    version = library.load(ctx.slug)["summary"]["version"]
    text = f"{g['title']} updated" if was_update else f"{g['title']} downloaded"
    if was_update and before and version:
        text += f" to {version}"
    freed = library.delete_old(ctx.slug) if settings.get()["delete_old"] else 0
    db.event("done", text, ctx.slug)
    if was_update or ctx.job["trigger"] == "auto":
        notify(text)
    return ("Updated" if was_update else "Downloaded") + (f", {freed / 2**30:.1f} GB of old files removed" if freed else "")


def do_files(ctx):
    g = _game(ctx.slug)
    files, _, _ = library.inspect(g)
    chosen = set(ctx.params.get("keys") or [])
    targets = [f for f in files if f["key"] in chosen]
    if not targets:
        raise JobFailed("Those files are no longer offered by GOG. Refresh the game and choose again.")
    _need_space(sum(f["size"] for f in targets if f["state"] != "ok"))
    _track(ctx, targets)
    ids = ",".join(f"{ctx.slug}/{f['owner'] + '/' if f['dlc'] else ''}{f['id']}" for f in targets)
    ctx.run(["--no-platform-detection", "--download-file", ids])
    ctx.extra()
    lacking = _finish_download(ctx, targets)
    if lacking:
        raise _problem(ctx, lacking)
    _unchecked(ctx.slug)
    db.event("done", f"{g['title']}: {len(targets)} chosen file{'s' if len(targets) != 1 else ''} downloaded", ctx.slug)
    return f"{len(targets)} file{'s' if len(targets) != 1 else ''} downloaded"


def _all_local_args(g):
    files, _, _ = library.inspect(g)
    here = [f for f in files if f["state"] != "missing"]
    if not here:
        raise JobFailed("Nothing to check: no files of this game are on disk.")
    return here


def do_verify(ctx):
    g = _game(ctx.slug)
    here = _all_local_args(g)
    db.run("UPDATE games SET check_tried_at=? WHERE slug=?", time.time(), ctx.slug)
    ctx.run([*_game_args(ctx.slug), "--status", "--no-fast-status-check", "--platform", "all", "--language", "all",
             "--include", ",".join(sorted({f["code"] for f in here}))])
    if not ctx.parser.results:
        raise JobFailed("lgogdownloader returned no results. The log has the details.")
    codes = {(r["owner"], r["name"]): r["code"] for r in ctx.parser.results}
    bad, now = [], time.time()
    for f in here:
        code = codes.get((f["owner"], f["name_on_disk"]))
        if not code or code == "ND":
            continue
        db.run("INSERT INTO records(slug,key,path,size,api_size,version) VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING",
               ctx.slug, f["key"], f["path"], f["local_size"], f["size"], f["version"])
        db.run("UPDATE records SET verify=?, verified_at=? WHERE slug=? AND key=?", code, now, ctx.slug, f["key"])
        if code != "OK":
            bad.append(f["name_on_disk"])
    db.run("UPDATE games SET checked_at=? WHERE slug=?", now, ctx.slug)
    if bad:
        db.event("problem", f"{g['title']}: {len(bad)} damaged or outdated file{'s' if len(bad) != 1 else ''}", ctx.slug)
        raise JobFailed(f"{len(bad)} of {len(here)} files don't match GOG's checksums: " + ", ".join(bad[:3]))
    return f"{len(here)} files match"


def do_repair(ctx):
    g = _game(ctx.slug)
    here = _all_local_args(g)
    ctx.run([*_game_args(ctx.slug), "--repair", "--download", *settings.filter_args(settings.effective_filter(g["overrides"]))])
    if any("retry limit" in e or e.startswith("Failed") for e in ctx.parser.errors):
        raise _problem(ctx, [])
    db.run("UPDATE records SET verify=NULL, verified_at=NULL WHERE slug=?", ctx.slug)
    library.rescan(ctx.slug, record_complete=True)
    enqueue("verify", ctx.slug, g["title"], front=True)
    return f"{len(here)} files repaired where needed; checking them again"


HANDLERS = {"refresh": do_refresh, "watch": do_watch, "refresh_game": do_refresh_game, "download": do_download,
            "files": do_files, "verify": do_verify, "repair": do_repair}


# ---------------------------------------------------------------- schedule and notifications

def start_scheduler():
    threading.Thread(target=_schedule, daemon=True, name="scheduler").start()


def _schedule():
    was_open = None
    while True:
        try:
            schedule_once()
            is_open = in_window(settings.get())
            if is_open != was_open:
                was_open = is_open
                wake.set()
                bus.publish("jobs")
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        time.sleep(30)


def _due(name, hours):
    last = max(db.kv_get(f"last_{name}", 0), db.kv_get(f"last_{name}_attempt", 0))
    return time.time() - last >= hours * 3600


VERIFY_GRACE = 4 * 3600  # a container started at noon shouldn't begin last night's reading


def verify_round(s, now=None):
    """When tonight's round of file checks began, or None outside the hours it may start in."""
    now = now or time.time()
    clock = time.localtime(now)
    hour, minute = map(int, s["verify_at"].split(":"))
    for days_back in (0, 1):  # a round due at 23:00 may still start after midnight
        start = time.mktime((clock.tm_year, clock.tm_mon, clock.tm_mday - days_back, hour, minute, 0, 0, 0, -1))
        if 0 <= now - start < VERIFY_GRACE:
            return start
    return None


def queue_verification(trigger="auto"):
    """Queue the games checked longest ago. GOG only has checksums for current files, so others wait."""
    s, now = settings.get(), time.time()
    due = [r for r in db.rows(
        "SELECT slug,title,summary FROM games WHERE owned=1 AND COALESCE(checked_at,0)<? AND COALESCE(check_tried_at,0)<? "
        "AND slug NOT IN (SELECT slug FROM jobs WHERE type='verify' AND state IN ('queued','running')) "
        "ORDER BY COALESCE(checked_at,0), COALESCE(check_tried_at,0), title",
        now - s["verify_days"] * 86400, now - min(7, s["verify_days"]) * 86400)
        if r["summary"] and json.loads(r["summary"])["status"] == "current"]
    for r in due[:s["verify_games"]]:
        enqueue("verify", r["slug"], r["title"], trigger=trigger)
    return len(due[:s["verify_games"]])


def schedule_once():
    s = settings.get()
    if not lgog.known_login():
        return
    checking = lambda: db.one("SELECT 1 FROM jobs WHERE type='refresh' AND state IN ('queued','running')")
    if s["check_enabled"] and _due("check", s["check_hours"]) and not checking():
        db.kv_set("last_check_attempt", time.time())
        enqueue("refresh", title="Check GOG for updates", trigger="auto")
    if s["watch_enabled"] and _due("watch", s["watch_hours"]) \
            and db.one("SELECT 1 FROM games WHERE watched=1 AND owned=1") \
            and not checking():
        db.kv_set("last_watch_attempt", time.time())
        enqueue("watch", title="Check watched games", trigger="auto", front=True)
    began = verify_round(s) if s["verify_enabled"] else None
    if began and db.kv_get("last_verify_round", 0) < began \
            and not db.one("SELECT 1 FROM jobs WHERE type='verify' AND trigger='auto' AND state IN ('queued','running')"):
        db.kv_set("last_verify_round", time.time())
        queue_verification()


def notify(text, url=None):
    """Works as-is with Discord (content), Slack/Mattermost (text) and plain JSON receivers."""
    url = url or settings.get()["webhook_url"]
    if not url:
        return

    def send():
        try:
            send_webhook(url, text)
        except Exception as exc:  # noqa: BLE001
            db.event("problem", f"Notification wasn't delivered: {exc}")
    threading.Thread(target=send, daemon=True).start()


def send_webhook(url, text):
    if "ntfy" in url.split("/")[2]:
        body, kind = text.encode(), "text/plain; charset=utf-8"
    else:
        body, kind = json.dumps({"content": text, "text": text}).encode(), "application/json"
    req = urllib.request.Request(url, data=body, headers={"Content-Type": kind, "User-Agent": "GoGetter"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        resp.read(1024)
