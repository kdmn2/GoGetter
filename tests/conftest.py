import importlib
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    """The real app against the simulated lgogdownloader, with an empty library and a signed-in session."""
    base = tmp_path_factory.mktemp("gogetter")
    os.environ.update(CONFIG_DIR=str(base / "config"), DOWNLOAD_DIR=str(base / "dl"), DEMO="",
                      LGOG_BIN=str(ROOT / "demo" / "fake_lgogdownloader.py"), DEMO_SPEED="60000", DEMO_DELAY="0")
    (base / "dl").mkdir()
    os.environ["PATH"] = str(Path(sys.executable).parent) + ":" + os.environ["PATH"]
    for name in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[name]
    main = importlib.import_module("app.main")
    from app import config, lgog, metadata, settings, steam, steamlib
    metadata.start = steam.start = steamlib.start = lambda: None  # no network in tests
    config.ensure_dirs()
    for name in lgog.SESSION_FILES:
        (config.LGOG_CONF / name).write_text("{}\n")
    from fastapi.testclient import TestClient
    with TestClient(main.app) as client:
        client.headers["content-type"] = "application/json"
        settings.update({"reserve_gb": 0})
        yield client


@pytest.fixture
def finish(app):
    def wait(timeout=40):
        end = time.time() + timeout
        while time.time() < end:
            jobs = app.get("/api/jobs").json()
            if not jobs["active"]:
                return jobs["recent"]
            time.sleep(0.05)
        raise AssertionError(f"queue still busy: {jobs['active']}")
    return wait
