"""Browser tests for the running app.

Start the API (port 8000) and the site (port 3000) first, against a throwaway
database: these tests create an account and place trades.
"""
import os
import secrets

import pytest
from playwright.sync_api import Browser, expect

SITE = os.getenv("E2E_BASE_URL", "http://localhost:3000")


@pytest.fixture(scope="session")
def base_url():
    return SITE


def open_login(page):
    """The site opens on the landing page; the form is one click away."""
    page.goto("/")
    page.get_by_role("button", name="Sign in").first.click()
    expect(page.get_by_role("heading", name="Sign in")).to_be_visible()


@pytest.fixture(scope="session")
def account(browser: Browser):
    """Register one user per run and keep its cookies.

    The API allows only a few sign-ups per hour, so the tests share this account.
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
