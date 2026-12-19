// Post-shutdown check for the three synthetic scenes. No service or network.
// Pipe the Atelier --audit JSON on stdin. Only a marked local-real lab book
// under the Windows test root is eligible. Never echo raw records or paths.
import { createHash } from 'node:crypto'
import { lstatSync, readFileSync, readdirSync, realpathSync } from 'node:fs'
import { join } from 'node:path'
import assert from 'node:assert/strict'

const hash = value => createHash('sha256').update(value).digest('hex')
// Same canonical JSON digest as LCA dsh/lca-bridge/v2-files.js.
function canonical(value) {
  if (!value || typeof value !== 'object') return JSON.stringify(value)
  if (Array.isArray(value)) return '[' + value.map(canonical).join(',') + ']'
  return '{' + Object.keys(value).sort().map(k => JSON.stringify(k) + ':' + canonical(value[k])).join(',') + '}'
}
const digest = obj => hash(canonical(obj))
function check(condition, code) {
  if (!condition) throw new Error(code)
}

function readLab(run) {
  check(typeof run === 'string' && /^[a-z0-9_-]{3,24}$/.test(run), 'invalid_run')
  const root = join('D:\\.lca-cache\\data', 'wv04b-' + run)
  function verify(path, dir = false) {
    const s = lstatSync(path)
    check(realpathSync.native(path).toLowerCase() === path.toLowerCase() &&
      !s.isSymbolicLink() && (dir ? s.isDirectory() : s.isFile() && s.nlink === 1 && s.size <= 33554432), 'unsafe_path')
    return path
  }
  const read = path => readFileSync(verify(path), 'utf8')
  verify(root, true)
  check(read(join(root, 'visual-04b-mode.txt')).trim() === 'local-real', 'not_real_lab')
  const config = JSON.parse(read(join(root, 'settings.json')))
  check(config.developer === true && !config.booth && /^[a-f0-9-]{36}$/.test(config.sceneId), 'not_developer')
  const scenes = verify(join(root, 'developer', config.sceneId, 'world-scenes'), true)
  const scopes = readdirSync(scenes).filter(name => /^[a-f0-9]{64}$/.test(name))
  check(scopes.length === 1, 'unexpected_scope_count')
  const folder = verify(join(scenes, scopes[0]), true)
  const identity = JSON.parse(read(join(folder, 'atelier-orders-identity.json')))
  const raw = read(join(folder, 'atelier-orders.jsonl'))
  check(raw.endsWith('\n'), 'torn_log')
  const [head, ...records] = raw.trimEnd().split('\n').map(line => JSON.parse(line))
  check(head.version === 1 && head.id === identity.id, 'wrong_log')
  let previous = digest(head)
  return records.map(({ seq, previous: prev, data, hash: recorded }, index) => {
    check(seq === index + 1 && prev === previous && recorded === digest({ seq, previous, data }), 'log_chain')
    previous = recorded
    return data
  })
}

function compare(rows, peer) {
  check(peer.apiCount === 3 && peer.orders.length === 3 && peer.externalActions === 0, 'atelier_counts')
  const orders = rows.filter(r => r.kind === 'order')
  const starts = orders.filter(r => r.state === 'submitting')
  const final = [...new Map(orders.map(r => [r.orderId, r])).values()]
  check(starts.length === 3 && final.length === 3 && new Set(starts.map(r => r.orderId)).size === 3, 'lca_counts')
  check(new Set(final.map(r => r.runId)).size === 3 && new Set(final.map(r => digest(r.target))).size === 1, 'run_or_target')
  check(orders.some(r => r.intent.revision === 4 && r.state === 'needs_lookup' &&
    r.cause === 'drill_dropped_receipt' && !r.runId), 'no_drop_drill')
  const summary = final.map((r, i) => {
    const p = peer.orders[i]
    const rev = [1, 3, 4][i]
    const runHash = hash(r.runId).slice(0, 12)
    check(p.runHash === runHash && p.revision === rev && r.intent.revision === rev &&
      r.intent.worldId === 'demo' && r.intent.branchId === 'main' && r.intent.intentGen === 1, 'origin')
    check(r.target.mode === 'local' && r.target.release === p.release && r.target.epoch === p.epoch &&
      r.target.workspace_id.slice(0, 8) === p.workspaceShort && digest(r.job.target) === digest(r.target), 'target')
    check(r.state === 'ready' && !r.errorCategory && p.state === 'delivered' && r.job.id === r.runId &&
      r.job.state === 'delivered' && /^[a-f0-9]{64}$/.test(p.sha256) && p.sha256 === r.job.sha256, 'delivery')
    check(i === 2 ? r.placement === 'historical-late' && r.lateReason === 'event-advanced'
      : r.placement === 'current-candidate', 'wrong_placement')
    return { runHash, revision: rev, placement: r.placement, sha256: p.sha256 }
  })
  return { ledgerMatch: true, submitsRecorded: starts.length, apiCount: peer.apiCount, externalActions: 0, summary }
}

function selfTest() {
  const rows = []
  const peer = { apiCount: 3, externalActions: 0, orders: [] }
  for (const revision of [1, 3, 4]) {
    const id = String(revision).repeat(32)
    const target = { workspace_id: 'f'.repeat(32), mode: 'local', release: 'V2', epoch: 2 }
    const job = { id, target, state: 'delivered', sha256: hash(id) }
    const intent = { revision, branchId: 'main', worldId: 'demo', intentGen: 1 }
    const row = { kind: 'order', orderId: id, intent, target, state: 'submitting' }
    rows.push(row)
    if (revision === 4) rows.push({ ...row, state: 'needs_lookup', cause: 'drill_dropped_receipt' })
    rows.push({ ...row, state: 'ready', job, runId: id, lateReason: revision === 4 ? 'event-advanced' : null,
      placement: revision === 4 ? 'historical-late' : 'current-candidate' })
    peer.orders.push({ revision, runHash: hash(id).slice(0, 12), workspaceShort: 'ffffffff', release: 'V2',
      epoch: 2, state: 'delivered', sha256: job.sha256 })
  }
  assert.ok(compare(rows, peer).ledgerMatch)
  assert.throws(() => compare([...rows, rows[0]], peer), /lca_counts/)
  assert.throws(() => compare(rows, { ...peer, externalActions: 1 }), /atelier_counts/)
  assert.throws(() => compare(rows.filter(r => r.state !== 'needs_lookup'), peer), /no_drop_drill/)
  assert.throws(() => compare([...rows, { ...rows.at(-1), placement: 'current-candidate' }], peer), /wrong_placement/)
  peer.orders[0].sha256 = 'a'.repeat(64)
  assert.throws(() => compare(rows, peer), /delivery/)
  console.log('PASS synthetic ledger comparison and five negative checks')
}

try {
  if (process.argv[2] === '--self-test') selfTest()
  else {
    const peer = JSON.parse(readFileSync(0, 'utf8').replace(/^\uFEFF/, ''))
    console.log(JSON.stringify(compare(readLab(process.argv[2]), peer), null, 2))
  }
} catch (error) {
  console.error('FAIL', /^[a-z_]+$/.test(error.message) ? error.message : 'input_or_log_invalid')
  process.exitCode = 1
}
