from playwright.sync_api import Page, expect


def open_trade_form(page: Page, ticker: str, quantity: str, side: str = "BUY"):
    page.get_by_role("button", name="Trade").click()
    page.get_by_role("tab", name=side).click()
    page.get_by_label("Stock").fill(ticker)
    page.get_by_label("Quantity (shares)").fill(quantity)


def test_buying_a_share_adds_it_to_history_and_holdings(signed_in: Page):
    page = signed_in
    open_trade_form(page, "INFY", "1")
    # The price and charges preview must appear before the order can be placed.
    expect(page.get_by_text("You pay")).to_be_visible()

    page.get_by_role("button", name="Buy 1 INFY").click()

    expect(page.get_by_text("✅")).to_be_visible()
    history_row = page.get_by_role("row").filter(has_text="INFY").filter(has_text="BUY")
    expect(history_row.first).to_be_visible()
    page.get_by_role("button", name="Dashboard").click()
    expect(page.get_by_role("row").filter(has_text="INFY").first).to_be_visible()


def test_cannot_buy_more_than_the_cash_available(signed_in: Page):
    page = signed_in
    open_trade_form(page, "INFY", "1000000")

    expect(page.get_by_text("Not enough cash for this order.")).to_be_visible()
    expect(page.get_by_role("button", name="Buy 1000000 INFY")).to_be_disabled()


def test_cannot_sell_shares_you_do_not_own(signed_in: Page):
    page = signed_in
    open_trade_form(page, "TCS", "5", side="SELL")

    page.get_by_role("button", name="Sell 5 TCS").click()

    expect(page.get_by_text("❌")).to_be_visible()
    expect(page.get_by_role("row").filter(has_text="TCS").filter(has_text="SELL")).to_have_count(0)
