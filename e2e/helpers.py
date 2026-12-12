"""Steps shared by the browser tests."""
from playwright.sync_api import Page, expect


def open_login(page: Page):
    """The site opens on the landing page; the form is one click away."""
    page.goto("/")
    page.get_by_role("button", name="Sign in").first.click()
    expect(page.get_by_role("heading", name="Sign in")).to_be_visible()


def open_trade_form(page: Page, ticker: str, quantity: str, side: str = "BUY"):
    page.get_by_role("button", name="Trade").click()
    page.get_by_role("tab", name=side).click()
    page.get_by_label("Stock").fill(ticker)
    page.get_by_label("Quantity (shares)").fill(quantity)


def rupees(amount: float) -> str:
    """Format money the way the site does: Indian digit grouping, up to 2 decimals."""
    whole, _, paise = f"{amount:.2f}".partition(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    text = ",".join(groups + [tail])
    paise = paise.rstrip("0")
    return f"₹{text}.{paise}" if paise else f"₹{text}"
