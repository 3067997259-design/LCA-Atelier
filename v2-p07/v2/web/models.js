// Streamlined 3-tab Provider Hub: auto-proxy, live model discovery, direct binding, safety valve.
import {icon, esc, byId as $, short, stamp, hex, sizeOf, cherryError} from './icons.js';
import * as contract from './contract.js';

const btn = (act, label, cls = 'soft', attrs = '', glyph = '') =>
  `<button type="button" data-act="${act}" class="${cls}" ${attrs}>${glyph ? icon(glyph, 15) : ''}${esc(label)}</button>`;
const opt = (v, label, sel) => `<option value="${esc(v)}" ${v === sel ? 'selected' : ''}>${esc(label)}</option>`;
const ref = (rows, id) => (rows || []).find(o => o.id === id);
const fields = (key, label, html) => `<label class="field"><span>${esc(label)}</span>${html}</label>`;
const input = (name, label, value = '', attrs = '') =>
  fields(name, label, `<input name="${name}" value="${esc(value)}" autocomplete="off" ${attrs}>`);
const choice = (name, label, values, current, attrs = '') =>
  fields(name, label, `<select name="${name}" ${attrs}>${values.map(([k, v]) => opt(k, v, current)).join('')}</select>`);
const toggle = (name, label, yes = false, required = false) =>
  `<label class="opt-in"><input name="${name}" type="checkbox" ${yes ? 'checked' : ''} ${required ? 'required' : ''}><span>${esc(label)}</span></label>`;

const google = 'gemini-v1beta/1', openai = 'openai-v1-inline/1';
const protocols = {[google]: 'Google Gemini 原生', [openai]: 'OpenAI 兼容'};
const protocolName = c => protocols[c?.protocol] || '未知协议';
const verbs = {image: '生图 / 编辑', edit: '参考图编辑', text: '文字模型'};
const roles = {
  actor: '人物', body: '全身姿态', face: '面部特写', expression: '表情神态', detail: '配饰细节',
  wide: '场景全景', close: '局部近景', medium: '中景', lighting: '光影氛围', object: '道具', style: '画风',
};
const sizes = {'': '默认', auto: '自动', '1024x1024': '1024×1024', '1536x1024': '1536×1024', '1024x1536': '1024×1536'};
const quality = {'': '默认', auto: '自动', low: '低', medium: '中', high: '高'};
const statuses = {
  reserved: '排队中', sending: '请求中', confirmed: '已完成', unknown: '待核对',
  acknowledged: '已核销', rejected: '被拒绝', released: '未发送', expired: '已过期', revoked: '已撤销',
};
const params = {
  size: {label: '尺寸', list: 'sizes', values: sizes},
  quality: {label: '质量', list: 'qualities', values: quality},
  aspect_ratio: {label: '画幅比例', list: 'aspect_ratios', values: {'': '默认'}},
  image_size: {label: '分辨率', list: 'image_sizes', values: {'': '默认'}},
};
const axes = protocol => protocol === google ? ['aspect_ratio', 'image_size'] : ['size', 'quality'];
const axisList = (m, k) => m?.[params[k].list] || [''];
const axisLabel = (k, v) => v === 'upstream' ? '由上游控制' : v === 'omit' ? '不发送' : (params[k].values[v] ?? (v || '默认'));
const used = (data, preset, key) => data?.[key] === 'omit' ? '' : data?.[key] || preset?.[key] || '';

export const outputGrant = () => ({acceptCost: 'count', acceptOutput: 'variable'});

export function paramLine(protocol, preset, data = null) {
  return axes(protocol).map(k => axisLabel(k, used(data, preset, k))).filter(v => v && v !== '默认').join(' · ') || '默认参数';
}

export function bindNode(reg, data) {
  if (!reg) return {p: null, m: null, c: null, ok: false};
  const p = data?.preset ? ref(reg.presets, data.preset) : null;
  const m = data?.model ? ref(reg.models, data.model) : (p ? ref(reg.models, p.model) : null);
  const c = m ? ref(reg.connections, m.connection) : null;
  const ok = !!(m?.enabled && c?.enabled && c?.configured && (!p || p.enabled) && m.protocol === c.protocol);
  return {p, m, c, ok};
}

export function enabledModels(reg, kind) {
  if (!reg) return [];
  return reg.models.filter(m => {
    const c = ref(reg.connections, m.connection);
    if (!m.enabled || !c?.enabled || !c?.configured) return false;
    return kind === 'text' ? m.capability === 'text' : m.capability !== 'text';
  });
}

function proxyText(c, sysProxy) {
  const mode = c.proxyMode || (c.proxyPort ? 'manual' : 'direct');
  if (mode === 'direct') return '直连';
  if (mode === 'manual') return `显式代理 ${c.proxyHost || '127.0.0.1'}:${c.proxyPort}`;
  return sysProxy?.detected ? `系统代理 ${sysProxy.label}` : '跟随系统（直连）';
}

function token(mat) { return `${mat.id}@${mat.version}:${mat.purpose}`; }

export function referenceUrl(mat){
  const rev=mat.binding_rev??mat.rev, id=mat.binding_id||mat.id, cropped=mat.croppedImage||mat.image;
  if(mat.cropBox&&id&&rev&&cropped?.sha256)
    return `/api/binding-crop/${id}/${rev}/${cropped.sha256}`;
  return `/api/materials/${mat.material_id||mat.id}/${mat.material_version||mat.version}`;
}

function previewRef(mat, i = '') {
  const cropped=!!mat.cropBox;
  return `<div class="material-ref">
    <img alt="${esc(mat.label)}" data-src="${esc(referenceUrl(mat))}">
    <div><b>${i !== '' ? (i + 1) + '. ' : ''}${esc(mat.label)} v${mat.material_version||mat.version}</b>
    <small>${roles[mat.purpose] || mat.purpose} · ${cropped?'裁片 r'+mat.binding_rev+' · ':''}${sizeOf(mat.image)}
    <span title="${esc(mat.image.sha256)}"> · ${hex(mat.image.sha256)}</span></small></div></div>`;
}

export async function refreshModels(s, request) {
  s.reg = await request('/api/providers');
}

// ---------- 3-Tab Provider Hub ----------

