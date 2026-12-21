// Structured field contracts, dynamic port shapes, and downstream capability sync.
import {icon, esc, byId as $, short, kinds} from './icons.js';

const button = (action, title, attrs = '', glyph = 'add') =>
  `<button type="button" class="soft mini" data-act="${action}" ${attrs}>${icon(glyph, 14)}${esc(title)}</button>`;
const typeOptions = {text: '长文本提示词', string: '文字', enum: '枚举', bool: '布尔', number: '数值'};
const portName = item => 'f_' + item.id;
const pick = (list, id) => list.find(o => o.id === id);
const choice = (id, name, value) => `<option value="${esc(id)}" ${value === id ? 'selected' : ''}>${esc(name)}</option>`;

export function outputs(node) {
  if (!['LLM', 'FixedText'].includes(short(node.type))) return [];
  const data = node.data;
  if (data.field === 'layout') return [{id: 'ratio', name: 'aspect_ratio', type: 'enum', required: true}];
  if (data.field !== 'custom' || !data.structure) return [];
  try {
    const items = JSON.parse(data.structure);
    return Array.isArray(items) ? items.filter(item => item && typeof item.id === 'string' &&
      /^[A-Za-z][A-Za-z0-9_]{0,23}$/.test(item.id) && Object.hasOwn(typeOptions, item.type)) : [];
  } catch { return []; }
}

export function specification(s, node) {
  const base = s.specs[node.type], d = node.data || {};
  const hasEdgeIn = port => s.flow?.graph?.edges?.some(e => e.target === node.id && e.targetHandle === port);
  const hasEdgeOut = port => s.flow?.graph?.edges?.some(e => e.source === node.id && e.sourceHandle === port);
  if (base.key === 'Module') {
    try {
      const parsed = d.interfaceJson ? JSON.parse(d.interfaceJson) : {inputs: [], outputs: []};
      return {
        ...base,
        inputs: Array.isArray(parsed.inputs) ? parsed.inputs : [],
        outputs: Array.isArray(parsed.outputs) ? parsed.outputs : [],
      };
    } catch {
      return {...base, inputs: [], outputs: []};
    }
  }
  if (['LLM', 'FixedText'].includes(base.key)) {
    const extra = outputs(node).map(item => ({
      key: portName(item), label: item.name + (item.required ? '' : '?'), kind: item.type,
    }));
    const inputs = [...base.inputs];
    if (base.key === 'LLM') {
      if (d.useRefs || hasEdgeIn('refs')) inputs.push({key: 'refs', label: '参考图', kind: 'refs'});
      if (d.useImage || hasEdgeIn('image')) inputs.push({key: 'image', label: '输入图像', kind: 'image'});
    }
    if (extra.length || inputs.length !== base.inputs.length) {
      return {...base, inputs, outputs: [...base.outputs, ...extra]};
    }
  } else if (base.key === 'Materials') {
    if (d.emitRefs || hasEdgeOut('refs')) {
      return {...base, outputs: [...base.outputs, {key: 'refs', label: '有序参考', kind: 'refs'}]};
    }
  } else if (base.key === 'RefsSelect') {
    const useText = d.useText !== false;
    const inputs = [...base.inputs];
    const outputsList = [...base.outputs];
    if (useText || hasEdgeIn('text')) inputs.push({key: 'text', label: '原镜头说明', kind: 'text'});
    if (useText || hasEdgeOut('text')) outputsList.push({key: 'text', label: '同步镜头说明', kind: 'text'});
    return {...base, inputs, outputs: outputsList};
  } else if (['ShotPaint','ShotGuided'].includes(base.key) && (d.addBrief || hasEdgeIn('brief'))) {
    return {...base, inputs: [...base.inputs, {key:'brief', label:'绘制简报', kind:'text'}]};
  } else if (base.key === 'PromptFormat') {
    const cnt = Math.min(4, Math.max(1, Number(d.slotCount || 2)));
    const slots = [1, 2, 3, 4].map(i => ({key: 'in' + i, label: '文本 ' + i, kind: 'text'}));
    return {...base, inputs: slots.slice(0, cnt)};
  } else if (base.key === 'Generate') {
    const inputs = [...base.inputs];
    if (d.useDraft || hasEdgeIn('draft')) inputs.push({key: 'draft', label: '上游底图', kind: 'image'});
    if (d.useMask || hasEdgeIn('mask')) inputs.push({key: 'mask', label: '重绘遮罩', kind: 'image'});
    if (d.refMode === 'port' || hasEdgeIn('refs')) inputs.push({key: 'refs', label: '有序参考', kind: 'refs'});
    if (d.aspect_ratio === 'upstream' || hasEdgeIn('ratio')) inputs.push({key: 'ratio', label: '画幅', kind: 'enum'});
    if (inputs.length !== base.inputs.length) return {...base, inputs};
  } else if (base.key === 'ImageComposite') {
    const inputs = [...base.inputs];
    if (d.useMask !== false || hasEdgeIn('mask')) inputs.push({key: 'mask', label: '保护遮罩', kind: 'image'});
    return {...base, inputs};
  } else if (base.key === 'ImageGrid') {
    if (d.sourceMode === 'refs') return {...base, inputs: [{key: 'refs', label: '有序参考', kind: 'refs'}]};
    const cnt = Math.min(4, Math.max(2, Number(d.count || 2)));
    const allPorts = [
      {key: 'first', label: '图一', kind: 'image'},
      {key: 'second', label: '图二', kind: 'image'},
      {key: 'third', label: '图三', kind: 'image'},
      {key: 'fourth', label: '图四', kind: 'image'},
    ];
    return {...base, inputs: allPorts.slice(0, cnt)};
  } else if (base.key === 'Pair') {
    const cnt = Math.min(4, Math.max(1, Number(d.count || 2)));
    const allPorts = [
      {key: 'first', label: '图一', kind: 'image'},
      {key: 'second', label: '图二', kind: 'image'},
      {key: 'third', label: '图三', kind: 'image'},
      {key: 'fourth', label: '图四', kind: 'image'},
    ];
    return {...base, inputs: allPorts.slice(0, cnt)};
  } else if (base.key === 'VisionJudge') {
    const inputs = [...base.inputs];
    if (d.usePrompt || hasEdgeIn('text')) inputs.push({key: 'text', label: '题面约束', kind: 'text'});
    if (d.useRefs || hasEdgeIn('refs')) inputs.push({key: 'refs', label: '参考对照', kind: 'refs'});
    if (inputs.length !== base.inputs.length) return {...base, inputs};
  } else if (base.key === 'BoundedRepair') {
    const inputs = [...base.inputs];
    if (d.useRefs !== false || hasEdgeIn('refs')) inputs.push({key: 'refs', label: '参考对照', kind: 'refs'});
    const outputs = [...base.outputs];
    if (d.emitFallbackText || hasEdgeOut('fallbackText')) outputs.push({key:'fallbackText',label:'重画缺陷',kind:'text'});
    return {...base, inputs, outputs};
  } else if (base.key === 'Detail') {
    return {...base, inputs: base.inputs.map(p => p.key === 'value' ? {...p, kind: d.valueType} : p)};
  }
  return base;
}

