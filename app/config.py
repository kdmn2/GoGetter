"""Paths and environment. Everything persistent lives under CONFIG_DIR and DOWNLOAD_DIR."""
import os
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("CONFIG_DIR", "/config")).resolve()
DOWNLOAD_DIR = Path(os.environ.get("DOWNLOAD_DIR", "/downloads")).resolve()
DEMO = os.environ.get("DEMO", "").lower() in ("1", "true", "yes")
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
_demo_bin = Path(__file__).resolve().parent.parent / "demo" / "fake_lgogdownloader.py"
LGOG_BIN = os.environ.get("LGOG_BIN") or (str(_demo_bin) if DEMO else "lgogdownloader")

LGOG_CONF = CONFIG_DIR / "lgogdownloader"           # XDG_CONFIG_HOME/lgogdownloader
LGOG_CACHE = CONFIG_DIR / "cache" / "lgogdownloader"  # XDG_CACHE_HOME/lgogdownloader
LGOG_XML = LGOG_CACHE / "xml"
IMAGE_DIR = CONFIG_DIR / "images"
LOG_DIR = CONFIG_DIR / "logs"
DB_PATH = CONFIG_DIR / "gogetter.db"


def ensure_dirs():
    for d in (CONFIG_DIR, LGOG_CONF, LGOG_CACHE, LGOG_XML, IMAGE_DIR, LOG_DIR):
        d.mkdir(parents=True, exist_ok=True)
    # The app was first called Keepsake; carry an existing library over, journal files included.
    if not DB_PATH.exists():
        for suffix in ("-wal", "-shm", ""):
            old = CONFIG_DIR / f"keepsake.db{suffix}"
            if old.exists():
                old.rename(CONFIG_DIR / f"{DB_PATH.name}{suffix}")


def child_env():
    env = dict(os.environ)
    env.pop("APP_PASSWORD", None)
    env["XDG_CONFIG_HOME"] = str(CONFIG_DIR)
    env["XDG_CACHE_HOME"] = str(CONFIG_DIR / "cache")
    env.setdefault("HOME", str(CONFIG_DIR))
    return env
