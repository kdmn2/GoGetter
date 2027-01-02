"""Finds the games of a Steam account on GOG, with GOG's price, for someone who wants to own them there too.

Steam tells only a signed-in browser what an account owns, so the user copies that list from Steam and the page sends
the numbers in it. GOG's cross-store database then says which GOG game each one is; a title search in GOG's catalogue
covers what it misses. Names come from Steam's public store data. No account or API key is needed.
"""
import json
import threading
import time
import urllib.error
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from . import bus, config, db, settings, steam

MAX_AGE = 30 * 86400   # how long a game's match is trusted
OFFERS_AGE = 86400     # prices change daily
BATCH = 80
MOST = 50000
SAME_YEARS = 3         # a title match must be about as old: Resident Evil 2 is a 1998 game and a 2019 remake
GAME, DLC = 0, 4       # Steam's item types; old games sold only inside a collection are typed as DLC too
wake = threading.Event()
_live = {"progress": None, "error": None}


def fetch_offers(country):
    """Everything GOG sells as a game or a pack. Some games, like BioShock, are only sold inside a pack."""
    base = "https://catalog.gog.com/v1/catalog?" + urllib.parse.urlencode({
        "limit": 48, "order": "asc:title", "productType": "in:game,pack", "countryCode": country,
        "currencyCode": "USD", "locale": "en-US"})
    first = steam._json(f"{base}&page=1")
    with ThreadPoolExecutor(3) as pool:
        rest = list(pool.map(lambda n: steam._json(f"{base}&page={n}"), range(2, int(first["pages"]) + 1)))
    out = {}
    for p in (p for page in (first, *rest) for p in page["products"]):
        price, store = p.get("price"), p.get("storeLink") or ""
        if not price or p.get("productState") == "coming-soon" or steam.DEMO_TITLE.search(p["title"]) \
                or not store.startswith("https://www.gog.com/"):
            continue
        now, full = (float((price.get(k) or {}).get("amount") or 0) for k in ("finalMoney", "baseMoney"))
        year = (p.get("releaseDate") or "")[:4]
        out[str(p["id"])] = (str(p["id"]), p["title"], p.get("productType") or "game", store, now, price.get("final") or "",
                             price.get("base") or "", round(100 * (1 - now / full)) if full > now else 0,
                             (p.get("reviewsRating") or 0) / 10 or None, p.get("reviewsCount") or 0, int(year) if year.isdigit() else None)
    if not out:
        raise ValueError("GOG returned an empty catalogue")
    return list(out.values())


def _names(appids, country):
    """Steam's title and item type. Withdrawn games are missing from the answer."""
    query = {"ids": [{"appid": a} for a in appids], "context": {"language": "english", "country_code": country},
             "data_request": {"include_basic_info": False}}
    got = steam._json("https://api.steampowered.com/IStoreBrowseService/GetItems/v1/?input_json=" + urllib.parse.quote(json.dumps(query)))
    return {i["id"]: (i["name"], i.get("type", GAME)) for i in got["response"].get("store_items") or [] if i.get("name") and "id" in i}


def _gamesdb(appid):
    """(title, type, year, GOG numbers) from GOG's cross-store database, all empty when it doesn't know the game."""
    try:
        data = steam._json(f"https://gamesdb.gog.com/platforms/steam/external_releases/{int(appid)}")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None, None, None, []
        raise
    ids = [str(r["external_id"]) for r in (data.get("game") or {}).get("releases") or []
           if r.get("platform_id") == "gog" and str(r.get("external_id")).isdigit()]
    year = (data.get("first_release_date") or "")[:4]
    return (data.get("title") or {}).get("*"), data.get("type"), int(year) if year.isdigit() else None, ids


def _packs(product_id):
    """Packs that contain a GOG game, for games GOG doesn't sell on their own."""
    try:
        data = steam._json(f"https://api.gog.com/v2/games/{int(product_id)}?locale=en-US")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return []
        raise
    return [str(p["id"]) for p in (data.get("_links") or {}).get("isIncludedInGames") or [] if p.get("id")]


def save(apps, country):
    """Take over the list from Steam. What is already known about a game is kept."""
    if not isinstance(apps, list) or any(type(a) is not int or not 0 < a < 2 ** 32 for a in apps):
        raise ValueError("That isn't a list of Steam games. Copy the whole page Steam shows, and paste it again.")
    apps = set(apps)
    if not apps:
        raise ValueError("Steam's list is empty. Sign in to Steam in this browser, reload its page, and copy it again.")
    if len(apps) > MOST:
        raise ValueError("That list is too long to be one Steam library.")
    settings.update({"store_country": country})
    with db.lock:
        gone = [r["appid"] for r in db.rows("SELECT appid FROM steam_owned") if r["appid"] not in apps]
        db.many("DELETE FROM steam_owned WHERE appid=?", [(a,) for a in gone])
        db.many("INSERT OR IGNORE INTO steam_owned(appid) VALUES(?)", [(a,) for a in sorted(apps)])
    db.kv_set("steam_owned_at", time.time())
    wake.set()
    return len(apps)


def clear():
    db.run("DELETE FROM steam_owned")
    db.kv_set("steam_owned_at", None)


def hide(appid, hidden):
    """The user's word that a match is wrong, or that they don't want the game listed."""
    if not db.run("UPDATE steam_owned SET hidden=? WHERE appid=?", int(hidden), appid).rowcount:
        raise ValueError("This game isn't in your Steam list.")


