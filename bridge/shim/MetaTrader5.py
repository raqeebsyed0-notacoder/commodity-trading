"""Stand-in for the MetaTrader5 package, for contract-testing the bridge on Linux.

Only what mt5_bridge.py touches. Real fills, slippage and broker rejections are NOT
modelled — this proves the HTTP layer and the request shaping, nothing more.
"""

from __future__ import annotations

from dataclasses import dataclass, field

TRADE_ACTION_DEAL = 1
ORDER_TYPE_BUY = 0
ORDER_TYPE_SELL = 1
ORDER_TIME_GTC = 0
ORDER_FILLING_IOC = 1
TRADE_RETCODE_DONE = 10009

_ACCOUNT = type("Account", (), {
    "equity": 10_000.0, "balance": 10_000.0, "currency": "USD",
    "leverage": 100, "trade_allowed": True,
})()

_SYMBOLS = {
    "XAUUSD": type("Symbol", (), {
        "name": "XAUUSD", "currency_base": "XAU", "currency_profit": "USD",
        "trade_contract_size": 100.0, "trade_tick_size": 0.01, "trade_tick_value": 1.0,
        "volume_min": 0.01, "volume_step": 0.01, "volume_max": 50.0, "digits": 2,
    })(),
}

_TICKS = {"XAUUSD": (4000.20, 3999.80)}  # ask, bid
positions: list = []
_next_ticket = 6001


@dataclass
class _Result:
    retcode: int
    order: int = 0
    price: float = 0.0
    comment: str = ""


def initialize(**kwargs):
    return True


def shutdown():
    return True


def last_error():
    return (0, "ok")


def account_info():
    return _ACCOUNT


def symbol_select(name, enable=True):
    return name in _SYMBOLS


def symbol_info(name):
    return _SYMBOLS.get(name)


def symbol_info_tick(name):
    if name not in _TICKS:
        return None
    ask, bid = _TICKS[name]
    return type("Tick", (), {"ask": ask, "bid": bid})()


def positions_get():
    return list(positions)


def order_send(request):
    global _next_ticket
    if request.get("position"):
        ticket = int(request["position"])
        for p in list(positions):
            if int(p.ticket) == ticket:
                positions.remove(p)
                _, bid = _TICKS[request["symbol"]]
                price = bid if request["type"] == ORDER_TYPE_SELL else _TICKS[request["symbol"]][0]
                return _Result(retcode=TRADE_RETCODE_DONE, order=ticket, price=price, comment="closed")
        return _Result(retcode=10013, comment="no such position")
    ask, bid = _TICKS[request["symbol"]]
    price = ask if request["type"] == ORDER_TYPE_BUY else bid
    ticket = _next_ticket
    _next_ticket += 1
    positions.append(type("Pos", (), {
        "ticket": ticket, "symbol": request["symbol"], "type": request["type"],
        "volume": request["volume"], "price_open": price,
        "sl": request.get("sl", 0.0), "tp": request.get("tp", 0.0), "magic": request.get("magic"),
    })())
    return _Result(retcode=TRADE_RETCODE_DONE, order=ticket, price=price, comment="done")
