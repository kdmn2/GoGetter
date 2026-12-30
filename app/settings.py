"""User settings, their validation, and their translation into lgogdownloader's config.cfg."""
import os
import re

from . import config, db

PLATFORMS = [("windows", 1, "Windows"), ("mac", 2, "Mac"), ("linux", 4, "Linux")]
LANGUAGES = [(c, 1 << i, n) for i, (c, n) in enumerate([
    ("en", "English"), ("de", "German"), ("fr", "French"), ("pl", "Polish"), ("ru", "Russian"),
    ("cn", "Chinese"), ("cz", "Czech"), ("es", "Spanish"), ("hu", "Hungarian"), ("it", "Italian"),
    ("jp", "Japanese"), ("tr", "Turkish"), ("pt", "Portuguese"), ("ko", "Korean"), ("nl", "Dutch"),
    ("sv", "Swedish"), ("no", "Norwegian"), ("da", "Danish"), ("fi", "Finnish"),
    ("br", "Brazilian Portuguese"), ("sk", "Slovak"), ("bl", "Bulgarian"), ("uk", "Ukrainian"),
    ("es_mx", "Spanish (Latin America)"), ("ar", "Arabic"), ("ro", "Romanian"), ("he", "Hebrew"),
    ("th", "Thai")])]
INCLUDE = [("bi", 1, "Game installers"), ("be", 2, "Game extras"), ("bp", 4, "Game patches"),
           ("bl", 8, "Game language packs"), ("di", 16, "DLC installers"), ("de", 32, "DLC extras"),
           ("dp", 64, "DLC patches"), ("dl", 128, "DLC language packs")]
PLATFORM_BITS = {c: b for c, b, _ in PLATFORMS}
LANGUAGE_BITS = {c: b for c, b, _ in LANGUAGES}
INCLUDE_BITS = {c: b for c, b, _ in INCLUDE}

FILTER_DEFAULTS = {
    "platforms": ["windows", "linux"], "platform_mode": "all",
    "languages": ["en"], "language_mode": "all",
    "include": ["bi", "be", "bl", "di", "de", "dl"],
}
DEFAULTS = {
    **FILTER_DEFAULTS,
    "threads": 4, "limit_rate": 0, "retries": 3,
    "subdir_game": "%gamename%", "subdir_installers": "", "subdir_extras": "extras",
    "subdir_patches": "patches", "subdir_language_packs": "languagepacks", "subdir_dlc": "dlc/%dlcname%",
    "save_serials": True, "save_changelogs": True, "extras_checksums": True, "include_hidden": False,
    "check_enabled": True, "check_hours": 24, "watch_enabled": True, "watch_hours": 6, "auto_update": False, "auto_new": False,
    "window_enabled": False, "window_start": "01:00", "window_end": "07:00",
    "verify_enabled": False, "verify_at": "03:00", "verify_games": 5, "verify_days": 90,
    "delete_old": False, "reserve_gb": 2, "webhook_url": "",
    "steam_enabled": False, "store_country": "US",
}
NUMBER_NAMES = {"threads": "Files at the same time", "limit_rate": "Speed limit", "retries": "Retries for a failed file",
                "check_hours": "How often", "watch_hours": "Hours between checks", "reserve_gb": "Keep free",
                "verify_games": "Games each night", "verify_days": "Days between checks"}
TEMPLATE_VARS = {"platform", "gamename", "gamename_firstletter", "title", "title_stripped",
                 "dlcname", "dlc_title", "dlc_title_stripped", "version"}


def get():
    return {**DEFAULTS, **(db.kv_get("settings") or {})}


def _choice_list(value, allowed, name):
    if not isinstance(value, list) or not value or any(v not in allowed for v in value):
        raise ValueError(f"Choose at least one valid option for {name}.")
    return list(dict.fromkeys(value))


def clean_filter(data):
    out = {}
    for key, value in data.items():
        if key == "platforms":
            out[key] = _choice_list(value, PLATFORM_BITS, "platforms")
        elif key == "languages":
            out[key] = _choice_list(value, LANGUAGE_BITS, "languages")
        elif key == "include":
            out[key] = _choice_list(value, INCLUDE_BITS, "file types")
        elif key in ("platform_mode", "language_mode"):
            if value not in ("all", "first"):
                raise ValueError("Unknown preference mode.")
            out[key] = value
        else:
            raise ValueError(f"Unknown setting: {key}")
    return out