function providersTab(reg) {
  const proxy = reg.proxy || {};
  const banner = `<div class="proxy-banner">
    <div class="inline">${icon('globe', 15)}<span>网络代理：<strong>${esc(proxy.label || '未检测到系统代理')}</strong></span></div>
    ${btn('manage', '刷新检测', 'plain mini', 'data-kind="providers"', 'refresh')}</div>`;
  const cards = reg.connections.map(c => {
    const ms = reg.models.filter(m => m.connection === c.id);
    const active = ms.filter(m => m.enabled);
    const jPerm = (reg.judge_permissions || []).find(p => p.connection === c.id);
    const judgeOk = jPerm?.enabled && jPerm.connectionRev === c.rev && jPerm.allowCandidates;
    const scopes = (reg.world_permissions || []).filter(p => p.connection === c.id && p.enabled && p.connectionRev === c.rev);
    return `<article class="cfg-item">
      <div class="inline" style="flex-wrap:wrap"><strong>${esc(c.name)}</strong>
        <span class="tag ${c.enabled && c.configured ? 'green' : 'warn'}">${icon(c.enabled && c.configured ? 'check' : 'warn', 11)}${c.enabled && c.configured ? '可用' : '需配置'}</span>
        ${c.localEndpoint ? '<span class="tag cyan">本机端点 127.0.0.1</span>' : ''}
        ${scopes.length ? `<span class="tag cyan">常驻授权 ${scopes.length} 项</span>` : ''}
        ${judgeOk ? `<span class="tag cyan">评审 · ${jPerm.allowReferences?'候选和对照':'仅候选'}</span>` : ''}</div>
      <code>${esc(c.base)}</code>
      <small>${protocolName(c)} · ${esc(proxyText(c, proxy))}</small>
      <div class="model-chips">${active.length ? active.map(m =>
        `<span class="model-chip"><code>${esc(m.modelId)}</code>
          <small>${m.capability === 'text' ? '文字' : '生图'}</small>
          <button type="button" class="ib" style="width:18px;height:18px" data-act="model-caps" data-id="${m.id}" title="${m.capability === 'text' ? '调整模型用途与备注' : '调整画幅、分辨率与参考图上限'}">${icon('tune', 12)}</button></span>`
      ).join('') : '<small>尚未勾选可用模型，点击下方「拉取模型」一键导入。</small>'}</div>
      <footer style="flex-wrap:wrap">
        ${btn('model-sync-open', '拉取模型', 'soft mini', `data-id="${c.id}"`, 'refresh')}
        ${btn('model-edit-conn', '编辑', 'plain mini', `data-id="${c.id}"`, 'pen')}
        ${btn('model-add-manual', '手填模型', 'plain mini', `data-id="${c.id}"`, 'add')}
        ${btn('model-world-perm','常驻授权…','plain mini',`data-id="${c.id}"`)}
        ${btn('model-judge-perm','评审许可…','plain mini',`data-id="${c.id}"`)}
        ${btn('model-toggle', c.enabled ? '停用' : '启用', c.enabled ? 'plain mini danger-text' : 'plain mini', `data-kind="connection" data-id="${c.id}"`)}
      </footer></article>`;
  }).join('');

  const presetsHtml = reg.presets.length ? `<details class="cfg-meta" style="margin-top:16px">
    <summary>已保存的参数预设（${reg.presets.length}，可选）</summary>
    <div class="cfg-list">${reg.presets.map(p => {
      const m = ref(reg.models, p.model), c = ref(reg.connections, m?.connection);
      return `<article class="cfg-item">
        <div class="inline"><strong>${esc(p.name)}</strong><span class="tag">${esc(m?.modelId || '')}</span></div>
        <small>${esc(c?.name || '')} · ${esc(paramLine(c?.protocol, p))}</small>
        <footer>${btn('model-toggle', p.enabled ? '停用' : '启用', 'plain mini', `data-kind="preset" data-id="${p.id}"`)}</footer></article>`;
    }).join('')}</div></details>` : '';

  return `<div class="inline provider-title"><h3>服务商与模型</h3>
    <div class="inline">${btn('model-new-conn', '添加服务商', 'accent', '', 'add')}</div></div>
    ${banner}
    ${cards ? `<div class="cfg-list">${cards}</div>` : `<div class="model-empty">${icon('spark', 28)}
      <strong>还没有配置模型服务商</strong>
      <small>核对地址、协议和代理后，可主动读取目录，或只在本机手填模型。</small>
      ${btn('model-new-conn', '添加服务商', 'accent', '', 'add')}</div>`}
    ${presetsHtml}`;
}

function libraryTab(reg) {
  const mats = reg.materials.map(r => `<article class="cfg-item">${previewRef(r)}
    <footer>${btn('material-scope', '外发范围', 'soft mini', `data-id="${r.id}" data-version="${r.version}"`, 'shield')}
      ${btn('material-new-ver', '上传新版', 'plain mini', `data-id="${r.id}"`, 'upload')}</footer></article>`).join('');
  const skills = (reg.skills || []).map(r => `<article class="cfg-item">
    <div class="inline"><strong>${esc(r.name)}</strong><span class="tag ${r.enabled ? 'green' : ''}">${r.enabled ? '启用' : '停用'}</span></div>
    <p class="small" style="white-space:pre-wrap;max-height:76px;overflow:auto">${esc(r.content)}</p>
    <footer>${btn('skill-edit', '编辑', 'plain mini', `data-id="${r.id}"`, 'pen')}
      ${btn('model-skill-history', '历史', 'plain mini', `data-id="${r.id}"`, 'history')}
      ${btn('model-toggle', r.enabled ? '停用' : '启用', 'plain mini', `data-kind="skill" data-id="${r.id}"`)}</footer></article>`).join('');
  return `<div class="inline provider-title"><h3>参考图素材</h3>${btn('material-add', '上传参考图', 'soft', '', 'upload')}</div>
    <p class="small">导入仅存本机。直接用图须逐版核对外发范围。已采用的语义素材另有常驻授权，逐图禁止优先。</p>
    ${mats ? `<div class="cfg-list">${mats}</div>` : '<p class="small">可直接把图片拖到画布上，或在此上传管理版本。</p>'}
    <div class="inline provider-title" style="margin-top:20px"><h3>绘图 Skill（可复用写作提示）</h3>${btn('skill-edit', '新建 Skill', 'soft', '', 'add')}</div>
    ${skills ? `<div class="cfg-list">${skills}</div>` : '<p class="small">把常用的画风、镜头或光影要求存成纯文本，在节点按需选用。</p>'}`;
}

function valveTab(reg, history) {
  const prefs = reg.preferences || {confirmMode: 'always', safetyValve: {dailyLimit: 50, maxParallel: 2, paused: false}};
  const sv = prefs.safetyValve;
  const u = reg.usage || {};
  return `<div class="inline provider-title"><h3>运行偏好与安全阀</h3></div>
    <div id="prefsForm" class="valve-card">
      <div><strong>画布运行确认方式</strong>
        <label class="opt-in"><input type="radio" name="confirmMode" value="smart" ${prefs.confirmMode === 'smart' ? 'checked' : ''}>
          <span>智能直跑 · 普通单次模型试跑点击即发，可能计费。含参考图、多步与受审路线仍需确认</span></label>
        <label class="opt-in"><input type="radio" name="confirmMode" value="always" ${prefs.confirmMode === 'always' ? 'checked' : ''}>
          <span>每次确认（默认）· 发送模型试跑前先核对预演</span></label>
      </div>
      <hr>
      <strong>外部调用安全阀</strong>
      <p class="small">每日次数按 UTC 日期统计公开订单。单次限制也适用于手动试跑。暂停将阻止新试跑、公开外发和后续目录读取。已受理的订单请另点「停止后续」。</p>
      <div class="cfg-pair">
        ${input('dailyLimit', '每日公开外发上限（次）', sv.dailyLimit, 'type="number" min="1" max="5000" required')}
        ${input('maxParallel', '最大并发单数', sv.maxParallel, 'type="number" min="1" max="4" required')}
      </div>
      <div class="cfg-pair">
        ${input('maxRunImages', '单次运行最大生图数', sv.maxRunImages ?? 6, 'type="number" min="1" max="16" required')}
        ${input('maxRunActions', '单次运行最大调用次数', sv.maxRunActions ?? 16, 'type="number" min="1" max="48" required')}
      </div>
      ${input('maxModelNodes', '单图允许最多模型节点数', sv.maxModelNodes ?? 12, 'type="number" min="1" max="24" required')}
      ${toggle('paused', '紧急暂停所有外部 API 新订单', !!sv.paused)}
      <div class="inline"><small>今日外部已用 ${reg.todayApiCount || 0} / ${sv.dailyLimit} 次</small>
        <button type="button" id="savePrefsBtn" class="soft push">${icon('check', 14)}保存设置</button></div>
    </div>
    <div class="meter provider-usage">
      <span>已完成 <b>${u.confirmed || 0}</b></span>
      <span>进行中 <b>${u.reserved || 0}</b></span>
      <span>待核对 <b>${u.unknown || 0}</b></span>
    </div>
    <div class="section-title">最近模型调用</div>
    ${(history.actions || []).slice(0, 20).map(a => `<button type="button" class="quota-row jump" data-act="model-run" data-job="${a.run}">
      <div><strong>${esc(a.spec.model)}</strong><small>${stamp(a.created)} · ${esc(a.node)}</small></div>
      <span class="tag">${statuses[a.state] || a.state}</span></button>`).join('') || '<p class="small">尚无调用记录。</p>'}`;
}

