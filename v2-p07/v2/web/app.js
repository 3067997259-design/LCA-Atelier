// Atelier P07 workbench. The private scene room and the canvas keep separate edit state.
import {SceneRoom, shotFlow} from './scene.js';
import {proofAction,report as proofReport} from './proof_view.js';
import {PatchDesk} from './patch.js';
import {byId as $, icon, ib, esc, hex, sizeOf, states, modes, kinds, short, cherryError} from './icons.js';
import {Board} from './canvas.js';
import * as views from './views.js';
import * as models from './models.js';
import * as contract from './contract.js';
import * as semantic from './semantic.js';

const {button} = views;
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
const clone = structuredClone;

function equal(a, b) {
  if (a === b) return true;
  if (!a || !b || typeof a !== 'object' || typeof b !== 'object' || Array.isArray(a) !== Array.isArray(b)) return false;
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every(k => Object.hasOwn(b, k) && equal(a[k], b[k]));
}

function execGraph(g) {
  if (!g) return null;
  return {
    edges: g.edges,
    nodes: (g.nodes || []).map(({ui_properties, ...rest}) => rest),
  };
}

const tag = document.querySelector('meta[name=atelier-session]');
const auth = tag?.content || sessionStorage.getItem('atelier-session');
tag?.remove();
if (auth) sessionStorage.setItem('atelier-session', auth);
history.replaceState(null, '', '/');

const s = {
  state: null, tab: 'canvas', flow: null, base: null, undo: [], redo: [],
  run: null, request: '', context: {}, sceneBody: null, semantic: null, lastResolution: null,
  pending: false, runStarted: 0,
  stale: false, progress: '', remote: 0, specs: {}, historyId: null,
  offset: 0, filter: 'all', busy: 0, saving: false, error: '', lastErr: null,
};

let room, board, toastTimer, saveTimer, liveTimer, menu, submitModal, cancelModal, epoch = 0, spin = 0;
const apiError = (message, details = {}) => Object.assign(new Error(message), details);
const imageCache = new Map();
const safe = fn => (...args) => {
  try { Promise.resolve(fn(...args)).catch(report); } catch (error) { report(error); }
};

function toast(message, bad = false, lifetime = bad ? 5500 : 2400) {
  clearTimeout(toastTimer);
  $('toast').hidden = false;
  $('toast').className = bad ? 'bad' : '';
  $('toast').innerHTML = icon(bad ? 'warn' : 'check', 16) + `<span>${esc(message)}</span>`;
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, lifetime);
}

function report(err) {
  if (['offline', 'unauthorized', 'storage'].includes(err.code) && err.http!==403) serviceNotice(err.message);
  if (err.code === 'conflict') {
    if (err.current && s.tab==='canvas') s.remote = err.current;
    safe(refreshState)();
    top();
  }
  s.lastErr = err;
  const out = $('modal').open ? $('modal').querySelector('.modal-error') : null;
  if (out) {
    out.innerHTML = cherryError(err);
    out.hidden = false;
    out.scrollIntoView({block: 'nearest'});
  } else {
    toast(err.message || '操作未能完成', true);
  }
  if (err.node && s.flow && board?.node(err.node) && s.tab === 'canvas' && !$('modal').open) {
    board.choose([err.node], true);
  }
}

const challenge = Array.from(crypto.getRandomValues(new Uint8Array(24)), v => v.toString(16).padStart(2, '0')).join('');
let originalPeer;
async function localPeer() {
  const reply = await fetch('/health?challenge=' + challenge, {
    credentials: 'omit', redirect: 'error', cache: 'no-store', signal: AbortSignal.timeout(4000),
  });
  if (!reply.ok) return null;
  const p = await reply.json();
  if (p?.service !== 'atelier-v2' || !p.ready || !/^[a-f0-9]{32}$/.test(p.instance) ||
      !/^[a-f0-9]{64}$/.test(p.owner_proof)) return null;
  return p.instance + '/' + p.owner_proof;
}

async function request(path, body, png = false) {
  if (!auth) throw apiError('请双击 Start-Atelier.cmd 重新打开画室。');
  const sendingSecret = (path === '/api/provider/change' && body?.kind === 'connection' && body.key) ||
    (path === '/api/provider/directory' && body?.key);
  if (sendingSecret) {
    if (!originalPeer || await localPeer().catch(() => null) !== originalPeer) {
      throw apiError('画室服务已重启，请关闭旧标签页并重新打开。', {code: 'offline'});
    }
    await request('/api/providers');
  }
  const headers = {'Authorization': 'Session ' + auth, 'X-Atelier': 'workbench'};
  const options = {method: body === undefined ? 'GET' : 'POST', headers, redirect: 'error', credentials: 'omit', cache: 'no-store'};
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    options.body = path === '/api/inspect-file' ? body : JSON.stringify(body);
  }
  let res;
  try { res = await fetch(path, options); }
  catch { throw apiError('无法连接到本地画室服务，请确认进程仍在运行。', {code: 'offline'}); }
  if (png && res.ok && ['image/png', 'image/jpeg', 'image/webp'].includes(res.headers.get('Content-Type'))) return res.blob();
  const result = await res.json().catch(() => ({error: '服务端返回了无法识别的响应'}));
  if (!res.ok || png) throw apiError(result.error || '请求失败', {http: res.status, ...result});
  return result;
}

async function exclusive(fn) {
  if (s.busy) return;
  s.busy++;
  try { return await fn(); }
  finally { s.busy--; }
}

function imageUrl(path) {
  if (!imageCache.has(path)) {
    const pending = request(path, undefined, true).then(blob => URL.createObjectURL(blob)).catch(err => {
      imageCache.delete(path); throw err;
    });
    imageCache.set(path, pending);
    if (imageCache.size > 80) {
      const oldest = imageCache.keys().next().value, old = imageCache.get(oldest);
      old.then(url => URL.revokeObjectURL(url)).catch(() => {});
      imageCache.delete(oldest);
    }
  }
  return imageCache.get(path);
}

function loadImages(parent) {
  for (const img of parent.querySelectorAll('img[data-src]')) {
    const path = img.dataset.src;
    imageUrl(path).then(url => { if (img.isConnected) img.src = url; }).catch(err => {
      if (img.isConnected) {
        const el = img.closest('.thumbnail');
        if (el) { el.textContent = '图片不可用'; el.title = err.message; el.classList.add('missing'); }
        else img.alt = '图片不可用';
      }
    });
  }
}

async function download(id, sha = '') {
  const path = `/api/runs/${id}/${sha ? 'artifacts/' + sha : 'image'}`;
  const blob = await request(path, undefined, true);
  const url = URL.createObjectURL(blob), a = document.createElement('a');
  a.download = `Atelier-${id.slice(0, 10)}${sha ? '-' + sha.slice(0, 8) : ''}.png`;
  a.href = url;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
  toast('已开始下载 PNG');
}

function forgetImages(id) {
  for (const [path, pending] of imageCache) {
    if (path.startsWith('/api/runs/' + id + '/')) {
      pending.then(url => URL.revokeObjectURL(url)).catch(() => {});
      imageCache.delete(path);
    }
  }
}

async function refreshOriginal(id) {
  if (!id) return;
  const item = await request('/api/runs/' + id);
  if (s.run?.id === id && (item.state !== s.run.state || (!item.ready && s.run.ready))) {
    forgetImages(id); s.run = item; render(false, true);
  }
  if (s.tab === 'history' && s.detail?.id === id && s.detail.state !== item.state) {
    forgetImages(id); await openHistory(id);
  }
}

async function viewImage(id, sha = '') {
  const run = s.tab === 'history' ? s.detail : s.run;
  const changed = s.tab === 'canvas' && s.stale && id === s.run?.id;
  const image = `/api/runs/${id}/${sha ? 'artifacts/' + sha : 'image'}`;
  let blob;
  try { blob = await request(image, undefined, true); }
  catch (err) { forgetImages(id); safe(refreshOriginal)(id); throw err; }
  const url = URL.createObjectURL(blob);
  const title = (changed ? '上次生成 · ' : '') + (sha ? '节点中间图' : '成图预览');
  const caption = run?.id === id
    ? `<figcaption><span>${esc(runTitle(run))} · ${hex(id)}</span>${esc(run.request)}</figcaption>` : '';
  modal(title,
    `${changed ? '<div class="stale-note">当前草稿已有调整，关闭预览后点击「运行」可重新生成。</div>' : ''}
    <figure class="full-art"><img src="${url}" alt="成图预览">${caption}</figure>`, '',
    null, 'viewer', button('download', 'download', '下载 PNG', 'accent', `data-job="${id}" data-sha="${sha}"`));
  $('modal').addEventListener('close', () => URL.revokeObjectURL(url), {once: true});
}

