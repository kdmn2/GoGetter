"""The user's Steam games on GOG, against canned answers from GOG and Steam."""
import json
import urllib.error
import urllib.parse

import pytest


@pytest.fixture
def world(app, monkeypatch):
    from app import db, steam
    db.run("INSERT INTO games(slug,product_id,title,details) VALUES('sl_have','500','Have It','{}')")
    db.run("INSERT INTO games(slug,product_id,title,details) VALUES('sl_title','501','Have By Title','{}')")
    offers = {  # GOG number: title, type, state, now, full
        "100": ("Plain Game", "game", "default", "7.49", "9.99"), "200": ("Old Shooter Remastered", "pack", "default", "4.00", "20.00"),
        "201": ("Old Shooter Giant Bundle", "pack", "default", "90.00", "90.00"), "300": ("Title Match\u2122: Gold Edition", "game", "default", "0", "0"),
        "400": ("Later", "game", "coming-soon", "5.00", "5.00"), "500": ("Have It", "game", "default", "5.00", "5.00")}
    names = {1: ("Plain Game", 0), 2: ("Old Shooter", 0), 3: ("Title Match", 0), 4: ("Later", 0), 5: ("Have It", 0), 6: ("Have by title!", 0),
             12: ("Old Shooter Remastered", 0), 7: ("Some DLC", 4), 8: ("Collection Classic", 4), 9: ("Soundtrack", 11)}
    links = {1: ("game", ["100"]), 2: ("game", ["199"]), 4: ("game", ["400"]), 5: ("game", ["500", "100"]), 7: ("dlc", ["100"]), 8: ("game", ["100"]), 10: ("game", ["100"]), 12: ("game", [])}
    state = {"asked": [], "broken": set()}

    def get(url, limit=0):
        parts = urllib.parse.urlsplit(url)
        last = parts.path.rsplit("/", 1)[1]
        state["asked"].append(url)
        if parts.hostname == "catalog.gog.com":
            assert "country" in url and "CountryCode" not in url
            out = {"pages": 1, "products": [{
                "id": i, "title": t, "productType": k, "productState": s, "storeLink": "https://www.gog.com/en/game/x", "releaseDate": "2001.02.03",
                "price": {"final": f"${n}", "base": f"${b}", "finalMoney": {"amount": n}, "baseMoney": {"amount": b}}} for i, (t, k, s, n, b) in offers.items()]}
        elif parts.hostname == "gamesdb.gog.com":
            if int(last) in state["broken"] or int(last) not in links:
                raise urllib.error.HTTPError(url, 500 if int(last) in state["broken"] else 404, "", {}, None)
            kind, ids = links[int(last)]
            out = {"title": {"*": f"Withdrawn {last}"}, "type": kind, "first_release_date": "2019-01-25T00:00:00+0000" if last == "12" else None, "game": {"releases": [{"platform_id": "gog", "external_id": i} for i in ids] + [{"platform_id": "epic", "external_id": "100"}]}}
        elif parts.hostname == "api.gog.com":
            out = {"_links": {"isIncludedInGames": [{"id": 201}, {"id": 200}]} if last == "199" else {}}
        else:
            ids = [i["appid"] for i in json.loads(dict(urllib.parse.parse_qsl(parts.query))["input_json"])["ids"]]
            out = {"response": {"store_items": [{"id": i, "name": names[i][0], "type": names[i][1]} if i in names else {"id": i, "success": 8} for i in ids]}}
        return json.dumps(out).encode()
    monkeypatch.setattr(steam, "_get", get)
    yield state
    db.run("DELETE FROM games WHERE slug LIKE 'sl_%'")
    db.run("DELETE FROM steam_owned")
    db.run("DELETE FROM offers")
    db.kv_set("offers_at", 0)


def paste(app, apps, country="us"):
    return app.post("/api/steam/owned", json={"apps": apps, "country": country})


def test_steam_games_are_found_on_gog(app, world):
    from app import steamlib
    assert app.get("/api/steam/owned").json()["saved_at"] is None
    assert paste(app, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]).json() == {"count": 11}
    assert app.get("/api/steam/owned").json()["waiting"] == 11
    steamlib.run()
    d = app.get("/api/steam/owned").json()
    got = {g["appid"]: (g["how"], g["offer"], g["final"], g["discount"]) for g in d["games"]}
    assert got == {1: ("same", "Plain Game", "$7.49", 25), 2: ("pack", "Old Shooter Remastered", "$4.00", 80), 3: ("title", "Title Match\u2122: Gold Edition", "$0", 0),
                   8: ("same", "Plain Game", "$7.49", 25), 10: ("same", "Plain Game", "$7.49", 25)}
    assert next(g["title"] for g in d["games"] if g["appid"] == 10) == "Withdrawn 10"  # Steam no longer names it
    # 5 and 6 are in the GOG library already, 4 can't be bought yet, and DLC, soundtracks and unknown numbers don't count.
    assert d["owned"] == 2 and [g["appid"] for g in d["absent"]] == [4] and d["other"] == 3 and d["waiting"] == 0


def test_a_remake_is_not_the_old_game_of_that_name(app, world):
    from app import db, steamlib
    paste(app, [12])
    steamlib.run()
    assert [g["appid"] for g in app.get("/api/steam/owned").json()["absent"]] == [12]  # 2019, and GOG's is from 2001
    db.run("UPDATE steam_owned SET year=2003")
    assert app.get("/api/steam/owned").json()["games"][0]["how"] == "title"


def test_pasting_again_replaces_the_list_and_asks_only_about_new_games(app, world):
    from app import steamlib
    world["broken"] = {3}
    paste(app, [1, 2, 3, 5])
    steamlib.run()
    assert app.get("/api/steam/owned").json()["waiting"] == 1  # GOG failed on one; it stays due
    world["asked"].clear()
    world["broken"] = set()
    paste(app, [1, 3, 4])
    steamlib.run()
    assert sorted(u.rsplit("/", 1)[1] for u in world["asked"] if "gamesdb" in u) == ["3", "4"]
    assert not any("catalog" in u for u in world["asked"])
    assert app.get("/api/steam/owned").json()["total"] == 3
    paste(app, [1], "de")  # prices differ by country
    steamlib.run()
    assert any("countryCode=DE" in u for u in world["asked"])


def test_a_wrong_match_can_be_removed_and_brought_back(app, world):
    from app import steamlib
    paste(app, [1, 2])
    steamlib.run()
    hide = lambda appid, hidden: app.post("/api/steam/owned/hide", json={"appid": appid, "hidden": hidden}).status_code
    assert hide(1, True) == 200
    d = app.get("/api/steam/owned").json()
    assert [g["appid"] for g in d["games"]] == [2] and d["hidden"] == [{"appid": 1, "title": "Plain Game"}]
    paste(app, [1, 2])
    assert [g["appid"] for g in app.get("/api/steam/owned").json()["hidden"]] == [1]  # remembered
    assert hide(1, False) == 200 and hide(77, True) == 400
    assert app.post("/api/steam/owned/clear", json={}).status_code == 200
    world["asked"].clear()
    steamlib.run()
    assert app.get("/api/steam/owned").json()["saved_at"] is None and not world["asked"]


@pytest.mark.parametrize("apps,country", [([], "us"), (["1"], "us"), ([True], "us"), ([-5], "us"), ([1], "Poland"), (list(range(1, 50002)), "us")])
def test_bad_lists_are_refused(app, world, apps, country):
    from app import db
    assert paste(app, apps, country).status_code == 400
    assert not db.one("SELECT 1 FROM steam_owned")
