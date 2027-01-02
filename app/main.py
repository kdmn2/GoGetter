import asyncio
import json
import shutil
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import auth, bus, config, db, jobs, lgog, library, metadata, settings, steam, steamlib
from .login import login

STATIC = Path(__file__).parent / "static"
OPEN_PATHS = {"/api/session", "/api/health"}


@asynccontextmanager
async def lifespan(_app):
    config.ensure_dirs()
    db.init()
    bus.bind(asyncio.get_running_loop())
    login.on_success = lambda: jobs.enqueue("refresh", title="Load library from GOG", front=True)
    if config.DEMO:
        from demo import seed
        await asyncio.to_thread(seed.run)
    await asyncio.to_thread(library.rescan_all)
    jobs.start()
    jobs.start_scheduler()
    metadata.start()
    steam.start()
    steamlib.start()
    yield


app = FastAPI(title="GoGetter", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


class SelectiveGZip(GZipMiddleware):
    """Compress everything except the event stream and game files."""

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] == "http" and (path == "/api/events" or path.endswith("/file") or path.startswith("/api/img/")):
            return await self.app(scope, receive, send)
        return await super().__call__(scope, receive, send)


@app.middleware("http")
async def guard(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/"):
        if request.method not in ("GET", "HEAD"):
            # Browsers send Origin with cross-site writes; refuse those from other pages.
            origin = request.headers.get("origin")
            if origin and urlsplit(origin).netloc != request.headers.get("host") \
                    and urlsplit(origin).netloc != request.headers.get("x-forwarded-host"):
                return JSONResponse({"detail": "Cross-site request refused."}, 403)
            if request.headers.get("content-type", "").split(";")[0] != "application/json":
                return JSONResponse({"detail": "Send JSON."}, 415)
        if path not in OPEN_PATHS and not auth.valid(request.cookies.get(auth.COOKIE)):
            return JSONResponse({"detail": "Enter the password to continue."}, 401)
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
    if not path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


app.add_middleware(SelectiveGZip, minimum_size=1500)


@app.exception_handler(ValueError)
async def bad_value(_request, exc):
    return JSONResponse({"detail": str(exc)}, 400)


def _game(slug):
    g = library.load(slug)
    if not g:
        raise HTTPException(404, "This game isn't in the library.")
    return g


# ---------------------------------------------------------------- session

@app.get("/api/health")
def health():
    db.one("SELECT 1")
    return {"ok": True}


@app.get("/api/session")
def session(request: Request):
    return {"locked": not auth.valid(request.cookies.get(auth.COOKIE)), "protected": auth.required()}


@app.post("/api/session")
def unlock(request: Request, response: Response, password: str = Body(embed=True)):
    ok = auth.check_password(password)
    if ok is None:
        raise HTTPException(429, "Too many wrong attempts. Wait a minute, then try again.")
    if not ok:
        raise HTTPException(403, "Wrong password.")
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(auth.COOKIE, auth.issue(), max_age=auth.LIFETIME, httponly=True, samesite="strict", secure=secure)
    return {"ok": True}


@app.delete("/api/session")
def lock(response: Response):
    response.delete_cookie(auth.COOKIE)
    return {"ok": True}


_version = {"v": None}


@app.get("/api/state")
def state():
    if _version["v"] is None:
        _version["v"] = lgog.version()
    disk = shutil.disk_usage(config.DOWNLOAD_DIR)
    return {"signed_in": lgog.known_login(), "login": login.view(), "demo": config.DEMO, "protected": auth.required(),
            "lgog_version": _version["v"], "last_check": db.kv_get("last_check"), "last_watch": db.kv_get("last_watch"),
            "disk": {"free": disk.free, "total": disk.total}, "views": db.rows("SELECT * FROM views ORDER BY id"),
            "settings": settings.get(), "options": {
                "platforms": [{"code": c, "name": n} for c, _, n in settings.PLATFORMS],
                "languages": [{"code": c, "name": n} for c, _, n in settings.LANGUAGES],
                "include": [{"code": c, "name": n} for c, _, n in settings.INCLUDE]}}


# ---------------------------------------------------------------- GOG account

@app.post("/api/gog/login")
def gog_login(email: str = Body(""), password: str = Body("")):
    if email and not password:
        raise ValueError("Enter your GOG password too.")
    login.start(email.strip() or None, password or None)
    return login.view()


@app.post("/api/gog/answer")
def gog_answer(value: str = Body(embed=True)):
    login.answer(value)
    return login.view()


@app.post("/api/gog/cancel")
def gog_cancel():
    login.cancel()
    return login.view()


@app.post("/api/gog/sign-out")
def gog_sign_out():
    if db.one("SELECT 1 FROM jobs WHERE state='running'"):
        raise HTTPException(409, "Pause downloads before signing out.")
    lgog.sign_out()
    return {"ok": True}


# ---------------------------------------------------------------- library

LINUX = ("works", "needs-work", "ported", "broken")  # NULL is "not tried"; labels are in search.js
LIST_SQL = ("SELECT g.slug,g.product_id,g.title,g.is_new,g.gog_flag,g.watched,g.first_seen,g.favorite,g.hidden,g.note,g.auto_update,g.linux,g.checked_at,COALESCE(s.manual,s.state) steam,s.appid,"
            "g.overrides IS NOT NULL custom,g.changed_at,g.complete_at,g.summary,m.json meta,m.color,"
            "(SELECT group_concat(tag, char(31)) FROM game_tags t WHERE t.slug=g.slug) tags "
            "FROM games g LEFT JOIN meta m ON m.product_id=g.product_id "
            "LEFT JOIN steam s ON s.product_id=g.product_id WHERE g.owned=1")


def _row(r):
    meta = json.loads(r.pop("meta") or "{}")
    summary = json.loads(r.pop("summary") or "{}")
    r["tags"] = sorted((r["tags"] or "").split("\x1f"), key=str.lower) if r["tags"] else []
    for k in ("developers", "publishers", "genres", "themes", "features", "series", "rating", "votes"):
        r[k] = meta.get(k) or ([] if k in ("developers", "publishers", "genres", "themes", "features") else None)
    r["year"] = int(meta["released"][:4]) if (meta.get("released") or "")[:4].isdigit() else None
    store = meta.get("store") or ""
    r["store"] = store if store.startswith("https://www.gog.com/") else None
    r["cover"] = bool(meta.get("images", {}).get("cover"))
    return {**r, **summary}


@app.get("/api/library")
def get_library():
    return [_row(r) for r in db.rows(LIST_SQL + " ORDER BY g.title COLLATE NOCASE")]


@app.get("/api/library/{slug}")
def get_row(slug: str):
    r = db.one(LIST_SQL + " AND g.slug=?", slug)
    if not r:
        raise HTTPException(404, "This game isn't in the library.")
    return _row(r)


@app.get("/api/games/{slug}")
def get_game(slug: str):
    g = _game(slug)
    files, others, status = library.inspect(g)
    row = db.one(LIST_SQL + " AND g.slug=?", slug)
    meta = db.one("SELECT json FROM meta WHERE product_id=?", g["product_id"])
    meta = json.loads(meta["json"]) if meta and meta["json"] else {}

    def serials(node):
        if node.get("serials"):
            yield {"title": node.get("title"), "text": metadata.plain_text(node["serials"])}
        for d in node.get("dlcs") or []:
            yield from serials(d)
    lang = {b: c for c, b, _ in settings.LANGUAGES}
    for f in files:
        f["platform"] = [c for c, b, _ in settings.PLATFORMS if f["platform"] & b] if f["type"] != "extra" else []
        f["language"] = [c for b, c in lang.items() if f["language"] & b] if f["type"] != "extra" else []
    keep = ("key", "type", "code", "label", "name_on_disk", "size", "dlc", "platform", "language", "version", "owner",
            "owner_title", "wanted", "skipped", "path", "state", "local_size", "had_version", "verify", "verified_at")
    return {**(_row(row) if row else {}), "status": status, "note": g["note"], "overrides": g["overrides"],
            "files": [{k: f[k] for k in keep} for f in files], "others": others,
            "changelog": metadata.plain_text(g["details"].get("changelog")), "serials": list(serials(g["details"])),
            "description": meta.get("description", ""), "released": meta.get("released"),
            "forum": meta.get("forum"), "support": meta.get("support"),
            "shots": len(meta.get("images", {}).get("shots", [])),
            "events": db.rows("SELECT ts,kind,text FROM events WHERE slug=? ORDER BY id DESC LIMIT 20", slug)}


def _slugs(slugs):
    slugs = list(dict.fromkeys(slugs))
    if not slugs or len(slugs) > 20000:
        raise ValueError("Choose at least one game.")
    known = {r["slug"]: r for r in db.rows("SELECT slug,title,summary FROM games WHERE owned=1")}
    return [known[s] for s in slugs if s in known]


@app.post("/api/games/action")
def games_action(slugs: list[str] = Body(), action: str = Body(), value=Body(None)):
    """One endpoint for single and bulk actions, so both always behave the same."""
    games = _slugs(slugs)
    if action in ("download", "verify", "repair", "refresh_game"):
        for g in games:
            jobs.enqueue(action, g["slug"], g["title"])
        return {"count": len(games)}
    if action in ("favorite", "hidden", "watched"):
        db.many(f"UPDATE games SET {action}=? WHERE slug=?", [(int(bool(value)), g["slug"]) for g in games])
    elif action == "auto_update":
        db.many("UPDATE games SET auto_update=? WHERE slug=?",
                [(None if value is None else int(bool(value)), g["slug"]) for g in games])
    elif action == "linux":
        if value is not None and value not in LINUX:
            raise ValueError("Unknown Linux status.")
        db.many("UPDATE games SET linux=? WHERE slug=?", [(value, g["slug"]) for g in games])
    elif action in ("tag", "untag"):
        tag = " ".join(str(value or "").replace("\x1f", " ").split())[:40]
        if not tag:
            raise ValueError("Type a tag name.")
        if action == "tag":
            db.many("INSERT OR IGNORE INTO game_tags(slug,tag) VALUES(?,?)", [(g["slug"], tag) for g in games])
        else:
            db.many("DELETE FROM game_tags WHERE slug=? AND tag=?", [(g["slug"], tag) for g in games])
    elif action == "overrides":
        clean = settings.clean_filter(value) if value else None
        db.many("UPDATE games SET overrides=? WHERE slug=?",
                [(json.dumps(clean) if clean else None, g["slug"]) for g in games])
        for g in games:
            library.rescan(g["slug"], announce=False)
    elif action in ("delete_old", "delete_all"):
        _not_running(games)
        freed = 0
        for g in games:
            if action == "delete_old":
                freed += library.delete_old(g["slug"])
            else:
                full = library.load(g["slug"])
                files, others, _ = library.inspect(full)
                paths = [f["path"] for f in files if f["state"] != "missing"] + [o["path"] for o in others]
                freed += library.delete_paths(g["slug"], paths) if paths else 0
        db.event("deleted", f"{freed / 2**30:.1f} GB deleted from {len(games)} game{'s' if len(games) != 1 else ''}",
                 games[0]["slug"] if len(games) == 1 else None)
        bus.publish("library")
        return {"count": len(games), "freed": freed}
    else:
        raise ValueError("Unknown action.")
    if len(games) == 1:
        bus.publish("game", slug=games[0]["slug"])
    else:
        bus.publish("library")
    return {"count": len(games)}


def _not_running(games):
    busy = db.one("SELECT slug FROM jobs WHERE state='running'")
    if busy and busy["slug"] in {g["slug"] for g in games}:
        raise HTTPException(409, "This game is downloading. Cancel the download first.")


@app.post("/api/games/{slug}/files")
def download_files(slug: str, keys: list[str] = Body(embed=True)):
    g = _game(slug)
    if not keys:
        raise ValueError("Choose at least one file.")
    return {"id": jobs.enqueue("files", slug, g["title"], {"keys": sorted(set(keys))})}


@app.post("/api/games/{slug}/delete-files")
def delete_files(slug: str, paths: list[str] = Body(embed=True)):
    _not_running([_game(slug)])
    return {"freed": library.delete_paths(slug, paths)}


@app.post("/api/games/{slug}/skip")
def skip_file(slug: str, key: str = Body(), skip: bool = Body()):
    g = _game(slug)
    skips = set(g["skips"])
    (skips.add if skip else skips.discard)(key)
    db.run("UPDATE games SET skips=? WHERE slug=?", json.dumps(sorted(skips)), slug)
    library.rescan(slug)
    return {"ok": True}


@app.post("/api/games/{slug}/note")
def save_note(slug: str, note: str = Body(embed=True)):
    _game(slug)
    db.run("UPDATE games SET note=? WHERE slug=?", note[:20000], slug)
    bus.publish("game", slug=slug)
    return {"ok": True}


@app.get("/api/games/{slug}/file")
def fetch_file(slug: str, path: str):
    target = library.local_file(slug, path)
    if not target:
        raise HTTPException(404, "This file isn't on disk.")
    return FileResponse(target, filename=target.name, media_type="application/octet-stream")


@app.get("/api/img/{product_id}/{kind}")
def image(product_id: str, kind: str, n: int = Query(0, ge=0, le=50)):
    if kind not in metadata.IMAGE_SIZES:
        raise HTTPException(404)
    path = metadata.image(product_id, kind, n)
    if not path:
        raise HTTPException(404, "No artwork.")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "max-age=604800"})


