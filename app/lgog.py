"""Runs lgogdownloader and understands what it prints.

Only one instance runs at a time: they share a cookie jar and token file. lgogdownloader also
deletes its cookies when a login check fails (even for a network blip), so every run is preceded by
the read-only --check-login-status and followed by restoring the session files if they vanished.
"""
import os
import re
import shutil
import signal
import subprocess
import threading
import time

from . import config, library, settings

SESSION_FILES = ("cookies.txt", "galaxy_tokens.json")
run_lock = threading.RLock()

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")
UNIT = {"B": 1, "KiB": 1 << 10, "MiB": 1 << 20, "GiB": 1 << 30, "TiB": 1 << 40}
PROGRESS_RE = re.compile(r"^\s*-?(?:nan|\d+)%.*?([\d.]+)/([\d.]+)MiB @ (-?[\w.]+?)([KM]iB)/s ETA: ?(.*)$")
THREAD_RE = re.compile(r"^#(\d+) (.+)$")
THREAD_DONE_RE = re.compile(r"^#(\d+): Finished$")
TOTAL_RE = re.compile(r"^(?:Total: (-?[\w.]+?)([KM]iB)/s \| )?Remaining: (\d+)(?: \(.*?\))?(?: ETA: (.*))?$")
STEP_RE = re.compile(r"^(Getting product data|Getting game names|Getting game info) (\d+) / (\d+)$")
STAMP_RE = re.compile(r"^\d{4}-\w{3}-\d\d \d\d:\d\d:\d\d (?:\[Thread #\d+\] )?")
CHUNK_RE = re.compile(r"^Chunk (\d+) \((\d+) bytes\): ?(.*)$")
STATUS_RE = re.compile(r"^(OK|ND|MD5|FS) (\S+) (.+?)(?: (\d+))?(?: ([0-9a-fA-F]{32}))?$")
LIST_RE = re.compile(r"^(?:\x1b\[(?P<color>[\d;]+)m)?(?P<slug>[^\s\x1b]+)(?: \[(?P<updates>\d+)\])?(?:\x1b\[0m)?$")


class NotLoggedIn(Exception):
    pass


class Stopped(Exception):
    pass


def _rate(value, unit):
    try:
        v = float(value)
    except ValueError:
        return 0.0
    return v * UNIT[unit] if v == v and v >= 0 else 0.0


class Parser:
    """Feeds on output lines, keeps live progress, and returns the lines worth logging."""

    def __init__(self, raw=False):
        self.raw = raw  # keep every line, for commands that print JSON
        self.threads = {}
        self.current = 0
        self.rate = 0.0
        self.eta = ""
        self.remaining = None
        self.step = None
        self.completed, self.failed, self.errors, self.results = [], [], [], []
        self._last = None

    def feed(self, raw):
        line = ANSI_RE.sub("", raw).rstrip()
        if not line.strip():
            return None
        if self.raw and not STEP_RE.match(line):
            return line
        if m := THREAD_RE.match(line):
            self.current = int(m[1])
            t = self.threads.setdefault(self.current, {})
            if t.get("file") != m[2]:
                self.threads[self.current] = {"file": m[2], "done": 0, "total": 0, "rate": 0}
            return None
        if m := THREAD_DONE_RE.match(line):
            self.threads.pop(int(m[1]), None)
            return None
        if m := PROGRESS_RE.match(line):
            t = self.threads.setdefault(self.current, {"file": ""})
            t.update(done=int(float(m[1]) * UNIT["MiB"]), total=int(float(m[2]) * UNIT["MiB"]),
                     rate=_rate(m[3], m[4]), eta=m[5].strip())
            self.rate = sum(x.get("rate", 0) for x in self.threads.values())
            return None
        if m := TOTAL_RE.match(line):
            if m[1]:
                self.rate = _rate(m[1], m[2])
            self.remaining, self.eta = int(m[3]), (m[4] or "").strip()
            return None
        if m := STEP_RE.match(line):
            self.step = {"label": m[1], "done": int(m[2]), "total": int(m[3])}
            return None
        if m := CHUNK_RE.match(line):
            self.step = {"label": "Checking parts", "done": int(m[1]) + 1, "total": 0}
            if m[3].strip() in ("", "OK"):
                return None
        if line.startswith("Chunks hashed "):
            return None

        text = STAMP_RE.sub("", line)
        if m := re.match(r"^Download complete: (.+) \(@ .*\)$", text) or re.match(r"^Skipping complete file: (.+)$", text):
            self.completed.append(m[1].rsplit("/", 1)[-1])
        elif m := re.match(r"^Download complete \((.+)\): (.+)$", text):
            self.failed.append(m[2])
            self.errors.append(f"{m[2]}: {m[1]}")
        elif m := re.match(r"^(?:Downloading: |Repairing file )(.+)$", text):
            self.threads = {0: {"file": m[1].rsplit("/", 1)[-1], "done": 0, "total": 0, "rate": 0}}
            self.current = 0
        elif m := STATUS_RE.match(text):
            self.results.append({"code": m[1], "owner": m[2], "name": m[3]})
        elif re.search(r"^Failed to|^Error:|Not enough free space|failed to refresh login|is not directory|"
                       r"^Can't |Invalid value for|Unrecognized option|Invalid JSON|Empty JSON|retry limit reached", text):
            self.errors.append(text)
        if text == self._last:
            return None
        self._last = text
        return text

    def snapshot(self):
        threads = [dict(t, id=i) for i, t in sorted(self.threads.items()) if t.get("file")]
        return {"files": threads, "rate": self.rate, "eta": self.eta, "remaining": self.remaining, "step": self.step}


