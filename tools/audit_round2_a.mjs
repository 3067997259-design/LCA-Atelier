// Post-shutdown two-sided audit for Round 2 Stage A (4 real references, 2 local orders: aisle r3 + duo r4, reclaim r4).
// Pipe `prepare_round2_a.py --audit <run>` JSON on stdin. No service or network.
// Only a marked local-real isolated lab book under D:\.lca-cache\data is eligible. Never echoes raw records or paths.
import { createHash } from 'node:crypto'
import { lstatSync, readFileSync, readdirSync, realpathSync } from 'node:fs'
import { join } from 'node:path'
import assert from 'node:assert/strict'

const hash = value => createHash('sha256').update(value).digest('hex')
function canonical(value) {
  if (!value || typeof value !== 'object') return JSON.stringify(value)
  if (Array.isArray(value)) return '[' + value.map(canonical).join(',') + ']'
  return '{' + Object.keys(value).sort().map(k => JSON.stringify(k) + ':' + canonical(value[k])).join(',') + '}'
}
const digest = obj => hash(canonical(obj))
function check(condition, code) {
  if (!condition) throw new Error(code)
}

const EXPECTED_REFS = {
  3: {
    sceneName: 'aisle',
    eventId: 'evt-02',
    sceneId: 'library-aisle',
    perspective: 'first_person',
    observerEntityId: 'ent_taozi',
    materials: [
      { materialId: 'qingxi_summer', purpose: 'actor', variant: 'summer', sha256: 'cb5a5fc43fa55a8d59d73db913f30415bdc950b4cd7631999b93f58e368a8503', bytes: 361873 },
      { materialId: 'library_close', purpose: 'close', variant: '', sha256: '7022b34aa93c0d7699784a575112a9f9047b9a7d7168714558a3cc551388d83b', bytes: 1531074 },
    ],
    pngBytesTotal: 1892947,
  },
  4: {
    sceneName: 'duo',
    eventId: 'evt-03',
    sceneId: 'library-aisle',
    perspective: 'third_person',
    observerEntityId: null,
    materials: [
      { materialId: 'taozi_v2', purpose: 'actor', variant: '', sha256: 'ee766fe3b3f0e572d51027f167a6775e2591a1052329bb80b8063d2426361387', bytes: 11444121 },
      { materialId: 'qingxi_summer', purpose: 'actor', variant: 'summer', sha256: 'cb5a5fc43fa55a8d59d73db913f30415bdc950b4cd7631999b93f58e368a8503', bytes: 361873 },
      { materialId: 'library_wide', purpose: 'wide', variant: '', sha256: '05d094552760b9669f252dd24a2ea238c5443f657701c51fbd0ae3f75300f8ae', bytes: 1691901 },
    ],
    pngBytesTotal: 13497895,
  },
}

function verifyChain(raw, expectedId) {
  check(raw.endsWith('\n'), 'torn_log')
  const [head, ...records] = raw.trimEnd().split('\n').map(line => JSON.parse(line))
  check(head.version === 1 && head.id === expectedId, 'wrong_log')
  let previous = digest(head)
  return records.map(({ seq, previous: prev, data, hash: recorded }, index) => {
    check(seq === index + 1 && prev === previous && recorded === digest({ seq, previous, data }), 'log_chain')
    previous = recorded
    return data
  })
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

  const orderIdentity = JSON.parse(read(join(folder, 'atelier-orders-identity.json')))
  const orderRows = verifyChain(read(join(folder, 'atelier-orders.jsonl')), orderIdentity.id)

  const albumIdentity = JSON.parse(read(join(folder, 'illustrations-identity.json')))
  const albumRows = verifyChain(read(join(folder, 'illustrations.jsonl')), albumIdentity.id)

  return { orderRows, albumRows }
}

