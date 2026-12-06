/**
 * Commodity Trading — Hermes dashboard plugin
 *
 * One tab: account, open positions, operator limits, the hash-chained trade log, and the
 * halt/resume switch. Reads /api/plugins/commodity-trading/state every 5s.
 *
 * Plain IIFE, no build step. Uses window.__HERMES_PLUGIN_SDK__ when present and degrades to
 * plain elements if a component is missing, so an older dashboard still renders.
 */
(function () {
  "use strict";

  const SDK = window.__HERMES_PLUGIN_SDK__;
  if (!SDK || !window.__HERMES_PLUGINS__) return;

  const React = SDK.React;
  const h = React.createElement;
  const C = SDK.components || {};
  const Card = C.Card || function (p) { return h("div", { className: "ct-card " + (p.className || "") }, p.children); };
  const CardContent = C.CardContent || function (p) { return h("div", { className: p.className || "" }, p.children); };
  const Badge = C.Badge || function (p) { return h("span", { className: "ct-badge " + (p.className || "") }, p.children); };
  const Button = C.Button || function (p) {
    return h("button", {
      className: p.className || "", onClick: p.onClick, disabled: p.disabled,
    }, p.children);
  };
  const use = SDK.hooks || {};
  const useState = use.useState || React.useState;
  const useEffect = use.useEffect || React.useEffect;
  const useCallback = use.useCallback || React.useCallback;

  const API = "/api/plugins/commodity-trading";

  function money(value, ccy) {
    if (value === null || value === undefined) return "—";
    const n = Number(value);
    if (!isFinite(n)) return String(value);
    return n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " " + (ccy || "");
  }

  function num(value) {
    if (value === null || value === undefined || value === "") return "unset";
    return String(value);
  }

  function Stat(props) {
    return h("div", { className: "ct-stat" },
      h("div", { className: "ct-stat-label" }, props.label),
      h("div", { className: "ct-stat-value " + (props.tone || "") }, props.value),
      props.sub ? h("div", { className: "ct-stat-sub" }, props.sub) : null);
  }

  function TradingPage() {
    const [state, setState] = useState(null);
    const [log, setLog] = useState([]);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState(null);
    const [lastAt, setLastAt] = useState(null);

    const load = useCallback(function () {
      fetch(API + "/state", { credentials: "same-origin" })
        .then(function (r) { if (!r.ok) throw new Error("state " + r.status); return r.json(); })
        .then(function (d) {
          setState(d);
          setError(d.error || null);
          setLastAt(new Date());
        })
        .catch(function (e) { setError(String(e.message || e)); });
      fetch(API + "/log?limit=40", { credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : { entries: [] }; })
        .then(function (d) { setLog(d.entries || []); })
        .catch(function () { /* the state call already surfaces the error */ });
    }, []);

    useEffect(function () {
      load();
      const timer = setInterval(load, 5000);
      return function () { clearInterval(timer); };
    }, [load]);

    const act = function (path, body) {
      setBusy(true);
      fetch(API + path, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body || {}),
      })
        .then(function (r) { return r.json(); })
        .then(function () { load(); })
        .catch(function (e) { setError(String(e.message || e)); })
        .then(function () { setBusy(false); });
    };

    const acct = (state && state.account) || null;
    const limits = (state && state.limits) || { values: {}, unset: [], configured: false };
    const halted = !!(state && state.halted);
    const positions = (state && state.positions) || [];
    const ccy = acct ? acct.currency : "";
    const dayPnl = acct ? Number(acct.equity) - Number(acct.day_start_equity) : null;

    return h("div", { className: "ct-root" },
      h("div", { className: "ct-head" },
        h("div", null,
          h("h1", { className: "ct-title" }, "Gold desk"),
          h("div", { className: "ct-sub" },
            state
              ? "XAUUSD · " + (lastAt ? "updated " + lastAt.toLocaleTimeString() : "")
              : "loading…")),
        h("div", { className: "ct-head-actions" },
          h(Badge, { className: halted ? "ct-badge-halt" : "ct-badge-live" },
            halted ? "HALTED" : "TRADING"),
          h(Badge, { className: state && state.chain_ok === false ? "ct-badge-halt" : "ct-badge-ok" },
            state && state.chain_ok === false ? "CHAIN BROKEN @" + state.first_bad_seq : "LEDGER OK"),
          h(Button, {
            className: halted ? "ct-btn ct-btn-go" : "ct-btn ct-btn-stop",
            disabled: busy,
            onClick: function () { halted ? act("/resume") : act("/halt", { reason: "operator halt from dashboard" }); },
          }, halted ? "Resume" : "Halt"))),

      error ? h("div", { className: "ct-error" }, error) : null,
      !limits.configured && state
        ? h("div", { className: "ct-warn" },
            "Limits unset (" + limits.unset.length + "): every order blocks by design. Edit " +
            (state.data_dir || "the plugin data dir") + "/limits.json")
        : null,

      h("div", { className: "ct-grid" },
        h(Card, null, h(CardContent, null,
          h(Stat, { label: "Equity", value: acct ? money(acct.equity, ccy) : "bridge off",
                    sub: acct ? "balance " + money(acct.balance, ccy) : (state ? "no live account" : "") }))),
        h(Card, null, h(CardContent, null,
          h(Stat, { label: "Day P&L", value: dayPnl === null ? "—" : money(dayPnl, ccy),
                    tone: dayPnl === null ? "" : dayPnl < 0 ? "ct-neg" : "ct-pos",
                    sub: acct ? "from " + money(acct.day_start_equity, ccy) : "" }))),
        h(Card, null, h(CardContent, null,
          h(Stat, { label: "Open positions", value: String(positions.length),
                    sub: positions.length ? positions.map(function (p) { return p.symbol; }).join(", ") : "flat" }))),
        h(Card, null, h(CardContent, null,
          h(Stat, { label: "Log entries", value: state ? String(state.entries || 0) : "—",
                    sub: state ? "hash-chained" : "" })))),

      h("div", { className: "ct-section" }, h("h2", null, "Positions"),
        positions.length === 0
          ? h("div", { className: "ct-empty" }, "Flat.")
          : h("table", { className: "ct-table" },
              h("thead", null, h("tr", null,
                ["Ticket", "Symbol", "Side", "Volume", "Entry", "SL", "TP"].map(function (k) {
                  return h("th", { key: k }, k);
                }))),
              h("tbody", null, positions.map(function (p) {
                return h("tr", { key: p.ticket },
                  h("td", null, p.ticket),
                  h("td", null, p.symbol),
                  h("td", { className: p.type === "buy" ? "ct-pos" : "ct-neg" }, p.type),
                  h("td", null, p.volume),
                  h("td", null, p.price_open),
                  h("td", null, p.sl || "—"),
                  h("td", null, p.tp || "—"));
              })))),

      h("div", { className: "ct-section" }, h("h2", null, "Operator limits"),
        h("div", { className: "ct-limits" }, Object.keys(limits.values).map(function (k) {
          const unset = limits.unset.indexOf(k) !== -1;
          return h("div", { key: k, className: "ct-limit " + (unset ? "ct-limit-unset" : "") },
            h("span", { className: "ct-limit-key" }, k.replace(/_/g, " ")),
            h("span", { className: "ct-limit-val" }, num(limits.values[k])));
        }))),

      h("div", { className: "ct-section" }, h("h2", null, "Trade log"),
        log.length === 0
          ? h("div", { className: "ct-empty" }, "Nothing recorded yet.")
          : h("table", { className: "ct-table ct-log" },
              h("thead", null, h("tr", null,
                ["Time", "Event", "Symbol", "Detail"].map(function (k) { return h("th", { key: k }, k); }))),
              h("tbody", null, log.slice().reverse().map(function (e, i) {
                const detail = e.reason || e.action || e.price || e.state || e.ticket || "";
                return h("tr", { key: i, className: e.event === "veto" ? "ct-row-veto" : "" },
                  h("td", { className: "ct-dim" }, e.ts ? String(e.ts).replace("T", " ").slice(0, 19) : ""),
                  h("td", null, h("span", { className: "ct-kind ct-kind-" + e.event }, e.event)),
                  h("td", null, e.symbol || "—"),
                  h("td", { className: "ct-detail" }, String(detail).slice(0, 160)));
              })))));
  }

  window.__HERMES_PLUGINS__.register("commodity-trading", TradingPage);
})();
