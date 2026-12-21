// Clean darkroom inspector, workflow switcher, gallery-first history, and versions views.
import {icon, ib, esc, stamp, hex, sizeOf, states, modes, fieldValue, kinds, short, cherryError} from './icons.js';
import {thumb, chip} from './canvas.js';
import * as models from './models.js';
import * as contract from './contract.js';
import * as semantic from './semantic.js';

export const button = (act, glyph, label, cls = 'soft', extra = '') =>
  `<button type="button" class="${cls}" data-act="${act}" ${extra}>${glyph ? icon(glyph, 15) : ''}${esc(label)}</button>`;

export function field(f, value, prefix = 'p') {
  const id = prefix + '-' + f.key, attrs = `id="${id}" name="${f.key}" data-field="${f.key}"`;
  let input;
  if (f.kind === 'choice') {
    input = `<select ${attrs}>${f.options.map(([v, l]) => `<option value="${esc(v)}" ${value === v ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
  } else if (f.kind === 'int') {
    input = `<input type="number" ${attrs} value="${value}" min="${f.min}" max="${f.max}" required step="1">`;
  } else if (f.kind === 'bool') {
    input = `<input type="checkbox" ${attrs} ${value ? 'checked' : ''}>`;
  } else if (f.multiline) {
    input = `<textarea ${attrs} rows="3" maxlength="${f.max}" ${f.optional ? '' : 'required'} spellcheck="false">${esc(value)}</textarea>`;
  } else {
    input = `<input ${attrs} value="${esc(value)}" maxlength="${f.max}" ${f.optional ? '' : 'required'} autocomplete="off">`;
  }
  return `<label class="field ${f.kind}" for="${id}"><span>${esc(f.label)}</span>${input}</label>`;
}

export function value(fieldDef, input) {
  if (fieldDef.kind === 'int') return input.valueAsNumber;
  if (fieldDef.kind === 'bool') return input.checked;
  return input.value;
}

export function inspector(s, node) {
  const spec = contract.specification(s, node), g = s.flow.graph, run = s.run;
  const ports = ['inputs', 'outputs'].map(side => {
    const inp = side === 'inputs';
    return spec[side].map(p => {
      const links = g.edges.filter(e => inp ? e.target === node.id && e.targetHandle === p.key : e.source === node.id && e.sourceHandle === p.key);
      const peer = e => inp ? e.source : e.target;
      return `<div class="port-detail"><span class="kind ${p.kind}"></span>${inp ? '输入' : '输出'} · ${esc(p.label)}
        <small>${kinds[p.kind] || esc(p.kind)}</small></div>
        ${links.map(e => {
          const peerNode = g.nodes.find(n => n.id === peer(e));
          const peerLabel = peerNode ? (s.specs[peerNode.type]?.label || peerNode.id) : peer(e);
          return `<div class="connection"><button type="button" class="plain" data-act="inspect" data-id="${peer(e)}">
            ${icon(inp ? 'back' : 'next', 14)}${esc(peerLabel)}</button>
            ${ib('disconnect', 'close', '断开连线', `data-id="${e.id}"`, 14)}</div>`;
        }).join('')}
        ${!links.length ? `<div class="connection small">${p.kind === 'png' ? '最终交付 PNG' : (inp ? '未连接' : '可从画布端口拖出连线')}</div>` : ''}`;
    }).join('');
  }).join('');
  const step = run?.trace?.find(t => t.id === node.id && t.type === node.type);
  const maySkip = spec.inputs.length === 1 && spec.outputs.length === 1 && spec.inputs[0].kind === spec.outputs[0].kind;
  const visibleFields = spec.fields.map(f => contract.field(s, node, f) ?? models.nodeField(s, node, f, field(f, node.data[f.key]))).join('');
  return `<div class="panel-top">${chip(spec)}<h3>${esc(spec.label)}</h3>${ib('focus-card','fit','聚焦此节点 · F 返回全览')}${ib('clear', 'close', '关闭面板')}</div>
    <div class="inspector-body"><p>${esc(spec.description)}</p>
    ${spec.fields.length ? `<form id="nodeForm" data-key="${node.id}" autocomplete="off">
      ${visibleFields}
      <p id="fieldNotice" class="warn" role="alert" hidden></p>
    </form>` : ''}
    ${spec.key === 'Request' ? button('focus-input', 'text', s.privateShot ? '去场景选择镜头' : '聚焦底部输入框', 'soft full') : ''}
    ${spec.key === 'SceneInput' ? button('semantic-scene', 'scene', '编辑场景与实时解析', 'soft full') : ''}
    <div id="modelInspector">${models.inspector(s, node)}</div>
    ${spec.key === 'References' || spec.key === 'Agent' ? `<div id="allowedRefs">${referencePanel(s, node)}</div>` : ''}
    <div class="section-title">端口连接</div>${ports}
    ${step ? `<div class="section-title">${s.stale ? '上次运行结果' : '本次运行结果'}</div>${stepRow(s, step, run, 0, true)}` : ''}
    </div>
    <div class="inspector-foot">
      ${maySkip ? button('bypass', 'arrow', '旁路', 'soft') : ''}
      ${spec.inputs.length === 1 && spec.outputs.length === 1 && spec.key !== 'Output' ? button('replace', 'swap', '替换', 'soft') : ''}
      ${!['Request', 'SceneInput', 'Output'].includes(spec.key) ? button('encapsulate', 'canvas', '封装模块', 'soft') : ''}
      ${ib('copy-node', 'copy', '复制节点')}${ib('remove', 'trash', '删除节点')}
    </div>`;
}

export function referencePanel(s, n) {
  const {use, order} = n.data;
  const ids = ['qingxi-q2', 'library-wide'];
  if (order === 'place-first') ids.reverse();
  const assets = ids.filter(k => use === 'auto' || use === 'both' || (use === 'actor' && k === 'qingxi-q2') ||
    (use === 'place' && k === 'library-wide')).map(k => s.state.assets.find(a => a.id === k)).filter(Boolean);
  return `<div class="section-title">${use === 'none' ? '不使用内置色卡' : '内置色卡'}</div>${assetPanel(assets)}`;
}

export function assetPanel(assets, runId = '') {
  if (!assets?.length) return '';
  const rows = assets.map(a => {
    const title = a.label || a.roleLabel || a.purpose || '参考图', version = a.material_version ?? a.version;
    let path = '';
    if (/^[a-f0-9]{32}$/.test(runId) && a.image?.kind === 'image' && /^[a-f0-9]{64}$/.test(a.image.sha256)) {
      // Use this run's exact registered pixels, including a crop, even after the live binding changes.
      path = '/api/runs/' + runId + '/artifacts/' + a.image.sha256;
    } else if (!a.material_id && !a.image && typeof a.id === 'string' && /^[a-z0-9-]+$/.test(a.id)) {
      path = '/api/assets/' + a.id;
    }
    const img = path ? '<img data-src="' + esc(path) + '" alt="' + esc(title) + '">' : '';
    return '<div>' + img + '<span>' + esc(title) + (version == null ? '' : ' · ' + esc(version)) + '</span></div>';
  });
  return '<div class="ref-list">' + rows.join('') + '</div>';
}

export function delta(change) {
  const parts = [['added', '新增'], ['removed', '移除'], ['changed', '改参数'],
                 ['wiresAdded', '连线'], ['wiresRemoved', '断线'], ['rewired', '重接']];
  const changes = parts.filter(([key]) => change[key]?.length);
  if (!changes.length) return '<p class="subtle">节点逻辑与当前线上版本一致。</p>';
  return `<div class="diff">${changes.map(([key, label]) =>
    `<div><span>${label}</span><code>${change[key].map(esc).join('、')}</code></div>`).join('')}</div>`;
}

export function planPanel(p, doPublish, specs, candidate = '', trialText = '', context = '') {
  const fieldsHtml = (p.parameters || []).map(({id, type, key, before, after}) => {
    const spec = specs[type], fDef = spec?.fields?.find(f => f.key === key);
    if (!fDef) return '';
    const label = x => esc(fieldValue(fDef, x));
    return `<div class="param-delta"><span title="${esc(id)}">${esc(spec.label)} · ${esc(fDef.label)}</span>
      <b>${label(before)}</b>${icon('arrow', 14)}<strong>${label(after)}</strong></div>`;
  }).join('');

  if (p.external && doPublish) {
    const minimum = Math.max(1, p.outbound.count);
    const grant = p.canPublish ? `
      <div class="section-title">此版本的公开调用授权</div>
      <div class="inline" style="flex-wrap:wrap">
        <label class="field">外发总次数<input required type="number" name="grantCap" min="${minimum}" max="100000" value="${minimum}"></label>
        <label class="field">并发上限<input required type="number" name="grantParallel" min="1" max="4" value="1"></label>
        <label class="field">有效小时数<input required type="number" name="grantHours" min="1" max="8760" value="1"></label>
      </div>
      <p class="small">发布后新单可自动外发，改写、生图和每席评审分别计次。仅限制调用次数，实际费用未知。仍受每日安全阀限制。</p>
      ${p.outbound.variableOutput ? '<p class="small">Google 生图实际输出数量不确定，异常结果需核对。</p>' : ''}`
      : `<p class="small">${p.probeRun?'本次试跑没有覆盖这些外发节点，请先试跑相应路径。互斥的模型分支请分开发布。':''}${esc(p.uncovered.join(' '))}</p>`;
    return `<div class="route-line">
        <span class="tag green">${icon('check', 11)}线上 ${esc(p.active)}</span>
        ${icon('arrow', 15)}
        <strong>${esc(p.name)}（新版本）</strong>
      </div>
      <div class="inline summary-bar" style="margin-top:10px">
        <span class="tag cyan">${icon('spark', 11)}${p.outbound?.count || 0} 次模型调用 / 单</span>
        ${p.outbound?.images ? `<span class="tag">${p.outbound.images} 张出图</span>` : ''}
        <span class="tag">${p.nodes} 个节点</span>
      </div>
      ${p.outbound ? models.projection(p.outbound) : ''}
      <div class="section-title">相对线上版本变化</div>
      ${fieldsHtml}${delta(p.change)}
      ${grant}`;
  }

  const toggle = candidate ? button('probe', 'refresh', p.probeRun ? '改回内置示例' : '用刚才试跑的提示词', 'soft mini',
    `data-job="${p.probeRun ? '' : candidate}" data-publish="${doPublish ? 'yes' : 'no'}"`) : '';
  return `<div class="route-line">
      <span class="tag green">${icon('check', 11)}线上 ${esc(p.active)}</span>
      ${icon('arrow', 15)}
      <strong>${esc(p.name)}</strong>
    </div>
    <p class="small" style="margin-top:6px">${p.nodes} 个节点 · 本地离线渲染${p.draws ? ` · ${p.draws} 张中间图` : ''}</p>
    ${doPublish ? `<div class="contract-box">
      <div class="inline"><strong>发布校验提示词</strong>${toggle}</div>
      <p class="small">${esc(p.probe.request)}</p></div>` : `<div class="contract-box">
      <strong>当前输入</strong>
      <p class="small">${esc(trialText) || '尚未输入画面描述'}</p>
      ${context && Object.keys(context).length ? raw(context, '场景上下文') : ''}</div>`}
    <div class="section-title">相对线上版本变化</div>
    ${fieldsHtml}${delta(p.change)}`;
}

export function flowList(s) {
  const row = f => `<div class="flow-row"><button type="button" class="flow-option ${s.flow.id === f.id ? 'selected' : ''}" data-act="switch" data-id="${f.id}">
      ${icon('canvas', 15)}<span>${esc(f.name)}<small>r${f.rev}</small></span>${s.flow.id === f.id ? icon('check', 15) : ''}</button>
      ${['sample', 'branch', 'jury'].includes(f.id) ? '' : ib('shelf', f.archived ? 'return' : 'folder', f.archived ? '恢复显示' : '收起', `data-id="${f.id}"`, 14)}
    </div>`;
  const saved = s.state.flows.filter(f => f.archived);
  const shelf = saved.length ? `<details class="shelf"><summary>${icon('folder', 14)}已收起 (${saved.length})</summary>${saved.map(row).join('')}</details>` : '';
  return `<div class="flow-picker">
    <header><strong>工作流</strong>${ib('rename', 'pen', '重命名当前工作流', '', 14)}</header>
    <section>${s.state.flows.filter(f => !f.archived).map(row).join('')}${shelf}</section>
    <div class="flow-tools">
      <button type="button" class="plain" data-act="duplicate" title="复制当前画布为新副本">${icon('copy', 13)}副本</button>
      <button type="button" class="plain" data-act="reload" title="读取磁盘或 CLI 的外部更改">${icon('refresh', 13)}刷新</button>
      <button type="button" class="plain" data-act="file" title="导出或导入 JSON 文件">${icon('folder', 13)}导入/导出</button>
      <button type="button" class="plain" data-act="guide" title="查看命令行调用方式">${icon('command', 13)}CLI</button>
    </div>
    <footer>${button('new', 'add', '新建工作流', 'accent')}</footer>
  </div>`;
}

export const templates = {
  'shot-card': ['scene','工作台 · 直出构图','按冻结镜头在本机绘制示意图，零外发'],
  'shot-relay': ['frame','工作台 · 导演与精修','对照导演建议、底稿与精修，零外发'],
  'shot-audit': ['judge','工作台 · 三席受审','合成票据，主线、返修与兜底均核对，零外发'],
  'shot-guided': ['image','工作台 · 引导图与三席受审','真实图像连线接入无字构图，零外发'],
  'shot-model-guide': ['spark','工作台 · 引导图接模型','需自行配置支持底图的模型，核对材料和预算后逐次确认'],
  'scene-reviewed-studio': ['judge','RC1 · 全流程受审','主线、返修与兜底末审。需逐项配置模型和授权。'],
  'scene-adaptive-studio': ['spark', '动态换装多角度 + 分阶锁脸返修', '多槽选图 → 阶段分流 → 力学底稿 → 锁脸精修 → 双席守门与单次返修（推荐）'],
  'scene-relay-jury': ['judge', '异构两段接力 + 分审团', '力学导演 → 底稿生图 → 锁脸精修 → 双席异职守门（支持 lca.scene/1）'],
  'scene-edit': ['spark', '语义场景 · 单步参考编辑', '语义检索选图 → 改写 → 参考图编辑（支持 lca.scene/1）'],
  'scene-local': ['library', '语义场景 · 本机预览', '零外发离线验证选图顺序与视角（支持 lca.scene/1）'],
  model: ['spark', '文生图工作流', '提示词 → 模型生图 → 输出（推荐）'],
  rewrite: ['text', '改写 + 生图', '先用文字模型润色提示词，再交给生图模型'],
  layout: ['tune', '智能选画幅', '上游文字模型自动匹配下游画幅与分辨率'],
  reference: ['library', '参考图编辑', '载入角色或场景参考图，保持一致画风'],
  blank: ['grid', '空白画布', '从空白开始自由搭建节点'],
  sample: ['frame', '离线演示（图书馆）', '零联网本机测试流程'],
  jury: ['judge', '离线三稿盲审', '本机多稿对比与评审演示'],
  branch: ['split', '离线条件分支', '按关键词走不同分支'],
};

export function newForm(type, name, demo=false) {
  const options = Object.entries(templates).filter(([k])=>!demo ||
    ['shot-card','shot-relay','shot-audit','shot-guided','scene-local','blank','sample','jury','branch'].includes(k));
  return `<label class="field"><span>工作流名称</span><input name="name" value="${esc(name)}" maxlength="40" autocomplete="off" autofocus required></label>
    ${type === 'new' ? `<div class="template-options">${options.map(([k, [glyph, label, desc]]) =>
      `<label><input type="radio" name="template" value="${k}" ${k === (demo?'shot-card':'model') ? 'checked' : ''}>
       <span>${icon(glyph, 16)}<b>${label}</b><small>${desc}</small></span></label>`).join('')}</div>` :
      (type === 'duplicate' ? '<p class="small">完整复制当前画布的节点、参数与连线。</p>' : '')}`;
}

export function palette(specs, source, query = '') {
  const needle = query.trim().toLocaleLowerCase(), groups = new Map();
  for (const d of Object.values(specs)) {
    if (needle && ![d.key, d.label, d.description, d.group].join(' ').toLocaleLowerCase().includes(needle)) continue;
    const side = source?.side === 'inputs' ? 'outputs' : 'inputs';
    let matches = source ? d[side].filter(p => p.kind === source.kind) : [null];
    if (source?.side === 'outputs' && ['enum', 'number', 'string', 'bool'].includes(source.kind)) {
      if (d.key === 'Detail') matches = [{key: 'value', label: kinds[source.kind]}];
      if (d.key === 'Generate' && source.kind === 'enum') matches = [{key: 'ratio', label: '画幅'}];
    }
    for (const p of matches) {
      const extra = p && (d[side].length > 1 || p.key === 'ratio') ? ' · ' + p.label : '';
      if (!groups.has(d.group)) groups.set(d.group, []);
      groups.get(d.group).push(`<button type="button" data-act="add-node" class="palette-item" data-kind="${d.key}"
        data-port="${p?.key || ''}" title="${esc(d.description)}">${chip(d)}<span>${esc(d.label + extra)}</span>
        ${d.simulated ? '<span class="sim">本地</span>' : ''}</button>`);
    }
  }
  return [...groups.entries()].map(([label, items]) => `<h4>${esc(label)}</h4>${items.join('')}`).join('') ||
    '<div class="empty-line">没有可连接的节点</div>';
}

function values(obj, run) {
  if (!obj) return '';
  if (obj.kind === 'text') return `<p>${esc(obj.text)}</p>${assetPanel(obj.refs, run.id)}
    ${obj.notes?.length ? `<p class="subtle">${obj.notes.map(esc).join(' · ')}</p>` : ''}`;
  if (obj.kind === 'image') return `<div class="trace-images">${thumb(run.id, obj, '查看大图')}</div>`;
  if (obj.kind === 'batch') return `<div class="trace-images">${obj.items.map((it, i) => thumb(run.id, it, '查看第 ' + (i + 1) + ' 张')).join('')}</div>`;
  if (obj.kind === 'ballots') {
    if (obj.vision && Array.isArray(obj.seats)) {
      return `<div class="votes">${obj.seats.map((seat, idx) => `<details><summary>${esc(seat.seat || ('席位 ' + (idx + 1)))} · ${esc(seat.status)}${seat.rejectAll ? ' · 全拒' : ''}</summary>${
        seat.scores ? Object.entries(seat.scores).map(([al, sc]) =>
          `<p><strong>候选 ${esc(al)} · ${sc} 分</strong><br>${esc(seat.reasons?.[al] || '')}</p>`).join('')
        : `<p class="warn">${esc(seat.error || '未返回有效评分')}</p>`
      }</details>`).join('')}</div>`;
    }
    return `<div class="votes">${(obj.panel || []).map(seat => `<details><summary>第 ${seat.seat} 席 · ${seat.rows.length} 票</summary>${
      seat.rows.map(v => `<p><strong>#${seat.assignments[v.alias] + 1} · ${v.score} 分</strong><br>${esc(v.reason)}</p>`).join('')
    }</details>`).join('')}</div>`;
  }
  if (['enum', 'number', 'string', 'bool'].includes(obj.kind)) return `<p>${kinds[obj.kind]} · ${esc(obj.value ?? '未提供')}</p>`;
  if (obj.kind === 'skipped') return `<p>未命中此分支，已跳过。</p>`;
  return `<p>${esc(obj.reason || '')}</p>`;
}

export function raw(obj, label = '查看原始数据') {
  return `<details class="raw"><summary>${esc(label)}</summary><pre>${esc(JSON.stringify(obj, null, 2))}</pre></details>`;
}

function selectionTable(step, run) {
  const decision = step.detail?.decision, batch = step.inputs?.ballots?.batch;
  if (short(step.type) === 'Pick') {
    return `<div class="section-title">按序选片</div><p class="small">选取第 ${step.data.index} 稿</p>`;
  }
  if (!decision || !batch || !Array.isArray(decision.results)) return '';
  return `<div class="section-title">评审结果 · 阈值 ${decision.threshold} 分</div>
    <div class="decisions" data-step="${esc(step.id)}">${decision.results.map(r =>
      `<article>${thumb(run.id, batch.items[r.index - 1], '查看第 ' + r.index + ' 稿')}<div>
        <strong>#${r.index} · ${r.score} 分</strong>
        <span class="tag ${decision.winner === r.index ? 'green' : ''}">${decision.winner === r.index ? '入选' : '未入选'}</span>
        <p>${esc(r.decision)}</p></div></article>`).join('')}</div>`;
}

function stepRow(s, step, run, i, solo = false) {
  const spec = s.specs[step.type], title = spec?.label || step.id;
  const meta = step.status === 'completed' ? '完成' : step.status === 'skipped' ? '跳过' : '失败';
  const details = step.detail || {}, outs = Object.entries(step.outputs || {});
  const main = step.outputs?.[details.selected] || outs[0]?.[1];
  return `<details class="step" ${solo || step.status === 'failed' ? 'open' : ''}>
    <summary>${icon('next', 14)}<b>${esc(title)}</b>
      <small>${meta} · ${(step.ms / 1000).toFixed(2)}s</small></summary>
    <div class="step-body">${step.error ? cherryError({message: step.error, node: step.id}) : ''}
      ${outs.length > 1 ? outs.map(([port, val]) =>
        `<div class="trace-port" data-port="${esc(port)}"><b>${esc(port)}</b>${values(val, run)}</div>`
      ).join('') : values(main, run)}
      ${raw({inputs: step.inputs, outputs: step.outputs, detail: step.detail}, '步骤详情 JSON')}</div>
    </details>`;
}

function stateBadge(r) {
  const cls = r.state === 'delivered' ? 'green' : r.pending ? 'cyan' : r.state === 'partial' ? 'cyan' : r.state === 'unknown' ? 'warn' : 'bad';
  const g = r.state === 'delivered' ? 'check' : r.pending ? 'spin' : r.state === 'partial' ? 'pin' : 'warn';
  return `<span class="tag ${cls}">${icon(g, 11)}${states[r.state] || r.state}</span>`;
}

const idAttr = id => `data-job="${id}"`;

export function runRows(runs, selected, releases) {
  if (!runs.length) return '<p class="empty-line">暂无创作记录</p>';
  return runs.map(r => `<button type="button" class="run-item ${r.id === selected ? 'selected' : ''}" data-act="history-open" data-job="${r.id}">
    <div class="run-thumb">${r.ready ? `<img alt="" data-src="/api/runs/${r.id}/image">` : icon(r.pending ? 'spin' : r.state === 'partial' ? 'text' : 'warn', 18)}</div>
    <div class="run-body">
      <div class="inline" style="justify-content:space-between;gap:6px">
        <span class="run-source">${esc(r.flowName)}</span>
        ${stateBadge(r)}
      </div>
      <p>${esc(r.request)}</p>
      <div class="row-time"><span>${modes[r.mode] || r.mode}${r.release ? ' · ' + r.release : ''}</span><span>${stamp(r.created)}</span></div>
    </div>
  </button>`).join('');
}

export function runDetail(s, r, proof='') {
  const recount = r.canReview && !r.reviewBatches?.length ?
    `<div class="inline push">${button('review', 'judge', '重评', 'soft mini', idAttr(r.id))}${button('aggregate', 'select', '改汇总', 'soft mini', idAttr(r.id))}</div>` : '';
  const choices = (r.trace || []).filter(t => t.status === 'completed' && (t.detail?.decision || short(t.type) === 'Pick'));
  const totalMs = (r.trace || []).reduce((acc, t) => acc + (t.ms || 0), 0);
  const byState = new Map();
  for(const a of r.actions || []){
    const label=({confirmed:'已完成',released:'未发送',unknown:'待核对',acknowledged:'已核销',
      rejected:'被拒绝',reserved:'预留',sending:'请求中',expired:'已过期',revoked:'已撤销'})[a.state] || '状态未知';
    if(!byState.has(label))byState.set(label,new Set());
    byState.get(label).add(a.spec?.model||a.node||'未命名模型');
  }
  const modelsUsed=[...byState].map(([state,names])=>`<span>${state} <b>${esc([...names].join('、'))}</b></span>`).join('');
  const canRestore = ['preview', 'step'].includes(r.mode) && !r.pending && s.state.flows.some(f => f.id === r.flow && f.rev === r.rev);

  return `<div class="detail-shell">
    <div class="inline detail-head">
      <div>
        <div class="eyebrow">${modes[r.mode] || r.mode}${r.release ? ' · ' + r.release : ''} · ${stamp(r.created)}</div>
        <h2>${esc(r.flowName || r.flow)} ${stateBadge(r)}</h2>
      </div>
      <div class="inline push">
        ${button('retry', 'play', r.sceneBinding?'打开原镜头':'用此词再画', 'soft', idAttr(r.id))}
        ${canRestore ? button('restore-trial', 'back', '回到原草稿', 'soft', idAttr(r.id)) : button('branch-copy', 'canvas', '另存为新草稿', 'soft', idAttr(r.id))}
        ${r.ready ? button('download', 'download', '下载 PNG', 'accent', idAttr(r.id)) : ''}
      </div>
    </div>

    ${r.ready ? `<div class="history-art">${thumb(r.id, {}, '点击放大原图')}</div>
      <div class="art-strip">
        <span><b>${sizeOf(r)}</b> · PNG</span>
        ${modelsUsed || '<span>本机处理</span>'}
        <span>步骤累计 <b>${(totalMs / 1000).toFixed(2)}s</b></span>
        ${recount}
      </div>` : recount}

    ${r.pending ? `<div class="notice">${icon('spin', 15)} 正在生成中 · ${esc(r.step || '准备中')}</div>` : ''}
    ${r.error ? cherryError({message: r.error, code: r.code, node: r.errorNode}) : ''}

    ${r.sceneBinding?'':`<p class="run-text">${esc(r.request)}</p>`}
    ${proof}
    ${r.orderResolution ? `<div class="resolve-box">${semantic.renderResolutionCard(r.orderResolution)}</div>` : ''}
    ${Object.keys(r.context || {}).length ? raw(r.context, '场景上下文') : ''}
    ${r.parent ? button('history-open', 'back', '查看来源记录', 'plain', idAttr(r.parent)) : ''}
    ${choices.map(step => selectionTable(step, r)).join('')}

    ${models.actions(r)}

    <details class="raw" style="margin-top:20px">
      <summary>执行步骤与审计回执（${(r.trace || []).length} 步 · ${hex(r.id)}）</summary>
      <div class="trace" style="margin-top:10px">${(r.trace || []).map((step, i) => stepRow(s, step, r, i)).join('')}</div>
      <div class="meta-info">
        <span>运行 ID</span><code>${r.id}</code>
        <span>来源工作流</span><code>${r.flow} · r${r.rev}</code>
        ${r.sha256 ? `<span>图片 SHA-256</span><code>${r.sha256}</code>` : ''}
      </div>
      ${raw({graph: r.graph, receipt: r.receipt}, '冻结工作流 JSON')}
    </details>
  </div>`;
}

export function versions(s) {
  const state = s.state, activeId = state.active;
  const activeVer = state.releases.find(x => x.id === activeId);
  return `<article class="versions-body">
    <div class="inline page-head">
      <div><div class="eyebrow">外部调用入口</div><h1>版本与回滚</h1></div>
      ${button('guide', 'command', '查看 API / CLI', 'soft push')}
    </div>
    <section class="live-card">
      <div>
        <b>${icon('check', 17)} ${esc(activeId)} 正在线上运行 (epoch #${state.epoch})</b>
        <p>${esc(activeVer?.name || '')} · ${state.capabilities?.target?.mode === 'external' ? '外发模型模式 (external)' : '本机零外发模式 (local)'} · 格式 ${esc((state.capabilities?.schemas || ['legacy']).join(' / '))}</p>
        <p class="small">版本 Atelier ${esc(state.version)} · 工作区 ID <code>${esc(state.workspaceId || '')}</code></p>
      </div>
      <code>POST ${location.origin}/v1/renders</code>
    </section>
    <p class="subtle">在画布里修改草稿不会影响线上版本。点顶部「发布」可将最新草稿上线，随时可一键切回旧版。</p>
    <div class="section-title">历史发布版本</div>
    <div class="versions-table">${state.releases.map(v => {
      const isLive = v.id === activeId;
      const isOlder = activeVer && v.seq < activeVer.seq;
      return `<section>
        <div class="version-num">${esc(v.id)}</div>
        <div class="version-name">
          <b>${esc(v.name)}</b>
          <small>${v.external ? '模型工作流' : '本地离线'} · r${v.rev} · ${stamp(v.created)}</small>
        </div>
        <div class="inline push">
          ${v.probe ? button('branch-copy', 'copy', '另存草稿', 'plain', idAttr(v.probe)) : ''}
          ${v.probe ? button('history-open', 'eye', '查看样图', 'plain', idAttr(v.probe)) : ''}
          ${isLive ? `<span class="tag green">${icon('check', 11)}当前线上</span>`
            : button('activate', 'reset', isOlder ? '回滚至此版' : '切换至此版', 'soft', `data-id="${v.id}"`)}
        </div>
      </section>`;
    }).join('')}</div>
    ${state.routes?.length ? `<div class="section-title">切换记录</div>${state.routes.slice(0, 12).map(r => `<div class="route-event">
      <span>${esc(r.previous || '首次发布')} ${icon('arrow', 13)} <b>${esc(r.release)}</b></span>
      <span>${r.action === 'publish' ? '发布上线' : '切换版本'}</span>
      <small>${stamp(r.created)}</small></div>`).join('')}` : ''}
  </article>`;
}
