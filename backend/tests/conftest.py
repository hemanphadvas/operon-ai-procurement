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

import pytest
from mongomock_motor import AsyncMongoMockClient
from fastapi.testclient import TestClient


@pytest.fixture
def server_mod():
    import server
    server.db = AsyncMongoMockClient()["operon_test"]
    return server


@pytest.fixture
def client(server_mod):
    with TestClient(server_mod.app) as c:  # runs startup: indexes + seed
        yield c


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