def split_output(buffer):
    """Progress lines end with \\r or \\n; return complete lines and the unfinished tail."""
    parts = re.split(rb"[\r\n]+", buffer)
    return [p.decode("utf-8", "replace") for p in parts[:-1]], parts[-1]


def execute(args, on_line=None, should_stop=None, parser=None):
    """Run lgogdownloader to completion. Returns (exit code, combined output lines)."""
    parser = parser or Parser()
    with run_lock:
        settings.write_lgog_config(library.blacklist_patterns())
        proc = subprocess.Popen([config.LGOG_BIN, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, env=config.child_env(), cwd=config.CONFIG_DIR,
                                start_new_session=True)
        stopped = threading.Event()
        finished = threading.Event()

        def watch():
            while not finished.wait(0.3):
                if should_stop and should_stop():
                    stopped.set()
                    _terminate(proc)
                    return

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        raw_lines, tail = [], b""
        try:
            while chunk := proc.stdout.read1(65536):
                lines, tail = split_output(tail + chunk)
                for line in lines:
                    text = parser.feed(line)
                    if text is not None:
                        raw_lines.append(line)
                        if on_line:
                            on_line(text)
            if tail:
                line = tail.decode("utf-8", "replace")
                text = parser.feed(line)
                if text is not None:
                    raw_lines.append(line)
                    if on_line:
                        on_line(text)
            code = proc.wait()
        finally:
            finished.set()
            watcher.join()
            proc.stdout.close()
    if stopped.is_set():
        raise Stopped()
    return code, raw_lines


def _terminate(proc):
    for sig, wait in ((signal.SIGINT, 6), (signal.SIGTERM, 4), (signal.SIGKILL, 4)):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        try:
            proc.wait(wait)
            return
        except subprocess.TimeoutExpired:
            continue


_login = {"ok": None, "at": 0.0}


def logged_in(max_age=0):
    """True/False from GOG, or the cached answer if it is recent enough."""
    if _login["ok"] is not None and time.time() - _login["at"] < max_age:
        return _login["ok"]
    if not all((config.LGOG_CONF / f).exists() for f in SESSION_FILES):
        ok = False
    else:
        with run_lock:
            _, lines = execute(["--check-login-status"])
        ok = any("Logged in" in line for line in lines)
    _login.update(ok=ok, at=time.time())
    return ok


def forget_login_check():
    _login.update(ok=None, at=0.0)


def known_login():
    """Last known state without contacting GOG."""
    if _login["ok"] is None:
        return all((config.LGOG_CONF / f).exists() for f in SESSION_FILES)
    return _login["ok"]


def _backup_dir():
    d = config.LGOG_CONF / "session-backup"
    d.mkdir(mode=0o700, exist_ok=True)
    return d


def backup_session():
    backup = _backup_dir()
    for name in SESSION_FILES:
        if (config.LGOG_CONF / name).exists():
            shutil.copy2(config.LGOG_CONF / name, backup / name)


def restore_session():
    backup = _backup_dir()
    for name in SESSION_FILES:
        target = config.LGOG_CONF / name
        if (backup / name).exists() and (not target.exists() or target.stat().st_size == 0):
            shutil.copy2(backup / name, target)


def stash_session():
    """Move the session aside before a new sign-in; restore_session() brings it back."""
    backup_session()
    for name in SESSION_FILES:
        (config.LGOG_CONF / name).unlink(missing_ok=True)


def session_run(args, **kw):
    """execute() for commands that need GOG: never lets a failed check destroy the session."""
    with run_lock:
        if not logged_in():
            raise NotLoggedIn()
        backup_session()
        try:
            return execute(args, **kw)
        finally:
            restore_session()


def sign_out():
    with run_lock:
        for name in SESSION_FILES:
            (config.LGOG_CONF / name).unlink(missing_ok=True)
        shutil.rmtree(config.LGOG_CONF / "session-backup", ignore_errors=True)
        _login.update(ok=False, at=time.time())


def parse_list(lines):
    """`--list games` output -> slug: (update count, is_new). Colour marks new games."""
    out = {}
    for line in lines:
        m = LIST_RE.match(line.strip())
        if m and library.valid_slug(m["slug"]):
            out[m["slug"]] = (int(m["updates"] or 0), (m["color"] or "") == "01;34")
    return out


def version():
    try:
        out = subprocess.run([config.LGOG_BIN, "--version"], capture_output=True, text=True, timeout=10,
                             env=config.child_env()).stdout
        return out.strip().splitlines()[0] if out.strip() else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""