export async function manage(ui, tabName = 'providers') {
  const {s, request, modal, toast} = ui;
  if(s.state?.demo)throw Error('演示库全程离线。模型和外发许可仅在日用库配置。');
  await refreshModels(s, request);
  const reg = s.reg;
  const content = tabName === 'valve' ? valveTab(reg, await request('/api/actions'))
    : tabName === 'library' ? libraryTab(reg) : providersTab(reg);
  const items = [
    ['providers', '服务商与模型', 'spark'],
    ['library', '素材与 Skill', 'library'],
    ['valve', '用量与安全阀', 'shield'],
  ];
  modal('模型与设置', `<div class="models-grid"><aside>
    ${items.map(([id, label, g]) => btn('manage', label, 'cfg-tab ' + (id === tabName ? 'on' : ''), `data-kind="${id}"`, g)).join('')}
    <div class="aside-meta">Atelier 3.3<br>${reg.test ? '隔离测试环境' : '本机运行'}</div></aside>
    <div class="cfg-panel">${content}</div></div>`, '', null, 'provider-manager');
  const saveBtn = $('savePrefsBtn');
  if (saveBtn) {
    saveBtn.onclick = ui.safe(() => ui.exclusive(async () => {
      const box = $('prefsForm');
      for(const field of box.querySelectorAll('input'))if(!field.reportValidity())return;
      const confirmMode = box.querySelector('input[name="confirmMode"]:checked')?.value || 'always';
      const dailyLimit = Number(box.querySelector('input[name="dailyLimit"]').value);
      const maxParallel = Number(box.querySelector('input[name="maxParallel"]').value);
      const maxRunImages = Number(box.querySelector('input[name="maxRunImages"]').value);
      const maxRunActions = Number(box.querySelector('input[name="maxRunActions"]').value);
      const maxModelNodes = Number(box.querySelector('input[name="maxModelNodes"]').value);
      const paused = !!box.querySelector('input[name="paused"]').checked;
      saveBtn.disabled = true;
      try {
        await request('/api/preferences', {
          expected: reg.preferences, confirmMode,
          safetyValve: {dailyLimit, maxParallel, maxRunImages, maxRunActions, maxModelNodes, paused},
        });
        toast('设置已保存');
        if (saveBtn.isConnected && $('modal').open) await manage(ui, 'valve');
        else await refreshModels(s, request);
      } finally { saveBtn.disabled = false; }
    }));
  }
}

// ---------- One-Screen Add / Edit Provider + Live Model Fetch ----------