@app.post("/api/refresh")
def refresh():
    if not lgog.known_login():
        raise HTTPException(409, "Sign in to GOG first.")
    return {"id": jobs.enqueue("refresh", title="Check GOG for updates", front=True)}


@app.post("/api/refresh-watched")
def refresh_watched():
    if not lgog.known_login():
        raise HTTPException(409, "Sign in to GOG first.")
    if not db.one("SELECT 1 FROM games WHERE watched=1 AND owned=1"):
        raise HTTPException(409, "You aren't watching any games yet.")
    return {"id": jobs.enqueue("watch", title="Check watched games", front=True)}


@app.post("/api/verify-next")
def verify_next():
    if not lgog.known_login():
        raise HTTPException(409, "Sign in to GOG first.")
    count = jobs.queue_verification("manual")
    if not count:
        raise HTTPException(409, "No game is due for a check. Only complete, up-to-date games are checked.")
    return {"count": count}


@app.get("/api/steam")
def get_steam():
    return steam.view()


@app.post("/api/steam/start")
def start_steam(country: str = Body(embed=True)):
    settings.update({"store_country": country, "steam_enabled": True})
    steam.wake.set()
    return {"ok": True}


@app.get("/api/steam/owned")
def get_steam_owned():
    return steamlib.view()


@app.post("/api/steam/owned")
def save_steam_owned(apps: list = Body(), country: str = Body()):
    count = steamlib.save(apps, country)
    bus.publish("steam")
    return {"count": count}


