"""End to end: refresh, download, update, verify, repair, delete, sign-in."""
import json
import os
import time

SLUG = "beyond_good_and_evil"


def row(app, slug=SLUG):
    return app.get(f"/api/library/{slug}").json()


def act(app, action, value=None, slugs=(SLUG,)):
    r = app.post("/api/games/action", json={"slugs": list(slugs), "action": action, "value": value})
    assert r.status_code == 200, r.text
    return r.json()


def set_release(n, **extra):
    from app import config
    (config.LGOG_CONF / "demo-state.json").write_text(json.dumps({"release": n, **extra}))


def test_refresh_fills_library(app, finish):
    assert app.post("/api/refresh", json={}).status_code == 200
    assert finish()[0]["state"] == "done"
    lib = app.get("/api/library").json()
    assert len(lib) == 72 and all(g["status"] in ("none", "unavailable") for g in lib)


def test_download_matches_what_lgogdownloader_wrote(app, finish):
    act(app, "download")
    job = finish()[0]
    assert job["state"] == "done", job
    g = row(app)
    assert g["status"] == "current" and g["have"] == g["wanted"] and job["bytes"] > 0


def test_new_release_is_an_update_and_old_files_are_found(app, finish):
    from demo.fake_lgogdownloader import bumped
    release = next(n for n in range(1, 40) if bumped(SLUG, n))
    set_release(release)
    app.post("/api/refresh", json={})
    finish()
    g = row(app)
    assert g["status"] == "update" and g["missing"] < g["size"]
    assert any("changed on GOG" in e["text"] for e in app.get(f"/api/games/{SLUG}").json()["events"])
    act(app, "download")
    assert finish()[0]["message"].startswith("Updated")
    g = row(app)
    assert g["status"] == "current" and g["old_count"] >= 1
    freed = act(app, "delete_old")["freed"]
    assert freed == g["old"] and row(app)["old_count"] == 0 and row(app)["status"] == "current"


def test_details_older_than_gog_are_healed(app, finish):
    """GOG releases a version between our check and the download."""
    from app import config
    from demo.fake_lgogdownloader import bumped
    cur = json.loads((config.LGOG_CONF / "demo-state.json").read_text())["release"]
    nxt = next(n for n in range(cur + 1, cur + 60) if bumped(SLUG, n) > bumped(SLUG, cur))
    set_release(nxt)
    act(app, "download")
    assert finish()[0]["state"] == "done"
    assert row(app)["status"] == "current"


def test_verify_finds_damage_and_repair_fixes_it(app, finish):
    from app import config
    game = app.get(f"/api/games/{SLUG}").json()
    bad = next(f["name_on_disk"] for f in game["files"] if f["state"] == "ok")
    release = json.loads((config.LGOG_CONF / "demo-state.json").read_text())["release"]
    set_release(release, damaged=[bad])
    act(app, "verify")
    job = finish()[0]
    assert job["state"] == "failed" and bad in job["message"] and row(app)["damaged"] == 1
    act(app, "repair")
    finish()
    assert row(app)["damaged"] == 0


def test_a_finished_job_already_shows_in_the_library(app, finish, monkeypatch):
    from app import config, library
    real = library.rescan
    monkeypatch.setattr(library, "rescan", lambda *a, **kw: (time.sleep(0.4), real(*a, **kw))[1])
    bad = next(f["name_on_disk"] for f in app.get(f"/api/games/{SLUG}").json()["files"] if f["state"] == "ok")
    release = json.loads((config.LGOG_CONF / "demo-state.json").read_text())["release"]
    set_release(release, damaged=[bad])
    act(app, "verify")
    finish()
    assert row(app)["damaged"] == 1
    set_release(release)
    act(app, "verify")
    finish()
    assert row(app)["damaged"] == 0


def test_skipped_file_is_not_downloaded(app, finish):
    slug = "stronghold"
    files = app.get(f"/api/games/{slug}").json()["files"]
    extra = next(f for f in files if f["wanted"] and f["type"] == "extra")
    app.post(f"/api/games/{slug}/skip", json={"key": extra["key"], "skip": True})
    act(app, "download", slugs=[slug])
    assert finish()[0]["state"] == "done"
    after = {f["key"]: f for f in app.get(f"/api/games/{slug}").json()["files"]}
    assert after[extra["key"]]["state"] == "missing" and row(app, slug)["status"] == "current"


