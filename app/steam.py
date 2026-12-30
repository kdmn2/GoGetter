"""Compares GOG with Steam: which owned games Steam sells too, and which GOG games it doesn't sell.

GOG's cross-store database (gamesdb) knows the Steam number of most games, but misses about one in nine, so those
are looked up on Steam by exact title before being called absent. It also keeps withdrawn games, so Steam is asked
what is really for sale. No account or API key is needed.
"""
import json
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from . import bus, config, db, settings
from .metadata import _get

STATES = ("yes", "unavailable", "no")  # sold; has a page but can't be bought; not found. NULL is "not compared yet"
MAX_AGE = 30 * 86400
CATALOGUE_AGE = 7 * 86400
SEARCH_PAUSE = 1.5  # Steam's store search refuses clients that hurry
BATCH = 80
MATCHING = 2  # raise when matching improves: everything not found on sale is then compared again
PART_OF_COLLECTION = 4  # Steam's item type for DLC, also used for old games sold only inside a collection
EDITION = re.compile(
    r"[\s:(\u2013-]+(the\s+)?((enhanced|definitive|complete|gold|diamond|platinum|goty|game of the year|deluxe|special|classic|"
    r"original|\d{4}(?=\s+edition))\s*)+(edition|pack|collection|version)?\)?\s*$", re.I)
DEMO_TITLE = re.compile(r"\b(demo|prologue|playtest)\s*$", re.I)
wake = threading.Event()
_live = {"progress": None, "error": None}


class Stopped(Exception):
    """Turned off, or set to another country, while running."""


def norm(title):
    text = unicodedata.normalize("NFKD", re.sub(r"[™®©]", "", title or "").lower())
    return "".join(c for c in text if c.isalnum())


def plain(title):
    """The title without its edition, which stores name differently: Diamond here, Enhanced Edition there."""
    title = re.sub(r"[™®©]", "", title or "")
    return EDITION.sub("", title) or title


def _json(url):
    for wait in (60, 180, None):
        try:
            return json.loads(_get(url, 16 << 20))
        except urllib.error.HTTPError as exc:
            if exc.code not in (403, 429) or wait is None:
                raise
            wake.wait(wait)
            wake.clear()


def fetch_catalogue(country):
    """Every game GOG sells, without packs (their games are listed on their own), demos and unreleased games."""
    base = "https://catalog.gog.com/v1/catalog?" + urllib.parse.urlencode({
        "limit": 48, "order": "asc:title", "productType": "in:game", "countryCode": country,
        "currencyCode": "USD", "locale": "en-US"})
    first = _json(f"{base}&page=1")
    with ThreadPoolExecutor(3) as pool:
        rest = list(pool.map(lambda n: _json(f"{base}&page={n}"), range(2, int(first["pages"]) + 1)))
    out = {}
    for p in (p for page in (first, *rest) for p in page["products"]):
        if p.get("productState") == "coming-soon" or DEMO_TITLE.search(p["title"]):
            continue
        year = (p.get("releaseDate") or "")[:4]
        store = p.get("storeLink") or ""
        out[str(p["id"])] = (
            str(p["id"]), p["title"], store if store.startswith("https://www.gog.com/") else None,
            ", ".join(p.get("developers") or []), int(year) if year.isdigit() else None,
            json.dumps([g["name"] for g in p.get("genres") or []]),
            json.dumps([{"osx": "mac"}.get(o, o) for o in p.get("operatingSystems") or []]),
            (p.get("reviewsRating") or 0) / 10 or None, p.get("reviewsCount") or 0)
    if not out:
        raise ValueError("GOG returned an empty catalogue")
    return list(out.values())


def _steam_ids(product_id):
    pid = urllib.parse.quote(str(product_id), safe="")
    try:
        data = _json(f"https://gamesdb.gog.com/platforms/gog/external_releases/{pid}")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return []
        raise
    ids = (r.get("external_id") for r in (data.get("game") or {}).get("releases") or [] if r.get("platform_id") == "steam")
    return [int(i) for i in ids if str(i).isdigit()]


