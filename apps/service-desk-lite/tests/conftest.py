"""Test setup. Tests always run against a throw-away SQLite file.

Safety guard: if DATABASE_URL points anywhere other than SQLite or a local
CI Postgres, abort before a single test runs - a test suite that truncates
tables must never be able to reach a shared database.
"""
import os

import pytest

_url = os.environ.setdefault("DATABASE_URL", "sqlite:///./test-service-desk.db")
if not (_url.startswith("sqlite") or "@localhost" in _url or "@127.0.0.1" in _url):
    pytest.exit(f"refusing to run tests against non-local database: {_url.split('@')[-1]}", returncode=2)

os.environ.setdefault("ADMIN_TOKEN", "test-token")
os.environ.setdefault("SEED_FILE", os.path.join(os.path.dirname(__file__), "..", "data", "seed-services.json"))

from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    with TestClient(app) as c:  # runs lifespan -> create tables + seed
        yield c


@pytest.fixture()
def admin():
    return {"X-Admin-Token": "test-token"}