function providerEditor(ui, existingId = null) {
  const {s, request, modal, toast} = ui;
  const reg = s.reg;
  const old = existingId ? ref(reg.connections, existingId) : null;
  const proto = old?.protocol || google;
  const defaultBase = reg.test ? '' : (old?.base || reg.definitions[proto].base);
  const proxyMode = old?.proxyMode || (old?.proxyPort ? 'manual' : 'direct');
  const sysProxy = reg.proxy || {};

  let fetchedModels = [];
  const existingModelIds = new Set(old ? reg.models.filter(m => m.connection === old.id && m.enabled).map(m => m.modelId) : []);

  const quickBar = old ? '' : `<div class="inline" style="margin-bottom:10px">
    <button type="button" class="soft mini" data-quick="google">Google Gemini 原生</button>
    <button type="button" class="soft mini" data-quick="openai">OpenAI 官方</button>
    <button type="button" class="soft mini" data-quick="custom">自定义兼容中转</button>
  </div>`;

  const body = `${quickBar}
    <div class="cfg-pair">
      ${input('name', '服务商名称', old?.name || 'Google Gemini', 'required maxlength="64" autofocus')}
      ${choice('protocol', '接口协议', Object.entries(protocols), proto, 'required')}
    </div>
    ${input('base', 'Base URL', defaultBase, 'required placeholder="https://... 或本机 http://127.0.0.1:8188/v1" maxlength="1024" spellcheck="false"')}
    ${toggle('localEndpoint', '本机推理端点（127.0.0.1，用于 ComfyUI / NovelAI 桥 / Ollama，免填密钥且自动绕过外部代理）', !!old?.localEndpoint)}
    ${fields('vaultKey', old?.configured ? 'API Key（留空保持原密钥）' : 'API Key（本机端点可留空）',
      `<input autocomplete="new-password" type="password" name="vaultKey" maxlength="4096" spellcheck="false"
        placeholder="${old?.configured ? '已加密保存，输入新值可替换' : '粘贴你的 API Key'}">`)}
    <small class="cfg-sub">API Key 仅在本机加密保存。</small>
    <div class="cfg-pair" style="margin-top:8px">
      ${choice('proxyMode', '网络代理（默认直连，不自动继承）', [
        ['direct', '直连（默认）'],
        ['manual', '显式本机代理'],
      ], proxyMode === 'auto' ? 'direct' : proxyMode)}
      ${input('timeout', '超时（秒）', old?.timeout ?? 180, 'type="number" min="5" max="600" required')}
    </div>
    <div class="inline" style="margin:6px 0">
      <button type="button" class="soft mini" id="fillSysProxyBtn">${icon('globe', 14)}一键读取系统代理</button>
      <small id="sysProxyHint">${sysProxy.detected ? `检测到系统代理 ${esc(sysProxy.label)}` : '当前未检测到系统代理'}</small>
    </div>
    <div id="manualProxyBox" class="cfg-pair" ${proxyMode === 'manual' ? '' : 'hidden'}>
      ${input('proxyHost', '代理地址', old?.proxyHost || '127.0.0.1', 'maxlength="120"')}
      ${input('proxyPort', '代理端口', old?.proxyPort || '', 'type="number" min="1" max="65535" placeholder="输入本地代理端口"')}
    </div>
    <div class="model-picker-box">
      <div class="model-picker-head">
        <strong>可用模型</strong>
        <div class="inline">
          <button type="button" class="soft mini" id="probeModelsBtn">${icon('refresh', 14)}拉取可用模型</button>
        </div>
      </div>
      <div id="pickedModelsArea" style="padding:10px 12px">
        <small>点击「拉取可用模型」会向上方地址发送本连接的密钥并读取目录，最多两页。能力为推测，未验证。也可直接保存后手填。</small>
      </div>
    </div>`;

  const back = btn('manage', '返回', 'plain mini', 'data-kind="providers"', 'back');
  modal(old ? '编辑服务商' : '添加服务商', body, old ? '保存修改' : '保存并启用所选模型', async form => {
    const mode = form.get('proxyMode');
    const payload = {
      kind: 'connection',
      id: old?.id,
      rev: old?.rev ?? 0,
      name: form.get('name').trim(),
      protocol: form.get('protocol'),
      base: form.get('base').trim(),
      localEndpoint: form.get('localEndpoint') === 'on',
      proxyMode: mode,
      proxyHost: mode === 'manual' ? (form.get('proxyHost') || '127.0.0.1').trim() : '127.0.0.1',
      proxyPort: mode === 'manual' ? Number(form.get('proxyPort') || 0) : 0,
      timeout: Number(form.get('timeout') || 180),
      enabled: true,
    };
    const keyEl = $('modalForm').elements.namedItem('vaultKey');
    if (keyEl.value.trim()) payload.key = keyEl.value.trim();
    keyEl.value = '';
    const saved = await request('/api/provider/change', payload);
    // Batch sync any checked models from the picker
    const checked = [...$('modalForm').querySelectorAll('input[name="pickModel"]:checked')].map(el => el.value);
    if (checked.length) {
      const selected = checked.map(mid => {
        const found = fetchedModels.find(x => x.modelId === mid);
        return found ? {modelId: mid, name: found.inferred?.name || found.displayName || mid, ...found.inferred}
          : {modelId: mid};
      });
      await request('/api/provider/sync-models', {connection: saved.id, models: selected});
    }
    toast(checked.length ? `已保存并启用 ${checked.length} 个模型` : '已保存服务商');
    await manage(ui, 'providers');
  }, 'provider-edit', back, () => manage(ui, 'providers'));

  const form = $('modalForm');
  const f = n => form.elements.namedItem(n);
  f('proxyMode').onchange = () => { $('manualProxyBox').hidden = f('proxyMode').value !== 'manual'; };
  $('fillSysProxyBtn').onclick = async () => {
    const info = await request('/api/proxy/detect');
    if (info?.detected && info.port) {
      f('proxyMode').value = 'manual';
      $('manualProxyBox').hidden = false;
      f('proxyHost').value = info.host || '127.0.0.1';
      f('proxyPort').value = String(info.port);
      $('sysProxyHint').textContent = `已显式填入 ${info.host}:${info.port}`;
      toast(`已填入代理 ${info.host}:${info.port}`);
    } else {
      $('sysProxyHint').textContent = '未检测到本机系统代理，保持直连';
      toast('未检测到系统代理', true);
    }
  };
  f('protocol').onchange = () => {
    if (!old && !reg.test) {
      f('base').value = reg.definitions[f('protocol').value].base;
      f('name').value = f('protocol').value === google ? 'Google Gemini' : 'OpenAI';
    }
  };
  for (const q of form.querySelectorAll('[data-quick]')) {
    q.onclick = () => {
      const kind = q.dataset.quick;
      if (kind === 'google') {
        f('protocol').value = google;
        f('name').value = 'Google Gemini';
        f('base').value = reg.test ? '' : reg.definitions[google].base;
      } else if (kind === 'openai') {
        f('protocol').value = openai;
        f('name').value = 'OpenAI';
        f('base').value = reg.test ? '' : reg.definitions[openai].base;
      } else {
        f('protocol').value = openai;
        f('name').value = '自定义中转站';
        f('base').value = '';
        f('base').focus();
      }
    };
  }

  function renderPicker(filter = '') {
    const area = $('pickedModelsArea');
    const q = filter.trim().toLowerCase();
    const list = fetchedModels.filter(m => !q || m.modelId.toLowerCase().includes(q) || (m.displayName || '').toLowerCase().includes(q));
    area.innerHTML = `
      <label class="search" style="margin-bottom:8px">${icon('search', 14)}<input id="pickFilter" type="search" value="${esc(filter)}" placeholder="筛选模型 ID（共 ${fetchedModels.length} 个）"></label>
      <div class="model-picker-list">${list.map(m => {
        const inf = m.inferred || {};
        const isImg = inf.capability === 'image';
        const caps = isImg ? [
          (inf.image_sizes || []).filter(Boolean).join('/'),
          inf.max_refs ? `参考图 ≤${inf.max_refs}` : '',
        ].filter(Boolean).join(' · ') : (inf.context ? `${Math.round(inf.context / 1000)}K 上下文` : '文字');
        const checked = existingModelIds.has(m.modelId) || (!old && /gemini-3\.1-flash-image|gemini-3-pro-image|gemini-3\.6-flash|gpt-image-1\.5/.test(m.modelId));
        return `<label class="model-pick-row">
          <input type="checkbox" name="pickModel" value="${esc(m.modelId)}" ${checked ? 'checked' : ''}>
          <div><strong>${esc(m.modelId)}</strong><small>${esc(inf.name !== m.modelId ? inf.name + ' · ' : '')}${esc(caps)}</small></div>
          <span class="tag ${isImg ? 'warn' : 'cyan'}">${isImg ? '生图/编辑' : '文字'}</span></label>`;
      }).join('') || '<small class="empty-line">没有匹配的模型</small>'}</div>`;
    $('pickFilter').oninput = e => renderPicker(e.target.value);
  }

  $('probeModelsBtn').onclick = async () => {
    const btnEl = $('probeModelsBtn');
    btnEl.disabled = true;
    btnEl.innerHTML = icon('spin', 14) + '拉取中…';
    const errBox = form.querySelector('.modal-error');
    errBox.hidden = true;
    try {
      const keyVal = f('vaultKey').value.trim();
      const mode = f('proxyMode').value;
      const probe = (old && !keyVal && f('base').value.trim() === old.base && f('protocol').value === old.protocol)
        ? {id: old.id, rev: old.rev}
        : {
          protocol: f('protocol').value,
          base: f('base').value.trim(),
          key: keyVal,
          localEndpoint: f('localEndpoint').checked,
          proxyMode: mode,
          proxyHost: mode === 'manual' ? (f('proxyHost').value || '127.0.0.1').trim() : '127.0.0.1',
          proxyPort: mode === 'manual' ? Number(f('proxyPort').value || 0) : 0,
        };
      if (!probe.id && !probe.key && !probe.localEndpoint) throw new Error('请先粘贴 API Key 再拉取模型。');
      const res = await request('/api/provider/directory', {...probe, confirm:true, includeHints:true});
      fetchedModels = res.models || [];
      renderPicker();
      toast(`已拉取 ${fetchedModels.length} 个模型（经 ${res.proxy === 'direct' ? '直连' : res.proxy}）`);
    } catch (err) {
      errBox.innerHTML = cherryError(err);
      errBox.hidden = false;
    } finally {
      btnEl.disabled = false;
      btnEl.innerHTML = icon('refresh', 14) + '重新拉取';
    }
  };
}

function quickSyncModal(ui, connId) {
  // Show the recipient and protocol before the explicit directory action.
  providerEditor(ui, connId);
  $('probeModelsBtn')?.focus();
}

function manualModelModal(ui, connId) {
  const {s, request, modal, toast} = ui;
  const conn = ref(s.reg.connections, connId);
  const back = btn('manage', '返回', 'plain mini', 'data-kind="providers"', 'back');
  modal('手动添加模型', `
    <p class="small">服务商：<strong>${esc(conn.name)}</strong>（${protocolName(conn)}）</p>
    ${input('modelId', '模型 ID', '', 'required autofocus placeholder="例如 gemini-3.1-flash-image 或 nano-banana-3" spellcheck="false"')}
    <div class="cfg-pair">
      ${input('name', '显示名称（可选）', '', 'maxlength="64" placeholder="留空自动命名"')}
      ${choice('capability', '用途', [['image', '生图 / 参考图编辑'], ['text', '文字改写 / 构图']], 'image')}
    </div>`,
    '添加模型', async form => {
      const mid = form.get('modelId').trim();
      await request('/api/provider/sync-models', {
        connection: connId,
        models: [{modelId: mid, name: form.get('name').trim() || mid, capability: form.get('capability'), builtin:false}],
      });
      toast('已添加模型 ' + mid);
      await manage(ui, 'providers');
    }, 'provider-edit', back, () => manage(ui, 'providers'));
}