def _template(value, name, need=()):
    value = str(value).strip().strip("/")
    if any(p in ("..", ".") for p in value.split("/")) or re.search(r"[\x00-\x1f]", value):
        raise ValueError(f"{name}: use a folder path without . or .. parts.")
    for var in re.findall(r"%([^%/]*)%", value):
        if var not in TEMPLATE_VARS:
            raise ValueError(f"{name}: %{var}% isn't a supported placeholder.")
    if need and not any(f"%{n}%" in value for n in need):
        raise ValueError(f"{name}: include %{need[0]}% so each game gets its own folder.")
    return value


def update(data):
    cur = get()
    for key, value in data.items():
        if key not in DEFAULTS:
            raise ValueError(f"Unknown setting: {key}")
        if key in FILTER_DEFAULTS:
            value = clean_filter({key: value})[key]
        elif key.startswith("subdir_"):
            need = {"subdir_game": ("gamename", "title", "title_stripped"),
                    "subdir_dlc": ("dlcname", "dlc_title", "dlc_title_stripped")}.get(key, ())
            label = {"subdir_game": "Game folder", "subdir_dlc": "DLC folder"}.get(key, "Folder")
            value = _template(value, label, need)
            if key == "subdir_game" and ("%version%" in value or "%dlc" in value):
                raise ValueError("Game folder: %version% and DLC placeholders can't be used here.")
        elif key in ("window_start", "window_end", "verify_at"):
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(value)):
                raise ValueError("Use 24-hour times like 01:30.")
        elif key == "store_country":
            value = str(value).strip().upper()
            if not re.fullmatch(r"[A-Z]{2}", value):
                raise ValueError("Country: use two letters, like PL or US.")
        elif key == "webhook_url":
            value = str(value).strip()
            if value and not re.match(r"https?://\S+$", value):
                raise ValueError("The notification address must start with http:// or https://.")
        elif isinstance(DEFAULTS[key], bool):
            if not isinstance(value, bool):
                raise ValueError(f"{key} must be on or off.")
        else:
            lo, hi = {"threads": (1, 16), "limit_rate": (0, 10_000_000), "retries": (0, 50),
                      "check_hours": (1, 720), "watch_hours": (1, 720), "reserve_gb": (0, 10_000),
                      "verify_games": (1, 500), "verify_days": (1, 3650)}[key]
            try:
                value = int(value)
            except (TypeError, ValueError):
                raise ValueError(f"{NUMBER_NAMES[key]} must be a whole number.")
            if not lo <= value <= hi:
                raise ValueError(f"{NUMBER_NAMES[key]} must be between {lo} and {hi}.")
        cur[key] = value
    db.kv_set("settings", cur)
    return cur


def effective_filter(overrides):
    s = get()
    return {k: (overrides or {}).get(k, s[k]) for k in FILTER_DEFAULTS}


def filter_args(f):
    """lgogdownloader syntax: '+' combines options, ',' means 'first one that exists'."""
    return [
        "--platform", ("," if f["platform_mode"] == "first" else "+").join(f["platforms"]),
        "--language", ("," if f["language_mode"] == "first" else "+").join(f["languages"]),
        "--include", ",".join(f["include"]),
    ]


def write_lgog_config(blacklist):
    s = get()
    f = effective_filter(None)
    args = filter_args(f)
    # curl applies the limit to each connection, so split the total between threads.
    rate = max(1, s["limit_rate"] // s["threads"]) if s["limit_rate"] else 0
    conf = {
        "directory": str(config.DOWNLOAD_DIR), "platform": args[1], "language": args[3], "include": args[5],
        "exclude": "", "threads": s["threads"], "limit-rate": rate, "retries": s["retries"],
        "subdir-game": s["subdir_game"], "subdir-installers": s["subdir_installers"],
        "subdir-extras": s["subdir_extras"], "subdir-patches": s["subdir_patches"],
        "subdir-language-packs": s["subdir_language_packs"], "subdir-dlc": s["subdir_dlc"],
        "save-serials": s["save_serials"], "save-changelogs": s["save_changelogs"],
        "automatic-xml-creation": s["extras_checksums"], "include-hidden-products": s["include_hidden"],
        "no-unicode": True, "no-window-progress": True, "progress-interval": 500, "verbosity": 1,
        "unit-format": "IEC",
    }
    text = "# Written by GoGetter before every run. Change settings in the web UI instead.\n" + "".join(
        f"{k} = {str(v).lower() if isinstance(v, bool) else v}\n" for k, v in conf.items())
    _write(config.LGOG_CONF / "config.cfg", text)
    _write(config.LGOG_CONF / "blacklist.txt", "# Written by GoGetter: files you chose to skip.\n" +
           "".join(f"Rp {rx}\n" for rx in blacklist))


def _write(path, text):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
