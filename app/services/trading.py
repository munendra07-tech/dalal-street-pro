"""Placing trades: price, charges, cash and holdings, all in one transaction.

Rules (paper trading, but behaving like a broker):
* MARKET orders fill at the current quote from the data provider. The client
  can't choose the fill price.
* LIMIT orders fill now, at the current price, if they are marketable (a buy
  limit at or above the price, a sell limit at or below it). Orders that would
  have to wait in a queue aren't supported yet and are rejected with a reason.
* Stop-loss orders (SL, SL-M) aren't supported yet.
* Shares are whole numbers.
* A buy needs enough cash for the value plus all charges; a sell needs the shares.
* The user's cash row and the holding row are locked (SELECT ... FOR UPDATE) for
  the whole trade, so two requests at once can't spend the same cash or sell the
  same shares twice.
* An order can carry a client_order_id, reused on every retry. If the portfolio
  already has a trade with that id, the same order gets the first result back
  (nothing is bought or sold again) and a different order is refused with 409.
  The check runs after the cash row is locked, so retries sent at the same time
  wait for each other and only one is placed. A refused order saves nothing, so
  its id can be tried again.
* A buy must fit the user's spending limits (app/services/limits.py), checked
  under the same lock. A repeat of a placed order still gets its first result.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from app.database import transaction
from app.services import limits
from app.services.charges import compute_charges


class TradeError(ValueError):
    """A trade that can't be placed; the message is safe to show the user."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Fill:
    trade_id: int
    ticker: str
    side: str
    quantity: int
    price: float
    value: float
    charges: dict
    cash_after: float
    client_order_id: str | None = None
    replayed: bool = False  # True when this is the first result of an order sent again

    def to_dict(self) -> dict:
        return {
            "trade_id": self.trade_id,
            "message": f"{self.side} {self.quantity} {self.ticker} @ ₹{self.price:,.2f}",
            "ticker": self.ticker,
            "side": self.side,
            "quantity": self.quantity,
            "price": self.price,
            "value": self.value,
            "charges": self.charges,
            "total_charges": self.charges["total"],
            "net_amount": round(self.value + self.charges["total"] if self.side == "BUY" else self.value - self.charges["total"], 2),
            "cash_after": self.cash_after,
            "client_order_id": self.client_order_id,
            "replayed": self.replayed,
        }


def fill_price(side: str, order_type: str, market_price: float, limit_price: float | None) -> float:
    order_type = order_type.upper()
    if order_type == "MARKET":
        return market_price
    if order_type == "LIMIT":
        if limit_price is None or limit_price <= 0:
            raise TradeError("Enter a limit price.", 422)
        marketable = limit_price >= market_price if side == "BUY" else limit_price <= market_price
        if not marketable:
            raise TradeError(
                f"Your limit of ₹{limit_price:,.2f} can't fill now (price is ₹{market_price:,.2f}). "
                "Orders that wait for a price aren't supported yet.", 422)
        return market_price  # filled at the better, current price
    raise TradeError("Stop-loss orders aren't supported yet. Use a market or limit order.", 422)


def _same_order(row: dict, ticker: str, side: str, quantity: int, product: str, order_type: str,
                limit_price: float | None) -> bool:
    return (
        row["ticker"] == ticker and row["trade_type"] == side and Decimal(str(row["quantity"])) == quantity
        and row["product_type"] == product and row["order_type"] == order_type
        and (None if row["limit_price"] is None else Decimal(str(row["limit_price"])))
        == (None if limit_price is None else Decimal(str(round(float(limit_price), 2))))
    )


def _fill_from_row(row: dict) -> Fill:
    """The first result of an order, rebuilt from its saved trade."""
    charges = {
        "brokerage": float(row["brokerage"]), "stt": float(row["stt"]), "exchange": float(row["exchange_charges"]),
        "sebi": float(row["sebi_charges"]), "stamp": float(row["stamp_duty"]), "gst": float(row["gst"]),
        "dp": float(row["dp_charges"]), "total": float(row["total_charges"]),
    }
    quantity = Decimal(str(row["quantity"]))
    return Fill(
        row["trade_id"], row["ticker"], row["trade_type"], int(quantity), float(row["price"]),
        float(quantity * Decimal(str(row["price"]))), charges,
        None if row["cash_after"] is None else float(row["cash_after"]),
        row["client_order_id"], replayed=True,
    )