function modal(title, html, confirm = '', fn = null, kind = '', tools = '', onCancel = null) {
  closeMenu();
  const d = $('modal');
  d.className = kind;
  submitModal = fn;
  cancelModal = onCancel;
  d.innerHTML = `<form id="modalForm" autocomplete="off">
    <header><h2>${esc(title)}</h2>${tools}${ib('dismiss', 'close', '关闭')}</header>
    <section class="modal-body">${html}<div class="modal-error" hidden></div></section>
    ${confirm ? `<footer>${button('cancel-modal', '', '取消', 'plain')}<button class="accent" type="submit">${esc(confirm)}</button></footer>` : ''}</form>`;
  if (!d.open) d.showModal();
  d.querySelector('input[autofocus]')?.select();
  loadImages(d);
}

function confirmAction(title, description, action, fn) {
  modal(title, `<p>${esc(description)}</p>`, action, fn);
}

function closeMenu() {
  $('popover').hidden = true; menu = null;
}

function showAt(x, y, width = 296) {
  const p = $('popover');
  p.hidden = false;
  p.style.width = Math.min(window.innerWidth - 24, width) + 'px';
  p.style.left = Math.min(Math.max(12, x), window.innerWidth - p.offsetWidth - 12) + 'px';
  p.style.top = Math.min(Math.max(12, y), window.innerHeight - p.offsetHeight - 12) + 'px';
}

function storage(label) { return 'atelierP07:' + s.state.space + ':' + label; }
function remember(label, obj) { try { localStorage.setItem(storage(label), JSON.stringify(obj)); } catch {} }
function recalled(label, other = null) {
  try { return JSON.parse(localStorage.getItem(storage(label)) || 'null') ?? other; } catch { return other; }
}

function snapshot() { return {name: s.flow.name, graph: s.flow.graph}; }
function dirty() { return !!s.flow && (s.flow.name !== s.base.name || !equal(s.flow.graph, s.base.graph)); }
function active() { return s.state.releases.find(r => r.id === s.state.active); }
function remoteGraph() {
  return s.flow.graph.nodes.some(n => ['LLM', 'Generate', 'Module'].includes(short(n.type))
    || (short(n.type) === 'VisionJudge' && n.data?.judgeMode === 'model')
    || (short(n.type) === 'BoundedRepair' && n.data?.enableRepair !== false));
}
function sceneGraph() { return s.flow?.graph?.nodes?.some(n => short(n.type) === 'SceneInput'); }
function trialInput() {
  return sceneGraph() && s.sceneBody
    ? {sceneBody: {...clone(s.sceneBody), request: s.request}}
    : {request: s.request, context: clone(s.context)};
}
function runTitle(r) { return (modes[r.mode] || r.mode) + ' · ' + (r.release || 'r' + r.rev); }

function syncStale() {
  s.privateShot = shotFlow(s.flow.graph);
  const changed = s.reg && s.run?.actions?.some(({spec}) => {
    const c = s.reg.connections.find(x => x.id === spec.connection);
    const m = s.reg.models.find(x => x.id === spec.modelRef);
    const p = spec.preset ? s.reg.presets.find(x => x.id === spec.preset) : null;
    const skill = spec.skill && s.reg.skills?.find(x => x.id === spec.skill.id);
    return !c?.configured || !c.enabled || c.rev !== spec.connectionRev ||
      !m?.enabled || m.rev !== spec.modelRev ||
      (spec.preset && (!p?.enabled || p.rev !== spec.presetRev)) ||
      (spec.skill && (!skill?.enabled || skill.rev !== spec.skill.rev));
  });
  // Layout-decoupled: dragging node positions does NOT mark artwork stale!
  const inputChanged = s.privateShot ? !s.run?.sceneBinding : !!s.run && (
    !!s.run.sceneBinding || s.request !== s.run.request ||
    !equal(trialInput(), s.run.sceneBody ? {sceneBody: s.run.sceneBody} :
      {request: s.run.request, context: s.run.context || {}}));
  s.stale = !!s.run && (!!changed || !!s.error || inputChanged ||
    !equal(execGraph(s.run.graph), execGraph(s.flow.graph)));
}

function top() {
  if (!s.flow) return;
  const scenes = s.tab === 'scenes';
  $('flowName').textContent = scenes ? '工作流' : s.flow.name;
  $('flowsBtn').title = scenes ? '当前画布 · ' + s.flow.name : '切换或管理工作流';
  $('edits').hidden = $('savePill').hidden = scenes;
  const actVer = active();
  $('active').innerHTML = `${icon(actVer?.external ? 'spark' : 'check', 13)}<span>线上 ${esc(s.state.active)}</span>`;
  $('active').classList.toggle('billed', !!actVer?.external);
  $('active').title = `线上版本 ${actVer?.name || ''}，点击查看版本与回滚`;

  const pill = $('savePill');
  if (s.remote) {
    pill.className = 'save-pill dirty';
    pill.innerHTML = `<button type="button" class="warn mini" data-act="reload">${icon('warn', 12)}有外部更新 · 刷新</button>`;
  } else if (s.saving) {
    pill.className = 'save-pill';
    pill.innerHTML = `${icon('spin', 12)}保存中…`;
  } else if (dirty()) {
    pill.className = 'save-pill dirty';
    pill.textContent = '● 待保存';
  } else {
    pill.className = 'save-pill';
    pill.innerHTML = `${icon('check', 12)}已自动保存`;
  }

  $('edits').querySelector('[data-act=undo]').disabled = !s.undo.length;
  $('edits').querySelector('[data-act=redo]').disabled = !s.redo.length;
  for (const b of $('tabs').querySelectorAll('button')) b.classList.toggle('selected', b.dataset.tab === s.tab);
  $('publish').disabled = s.pending || shotFlow(s.flow.graph) || s.tab==='scenes';
  $('publish').title = shotFlow(s.flow.graph) ? '工作台私有路线不能发布。公共单请使用 RC1 工作流。' : '将当前工作流设为公共入口';
  $('models').disabled = !!s.state.demo;
  $('models').title = s.state.demo?'演示工作区禁用模型连接':'服务商、模型、素材与安全阀';
  if(s.state.demo)$('active').innerHTML = icon('shield',14)+'<span>离线演示</span>';
  document.title = (scenes ? '场景工作台' : (dirty() ? '● ' : '') + s.flow.name) + ' · Atelier 画室';
}

function prompt() {
  const bound = !!s.privateShot;
  for(const el of $('promptBox').querySelectorAll('#request,#contextBtn,[data-act=write],[data-act=plan]')) el.hidden = bound;
  const note = $('shotPick'), snap = s.run?.sceneBinding?.snapshot;
  note.hidden = !bound;
  note.textContent = note.title = snap
    ? `上次试跑 · ${snap.title} r${snap.rev} · ${snap.shot}`
    : '在场景工作台选择镜头和修订，预演后试跑';
  if (document.activeElement !== $('request') && $('request').value !== s.request) {
    $('request').value = s.request;
  }
  const ctx = Object.keys(s.context).length;
  $('contextBtn').innerHTML = icon(ctx ? 'tune' : 'add', 13) + (ctx ? '上下文 · ' + ctx : '上下文');
  if (sceneGraph()) $('contextBtn').innerHTML = icon('tune', 13) + (s.sceneBody ? '场景已载入' : '编辑场景');
  $('try').innerHTML = icon(s.pending ? 'spin' : bound ? 'scene' : 'play', 15) + (s.pending ? '生成中' : bound ? '选择镜头' : '运行');
  $('try').title = bound ? '带着此工作流前往场景 · Ctrl + Enter' : '运行当前工作流 · Ctrl + Enter';
  $('try').disabled = s.pending;

  let last = '';
  if (s.pending) {
    last = icon('spin', 13) + ' ' + esc(s.progress || '运行中…');
  } else if (s.error) {
    last = `<button type="button" class="plain danger-text" data-act="last-error" title="点击查看诊断详情">${icon('warn', 14)}运行失败</button>`;
  } else if (s.run) {
    const run = s.run;
    const label = run.ready ? sizeOf(run) : (states[run.state] || run.state);
    last = `<button type="button" class="plain ${run.ready ? '' : 'warn'}" data-act="history-open" data-job="${run.id}" title="在作品与记录中查看">
      ${icon(run.ready ? 'history' : 'warn', 14)}${esc(label)}${icon('next', 12)}</button>`;
  }
  $('last').innerHTML = last;
}

function inspect() {
  const p = $('inspector'), n = board.single;
  p.hidden = !(board.inspector && n);
  $('canvas').classList.toggle('inspecting', !p.hidden);
  if (p.hidden) {
    p.replaceChildren();
  } else {
    const old = p.querySelector('form')?.dataset.key === n.id ? p.querySelector('.inspector-body')?.scrollTop || 0 : 0;
    p.innerHTML = views.inspector(s, n);
    if ($('nodeForm')) models.limitNode(s, n, $('nodeForm'));
    p.querySelector('.inspector-body').scrollTop = old;
    loadImages(p);
  }
}

function render(fit = false, keepForm = false) {
  syncStale(); top(); prompt(); board.render(fit);
  if (!keepForm) inspect();
}