@app.post("/api/steam/owned/hide")
def hide_steam_owned(appid: int = Body(), hidden: bool = Body()):
    steamlib.hide(appid, hidden)
    return {"ok": True}


@app.post("/api/steam/owned/clear")
def clear_steam_owned():
    steamlib.clear()
    return {"ok": True}


@app.post("/api/steam/mark")
def mark_steam(product_id: str = Body(), value: str | None = Body(None)):
    g = db.one("SELECT slug FROM games WHERE product_id=? AND owned=1", product_id)
    if not g and not db.one("SELECT 1 FROM catalogue WHERE product_id=?", product_id):
        raise HTTPException(404, "GOG doesn't list this game.")
    steam.mark(product_id, value)
    if g:
        bus.publish("game", slug=g["slug"])
    return {"ok": True}


@app.post("/api/rescan")
def rescan():
    library.rescan_all()
    return {"ok": True}


# ---------------------------------------------------------------- queue

@app.get("/api/jobs")
def get_jobs():
    return jobs.listing()


@app.post("/api/jobs/pause")
def pause(paused: bool = Body(embed=True)):
    jobs.set_paused(paused)
    return {"ok": True}


@app.post("/api/jobs/clear")
def clear(what: str = Body(embed=True)):
    if what == "queued":
        jobs.cancel_queued()
    elif what == "history":
        jobs.clear_history()
    else:
        raise ValueError("Unknown list.")
    return {"ok": True}


