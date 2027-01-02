import pytest

from app import jobs, lgog, library, metadata, settings


def test_threaded_progress():
    p = lgog.Parser()
    for line in ("\x1b[J\r", "#0 setup_a.exe", " 45% [====      ] 180.00/400.00MiB @ 12.50MiB/s ETA: 17s",
                 "#1 setup_b.exe", "  0% [          ] 0.00/0.00MiB @ -nanKiB/s ETA: 0s",
                 "Total: 13.00MiB/s | Remaining: 4 (3.20 GiB) ETA: 4m 01s"):
        assert p.feed(line) is None, line
    snap = p.snapshot()
    assert snap["files"][0]["done"] == 180 << 20 and snap["files"][1]["rate"] == 0
    assert snap["remaining"] == 4 and snap["rate"] == 13 << 20 and snap["eta"] == "4m 01s"
    p.feed("#0: Finished")
    assert len(p.snapshot()["files"]) == 1


def test_messages():
    p = lgog.Parser()
    p.feed("2026-Dec-25 10:00:00 [Thread #0] Download complete: setup a.exe (@ 9.00MiB/s)")
    p.feed("\x1b[33m2026-Dec-25 10:00:00 [Thread #0] Download complete (Timeout was reached): b.bin\x1b[0m")
    assert p.completed == ["setup a.exe"] and p.failed == ["b.bin"] and "Timeout" in p.errors[0]


def test_status_lines():
    p = lgog.Parser()
    p.feed("OK game_a setup a (1).exe 1234 " + "a" * 32)
    p.feed("ND game_a missing.exe")
    assert [(r["code"], r["name"]) for r in p.results] == [("OK", "setup a (1).exe"), ("ND", "missing.exe")]


def test_game_list_flags():
    got = lgog.parse_list(["\x1b[32malpha [2]\x1b[0m", "\x1b[01;34mbeta\x1b[0m", "gamma", "+> alpha_dlc", "Getting product data 1 / 2"])
    assert got == {"alpha": (2, False), "beta": (0, True), "gamma": (0, False)}


def _f(**kw):
    return {"key": str(kw), "code": "bi", "type": "installer", "owner": "g", "platform": 1, "language": 1, **kw}


def test_first_available_platform():
    flt = {**settings.FILTER_DEFAULTS, "platforms": ["linux", "windows"], "platform_mode": "first"}
    both = [_f(platform=1), _f(platform=4)]
    library.mark_wanted(both, flt)
    assert [f["wanted"] for f in both] == [False, True]
    only = [_f(platform=1)]
    library.mark_wanted(only, flt)
    assert only[0]["wanted"]


def test_paths_follow_templates():
    conf = {**settings.DEFAULTS, "subdir_game": "%gamename_firstletter%/%gamename%", "subdir_installers": "%platform%"}
    f = _f(dlc=True, base_slug="7th_guest", base_title="7th", owner="7th_dlc", owner_title="DLC", version="1", name_on_disk="a.sh", platform=4)
    assert library.file_relpath(f, conf) == "0/7th_guest/dlc/7th_dlc/linux/a.sh"


@pytest.mark.parametrize("now,ok", [("23:30", True), ("03:00", True), ("12:00", False)])
def test_window_over_midnight(now, ok):
    assert jobs.in_window({"window_enabled": True, "window_start": "23:00", "window_end": "06:00"}, now) is ok


def test_descriptions_become_text():
    assert metadata.plain_text("<p>One<br>two</p><script>x()</script><ul><li>a &amp; b</li></ul>") == "One\ntwo\n\n• a & b"


@pytest.mark.parametrize("bad", [{"subdir_game": "all"}, {"subdir_game": "../%gamename%"}, {"threads": 99}, {"platforms": []}, {"nope": 1}, {"store_country": "Poland"}])
def test_settings_are_validated(bad, app):
    with pytest.raises(ValueError):
        from app import settings as live
        live.update(bad)