def _step(label, done, total):
    if not db.one("SELECT 1 FROM steam_owned"):
        raise steam.Stopped()
    _live["progress"] = {"label": label, "done": done, "total": total}
    bus.publish("steam")


def _look_up(appid, name, kind, sold):
    """A row for one Steam number: its title, whether it's a game, and the GOG numbers that may be it."""
    title, sort, year, ids = None, None, None, []
    if kind in (GAME, DLC, None):
        title, sort, year, ids = _gamesdb(appid)
    game = kind == GAME or (kind in (DLC, None) and sort == "game")
    packs = []
    if game and ids and not sold.intersection(ids):
        packs = list(dict.fromkeys(p for i in ids[:3] for p in _packs(i)))
    return name or title, year, "game" if game else "other", json.dumps(ids), json.dumps(packs), time.time(), appid


def run():
    """One pass over whatever is due. Results are saved as they come, so an interrupted pass continues later."""
    if not db.one("SELECT 1 FROM steam_owned"):
        return
    country = settings.get()["store_country"]
    if db.kv_get("offers_country") != country or time.time() - db.kv_get("offers_at", 0) > OFFERS_AGE:
        _step("Reading GOG's prices", 0, 0)
        offers = fetch_offers(country)
        with db.lock:
            db.run("DELETE FROM offers")
            db.many("INSERT INTO offers(product_id,title,kind,store,price,final,base,discount,rating,votes,year) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?)", offers)
        db.kv_set("offers_country", country)
        db.kv_set("offers_at", time.time())
    sold = {r["product_id"] for r in db.rows("SELECT product_id FROM offers")}
    due = [r["appid"] for r in db.rows("SELECT appid FROM steam_owned WHERE COALESCE(checked_at,0) < ? ORDER BY appid", time.time() - MAX_AGE)]
    with ThreadPoolExecutor(4) as pool:
        for i in range(0, len(due), BATCH):
            _step("Finding your Steam games on GOG", i, len(due))
            batch = due[i:i + BATCH]
            names = _names(batch, country)
            found = list(pool.map(lambda a: steam._try(_look_up, a, *names.get(a, (None, None)), sold), batch))
            if sum(f is None for f in found) > len(batch) / 2:
                raise ValueError("most lookups failed")
            db.many("UPDATE steam_owned SET title=?,year=?,kind=?,gog=?,packs=?,checked_at=? WHERE appid=?", [f for f in found if f])


def _loop():
    while True:
        try:
            run()
            _live["error"] = None
        except steam.Stopped:
            pass
        except Exception as exc:  # noqa: BLE001 - try again later, whatever it was
            _live["error"] = f"GOG or Steam didn't answer as expected ({str(exc)[:120] or type(exc).__name__}). Trying again within the hour."
        finally:
            _live["progress"] = None
            bus.publish("steam")
        wake.wait(3600)
        wake.clear()


def start():
    if not config.DEMO:  # the demo has made-up results
        threading.Thread(target=_loop, daemon=True, name="steamlib").start()


def view():
    rows = db.rows("SELECT * FROM steam_owned")
    offers = {r["product_id"]: r for r in db.rows("SELECT * FROM offers")}
    exact, loose = {}, {}
    for o in sorted(offers.values(), key=lambda o: (o["kind"] != "game", o["price"])):
        exact.setdefault(steam.norm(o["title"]), []).append(o)
        loose.setdefault(steam.norm(steam.plain(o["title"])), []).append(o)
    have = db.rows("SELECT product_id, title FROM games WHERE owned=1")
    have_ids, have_titles = {r["product_id"] for r in have}, {steam.norm(r["title"]) for r in have}

    def best(ids):
        return min((offers[i] for i in ids if i in offers), key=lambda o: (o["kind"] != "game", o["price"]), default=None)

    def by_title(title, year):
        found = exact.get(steam.norm(title), []) + loose.get(steam.norm(steam.plain(title)), [])
        return next((o for o in found if not year or not o["year"] or abs(year - o["year"]) <= SAME_YEARS), None)
    games, absent, owned, hidden, other = [], [], 0, [], 0
    for r in rows:
        if r["kind"] != "game" or not r["title"]:
            other += r["checked_at"] is not None
            continue
        ids, packs, name = json.loads(r["gog"] or "[]"), json.loads(r["packs"] or "[]"), steam.norm(r["title"])
        item = {"appid": r["appid"], "title": r["title"]}
        offer, how = best(ids), "same"
        if not offer:
            offer, how = best(packs), "pack"
        if not offer:
            offer, how = by_title(r["title"], r["year"]), "title"
        if have_ids.intersection(ids) or name in have_titles or (offer and offer["product_id"] in have_ids):
            owned += 1
        elif r["hidden"]:
            hidden.append(item)
        elif offer:
            games.append({**item, "how": how, **{k: offer[k] for k in (
                "product_id", "kind", "store", "price", "final", "base", "discount", "rating", "votes", "year")}, "offer": offer["title"]})
        else:
            absent.append(item)
    for part in (games, absent, hidden):
        part.sort(key=lambda g: g["title"].lower())
    return {"saved_at": db.kv_get("steam_owned_at") if rows else None, "offers_at": db.kv_get("offers_at"),
            "country": settings.get()["store_country"], "progress": _live["progress"], "error": _live["error"], "total": len(rows),
            "waiting": sum(r["checked_at"] is None for r in rows), "owned": owned, "other": other,
            "games": games, "absent": absent, "hidden": hidden}