function scheduleSave() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    if (dirty() && !s.busy && !board?.tool && !s.remote) {
      safe(() => save(false, true))();
    }
  }, 600);
}

function commit(graph, {name = s.flow.name, keep = false, group = '', fit = false} = {}) {
  if (equal(snapshot(), {name, graph})) return;
  if (!group || group !== s.editGroup) {
    s.undo.push(clone(snapshot()));
    if (s.undo.length > 100) s.undo.shift();
  }
  s.editGroup = group; s.redo = [];
  s.flow = {...s.flow, name, graph};
  if (group && equal(s.undo.at(-1), snapshot())) { s.undo.pop(); s.editGroup = ''; }
  s.error = '';
  render(fit, keep);
  scheduleSave();
}

function navigateUndo(back) {
  const from = back ? s.undo : s.redo, to = back ? s.redo : s.undo;
  if (!from.length) return;
  to.push(clone(snapshot()));
  s.flow = {...s.flow, ...from.pop()}; s.editGroup = '';
  board.inspector = false; board.ids.clear(); board.cancelConnection();
  render(false);
  scheduleSave();
  toast(back ? '已撤销' : '已重做');
}

async function edited(op, g = s.flow.graph) {
  return request('/api/edit', {graph: g, op});
}

async function change(op, options = {}) {
  const result = await edited(op);
  commit(result.graph, options);
  return result;
}

function guardForm() {
  const form = $('nodeForm');
  if (form && !form.reportValidity()) throw apiError('请先修正节点中的无效输入');
}

function serviceNotice(message = '') {
  const el = $('serviceNotice');
  el.textContent = message;
  el.hidden = !message;
}

async function refreshState() {
  const state = await request('/api/state');
  s.state = state;
  await models.refreshModels(s, request);
  serviceNotice(state.storageBlocked ? '磁盘写入异常，已暂停接单，请检查磁盘空间后重启。' :
    state.outdated ? '本地渲染组件已升级，请重新发布当前工作流。' :
    state.assetIssue ? '内置色卡不可用：' + state.assetIssue : '');
  s.specs = Object.fromEntries(state.catalog.map(d => [d.type, d]));
  if (s.flow) {
    const current = state.flows.find(f => f.id === s.flow.id);
    s.remote = current && current.rev > s.flow.rev ? current.rev : 0;
    top();
    const stale = s.stale;
    syncStale();
    if (stale !== s.stale && s.tab === 'canvas' && !board.tool) {
      prompt(); board.render();
    }
  }
}

async function save(show = true, auto = false) {
  clearTimeout(saveTimer);
  if (board.tool) {
    if (!auto) throw apiError('请先松开拖动。');
    return;
  }
  if (!auto) guardForm();
  if (s.remote) {
    if (!auto) throw apiError('工作流已在其他位置更新，请刷新或另存副本。', {code: 'conflict'});
    return;
  }
  if (!dirty()) {
    if (show) toast('已是最新');
    return;
  }
  s.saving = true; top();
  try {
    const editing = s.flow;
    const saved = await request('/api/save', {flow: editing.id, rev: editing.rev, ...snapshot()});
    if (s.flow.id !== saved.id) return;
    const changed = s.flow !== editing;
    s.flow = changed ? {...s.flow, rev: saved.rev, updated: saved.updated} : saved;
    s.base = clone(saved); s.editGroup = ''; s.remote = 0;
    const activeFlow = s.state.flows.find(f => f.id === saved.id);
    Object.assign(activeFlow || {}, {rev: saved.rev, name: saved.name, updated: saved.updated});
    render(false, true);
    if (changed && dirty()) scheduleSave();
    else if (show) toast('已保存');
  } finally {
    s.saving = false; top();
  }
}

function _rememberRun(r) { remember('run:' + r.flow, r.id); }

async function openFlow(id, {silent = false, prior = null, trial = null} = {}) {
  clearTimeout(saveTimer);
  const ticket = ++epoch;
  const flow = await request('/api/flows/' + id);
  if (ticket !== epoch) return;
  let run = null;
  const key = trial?.id || s.state.latestPreviews?.[id] || recalled('run:' + id) ||
    s.state.releases.find(v => v.flow === id && v.rev === flow.rev)?.probe;
  if (typeof key === 'string' && /^[a-f0-9]{32}$/.test(key)) {
    try { run = await request('/api/runs/' + key); } catch {}
  }
  if (ticket !== epoch) return;
  if (run && run.flow !== id) run = null;
  if (trial && (!run || run.rev !== flow.rev || !['preview', 'step'].includes(run.mode))) {
    throw apiError('该工作流已有更新，可通过「另存为新草稿」复现当时的图。');
  }
  s.flow = flow; s.base = clone(flow); s.run = run; s.undo = []; s.redo = [];
  s.editGroup = ''; s.remote = 0; s.error = ''; s.lastErr = null;
  s.progress = run?.step || ''; s.pending = !!run?.pending;
  const example = !flow.graph.nodes.length || remoteGraph()
    ? '透明玻璃杯旁有一只橘子，晨光穿过窗棂，投下细长的影子。' : s.state.example;
  s.request = (prior?.sceneBinding?null:prior?.request) ?? (run?.sceneBinding?null:run?.request) ?? example;
  s.context = clone(prior?.context || run?.context || {});
  s.sceneBody = clone((prior || run)?.sceneBody || null);
  s.lastResolution = null;
  remember('current', flow.id);
  board.ids.clear(); board.inspector = false; board.edge = ''; board.connection = null; board.setMode('cursor');
  await go('canvas');
  render(true);
  if (!silent) toast('已切换至「' + flow.name + '」');
  if (run?.pending) safe(() => preview(run))();
}

async function reload() {
  const apply = async () => { await refreshState(); await openFlow(s.flow.id, {prior: s}); };
  if (dirty()) return confirmAction('刷新外部更改', '当前画布有未保存的改动，刷新会覆盖这些改动。', '覆盖并刷新', apply);
  await apply();
}

async function switchFlow(id) {
  if (id === s.flow.id) return reload();
  if (dirty()) await save(false);
  await openFlow(id);
}

async function flows() {
  await refreshState();
  $('popover').innerHTML = views.flowList(s);
  menu = {kind: 'flows'};
  const r = $('flowsBtn').getBoundingClientRect();
  showAt(r.left - 4, r.bottom + 8, 326);
}

function shelf(id) {
  const flow = s.state.flows.find(f => f.id === id);
  if (!flow) return;
  const archived = !flow.archived;
  const apply = async () => {
    if (s.flow.id === id && dirty()) await save(false);
    await request('/api/archive', {flow: flow.id, rev: flow.rev, archived});
    await refreshState();
    if (archived && s.flow.id === flow.id) await openFlow('sample', {silent: true});
    toast(archived ? '已收起，可在列表底部找回' : '已恢复显示');
  };
  if (!archived) return exclusive(apply);
  confirmAction('收起「' + flow.name + '」', '收起后移到工作流列表底部，历史作品保留。', '收起', apply);
}

function newFlow(type) {
  const title = ({duplicate: '新建副本', new: '新建工作流', rename: '重命名工作流'})[type];
  const name = type === 'new' ? '新工作流' : s.flow.name + (type === 'duplicate' ? ' 副本' : '');
  modal(title, views.newForm(type, name.slice(0, 40), s.state.demo), type === 'rename' ? '保存名称' : '创建并打开', async form => {
    const next = form.get('name').trim();
    if (!next) throw apiError('请输入工作流名称');
    if (type === 'rename') { commit(s.flow.graph, {name: next}); return; }
    const prior = type === 'duplicate' ? {request: s.request, context: clone(s.context), sceneBody: clone(s.sceneBody)} : null;
    let data;
    if (type === 'new') {
      if (dirty()) await save(false);
      data = {name: next, template: form.get('template')};
    } else if (dirty() || s.remote) {
      data = {name: next, graph: s.flow.graph};
    } else {
      data = {name: next, source: s.flow.id, rev: s.flow.rev};
    }
    const flow = await request('/api/new', data);
    await refreshState(); await openFlow(flow.id, {prior});
  });
}

function fileMenu() {
  modal('导入 / 导出工作流',
    `<p class="small">导出当前画布的节点、参数和连线为 JSON（不含 API Key 与图片）。</p>
     ${button('save-file', 'download', '导出 JSON 文件', 'soft')}
     <div class="section-title">导入 JSON 为新工作流</div>
     <label class="field"><span>选择工作流 JSON 文件</span>
       <input type="file" accept=".json,application/json" name="workflow" required></label>`,
    '导入并预览', async form => {
      const file = form.get('workflow');
      if (!file || !/\.json$/i.test(file.name) || !file.size || file.size > 524288) {
        throw apiError('请选择 512 KiB 以内的 .json 工作流文件。');
      }
      let raw;
      try { raw = new TextDecoder('utf-8', {fatal: true}).decode(await file.arrayBuffer()); }
      catch { throw apiError('文件不是有效的 UTF-8 文本。'); }
      const doc = await request('/api/inspect-file', raw);
      const names = doc.graph.nodes.map(n => s.specs[n.type]?.label || n.type);
      modal('确认导入',
        `<label class="field"><span>工作流名称</span><input autofocus name="name" required maxlength="40" value="${esc(doc.name)}"></label>
        <p class="small">${names.length} 个节点 · ${doc.graph.edges.length} 条连线</p>
        <div class="chip-list">${names.map(n => `<span>${esc(n)}</span>`).join('')}</div>`,
        '创建并打开', async fields => {
          if (dirty()) await save(false);
          const opened = await request('/api/new', {graph: doc.graph, name: fields.get('name').trim()});
          await refreshState(); await openFlow(opened.id);
        });
    });
}