export function displaced(s, node, data) {
  const next = {...node, data: {...node.data, ...data}};
  const info = specification(s, next);
  const previous = specification(s, node);
  return s.flow.graph.edges.filter(e => {
    if (e.source !== node.id && e.target !== node.id) return false;
    const out = e.source === node.id, side = out ? 'outputs' : 'inputs', key = out ? e.sourceHandle : e.targetHandle;
    const a = previous[side].find(p => p.key === key), b = info[side].find(p => p.key === key);
    if (out && e.targetHandle === 'ratio' && !outputs(next).find(item => portName(item) === key)?.required) return true;
    return !a || !b || b.kind !== a.kind;
  });
}

export function lossMessage(wires) {
  if (!wires.length) return '';
  return `<div class="notice">将断开 ${wires.length} 条不再匹配的连线：${wires.map(e =>
    `<code>${esc(e.source)}.${esc(e.sourceHandle)} → ${esc(e.target)}.${esc(e.targetHandle)}</code>`).join('、')}</div>`;
}

export function trimEdges(graph, wires) {
  if (!wires.length) return;
  graph.edges = graph.edges.filter(e => !wires.some(old => old.id === e.id));
}

export function frameRules() { return []; }
export function frameIssue() { return null; }

function modelFor(s, node) {
  const reg = s.reg;
  if (!reg) return null;
  if (node.data.model) return pick(reg.models, node.data.model);
  if (node.data.preset) {
    const p = pick(reg.presets, node.data.preset);
    return p ? pick(reg.models, p.model) : null;
  }
  return null;
}

function commonRatios(s, node, row) {
  const model = modelFor(s, node);
  const range = model?.aspect_ratios || s.reg?.definitions?.['gemini-v1beta/1']?.aspect_ratios || [];
  const valid = range.filter(Boolean);
  return row.options ? valid.filter(v => row.options.includes(v)) : valid;
}

