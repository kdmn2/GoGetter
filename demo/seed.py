"""Fills an empty DEMO=1 instance: a signed-in account with some games downloaded and some outdated."""
import json
import os
import time

from app import config, db, lgog, library, settings

from . import fake_lgogdownloader as fake


def run():
    if db.one("SELECT 1 FROM games"):
        return
    for name in lgog.SESSION_FILES:
        (config.LGOG_CONF / name).write_text("{}\n")
    state = config.LGOG_CONF / "demo-state.json"
    state.write_text(json.dumps({"release": 0}))
    os.environ.setdefault("DEMO_DELAY", "0")
    lgog.execute(["--update-cache"])
    library.import_cache({})
    slugs = [r["slug"] for r in db.rows("SELECT slug FROM games ORDER BY slug")]
    now = time.time()
    for slug in slugs:
        db.run("UPDATE games SET first_seen=? WHERE slug=?", now - 86400 * (20 + fake.digest(slug) % 1500), slug)
    here = [s for s in slugs if fake.digest(s) % 100 < 55 or fake.bumped(s, 1)]
    partial = here[5] if len(here) > 5 else None
    for slug in here:
        files, _, _ = library.inspect(library.load(slug))
        when = now - 86400 * (2 + fake.digest(slug) % 200)
        for i, f in enumerate(x for x in files if x["wanted"]):
            if slug == partial and i:
                continue
            path = config.DOWNLOAD_DIR / f["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            size = fake.exact_size(f["size"], f["name_on_disk"])
            path.touch()
            os.truncate(path, size // 2 if slug == partial else size)
            os.utime(path, (when, when))
        library.rescan(slug, record_complete=slug != partial, announce=False)
    damaged = []
    for slug in here[2:3]:
        files, _, _ = library.inspect(library.load(slug))
        damaged = [f["name_on_disk"] for f in files if f["state"] == "ok"][:1]
    state.write_text(json.dumps({"release": 1, "damaged": damaged}))
    lgog.execute(["--update-cache"])
    listed = lgog.parse_list(lgog.execute(["--list", "games"])[1])
    changes, _ = library.import_cache(listed)
    for slug, title, what in changes:
        db.event("update", f"{title} changed on GOG: {what}", slug)
    leftovers = config.DOWNLOAD_DIR / "old_backup_2019"
    leftovers.mkdir(parents=True, exist_ok=True)
    (leftovers / "saves.tar.gz").touch()
    os.truncate(leftovers / "saves.tar.gz", 734003200)
    for tag, picks in (("Comfort games", (3, 11, 20)), ("Co-op nights", (7, 30)), ("Finished", (1, 14, 25, 40))):
        for i in picks:
            if i < len(slugs):
                db.run("INSERT OR IGNORE INTO game_tags VALUES(?,?)", slugs[i], tag)
    for i in (3, 9, 22):
        if i < len(slugs):
            db.run("UPDATE games SET favorite=1 WHERE slug=?", slugs[i])
    for i, verdict in ((1, "works"), (5, "needs-work"), (8, "ported"), (12, "works"), (17, "broken")):
        if i < len(slugs):
            db.run("UPDATE games SET linux=? WHERE slug=?", verdict, slugs[i])
    for r in db.rows("SELECT slug, product_id FROM games"):
        n = fake.digest(r["slug"]) % 10
        db.run("INSERT INTO steam VALUES(?,?,?,NULL,?)", r["product_id"], "yes" if n < 7 else "unavailable" if n == 7 else "no", 220 if n < 8 else None, now)
    for i, (title, developer, year, genre, state) in enumerate((
            ("Conqueror A.D. 1086", "Software Sorcery", 1995, "Strategy", "no"), ("Conquests of Camelot", "Sierra On-Line", 1990, "Adventure", "no"),
            ("Dangerous Dave Pack", "Softdisk", 1990, "Action", "no"), ("Fallen Haven", "Micomeq", 1997, "Strategy", "no"),
            ("Kane and Lynch: Dead Men", "IO Interactive", 2007, "Action", "unavailable"), ("King of the Monsters", "SNK", 1991, "Action", "no"),
            ("The Super Spy", "SNK", 1990, "Action", "no"), ("Quake 4", "Raven Software", 2005, "Action", "yes"))):
        db.run("INSERT INTO catalogue VALUES(?,?,?,?,?,?,?,?,?)", f"99{i}", title, "https://www.gog.com/en/games", developer, year,
               json.dumps([genre]), json.dumps(["windows"] + ["linux"] * (i % 3 == 0)), 3.5 + i / 10, 20 * i)
        db.run("INSERT INTO steam VALUES(?,?,?,NULL,?)", f"99{i}", state, 8080 if state != "no" else None, now)
    shop = "https://www.gog.com/en/games"
    for i, (title, kind, price, base, off, rating, year) in enumerate((
            ("BioShock\u2122 Remastered", "pack", 3.99, 19.99, 80, 4.1, 2016), ("Cuphead", "game", 13.99, 19.99, 30, 4.8, 2017),
            ("Disco Elysium - The Final Cut", "game", 9.99, 39.99, 75, 4.8, 2019), ("Baldur's Gate 3", "game", 59.99, 59.99, 0, 4.7, 2023),
            ("Beneath a Steel Sky (1994)", "game", 0, 0, 0, 4.6, 1994), ("DUSK", "game", 19.99, 19.99, 0, 4.7, 2018))):
        db.run("INSERT INTO offers VALUES(?,?,?,?,?,?,?,?,?,?,?)", f"88{i}", title, kind, shop, price, f"${price}", f"${base}", off, rating, 900 - i, year)
    for appid, title, gog, packs in (
            (7670, "BioShock\u2122", ["1"], ["880"]), (268910, "Cuphead", ["881"], []), (632470, "Disco Elysium", ["882"], []), (1086940, "Baldur's Gate 3", ["883"], []),
            (1368340, "Beneath a Steel Sky", ["884"], []), (519860, "DUSK", [], []), (413150, "Stardew Valley", [], []), (620, "Portal 2", [], []), (70, "Half-Life", [], [])):
        db.run("INSERT INTO steam_owned VALUES(?,?,NULL,'game',?,?,0,?)", appid, title, json.dumps(gog), json.dumps(packs), now)
    db.run("INSERT INTO steam_owned VALUES(378648,'The Witcher 3: Wild Hunt - Blood and Wine',NULL,'other','[]','[]',0,?)", now)
    db.kv_set("steam_owned_at", now)
    db.kv_set("offers_at", now)
    settings.update({"steam_enabled": True, "store_country": "PL"})
    db.kv_set("catalogue_at", now)
    for slug in ("stardew_valley", "hollow_knight", "beyond_good_and_evil"):
        db.run("UPDATE games SET watched=1 WHERE slug=?", slug)
    db.kv_set("last_check", now)
    db.kv_set("last_watch", now)
    os.environ.pop("DEMO_DELAY", None)