@app.post("/api/jobs/{job_id}/{action}")
def job_action(job_id: int, action: str, before: int | None = Body(None, embed=True)):
    if action == "cancel":
        jobs.cancel(job_id)
    elif action == "retry":
        jobs.retry(job_id)
    elif action == "move":
        jobs.move(job_id, before)
    else:
        raise HTTPException(404)
    return {"ok": True}


@app.get("/api/jobs/{job_id}/log", response_class=PlainTextResponse)
def job_log(job_id: int):
    path = jobs.log_path(job_id)
    if not path.exists():
        return "This job has no log."
    data = path.read_bytes()
    return ("(showing the end)\n" if len(data) > 400_000 else "") + data[-400_000:].decode("utf-8", "replace")


@app.get("/api/activity")
def activity():
    return db.rows("SELECT e.ts,e.kind,e.slug,e.text FROM events e ORDER BY e.id DESC LIMIT 80")


# ---------------------------------------------------------------- storage, views, settings

@app.get("/api/storage")
def storage():
    disk = shutil.disk_usage(config.DOWNLOAD_DIR)
    return {"disk": {"free": disk.free, "total": disk.total, "used": disk.used},
            "path": str(config.DOWNLOAD_DIR), "unclaimed": library.unclaimed()}


@app.post("/api/views")
def add_view(name: str = Body(), query: str = Body()):
    name = " ".join(name.split())[:60]
    if not name or not query.strip():
        raise ValueError("Give the search a name.")
    db.run("INSERT INTO views(name,query) VALUES(?,?)", name, query.strip()[:500])
    return db.rows("SELECT * FROM views ORDER BY id")


