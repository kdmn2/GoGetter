"""One SQLite connection guarded by a lock. Queries are tiny, so contention is not a concern."""
import json
import sqlite3
import threading
import time

from . import config

lock = threading.RLock()
_conn = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS games(
  slug TEXT PRIMARY KEY, product_id TEXT, title TEXT, details TEXT,
  owned INTEGER DEFAULT 1, is_new INTEGER DEFAULT 0, gog_flag INTEGER DEFAULT 0,
  first_seen REAL, favorite INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0, note TEXT DEFAULT '',
  auto_update INTEGER, overrides TEXT, skips TEXT DEFAULT '[]',
  complete_at REAL, complete_sig TEXT, summary TEXT, changed_at REAL);
CREATE TABLE IF NOT EXISTS game_tags(slug TEXT, tag TEXT, PRIMARY KEY(slug, tag));
CREATE TABLE IF NOT EXISTS records(
  slug TEXT, key TEXT, path TEXT, size INTEGER, api_size INTEGER, version TEXT,
  completed_at REAL, verified_at REAL, verify TEXT, PRIMARY KEY(slug, key));
CREATE TABLE IF NOT EXISTS meta(
  product_id TEXT PRIMARY KEY, json TEXT, color TEXT, fetched_at REAL, error TEXT);
CREATE TABLE IF NOT EXISTS steam(
  product_id TEXT PRIMARY KEY, state TEXT, appid INTEGER, manual TEXT, checked_at REAL);
CREATE TABLE IF NOT EXISTS catalogue(
  product_id TEXT PRIMARY KEY, title TEXT, store TEXT, developer TEXT, year INTEGER, genres TEXT,
  platforms TEXT, rating REAL, votes INTEGER);
CREATE TABLE IF NOT EXISTS steam_owned(
  appid INTEGER PRIMARY KEY, title TEXT, year INTEGER, kind TEXT, gog TEXT, packs TEXT, hidden INTEGER DEFAULT 0, checked_at REAL);
CREATE TABLE IF NOT EXISTS offers(
  product_id TEXT PRIMARY KEY, title TEXT, kind TEXT, store TEXT, price REAL, final TEXT, base TEXT, discount INTEGER,
  rating REAL, votes INTEGER, year INTEGER);
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT, slug TEXT, title TEXT, params TEXT,
  state TEXT, position REAL, trigger TEXT, message TEXT DEFAULT '', bytes INTEGER DEFAULT 0,
  created REAL, started REAL, finished REAL);
CREATE INDEX IF NOT EXISTS jobs_state ON jobs(state, position);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, kind TEXT, slug TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS views(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, query TEXT);
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
"""


def init():
    global _conn
    _conn = sqlite3.connect(config.DB_PATH, check_same_thread=False, isolation_level=None)
    _conn.row_factory = sqlite3.Row
    _conn.execute("PRAGMA journal_mode=WAL")
    _conn.execute("PRAGMA synchronous=NORMAL")
    _conn.executescript(SCHEMA)
    columns = {r["name"] for r in rows("PRAGMA table_info(games)")}
    if "watched" not in columns:
        run("ALTER TABLE games ADD COLUMN watched INTEGER DEFAULT 0")
    if "checked_at" not in columns:  # files compared with GOG's checksums, and when that was last attempted
        run("ALTER TABLE games ADD COLUMN check_tried_at REAL")
        run("ALTER TABLE games ADD COLUMN checked_at REAL")
        run("UPDATE games SET checked_at=(SELECT MAX(verified_at) FROM records r WHERE r.slug=games.slug)")
    first_linux = "linux" not in columns
    if first_linux:
        run("ALTER TABLE games ADD COLUMN linux TEXT")
    if not one("SELECT 1 FROM views"):
        for name, q in (
            ("Updates to fetch", "status:update"),
            ("Not downloaded yet", "status:none"),
            ("Runs on Linux", "platform:linux"),
            ("Bigger than 10 GB", "size:>10gb sort:size"),
        ):
            run("INSERT INTO views(name, query) VALUES(?,?)", name, q)
    if first_linux:
        run("INSERT INTO views(name, query) VALUES(?,?)", "To try on Linux", "platform:windows-only status:downloaded linux:untried")


def run(sql, *args):
    with lock:
        return _conn.execute(sql, args)


def many(sql, rows):
    with lock:
        _conn.execute("BEGIN")
        try:
            _conn.executemany(sql, rows)
            _conn.execute("COMMIT")
        except Exception:
            _conn.execute("ROLLBACK")
            raise


def rows(sql, *args):
    with lock:
        return [dict(r) for r in _conn.execute(sql, args).fetchall()]


def one(sql, *args):
    with lock:
        r = _conn.execute(sql, args).fetchone()
        return dict(r) if r else None


def kv_get(key, default=None):
    r = one("SELECT v FROM kv WHERE k=?", key)
    return json.loads(r["v"]) if r else default


def kv_set(key, value):
    run("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", key, json.dumps(value))


def event(kind, text, slug=None):
    run("INSERT INTO events(ts,kind,slug,text) VALUES(?,?,?,?)", time.time(), kind, slug, text)
