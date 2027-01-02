"""Data Health is for admins only (ADMIN_USERNAMES). Demo guests never count as admins."""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.authz import is_admin
from app.main import app


def test_is_admin_reads_the_setting(monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAMES", " Owner_One , second ")
    assert is_admin({"username": "owner_one"})
    assert is_admin({"username": "SECOND"})
    assert not is_admin({"username": "someone_else"})


def test_nobody_is_admin_when_unset(monkeypatch):
    monkeypatch.delenv("ADMIN_USERNAMES", raising=False)
    assert not is_admin({"username": "owner_one"})


def test_demo_guest_is_never_admin(monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAMES", "demo_investor")
    assert not is_admin({"username": "demo_investor"})


@pytest.fixture(autouse=True)
def _fresh_limits():
    from app.security import limiter
    limiter.reset()


def _signed_in_client(username):
    c = TestClient(app)
    r = c.post("/auth/register", json={
        "username": username, "email": f"{username}@test.com",
        "password": "Quiet-Harbor-2031", "risk_profile": "MODERATE",
    })
    assert r.status_code == 201, r.text
    return c


def test_data_health_is_403_for_a_normal_user(monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAMES", "")
    c = _signed_in_client("plain_" + uuid.uuid4().hex[:8])
    assert c.get("/admin/data-health/").status_code == 403
    assert c.get("/auth/me").json()["admin"] is False


def test_data_health_is_200_for_an_admin(monkeypatch):
    name = "adm_" + uuid.uuid4().hex[:8]
    monkeypatch.setenv("ADMIN_USERNAMES", name)
    c = _signed_in_client(name)
    assert c.get("/auth/me").json()["admin"] is True
    r = c.get("/admin/data-health/")
    assert r.status_code == 200
    assert "stocks_tracked" in r.json()