function capabilityModal(ui, modelId) {
  const {s, request, modal, toast} = ui;
  const m = ref(s.reg.models, modelId), c = ref(s.reg.connections, m?.connection);
  if (!m || !c) return;
  const isGoogle = c.protocol === google;
  const isText = m.capability === 'text';
  const back = btn('manage', '返回', 'plain mini', 'data-kind="providers"', 'back');
  const imageFields = isGoogle
    ? `<p class="small">可为新模型（如 Nano Banana 3）自由增减画幅或分辨率，修改后会同步给上游 LLM。</p>
       ${input('aspect_ratios', '支持的画幅比例（逗号分隔）', (m.aspect_ratios || []).filter(Boolean).join(', '), 'placeholder="1:1, 3:2, 3:4, 16:9, 21:9"')}
       ${input('image_sizes', '支持的分辨率档位（逗号分隔）', (m.image_sizes || []).filter(Boolean).join(', '), 'placeholder="1K, 2K, 4K"')}
       ${input('max_refs', '参考图数量上限（1–14）', m.max_refs || 8, 'type="number" min="0" max="14"')}`
    : `<p class="small">自定义该生图模型允许的尺寸、质量档位与参考图上限。</p>
       ${input('sizes', '支持的尺寸（逗号分隔）', (m.sizes || []).filter(Boolean).join(', '), 'placeholder="auto, 1024x1024, 1536x1024"')}
       ${input('qualities', '支持的质量（逗号分隔）', (m.qualities || []).filter(Boolean).join(', '), 'placeholder="auto, low, medium, high"')}
       ${input('max_refs', '参考图数量上限（1–14）', m.max_refs || 8, 'type="number" min="0" max="14"')}
       ${toggle('send_b64_format', '显式请求 response_format=b64_json（OpenAI 官方 gpt-image 保持关闭；仅部分返回外链的第三方兼容网关需开启）', !!m.send_b64_format)}`;
  const body = `
    ${choice('capability', '模型用途分类', [
      ['text', '文字 / 多模态视觉评审（LLM 改写、空间导演、VisionJudge）'],
      ['image', '生图 / 参考图编辑（Generate、BoundedRepair）'],
    ], isText ? 'text' : 'image')}
    <div id="capTextHint" class="notice" ${isText ? '' : 'hidden'}>
      文字与多模态评审模型无需配置图像尺寸或分辨率；在 <code>LLM</code>（勾选附带参考图）与 <code>VisionJudge</code>（视觉评审团）节点中可直接读图并输出结构化判断。
      ${m.context ? `<br><small>已识别上下文窗口：${Math.round(m.context / 1000)}K tokens</small>` : ''}
    </div>
    <div id="capImageBox" ${isText ? 'hidden' : ''}>${imageFields}</div>
    ${input('notes', '模型备注（可选）', m.notes || '', 'maxlength="240" placeholder="例如：空间物理评审席 / 空间导演 / 锁脸精修"')}`;
  modal(`模型能力 · ${m.modelId}`, body, '保存能力', async form => {
    const split = v => ['', ...String(v || '').split(/[,，\s]+/).map(x => x.trim()).filter(Boolean)];
    const cap = form.get('capability') || (isText ? 'text' : 'image');
    const patch = {
      model: m.id,
      capability: cap,
      notes: String(form.get('notes') || '').trim(),
    };
    if (cap === 'image') {
      patch.max_refs = Number(form.get('max_refs') || 0);
      if (isGoogle) {
        patch.aspect_ratios = split(form.get('aspect_ratios'));
        patch.image_sizes = split(form.get('image_sizes'));
      } else {
        patch.sizes = split(form.get('sizes'));
        patch.qualities = split(form.get('qualities'));
        patch.send_b64_format = form.get('send_b64_format') === 'on';
      }
    }
    await request('/api/provider/capability', patch);
    toast('已更新模型能力');
    await manage(ui, 'providers');
  }, 'provider-edit', back, () => manage(ui, 'providers'));
  const capSel = $('modalForm')?.elements.namedItem('capability');
  if (capSel) {
    capSel.onchange = () => {
      const textNow = capSel.value === 'text';
      $('capTextHint').hidden = !textNow;
      $('capImageBox').hidden = textNow;
    };
  }
}

function recipientPermission(ui,id,judge) {
  const {s,modal,request,toast}=ui, reg=s.reg;
  const c=ref(reg.connections,id);
  if(!c)throw Error('接收方已变化，请重新打开服务商设置。');
  const back=btn('manage','服务商','plain mini','data-kind="providers"','back');
  const recipient=`<b>${esc(c.name)} · r${c.rev}</b><p><code>${esc(c.base)}</code></p>`;
  const cancel=()=>manage(ui);
  const worldRows=(reg.world_permissions||[]).filter(p=>p.connection===id);
  const label=(type,target)=>type==='entity'?'实体 · '+target:target==='*'?'全部世界（含以后新增）':'世界 · '+target;
  const current=p=>p?.enabled&&p.connectionRev===c.rev;
  const info=p=>!p?'尚未授权':!p.enabled?'已关闭':!current(p)?'接收方已变更 · 须重新核对':
    judge?p.allowCandidates?(p.allowReferences?'候选和对照图':'仅候选图'):'未允许候选图':p.allowJudge?'绘制和评审对照':'绘制用图';
  function confirm(scopeType,scopeTarget){
    const old=judge?(reg.judge_permissions||[]).find(p=>p.connection===id):
      worldRows.find(p=>p.scopeType===scopeType&&p.scopeTarget===scopeTarget);
    const show=judge?'视觉评审许可':label(scopeType,scopeTarget);
    const opt=judge?[['limited','仅候选图'],['full','候选图和对照图']]:
      [['limited','仅绘制流程使用'],['full','绘制流程和评审对照均可使用']];
    const selected=!current(old)?'off':(judge?old.allowReferences:old.allowJudge)?'full':'limited';
    const help=judge?'评委可接收匿名候选图和检查要求。若需要参考图对照，或候选包含本机素材，还应选择第二项许可，并单独核准对应素材。':
      '范围含当前和将来的已采用或默认绑定，可能包括新版本、新服装。关闭只撤销这个范围，其他范围和逐版许可继续生效。逐版禁止始终优先。';
    modal(show,recipient+`<p>当前 · ${info(old)}${old?'（r'+old.rev+'）':''}</p><p>${help}</p>`+
      choice('access','设置范围',[['off','关闭'],...opt],selected)+
      '<p class="small">保存不会发出请求。已发送的内容无法撤回。变更后请重新预演，原有授权可能失效。</p>',
      '保存许可',async form=>{
        const value=form.get('access');
        if(!['off','limited','full'].includes(value))throw Error('请重新选择许可范围。');
        const enabled=value!=='off';
        if(!old&&!enabled)return cancel();
        if(current(old)&&selected===value)return cancel();
        const body=judge?{kind:'judge_permission',allowCandidates:enabled,allowReferences:value==='full'}:
          {kind:'world_permission',scopeType,scopeTarget,allowJudge:value==='full'};
        await request('/api/provider/change',{...body,connection:id,connectionRev:c.rev,rev:old?.rev||0,enabled});
        toast(enabled?'许可已保存 · 请重新核对预演':'已关闭此项许可');
        await manage(ui);
      },'provider-edit',back,judge?cancel:()=>recipientPermission(ui,id,false));
  }
  if(judge)return confirm();
  modal('常驻授权 · 选择范围',recipient+
    '<p>选择已有范围查看或关闭许可，也可输入确切 ID。单张素材请到「素材与 Skill → 外发范围」。</p>'+
    choice('scope','范围',[['world','指定世界'],['entity','指定实体'],['all','全部世界（含以后新增）'],
      ...worldRows.map((p,i)=>[String(i),label(p.scopeType,p.scopeTarget)+' · '+info(p)])],'world')+
    input('target','新范围的 ID','', 'maxlength="96" placeholder="填写已有的世界或实体 ID"'),
    '核对许可',form=>{
      const scope=form.get('scope'),target=String(form.get('target')).trim();
      const p=worldRows[Number(scope)];
      if(p)return confirm(p.scopeType,p.scopeTarget);
      if(scope==='all')return confirm('world','*');
      if(!['world','entity'].includes(scope)||!/^[A-Za-z0-9][A-Za-z0-9._:-]{0,95}$/.test(target))
        throw Error('请核对范围及 ID。全部世界要单独选择。');
      return confirm(scope,target);
    },'provider-edit',back,cancel);
  const sel=$('modalForm').elements.scope, field=$('modalForm').elements.target;
  const update=()=>{const need=['world','entity'].includes(sel.value);
    field.closest('label').hidden=!need;field.required=need;field.disabled=!need;};
  sel.onchange=update;update();
}

