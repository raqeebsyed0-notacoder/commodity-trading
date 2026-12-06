/**
 * Desktop plugin smoke test — no Electron, no build step.
 *
 * Copies plugin.js into a temp tree with stubbed `@hermes/plugin-sdk` and `react/jsx-runtime`,
 * imports it, runs register(ctx), then renders the pane against a sample state and asserts the
 * important lines reach the tree. Proves module shape, registrations and that the render path
 * does not throw. It does not prove how the real app lays it out.
 *
 *   node scripts/desktop_smoke.mjs
 */

import { mkdir, mkdtemp, copyFile, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const repo = path.resolve(here, '..')
const src = path.join(repo, 'plugin', 'desktop', 'plugin.js')

const root = await mkdtemp(path.join(tmpdir(), 'ct-desktop-'))
const sdkDir = path.join(root, 'node_modules', '@hermes', 'plugin-sdk')
const reactDir = path.join(root, 'node_modules', 'react')
await mkdir(sdkDir, { recursive: true })
await mkdir(reactDir, { recursive: true })

const SAMPLE = {
  ok: true,
  halted: true,
  halt_reason: 'smoke',
  limits: {
    values: { risk_per_trade_pct: '0.5', max_notional_sar: null },
    unset: ['max_notional_sar'],
    configured: false
  },
  account: { equity: 10000, balance: 10000, currency: 'USD', day_start_equity: 9800 },
  positions: [{ ticket: 6001, symbol: 'XAUUSD', type: 'buy', volume: 0.02, price_open: 4000.2, sl: 3980 }],
  chain_ok: true,
  entries: 7
}

const LOG = {
  entries: [
    { ts: '2026-12-06T00:23:02+00:00', event: 'decision', symbol: 'XAUUSD', reason: 'within limits' },
    { ts: '2026-12-06T00:23:03+00:00', event: 'veto', symbol: 'XAUUSD', reason: 'halted by operator' }
  ]
}

await writeFile(
  path.join(sdkDir, 'index.mjs'),
  `
export const SAMPLE = ${JSON.stringify(SAMPLE)}
export const LOG = ${JSON.stringify(LOG)}
export const host = { notify() {}, navigate() {}, state: {} }
export const haptic = () => {}
export const cn = (...a) => a.filter(Boolean).join(' ')
export const Tip = () => null
export const Badge = () => null
export const Button = () => null
export const EmptyState = () => null
export const Separator = () => null
export const StatusDot = () => null
export const useQuery = (opts) => {
  const key = JSON.stringify(opts.queryKey)
  return { data: key.includes('log') ? LOG : SAMPLE, error: null, isFetching: false }
}
export const useQueryClient = () => ({ invalidateQueries: async () => {} })
export const useValue = (a) => a && a.get ? a.get() : a
export const usePluginI18n = () => (k) => k
`
)
await writeFile(path.join(sdkDir, 'package.json'), JSON.stringify({ name: '@hermes/plugin-sdk', type: 'module', main: 'index.mjs', exports: './index.mjs' }))
await writeFile(
  path.join(reactDir, 'jsx-runtime.js'),
  `export const jsx = (type, props) => ({ type, props })\nexport const jsxs = jsx\n`
)
await writeFile(path.join(reactDir, 'package.json'), JSON.stringify({ name: 'react', type: 'module', exports: { './jsx-runtime': './jsx-runtime.js' } }))
await copyFile(src, path.join(root, 'plugin.mjs'))

const mod = await import(pathToFileURL(path.join(root, 'plugin.mjs')).href)
const plugin = mod.default
const regs = []
const ctx = {
  register: (r) => regs.push(r),
  rest: async () => ({}),
  i18n: { register() {} },
  storage: { get() {}, set() {} }
}

plugin.register(ctx)

const fail = (msg) => {
  console.error('FAIL: ' + msg)
  process.exit(1)
}

if (plugin.id !== 'commodity-trading') fail('id must match the folder: ' + plugin.id)
if (regs.length !== 2) fail('expected pane + chip registrations, got ' + regs.length)
const pane = regs.find((r) => r.area === 'panes')
if (!pane) fail('no pane registration')
if (pane.data.placement !== 'right') fail('pane placement')

const tree = pane.render()
const text = []
const walk = (n) => {
  if (n === null || n === undefined || n === false) return
  if (typeof n === 'string' || typeof n === 'number') return text.push(String(n))
  if (Array.isArray(n)) return n.forEach(walk)
  if (typeof n === 'object') {
    if (typeof n.type === 'function') return walk(n.type(n.props || {}))
    if (n.props) walk(n.props.children)
  }
}
walk(tree)
const flat = text.join(' | ')

for (const needle of ['Gold desk', '10,000.00', 'XAUUSD', 'halted by operator', 'unset']) {
  if (!flat.includes(needle)) fail(`pane output missing "${needle}"\n--- got ---\n${flat}`)
}

const chip = regs.find((r) => r.area === 'statusBar.right')
const chipText = []
const chipTree = chip.render()
const walkChip = (n) => {
  if (typeof n === 'string' || typeof n === 'number') return chipText.push(String(n))
  if (Array.isArray(n)) return n.forEach(walkChip)
  if (n && typeof n === 'object') {
    if (typeof n.type === 'function') return walkChip(n.type(n.props || {}))
    if (n.props) walkChip(n.props.children)
  }
}
walkChip(chipTree)
if (!chipText.join(' ').includes('HALTED')) fail('chip should read HALTED while halted')

console.log('desktop plugin smoke: OK')
console.log('  registrations:', regs.map((r) => r.area + ':' + r.id).join(', '))
console.log('  pane text sample:', flat.slice(0, 160))
