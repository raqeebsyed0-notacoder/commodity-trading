# MT5 bridge — Windows host

Runs next to the MetaTrader 5 terminal and exposes the HTTP contract the Hermes plugin calls.
The plugin holds one bearer token; broker credentials never leave this machine.

## Install (Windows, 64-bit Python 3.11+)

Install the `MetaTrader5` package from PyPI (Windows wheels only):
<https://pypi.org/project/MetaTrader5/> — pick the 64-bit Python 3.11 wheel.

Keep the MT5 terminal installed, logged into the **demo** account, and running (the API needs the
terminal process; it does not need the chart window visible).

## Configure (environment, not files in git)

```
set CT_BRIDGE_TOKEN=<long random string>      # required, generate once: python -c "import secrets;print(secrets.token_urlsafe(32))"
set CT_MT5_LOGIN=<demo account number>
set CT_MT5_PASSWORD=<demo password>
set CT_MT5_SERVER=<broker server string, exactly as MT5 shows it>
set CT_SYMBOLS=XAUUSD
set CT_BRIDGE_HOST=100.x.y.z                  # tailnet IP; 127.0.0.1 for local-only testing
set CT_BRIDGE_PORT=8787
set CT_STATE_FILE=C:\ct\ct_state.json         # day-start / peak equity, survives restarts
```

Then `python mt5_bridge.py`.

## Verify from the plugin's machine

```
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8787/health
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8787/account
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8787/symbol/XAUUSD
```

Run that on the Windows host itself; from another machine swap `127.0.0.1` for the tailnet address.
Health must answer `terminal_connected: true` and list `XAUUSD`. Then place one demo order through
the plugin, not by hand.

## Contract

| Route | Returns |
|---|---|
| `GET /health` | `{ok, terminal_connected, trade_allowed, symbols}` |
| `GET /account` | `{equity, balance, currency, day_start_equity, peak_equity, leverage, trade_allowed}` |
| `GET /positions` | `[{ticket, symbol, type, volume, price_open, sl, tp}]` |
| `GET /symbol/{name}` | contract size, tick size/value, min/step/max lot, digits, bid/ask |
| `GET /quote/{name}` | `{symbol, bid, ask, spread}` |
| `POST /order` | `{symbol, side, volume, sl, tp, deviation, magic, comment}` → `{ticket, price, retcode, comment}` |
| `POST /close` | `{ticket, volume}` → `{ticket, price, retcode, comment}` |

Hard rules enforced here, not by the model: symbol must be in `CT_SYMBOLS`; `sl` is mandatory;
volume must sit on the broker's lot step and inside min/max. Everything else is refused before
`order_send`.

## Known limits

- `day_start_equity` and `peak_equity` are computed by the bridge and persisted in `CT_STATE_FILE`,
  because MT5's API does not expose them. Deleting that file resets the daily-loss baseline.
- `ORDER_FILLING_IOC` is assumed. Some brokers require FOK; if every order returns 10030, change
  that constant.
- The contract test (`test_bridge.py`) runs against a shim, so it proves routes and request
  shaping only — not real fills, slippage, or broker rejections.