def test_single_file_download_and_browser_fetch(app, finish):
    slug = "nox"
    f = next(f for f in app.get(f"/api/games/{slug}").json()["files"] if f["type"] == "extra")
    app.post(f"/api/games/{slug}/files", json={"keys": [f["key"]]})
    assert finish()[0]["state"] == "done"
    assert row(app, slug)["status"] == "partial"
    assert app.get(f"/api/games/{slug}/file", params={"path": f["path"]}).status_code == 200
    assert app.get(f"/api/games/{slug}/file", params={"path": "../../config/gogetter.db"}).status_code == 404


def test_delete_is_limited_to_the_games_own_files(app):
    r = app.post(f"/api/games/{SLUG}/delete-files", json={"paths": ["stronghold/anything"]})
    assert r.status_code == 400
    act(app, "delete_all")
    from app import config
    assert row(app)["status"] == "none" and not (config.DOWNLOAD_DIR / SLUG).exists()
    assert (config.DOWNLOAD_DIR / "stronghold").exists()


def test_deleting_one_file_does_not_look_like_an_update(app):
    slug = "stronghold"
    f = next(f for f in app.get(f"/api/games/{slug}").json()["files"] if f["state"] == "ok")
    app.post(f"/api/games/{slug}/delete-files", json={"paths": [f["path"]]})
    assert row(app, slug)["status"] == "partial"


def test_overrides_change_the_selection(app):
    slug = "stardew_valley"
    base = row(app, slug)
    act(app, "overrides", {"platforms": ["linux"], "include": ["bi"]}, [slug])
    assert row(app, slug)["size"] < base["size"] and row(app, slug)["custom"]
    act(app, "overrides", None, [slug])
    assert row(app, slug)["size"] == base["size"]


def test_pause_keeps_and_resumes_the_job(app, finish):
    os.environ["DEMO_SPEED"] = "300"
    act(app, "download", slugs=["simcity_3000"])
    from app import config
    for _ in range(200):
        if any((config.DOWNLOAD_DIR / "simcity_3000").rglob("*.exe")):
            break
        time.sleep(0.02)
    app.post("/api/jobs/pause", json={"paused": True})
    for _ in range(200):
        active = app.get("/api/jobs").json()["active"]
        if active and active[0]["state"] == "queued":
            break
        time.sleep(0.05)
    assert active[0]["state"] == "queued"
    os.environ["DEMO_SPEED"] = "60000"
    app.post("/api/jobs/pause", json={"paused": False})
    assert finish()[0]["state"] == "done" and row(app, "simcity_3000")["status"] == "current"


def test_sign_in_with_code(app, finish):
    app.post("/api/gog/sign-out", json={})
    assert not app.get("/api/state").json()["signed_in"]
    act(app, "download", slugs=["diablo"])
    assert "sign in" in finish()[0]["message"]
    app.post("/api/gog/login", json={"email": "a@example.com", "password": "secret"})

    def until(state):
        for _ in range(200):
            v = app.get("/api/state").json()["login"]
            if v["state"] == state:
                return v
            time.sleep(0.05)
        raise AssertionError(v)
    until("need_code")
    assert app.post("/api/gog/answer", json={"value": "12"}).status_code == 400
    app.post("/api/gog/answer", json={"value": "1234"})
    until("done")
    finish()
    assert app.get("/api/state").json()["signed_in"]
    # A failed attempt keeps the working session.
    app.post("/api/gog/login", json={"email": "a@example.com", "password": "wrong"})
    until("failed")
    assert app.get("/api/state").json()["signed_in"]
    app.post("/api/gog/login", json={})
    assert until("need_url")["url"].startswith("https://auth.gog.com/auth?")
    app.post("/api/gog/cancel", json={})


def test_watched_games_are_checked_on_their_own_interval(app, finish):
    from app import db, jobs, settings
    from demo.fake_lgogdownloader import bumped
    slugs = ["pharaoh_cleopatra", "nox"]
    act(app, "watched", True, slugs)
    release = next(n for n in range(100, 160) if bumped(slugs[0], n) > bumped(slugs[0], n - 1))
    set_release(release - 1)
    app.post("/api/refresh", json={})
    finish()
    act(app, "download", slugs=slugs[:1])
    finish()
    other = app.get("/api/games/stronghold").json()["files"]
    set_release(release)
    assert app.post("/api/refresh-watched", json={}).status_code == 200
    job = finish()[0]
    assert job["type"] == "watch" and job["message"].startswith("2 watched games checked")
    assert row(app, slugs[0])["status"] == "update"
    assert [f["name_on_disk"] for f in app.get("/api/games/stronghold").json()["files"]] == [f["name_on_disk"] for f in other]

    # Due after watch_hours, not before; and automatic downloads follow the game's own choice.
    settings.update({"check_enabled": False, "watch_hours": 6})
    act(app, "auto_update", True, slugs[:1])
    db.kv_set("last_watch_attempt", 0)
    db.kv_set("last_watch", time.time() - 5 * 3600)
    jobs.schedule_once()
    assert not app.get("/api/jobs").json()["active"]
    db.kv_set("last_watch", time.time() - 7 * 3600)
    jobs.schedule_once()
    recent = finish()
    assert {j["type"] for j in recent[:2]} == {"watch", "download"} and row(app, slugs[0])["status"] == "current"