export function wireIssue(s, from, to) {
  if (to.handle !== 'ratio') return '';
  const target = pick(s.flow.graph.nodes, to.which);
  if (!target || short(target.type) !== 'Generate') return '';
  const node = pick(s.flow.graph.nodes, from.which);
  const row = node && outputs(node).find(r => portName(r) === from.handle);
  if (!row?.required || row.type !== 'enum') return '画幅端口需连接必填的枚举字段。';
  return '';
}

export function ratioMismatch(s, node) {
  const wire = s.flow.graph.edges.find(e => e.target === node.id && e.targetHandle === 'ratio');
  const source = wire && pick(s.flow.graph.nodes, wire.source);
  const row = source && outputs(source).find(r => portName(r) === wire.sourceHandle);
  return row && !commonRatios(s, node, row).length ? wire.source + '.' + wire.sourceHandle : '';
}

export function field(s, n, f) {
  const k = f.key, value = n.data[k] ?? '';
  if (k === 'skill') {
    const list = s.reg?.skills || [], missing = value && !pick(list, value);
    return `<label class="field"><span>绘图 Skill</span>
      <select id="p-skill" name="skill" data-field="skill">
        ${choice('', '不使用', value)}${missing ? choice(value, '已删除 · ' + value, value) : ''}
        ${list.filter(i => i.enabled || i.id === value).map(item =>
          choice(item.id, item.name + (item.enabled ? '' : '（已停用）'), value)).join('')}
      </select></label>`;
  }
  if (short(n.type) === 'Module' && k === 'moduleId') {
    const list = s.reg?.custom_modules || [];
    const missing = value && !pick(list, value);
    return `<label class="field"><span>自定义模块</span>
      <select id="p-moduleId" name="moduleId" data-field="moduleId">
        ${choice('', list.length ? '选择已保存模块…' : '暂无自定义模块（选中节点可一键封装）', value)}
        ${missing ? choice(value, '未找到 · ' + value, value) : ''}
        ${list.map(m => choice(m.id, `${m.name} (${m.id}@r${m.rev})`, value)).join('')}
      </select></label>`;
  }
  if (k === 'structure' || k === 'pinnedAction' || k === 'pinnedHash' ||
      (short(n.type) === 'Module' && k === 'interfaceJson') ||
      (short(n.type) === 'FixedText' && k === 'field')) {
    return `<input type="hidden" name="${k}" value="${esc(value)}" data-field="${k}" id="p-${k}">`;
  }
  if (k === 'contextKeys') {
    const active = new Set(String(value).split(',').map(x => x.trim()).filter(Boolean));
    const known = [
      ['place', '地点'], ['observer', '观察者'], ['subject', '主体'],
      ['encounter', '相遇次数'], ['outfit', '服装'],
    ];
    for (const extra of Object.keys(s.context || {})) {
      if (!known.some(([key]) => key === extra)) known.push([extra, extra]);
    }
    return `<div class="field"><span>附带场景上下文</span>
      <input type="hidden" name="contextKeys" id="p-contextKeys" value="${esc(value)}" data-field="contextKeys">
      <div class="ctx-chips">${known.map(([key, label]) =>
        `<button type="button" class="ctx-chip ${active.has(key) ? 'on' : ''}" data-act="toggle-ctx" data-key="${esc(key)}">${esc(label)} <small>${esc(key)}</small></button>`
      ).join('')}</div></div>`;
  }
  if (k === 'readDownstream') {
    return `<label class="opt-in">
      <input type="checkbox" id="p-${k}" name="${k}" data-field="${k}" ${value ? 'checked' : ''}>
      <span>同步下游图像模型能力（画幅 / 分辨率）</span></label>`;
  }
  return null;
}

function badges(items) {
  const rows = [{id: 'text', name: 'prompt', type: 'text', required: true}, ...items];
  return `<div class="field-badges">${rows.map(item => `<div>
    <span class="kind ${item.type}"></span><b>${esc(item.name)}</b><small>${kinds[item.type]}${item.required ? '' : ' · 可选'}</small>
  </div>`).join('')}</div>`;
}

