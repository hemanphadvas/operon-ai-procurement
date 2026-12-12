import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ["STRIPE_SECRET_KEY"] = ""
os.environ["STRIPE_WEBHOOK_SECRET"] = "whsec_test_secret"
os.environ.pop("ANTHROPIC_API_KEY", None)
os.environ["OPERON_SLA_SWEEP_SECONDS"] = "0"
os.environ["OPERON_CLOSE_SWEEP_SECONDS"] = "0"
os.environ["OPERON_SEALED_KEY"] = "ab" * 32
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("OPERON_EMAIL_ALLOWLIST", None)
os.environ.pop("OPERON_DEMO_MODE", None)

import asyncio
import pytest
from mongomock_motor import AsyncMongoMockClient
from fastapi.testclient import TestClient


PORTAL = None          # the TestClient's event loop; all direct DB access from tests runs there


def run(coro):
    """Await a coroutine/future on the app's own loop (needed for Motor, harmless for mongomock)."""
    async def _await(x):
        return await x
    if PORTAL is not None:
        return PORTAL.call(_await, coro)
    return asyncio.new_event_loop().run_until_complete(coro)


class LazyMotorDb:
    """Real MongoDB for the tests: the Motor client is created on first use, inside the app's loop."""
    def __init__(self, url, name):
        self._url, self._name, self._db, self._client = url, name, None, None

    def _get(self):
        if self._db is None:
            from motor.motor_asyncio import AsyncIOMotorClient
            self._client = AsyncIOMotorClient(self._url, serverSelectionTimeoutMS=8000)
            self._db = self._client[self._name]
        return self._db

    def __getattr__(self, k):
        return getattr(self._get(), k)

    def __getitem__(self, k):
        return self._get()[k]


@pytest.fixture
def server_mod():
    """Set OPERON_TEST_MONGO_URL to run the whole suite against a real MongoDB (one fresh database per test)."""
    import server
    url = os.environ.get("OPERON_TEST_MONGO_URL")
    if url:
        import uuid
        name = f"operon_test_{uuid.uuid4().hex[:10]}"
        server.db = LazyMotorDb(url, name)
        yield server
        from pymongo import MongoClient
        MongoClient(url).drop_database(name)
    else:
        server.db = AsyncMongoMockClient()["operon_test"]
        yield server


@pytest.fixture
def client(server_mod):
    global PORTAL
    with TestClient(server_mod.app) as c:  # runs startup: indexes + seed
        PORTAL = c.portal
        yield c
        PORTAL = None


def login(client, name, email, role):
    r = client.post("/api/auth/demo-login", json={"name": name, "email": email, "role": role})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def mail(monkeypatch):
    """A fake Resend: records every payload that would leave the process. Allowlist = two test inboxes."""
    sent = []

    async def fake_deliver(payload):
        sent.append(payload)
        return {"id": f"msg_{len(sent)}"}

    import mailer
    monkeypatch.setattr(mailer, "_deliver", fake_deliver)
    monkeypatch.setenv("RESEND_API_KEY", "re_test_key")
    monkeypatch.setenv("OPERON_EMAIL_ALLOWLIST", "inbox1@test.dev, Inbox2@test.dev,buyer@test.dev")
    return sent


def simulate(client, cid, vendor_index=0):
    """The 'Simulated supplier' action is admin-only: act as an admin, then restore the caller's session."""
    saved = dict(client.cookies)
    client.cookies.clear()
    login(client, "Admin", "admin@test.dev", "admin")
    r = client.post(f"/api/simulate/bid/{cid}?vendor_index={vendor_index}")
    client.cookies.clear()
    for k, v in saved.items():
        client.cookies.set(k, v)
    return r