def test_library_from_before_the_rename_is_kept(tmp_path, monkeypatch, finish):
    import sqlite3
    from app import config
    finish()  # a library load still running would write to the wrong place
    for name in ("LGOG_CONF", "LGOG_CACHE", "LGOG_XML", "IMAGE_DIR", "LOG_DIR"):
        monkeypatch.setattr(config, name, tmp_path / name)
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "gogetter.db")
    old = sqlite3.connect(tmp_path / "keepsake.db")
    old.execute("CREATE TABLE t(x)")
    old.execute("INSERT INTO t VALUES(7)")
    old.commit()
    old.close()
    config.ensure_dirs()
    assert not (tmp_path / "keepsake.db").exists()
    assert sqlite3.connect(tmp_path / "gogetter.db").execute("SELECT x FROM t").fetchall() == [(7,)]
    config.ensure_dirs()  # a second start leaves it alone
    assert (tmp_path / "gogetter.db").exists()


def _themes():
    import re
    from pathlib import Path
    css = (Path(__file__).parent.parent / "app/static/style.css").read_text()
    blocks = re.findall(r"(?:^|, |\{ )(?::root:not\(\[data-theme\]\)|\[data-theme=(\w+)\]) \{(.*?)\n\}", css, re.S | re.M)
    return {name or "auto-light": dict(re.findall(r"--([\w-]+): ([^;]+);", body)) for name, body in blocks}


def _contrast(a, b):
    def light(c):
        parts = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in parts)
        return .2126 * r + .7152 * g + .0722 * b
    hi, lo = sorted((light(a), light(b)), reverse=True)
    return (hi + .05) / (lo + .05)


def test_every_theme_is_complete_and_readable():
    themes = _themes()
    assert set(themes) >= {"auto-light", "dark", "light", "amethyst", "lilac", "galaxy", "oxblood", "midnight"}
    weak = []
    for name, t in themes.items():
        assert set(t) == set(themes["dark"]), f"{name} must set the same names as dark"
        pairs = [(fg, bg, 4.5) for fg in ("ink", "dim", "go-text", "good", "busy", "bad") for bg in ("mat", "sheet", "raised")]
        pairs += [("go-ink", "go", 4.5), ("busy-ink", "busy", 4.5), ("edge", "mat", 3), ("edge", "sheet", 3)]
        weak += [f"{name}: {fg} on {bg} {_contrast(t[fg], t[bg]):.2f}" for fg, bg, need in pairs if _contrast(t[fg], t[bg]) < need]
        if _contrast("#ffffff", t["bad-fill"]) < 4.5:
            weak.append(f"{name}: white on bad-fill")
    assert not weak, "\n".join(weak)


def test_every_theme_and_icon_on_offer_exists():
    import re
    from pathlib import Path
    static = Path(__file__).parent.parent / "app/static"
    look = (static / "js/look.js").read_text()
    offered = [re.findall(r'\["(\w*)", "', re.search(rf"{n} = \[(.*?)\];", look, re.S)[1]) for n in ("THEMES", "ICONS")]
    assert set(filter(None, offered[0])) == set(_themes()) - {"auto-light"}
    assert set(offered[1]) == {p.stem for p in (static / "icons").glob("*.svg")}
    assert f'href="icons/{offered[1][0]}.svg"' in (static / "index.html").read_text()


def test_an_existing_database_gains_the_new_columns(tmp_path, monkeypatch, finish):
    import sqlite3
    from app import config, db
    finish()  # a library load still running would write to the wrong place
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript(db.SCHEMA + """
        INSERT INTO games(slug,title,favorite) VALUES('nox','Nox',1);
        INSERT INTO records(slug,key,verified_at) VALUES('nox','a',5);
        INSERT INTO views(name,query) VALUES('Mine','nox');""")
    old.close()
    monkeypatch.setattr(config, "DB_PATH", path)
    monkeypatch.setattr(db, "_conn", None)
    db.init()
    g = db.one("SELECT * FROM games")
    assert (g["favorite"], g["linux"], g["checked_at"], g["watched"]) == (1, None, 5, 0)
    assert [v["name"] for v in db.rows("SELECT name FROM views")] == ["Mine", "To try on Linux"]
    db.run("DELETE FROM views WHERE name='To try on Linux'")
    db.init()
    assert len(db.rows("SELECT * FROM views")) == 1  # deleted means deleted