function saveFile() {
  const {id, name, rev, graph} = s.flow;
  const blob = new Blob([JSON.stringify({id, name, rev, graph}, null, 2) + '\n'], {type: 'application/json'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `Atelier-${id}-r${rev}.json`;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
  $('modal').close();
  toast('已导出 JSON');
}

function palette(x = 78, y = 120, at = null, source = null) {
  menu = {kind: 'palette', at, source};
  const title = source ? '连接到 ' + (kinds[source.kind] || source.kind) : '添加节点';
  $('popover').innerHTML = `<div class="palette"><div class="menu-title">${title}${ib('close-menu', 'close', '关闭', '', 14)}</div>
    <label class="search">${icon('search', 15)}<input id="find" type="search" placeholder="搜索节点…" autocomplete="off"></label>
    <section id="options">${views.palette(s.specs, source)}</section></div>`;
  showAt(x, y, 266); $('find').focus();
  $('find').oninput = () => { $('options').innerHTML = views.palette(s.specs, source, $('find').value); };
}

async function addNode(kind, opt = {}, location = null, data = {}) {
  const placing = location || menu || {};
  closeMenu();
  const at = board.suggest(placing.at, kind === 'Output' ? 308 : 240);
  if (placing.source?.side === 'outputs') {
    if (kind === 'Detail' && opt.port === 'value') data = {...data, valueType: placing.source.kind};
    if (kind === 'Generate' && opt.port === 'ratio') data = {...data, aspect_ratio: 'upstream'};
  }
  const result = await edited({op: 'add', type: kind, ...at, data});
  const id = result.change.added[0];
  let doc = result.graph;
  if (placing.source) {
    const p = placing.source;
    const wire = p.side === 'inputs'
      ? {source: id, sourceHandle: opt.port, target: p.which, targetHandle: p.handle}
      : {source: p.which, sourceHandle: p.handle, target: id, targetHandle: opt.port};
    doc = (await edited({op: 'connect', ...wire}, doc)).graph;
  }
  board.choose();
  commit(doc, {fit: !placing.at});
  board.setMode('cursor');
  board.choose([id]);
  board.nudgeIntoView(id);
}

async function dropImages(files, worldPos) {
  await exclusive(async () => {
    const tokens = [];
    for (const file of files.slice(0, 14)) {
      if (file.size > 24 * 1024 * 1024) {
        toast(`${file.name} 超过 24 MiB，已跳过`, true);
        continue;
      }
      const data = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result.split(',')[1]);
        reader.onerror = () => reject(new Error('图片读取失败'));
        reader.readAsDataURL(file);
      });
      const label = file.name.replace(/\.[^.]+$/, '').slice(0, 48) || '参考图';
      const mat = await request('/api/material/import', {label, purpose: 'actor', data});
      tokens.push(`${mat.id}@${mat.version}:${mat.purpose}`);
    }
    if (!tokens.length) return;
    await models.refreshModels(s, request);
    const sel = board.single;
    const targetMat = (sel && short(sel.type) === 'Materials')
      ? sel : s.flow.graph.nodes.find(n => short(n.type) === 'Materials');
    if (targetMat) {
      const existing = (targetMat.data.selection || '').split(',').map(x => x.trim()).filter(Boolean);
      const merged = [...existing, ...tokens].slice(0, 14).join(',');
      const res = await edited({op: 'set', id: targetMat.id, data: {selection: merged}});
      commit(res.graph);
      board.choose([targetMat.id], true);
      toast(`已追加 ${tokens.length} 张参考图`);
      return;
    }
    // Insert inline before Generate.text if wired, otherwise drop at cursor
    const gen = s.flow.graph.nodes.find(n => short(n.type) === 'Generate');
    const wire = gen && s.flow.graph.edges.find(e => e.target === gen.id && e.targetHandle === 'text');
    let added;
    if (wire) {
      added = await edited({op: 'insert', wire: wire.id, type: 'Materials', data: {selection: tokens.join(',')}});
    } else {
      const at = board.suggest(worldPos, 236);
      added = await edited({op: 'add', type: 'Materials', ...at, data: {selection: tokens.join(',')}});
    }
    const newId = added.change.added[0];
    commit(added.graph);
    board.choose([newId], true);
    toast(`已添加 ${tokens.length} 张参考图${wire ? '并接入生图节点' : ''}`);
  });
}

async function remove() {
  if (board.edge) return change({op: 'disconnect', id: board.edge});
  if (!board.ids.size) return;
  const ids = [...board.ids];
  await change({op: 'remove', ids});
  board.choose();
  board.revealIfEmpty();
  toast('已删除，Ctrl + Z 可撤销');
}

function insert() {
  const id = board.edge;
  const wire = s.flow.graph.edges.find(e => e.id === id);
  if (!wire) return;
  const allowed = board.insertable(wire);
  const items = allowed.map(d => `<label><input type="radio" name="kind" value="${d.key}" ${d === allowed[0] ? 'checked' : ''}>
    <span>${icon(d.icon, 16)}<b>${esc(d.label)}</b><small>${esc(d.description)}</small></span></label>`).join('');
  modal('插入节点', `<div class="template-options">${items}</div>`, '插入', async form => {
    const result = await change({op: 'insert', wire: id, type: form.get('kind')});
    board.choose(result.change.added, true);
  });
}

function replace() {
  const ids = [...board.ids], g = s.flow.graph, chosen = new Set(ids);
  const incoming = g.edges.filter(e => chosen.has(e.target) && !chosen.has(e.source));
  const out = g.edges.filter(e => chosen.has(e.source) && !chosen.has(e.target));
  if (incoming.length !== 1 || !out.length || new Set(out.map(e => e.source + '.' + e.sourceHandle)).size !== 1) {
    throw apiError('请选中具有单一输入和输出的连续节点段。');
  }
  const first = incoming[0], last = out[0];
  const input = board.def(board.node(first.target)).inputs.find(p => p.key === first.targetHandle).kind;
  const output = board.def(board.node(last.source)).outputs.find(p => p.key === last.sourceHandle).kind;
  const allowed = Object.values(s.specs).filter(d => d.inputs.length === 1 && d.outputs.length === 1 &&
    d.inputs[0].kind === input && d.outputs[0].kind === output);
  if (input === output) allowed.push({key: 'bypass', label: '直接跳过（旁路）'});
  if (!allowed.length) throw apiError('没有匹配端口类型的可替换节点。');
  const best = allowed.find(x => x.type !== board.node(ids[0]).type) || allowed[0];
  modal('替换节点',
    `<label class="field"><span>替换为</span><select name="type">${allowed.map(a =>
      `<option value="${a.key}" ${a === best ? 'selected' : ''}>${esc(a.label)}</option>`).join('')}</select></label>`,
    '确认替换', async form => {
      const result = await change({op: 'replace', ids, type: form.get('type')});
      board.choose(result.change.added);
      toast('已替换');
    });
}

function layout() {
  const g = clone(s.flow.graph);
  const col = Object.fromEntries(g.nodes.map(n => [n.id, 0]));
  for (let i = 0; i < g.nodes.length; i++) for (const e of g.edges) col[e.target] = Math.max(col[e.target], col[e.source] + 1);
  const amounts = {}, seen = {};
  for (const c of Object.values(col)) amounts[c] = (amounts[c] || 0) + 1;
  for (const n of g.nodes) {
    const c = col[n.id], k = seen[c] || 0; seen[c] = k + 1;
    n.ui_properties.position = {x: c * 340, y: (k - (amounts[c] - 1) / 2) * 280};
  }
  commit(g, {fit: true});
  board.fit();
}

function checkText(text) {
  if (!text.trim() || [...text].length > 8192 || text.split('\n').length > 128) {
    throw apiError('请输入 1–8192 字的画面描述。');
  }
}

async function confirmModel(stopAt = null) {
  if (s.pending) return;
  checkText(s.request);
  await save(false);
  const payload = {flow: s.flow.id, rev: s.flow.rev, ...trialInput(), ...(stopAt ? {stopAt} : {})};
  const estimate = await request('/api/estimate', payload);
  modal(stopAt ? '分步运行预览' : '运行预演', models.projection(estimate),
    stopAt ? '运行到这里' : '确认并运行', async () => {
      const job = await request('/api/preview', {...payload, approval: estimate.approval, acceptCost: 'count', ...models.outputGrant()});
      $('modal').close();
      safe(() => preview(job))();
    }, 'outbound');
}

