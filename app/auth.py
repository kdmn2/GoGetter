"""Optional single-password protection, enabled by APP_PASSWORD."""
import hashlib
import hmac
import os
import threading
import time

from . import config

COOKIE = "gogetter_session"
LIFETIME = 30 * 86400
_failures = []
_lock = threading.Lock()


def _secret():
    path = config.CONFIG_DIR / "secret.key"
    if not path.exists():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(os.urandom(32))
    # Binding the password into the key signs everyone out when it changes.
    return hashlib.sha256(path.read_bytes() + config.APP_PASSWORD.encode()).digest()


def required():
    return bool(config.APP_PASSWORD)


def issue():
    expires = str(int(time.time()) + LIFETIME)
    return expires + "." + hmac.new(_secret(), expires.encode(), hashlib.sha256).hexdigest()


def valid(token):
    if not required():
        return True
    expires, _, sig = (token or "").partition(".")
    if not expires.isascii() or not expires.isdigit() or not sig.isascii():
        return False
    good = hmac.new(_secret(), expires.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(good, sig) and int(expires) > time.time()


def check_password(password):
    """True, False, or None when there were too many wrong attempts in the last minute."""
    with _lock:
        now = time.time()
        _failures[:] = [t for t in _failures if now - t < 60]
        if len(_failures) >= 8:
            return None
        if hmac.compare_digest(password.encode(), config.APP_PASSWORD.encode()):
            return True
        _failures.append(now)
        return False