function compare({ orderRows, albumRows }, peer) {
  check(peer.apiCount === 2 && peer.orders.length === 2 && peer.externalActions === 0, 'atelier_counts')
  const orders = orderRows.filter(r => r.kind === 'order')
  const starts = orders.filter(r => r.state === 'submitting')
  const final = [...new Map(orders.map(r => [r.orderId, r])).values()]
  check(starts.length === 2 && final.length === 2 && new Set(starts.map(r => r.orderId)).size === 2, 'lca_counts')
  check(new Set(final.map(r => r.runId)).size === 2 && new Set(final.map(r => digest(r.target))).size === 1, 'run_or_target')
  check(!orders.some(r => r.state === 'needs_lookup'), 'unexpected_lookup_state')

  // Album integrity: exactly 2 candidate entries, 0 auto-adoption decisions, no duplicates.
  const candidates = albumRows.filter(r => r.kind === 'candidate')
  const decisions = albumRows.filter(r => r.kind === 'decision')
  check(candidates.length === 2 && new Set(candidates.map(c => c.plate.id)).size === 2, 'album_candidate_count')
  check(decisions.length === 0, 'unexpected_auto_adoption')

  // Control records must end with master switch OFF (closed before/on shutdown).
  const controls = orderRows.filter(r => r.kind === 'control')
  check(controls.length >= 2 && controls.at(-1).enabled === false, 'master_switch_not_closed')

  const summary = final.map((r, i) => {
    const p = peer.orders[i]
    const rev = [3, 4][i]
    const exp = EXPECTED_REFS[rev]
    const runHash = hash(r.runId).slice(0, 12)
    check(p.runHash === runHash && p.revision === rev && r.intent.revision === rev &&
      r.intent.worldId === 'demo' && r.intent.branchId === 'main' && r.intent.intentGen === 1, 'origin')
    check(p.eventId === exp.eventId && p.sceneId === exp.sceneId && p.perspective === exp.perspective &&
      p.fixtureExceptTarget === true && p.flow === 'scene_local', 'scene_contract')
    check(r.target.mode === 'local' && r.target.release === p.release && r.target.epoch === p.epoch &&
      r.target.workspace_id.slice(0, 8) === p.workspaceShort && digest(r.job.target) === digest(r.target), 'target')
    check(r.state === 'ready' && !r.errorCategory && !r.cause && p.state === 'delivered' &&
      r.job.id === r.runId && r.job.state === 'delivered' && /^[a-f0-9]{64}$/.test(p.sha256) &&
      p.sha256 === r.job.sha256 && p.originalBytesVerified === true, 'delivery')
    check(r.placement === 'current-candidate' && !r.lateReason, 'wrong_placement')

    // Verify Atelier AssetRetrieve exact reference order, SHA-256, bytes, and zero missing fallback.
    const ar = p.assetRetrieve
    check(ar && Array.isArray(ar.selectedRefs) && ar.missing.length === 0, 'asset_missing_or_fallback')
    check(ar.pngBytesTotal === exp.pngBytesTotal, 'ref_bytes_total')
    if (exp.observerEntityId) check(ar.observerEntityId === exp.observerEntityId, 'observer_mismatch')
    check(ar.selectedRefs.length === exp.materials.length, 'ref_count')
    for (let j = 0; j < exp.materials.length; j++) {
      const a = ar.selectedRefs[j], e = exp.materials[j]
      check(a.materialId === e.materialId && a.purpose === e.purpose && a.variant === e.variant &&
        a.sha256 === e.sha256 && a.bytes === e.bytes, 'ref_mismatch')
    }

    const plateEntry = candidates.find(c => c.plate.id === r.stagedPlateId)
    check(Boolean(plateEntry) && plateEntry.plate.source === 'atelier-local' &&
      plateEntry.plate.attribution?.placement === 'current-candidate' &&
      plateEntry.plate.attribution?.sceneRevision === rev &&
      plateEntry.plate.attribution?.branchId === 'main' &&
      plateEntry.plate.attribution?.sceneId === exp.sceneId &&
      plateEntry.plate.attribution?.intentGen === 1 &&
      plateEntry.plate.attribution?.perspective === exp.perspective &&
      plateEntry.plate.sha256 === p.sha256, 'album_link')

    return {
      sceneName: exp.sceneName,
      revision: rev,
      eventId: exp.eventId,
      runHash,
      target: {
        workspaceShort: p.workspaceShort,
        release: p.release,
        epoch: p.epoch,
        mode: p.mode,
      },
      refs: ar.selectedRefs.map(x => ({ materialId: x.materialId, purpose: x.purpose, variant: x.variant, sha256: x.sha256, bytes: x.bytes })),
      refBytesTotal: ar.pngBytesTotal,
      missing: ar.missing,
      placement: r.placement,
      albumStatus: 'candidate',
      deliveredSha256: p.sha256,
      deliveredBytes: p.bytes,
      dimensions: [p.width, p.height],
      plateDisplaySha256: plateEntry.plate.sha256,
    }
  })

  return {
    ledgerMatch: true,
    submitsRecorded: starts.length,
    apiCount: peer.apiCount,
    deliveredCount: summary.length,
    albumCandidates: candidates.length,
    albumDecisions: decisions.length,
    finalControlEnabled: controls.at(-1).enabled,
    externalActions: 0,
    internalRunsCount: (peer.internalRuns || []).length,
    summary,
  }
}