export function panel(s, node) {
  const type = short(node.type), d = node.data, parts = [];
  if (['LLM', 'FixedText'].includes(type) && ['layout', 'custom'].includes(d.field)) {
    const items = outputs(node);
    parts.push(`<div class="contract-box">
      <div class="inline"><strong>输出端口</strong>
        ${type === 'LLM' ? button('contract-edit', '编辑字段', `data-id="${node.id}"`, 'pen') : ''}</div>
      ${badges(items)}</div>`);
  }
  if (type === 'Generate' && d.aspect_ratio === 'upstream') {
    const link = s.flow.graph.edges.find(e => e.target === node.id && e.targetHandle === 'ratio');
    const llms = s.flow.graph.nodes.filter(n => ['LLM', 'FixedText'].includes(short(n.type)));
    const options = llms.flatMap(src => outputs(src).filter(r => r.type === 'enum' && r.required)
      .map(item => ({src, item})));
    parts.push(`<div class="contract-box"><strong>动态画幅来源</strong>
      ${link ? `<small>已绑定 ${esc(link.source)} → ${esc(link.sourceHandle.replace(/^f_/, ''))}</small>` :
        options.length ? options.map(({src, item}) => button('contract-link', `连接 ${item.name}`,
          `data-source="${src.id}" data-port="${portName(item)}" data-id="${node.id}"`, 'link')).join('') :
          '<small>将上游 LLM 的输出格式设为「提示词 + 画幅」即可连线绑定。</small>'}
      </div>`);
  }
  return parts.join('');
}

function schemaEditor(ui, node) {
  const {s, modal, commit, edited} = ui;
  let items = outputs(node).map(item => ({...item}));
  const originals = new Set(items.map(item => item.id));
  if (!items.length) items = [{id: 'ratio', name: 'aspect_ratio', type: 'enum', required: true}];
  const ratios = s.reg?.definitions?.['gemini-v1beta/1']?.aspect_ratios?.filter(Boolean);
  for (const row of items) if (row.type === 'enum' && !row.options) row.options = ratios || ['1:1', '3:4', '16:9'];
  const build = () => ({field: 'custom', structure: JSON.stringify(items)});
  modal('自定义输出字段',
    `<p class="small">默认包含必填文本 <code>prompt</code>，可增补 1–6 个结构化字段。</p>
    <div id="schema-items"></div>
    <div class="inline"><button id="more-field" type="button" class="soft">${icon('add', 15)}添加字段</button><small id="schema-count"></small></div>
    <div id="schema-impact"></div>`,
    '保存字段', async () => {
      const data = build(), lost = displaced(s, node, data);
      const graph = structuredClone(s.flow.graph);
      trimEdges(graph, lost);
      const next = await edited({op: 'set', id: node.id, data}, graph);
      commit(next.graph);
    }, 'provider-edit');
  const pattern = '[A-Za-z][A-Za-z0-9_]{0,23}';
  function update() {
    const data = build();
    $('schema-count').textContent = `${items.length} / 6 字段`;
    $('more-field').disabled = items.length >= 6;
    $('schema-impact').innerHTML = lossMessage(displaced(s, node, data));
  }
  function render() {
    $('schema-items').innerHTML = items.map((item, i) => `<article class="schema-item" data-index="${i}">
      <div class="inline"><strong>字段 ${i + 1}</strong>
        <button type="button" class="plain mini" data-remove="${i}" ${items.length === 1 ? 'disabled' : ''}>${icon('trash', 13)}移除</button></div>
      <div class="cfg-pair">
        <label class="field"><span>字段名 (JSON 键)</span><input name="name${i}" data-prop="name" required
          pattern="${pattern}" maxlength="24" value="${esc(item.name)}"></label>
        <label class="field"><span>类型</span>
          <select name="type${i}" data-prop="type">${Object.entries(typeOptions).map(([key, v]) => choice(key, v, item.type)).join('')}</select>
        </label>
      </div>
      <label class="opt-in"><input type="checkbox" name="required${i}" data-prop="required" ${item.required ? 'checked' : ''}><span>必填字段</span></label>
      ${item.type === 'enum' ? `<label class="field"><span>可选枚举（每行一项）</span>
        <textarea name="options${i}" data-prop="options" rows="3" required>${esc((item.options || []).join('\n'))}</textarea></label>` : ''}
      </article>`).join('');
    update();
  }
  $('schema-items').oninput = e => {
    const key = e.target.dataset.prop;
    if (!key) return;
    const index = Number(e.target.closest('[data-index]').dataset.index);
    const row = items[index];
    row[key] = key === 'required' ? e.target.checked : key === 'options' ? e.target.value.split('\n').map(x => x.trim()).filter(Boolean) : e.target.value;
    if (key === 'name' && !originals.has(row.id)) row.id = row.name;
    if (key === 'type') {
      if (row.type === 'enum') row.options = ['1:1', '3:4', '16:9'];
      else delete row.options;
      render();
    } else update();
  };
  $('schema-items').onclick = e => {
    const remove = e.target.closest('[data-remove]');
    if (!remove || items.length <= 1) return;
    items.splice(Number(remove.dataset.remove), 1);
    render();
  };
  $('more-field').onclick = () => {
    if (items.length >= 6) return;
    let n = 1;
    while (items.some(r => [r.id, r.name].includes('field' + n)) || originals.has('field' + n)) n++;
    items.push({id: 'field' + n, name: 'field' + n, type: 'string', required: true});
    render();
  };
  render();
}

