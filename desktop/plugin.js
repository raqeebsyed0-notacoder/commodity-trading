/**
 * Commodity Trading — Hermes desktop pane
 *
 * The operator console inside the desktop app: equity, day P&L, open positions, every limit
 * with unset ones flagged, the newest trade-log rows (refusals included), and halt/resume.
 *
 * Lives in the unified package at plugins/commodity-trading/desktop/plugin.js, so installing
 * the Hermes plugin ships the pane beside it. Standalone it is equally valid:
 *   <hermes home>/desktop-plugins/commodity-trading/plugin.js
 *
 * Plain ESM, uncompiled. Only @hermes/plugin-sdk, react and react/jsx-runtime resolve.
 */

import {
  Badge, Button, EmptyState, Separator, StatusDot, cn, haptic, host, useQuery, useQueryClient
} from '@hermes/plugin-sdk'
import { jsx, jsxs } from 'react/jsx-runtime'

const ID = 'commodity-trading'
const KEY = ['commodity-trading', 'state']

function money(v) {
  if (v === null || v === undefined || v === '') return '—'
  const n = Number(v)
  if (!Number.isFinite(n)) return String(v)
  return n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function shortTime(ts) {
  return ts ? String(ts).replace('T', ' ').slice(5, 16) : ''
}

function Row(props) {
  return jsxs('div', {
    className: 'flex items-center justify-between gap-3 py-1',
    children: [
      jsx('span', { className: 'text-(--ui-text-tertiary) truncate', children: props.label }),
      jsx('span', { className: cn('tabular-nums font-medium', props.className), children: props.value })
    ]
  })
}

function TradingPane(props) {
  const ctx = props.ctx
  const queryClient = useQueryClient()

  const { data, error, isFetching } = useQuery({
    queryKey: KEY,
    queryFn: () => ctx.rest('/state'),
    refetchInterval: 5000,
    staleTime: 2500
  })

  const { data: logData } = useQuery({
    queryKey: ['commodity-trading', 'log'],
    queryFn: () => ctx.rest('/log?limit=12'),
    refetchInterval: 10000
  })

  const act = async (path, body) => {
    haptic('tap')
    await ctx.rest(path, { method: 'POST', body: body || {} })
    await queryClient.invalidateQueries({ queryKey: KEY })
    await queryClient.invalidateQueries({ queryKey: ['commodity-trading', 'log'] })
  }

  const acct = data && data.account
  const limits = (data && data.limits) || { values: {}, unset: [], configured: false }
  const positions = (data && data.positions) || []
  const halted = !!(data && data.halted)
  const entries = (logData && logData.entries) || []
  const dayPnl = acct ? Number(acct.equity) - Number(acct.day_start_equity) : null

  return jsxs('div', {
    className: 'flex h-full flex-col gap-2 overflow-auto p-3 text-sm',
    children: [
      jsxs('div', {
        className: 'flex items-center justify-between gap-2',
        children: [
          jsxs('div', {
            className: 'flex items-center gap-2',
            children: [
              jsx(StatusDot, { tone: halted ? 'danger' : 'success' }),
              jsx('span', { className: 'font-medium', children: 'Gold desk' }),
              jsx(Badge, { children: 'XAUUSD' })
            ]
          }),
          jsx(Button, {
            size: 'sm',
            variant: halted ? 'secondary' : 'destructive',
            onClick: () => act(halted ? '/resume' : '/halt', { reason: 'halt from desktop pane' }),
            children: halted ? 'Resume' : 'Halt'
          })
        ]
      }),

      error
        ? jsx('div', {
            className: 'rounded-md border border-(--ui-stroke-secondary) px-2 py-1.5 text-(--ui-text-secondary)',
            children: String(error.message || error)
          })
        : null,

      data && !limits.configured
        ? jsx('div', {
            className: 'rounded-md border border-(--ui-stroke-secondary) px-2 py-1.5 text-(--ui-text-secondary)',
            children: `${limits.unset.length} limits unset — every order blocks until limits.json is filled.`
          })
        : null,

      jsxs('div', {
        className: 'rounded-md border border-(--ui-stroke-secondary) px-2.5 py-1.5',
        children: [
          jsx(Row, { label: 'Equity', value: acct ? money(acct.equity) + ' ' + (acct.currency || '') : 'bridge off' }),
          jsx(Row, {
            label: 'Day P&L',
            value: dayPnl === null ? '—' : money(dayPnl),
            className: dayPnl === null ? '' : dayPnl < 0 ? 'text-(--ui-danger, #f87171)' : 'text-(--ui-success, #4ade80)'
          }),
          jsx(Row, { label: 'Positions', value: String(positions.length) }),
          jsx(Row, {
            label: 'Ledger',
            value: data && data.chain_ok === false ? 'BROKEN @' + data.first_bad_seq : data ? 'verified' : '—'
          })
        ]
      }),

      positions.length
        ? jsxs('div', {
            className: 'flex flex-col gap-1',
            children: positions.map(p => jsxs('div', {
              className: 'flex items-center justify-between gap-2 rounded-md border border-(--ui-stroke-secondary) px-2 py-1',
              children: [
                jsx('span', { className: 'font-medium', children: p.symbol }),
                jsxs('span', {
                  className: 'text-(--ui-text-tertiary) tabular-nums',
                  children: [p.type, ' ', p.volume, ' @ ', p.price_open, ' · sl ', p.sl || '—']
                })
              ]
            }, String(p.ticket)))
          })
        : jsx(EmptyState, { title: 'Flat', description: 'No open positions.' }),

      jsx(Separator, {}),

      jsxs('div', {
        className: 'flex flex-col gap-1',
        children: [
          jsx('div', { className: 'text-xs uppercase tracking-wide text-(--ui-text-quaternary)', children: 'Limits' }),
          Object.keys(limits.values).map(k => {
            const unset = limits.unset.indexOf(k) !== -1
            return jsx(Row, {
              label: k.replace(/_/g, ' '),
              value: unset ? 'unset' : String(limits.values[k]),
              className: unset ? 'text-(--ui-warning, #fcd34d)' : ''
            }, k)
          })
        ]
      }),

      jsx(Separator, {}),

      jsxs('div', {
        className: 'flex flex-col gap-1',
        children: [
          jsx('div', { className: 'text-xs uppercase tracking-wide text-(--ui-text-quaternary)', children: 'Trade log' }),
          entries.length === 0
            ? jsx('div', { className: 'text-(--ui-text-tertiary)', children: 'Nothing recorded yet.' })
            : entries.slice().reverse().map((e, i) => jsxs('div', {
                className: cn(
                  'flex items-center justify-between gap-2 py-0.5',
                  e.event === 'veto' ? 'text-(--ui-warning, #fcd34d)' : ''
                ),
                children: [
                  jsx('span', { className: 'text-(--ui-text-quaternary) tabular-nums', children: shortTime(e.ts) }),
                  jsx('span', { className: 'font-medium', children: e.event }),
                  jsx('span', {
                    className: 'truncate text-(--ui-text-tertiary)',
                    children: String(e.reason || e.symbol || e.action || '').slice(0, 46)
                  })
                ]
              }, String(i)))
        ]
      }),

      jsx('div', {
        className: 'mt-auto text-[0.6875rem] text-(--ui-text-quaternary)',
        children: isFetching ? 'refreshing…' : 'updates every 5s'
      })
    ]
  })
}

function EquityChip(props) {
  const ctx = props.ctx
  const { data } = useQuery({
    queryKey: KEY,
    queryFn: () => ctx.rest('/state'),
    refetchInterval: 15000
  })
  const acct = data && data.account
  const halted = !!(data && data.halted)
  const label = halted ? 'HALTED' : acct ? money(acct.equity) + ' ' + (acct.currency || '') : 'no bridge'

  return jsx('button', {
    type: 'button',
    className: cn(
      'inline-flex h-full items-center gap-1.5 px-1.5 text-[0.6875rem] transition-colors',
      'text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground'
    ),
    onClick: () => {
      haptic('tap')
      host.notify({ kind: halted ? 'warning' : 'info', message: 'Gold desk: ' + label })
    },
    children: [
      jsx(StatusDot, { tone: halted ? 'danger' : acct ? 'success' : 'warning' }),
      jsx('span', { children: label })
    ]
  })
}

export default {
  id: ID,
  name: 'Commodity Trading',
  register(ctx) {
    ctx.register({
      id: 'pane',
      area: 'panes',
      title: 'gold desk',
      data: { placement: 'right', width: '320px' },
      render: () => jsx(TradingPane, { ctx })
    })

    ctx.register({
      id: 'chip',
      area: 'statusBar.right',
      order: 120,
      render: () => jsx(EquityChip, { ctx })
    })
  }
}