function materialScope(ui, data) {
  const {s, modal, request, toast} = ui, reg=s.reg;
  const mat=reg.materials.find(r=>r.id===data.id && r.version===Number(data.version));
  if(!mat)throw Error('找不到这个素材版本。请重新打开素材库。');
  const permit=c=>reg.permissions.find(p=>p.material===mat.id&&p.version===mat.version&&p.connection===c.id);
  const back=btn('manage','素材库','plain mini','data-kind="library"','back');
  const recipient=c=>`<b>${esc(c.name)} · r${c.rev}</b><p class="small"><code>${esc(c.base)}</code></p>`;
  if(data.connection){
    const c=ref(reg.connections,data.connection);
    if(!c||c.rev!==Number(data.connectionRev))throw Error('接收方有变化，请重新打开外发范围。');
    const old=permit(c), enable=data.allow==='yes';
    return modal(enable?'确认这一版的接收方':'禁止此版外发',
      `${previewRef(mat)}<p><code>${esc(mat.id)} · ${hex(mat.image.sha256)}</code></p>${recipient(c)}
      <p>${enable?'允许该连接在后续已获批准的绘制或评审中使用此版本。其他版本和接收方保持原状。':'将同时阻止常驻授权使用这版素材。已发出的请求无法撤回。'}保存许可本身不会发送图片。</p>`,
      enable?'允许这一版':'禁止这一版',async()=>{
        await request('/api/provider/change',{kind:'permission', connection:c.id, connectionRev:c.rev,
          material:mat.id,version:mat.version,enabled:enable,rev:old?.rev||0});
        toast(enable?'已授权这一版素材':'已禁止该连接接收这一版素材');
        await manage(ui,'library');
      },'provider-edit',back,()=>materialScope(ui,{id:mat.id,version:mat.version}));
  }
  const rows=reg.connections.map(c=>{
    const p=permit(c);
    const authorized=p?.enabled&&p.connectionRev===c.rev&&p.sha256===mat.image.sha256;
    const label=authorized?'已允许':!p?'未单独授权':!p.enabled?'已禁止':'需重新核对';
    const attrs=`data-id="${mat.id}" data-version="${mat.version}" data-connection="${c.id}" data-connection-rev="${c.rev}"`;
    return `<article class="cfg-item">${recipient(c)}
      <footer><span class="tag ${authorized?'green':''}">${label}</span>
        ${authorized?'':btn('material-scope','允许…','soft mini',attrs+' data-allow="yes"')}
        ${p&&!p.enabled?'':btn('material-scope','禁止…','plain mini',attrs+' data-allow="no"')}</footer></article>`;
  }).join('');
  modal('外发范围 · 逐版许可',`${previewRef(mat)}<p class="small">这里只列出本版素材的单项许可。世界与实体常驻授权请到服务商设置核对。显式禁止将优先阻断两者。</p>
    <div class="cfg-list">${rows||'<p>没有接收方。图片只保存在本机。</p>'}</div>`,'',null,'provider-edit',back);
}

function materialEditor(ui, id = null) {
  const {s, modal, request, toast} = ui;
  const r = id ? ref(s.reg.materials, id) : null;
  const back = btn('manage', '返回', 'plain mini', 'data-kind="library"', 'back');
  modal(r ? `上传新版 · ${r.label}` : '上传参考图',
    `${input('label', '名称', r?.label || '', 'required maxlength="64" autofocus placeholder="例如 晴汐设定图"')}
     ${choice('purpose', '用途', Object.entries(roles), r?.purpose || 'actor')}
     <label class="field"><span>选择图片（PNG / JPEG / WebP）</span>
       <input type="file" name="image" required accept=".png,.jpg,.jpeg,.webp"></label>`,
    '上传', async form => {
      const file = form.get('image');
      if (!file?.size || file.size > 24 * 1024 * 1024) throw new Error('请选择 24 MiB 以内的图片。');
      const data = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result.split(',')[1]);
        reader.onerror = () => reject(new Error('图片读取失败。'));
        reader.readAsDataURL(file);
      });
      await request('/api/material/import', {
        ...(r ? {id: r.id, version: r.version} : {}),
        label: form.get('label').trim(),
        purpose: form.get('purpose'),
        data,
      });
      toast('已存本机。用作参考图前请核对外发范围。');
      await manage(ui, 'library');
    }, 'provider-edit', back, () => manage(ui, 'library'));
}

function skillEditor(ui, id = null) {
  const {s, modal, request, toast} = ui;
  const r = id ? ref(s.reg.skills, id) : null;
  const back = btn('manage', '返回', 'plain mini', 'data-kind="library"', 'back');
  modal(r ? '编辑 Skill' : '新建 Skill',
    `${input('name', '名称', r?.name || '', 'required maxlength="64" autofocus placeholder="例如 水彩质感"')}
     ${fields('content', '写作提示正文', `<textarea name="content" class="skill-content" maxlength="4096" required placeholder="输入可复用的风格、镜头或构图要求">${esc(r?.content || '')}</textarea>`)}`,
    '保存 Skill', async form => {
      await request('/api/provider/change', {
        kind: 'skill', id: r?.id, rev: r?.rev ?? 0,
        name: form.get('name').trim(), content: form.get('content'), enabled: true,
      });
      toast('已保存 Skill');
      await manage(ui, 'library');
    }, 'provider-edit', back, () => manage(ui, 'library'));
}

