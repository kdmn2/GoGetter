"""Drives lgogdownloader's interactive login through a pseudo-terminal.

Credentials are typed into its prompts, never passed as arguments (visible in `ps`) or stored.
"""
import os
import pty
import re
import select
import subprocess
import threading
import time

from . import bus, config, lgog, library, settings

PROMPTS = (
    ("Email: ", "email"), ("Password: ", "password"),
    ("Authenticator security code: ", "totp"), ("Security code: ", "code"), ("URL: ", "url"),
)
TIMEOUT = 15 * 60


class Login:
    def __init__(self):
        self._lock = threading.Lock()
        self.state, self.error, self.url = "idle", "", ""
        self._answers = {}
        self._cond = threading.Condition()
        self._generation = 0
        self.on_success = None

    def view(self):
        return {"state": self.state, "error": self.error, "url": self.url}

    def _set(self, state, error=""):
        self.state, self.error = state, error
        bus.publish("login", **self.view())

    def start(self, email=None, password=None):
        browser = not email
        for v in (email, password):
            if v and re.search(r"[\x00-\x1f\x7f]", v):
                raise ValueError("The email or password contains characters GOG won't accept.")
        with self._lock:
            self.cancel()
            self._generation += 1
            gen = self._generation
            self._answers = {"email": email, "password": password}
            self.url = ""
            self._set("working")
        threading.Thread(target=self._run, args=(gen, browser), daemon=True).start()

    def cancel(self):
        with self._cond:
            self._generation += 1
            self._answers = {}
            self._cond.notify_all()
        if self.state not in ("idle", "done"):
            self._set("idle")

    def answer(self, value):
        value = (value or "").strip()
        if not value or re.search(r"[\x00-\x1f\x7f]", value) or len(value) > 3500:
            raise ValueError("That doesn't look right. Paste it again.")
        if self.state == "need_url" and "code=" not in value:
            raise ValueError("That address has no login code in it. Copy the full address of the page "
                             "GOG shows after you sign in; it contains “code=”.")
        if self.state in ("need_code", "need_totp") and len(value) != (4 if self.state == "need_code" else 6):
            raise ValueError(f"The code has {4 if self.state == 'need_code' else 6} characters.")
        key = {"need_code": "code", "need_totp": "totp", "need_url": "url"}.get(self.state)
        if not key:
            raise ValueError("The sign-in has ended. Start it again.")
        with self._cond:
            self._answers[key] = value
            self._cond.notify_all()
        self._set("working")

    def _wait_answer(self, kind, gen, deadline):
        waiting = {"code": "need_code", "totp": "need_totp", "url": "need_url"}.get(kind)
        with self._cond:
            if not self._answers.get(kind):
                if not waiting:
                    return None
                self._set(waiting)
            while not self._answers.get(kind) and gen == self._generation and time.time() < deadline:
                self._cond.wait(1)
            return self._answers.pop(kind, None) if gen == self._generation else None

    def _run(self, gen, browser):
        if not lgog.run_lock.acquire(timeout=5):
            if gen == self._generation:
                self._set("failed", "A download is running. Pause downloads, then sign in.")
            return
        proc = master = None
        try:
            settings.write_lgog_config(library.blacklist_patterns())
            lgog.stash_session()
            master, slave = pty.openpty()
            proc = subprocess.Popen([config.LGOG_BIN, "--browser-login" if browser else "--login"],
                                    stdin=slave, stdout=slave, stderr=slave, env=config.child_env(),
                                    cwd=config.CONFIG_DIR, start_new_session=True)
            os.close(slave)
            self._converse(gen, proc, master)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user
            if gen == self._generation:
                self._set("failed", f"Couldn't run lgogdownloader: {exc}")
        finally:
            if proc and proc.poll() is None:
                proc.kill()
                proc.wait()
            if master is not None:
                os.close(master)
            if self.state != "done":
                lgog.restore_session()  # a failed attempt must not sign out the working account
            lgog.forget_login_check()
            lgog.run_lock.release()
        if self.state == "done" and self.on_success:
            self.on_success()

    def _converse(self, gen, proc, master):
        text, handled, deadline = "", 0, time.time() + TIMEOUT
        while gen == self._generation and time.time() < deadline:
            ready, _, _ = select.select([master], [], [], 0.3)
            if ready:
                try:
                    data = os.read(master, 8192)
                except OSError:
                    data = b""
                if not data:
                    break
                text += lgog.ANSI_RE.sub("", data.decode("utf-8", "replace"))
            elif proc.poll() is not None:
                break
            pending = text[handled:]
            if m := re.search(r"https://auth\.gog\.com/auth\?\S+", pending):
                self.url = m[0]
            for prompt, kind in PROMPTS:
                if pending.endswith(prompt):
                    handled = len(text)
                    reply = self._wait_answer(kind, gen, deadline)
                    if reply is None:
                        return
                    time.sleep(0.15)  # the password prompt appears just before echo is disabled
                    os.write(master, (reply + "\n").encode())
                    break
        if gen != self._generation:
            return
        proc.wait(timeout=30)
        if "Login successful" in text and "HTTP: Login failed" not in text and "Galaxy: Login failed" not in text:
            self._set("done")
        elif time.time() >= deadline:
            self._set("failed", "The sign-in timed out. Start again.")
        elif "Failed to get auth code" in text or "Galaxy: Login failed" in text:
            self._set("failed", "GOG didn't accept the sign-in. Check your details, or sign in with your browser.")
        else:
            self._set("failed", "GOG couldn't be reached or refused the sign-in. Try again, or use your browser.")


login = Login()
