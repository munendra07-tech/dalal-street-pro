"""Browser tests for the running app.

Start the API (port 8000) and the site (port 3000) first, against a throwaway
database: these tests create an account and place trades. For that reason they
refuse to run against a remote address unless E2E_ALLOW_REMOTE=1.
"""
import os
import secrets
from urllib.parse import urlparse

import pytest
from playwright.sync_api import Browser, expect

from helpers import open_login

SITE = os.getenv("E2E_BASE_URL", "http://localhost:3000")

if urlparse(SITE).hostname not in ("localhost", "127.0.0.1", "::1") and os.getenv("E2E_ALLOW_REMOTE") != "1":
    raise pytest.UsageError(f"Refusing to create accounts and trades on {SITE}. Set E2E_ALLOW_REMOTE=1 if you mean it.")


@pytest.fixture(scope="session")
def base_url():
    return SITE


@pytest.fixture(scope="session")
def account(browser: Browser):
    """Register one user per run and keep its cookies.

    The API allows only a few sign-ups per hour, so the tests share this account.
    Only the buy test may change its holdings.
    """
    username = f"e2e_{secrets.token_hex(4)}"
    password = f"Aa1!{secrets.token_urlsafe(16)}"
    context = browser.new_context(base_url=SITE)
    page = context.new_page()
    open_login(page)
    page.get_by_role("button", name="Create an account").click()
    page.get_by_label("Username").fill(username)
    page.get_by_label("Email").fill(f"{username}@example.com")
    page.get_by_label("Password", exact=True).fill(password)
    page.get_by_label("Confirm password").fill(password)
    page.get_by_role("button", name="Create account", exact=True).click()
    expect(page.get_by_role("button", name="Sign out")).to_be_visible(timeout=15_000)
    state = context.storage_state()
    context.close()
    return {"username": username, "password": password, "state": state}


@pytest.fixture
def signed_in(browser: Browser, account):
    """A fresh tab already signed in as the shared account."""
    context = browser.new_context(base_url=SITE, storage_state=account["state"])
    page = context.new_page()
    page.goto("/")
    expect(page.get_by_role("button", name="Sign out")).to_be_visible(timeout=15_000)
    yield page
    context.close()
