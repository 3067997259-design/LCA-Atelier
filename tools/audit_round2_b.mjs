// Post-shutdown two-sided audit for Round 2 Stage B (external-once isolated book + Atelier scene_edit_r2).
// Usage:
//   prepare_round2_b.py --audit r2b-1218 | node tools/audit_round2_b.mjs r2b-1218 --expect-scenes aisle
//   prepare_round2_b.py --audit r2b-1218 | node tools/audit_round2_b.mjs r2b-1218 --expect-scenes aisle,duo
//   node tools/audit_round2_b.mjs --self-test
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

const EXPECTED_SCENES = {
  aisle: {
    revision: 3,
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
  duo: {
    revision: 4,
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

function readLab(run, baseDir = 'D:\\.lca-cache\\data') {
  check(typeof run === 'string' && /^r2b-[a-z0-9_-]{2,20}$/.test(run), 'invalid_run')
  const root = join(baseDir, 'wv04b-' + run)
  function verify(path, dir = false) {
    const s = lstatSync(path)
    check(realpathSync.native(path).toLowerCase() === path.toLowerCase() &&
      !s.isSymbolicLink() && (dir ? s.isDirectory() : s.isFile() && s.nlink === 1 && s.size <= 33554432), 'unsafe_path')
    return path
  }
  const read = path => readFileSync(verify(path), 'utf8')
  verify(root, true)
  check(read(join(root, 'visual-04b-mode.txt')).trim() === 'external-once', 'not_external_lab')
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

function compare({ orderRows, albumRows }, peer, expectedSceneNames) {
  check(expectedSceneNames.length === 1 || expectedSceneNames.length === 2, 'invalid_expected_scenes')
  check(expectedSceneNames[0] === 'aisle' && (expectedSceneNames.length === 1 || expectedSceneNames[1] === 'duo'),
    'scene_order_invalid')

  const n = expectedSceneNames.length
  check(peer.apiCount === n && peer.orders.length === n, 'atelier_counts')
  check(peer.unsettledActions === 0, 'unsettled_external_actions')

  const orders = orderRows.filter(r => r.kind === 'order')
  const starts = orders.filter(r => r.state === 'submitting')
  const final = [...new Map(orders.map(r => [r.orderId, r])).values()]
  check(starts.length === n && final.length === n && new Set(starts.map(r => r.orderId)).size === n, 'lca_counts')
  check(new Set(final.map(r => r.runId)).size === n, 'duplicate_run_id')
  check(new Set(final.map(r => r.target.workspace_id)).size === 1, 'workspace_mismatch')

  const candidates = albumRows.filter(r => r.kind === 'candidate')
  const decisions = albumRows.filter(r => r.kind === 'decision')
  check(candidates.length === n && new Set(candidates.map(c => c.plate.id)).size === n, 'album_candidate_count')
  check(decisions.length === 0, 'unexpected_auto_adoption')

  const controls = orderRows.filter(r => r.kind === 'control')
  check(controls.length >= 2 && controls.at(-1).enabled === false, 'master_switch_not_closed')

  const summary = expectedSceneNames.map((sceneName, i) => {
    const exp = EXPECTED_SCENES[sceneName]
    const r = final[i]
    const p = peer.orders[i]
    const runHash = hash(r.runId).slice(0, 12)
    check(p.runHash === runHash && p.revision === exp.revision && r.intent.revision === exp.revision &&
      r.intent.worldId === 'demo' && r.intent.branchId === 'main' && r.intent.intentGen === 1, 'origin')
    check(p.eventId === exp.eventId && p.sceneId === exp.sceneId && p.perspective === exp.perspective &&
      p.fixtureExceptTarget === true, 'scene_contract')
    check(r.target.mode === 'external' && p.mode === 'external' && r.target.release === p.release &&
      r.target.epoch === p.epoch && r.target.workspace_id.slice(0, 8) === p.workspaceShort &&
      digest(r.job.target) === digest(r.target), 'target')
    check(r.state === 'ready' && !r.errorCategory && !r.cause && p.state === 'delivered' &&
      r.job.id === r.runId && r.job.state === 'delivered' && /^[a-f0-9]{64}$/.test(p.sha256) &&
      p.sha256 === r.job.sha256 && p.originalBytesVerified === true, 'delivery')
    check(r.placement === 'current-candidate' && !r.lateReason, 'wrong_placement')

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

    // Verify external actions on this public order: at least 1 edit action carrying exact ordered refs, 0 images on text nodes!
    const actions = p.externalActions || []
    check(actions.length >= 1 && actions.every(a => a.state === 'confirmed' && !a.faultCode), 'external_action_incomplete')
    for (const a of actions) {
      if (a.kind === 'text') check((a.refSha256s || []).length === 0, 'text_node_received_images')
    }
    const editActions = actions.filter(a => a.kind === 'edit')
    check(editActions.length === 1, 'expected_single_edit_action')
    check(JSON.stringify(editActions[0].refSha256s) === JSON.stringify(exp.materials.map(m => m.sha256)),
      'wire_action_refs_mismatch')

    const plateEntry = candidates.find(c => c.plate.id === r.stagedPlateId)
    check(Boolean(plateEntry) && plateEntry.plate.source === 'atelier-external' &&
      plateEntry.plate.attribution?.placement === 'current-candidate' &&
      plateEntry.plate.attribution?.sceneRevision === exp.revision &&
      plateEntry.plate.sha256 === p.sha256, 'album_link')

    return {
      sceneName,
      revision: exp.revision,
      eventId: exp.eventId,
      runHash,
      target: { workspaceShort: p.workspaceShort, release: p.release, epoch: p.epoch, mode: p.mode },
      refs: ar.selectedRefs.map(x => ({ materialId: x.materialId, purpose: x.purpose, variant: x.variant, sha256: x.sha256, bytes: x.bytes })),
      refBytesTotal: ar.pngBytesTotal,
      missing: ar.missing,
      externalActions: actions.map(a => ({
        node: a.node, kind: a.kind, protocol: a.protocol, model: a.model, state: a.state,
        requestId: a.requestId, usage: a.usage, refCount: (a.refSha256s || []).length,
      })),
      placement: r.placement,
      plateSource: plateEntry.plate.source,
      albumStatus: 'candidate',
      deliveredSha256: p.sha256,
      deliveredBytes: p.bytes,
      dimensions: [p.width, p.height],
    }
  })

  return {
    ledgerMatch: true,
    expectedScenes: expectedSceneNames,
    submitsRecorded: starts.length,
    apiCount: peer.apiCount,
    deliveredCount: summary.length,
    albumCandidates: candidates.length,
    albumDecisions: decisions.length,
    finalControlEnabled: controls.at(-1).enabled,
    publicExternalActions: peer.publicExternalActions,
    internalExternalActions: peer.internalExternalActions,
    unsettledActions: peer.unsettledActions,
    summary,
  }
}

function selfTest() {
  const mkData = scenes => {
    const orderRows = [{ kind: 'control', enabled: true, paused: false, atMs: 1 }]
    const albumRows = []
    const peer = {
      apiCount: scenes.length,
      publicExternalActions: scenes.length * 2,
      internalExternalActions: 2,
      unsettledActions: 0,
      orders: [],
    }
    for (const sceneName of scenes) {
      const exp = EXPECTED_SCENES[sceneName]
      const id = String(exp.revision).repeat(32)
      const plateId = `00000000-0000-4000-8000-00000000000${exp.revision}`
      const target = { workspace_id: 'd'.repeat(32), mode: 'external', release: 'V2', epoch: exp.revision }
      const job = { id, target, state: 'delivered', sha256: hash(id) }
      const intent = { revision: exp.revision, branchId: 'main', worldId: 'demo', intentGen: 1 }
      const row = { kind: 'order', orderId: id, taskId: plateId, intent, target, state: 'submitting' }
      orderRows.push(row)
      orderRows.push({ ...row, state: 'ready', job, runId: id, stagedPlateId: plateId, lateReason: null, placement: 'current-candidate', errorCategory: null, cause: null })
      albumRows.push({
        kind: 'candidate',
        plate: {
          id: plateId, source: 'atelier-external', sha256: job.sha256,
          attribution: { placement: 'current-candidate', sceneRevision: exp.revision, branchId: 'main', sceneId: exp.sceneId, intentGen: 1, perspective: exp.perspective },
        },
      })
      peer.orders.push({
        sceneName, runHash: hash(id).slice(0, 12), eventId: exp.eventId, sceneId: exp.sceneId,
        revision: exp.revision, perspective: exp.perspective, fixtureExceptTarget: true,
        workspaceShort: 'dddddddd', release: 'V2', epoch: exp.revision, mode: 'external',
        flow: 'scene_edit_r2', state: 'delivered', sha256: job.sha256, bytes: 1000, width: 1200, height: 800,
        originalBytesVerified: true,
        assetRetrieve: { selectedRefs: exp.materials, missing: [], observerEntityId: exp.observerEntityId, pngBytesTotal: exp.pngBytesTotal },
        externalActions: [
          { node: 'rewrite', kind: 'text', protocol: 'google', model: 'gemini-3.5-flash', state: 'confirmed', faultCode: null, requestId: 'req-1', usage: {}, refSha256s: [] },
          { node: 'paint', kind: 'edit', protocol: 'google', model: 'gemini-3.1-flash-image', state: 'confirmed', faultCode: null, requestId: 'req-2', usage: {}, refSha256s: exp.materials.map(m => m.sha256) },
        ],
      })
    }
    orderRows.push({ kind: 'control', enabled: false, paused: true, atMs: 2 })
    return { lab: { orderRows, albumRows }, peer }
  }

  const s1 = mkData(['aisle'])
  assert.ok(compare(s1.lab, s1.peer, ['aisle']).ledgerMatch)
  const s2 = mkData(['aisle', 'duo'])
  assert.ok(compare(s2.lab, s2.peer, ['aisle', 'duo']).ledgerMatch)
  // Negative checks: unsettled action, text node leaked image, wrong plate source, wrong wire refs, local mode leak
  assert.throws(() => compare(s1.lab, { ...s1.peer, unsettledActions: 1 }, ['aisle']), /unsettled_external_actions/)
  const leakText = structuredClone(s1.peer)
  leakText.orders[0].externalActions[0].refSha256s = ['abc']
  assert.throws(() => compare(s1.lab, leakText, ['aisle']), /text_node_received_images/)
  const badSource = structuredClone(s1.lab)
  badSource.albumRows[0].plate.source = 'atelier-local'
  assert.throws(() => compare(badSource, s1.peer, ['aisle']), /album_link/)
  const swappedWire = structuredClone(s2.peer)
  swappedWire.orders[1].externalActions[1].refSha256s.reverse()
  assert.throws(() => compare(s2.lab, swappedWire, ['aisle', 'duo']), /wire_action_refs_mismatch/)
  console.log('PASS round2-b synthetic ledger comparison (r3-only & r3+r4) and four negative checks')
}

try {
  if (process.argv[2] === '--self-test') selfTest()
  else {
    const run = process.argv[2]
    const expectIdx = process.argv.indexOf('--expect-scenes')
    const baseIdx = process.argv.indexOf('--data-root')
    const scenes = (expectIdx >= 0 && process.argv[expectIdx + 1] ? process.argv[expectIdx + 1] : 'aisle,duo').split(',')
    const baseDir = baseIdx >= 0 && process.argv[baseIdx + 1] ? process.argv[baseIdx + 1] : 'D:\\.lca-cache\\data'
    const peer = JSON.parse(readFileSync(0, 'utf8').replace(/^\uFEFF/, ''))
    console.log(JSON.stringify(compare(readLab(run, baseDir), peer, scenes), null, 2))
  }
} catch (error) {
  console.error('FAIL', /^[a-z_]+$/.test(error.message) ? error.message : 'input_or_log_invalid')
  process.exitCode = 1
}
