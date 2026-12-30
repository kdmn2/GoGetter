"""The Steam comparison against canned answers from GOG and Steam."""
import json
import urllib.error
import urllib.parse

import pytest


@pytest.fixture
def world(app, monkeypatch):
    from app import db, settings, steam
    owned = {"o1": "Both Stores", "o2": "Withdrawn", "o3": "Unmatched Twin\u2122", "o4": "Only Here"}
    for pid, title in owned.items():
        db.run("INSERT INTO games(slug,product_id,title,details) VALUES(?,?,?,'{}')", f"steam_{pid}", pid, title)
    catalogue = {**owned, "c1": "Missing Gem", "c2": "Everywhere", "c3": "Gem Demo", "c4": "Later", "c5": "only here!", "c6": "Broken"}
    links = {"o1": [10], "o2": [20], "c2": [30]}
    state = {"sold": {10, 30, 40}, "asked": [], "broken": {"c6"}}

    def product(pid):
        return {"id": pid, "title": catalogue[pid], "productState": "coming-soon" if pid == "c4" else "default",
                "releaseDate": "1999.01.02", "storeLink": "https://www.gog.com/en/game/x", "operatingSystems": ["osx"],
                "genres": [{"name": "Strategy"}], "developers": ["Dev"], "reviewsRating": 45, "reviewsCount": 9}

    def get(url, limit=0):
        parts = urllib.parse.urlsplit(url)
        query = dict(urllib.parse.parse_qsl(parts.query))
        state["asked"].append(url)
        if parts.hostname == "catalog.gog.com":
            half = list(catalogue)[::2] if query["page"] == "1" else list(catalogue)[1::2]
            out = {"pages": 2, "products": [product(p) for p in half]}
        elif parts.hostname == "gamesdb.gog.com":
            pid = parts.path.rsplit("/", 1)[1]
            if pid not in links:
                raise urllib.error.HTTPError(url, 500 if pid in state["broken"] else 404, "", {}, None)
            out = {"game": {"releases": [{"platform_id": "steam", "external_id": str(i)} for i in links[pid]]
                            + [{"platform_id": "steam", "external_id": "steam_x"}, {"platform_id": "epic", "external_id": "10"}]}}
        elif parts.hostname == "api.steampowered.com":
            ids = [i["appid"] for i in json.loads(query["input_json"])["ids"]]
            out = {"response": {"store_items": [{"id": i, "visible": True, **({"best_purchase_option": {}} if i in state["sold"] else {})} for i in ids]}}
        else:
            out = {"items": [{"type": "app", "id": 40, "name": "UNMATCHED TWIN"}, {"type": "app", "id": 10, "name": "Unmatched Twin 2"}]}
        return json.dumps(out).encode()
    monkeypatch.setattr(steam, "_get", get)
    monkeypatch.setattr(steam, "SEARCH_PAUSE", 0)
    settings.update({"steam_enabled": True, "store_country": "pl"})
    yield state
    db.run("DELETE FROM games WHERE slug LIKE 'steam_%'")
    db.run("DELETE FROM steam")
    db.run("DELETE FROM catalogue")
    db.kv_set("catalogue_at", 0)


def test_owned_and_missing_games_are_sorted_out(app, world):
    from app import steam
    steam.run()
    got = {s: (lambda r: (r["steam"], r["appid"]))(app.get(f"/api/library/steam_{s}").json()) for s in ("o1", "o2", "o3", "o4")}
    assert got == {"o1": ("yes", 10), "o2": ("unavailable", 20), "o3": ("yes", 40), "o4": ("no", None)}
    d = app.get("/api/steam").json()
    # Not listed: sold on Steam, a demo, unreleased, owned under another number, and one GOG failed to answer for.
    assert [(g["title"], g["state"], g["platforms"], g["rating"]) for g in d["games"]] == [("Missing Gem", "no", ["mac"], 4.5)]
    assert d["owned"] == {"yes": 2, "unavailable": 1, "no": 1, "unknown": 0} and d["waiting"] == 1
    assert all("country_code%22%3A+%22PL" in u or "country_code%22%3A%20%22PL" in u for u in world["asked"] if "GetItems" in u)

    # Next pass asks only about the game that failed.
    world["asked"].clear()
    world["broken"].clear()
    steam.run()
    assert [u.rsplit("/", 1)[1] for u in world["asked"] if "gamesdb" in u] == ["c6"]
    assert not any("catalog.gog.com" in u for u in world["asked"])