export function select(ui, fieldEl) {
  const {s, board, commit} = ui;
  const node = board.node(fieldEl.form.dataset.key), type = short(node.type), key = fieldEl.dataset.field;
  const next = fieldEl.type === 'checkbox' ? fieldEl.checked
    : fieldEl.type === 'number' ? fieldEl.valueAsNumber : fieldEl.value;
  const old = node.data[key];
  const portKeys = new Set([
    'useDraft', 'useMask', 'refMode', 'useRefs', 'useImage', 'useText',
    'emitRefs', 'usePrompt', 'slotCount', 'count', 'sourceMode', 'moduleId',
  ]);
  const shape = (key === 'field' && type === 'LLM') || (key === 'valueType' && type === 'Detail') ||
    (key === 'aspect_ratio' && (next === 'upstream' || old === 'upstream')) ||
    portKeys.has(key);
  if (!shape || next === old || (typeof next === 'number' && Number.isNaN(next))) return false;
  if (key === 'field' && next === 'custom') {
    fieldEl.value = old;
    schemaEditor(ui, node);
    return true;
  }
  const patch = {[key]: next};
  if (key === 'field' && 'structure' in node.data) patch.structure = '';
  if (type === 'Module' && key === 'moduleId') {
    const mod = pick(s.reg?.custom_modules || [], next);
    patch.interfaceJson = mod ? JSON.stringify({
      inputs: (mod.inputs || []).map(p => ({key: p.port, kind: p.kind, label: p.label || p.port})),
      outputs: (mod.outputs || []).map(p => ({key: p.port, kind: p.kind, label: p.label || p.port})),
    }) : '';
  }
  const lost = displaced(s, node, patch);
  const graph = structuredClone(s.flow.graph);
  trimEdges(graph, lost);
  Object.assign(pick(graph.nodes, node.id).data, patch);
  commit(graph);
  return true;
}

export async function handle(ui, name, el) {
  const {board, edited, commit} = ui;
  if (name === 'contract-edit') return schemaEditor(ui, board.node(el.dataset.id));
  if (name === 'contract-link') {
    const result = await edited({
      op: 'connect', source: el.dataset.source, sourceHandle: el.dataset.port,
      target: el.dataset.id, targetHandle: 'ratio',
    });
    commit(result.graph);
  }
}

export function matches(node, record) {
  if (node.data.field !== record.field) return false;
  if (record.field !== 'custom') return true;
  const rows = outputs(node);
  return rows.length === record.schema?.length && rows.every((row, i) => {
    const source = record.schema[i];
    return ['id', 'name', 'type', 'required'].every(k => row[k] === source[k]) &&
      JSON.stringify(row.options) === JSON.stringify(source.options);
  });
}

export function result(record) {
  if (!record?.schema?.length) return '';
  return `<div class="typed-results">${record.schema.map(row => {
    const value = record.values?.[row.id];
    return `<div><small><span class="kind ${row.type}"></span> ${esc(row.name)}</small>
      <strong>${esc(value ?? '—')}</strong></div>`;
  }).join('')}</div>`;
}

function downstream(policy) {
  const labels = {aspect_ratio: '画幅', image_size: '分辨率', size: '尺寸', quality: '质量'};
  const rows = Object.entries(policy.fields || {}).map(([key, f]) => {
    const val = f.locked ? (f.omitted ? '默认' : f.value) : (f.allowed || []).join(' / ');
    return `<div><small>${labels[key] || esc(key)} · ${f.locked ? '固定' : '动态'}</small><strong>${esc(val)}</strong></div>`;
  }).join('');
  return `<div class="contract-box">
    <strong>同步下游模型：${esc(policy.model || '')}</strong>
    <div class="param-sources">${rows}</div></div>`;
}

export function outbound(a) {
  const parts = [];
  if (a.skill) {
    parts.push(`<details class="cfg-meta"><summary>Skill · ${esc(a.skill.name)}</summary><pre>${esc(a.skill.content)}</pre></details>`);
  }
  if (a.downstream) parts.push(downstream(a.downstream));
  if (a.ratioBinding) {
    parts.push(`<small class="cfg-sub">画幅来自 ${esc(a.ratioBinding.node)}（允许 ${esc(a.ratioBinding.allowed.join(' / '))}）</small>`);
  }
  return parts.join('');
}
