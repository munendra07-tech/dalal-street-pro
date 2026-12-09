"""Security tests: sessions, CSRF, lockout, ownership, input limits, headers.

Needs the seeded database (python -m scripts.seed_demo) and sql/07_auth_security.sql.
Run: pytest tests/test_security.py -v
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.database import query
from app.main import app
from app.security import limiter, password_problems

GOOD_PASSWORD = "Quiet-Harbor-2031"


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    limiter.reset()
    yield
    limiter.reset()


def new_user(client=None, password=GOOD_PASSWORD):
    """Register a fresh user on its own client (own cookie jar). Returns (client, body)."""
    client = client or TestClient(app)
    name = "t_" + uuid.uuid4().hex[:10]
    r = client.post("/auth/register", json={"username": name, "email": f"{name}@example.com", "password": password})
    assert r.status_code == 201, r.text
    return client, r.json()


def csrf(client):
    return {"X-CSRF-Token": client.cookies.get("dsp_csrf")}


def pid(body):
    return body["portfolios"][0]["portfolio_id"]


# ---- passwords --------------------------------------------------------------------

@pytest.mark.parametrize("pw", ["short1A!", "alllowercase123", "password123", "Password@123", "aaaaBBBB1111"])
def test_weak_passwords_are_rejected(pw):
    assert password_problems(pw, "someone", "someone@example.com")


def test_password_cannot_contain_username():
    assert password_problems("Priya_kumar-2031", "priya_kumar", "")


def test_good_password_passes():
    assert password_problems(GOOD_PASSWORD, "priya", "priya@example.com") == []


def test_register_reports_each_password_problem():
    r = TestClient(app).post("/auth/register", json={"username": "t_" + uuid.uuid4().hex[:8],
                                                     "email": "x@example.com", "password": "password123"})
    assert r.status_code == 422
    assert len(r.json()["detail"]["problems"]) >= 2


@pytest.mark.parametrize("field, value", [("username", "a"), ("username", "bad name!"), ("email", "not-an-email"),
                                          ("starting_balance", 10**12), ("risk_profile", "YOLO"), ("phone", "12ab")])
def test_register_validates_fields(field, value):
    body = {"username": "t_" + uuid.uuid4().hex[:8], "email": "ok@example.com", "password": GOOD_PASSWORD, field: value}
    assert TestClient(app).post("/auth/register", json=body).status_code == 422


def test_duplicate_username_is_rejected_case_insensitively():
    _, body = new_user()
    r = TestClient(app).post("/auth/register", json={"username": body["username"].upper(), "email": "other@example.com",
                                                     "password": GOOD_PASSWORD})
    assert r.status_code == 409


def test_password_hash_is_never_returned():
    client, body = new_user()
    assert "password_hash" not in str(body)
    assert "password_hash" not in client.get("/auth/me").text


# ---- sessions and cookies -----------------------------------------------------------

def test_login_sets_httponly_session_cookies():
    client, body = new_user()
    fresh = TestClient(app)
    r = fresh.post("/auth/login", data={"username": body["username"], "password": GOOD_PASSWORD})
    assert r.status_code == 200
    cookies = r.headers.get_list("set-cookie")
    access = next(c for c in cookies if c.startswith("dsp_access="))
    refresh = next(c for c in cookies if c.startswith("dsp_refresh="))
    csrf_cookie = next(c for c in cookies if c.startswith("dsp_csrf="))
    assert "HttpOnly" in access and "HttpOnly" in refresh and "HttpOnly" not in csrf_cookie
    assert "Path=/auth" in refresh
    assert "samesite=lax" in access.lower()
    assert r.headers["cache-control"] == "no-store"


def test_wrong_password_and_unknown_user_get_the_same_answer():
    _, body = new_user()
    a = TestClient(app).post("/auth/login", data={"username": body["username"], "password": "Wrong-Password-99"})
    b = TestClient(app).post("/auth/login", data={"username": "nobody_" + uuid.uuid4().hex[:6], "password": "Wrong-Password-99"})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_account_locks_after_repeated_failures():
    _, body = new_user()
    c = TestClient(app)
    for _ in range(5):
        assert c.post("/auth/login", data={"username": body["username"], "password": "Wrong-Password-99"}).status_code == 401
    locked = c.post("/auth/login", data={"username": body["username"], "password": GOOD_PASSWORD})
    assert locked.status_code == 429 and "Retry-After" in locked.headers
    query("UPDATE users SET locked_until=NULL WHERE username=%s", (body["username"],))
    assert c.post("/auth/login", data={"username": body["username"], "password": GOOD_PASSWORD}).status_code == 200


def test_login_is_rate_limited_per_address():
    c = TestClient(app)
    codes = [c.post("/auth/login", data={"username": f"x{i}", "password": "nope-nope-1A"}).status_code for i in range(25)]
    assert 429 in codes


def test_refresh_rotates_and_detects_reuse():
    client, _ = new_user()
    old = client.cookies.get("dsp_refresh")
    r = client.post("/auth/refresh", headers=csrf(client))
    assert r.status_code == 200
    assert client.cookies.get("dsp_refresh") != old

    thief = TestClient(app)
    thief.cookies.set("dsp_refresh", old, path="/auth")
    thief.cookies.set("dsp_csrf", "x")
    assert thief.post("/auth/refresh", headers={"X-CSRF-Token": "x"}).status_code == 401
    # Reuse revoked the whole family, so the legitimate refresh token is dead too.
    assert client.post("/auth/refresh", headers=csrf(client)).status_code == 401


def test_logout_ends_the_session():
    client, _ = new_user()
    refresh_token = client.cookies.get("dsp_refresh")
    assert client.post("/auth/logout", headers=csrf(client)).status_code == 200
    again = TestClient(app)
    again.cookies.set("dsp_refresh", refresh_token, path="/auth")
    again.cookies.set("dsp_csrf", "x")
    assert again.post("/auth/refresh", headers={"X-CSRF-Token": "x"}).status_code == 401


def test_logout_all_invalidates_existing_access_tokens():
    client, body = new_user()
    token = body["access_token"]
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert client.post("/auth/logout-all", headers=csrf(client)).status_code == 200
    assert TestClient(app).get("/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_change_password_signs_out_other_devices_but_not_this_one():
    phone, body = new_user()
    laptop = TestClient(app)
    assert laptop.post("/auth/login", data={"username": body["username"], "password": GOOD_PASSWORD}).status_code == 200

    bad = phone.post("/auth/change-password", headers=csrf(phone),
                     json={"current_password": "Not-My-Password-1", "new_password": "Brand-New-Pass-77"})
    assert bad.status_code == 400
    ok = phone.post("/auth/change-password", headers=csrf(phone),
                    json={"current_password": GOOD_PASSWORD, "new_password": "Brand-New-Pass-77"})
    assert ok.status_code == 200
    assert phone.get("/auth/me").status_code == 200
    assert laptop.get("/auth/me").status_code == 401
    assert TestClient(app).post("/auth/login", data={"username": body["username"], "password": "Brand-New-Pass-77"}).status_code == 200


def test_tampered_token_is_rejected():
    _, body = new_user()
    head, payload, sig = body["access_token"].split(".")
    forged = f"{head}.{payload}.{sig[::-1]}"
    assert TestClient(app).get("/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


# ---- CSRF and origin ------------------------------------------------------------------

def test_cookie_requests_need_the_csrf_header():
    client, body = new_user()
    trade = {"ticker": "TCS", "trade_type": "BUY", "quantity": 1, "price": 100}
    assert client.post(f"/portfolio/{pid(body)}/trade", json=trade).status_code == 403
    assert client.post(f"/portfolio/{pid(body)}/trade", json=trade, headers={"X-CSRF-Token": "guess"}).status_code == 403
    assert client.post(f"/portfolio/{pid(body)}/trade", json=trade, headers=csrf(client)).status_code == 200


def test_bearer_requests_need_no_csrf_header():
    _, body = new_user()
    api = TestClient(app)
    r = api.post(f"/portfolio/{pid(body)}/trade", headers={"Authorization": f"Bearer {body['access_token']}"},
                 json={"ticker": "TCS", "trade_type": "BUY", "quantity": 1, "price": 100})
    assert r.status_code == 200


def test_unknown_origin_is_refused():
    client, body = new_user()
    r = client.post(f"/portfolio/{pid(body)}/trade", headers={**csrf(client), "Origin": "https://evil.example"},
                    json={"ticker": "TCS", "trade_type": "BUY", "quantity": 1, "price": 100})
    assert r.status_code == 403


# ---- ownership --------------------------------------------------------------------------

@pytest.mark.parametrize("path", [
    "/portfolio/{p}", "/portfolio/{p}/trades", "/portfolio/{p}/pnl", "/portfolio/{p}/sip",
    "/analytics/sector-breakdown/{p}", "/analytics/benchmark/{p}", "/mf/holdings/{p}",
])
def test_cannot_read_someone_elses_portfolio(path):
    _, alice = new_user()
    mallory, _ = new_user()
    assert mallory.get(path.format(p=pid(alice))).status_code == 404


def test_cannot_trade_in_someone_elses_portfolio():
    alice_client, alice = new_user()
    mallory, _ = new_user()
    r = mallory.post(f"/portfolio/{pid(alice)}/trade", headers=csrf(mallory),
                     json={"ticker": "TCS", "trade_type": "BUY", "quantity": 1, "price": 100})
    assert r.status_code == 404
    assert alice_client.get(f"/portfolio/{pid(alice)}/trades").json() == []


def test_cannot_read_someone_elses_dividends():
    _, alice = new_user()
    mallory, _ = new_user()
    assert mallory.get(f"/analytics/dividends/{alice['user_id']}").status_code == 404


def test_research_portfolio_risk_needs_the_owner():
    _, alice = new_user()
    q = f"/research/ask?q=analyze my portfolio risk&portfolio_id={pid(alice)}"
    assert TestClient(app).get(q).status_code == 401
    mallory, _ = new_user()
    assert mallory.get(q).status_code == 404


def test_leaderboard_masks_other_users():
    client, body = new_user()
    rows = client.get("/analytics/leaderboard").json()
    for row in rows:
        if not row["is_you"]:
            assert "*" in row["username"]
        assert "cash" not in row and "user_id" not in row
    assert not any(r["username"].startswith("demo_") for r in rows)


# ---- input limits -----------------------------------------------------------------------

@pytest.mark.parametrize("change", [{"quantity": -5}, {"quantity": 0}, {"price": -1}, {"ticker": "DROP TABLE"},
                                    {"notes": "x" * 501}, {"quantity": 10**9}])
def test_trade_input_is_bounded(change):
    client, body = new_user()
    trade = {"ticker": "TCS", "trade_type": "BUY", "quantity": 1, "price": 100, **change}
    assert client.post(f"/portfolio/{pid(body)}/trade", json=trade, headers=csrf(client)).status_code == 422


def test_oversized_body_is_refused():
    client, body = new_user()
    r = client.post(f"/portfolio/{pid(body)}/trade", headers=csrf(client), content=b"x" * 1_100_000)
    assert r.status_code == 413


# ---- demo accounts ----------------------------------------------------------------------

def test_demo_accounts_cannot_sign_in_with_a_password_or_change_settings():
    assert TestClient(app).post("/auth/login", data={"username": "demo_investor", "password": "anything-1A"}).status_code == 401
    guest = TestClient(app)
    assert guest.post("/auth/guest?profile=investor").status_code == 200
    assert guest.post("/auth/logout-all", headers=csrf(guest)).status_code == 403
    assert guest.post("/auth/change-password", headers=csrf(guest),
                      json={"current_password": "x", "new_password": GOOD_PASSWORD}).status_code == 403


def test_demo_usernames_are_reserved():
    r = TestClient(app).post("/auth/register", json={"username": "demo_mine", "email": "d@example.com", "password": GOOD_PASSWORD})
    assert r.status_code == 400


# ---- headers and errors -------------------------------------------------------------------

def test_security_headers_are_set():
    h = TestClient(app).get("/stocks/").headers
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"
    assert h["referrer-policy"] == "no-referrer"
    assert "default-src 'none'" in h["content-security-policy"]


def test_cors_allows_only_known_sites():
    c = TestClient(app)
    ok = c.options("/auth/me", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"})
    bad = c.options("/auth/me", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert "access-control-allow-origin" not in bad.headers


def test_auth_events_are_recorded():
    _, body = new_user()
    TestClient(app).post("/auth/login", data={"username": body["username"], "password": "Wrong-Password-99"})
    events = {r["event"] for r in query("SELECT event FROM auth_events WHERE user_id=%s", (body["user_id"],), fetch=True)}
    assert {"REGISTER", "LOGIN_FAIL"} <= events