async function skillHistory(ui, current) {
  const {modal, request, toast} = ui;
  const res = await request('/api/provider/skill-history', {id: current.id});
  const back = btn('manage', '返回', 'plain mini', 'data-kind="library"', 'back');
  modal(`Skill 历史 · ${current.name}`, res.versions.map((r, i) => `<article class="cfg-item" style="margin-bottom:8px">
    <div class="inline"><strong>v${r.rev}</strong><small>${stamp(r.created)}</small></div>
    <pre style="margin:4px 0">${esc(r.content)}</pre>
    ${r.rev !== current.rev ? `<button type="button" class="soft mini" data-restore="${i}">恢复此版本</button>` : '<span class="tag green">当前</span>'}
    </article>`).join(''), '', null, 'provider-edit', back);
  for (const b of $('modalForm').querySelectorAll('[data-restore]')) {
    b.onclick = async () => {
      const target = res.versions[Number(b.dataset.restore)];
      await request('/api/provider/change', {kind: 'skill', id: current.id, rev: current.rev, source: current.id, sourceRev: target.rev});
      toast('已恢复 Skill 版本');
      await manage(ui, 'library');
    };
  }
}

// ---------- Node Inspector Helpers (Direct Model Binding, No Mandatory Presets) ----------

export function nodeField(s, n, f, original) {
  const reg = s.reg, kind = short(n.type);
  if (!reg) return original;
  if (f.key === 'model' || (kind === 'VisionJudge' && (f.key === 'model2' || f.key === 'model3'))
      || (kind === 'BoundedRepair' && f.key === 'rejudgeModel')) {
    const isTextOrJudge = kind === 'LLM' || kind === 'VisionJudge' || f.key === 'rejudgeModel';
    const list = enabledModels(reg, isTextOrJudge ? 'text' : 'image');
    const current = f.key === 'model'
      ? (n.data.model || (n.data.preset ? ref(reg.presets, n.data.preset)?.model : '') || '')
      : (n.data[f.key] || '');
    const options = list.map(m => {
      const c = ref(reg.connections, m.connection);
      return opt(m.id, `${m.modelId}（${c?.name || ''}）`, current);
    });
    const emptyLabel = f.key === 'model'
      ? (list.length ? '选择模型…' : '请先添加模型服务商')
      : (f.key === 'rejudgeModel' ? '未设复审（受审交付须配置）' : '不启用此席位');
    return fields(f.key, f.label || '模型', `<select name="${f.key}" id="p-${f.key}" data-field="${f.key}">
      ${opt('', emptyLabel, current)}${options.join('')}</select>`);
  }
  if (f.key === 'preset') {
    if (!reg.presets.length && !n.data.preset) return `<input type="hidden" name="preset" value="" data-field="preset">`;
    const list = reg.presets.filter(p => p.enabled || p.id === n.data.preset);
    return fields('preset', '参数预设（可选）', `<select name="preset" id="p-preset" data-field="preset">
      ${opt('', '不使用预设', n.data.preset)}${list.map(p => opt(p.id, p.name, n.data.preset)).join('')}</select>`);
  }
  if ((kind === 'Generate' || kind === 'BoundedRepair') && Object.hasOwn(params, f.key)) {
    const {p, m, c} = bindNode(reg, n.data), k = f.key, value = n.data[k] || '';
    if (!m || !c || !axes(c.protocol).includes(k)) {
      return `<input type="hidden" name="${k}" id="p-${k}" value="${esc(value)}" data-field="${k}">`;
    }
    const range = axisList(m, k);
    const choices = [['', p?.[k] ? `预设 (${axisLabel(k, p[k])})` : '默认']];
    if (k === 'aspect_ratio') choices.push(['upstream', '由上游控制']);
    for (const v of range) if (v) choices.push([v, axisLabel(k, v)]);
    if (value && !choices.some(([v]) => v === value)) choices.push([value, value]);
    return choice(k, params[k].label, choices, value, `id="p-${k}" data-field="${k}"`);
  }
  return original;
}

export function limitNode() {}

export function inspector(s, node) {
  const type = short(node.type), reg = s.reg, d = node.data;
  if (!reg || !['Generate', 'LLM', 'BoundedRepair', 'Materials', 'FixedText'].includes(type)) return '';
  if (type === 'FixedText') return contract.panel(s, node);
  if (type === 'Materials') {
    const order = (d.selection || '').split(',').map(x => x.trim()).filter(Boolean);
    return `<div class="picked">${order.map((x, i) => {
      const mat = reg.materials.find(m => token(m) === x);
      return `<div>${mat ? previewRef(mat, i) : `<small class="error">缺少 ${esc(x)}</small>`}
        <div class="inline" style="justify-content:flex-end">${i ? btn('art-up', '上移', 'plain mini', `data-index="${i}"`) : ''}
        ${btn('art-drop', '移除', 'plain mini', `data-index="${i}"`)}</div></div>`;
    }).join('')}</div>` +
    (reg.materials.length ? choice('pickArt', '添加已上传的参考图',
      [['', '选择图片直接添加…'], ...reg.materials.map(m => [token(m), `${m.label} v${m.version} (${roles[m.purpose] || m.purpose})`])],
      '', 'id="pickArt" data-auto-add="1"') : '') +
    `<div class="inline" style="margin-top:8px">${btn('material-add', '上传新图', 'soft mini', '', 'upload')}
      ${btn('manage', '素材库', 'plain mini', 'data-kind="library"', 'library')}</div>`;
  }
  const {m, c, ok} = bindNode(reg, d);
  const latestText = s.run?.actions?.find(a => a.node === node.id && (a.kind === 'text' || a.kind === 'vision_text') && a.output?.hash);
  const latestImg = s.run?.actions?.find(a => a.node === node.id && (a.kind === 'image' || a.kind === 'edit') && a.image?.sha256);
  const isPinned = (type === 'LLM' || type === 'Generate') && !!d.pinnedAction;
  let info = !m ? `<div class="notice">未选择模型。${btn('manage', '配置服务商', 'soft mini', 'data-kind="providers"', 'add')}</div>`
    : !ok ? `<div class="notice error">所选模型或服务商已停用，请检查设置。</div>`
    : `<div class="model-info"><div class="inline"><strong>${esc(c.name)}</strong><span class="tag">${esc(m.modelId)}</span></div>
       ${(type === 'Generate' || type === 'BoundedRepair') ? `<small>${esc(paramLine(c.protocol, null, d))} · 支持最多 ${m.max_refs || 0} 张参考图</small>` : ''}</div>`;
  const stepAndPinTools = (type === 'LLM' || type === 'Generate') ? `<div class="inline" style="margin-top:10px;flex-wrap:wrap">
    ${btn('model-step', '只运行到这里', 'soft', `data-id="${node.id}"${s.pending ? ' disabled' : ''}`, 'play')}
    ${isPinned ? btn('node-unpin', '解除固定', 'soft', `data-id="${node.id}"`, 'pin')
      : (type === 'LLM' && latestText ? btn('node-pin', '固定本次输出', 'soft', `data-id="${node.id}" data-action="${latestText.id}" data-hash="${latestText.output.hash}"`, 'pin')
      : (type === 'Generate' && latestImg ? btn('node-pin', '固定本次图像', 'soft', `data-id="${node.id}" data-action="${latestImg.id}" data-hash="${latestImg.image.sha256}"`, 'pin') : ''))}
  </div>${type === 'LLM' ? contract.result(latestText?.output) : ''}` : '';
  return contract.panel(s, node) + info + stepAndPinTools;
}

// ---------- Compact Preview & Run History Actions ----------

