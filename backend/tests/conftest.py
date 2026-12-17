import os
import tempfile

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["RUN_BACKGROUND_WORKER"] = "false"
os.environ["SECRET_KEY"] = "test-secret-key-that-is-long-enough-123456"
os.environ["RISK_MODEL_PATH"] = "/nonexistent/model.joblib"
os.environ["SMS_WEBHOOK_SECRET"] = "hook"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import ratelimit  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed  # noqa: E402


@pytest.fixture()
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    ratelimit.reset()
    with SessionLocal() as s:
        seed(s)
        yield s


@pytest.fixture()
def client(db):
    with TestClient(app) as c:
        yield c


def login(client, username, password="demo1234"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture()
def asha(client):
    return login(client, "asha1")


@pytest.fixture()
def asha2(client):
    return login(client, "asha2")


@pytest.fixture()
def officer(client):
    return login(client, "officer1")


@pytest.fixture()
def admin(client):
    return login(client, "admin")
