import pytest
from playwright.sync_api import Page, expect

from helpers import open_trade_form, rupees


def test_buying_a_share_takes_the_cash_and_records_the_trade(signed_in: Page):
    page = signed_in
    with page.expect_response(lambda r: "/charges/preview" in r.url and r.ok) as preview:
        open_trade_form(page, "INFY", "1")
    cash_before = preview.value.json()["cash"]

    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/trade")) as trade:
        page.get_by_role("button", name="Buy 1 INFY").click()
    fill = trade.value.json()

    # The money adds up: the account loses the share price plus the charges, no more.
    assert fill["cash_after"] == pytest.approx(cash_before - fill["net_amount"], abs=0.01)
    assert fill["net_amount"] > fill["price"]
    # And the page shows what the server did.
    expect(page.get_by_text(fill["message"])).to_be_visible()
    expect(page.get_by_text(rupees(fill["cash_after"])).first).to_be_visible()
    history = page.get_by_role("row").filter(has_text="INFY").filter(has_text="BUY")
    expect(history).to_have_count(1)
    page.get_by_role("button", name="Dashboard").click()
    holding = page.get_by_role("row").filter(has_text="INFY")
    expect(holding.get_by_role("cell").nth(2)).to_have_text("1")  # the Qty column


def test_cannot_buy_more_than_the_cash_available(signed_in: Page):
    page = signed_in
    open_trade_form(page, "INFY", "1000000")

    expect(page.get_by_text("Not enough cash for this order.")).to_be_visible()
    expect(page.get_by_role("button", name="Buy 1000000 INFY")).to_be_disabled()


def test_cannot_sell_shares_you_do_not_own(signed_in: Page):
    page = signed_in
    open_trade_form(page, "TCS", "5", side="SELL")

    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/trade")) as trade:
        page.get_by_role("button", name="Sell 5 TCS").click()

    assert trade.value.status == 400
    expect(page.get_by_text("You hold 0 TCS, so you can't sell 5.")).to_be_visible()
    # Ask the server, not the page: a table that has not loaded would also look empty.
    portfolio_url = trade.value.url.removesuffix("/trade")
    trades = page.request.get(f"{portfolio_url}/trades")
    assert trades.ok
    assert "TCS" not in trades.text()