@app.delete("/api/views/{view_id}")
def delete_view(view_id: int):
    db.run("DELETE FROM views WHERE id=?", view_id)
    return db.rows("SELECT * FROM views ORDER BY id")


@app.post("/api/settings")
def save_settings(data: dict = Body()):
    before = settings.get()
    after = settings.update(data)
    if any(before[k] != after[k] for k in after if k.startswith("subdir_") or k in settings.FILTER_DEFAULTS):
        library.rescan_all()
    jobs.wake.set()
    if any(before[k] != after[k] for k in ("steam_enabled", "store_country")):
        steam.wake.set()
        steamlib.wake.set()
    return after


@app.post("/api/settings/test-notification")
def test_notification(url: str = Body(embed=True)):
    if not url.startswith(("http://", "https://")):
        raise ValueError("The notification address must start with http:// or https://.")
    try:
        jobs.send_webhook(url, "GoGetter can reach you here.")
    except (OSError, ValueError) as exc:
        raise HTTPException(502, f"The address didn't accept the message: {exc}")
    return {"ok": True}


# ---------------------------------------------------------------- live updates and the page itself

@app.get("/api/events")
async def events(request: Request):
    async def stream():
        q = bus.subscribe()
        try:
            yield "retry: 2000\n\n"
            last = time.monotonic()
            while bus.alive(q) and not await request.is_disconnected():
                try:
                    yield f"data: {await asyncio.wait_for(q.get(), 5)}\n\n"
                except asyncio.TimeoutError:
                    if time.monotonic() - last > 14:
                        yield ": keep-alive\n\n"
                        last = time.monotonic()
        finally:
            bus.unsubscribe(q)
    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