def test_corrections_win_and_can_be_undone(app, world):
    from app import steam
    steam.run()
    titles = lambda: [g["title"] for g in app.get("/api/steam").json()["games"]]
    mark = lambda pid, value: app.post("/api/steam/mark", json={"product_id": pid, "value": value}).status_code
    assert mark("c1", "yes") == 200 and "Missing Gem" not in titles()
    assert app.get("/api/steam").json()["marked"] == [{"product_id": "c1", "title": "Missing Gem"}]
    assert mark("c1", None) == 200 and "Missing Gem" in titles()
    assert mark("o4", "yes") == 200 and app.get("/api/library/steam_o4").json()["steam"] == "yes"
    assert mark("nope", "yes") == 404 and mark("c1", "maybe") == 400


def test_another_country_compares_again_and_turning_off_stops(app, world):
    from app import settings, steam
    steam.run()
    world["asked"].clear()
    world["sold"].discard(10)
    r = app.post("/api/steam/start", json={"country": "de"})
    assert r.status_code == 200 and settings.get()["store_country"] == "DE"
    steam.run()
    assert app.get("/api/library/steam_o1").json()["steam"] == "unavailable"
    settings.update({"steam_enabled": False, "store_country": "FR"})
    with pytest.raises(steam.Stopped):
        steam.run()


def test_collections_and_other_editions_count_as_sold(app, world, monkeypatch):
    from app import db, steam
    get = steam._get

    def answers(url, limit=0):
        if "GetItems" in url:
            items = json.loads(get(url))["response"]["store_items"]
            return json.dumps({"response": {"store_items": [
                {**i, "type": 4 if i["id"] == 20 else 0, "unlisted": i["id"] == 21} for i in items]}}).encode()
        if "storesearch" in url:
            return json.dumps({"items": [{"type": "app", "id": 40, "name": "Only Here: Enhanced Edition"}]}).encode()
        return get(url)
    monkeypatch.setattr(steam, "_get", answers)
    db.run("INSERT INTO steam(product_id,state,checked_at) VALUES('o2','unavailable',9e9)")  # from the older matching
    db.kv_set("steam_matching", 1)
    db.kv_set("steam_country", "PL")
    db.run("UPDATE games SET title='Only Here Diamond' WHERE slug='steam_o4'")
    steam.run()
    assert [app.get(f"/api/library/steam_{s}").json()["steam"] for s in ("o2", "o3", "o4")] == ["yes", "no", "yes"]


@pytest.mark.parametrize("title,same", [
    ("Neverwinter Nights Diamond", "Neverwinter Nights: Enhanced Edition"), ("XCOM: Enemy Unknown Complete Pack", "XCOM: Enemy Unknown"),
    ("Sid Meier's Civilization IV\u00ae: The Complete Edition", "Sid Meier's Civilization\u00ae IV"), ("Quake II (Original)", "Quake II"),
    ("Raptor 2010 Edition", "Raptor - 2015 Edition")])
def test_editions_of_one_game(title, same):
    from app.steam import norm, plain
    assert norm(plain(title)) == norm(plain(same))


def test_different_games_stay_different():
    from app.steam import norm, plain
    for a, b in (("Moto Racer 2", "Moto Racer"), ("Prey (2006)", "Prey"), ("GEX", "GEX Trilogy"), ("Gold", "Complete"),
                 ("Jazz Jackrabbit Collection", "Jazz Jackrabbit"), ("Quake II RTX", "Quake II")):
        assert norm(plain(a)) != norm(plain(b))


def test_titles_must_match_exactly():
    from app.steam import DEMO_TITLE, norm
    assert norm("Pok\u00fas\u2122: The Game") == norm("POKUS - the game") and norm("Prey (2006)") != norm("Prey")
    assert DEMO_TITLE.search("Cyber Tile Demo") and not DEMO_TITLE.search("Demolition Racer")