function selfTest() {
  const orderRows = [{ kind: 'control', enabled: true, paused: false, atMs: 1 }]
  const albumRows = []
  const peer = { apiCount: 2, externalActions: 0, internalRuns: [{ mode: 'check' }], orders: [] }
  for (const rev of [3, 4]) {
    const exp = EXPECTED_REFS[rev]
    const id = String(rev).repeat(32)
    const plateId = `00000000-0000-4000-8000-00000000000${rev}`
    const target = { workspace_id: 'e'.repeat(32), mode: 'local', release: 'V2', epoch: 2 }
    const job = { id, target, state: 'delivered', sha256: hash(id) }
    const intent = { revision: rev, branchId: 'main', worldId: 'demo', intentGen: 1 }
    const row = { kind: 'order', orderId: id, taskId: plateId, intent, target, state: 'submitting' }
    orderRows.push(row)
    orderRows.push({ ...row, state: 'ready', job, runId: id, stagedPlateId: plateId, lateReason: null, placement: 'current-candidate', errorCategory: null, cause: null })
    albumRows.push({
      kind: 'candidate',
      plate: {
        id: plateId, source: 'atelier-local', sha256: job.sha256,
        attribution: { placement: 'current-candidate', sceneRevision: rev, branchId: 'main', sceneId: exp.sceneId, intentGen: 1, perspective: exp.perspective },
      },
    })
    peer.orders.push({
      sceneName: exp.sceneName, runHash: hash(id).slice(0, 12), eventId: exp.eventId, sceneId: exp.sceneId,
      revision: rev, perspective: exp.perspective, fixtureExceptTarget: true, workspaceShort: 'eeeeeeee',
      release: 'V2', epoch: 2, mode: 'local', flow: 'scene_local', state: 'delivered',
      sha256: job.sha256, bytes: 1000, width: 1200, height: 768, originalBytesVerified: true,
      assetRetrieve: { selectedRefs: exp.materials, missing: [], observerEntityId: exp.observerEntityId, pngBytesTotal: exp.pngBytesTotal },
    })
  }
  orderRows.push({ kind: 'control', enabled: false, paused: true, atMs: 2 })
  assert.ok(compare({ orderRows, albumRows }, peer).ledgerMatch)
  assert.throws(() => compare({ orderRows, albumRows }, { ...peer, externalActions: 1 }), /atelier_counts/)
  assert.throws(() => compare({ orderRows: [...orderRows, orderRows[1]], albumRows }, peer), /lca_counts/)
  assert.throws(() => compare({ orderRows, albumRows: [...albumRows, { kind: 'decision', action: 'keep' }] }, peer), /unexpected_auto_adoption/)
  const badFallback = structuredClone(peer)
  badFallback.orders[0].assetRetrieve.missing = ['close_missing_fallback_wide']
  assert.throws(() => compare({ orderRows, albumRows }, badFallback), /asset_missing_or_fallback/)
  const swappedRefs = structuredClone(peer)
  swappedRefs.orders[1].assetRetrieve.selectedRefs.reverse()
  assert.throws(() => compare({ orderRows, albumRows }, swappedRefs), /ref_mismatch/)
  console.log('PASS round2-a synthetic ledger comparison and five negative checks')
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