def test_linux_statuses_have_labels(app):
    import re
    from pathlib import Path
    from app import main
    line = re.search(r"export const LINUX = \{(.*?)\};", (Path(main.__file__).parent / "static/js/search.js").read_text()).group(1)
    assert set(re.findall(r'([\w-]+)"?: "', line)) == {"untried", *main.LINUX}


def _product(title, videos=(), packs=()):
    return {"_embedded": {"product": {"title": title}, "videos": [{"provider": p, "videoId": i} for p, i in videos]},
            "_links": {"isIncludedInGames": [{"id": i} for i in packs]}}


def test_trailers_keep_only_real_youtube_ids():
    data = _product("X", [("youtube", "9Lnk_to-sGg"), ("youtube", "9Lnk_to-sGg"), ("wistia", "hn5qre2m03a"),
                          ("youtube", '"><script>x'), ("youtube", None), ("youtube", "2z4RdOo2NFQ")])
    assert metadata.trailers(data) == metadata.compact(data)["videos"] == ["9Lnk_to-sGg", "2z4RdOo2NFQ"]
    assert metadata.trailers({}) == []


def test_trailer_may_come_from_an_edition_but_not_from_a_bundle(monkeypatch):
    import json
    packs = {1: _product("Classic RPG Bundle", [("youtube", "aaaaaaaaaaa")]), 2: _product("Cyberpunk 2077™: Ultimate Edition", [("youtube", "bbbbbbbbbbb")])}
    monkeypatch.setattr(metadata, "_get", lambda url, limit=0: json.dumps(packs[int(url.split("/games/")[1].split("?")[0])]))
    assert metadata.pack_trailers(_product("Cyberpunk 2077", packs=[1, 2])) == ["bbbbbbbbbbb"]
    assert metadata.pack_trailers(_product("Cyberpunk 2077", packs=[1])) == []
    assert metadata.pack_trailers(_product("Cyber", packs=[2])) == []


def test_trailer_picture_falls_back_to_the_small_one(tmp_path, monkeypatch, app):
    import io
    import json
    import urllib.error
    from PIL import Image
    from app import config, db, metadata as live
    asked, png = [], io.BytesIO()
    Image.new("RGB", (480, 360), "red").save(png, "PNG")

    def get(url, limit=0):
        asked.append(url.rsplit("/", 1)[1])
        if "maxres" in url:
            raise urllib.error.HTTPError(url, 404, "no", {}, None)
        return png.getvalue()
    monkeypatch.setattr(live, "_get", get)
    monkeypatch.setattr(config, "IMAGE_DIR", tmp_path)
    db.run("INSERT INTO meta(product_id,json) VALUES('77',?)", json.dumps({"images": {"shots": []}, "videos": ["9Lnk_to-sGg"]}))
    assert app.get("/api/img/77/video?n=0").status_code == 200 and asked == ["maxresdefault.jpg", "hqdefault.jpg"]
    assert app.get("/api/img/77/video?n=0").status_code == 200 and len(asked) == 2  # from the cache
    assert app.get("/api/img/77/video?n=1").status_code == 404
    db.run("DELETE FROM meta WHERE product_id='77'")


def test_details_from_before_trailers_are_fetched_again(app, finish):
    import json
    import time
    from app import db, metadata as live
    finish()  # the library loads in the background, and would fill the batch
    db.run("UPDATE games SET owned=0")
    now = time.time()
    for pid, blob, error in (("old", {"description": 'say "videos": ['}, None), ("new", {"videos": []}, None), ("failed", {}, "HTTP 500")):
        db.run("INSERT INTO games(slug,product_id,title) VALUES(?,?,?)", f"t-{pid}", f"t-{pid}", pid)
        db.run("INSERT INTO meta(product_id,json,fetched_at,error) VALUES(?,?,?,?)", f"t-{pid}", json.dumps(blob), now, error)
    assert [r["pid"] for r in live._due() if r["pid"].startswith("t-")] == ["t-old"]
    db.run("DELETE FROM games WHERE slug LIKE 't-%'")
    db.run("UPDATE games SET owned=1")
    db.run("DELETE FROM meta WHERE product_id LIKE 't-%'")


def test_page_may_frame_only_the_trailer_player(app):
    policy = app.get("/").headers["content-security-policy"]
    assert "frame-src https://www.youtube-nocookie.com" in policy and "default-src 'self'" in policy