def place_trade(
    *,
    user_id: int,
    portfolio_id: int,
    ticker: str,
    side: str,
    quantity: int,
    market_price: float,
    product: str = "CNC",
    order_type: str = "MARKET",
    limit_price: float | None = None,
    notes: str | None = None,
    traded_at: datetime | None = None,
    sip_id: int | None = None,
    client_order_id: str | None = None,
) -> Fill:
    side, product, order_type, ticker = side.upper(), product.upper(), order_type.upper(), ticker.upper()
    # Only a LIMIT order has a limit; any price sent with a MARKET order is ignored.
    limit_price = round(float(limit_price), 2) if order_type == "LIMIT" and limit_price is not None else None
    if int(quantity) != quantity or quantity <= 0:
        raise TradeError("Quantity must be a whole number of shares.", 422)
    quantity = int(quantity)

    with transaction() as tx:
        user = tx.one("SELECT user_id, balance FROM users WHERE user_id=%s FOR UPDATE", (user_id,))
        if not user:
            raise TradeError("Account not found.", 404)
        if not tx.one("SELECT portfolio_id FROM portfolios WHERE portfolio_id=%s AND user_id=%s", (portfolio_id, user_id)):
            raise TradeError("Portfolio not found.", 404)
        if client_order_id is not None:
            # Retries of one order wait on the lock above, so by now the first has committed.
            earlier = tx.one(
                "SELECT t.*, s.ticker FROM trades t JOIN stocks s ON s.stock_id = t.stock_id "
                "WHERE t.portfolio_id=%s AND t.client_order_id=%s",
                (portfolio_id, client_order_id),
            )
            if earlier:
                if not _same_order(earlier, ticker, side, quantity, product, order_type, limit_price):
                    raise TradeError("This order id was already used for a different order. "
                                     "Send a new order with a new id.", 409)
                return _fill_from_row(earlier)
        # Priced only now, so a repeat of a filled order gets its first result even if the price has moved.
        price = round(float(fill_price(side, order_type, float(market_price), limit_price)), 2)
        value = Decimal(str(quantity)) * Decimal(str(price))
        charges = compute_charges(side, product, quantity, price)
        stock = tx.one("SELECT stock_id, ticker FROM stocks WHERE ticker=%s AND active = TRUE", (ticker,))
        if not stock:
            raise TradeError(f"Stock '{ticker}' not found.", 404)
        holding = tx.one(
            "SELECT holding_id, quantity, avg_buy_price FROM holdings WHERE portfolio_id=%s AND stock_id=%s FOR UPDATE",
            (portfolio_id, stock["stock_id"]),
        )
        cash = Decimal(str(user["balance"]))

        if side == "BUY":
            needed = value + charges.total
            if sip_id is None:  # SIP instalments were set up by the user and don't count
                over = limits.check_buy(tx, user_id, needed)
                if over:
                    raise TradeError(over, 403)
            if needed > cash:
                raise TradeError(f"Not enough cash: this buy needs ₹{needed:,.2f} including charges, "
                                 f"and you have ₹{cash:,.2f}.")
            if holding:
                old_qty = Decimal(str(holding["quantity"]))
                new_qty = old_qty + quantity
                new_avg = (old_qty * Decimal(str(holding["avg_buy_price"])) + value) / new_qty
                tx.run("UPDATE holdings SET quantity=%s, avg_buy_price=%s WHERE holding_id=%s",
                       (new_qty, round(new_avg, 2), holding["holding_id"]))
            else:
                tx.run("INSERT INTO holdings (portfolio_id, stock_id, quantity, avg_buy_price) VALUES (%s,%s,%s,%s)",
                       (portfolio_id, stock["stock_id"], quantity, price))
            cash -= needed
        else:
            held = Decimal(str(holding["quantity"])) if holding else Decimal(0)
            if quantity > held:
                raise TradeError(f"You hold {held.normalize():f} {stock['ticker']}, so you can't sell {quantity}.")
            remaining = held - quantity
            if remaining == 0:
                tx.run("DELETE FROM holdings WHERE holding_id=%s", (holding["holding_id"],))
            else:
                tx.run("UPDATE holdings SET quantity=%s WHERE holding_id=%s", (remaining, holding["holding_id"]))
            cash += value - charges.total

        tx.run("UPDATE users SET balance=%s WHERE user_id=%s", (round(cash, 2), user_id))
        trade_id = tx.insert(
            "INSERT INTO trades (portfolio_id, stock_id, trade_type, product_type, order_type, quantity, price, "
            "brokerage, stt, exchange_charges, sebi_charges, stamp_duty, gst, dp_charges, total_charges, notes, sip_id, traded_at, "
            "client_order_id, limit_price, cash_after) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,COALESCE(%s::timestamp, app_now()),%s,%s,%s)",
            (portfolio_id, stock["stock_id"], side, product, order_type, quantity, price,
             charges.brokerage, charges.stt, charges.exchange, charges.sebi, charges.stamp, charges.gst, charges.dp,
             charges.total, notes, sip_id, traded_at, client_order_id, limit_price, round(cash, 2)),
        )
        tx.run(
            "UPDATE alerts SET is_triggered=TRUE, triggered_at=app_now() WHERE stock_id=%s AND is_triggered=FALSE "
            "AND ((alert_type='PRICE_ABOVE' AND %s>=target_value) OR (alert_type='PRICE_BELOW' AND %s<=target_value))",
            (stock["stock_id"], price, price),
        )

    return Fill(trade_id, stock["ticker"], side, quantity, price, float(value), charges.to_dict(), float(round(cash, 2)),
                client_order_id)