function startTimer() {
  clearInterval(liveTimer);
  s.runStarted = Date.now();
  liveTimer = setInterval(() => {
    if (!s.pending) return clearInterval(liveTimer);
    const txt = ((Date.now() - s.runStarted) / 1000).toFixed(1) + 's';
    for (const el of document.querySelectorAll('[data-timer]')) el.textContent = txt;
  }, 100);
}

async function preview(existing = null, {stopAt = null, forceModal = false} = {}) {
  if (!existing && shotFlow(s.flow.graph)) {
    if(dirty())await save(false);
    return go('scenes',{route:s.flow.id});
  }
  if (s.pending && !existing) return;
  if (!existing) guardForm();
  const text = s.request;
  if (!existing) {
    checkText(text);
    if (remoteGraph()) {
      const mode = s.reg?.preferences?.confirmMode || 'always';
      const nodes = s.flow.graph.nodes;
      const simple = nodes.filter(n => ['Generate','LLM'].includes(short(n.type))).length === 1 &&
        !nodes.some(n=>['Materials','Module','VisionJudge','BoundedRepair'].includes(short(n.type))||
          n.data?.useRefs||n.data?.useDraft||n.data?.useMask||n.data?.reviewed);
      if (forceModal || sceneGraph() || !simple || mode !== 'smart') {
        return exclusive(() => confirmModel(stopAt));
      }
    }
  }
  const token = epoch;
  const input = trialInput();
  s.error = ''; s.lastErr = null; s.progress = ''; s.pending = true;
  startTimer();
  render(false, true);
  let job = existing;
  try {
    if (!existing) {
      await exclusive(async () => {
        await save(false);
        const body = {
          flow: s.flow.id, rev: s.flow.rev,
          ...input,
          ...(stopAt ? {stopAt} : {}),
          ...(remoteGraph() ? {quickRun: true} : {}),
        };
        job = await request('/api/preview', body);
      });
    }
    if (!job) return;
    s.run = null;
    _rememberRun(job);
    while (job.pending && epoch === token) {
      await wait(350);
      job = await request(job.status_url);
      if (epoch !== token) return;
      const action = job.actions?.find(a => a.node === job.step);
      if (s.progress !== job.step || s.actionState !== action?.state) {
        s.progress = job.step || ''; s.actionState = action?.state;
        prompt(); board.render();
      }
    }
    if (epoch !== token) return;
    s.run = job;
    if (job.actions?.length) await models.refreshModels(s, request);
    if (job.ready) toast(`生成完成 · ${sizeOf(job)}`);
    else if (job.state === 'partial') toast('已完成改写，可点 📌 固定输出');
    else if (job.error) {
      s.error = job.error;
      s.lastErr = {message: job.error, code: job.code, node: job.errorNode};
      toast(job.error, true);
    }
  } catch (err) {
    if (epoch === token) { s.error = err.message; s.lastErr = err; }
    throw err;
  } finally {
    if (token === epoch) {
      clearInterval(liveTimer);
      s.pending = false; s.progress = ''; s.actionState = '';
      render(false, !!$('nodeForm')?.contains(document.activeElement));
      if (s.tab === 'history' && job && s.historyId === job.id) await openHistory(job.id);
    }
  }
}

async function plan(publish, probeRun = '') {
  if(!publish && shotFlow(s.flow.graph)){
    if(dirty())await save(false);
    return go('scenes',{route:s.flow.id});
  }
  if (remoteGraph() && !publish) return confirmModel(null);
  await save(false);
  const args = {flow: s.flow.id, rev: s.flow.rev};
  if (probeRun) {
    args.probeRun = probeRun;
  } else if (remoteGraph() && s.run?.ready && s.run.mode === 'preview' &&
             s.run.flow === s.flow.id && s.run.rev === s.flow.rev && !s.stale) {
    args.probeRun = s.run.id;
  }
  const p = await request('/api/plan', args);
  const candidate = !remoteGraph() && s.run?.mode === 'preview' && s.run.ready && !s.stale &&
    s.run.rev === p.rev && s.run.flow === p.flow ? s.run.id : '';
  const liveOverview = p.scopeDiff ? await request('/api/semantic/overview') : null;

  if (publish) {
    const scopeHtml = semantic.scopeDiffHtml(p, liveOverview);
    modal('发布为线上版本', views.planPanel(p, true, s.specs, candidate, s.request, s.context) + scopeHtml,
      p.canPublish ? '确认发布' : '', p.canPublish ? async form => {
        let finalArgs = {...args};
        let finalPlan = p;
        if (p.scopeDiff) {
          const scopeMode = form.get('scopeMode') || 'frozen_bindings';
          const scopeApproval = scopeMode === 'world_adopted'
            ? {
                scopeMode: 'world_adopted',
                worlds: p.scopeDiff.releaseScope.allowedWorlds,
                branches: p.scopeDiff.releaseScope.allowedBranches,
              }
            : {
                scopeMode: 'frozen_bindings',
                worlds: p.scopeDiff.releaseScope.allowedWorlds,
                branches: p.scopeDiff.releaseScope.allowedBranches,
                entityIds: form.getAll('scopeEntity'),
                bindingIds: form.getAll('scopeBinding'),
              };
          finalArgs = {...args, scopeApproval};
          finalPlan = await request('/api/plan', finalArgs);
          if (scopeMode !== 'world_adopted') {
            const scope = finalPlan.scopeDiff.releaseScope;
            const unchanged = (selected, live) => selected.every(x =>
              live.some(y => y.id === x.id && y.rev === x.rev));
            if (p.epoch !== finalPlan.epoch || !equal(p.outbound, finalPlan.outbound) ||
                !unchanged(scope.entities, liveOverview.entities) ||
                !unchanged(scope.bindings, liveOverview.bindings)) {
              throw apiError('发布入口、资产版本或外发预演已变化，请关闭窗口并重新核对。');
            }
          } else if (p.epoch !== finalPlan.epoch || !equal(p.outbound, finalPlan.outbound)) {
            throw apiError('发布入口或外发预演已变化，请关闭窗口并重新核对。');
          }
        }
        if (finalPlan.external) {
          finalArgs.grant = {
            cap: Number(form.get('grantCap')), parallel: Number(form.get('grantParallel')),
            hours: Number(form.get('grantHours')), acceptCost: 'count',
            ...(finalPlan.outbound.variableOutput ? {acceptOutput: 'variable'} : {}),
          };
        }
        const result = await request('/api/publish', {...finalArgs, approval: finalPlan.approval, epoch: finalPlan.epoch});
        await refreshState();
        if (s.tab === 'versions') $('versions').innerHTML = views.versions(s);
        toast(`已发布线上版本 ${result.active}`);
      } : null, p.external || p.scopeDiff ? 'outbound' : '');
  } else {
    modal('运行预演', views.planPanel(p, false, s.specs, candidate, s.request, s.context),
      '确认并运行', async () => {
        $('modal').close();
        safe(() => preview())();
      });
  }
}

function activate(id) {
  const nonce = s.state.epoch;
  const dest = s.state.releases.find(v => v.id === id);
  confirmAction(`切换线上版本至 ${id}`,
    `将外部入口从 ${s.state.active} 切换为 ${id}（${dest.name}），切换后新请求立即生效。`,
    '确认切换', async () => {
      const result = await request('/api/activate', {release: id, epoch: nonce});
      await refreshState();
      $('versions').innerHTML = views.versions(s);
      toast('已切换至 ' + result.active);
    });
}

function contextBox() {
  const keys = ['place', 'observer', 'subject', 'encounter', 'outfit'];
  const labels = ['地点 (place)', '观察者 (observer)', '主体 (subject)', '相遇次数 (encounter)', '服装 (outfit)'];
  const placeholders = ['图书馆', '桃子', '晴汐', '2', 'q2'];
  modal('场景上下文（选填）',
    `<p class="small">勾选「附带场景上下文」的节点会读取这里的字段。</p>
    ${keys.map((k, i) => `<label class="field"><span>${labels[i]}</span>
      <input name="${k}" autocomplete="off" ${i === 3 ? 'type="number" min="1" max="9999"' : 'maxlength="60"'}
        value="${esc(s.context[k])}" placeholder="${placeholders[i]}"></label>`).join('')}
    ${button('clear-context', '', '清空全部', 'plain mini')}`,
    '确定', form => {
      const next = {};
      for (const key of keys) {
        const v = form.get(key).trim();
        if (v) next[key] = key === 'encounter' ? Number(v) : v;
      }
      s.context = next;
      render();
    });
}

async function go(tab, target=null) {
  s.tab = tab;
  closeMenu();
  for (const k of ['canvas', 'scenes', 'history', 'versions']) $(k).hidden = tab !== k;
  top();
  if (tab === 'canvas') {
    ++spin;
    if (board.autoFit) board.fit();
    board.map();
  } else if (tab === 'history') {
    await openHistory();
  } else if(tab==='scenes'){
    ++spin;
    await room.enter(target);
  } else {
    ++spin;
    await refreshState();
    $('versions').innerHTML = views.versions(s);
  }
}