def _try(fn, *args):
    """None when the server fails on this one game; it stays due and mustn't hold up the others."""
    try:
        return fn(*args)
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):
            raise
        return None


def _for_sale(appids, country):
    """Which of these Steam numbers can be bought, or are free, in this country."""
    out, appids = set(), sorted(set(appids))
    for i in range(0, len(appids), 100):
        query = {"ids": [{"appid": a} for a in appids[i:i + 100]], "context": {"language": "english", "country_code": country},
                 "data_request": {"include_basic_info": False}}
        got = _json("https://api.steampowered.com/IStoreBrowseService/GetItems/v1/?input_json=" + urllib.parse.quote(json.dumps(query)))
        for item in got["response"].get("store_items") or []:
            if item.get("visible") and not item.get("unlisted") and (
                    "best_purchase_option" in item or item.get("is_free") or item.get("type") == PART_OF_COLLECTION):
                out.add(item["id"])
    return out


def _search(title, country):
    """Steam numbers with this exact title, or failing that, the same title in another edition."""
    def ask(term):
        # Steam finds nothing when the punctuation differs from its own, so leave it out.
        term = " ".join(re.sub(r"[^\w'’&.]+", " ", re.sub(r"[™®©]", "", term)).split())
        query = urllib.parse.urlencode({"term": term, "l": "english", "cc": country})
        found = _json(f"https://store.steampowered.com/api/storesearch/?{query}").get("items") or []
        return [i for i in found if i.get("type", "app") == "app"]

    def same(items, by):
        return [int(i["id"]) for i in items if norm(by(i.get("name"))) == norm(by(title))]
    items = ask(title)
    exact = same(items, str)
    if exact:
        return exact
    if norm(plain(title)) != norm(title):
        time.sleep(SEARCH_PAUSE)
        items += ask(plain(title))
    return list(dict.fromkeys(same(items, plain)))


def _save(pid, state, appid):
    db.run("INSERT INTO steam(product_id,state,appid,checked_at) VALUES(?,?,?,?) ON CONFLICT(product_id) DO UPDATE "
           "SET state=excluded.state, appid=excluded.appid, checked_at=excluded.checked_at", pid, state, appid, time.time())


def _due():
    """Games to compare, owned ones first."""
    return db.rows(
        "SELECT p.product_id pid, p.title, MAX(p.owned) owned FROM ("
        " SELECT product_id, title, 1 owned FROM games WHERE owned=1 AND product_id<>''"
        " UNION ALL SELECT product_id, title, 0 FROM catalogue) p LEFT JOIN steam s ON s.product_id=p.product_id "
        "WHERE COALESCE(s.checked_at,0) < ? GROUP BY p.product_id ORDER BY owned DESC, p.title", time.time() - MAX_AGE)


def _step(label, done, total, country):
    s = settings.get()
    if not s["steam_enabled"] or s["store_country"] != country:
        raise Stopped()
    _live["progress"] = {"label": label, "done": done, "total": total}
    bus.publish("steam")


