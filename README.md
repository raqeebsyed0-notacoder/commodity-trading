# Commodity Trading — Hermes plugin

Governed gold trading on a self-hosted MT5 broker. Hermes can research and propose; a
deterministic policy decides whether an order exists, and a hash-chained ledger records every
decision — including every refusal.

Built for the XAUUSD CFD on a MetaTrader 5 demo account first, real money only after the operator
reads the log and says so.

```
Hermes agent ──tool──▶ pre_tool_call gate ──▶ policy ──▶ MT5 bridge (Windows) ──▶ broker
                            │                                   │
                            └────────── hash-chained ledger ─────┘

dashboard tab ──▶ /api/plugins/commodity-trading/ ──▶ same ledger + bridge
```

## What is here

| Path | What it is |
|---|---|
| `plugin.yaml`, `__init__.py` | The Hermes plugin: 11 tools, a `pre_tool_call` policy hook (repo root, so `hermes plugins install` finds it) |
| `dashboard/` | Dashboard tab: manifest, React bundle, FastAPI backend |
| `desktop/` | Desktop app pane + status-bar chip (plain ESM, no build) |
| `scripts/desktop_smoke.mjs` | Renders the pane against a stubbed SDK, no Electron needed |
| `bridge/` | The Windows-side HTTP bridge next to the MetaTrader 5 terminal |
| `policy.py`, `ledger.py`, `bridge_client.py` | The deterministic core |
| `tests/` | Unit and end-to-end suites |
| `docs/` | Brief, build plan, model research |
| `e2e_run.py` | The end-to-end run: plugin → policy → bridge → MT5 shim |

## Safety model

1. **Fail closed.** Any unset limit, unreadable config, missing symbol spec or unreachable bridge
   blocks the order. There is no default-allow path.
2. **The agent cannot size or price its own trade.** Lots come from `risk_per_trade_pct` of
   broker-reported equity and the stop distance, floored to the broker's lot step. A `volume`
   argument that disagrees is refused.
3. **Hard SAR ceilings** sit behind the percentage rules and cannot be raised by the model.
4. **Approval line.** An entry above `approval_pct_of_equity` is refused until an approval
   transport exists — it does not self-approve.
5. **Refusals are logged.** A veto writes a `veto` row; the trade log never silently drops an
   event.
6. **One stop price is mandatory.** No order reaches the broker without an SL.

## Install

### 1. Bridge (Windows host, demo account)

```powershell
# install the MetaTrader5 package from PyPI (Windows, 64-bit Python 3.11):
# https://pypi.org/project/MetaTrader5/
$env:CT_BRIDGE_TOKEN = '<long random string>'
$env:CT_MT5_LOGIN    = '<demo account number>'
$env:CT_MT5_PASSWORD = '<demo password>'
$env:CT_MT5_SERVER   = '<broker server string>'
$env:CT_SYMBOLS      = 'XAUUSD'
$env:CT_BRIDGE_HOST  = '100.x.y.z'   # tailnet address, never a public port
python mt5_bridge.py
```

See `bridge/README.md` for the contract and the known limits (IOC vs FOK, day-start equity).

### 2. Hermes plugin

```bash
hermes plugins install raqeebsyed0-notacoder/commodity-trading --yes-deps --enable
# or from a local clone:  cp -r . ~/.hermes/plugins/commodity-trading
```

`.env`:

```
CT_BRIDGE_URL=http://<bridge-host>:8787
CT_BRIDGE_TOKEN=<same token>
```

Then run `ct_limits` once: it prints the plugin data path. Copy `limits.example.json`
there as `limits.json` and fill every number. Until then, every order blocks.

### 3. Desktop pane

The pane ships in `desktop/`. With the unified install (step 2) the desktop app copies
it into its own plugins root; it then appears in **Settings → Plugins** and stays **off until you
toggle it on** — that toggle is the gate, not a bug.

Standalone alternative (single file, no Python plugin involved):

```
mkdir -p ~/.hermes/desktop-plugins/commodity-trading
cp desktop/plugin.js ~/.hermes/desktop-plugins/commodity-trading/plugin.js
```

Then ⌘K → **Reload desktop plugins**. The pane docks right ("gold desk") and a status-bar chip
shows equity or `HALTED`. It reads the same backend as the dashboard tab —
`/api/plugins/commodity-trading/state` — so both surfaces show one ledger and one halt state.

Verify the pane without launching Electron:

```bash
node scripts/desktop_smoke.mjs
```

### 4. Dashboard tab

The tab ships inside `plugin/dashboard/`, so step 2 is enough. Restart or refresh the dashboard
(`hermes dashboard`) and open **Trading**: equity, open positions, limits (unset ones highlighted),
the trade log, and halt/resume.

## Tests

```bash
python3 -m unittest discover -s tests -p 'test_*.py'   # core + end-to-end
(cd bridge && python3 -m unittest test_bridge)         # bridge contract against a shim
python3 -m unittest test_plugin                         # plugin: hook, tools, ledger
python3 -m unittest test_dashboard                      # dashboard backend
node scripts/desktop_smoke.mjs                          # desktop pane registration + render
PYTHONPATH=bridge:bridge/shim python3 e2e_run.py       # 19-step end-to-end run
```

## Limits of this repo

- The bridge is contract-tested against a shim, **not** against a live MT5 terminal. First real
  run is on your demo account.
- The approval transport (Telegram card) is not built; the above-threshold branch refuses instead.
- Research (TradingAgents thesis) is not wired into the ledger yet.
- `open_exposure_sar` assumes a 100-unit contract (gold). Adding another symbol means fixing that.

## License

MIT.