function rows() {
  const all = s.page?.runs || [], selected = s.filter === 'all' ? all : all.filter(r => r.mode === s.filter);
  $('runRows').innerHTML = views.runRows(selected, s.historyId, s.state.releases);
  loadImages($('runRows'));
  $('runPrev').disabled = !s.offset;
  $('runNext').disabled = s.offset + all.length >= s.page.total;
  $('range').textContent = s.page.total ? `${s.offset + 1}–${s.offset + all.length} / ${s.page.total}` : '0';
}

async function openHistory(id = null) {
  const seq = ++spin;
  if (s.tab !== 'history') {
    s.tab = 'history'; $('canvas').hidden = true; $('scenes').hidden = true; $('versions').hidden = true; $('history').hidden = false; top();
  }
  const page = await request('/api/runs/page/' + s.offset);
  if (seq !== spin) return;
  s.page = page;
  if (!id || page.runs.some(r => r.id === id)) {
    if (!id) id = page.runs.find(r => s.filter === 'all' || r.mode === s.filter)?.id;
  }
  s.historyId = id;
  $('history').innerHTML = `<aside class="history-side">
    <div class="inline"><h2>作品与记录</h2>${ib('update-history', 'refresh', '刷新')}</div>
    <select id="filter" aria-label="按来源筛选">${[['all', '全部来源'], ...Object.entries(modes)].map(([k, v]) =>
      `<option value="${k}" ${s.filter === k ? 'selected' : ''}>${v}</option>`).join('')}</select>
    <div id="runRows"></div>
    <footer>${ib('prev-page', 'back', '上一页', 'id="runPrev"')}<small id="range"></small>${ib('next-page', 'next', '下一页', 'id="runNext"')}</footer>
  </aside>
  <article class="history-detail" id="detail"><p class="empty-line">${id ? '加载中…' : '暂无创作记录'}</p></article>`;
  rows();
  $('filter').onchange = () => { s.filter = $('filter').value; safe(openHistory)(); };
  $('runRows').querySelector('.selected')?.scrollIntoView({block: 'nearest'});
  if (!id) return;
  do {
    const r = await request('/api/runs/' + id);
    if (seq !== spin) return;
    s.detail = r;
    $('detail').innerHTML = views.runDetail(s, r, proofReport(r));
    loadImages($('detail'));
    const job = page.runs.find(j => j.id === r.id);
    if (job && (job.state !== r.state || job.ready !== r.ready)) { Object.assign(job, r); rows(); }
    if (!r.pending) break;
    await wait(600);
  } while (seq === spin);
}

function fork(r, mode) {
  const review = mode === 'review';
  const select = r.trace.find(t => ['Select', 'VisionAggregate'].includes(short(t.type)) && t.detail?.decision);
  const isVision = short(select.type) === 'VisionAggregate';
  const tickets = select.inputs.ballots;
  const aggKey = isVision ? 'atelier.local.VisionAggregate' : 'atelier.local.Select';
  const fList = [...(review && !isVision ? s.specs['atelier.local.Judge'].fields : []),
    ...s.specs[aggKey].fields.filter(f=>!isVision||f.key!=='requireAllSeats')];
  const values = {...(tickets.profile ? {profile: tickets.profile} : {}), ...select.data};
  modal(review ? '固定原稿重评' : '调整汇总阈值（零外发重算）',
    `${fList.map(f => views.field(f, values[f.key], 'fork')).join('')}`,
    review ? '开始重评' : '重新汇总', async form => {
      const opts = {};
      for (const f of fList) {
        opts[f.key] = f.kind === 'int' ? Number(form.get(f.key))
          : f.kind === 'bool' ? form.get(f.key) === 'on' : form.get(f.key);
      }
      const child = await request('/api/fork', {id: r.id, mode, ...opts});
      s.offset = 0; s.filter = 'all'; safe(openHistory)(child.id);
    });
}

function encapsulateSelection() {
  const ids = [...board.ids];
  if (!ids.length) throw apiError('请先在画布上框选（或按住 Shift 点选）要封装为模块的节点。');
  modal('封装为自定义可复用模块',
    `<p class="small">将当前选中的 ${ids.length} 个节点封装为无源码锁定的声明式子图积木，后续可在任意工作流直接拖出复用。</p>
    <div class="cfg-pair">
      <label class="field"><span>模块 ID（英文/下划线）</span>
        <input name="moduleId" required pattern="[A-Za-z][A-Za-z0-9_-]{1,39}" maxlength="40" value="mod_${Date.now().toString(36).slice(-5)}" autofocus></label>
      <label class="field"><span>模块显示名称</span>
        <input name="name" required maxlength="64" placeholder="例如：两段接力锁脸精修"></label>
    </div>
    <label class="field"><span>模块用途说明（可选）</span>
      <textarea name="description" rows="2" maxlength="512" placeholder="输入/输出约定与适用场景"></textarea></label>`,
    '保存模块并替换画布选中区', async form => {
      if (dirty()) await save(false);
      const res = await request('/api/module/encapsulate', {
        flow: s.flow.id,
        rev: s.flow.rev,
        selectedIds: ids,
        moduleId: form.get('moduleId').trim(),
        name: form.get('name').trim(),
        description: (form.get('description') || '').trim(),
        saveFlow: false,
      });
      await models.refreshModels(s, request);
      board.choose([res.moduleNodeId]);
      commit(res.replacedGraph);
      toast(`已封装为模块「${res.module.name}」`);
    }, 'provider-edit');
}

async function restoreTrial(r) {
  guardForm();
  if (dirty()) await save(false);
  if (s.pending) throw apiError('当前任务仍在运行，请稍后再试。');
  await refreshState();
  await openFlow(r.flow, {silent: true, trial: r});
  toast('已打开原草稿');
}

async function retry(r) {
  if(r.sceneBinding) {
    const f=r.sceneBinding.snapshot;
    return room.guard(()=>go('scenes',{id:f.id,rev:f.rev,shot:f.shot,variant:f.variant,fromRun:r.id,flow:r.flow,outcome:r.sceneBinding.outcome}));
  }
  s.request = r.request; s.context = clone(r.context || {}); s.error = '';
  s.sceneBody = clone(r.sceneBody || null); s.lastResolution = null;
  await go('canvas'); board.choose(); render();
  $('request').focus();
  toast('已填入提示词，点击「运行」即可重新生成');
}

async function historicalCopy(id) {
  guardForm();
  const r = await request('/api/runs/' + id);
  const doc = await request(`/api/flows/${r.flow}/revisions/${r.rev}`);
  const title = doc.name.slice(0, 28) + ' 副本';
  modal('另存为新草稿',
    `<label class="field"><span>新工作流名称</span><input name="name" maxlength="40" required autofocus value="${esc(title)}"></label>
    <p class="small">还原当时的节点图与提示词，不影响线上版本。</p>`,
    '创建并打开', async form => {
      const name = form.get('name').trim();
      if (!name) throw apiError('请输入名称');
      if (dirty()) await save(false);
      const copy = await request('/api/new', {name, graph: doc.graph});
      await refreshState(); await openFlow(copy.id, {prior: r});
    });
}

function help(cli) {
  if (s.state.demo || s.privateShot || s.tab === 'scenes') {
    const cmd = s.state.demo ? 'Demo' : 'atelier';
    const info = s.state.demo ? '独立演示库禁止外发，无需填写密钥。' : '工作台历史只对本机作者可见。带模型的路线请先核对材料和预算，取消确认即可停止。';
    return modal(cli ? '场景命令行' : '场景工作台', `<div class="manual">
      <p>${info}</p>
      <h3>用一个镜头试画</h3>
      <p>打开「场景」，从天台或图书馆建一个项目。改动后按 <kbd>Ctrl S</kbd> 保存新修订，再选择工作流预演或试跑。</p>
      <p>用「三席受审」切换返修、兜底和全拒。打开「作品与记录」核对原图、每轮判词和复评。</p>
      <h3>在产品目录打开终端</h3>
      <pre>.\\${cmd}.cmd scene list --json</pre>
      <p>完整操作见同目录下的 CARDS.md。场景需手动保存，画布会自动保存工作流。</p>
    </div>`);
  }
  const html = cli
    ? `<p class="small">在本版程序目录打开终端。先查看当前版本和接单范围。提交新单可能触发已批准的外发。</p>
      <pre>.\\Render.cmd --capabilities --json</pre>
      <pre>.\\atelier.cmd flow list
.\\atelier.cmd flow show ${esc(s.flow.id)}</pre>
      <p class="small">本机公开接口：<code>POST ${location.origin}/v1/renders</code></p>`
    : `<div class="manual">
      <h3>快速上手</h3>
      <p>1. 离线试画请打开「场景」，选择天台或图书馆。在底栏选「镜头 · 三席受审」可练习返修、兜底和全拒。</p>
      <p>2. 想连接模型，请先在「模型」确认地址、协议和代理。可以手填模型能力。拉取目录会访问接收方，需要另行确认。</p>
      <p>3. 画布中先预演，检查目的地、上限和材料，确认后可能计费。智能直跑打开时，普通单步试跑可直接发送。导入参考图后到「素材与 Skill → 外发范围」逐版授权。</p>
      <h3>分步调试与固定输出</h3>
      <p>在 LLM 改写节点标题栏点 <b>▶</b> 只运行到该节点；满意后点 <b>📌</b> 固定本次改写，再调下游生图参数时不会重复调用文字模型。</p>
      <h3>快捷键</h3>
      <div class="key-row"><kbd>A</kbd>添加节点 <kbd>Ctrl ↵</kbd>运行 <kbd>Ctrl Z</kbd>撤销 <kbd>Ctrl S</kbd>立即保存 <kbd>F</kbd>适应视野 <kbd>Space</kbd>拖动画布 <kbd>Del</kbd>删除</div>
      ${button('guide', 'command', '查看 API 与命令行用法', 'soft full')}
    </div>`;
  modal(cli ? 'API 与命令行调用' : '快捷键与上手说明', html);
}

