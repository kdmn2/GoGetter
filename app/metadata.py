"""Adds genres, studios, artwork and ratings from GOG's public catalogue API (no account needed)."""
import html
import io
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from PIL import Image

from . import bus, config, db

wake = threading.Event()
MAX_AGE = 30 * 86400
RETRY_AGE = 2 * 86400
IMAGE_SIZES = {"cover": (342, 482), "hero": (1600, 900), "icon": (96, 96), "shot": (1280, 720)}
IMAGE_HOST = re.compile(r"^(images(-\d+)?\.gog(-statics)?\.com|.*\.gog-statics\.com)$")
_image_locks = {}
_locks_guard = threading.Lock()
Image.MAX_IMAGE_PIXELS = 60_000_000


def _get(url, limit=8 << 20):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; GoGetter)"})
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = resp.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Response too large")
    return data


def plain_text(markup):
    """GOG descriptions are HTML; keep paragraphs and list items, drop everything else."""
    text = re.sub(r"(?is)<(script|style).*?</\1>", "", markup or "")
    text = re.sub(r"(?i)<li[^>]*>", "\n• ", text)
    text = re.sub(r"(?i)<br\s*/?>|</(p|div|h\d|ul|ol|li)>|<(p|div|h\d|hr)[^>]*>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", "", text)).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def compact(data):
    emb, links = data.get("_embedded") or {}, data.get("_links") or {}
    prod = emb.get("product") or {}

    def names(key):
        return [x["name"] for x in emb.get(key) or [] if x.get("name")]

    def link(key):
        return (links.get(key) or {}).get("href")
    shots = [(s.get("_links") or {}).get("self", {}).get("href", "").replace("{formatter}", "1600")
             for s in (emb.get("screenshots") or [])[:12]]
    return {
        "developers": names("developers"), "publishers": names("publishers"), "genres": names("tags"),
        "themes": names("properties"), "features": names("features"),
        "series": (emb.get("series") or {}).get("name"),
        "released": (prod.get("globalReleaseDate") or prod.get("gogReleaseDate") or "")[:10],
        "description": plain_text(data.get("description")),
        "store": (links.get("store") or {}).get("href"), "forum": link("forum"), "support": link("support"),
        "images": {"cover": link("boxArtImage"), "hero": link("galaxyBackgroundImage") or link("backgroundImage"),
                   "icon": link("icon"), "shots": [s for s in shots if s]},
    }


def fetch(product_id):
    pid = urllib.parse.quote(str(product_id), safe="")
    out = compact(json.loads(_get(f"https://api.gog.com/v2/games/{pid}?locale=en-US")))
    try:
        rating = json.loads(_get(f"https://reviews.gog.com/v1/products/{pid}/averageRating?reviewer=verified_owner"))
        if rating.get("count"):
            out["rating"], out["votes"] = round(rating["value"], 1), rating["count"]
    except (OSError, ValueError):
        pass
    return out


def _cache_file(product_id, kind, index=0):
    pid = re.sub(r"\D", "", str(product_id)) or "0"
    return config.IMAGE_DIR / f"{pid}-{kind}{index if kind == 'shot' else ''}.jpg"


def image(product_id, kind, index=0):
    """Local path of a downscaled image, fetching it the first time. None if there isn't one."""
    path = _cache_file(product_id, kind, index)
    if path.exists():
        return path
    row = db.one("SELECT json FROM meta WHERE product_id=?", product_id)
    if not row or not row["json"]:
        return None
    images = json.loads(row["json"])["images"]
    if kind == "shot":
        url = images["shots"][index] if 0 <= index < len(images["shots"]) else None
    else:
        url = images.get(kind)
    parts = urllib.parse.urlsplit(url or "")
    if parts.scheme != "https" or not IMAGE_HOST.match(parts.hostname or ""):
        return None
    with _locks_guard:
        lock = _image_locks.setdefault(str(path), threading.Lock())
    with lock:
        if path.exists():
            return path
        try:
            img = Image.open(io.BytesIO(_get(url, 25 << 20)))
            img = img.convert("RGBA" if "A" in img.getbands() or "transparency" in img.info else "RGB")
        except (OSError, ValueError, Image.DecompressionBombError):
            return None
        if img.mode == "RGBA":
            flat = Image.new("RGB", img.size, (24, 40, 34))
            flat.paste(img, mask=img.split()[3])
            img = flat
        img.thumbnail(IMAGE_SIZES[kind], Image.LANCZOS)
        tmp = path.with_suffix(".tmp")
        img.save(tmp, "JPEG", quality=84, optimize=True, progressive=True)
        tmp.replace(path)
        return path


def spine_colour(path):
    """The cover's most characteristic colour: frequent, but favouring saturated over grey."""
    img = Image.open(path).convert("RGB").resize((48, 68))
    quant = img.quantize(8)
    palette = quant.getpalette()
    best, colour = -1, (60, 80, 72)
    for count, i in quant.getcolors():
        r, g, b = palette[i * 3:i * 3 + 3]
        hi, lo = max(r, g, b), min(r, g, b)
        sat = (hi - lo) / hi if hi else 0
        score = count ** 0.6 * (0.15 + sat) * (0.3 if hi < 45 or lo > 225 else 1)
        if score > best:
            best, colour = score, (r, g, b)
    return "#%02x%02x%02x" % colour


def _due():
    now = time.time()
    return db.rows(
        "SELECT g.product_id pid, g.slug FROM games g LEFT JOIN meta m ON m.product_id=g.product_id "
        "WHERE g.owned=1 AND g.product_id<>'' AND (m.product_id IS NULL OR m.fetched_at < "
        "CASE WHEN m.error IS NULL THEN ? ELSE ? END) ORDER BY m.fetched_at IS NOT NULL, g.title LIMIT 20",
        now - MAX_AGE, now - RETRY_AGE)


def _loop():
    while True:
        try:
            batch = _due()
        except Exception:  # noqa: BLE001
            batch = []
        for row in batch:
            pid, error, data, colour = row["pid"], None, None, None
            try:
                data = fetch(pid)
            except urllib.error.HTTPError as exc:
                error = f"HTTP {exc.code}"
            except (OSError, ValueError, KeyError, TypeError) as exc:
                error = str(exc)[:200] or type(exc).__name__
                if isinstance(exc, urllib.error.URLError):
                    wake.wait(60)  # offline: don't burn through the whole library
                    wake.clear()
            old = db.one("SELECT json FROM meta WHERE product_id=?", pid)
            blob = json.dumps(data) if data else (old or {}).get("json")
            db.run("INSERT INTO meta(product_id,json,fetched_at,error) VALUES(?,?,?,?) ON CONFLICT(product_id) DO UPDATE "
                   "SET json=excluded.json, fetched_at=excluded.fetched_at, error=excluded.error", pid, blob, time.time(), error)
            try:
                cover = image(pid, "cover")
                if cover:
                    colour = spine_colour(cover)
                    db.run("UPDATE meta SET color=? WHERE product_id=?", colour, pid)
            except Exception:  # noqa: BLE001 - artwork is optional
                pass
            bus.publish("game", slug=row["slug"])
            time.sleep(0.25)
        if not batch:
            wake.wait(600)
            wake.clear()


def start():
    threading.Thread(target=_loop, daemon=True, name="metadata").start()