def run():
    """One pass over whatever is due. Results are saved as they come, so an interrupted pass continues later."""
    country = settings.get()["store_country"]
    if db.kv_get("steam_country") != country:
        db.run("UPDATE steam SET checked_at=0")
        db.kv_set("catalogue_at", 0)
        db.kv_set("steam_country", country)
    if db.kv_get("steam_matching") != MATCHING:
        db.run("UPDATE steam SET checked_at=0 WHERE state<>'yes'")
        db.kv_set("steam_matching", MATCHING)
    if time.time() - db.kv_get("catalogue_at", 0) > CATALOGUE_AGE:
        _step("Reading GOG's catalogue", 0, 0, country)
        rows = fetch_catalogue(country)
        with db.lock:
            db.run("DELETE FROM catalogue")
            db.many("INSERT INTO catalogue(product_id,title,store,developer,year,genres,platforms,rating,votes) "
                    "VALUES(?,?,?,?,?,?,?,?,?)", rows)
        db.kv_set("catalogue_at", time.time())
    due, unsure = _due(), []
    with ThreadPoolExecutor(4) as pool:
        for i in range(0, len(due), BATCH):
            _step("Matching games", i, len(due), country)
            batch = due[i:i + BATCH]
            ids = dict(zip((g["pid"] for g in batch), pool.map(lambda g: _try(_steam_ids, g["pid"]), batch)))
            failed = sum(found is None for found in ids.values())
            if failed > len(batch) / 2:
                raise ValueError(f"{failed} of {len(batch)} lookups failed")
            sold = _for_sale([a for found in ids.values() for a in found or []], country)
            for g in batch:
                if ids[g["pid"]] is None:
                    continue
                hit = next((a for a in ids[g["pid"]] if a in sold), None)
                if hit:
                    _save(g["pid"], "yes", hit)
                else:
                    unsure.append((g, ids[g["pid"]]))
    for i, (g, known) in enumerate(unsure):
        _step("Searching Steam by title", i, len(unsure), country)
        time.sleep(SEARCH_PAUSE)
        found = _try(_search, g["title"], country)
        if found is None:
            continue
        sold = _for_sale(found, country) if found else set()
        hit = next((a for a in found if a in sold), None)
        listed = known or found
        _save(g["pid"], "yes" if hit else "unavailable" if listed else "no", hit or (listed[0] if listed else None))


def _loop():
    while True:
        wait = 3600
        if settings.get()["steam_enabled"] and db.one("SELECT 1 FROM games WHERE owned=1"):
            try:
                run()
                _live["error"] = None
            except Stopped:
                wait = 1
            except Exception as exc:  # noqa: BLE001 - try again later, whatever it was
                _live["error"] = f"GOG or Steam didn't answer as expected ({str(exc)[:120] or type(exc).__name__}). Trying again within the hour."
            finally:
                if _live["progress"]:
                    _live["progress"] = None
                    bus.publish("library")
                bus.publish("steam")
        wake.wait(wait)
        wake.clear()


def start():
    if not config.DEMO:  # the demo has made-up results
        threading.Thread(target=_loop, daemon=True, name="steam").start()


def mark(product_id, value):
    """The user's correction, which outranks what was found. None removes it."""
    if value is not None and value not in ("yes", "no"):
        raise ValueError("Unknown Steam status.")
    db.run("INSERT INTO steam(product_id,manual) VALUES(?,?) ON CONFLICT(product_id) DO UPDATE SET manual=excluded.manual",
           product_id, value)


def view():
    s = settings.get()
    owned = db.rows("SELECT g.title, COALESCE(s.manual,s.state) state FROM games g LEFT JOIN steam s ON s.product_id=g.product_id WHERE g.owned=1")
    counts = {k: sum(r["state"] == k for r in owned) for k in STATES}
    counts["unknown"] = len(owned) - sum(counts.values())
    have = {norm(r["title"]) for r in owned}
    rest = [r for r in db.rows(
        "SELECT c.*, COALESCE(s.manual,s.state) state, s.manual, s.appid FROM catalogue c LEFT JOIN steam s ON s.product_id=c.product_id "
        "WHERE c.product_id NOT IN (SELECT product_id FROM games WHERE owned=1 AND product_id IS NOT NULL) ORDER BY c.title COLLATE NOCASE")
        if norm(r["title"]) not in have]
    games = [r for r in rest if r["state"] in ("no", "unavailable")]
    for r in games:
        r["genres"], r["platforms"] = json.loads(r["genres"] or "[]"), json.loads(r["platforms"] or "[]")
    return {"enabled": s["steam_enabled"], "country": s["store_country"], "progress": _live["progress"], "error": _live["error"],
            "catalogue_at": db.kv_get("catalogue_at"), "owned": counts, "catalogue": len(rest),
            "waiting": sum(r["state"] is None for r in rest), "games": games,
            "marked": [{"product_id": r["product_id"], "title": r["title"]} for r in rest if r["manual"] == "yes"]}