function fillInspector(form) {
  const n = board.node(form.dataset.key);
  if (!n) return false;
  const next = clone(s.flow.graph);
  const data = next.nodes.find(it => it.id === n.id).data;
  const invalid = [];
  models.limitNode(s, n, form);
  for (const f of s.specs[n.type].fields) {
    const input = form.elements.namedItem(f.key);
    if (!input) continue;
    if (input.validity.valid) data[f.key] = views.value(f, input);
    else {
      data[f.key] = input.beforeEdit ?? n.data[f.key];
      invalid.push(`${f.label}输入无效`);
    }
  }
  const notice = $('fieldNotice');
  if (notice) { notice.hidden = !invalid.length; notice.textContent = invalid.join('；'); }
  commit(next, {keep: true, group: form.dataset.key + ':' + document.activeElement?.name});
  if ($('modelInspector')) {
    $('modelInspector').innerHTML = models.inspector(s, board.node(n.id));
    loadImages($('modelInspector'));
  }
  if ($('allowedRefs')) {
    $('allowedRefs').innerHTML = views.referencePanel(s, board.node(n.id));
    loadImages($('allowedRefs'));
  }
  return !invalid.length;
}

function hookForms() {
  const syncPromptText = val => {
    s.request = val; s.error = '';
    syncStale(); prompt();
    if (document.activeElement !== $('request')) $('request').value = val;
    for (const ta of document.querySelectorAll('[data-inline-request]')) {
      if (document.activeElement !== ta) ta.value = val;
    }
    for (const c of document.querySelectorAll('[data-count]')) c.textContent = [...val].length;
  };

  $('request').addEventListener('input', () => syncPromptText($('request').value));

  // Inline edits right inside canvas node cards
  $('nodes').addEventListener('input', e => {
    if (e.target.matches('[data-inline-request]')) syncPromptText(e.target.value);
  });
  $('nodes').addEventListener('change', safe(e => {
    const sel = e.target.closest('select[data-node-field]');
    if (!sel) return;
    const nodeId = sel.dataset.nodeId, key = sel.dataset.nodeField, val = sel.value;
    const n = board.node(nodeId);
    if (!n) return;
    if (key === 'model' && !val && !models.enabledModels(s.reg, short(n.type) === 'LLM' ? 'text' : 'image').length) {
      return act('manage', {dataset: {kind: 'providers'}});
    }
    const g = clone(s.flow.graph);
    const target = g.nodes.find(x => x.id === nodeId);
    const patch = {[key]: val};
    if (key === 'model') patch.preset = '';
    if (key === 'aspect_ratio' && (val === 'upstream' || n.data.aspect_ratio === 'upstream')) {
      const lost = contract.displaced(s, n, patch);
      contract.trimEdges(g, lost);
    }
    Object.assign(target.data, patch);
    commit(g);
  }));

  $('inspector').addEventListener('focusin', e => {
    const f = e.target;
    if (!f.dataset.field || !f.form) return;
    s.editGroup = '';
    f.beforeEdit = board.node(f.form.dataset.key)?.data[f.name];
  });

  $('inspector').addEventListener('change', safe(async e => {
    if (e.target.matches('#pickArt[data-auto-add="1"]') && e.target.value) {
      const n = board.single;
      if (!n) return;
      const art = (n.data.selection || '').split(',').map(x => x.trim()).filter(Boolean);
      art.push(e.target.value);
      e.target.value = '';
      const next = (await edited({op: 'set', id: n.id, data: {selection: art.join(',')}})).graph;
      commit(next);
      return;
    }
    if (e.target.dataset.field === 'model' && e.target.form) {
      // Clear legacy preset when picking a model directly
      const presetInput = e.target.form.elements.namedItem('preset');
      if (presetInput) presetInput.value = '';
      fillInspector(e.target.form);
      inspect();
    }
  }));

  $('inspector').addEventListener('input', safe(e => {
    if (!e.target.dataset.field || !e.target.form) return;
    if (contract.select({s, board, modal, commit, edited}, e.target)) return;
    fillInspector(e.target.form);
  }));

  $('inspector').addEventListener('submit', e => e.preventDefault());

  $('modal').addEventListener('submit', safe(async e => {
    e.preventDefault();
    if (!submitModal || s.busy) return;
    const callback = submitModal, form = e.target;
    const data = new FormData(form);
    const submit = form.querySelector('button[type="submit"]');
    const old = submit.innerHTML;
    submit.innerHTML = icon('spin', 15) + '处理中…'; submit.disabled = true;
    form.querySelector('.modal-error').hidden = true;
    try {
      await exclusive(() => callback(data));
      if (submitModal === callback) $('modal').close();
    } finally {
      if (submit.isConnected) { submit.innerHTML = old; submit.disabled = false; }
    }
  }));
  $('modal').addEventListener('cancel', e => { if (s.busy) e.preventDefault(); });
  $('modal').addEventListener('click', e => { if (e.target === $('modal') && !s.busy) $('modal').close(); });
  $('modal').addEventListener('close', () => {
    if (!$('modal').open) {
      submitModal = null; cancelModal = null;
      const key = $('modal').querySelector('input[type=password]');
      if (key) key.value = '';
      if ($('modal').className.startsWith('provider-')) render();
      $('modal').replaceChildren();
    }
  });
  document.addEventListener('pointerdown', e => {
    if (!$('popover').hidden && !$('popover').contains(e.target) && !e.target.closest('[data-act="palette"],[data-act=flows]')) closeMenu();
  });
  window.addEventListener('beforeunload', e => {
    if (dirty() || room?.dirty) { e.preventDefault(); e.returnValue = ''; }
  });
}

