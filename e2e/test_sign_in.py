from playwright.sync_api import Page, expect

from conftest import open_login


def test_empty_form_asks_for_username_and_password(page: Page):
    open_login(page)
    page.get_by_role("button", name="Sign in", exact=True).click()

    expect(page.get_by_text("Enter your username.")).to_be_visible()
    expect(page.get_by_text("Enter your password.")).to_be_visible()


def test_wrong_password_is_refused(page: Page, account):
    open_login(page)
    page.get_by_label("Username").fill(account["username"])
    page.get_by_label("Password", exact=True).fill("definitely-not-the-password")
    page.get_by_role("button", name="Sign in", exact=True).click()

    expect(page.get_by_text("Incorrect username or password.")).to_be_visible()
    expect(page.get_by_role("button", name="Sign out")).to_have_count(0)


def test_sign_in_then_sign_out(page: Page, account):
    open_login(page)
    page.get_by_label("Username").fill(account["username"])
    page.get_by_label("Password", exact=True).fill(account["password"])
    page.get_by_role("button", name="Sign in", exact=True).click()
    expect(page.get_by_role("button", name="Sign out")).to_be_visible()

    page.get_by_role("button", name="Sign out").click()

    expect(page.get_by_text("You've signed out.")).to_be_visible()


def test_demo_visitor_reaches_the_dashboard(page: Page):
    page.goto("/")
    page.get_by_role("button", name="Enter as a demo investor").click()

    expect(page.get_by_text("You're in a demo account.")).to_be_visible(timeout=15_000)