export function projection(p) {
  const roles={judge:'评审',image:'生图',edit:'编辑',text:'文字',vision_text:'看图改写'};
  const budget=(p.reservations||[]).map((r,i)=>`<div class="budget-row">
    <small>${i+1}</small><b>${esc(roles[r.kind]||r.kind)}</b>
    <span>${esc(r.node)}<small>${esc(r.connection)} · ${esc(r.model)}</small></span>
    <small>${r.conditional?'按条件':'常规'}</small></div>`).join('');
  return `<div class="inline summary-bar">
    <span class="tag ${p.count ? 'cyan' : 'green'}">${p.count ? `最多 ${p.count} 次模型调用` : '离线本地运行'}</span>
    ${p.images ? `<span class="tag">${p.variableOutput?'计划 ':''}${p.images} 张图像${p.variableOutput?' · 实际数量不定':''}</span>` : ''}</div>
    ${p.count?`<p class="small">按次数预留，实际金额未知。跳过的动作会释放，已发出但结果未知的动作仍占额度。${p.variableOutput?'不保证供应商返回张数。':''}</p>`:''}
    ${budget?`<details class="budget-list" ${p.count>1?'open':''}><summary>逐次核对接收方与条件</summary>${budget}</details>`:''}
    ${p.skipped?.length?`<p class="small">本次输入不会触发　${p.skipped.map(esc).join('、')}</p>`:''}
    ${(p.actions || []).map((a, i) => `<article class="out-request">
      <div class="inline"><strong>${i + 1}. ${esc(a.model)}</strong><small>${esc(a.connectionName)} · ${esc(a.node)}</small></div>
      <code>${esc(a.target)}</code>
      ${a.kind === 'judge' ? a.seats.map((seat, j) =>
        `<p>评委 ${j + 1} · ${esc(seat.connectionName)} · ${esc(seat.model)} · ${esc(seat.target)}</p>`).join('') : ''}
      ${a.images ? `<small class="cfg-sub">${esc(paramLine(a.protocol, a))}</small>` : ''}
      ${contract.outbound(a)}
      <h4>${a.pending?'待上游完成 · 以下为预演说明':'发送提示词'}</h4>
      <pre>${esc(a.pending ? a.previewText : a.prompt)}</pre>
      ${a.refs?.length ? a.refs.map((m, j) => previewRef(m, j)).join('') : ''}
      ${a.pixelSources?.length ? '<h4>底图或候选中含有以下素材的像素</h4>'+a.pixelSources.map((m,j)=>previewRef(m,j)).join('') : ''}
      <details class="cfg-meta"><summary>技术详情</summary>
        <code>POST ${esc(a.target)}</code>
        <small>${protocolName(a)} · 代理 ${esc(a.proxyMode === 'direct' ? '直连' : a.proxyMode === 'manual' ? `${a.proxyHost}:${a.proxyPort}` : '跟随系统')}</small>
      </details></article>`).join('')}`;
}

export function actions(r) {
  if (!r.actions?.length) return '';
  return `<div class="section-title">模型调用详情（${r.actions.length}）${r.pending ? btn('model-cancel', '停止后续', 'plain mini danger-text', `data-id="${r.id}"`) : ''}</div>` +
    r.actions.map(a => `<article class="action-log">
      <div class="inline"><b>${esc(a.spec.model)}</b>
        <span class="tag ${a.state === 'confirmed' ? 'green' : a.state === 'unknown' ? 'warn' : ''}">${statuses[a.state] || a.state}</span>
        <small>${a.receipt ? (a.receipt.durationMs / 1000).toFixed(2) + 's' : ''}</small></div>
      ${a.fault ? cherryError(a.fault) : ''}
      ${a.output?.text ? `<pre>${esc(a.output.text)}</pre>` : ''}
      ${contract.result(a.output)}
      <div class="inline action-tools">
        ${a.original ? btn('model-original', '下载原始原件', 'soft mini', `data-id="${a.id}"`, 'download') : ''}
        ${a.state === 'unknown' ? btn('model-ack', '标记已核对', 'soft mini', `data-id="${a.id}"`, 'check') : ''}
      </div>
      <details class="raw"><summary>原始回执 JSON</summary><pre>${esc(JSON.stringify(a, null, 2))}</pre></details>
    </article>`).join('');
}

export async function handle(ui, name, el) {
  const {s, request, modal, toast, board, commit, edited, openHistory} = ui;
  const {kind, id, job, index, action, hash} = el.dataset;
  if (name === 'manage') return manage(ui, kind || 'providers');
  if (name === 'model-new-conn') return providerEditor(ui, null);
  if (name === 'model-edit-conn') return providerEditor(ui, id);
  if (name === 'model-sync-open') return quickSyncModal(ui, id);
  if (name === 'model-add-manual') return manualModelModal(ui, id);
  if (name === 'model-caps') return capabilityModal(ui, id);
  if (name === 'material-add') return materialEditor(ui, null);
  if (name === 'material-scope') return materialScope(ui, el.dataset);
  if (name === 'material-new-ver') return materialEditor(ui, id);
  if (name === 'skill-edit') return skillEditor(ui, id || null);
  if (name === 'model-skill-history') return skillHistory(ui, ref(s.reg.skills, id));
  if (name === 'model-world-perm'||name === 'model-judge-perm')
    return recipientPermission(ui,id,name==='model-judge-perm');
  if (name === 'model-toggle') {
    const old = ref(s.reg[kind + 's'], id);
    await request('/api/provider/change', {kind, id, rev: old.rev, enabled: !old.enabled});
    toast(old.enabled ? '已停用' : '已启用');
    return manage(ui, kind === 'skill' ? 'library' : 'providers');
  }
  if (name === 'node-pin') {
    const n = board.node(id);
    if (!n) return;
    const g = structuredClone(s.flow.graph);
    const target = ref(g.nodes, id);
    target.data.pinnedAction = action;
    target.data.pinnedHash = hash;
    commit(g);
    toast('已固定该节点输出，后续运行跳过重复调用');
    return;
  }
  if (name === 'node-unpin') {
    const n = board.node(id);
    if (!n) return;
    const g = structuredClone(s.flow.graph);
    const target = ref(g.nodes, id);
    target.data.pinnedAction = '';
    target.data.pinnedHash = '';
    commit(g);
    toast('已解除固定');
    return;
  }
  if (name.startsWith('art-')) {
    const n = board.single;
    if (!n) return;
    const art = (n.data.selection || '').split(',').map(x => x.trim()).filter(Boolean);
    if (name === 'art-drop') art.splice(+index, 1);
    else if (name === 'art-up' && Number(index) > 0) art.splice(+index - 1, 0, ...art.splice(+index, 1));
    const next = (await edited({op: 'set', id: n.id, data: {selection: art.join(',')}})).graph;
    commit(next);
    return;
  }
  if (name === 'model-run') { $('modal').close(); return openHistory(job); }
  if (name === 'model-original') {
    const file = await request('/api/originals/' + id, undefined, true);
    const url = URL.createObjectURL(file), a = document.createElement('a');
    a.download = 'Atelier-original-' + id + '.' + file.type.split('/')[1];
    a.href = url; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    return;
  }
  if (name === 'model-cancel' || name === 'model-ack') {
    const op = name.split('-')[1];
    if (op === 'ack') {
      return modal('标记已核对', input('note', '备注', '已确认', 'required maxlength="240"'), '确认', async form => {
        await request('/api/provider/control', {op: 'ack', id, note: form.get('note')});
        toast('已标记');
        await openHistory(s.detail.id);
      });
    }
    await request('/api/provider/control', {op: 'cancel', id});
    toast('已取消后续步骤');
    await openHistory(s.detail.id);
  }
}