function act(name, el) {
  if (name === 'dismiss') { $('modal').close(); return; }
  if (name === 'cancel-modal') {
    if (cancelModal) { const fn = cancelModal; cancelModal = null; return safe(fn)(); }
    $('modal').close(); return;
  }
  if (s.busy || !s.flow) return;
  const {id, job, sha, kind, port, key} = el?.dataset || {};
  if (!['palette', 'flows', 'add-node'].includes(name)) closeMenu();
  if (name.startsWith('proof-')) return proofAction({s,room,request,modal,go,openHistory,loadImages},name,el,s.detail);
  if (name.startsWith('patch-')) return exclusive(()=>new PatchDesk({s,request,modal,toast,exclusive,safe},s.detail).open(name));

  if (name === 'model-step') return preview(null, {stopAt: id});
  if (name === 'toggle-ctx') {
    const hidden = $('p-contextKeys');
    if (!hidden || !hidden.form) return;
    const cur = new Set(String(hidden.value).split(',').map(x => x.trim()).filter(Boolean));
    if (cur.has(key)) cur.delete(key); else cur.add(key);
    hidden.value = [...cur].join(',');
    el.classList.toggle('on', cur.has(key));
    return fillInspector(hidden.form);
  }
  if (name?.startsWith('contract-')) return exclusive(() => contract.handle({s, board, commit, edited, modal}, name, el));
  if (name && /^(?:semantic-|blind-|exp-)/.test(name)) {
    const ui = {s, request, modal, toast, render, loadImages};
    return exclusive(() => semantic.handle(ui, name, el));
  }
  if (name && /^(?:manage|model-|material-|skill-|node-pin|node-unpin|art-)/.test(name)) {
    const ui = {s, request, modal, toast, board, inspect, render, edited, commit, safe, exclusive, openHistory: safe(openHistory), dirty, go};
    return exclusive(() => models.handle(ui, name, el));
  }
  switch (name) {
    case 'flows': return menu?.kind === 'flows' ? closeMenu() : flows();
    case 'new': case 'duplicate': case 'rename': return newFlow(name);
    case 'file': guardForm(); return fileMenu();
    case 'save-file': return saveFile();
    case 'switch': return switchFlow(id);
    case 'shelf': return shelf(id);
    case 'reload': return reload();
    case 'save': return exclusive(() => save(true));
    case 'undo': return navigateUndo(true);
    case 'redo': return navigateUndo(false);
    case 'palette': return menu?.kind === 'palette' ? closeMenu() : palette(72, Math.min(130, window.innerHeight * .18));
    case 'close-menu': return closeMenu();
    case 'add-node': return exclusive(() => addNode(kind, {port}));
    case 'add-request': return exclusive(() => addNode('Request'));
    case 'pointer': return board.setMode('cursor');
    case 'pan': return board.setMode('hand');
    case 'lasso': return board.setMode('box');
    case 'layout': return layout();
    case 'zoomOut': return board.zoom(board.scale / 1.2);
    case 'zoomIn': return board.zoom(board.scale * 1.2);
    case 'fit': return board.fit();
    case 'actual': return board.zoom(1);
    case 'focus-card': return board.focusNode(board.single?.id);
    case 'clear': board.cancelConnection(); board.choose(); return;
    case 'inspect': board.choose([id], true); return;
    case 'disconnect': return exclusive(() => change({op: 'disconnect', id}));
    case 'replace': return replace();
    case 'encapsulate': return encapsulateSelection();
    case 'insert': return insert();
    case 'bypass': return exclusive(async () => {
      await change({op: 'replace', ids: [...board.ids], type: 'bypass'});
      board.choose(); toast('已旁路节点');
    });
    case 'remove': return exclusive(remove);
    case 'copy-node': {
      const n = board.single, p = n.ui_properties.position;
      return exclusive(() => addNode(short(n.type), {}, {at: {x: p.x + 120, y: p.y + 230}}, n.data));
    }
    case 'focus-input': if(s.privateShot)return preview(); board.choose(); $('request').focus(); return;
    case 'context': return sceneGraph()
      ? exclusive(() => semantic.openSceneEditor({s, request, modal, toast, render, loadImages}))
      : contextBox();
    case 'write': return modal('编辑长提示词',
      `<label class="field"><span>画面描述</span>
        <textarea autofocus rows="10" name="request" spellcheck="false" required>${esc(s.request)}</textarea></label>`,
      '确定', form => { checkText(form.get('request')); s.request = form.get('request'); s.error = ''; render(); }, 'outbound');
    case 'clear-context': s.context = {}; s.sceneBody = null; s.lastResolution = null; $('modal').close(); render(); return;
    case 'last-error': return modal('运行失败诊断', cherryError(s.lastErr || {message: s.error}));
    case 'try': return preview();
    case 'publish': case 'plan': return exclusive(() => plan(name === 'publish'));
    case 'probe': return exclusive(() => plan(el.dataset.publish === 'yes', job));
    case 'activate': return activate(id);
    case 'history-open': if (s.tab !== 'history') { s.offset = 0; s.filter = 'all'; } return openHistory(job);
    case 'update-history': s.offset = 0; return openHistory();
    case 'prev-page': s.offset = Math.max(0, s.offset - 40); return openHistory();
    case 'next-page': s.offset += 40; return openHistory();
    case 'restore-trial': return exclusive(() => restoreTrial(s.detail));
    case 'retry': return retry(s.detail);
    case 'branch-copy': return exclusive(() => historicalCopy(job));
    case 'review': case 'aggregate': return fork(s.detail, name);
    case 'view': return viewImage(job, sha);
    case 'download': return download(job, sha);
    case 'help': case 'guide': return help(name === 'guide');
  }
}

function listeners() {
  hookForms();
  document.addEventListener('click', safe(async e => {
    const target = e.target.closest('button');
    if (!target || target.disabled) return;
    const {tab, act: action, key, color} = target.dataset;
    if (action === 'download' && e.detail > 1) return;
    if (tab && !s.busy) {
      if (tab === 'history') { s.offset = 0; s.filter = 'all'; }
      return go(tab);
    }
    if (color && !s.busy) {
      const g = clone(s.flow.graph);
      g.nodes.find(n => n.id === key).data.color = color;
      commit(g);
      return;
    }
    if (action) return act(action, target);
  }));

  let drag;
  document.addEventListener('pointerdown', e => {
    const option = e.target.closest('.palette-item');
    if (!option || e.button !== 0) return;
    drag = {x: e.clientX, y: e.clientY, option};
  });
  document.addEventListener('pointermove', e => {
    if (!drag) return;
    if (!drag.copy && Math.hypot(e.clientX - drag.x, e.clientY - drag.y) > 6) {
      drag.copy = drag.option.cloneNode(true);
      drag.copy.classList.add('drag-copy');
      document.body.append(drag.copy);
    }
    if (drag.copy) Object.assign(drag.copy.style, {left: e.clientX + 'px', top: e.clientY + 'px'});
  });
  document.addEventListener('pointerup', safe(async e => {
    const item = drag; drag = null;
    if (!item?.copy) return;
    item.copy.remove();
    if (e.target.closest('#surface')) {
      const location = {...menu, at: board.toWorld(board.local(e))};
      closeMenu();
      await exclusive(() => addNode(item.option.dataset.kind, item.option.dataset, location));
    }
  }));
  document.addEventListener('pointercancel', () => { drag?.copy?.remove(); drag = null; });

  document.addEventListener('keydown', safe(async e => {
    if (!s.flow || s.busy || $('modal').open) return;
    const key = e.key.toLowerCase(), cmd = e.ctrlKey || e.metaKey;
    if(s.tab==='scenes')return room.shortcut(e);
    if (key === 'escape') {
      e.preventDefault();
      if (menu) { closeMenu(); return; }
      board.resetDrag(); board.setMode('cursor'); return act('clear');
    }
    if (board.tool || drag) {
      if (cmd && ['s', 'enter', 'z', 'y'].includes(key)) e.preventDefault();
      return;
    }
    if (cmd && key === 's') { e.preventDefault(); return act('save'); }
    if (cmd && key === 'enter' && s.tab === 'canvas') { e.preventDefault(); return act('try'); }
    if (e.target.matches('input,textarea,select,[contenteditable]')) {
      if (e.target.id === 'find' && key === 'enter') $('options').querySelector('button')?.click();
      return;
    }
    if (s.tab !== 'canvas') return;
    if (cmd && (key === 'z' || key === 'y')) {
      e.preventDefault(); return act(e.shiftKey || key === 'y' ? 'redo' : 'undo');
    }
    if (e.altKey || cmd) return;
    if (key === ' ' && !e.target.closest('button')) { e.preventDefault(); board.space = true; return; }
    if (key === 'enter' && e.target.dataset.node) { board.choose([e.target.dataset.node], true); return; }
    const action = {a: 'palette', v: 'pointer', f: 'fit', delete: 'remove', backspace: 'remove', '?': 'help'}[key];
    if (action && !e.repeat) { e.preventDefault(); return act(action); }
  }));
  document.addEventListener('keyup', e => { if (e.key === ' ') board.space = false; });

  let reloading = false;
  async function sync() {
    if (document.hidden || reloading || s.busy || s.pending || !s.flow || $('modal').open || board.tool) return;
    reloading = true;
    try {
      await refreshState();
      if (s.tab === 'versions') $('versions').innerHTML = views.versions(s);
      if (s.tab === 'scenes') await room.checkLatest();
      if (s.tab === 'canvas' && s.run?.id && !board.tool) await refreshOriginal(s.run.id);
      if (s.tab === 'history' && s.detail?.id && !s.detail.pending) await refreshOriginal(s.detail.id);
    } catch (error) {
      serviceNotice(error.message || '工作区暂不可用');
    } finally { reloading = false; }
  }
  window.addEventListener('focus', sync);
  document.addEventListener('visibilitychange', sync);
  setInterval(sync, 8000);
}

async function boot() {
  document.querySelectorAll('[data-icon]').forEach(i => { i.outerHTML = icon(i.dataset.icon, 16); });
  originalPeer = await localPeer().catch(() => null);
  await refreshState();
  board = new Board(s, {
    commit, inspect, palette, toast, loadImages, closeMenu, dropImages,
    link: op => safe(() => exclusive(async () => {
      await change(op);
      if ($('toast').classList.contains('bad')) $('toast').hidden = true;
    }))(),
  });
  const last = recalled('current');
  room=new SceneRoom({s, safe, equal, toast, request, loadImages, openHistory, openFlow, go, modal,
    remember, recalled, dirty, save, refreshState});
  const id = s.state.flows.find(f => f.id === last && !f.archived)?.id || 'sample';
  $('studio').hidden = false;
  await openFlow(id, {silent: true});
  $('splash').hidden = true;
  listeners();
  if(s.state.demo)await go('scenes');
  requestAnimationFrame(() => board.fit());
}

boot().catch(error => {
  $('studio').hidden = true; $('splash').hidden = false;
  $('splashText').textContent = error.message || '无法连接到画室服务，请双击 Start-Atelier.cmd 重试。';
});