def test_no_second_check_while_the_first_load_runs(app):
    """The first load can outlast the scheduler's tick, before any check has been recorded."""
    from app import db, jobs
    db.kv_set("last_check", 0)
    db.kv_set("last_check_attempt", 0)
    running = db.run("INSERT INTO jobs(type,title,params,state,position,trigger,created) "
                     "VALUES('refresh','Load','{}','running',0,'manual',?)", time.time()).lastrowid
    try:
        jobs.schedule_once()
        assert [j["id"] for j in app.get("/api/jobs").json()["active"]] == [running]
    finally:
        db.run("DELETE FROM jobs WHERE id=?", running)


def test_store_links_only_lead_to_gog(app):
    import json
    from app import db
    pid = row(app)["product_id"]
    for url, want in (("https://www.gog.com/en/game/x", "https://www.gog.com/en/game/x"), ("javascript:alert(1)", None), (None, None)):
        db.run("INSERT OR REPLACE INTO meta(product_id,json,fetched_at) VALUES(?,?,0)", pid, json.dumps({"store": url}))
        assert row(app)["store"] == want == app.get(f"/api/games/{SLUG}").json()["store"]
    db.run("DELETE FROM meta WHERE product_id=?", pid)


def test_requests_from_other_sites_are_refused(app):
    r = app.post("/api/refresh", json={}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403


def test_linux_status_is_kept_and_checked(app, finish):
    act(app, "linux", "needs-work", [SLUG, "nox"])
    assert row(app)["linux"] == row(app, "nox")["linux"] == "needs-work"
    app.post("/api/refresh", json={})
    finish()
    assert row(app)["linux"] == "needs-work"
    act(app, "linux", None)
    assert row(app)["linux"] is None
    r = app.post("/api/games/action", json={"slugs": [SLUG], "action": "linux", "value": "maybe"})
    assert r.status_code == 400


def test_nightly_file_check_takes_the_oldest_first(app, finish):
    from app import config, db, jobs, settings
    first, second = SLUG, "stronghold"
    act(app, "download", slugs=[first, second])
    finish()
    db.run("UPDATE games SET checked_at=?, check_tried_at=NULL", time.time())
    db.run("UPDATE games SET checked_at=? WHERE slug=?", time.time() - 300 * 86400, second)
    db.run("UPDATE games SET checked_at=? WHERE slug=?", time.time() - 200 * 86400, first)
    db.run("UPDATE games SET checked_at=NULL WHERE slug='nox'")  # incomplete, so never picked
    assert row(app, "nox")["status"] == "partial"
    verified = lambda: [j["slug"] for j in finish() if j["type"] == "verify" and j["trigger"] == "auto"]
    settings.update({"check_enabled": False, "watch_enabled": False, "verify_games": 1, "verify_at": time.strftime("%H:%M")})
    db.kv_set("last_verify_round", 0)
    jobs.schedule_once()
    assert verified() == []  # off until it's turned on

    settings.update({"verify_enabled": True})
    jobs.schedule_once()
    assert verified() == [second] and row(app, second)["checked_at"] > time.time() - 60
    jobs.schedule_once()
    assert verified() == [second]  # one round a night

    bad = next(f["name_on_disk"] for f in app.get(f"/api/games/{first}").json()["files"] if f["state"] == "ok")
    set_release(json.loads((config.LGOG_CONF / "demo-state.json").read_text())["release"], damaged=[bad])
    db.kv_set("last_verify_round", time.time() - 86400)
    jobs.schedule_once()
    assert verified() == [first, second] and row(app, first)["damaged"] == 1
    r = app.post("/api/verify-next", json={})
    assert r.status_code == 409 and "due" in r.json()["detail"]


def test_nightly_check_only_starts_near_its_hour(app):
    from app import jobs
    at = lambda day, h, m=0: time.mktime((2026, 3, day, h, m, 0, 0, 0, -1))
    late = {"verify_at": "23:00"}
    assert jobs.verify_round(late, at(10, 23, 5)) == at(10, 23)
    assert jobs.verify_round(late, at(11, 1)) == at(10, 23)
    assert jobs.verify_round(late, at(11, 12)) is None
    assert jobs.verify_round(late, at(10, 22, 59)) is None
