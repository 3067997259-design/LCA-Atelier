// Darkroom studio canvas: adaptive cards, inline controls, geometric ports, wire bubbles, drop-to-add.
import {byId as $, icon, ib, esc, short, fieldValue, kinds, sizeOf, modes} from './icons.js';
import {bindNode, enabledModels, paramLine} from './models.js';
import {outputs, specification, wireIssue} from './contract.js';

import {bend, wireRouter} from './wires.js';

const W = 216, H = 196;
const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
const point = n => n.ui_properties.position;
const accent = {
  Generate: 'peach', LLM: 'violet', Materials: 'sky', FixedText: 'mint', Detail: 'sky',
  Request: 'mint', Output: 'peach', Card: 'peach', Frame: 'violet', Judge: 'sky',
  Select: 'sky', Signature: 'peach', Pair: 'sky', Pick: 'sky', Tone: 'violet',
  Agent: 'peach', Paint: 'peach', References: 'mint', Switch: 'mint', Merge: 'violet',
  ShotDirector:'violet', ShotPaint:'peach', ShotFinish:'peach', ShotGuided:'peach',
  ShotGuide:'sky', BlindAnonymize:'sky', VisionJudge:'violet', VisionAggregate:'sky', BoundedRepair:'sky',
};
export const swatches = {paper: '#f6ebd6', ink: '#192337', coral: '#e06a55', jade: '#295952'};

export function chip(def) {
  return `<span class="glyph ${accent[def.key] || 'mint'}">${icon(def.icon, 15)}</span>`;
}

export function colors(n) {
  return `<div class="swatches">${Object.entries(swatches).map(([k, c], i) =>
    `<button type="button" class="swatch ${k === n.data.color ? 'chosen' : ''}" data-color="${k}" data-key="${n.id}" style="--swatch:${c}"
      aria-label="${['米白', '墨蓝', '珊瑚', '松绿'][i]}" title="${['米白', '墨蓝', '珊瑚', '松绿'][i]}">${k === n.data.color ? icon('check', 14) : ''}</button>`).join('')}</div>`;
}

export const thumb = (id, obj, label = '放大图片', extra = '') =>
  `<button type="button" class="thumbnail ${extra}" data-act="view" data-job="${id}" data-sha="${obj.sha256 || ''}"
    aria-label="${esc(label)}" title="${esc(label)}"><img alt="${esc(label)}" data-src="/api/runs/${id}/${obj.sha256 ? 'artifacts/' + obj.sha256 : 'image'}">
    <span class="popicon">${icon('expand', 15)}</span></button>`;

function nodeDims(n, run) {
  const key = short(n.type);
  if (key === 'Output') {
    if (run?.ready && run.width && run.height) {
      const r = run.width / run.height;
      if (r < 0.85) return {w: 272, h: 340};
      if (r > 1.25) return {w: 344, h: 256};
    }
    return {w: 308, h: 292};
  }
  if (key === 'Request') return {w: 256, h: 186};
  if (key === 'Generate') return {w: 248, h: 262};
  if (key === 'LLM') return {w: 252, h: Math.max(226, 78 + 34 * outputs(n).length)};
  if (key === 'Materials') return {w: 236, h: 208};
  return {w: W, h: Math.max(H, 48 + 30 * outputs(n).length)};
}

function geometry(n, run = null) {
  const {w, h} = nodeDims(n, run);
  return {x: point(n).x, y: point(n).y - h / 2, w, h};
}

function offset(size, index, count) {
  const top = 46, usable = Math.max(40, size - top - 34);
  if (count <= 1) return top + usable / 2;
  const gap = Math.min(46, usable / (count - 1));
  return top + usable / 2 + (index - (count - 1) / 2) * gap;
}

const dist = (a, b) => Math.hypot(b.x - a.x, b.y - a.y);

export class Board {
  constructor(s, ui) {
    this.s = s; this.ui = ui;
    this.root = $('surface');
    this.ids = new Set();
    this.edge = '';
    this.mode = 'cursor';
    this.space = false;
    this.tool = null;
    this.scale = 1; this.left = 100; this.top = 260;

    $('edits').innerHTML = ib('undo', 'undo', '撤销 · Ctrl + Z', '', 15) + ib('redo', 'redo', '重做 · Ctrl + Y', '', 15);
    $('rail').innerHTML = ib('palette', 'add', '添加节点 · A', 'id="addBtn"', 20) + '<hr>' +
      ib('pointer', 'cursor', '选择工具 · V', '', 16) + ib('pan', 'hand', '平移画布 · 空格', '', 16) +
      ib('lasso', 'box', '框选工具 · Shift 拖动', '', 16) + '<hr>' +
      ib('layout', 'split', '自动整理布局', '', 16);
    $('zoomTools').innerHTML = ib('zoomOut', 'minus', '缩小', '', 14) +
      '<button type="button" class="plain ratio" data-act="actual" title="恢复 100%">100%</button>' +
      ib('zoomIn', 'add', '放大', '', 14) + '<b class="divider"></b>' + ib('fit', 'fit', '适应画布 · F', '', 14)+
      '<small id="zoomHint" hidden>双击节点放大 · F 返回全览</small>';

    this.setMode('cursor');
    this.root.addEventListener('pointerdown', e => this.start(e));
    this.root.addEventListener('focusin', e => {
      // The native scroll position and the transformed world must not diverge.
      const target = e.target.closest('[data-node]');
      if (target && !this.tool && e.target.matches(':focus-visible')) this.nudgeIntoView(target.dataset.node);
    });
    document.addEventListener('pointermove', e => this.move(e));
    document.addEventListener('pointerup', e => this.end(e));
    document.addEventListener('pointercancel', () => this.resetDrag());
    window.addEventListener('blur', () => { clearTimeout(this.inspectTimer); this.space = false; this.resetDrag(); });
    document.addEventListener('pointerdown', () => clearTimeout(this.inspectTimer), true);
    document.addEventListener('keydown', () => clearTimeout(this.inspectTimer), true);

    this.root.addEventListener('wheel', e => {
      if (e.target.closest('textarea.node-inline-edit')) return;
      e.preventDefault();
      const p = this.local(e);
      this.zoom(this.scale * Math.exp(-clamp(e.deltaY, -160, 160) * .00165), p);
    }, {passive: false});

    this.root.addEventListener('contextmenu', e => {
      e.preventDefault();
      const target = e.target.closest('[data-node]');
      if (target) this.choose([target.dataset.node], true);
      else this.ui.palette(e.clientX, e.clientY, this.toWorld(this.local(e)));
    });
    this.root.addEventListener('dblclick', e => {
      if (e.target.closest('button,[data-edge],textarea,select,input,a')||e.shiftKey||e.altKey||e.metaKey||e.ctrlKey) return;
      const target=e.target.closest('[data-node]');
      if(target){
        if(this.mode==='cursor'&&!this.space)this.focusNode(target.dataset.node);
        return;
      }
      this.ui.palette(e.clientX, e.clientY, this.toWorld(this.local(e)));
    });

    // Drag-and-drop image files onto canvas → instant Materials node
    let dragDepth = 0;
    this.root.addEventListener('dragenter', e => {
      if ([...(e.dataTransfer?.types || [])].includes('Files')) {
        e.preventDefault();
        dragDepth++;
        this.root.classList.add('drag-over');
      }
    });
    this.root.addEventListener('dragover', e => {
      if ([...(e.dataTransfer?.types || [])].includes('Files')) {
        e.preventDefault();
        e.dataTransfer.dropEffect = 'copy';
      }
    });
    this.root.addEventListener('dragleave', () => {
      dragDepth = Math.max(0, dragDepth - 1);
      if (!dragDepth) this.root.classList.remove('drag-over');
    });
    this.root.addEventListener('drop', e => {
      e.preventDefault();
      dragDepth = 0;
      this.root.classList.remove('drag-over');
      const files = [...(e.dataTransfer?.files || [])].filter(f => /^image\/(png|jpeg|webp)$/i.test(f.type) || /\.(png|jpe?g|webp)$/i.test(f.name));
      if (files.length && this.ui.dropImages) {
        this.ui.dropImages(files, this.toWorld(this.local(e)));
      }
    });

    $('map').addEventListener('pointerdown', e => {
      if (!this.mapBounds) return;
      const r = $('map').getBoundingClientRect(), [x, y, k] = this.mapBounds;
      const pt = {x: x + (e.clientX - r.left) * 170 / r.width / k, y: y + (e.clientY - r.top) * 108 / r.height / k};
      this.center(pt); this.transform();
    });
    new ResizeObserver(() => {
      if (!this.s.flow || this.root.clientWidth === 0) return;
      if (this.autoFit) this.fit();
      else this.map();
    }).observe(this.root);
  }

  get g() { return this.s.flow.graph; }
  get single() { return this.ids.size === 1 ? this.node([...this.ids][0]) : null; }
  node(id) { return this.g.nodes.find(n => n.id === id); }
  def(n) { return specification(this.s, n); }
  box(n) { return geometry(n, this.s.run); }
  local(e) { const rect = this.root.getBoundingClientRect(); return {x: e.clientX - rect.left, y: e.clientY - rect.top}; }
  toWorld(p) { return {x: Math.round((p.x - this.left) / this.scale), y: Math.round((p.y - this.top) / this.scale)}; }
  toScreen(w) {
    const rect = this.root.getBoundingClientRect();
    return {x: rect.left + this.left + w.x * this.scale, y: rect.top + this.top + w.y * this.scale};
  }
  viewport() {
    const w = this.root.clientWidth, h = this.root.clientHeight;
    const aside = !$('inspector').hidden && w > 830 ? $('inspector').offsetWidth + 16 : 0;
    const x = w > 720 ? 74 : 16;
    const top = 36;
    const right = w > 720 ? 32 : 16;
    const bottom = ($('promptBox')?.offsetHeight || 56) + 34;
    return {x, y: top, w: Math.max(180, w - x - right - aside), h: Math.max(130, h - top - bottom)};
  }
  bounds() {
    const coords = this.g.nodes.map(n => this.box(n));
    if (!coords.length) return {x: 0, y: 0, w: 1, h: 1};
    const x = Math.min(...coords.map(b => b.x)), y = Math.min(...coords.map(b => b.y));
    return {x, y, w: Math.max(...coords.map(b => b.x + b.w)) - x, h: Math.max(...coords.map(b => b.y + b.h)) - y};
  }
  center(p) {
    const v = this.viewport();
    this.left = v.x + v.w / 2 - p.x * this.scale; this.top = v.y + v.h / 2 - p.y * this.scale;
  }
  revealIfEmpty() {
    const v = this.viewport();
    if (!this.g.nodes.some(n => {
      const b = this.box(n);
      const x = this.left + (b.x + b.w / 2) * this.scale, y = this.top + (b.y + 22) * this.scale;
      return x >= v.x && x <= v.x + v.w && y >= v.y && y <= v.y + v.h;
    })) this.fit();
  }
  fit() {
    if (!this.s.flow || !this.root.clientWidth) return;
    const v = this.viewport(), b = this.bounds();
    this.scale = this.g.nodes.length ? Math.min((v.w - 32) / b.w, (v.h - 24) / b.h, 1.18) : 1;
    this.center({x: b.x + b.w / 2, y: b.y + b.h / 2});
    this.autoFit = true;
    this.transform();
  }
  zoom(value, anchor) {
    const scale = clamp(value, Math.min(.04, this.scale), 2.1), v = this.viewport();
    anchor ||= {x: v.x + v.w / 2, y: v.y + v.h / 2};
    this.left = anchor.x - (anchor.x - this.left) * scale / this.scale;
    this.top = anchor.y - (anchor.y - this.top) * scale / this.scale;
    this.scale = scale; this.autoFit = false; this.transform();
  }
  nudgeIntoView(id) {
    // Smooth pan ONLY if occluded by inspector or out of viewport; never jolts zoom.
    const n = this.node(id);
    if (!n) return;
    const b = this.box(n), v = this.viewport();
    const x1 = b.x * this.scale + this.left, x2 = (b.x + b.w) * this.scale + this.left;
    const y1 = b.y * this.scale + this.top, y2 = (b.y + b.h) * this.scale + this.top;
    let dx = 0, dy = 0;
    if (x2 > v.x + v.w) dx = (v.x + v.w - 16) - x2;
    else if (x1 < v.x) dx = (v.x + 16) - x1;
    if (y2 > v.y + v.h) dy = (v.y + v.h - 16) - y2;
    else if (y1 < v.y) dy = (v.y + 16) - y1;
    if (dx || dy) {
      this.left += dx; this.top += dy; this.autoFit = false; this.transform();
    }
  }
  locate(id) { this.nudgeIntoView(id); }

  focusNode(id){
    const n=this.node(id);
    if(!n)return;
    this.choose([id],true);
    const b=this.box(n),v=this.viewport();
    this.autoFit=false;
    this.scale=clamp(Math.min((v.w-36)/b.w,(v.h-36)/b.h,1),.08,1);
    this.center({x:b.x+b.w/2,y:b.y+b.h/2});
    this.transform();
    this.root.focus({preventScroll:true});
  }

  transform() {
    $('world').classList.toggle('zoomed-out', this.scale < .6);
    $('world').style.transform = `translate(${this.left}px, ${this.top}px) scale(${this.scale})`;
    this.root.style.backgroundPosition = `${this.left}px ${this.top}px`;
    const dot = this.scale * (this.scale < .62 ? 44 : 24);
    this.root.style.backgroundSize = `${dot}px ${dot}px`;
    $('zoomTools').querySelector('.ratio').textContent = Math.round(this.scale * 100) + '%';
    $('zoomHint').hidden = this.scale>=.6;
    this.updateWireBubble();
    this.map();
  }
  map() {
    if (!this.s.flow || !this.g.nodes.length) { $('map').hidden = true; return; }
    const {x, y, w, h} = this.bounds(), v = this.viewport(), zoom = this.scale;
    const left = (v.x - this.left) / zoom, top = (v.y - this.top) / zoom;
    const k = Math.min(148 / Math.max(w, v.w / zoom), 88 / Math.max(h, v.h / zoom));
    const ox = x + (w - 170 / k) / 2, oy = y + (h - 108 / k) / 2;
    this.mapBounds = [ox, oy, k];
    const box = (p, q, a, b, cls) => `<rect x="${(p - ox) * k}" y="${(q - oy) * k}" width="${a * k}" height="${b * k}" class="${cls}" rx="2"/>`;
    $('map').hidden = false;
    $('map').innerHTML = `<svg viewBox="0 0 170 108">${box(left, top, v.w / zoom, v.h / zoom, 'window')}${this.g.nodes.map(n => {
      const b = this.box(n); return box(b.x, b.y, b.w, b.h, this.ids.has(n.id) ? 'current' : 'block');
    }).join('')}</svg>`;
  }
  setMode(mode) {
    this.mode = mode;
    this.root.dataset.mode = mode;
    for (const [name, type] of [['pointer', 'cursor'], ['pan', 'hand'], ['lasso', 'box']])
      $('rail').querySelector(`[data-act="${name}"]`).classList.toggle('selected', mode === type);
  }
  choose(ids = [], inspector = false, edge = '') {
    clearTimeout(this.inspectTimer);
    this.ids = new Set(ids.filter(id => this.node(id)));
    this.edge = edge;
    this.inspector = !!(this.ids.size && inspector);
    this.paintSelection();
    this.ui.inspect();
    if (this.inspector && this.single) this.nudgeIntoView(this.single.id);
    this.map();
  }
  updateWireBubble() {
    const bubble = $('wireBubble');
    if (!this.edge || !this.s.flow) { bubble.hidden = true; return; }
    const wire = this.g.edges.find(e => e.id === this.edge);
    if (!wire) { bubble.hidden = true; return; }
    const p = this.portPos(this.node(wire.source), 'outputs', wire.sourceHandle);
    const q = this.portPos(this.node(wire.target), 'inputs', wire.targetHandle);
    const path = [...$('lines').children].find(g => g.dataset.edge === this.edge)?.querySelector('.stroke-main');
    const mid = this.toScreen(path ? path.getPointAtLength(path.getTotalLength() / 2) : {x:(p.x+q.x)/2, y:(p.y+q.y)/2});
    const canInsert = this.insertable(wire).length > 0;
    bubble.innerHTML = `${canInsert ? ib('insert', 'add', '在线上插入节点', '', 14) : ''}
      <button type="button" class="ib danger-text" title="断开连线" aria-label="断开连线" data-act="remove">${icon('close', 14)}</button>`;
    bubble.style.left = mid.x + 'px';
    bubble.style.top = mid.y + 'px';
    bubble.hidden = false;
  }
  paintSelection() {
    for (const card of $('nodes').children) card.classList.toggle('chosen', this.ids.has(card.dataset.node));
    for (const line of $('lines').children) {
      line.classList.toggle('chosen', line.dataset.edge === this.edge);
      line.classList.toggle('linked', this.ids.has(line.dataset.from) || this.ids.has(line.dataset.to));
    }
    this.updateWireBubble();
    let html = '';
    if (this.ids.size > 1) {
      html = `<span>已选 ${this.ids.size} 个节点</span><button type="button" data-act="encapsulate">${icon('canvas', 15)}封装为模块</button><button type="button" data-act="replace">${icon('swap', 15)}整段替换</button>
        ${ib('remove', 'trash', '删除选中节点')}${ib('clear', 'close', '取消选择')}`;
    } else if (this.connection) {
      html = `<span>点击另一端兼容端口完成连线</span>${ib('clear', 'close', '取消连线')}`;
    }
    $('selection').innerHTML = html;
  }
  insertable(wire) {
    const src = this.node(wire.source);
    if (!src) return [];
    const kind = this.def(src).outputs.find(p => p.key === wire.sourceHandle)?.kind;
    if (!kind) return [];
    return Object.values(this.s.specs).filter(d => d.inputs.length === 1 && d.outputs.length === 1 &&
      d.inputs[0].kind === kind && d.outputs[0].kind === kind);
  }
  portPos(n, side, key) {
    const entries = this.def(n)[side], b = this.box(n);
    const idx = Math.max(0, entries.findIndex(p => p.key === key));
    return {x: b.x + (side === 'inputs' ? 0 : b.w), y: b.y + offset(b.h, idx, entries.length)};
  }
  renderEdges() {
    const route = wireRouter(this.g.nodes.map(n => ({...this.box(n), id:n.id})));
    const activeTarget = this.s.pending ? this.s.progress : '';
    $('lines').innerHTML = this.g.edges.map(e => {
      const src = this.node(e.source), dst = this.node(e.target);
      if (!src || !dst) return '';
      const p = this.portPos(src, 'outputs', e.sourceHandle);
      const q = this.portPos(dst, 'inputs', e.targetHandle);
      const kind = this.def(src).outputs.find(t => t.key === e.sourceHandle)?.kind || 'text';
      const path = route(e, p, q);
      const isFlowing = activeTarget && e.target === activeTarget;
      return `<g data-edge="${e.id}" data-from="${e.source}" data-to="${e.target}" class="wire ${kind} ${e.id === this.edge ? 'chosen' : ''} ${isFlowing ? 'active' : ''}">
        <title>${esc(this.def(src).label)} → ${esc(this.def(dst).label)} (${kinds[kind] || kind}) · 单击插入或断开</title>
        <path class="stroke-main" d="${path}"/><path class="hit" d="${path}"/></g>`;
    }).join('');
  }
  ports(n, side) {
    const def = this.def(n), b = this.box(n), values = def[side];
    if (def.key === 'Output' && side === 'outputs') return '';
    return values.map((p, j) => {
      const input = side === 'inputs';
      const connected = this.g.edges.some(e => input ? e.target === n.id && e.targetHandle === p.key : e.source === n.id && e.sourceHandle === p.key);
      const showTag = values.length > 1 || ['ratio', 'refs', 'value'].includes(p.key);
      const shortTag = !input && p.key === 'text' && values.length > 1 ? 'prompt' : p.label;
      const aria = `${def.label} ${input ? '输入' : '输出'} ${p.label} (${kinds[p.kind] || p.kind})`;
      return `<button type="button" class="port ${side} ${p.kind} ${connected ? 'connected' : ''}"
        data-handle="${p.key}" data-side="${side}" data-kind="${p.kind}" data-which="${n.id}"
        title="${esc(aria)}" aria-label="${esc(aria)}" style="top:${offset(b.h, j, values.length)}px">
        <span></span>${showTag ? `<i class="port-tag">${esc(shortTag)}</i>` : ''}</button>`;
    }).join('');
  }

  inlineModelSelect(n, kind) {
    const reg = this.s.reg;
    const list = enabledModels(reg, kind);
    const {m} = bindNode(reg, n.data);
    const current = m?.id || '';
    return `<select class="node-select" data-node-field="model" data-node-id="${n.id}" aria-label="选择模型">
      <option value="">${list.length ? '选择模型…' : '先配置服务商…'}</option>
      ${list.map(item => `<option value="${esc(item.id)}" ${item.id === current ? 'selected' : ''}>${esc(item.modelId)}</option>`).join('')}
    </select>`;
  }

  inlineGenerateControls(n) {
    const reg = this.s.reg, {m, c} = bindNode(reg, n.data);
    const modelSel = this.inlineModelSelect(n, 'image');
    if (!m || !c) return `<div class="node-controls">${modelSel}</div>`;
    const isGoogle = c.protocol === 'gemini-v1beta/1';
    const k1 = isGoogle ? 'aspect_ratio' : 'size';
    const k2 = isGoogle ? 'image_size' : 'quality';
    const opts1 = isGoogle ? ['', 'upstream', ...(m.aspect_ratios || []).filter(Boolean)] : ['', ...(m.sizes || []).filter(Boolean)];
    const opts2 = isGoogle ? ['', ...(m.image_sizes || []).filter(Boolean)] : ['', ...(m.qualities || []).filter(Boolean)];
    const label1 = v => !v ? (isGoogle ? '画幅：默认' : '尺寸：默认') : v === 'upstream' ? '画幅：上游' : v;
    const label2 = v => !v ? (isGoogle ? '分辨率：默认' : '质量：默认') : v;
    const cur1 = n.data[k1] || '', cur2 = n.data[k2] || '';
    if (cur1 && !opts1.includes(cur1)) opts1.push(cur1);
    if (cur2 && !opts2.includes(cur2)) opts2.push(cur2);
    return `<div class="node-controls">${modelSel}
      <div class="node-row-2">
        <select class="node-select" data-node-field="${k1}" data-node-id="${n.id}" aria-label="${isGoogle ? '画幅' : '尺寸'}">
          ${opts1.map(v => `<option value="${esc(v)}" ${v === cur1 ? 'selected' : ''}>${esc(label1(v))}</option>`).join('')}
        </select>
        <select class="node-select" data-node-field="${k2}" data-node-id="${n.id}" aria-label="${isGoogle ? '分辨率' : '质量'}">
          ${opts2.map(v => `<option value="${esc(v)}" ${v === cur2 ? 'selected' : ''}>${esc(label2(v))}</option>`).join('')}
        </select>
      </div></div>`;
  }

  content(n, step, ready) {
    const d = this.def(n), f = n.data, value = k => esc(fieldValue(d.fields.find(x => x.key === k), f[k]));
    const out = step?.outputs, image = out?.image?.kind === 'image' ? out.image : out?.png?.kind === 'image' ? out.png : null;
    const group = out?.batch?.items || out?.ballots?.batch?.items;
    const photo = image && ready ? thumb(this.s.run.id, image, '查看图片') : '';
    const skipped = step?.status === 'skipped';
    const isBusy = this.s.pending && this.s.progress === n.id;
    const status = this.s.run?.state, rejected = step?.detail?.why?.kind === 'rejected' ||
      out?.image?.kind === 'rejected' || d.key === 'Output' && status === 'rejected';
    const elapsed = this.s.pending && this.s.runStarted ? ((Date.now() - this.s.runStarted) / 1000).toFixed(1) + 's' : '';
    const hint = isBusy ? '生成中' : rejected ? '未通过' : skipped ? '已跳过' : this.s.pending ? '等待上游' :
      step?.status === 'completed' ? '已完成' : status === 'failed' ? '运行失败' :
      status === 'unknown' ? '待核对' : status === 'rejected' ? '未交付' : '等待运行';
    const empty = `<div class="no-image ${isBusy ? 'shimmer' : ''}">${icon(isBusy ? 'spin' : skipped ? 'split' : 'image', 24)}
      <span>${hint}</span>${isBusy ? `<b class="timer-badge" data-timer>${elapsed}</b>` : ''}</div>`;
    const foot = (a, b = '') => `<div class="node-foot"><span>${a}</span><small>${b}</small></div>`;
    const pair = (label, k) => `<p><span>${label}</span><strong>${value(k)}</strong></p>`;
    const panel = children => `<div class="node-props">${children}</div>`;

    if (d.key === 'Request') {
      if (this.s.privateShot) return '<div class="quotation">试跑时读取所选镜头的绘制要求。在场景工作台修改、保存并预演。</div>' +
        foot('输入来自场景', '冻结修订');
      const count = [...this.s.request].length;
      return `<textarea class="node-inline-edit" data-inline-request spellcheck="false" placeholder="输入画面描述…">${esc(this.s.request)}</textarea>` +
        foot('提示词输入', `<span data-count>${count}</span> 字`);
    }
    if (d.key === 'Output') {
      const title=f.reviewed?'受审交付':'直出';
      if (ready && this.s.run.ready) {
        const run = this.s.run;
        return thumb(run.id, {}, '点击放大原图') + foot(sizeOf(run), this.s.stale ? '旧图' : title);
      }
      return empty + foot(title, 'PNG');
    }
    if (['PromptFormat','SceneInput','IdentityResolve','AssetRetrieve','AssetCompose','RefsSelect','SceneRoute'].includes(d.key)) {
      const completed=ready && step?.status==='completed' && !this.s.stale;
      const detail=step?.detail, text=out?.text?.text;
      let body=d.key==='PromptFormat'?f.template:d.description;
      let meta=d.key==='PromptFormat'?f.slotCount+' 路文字':d.label;
      if(completed){
        if(text)body=text;
        if(d.key==='IdentityResolve')body='已解析 '+(detail?.resolvedEntities?.length??0)+' 个对象，'+(detail?.ambiguities?.length??0)+' 处待消歧';
        if(d.key==='AssetRetrieve')body='已选 '+(detail?.selectedRefs?.length??0)+' 项，缺少 '+(detail?.missing?.length??0)+' 项';
        if(out?.refs?.items)meta+=' · '+out.refs.items.length+' 张';
      }
      return `<div class="quotation">${esc((body||'').slice(0,205))}</div>`+foot(esc(meta),this.s.stale?'待试跑':hint);
    }
    if (['ShotBrief','ShotDirector'].includes(d.key)) {
      const text=out?.text?.text || (d.key==='ShotBrief'?'从「场景」选择镜头与修订，输出绘制简报、导演依据和评审依据。':
        (f.adviceOnly?'只输出建议 · ':'附带导演输入 · ')+(f.treatment||'未填写镜头建议'));
      return `<div class="quotation">${esc(text.slice(0,205))}</div>`+foot('锁定镜头','本机');
    }
    if (['ShotPaint','ShotFinish','ShotGuided','ShotGuide'].includes(d.key)) {
      return (photo||empty)+foot(f.stage?value('stage'):esc(d.label), f.tone?value('tone'):'本机');
    }
    if (['VisionAggregate','BoundedRepair'].includes(d.key)) {
      const decision=step?.detail?.decision;
      return (photo||(decision?`<div class="quotation">${esc(decision.reason)}</div>`:empty))+
        foot('通过线 '+f.threshold,d.key==='BoundedRepair'?'不合格分流':'末审');
    }
    if (['BlindAnonymize','VisionJudge'].includes(d.key)) {
      const votes=out?.ballots?.seats?.length;
      const label=d.key==='BlindAnonymize'?'匿名候选':(f.judgeMode==='local_sim'?'模拟评委':'模型评委');
      return `<div class="quotation">${esc(d.description)}</div>`+foot(label,votes?votes+' 席':skipped?'已跳过':'');
    }
    if (d.key === 'Generate') {
      const {m, ok} = bindNode(this.s.reg, f);
      const hasRefs = this.g.nodes.some(x => short(x.type) === 'Materials' && (x.data.selection || '').trim());
      return this.inlineGenerateControls(n) + (photo || empty) +
        foot(ok ? (hasRefs ? '参考图编辑' : '文生图') : '未选模型', m ? (m.max_refs ? `参考 ≤${m.max_refs}` : '') : '');
    }
    if (d.key === 'LLM') {
      const {ok} = bindNode(this.s.reg, f);
      const pinned = !!f.pinnedAction;
      const textOut = out?.text?.text && ready ? `<div class="quotation">${esc(out.text.text.slice(0, 220))}</div>`
        : isBusy ? empty : `<div class="quotation">${esc(f.instruction || '按指令改写或生成结构化参数…')}</div>`;
      const extraCount = outputs(n).length;
      return `<div class="node-controls">${this.inlineModelSelect(n, 'text')}</div>` + textOut +
        foot(pinned ? '已固定输出（不重发）' : ok ? (extraCount ? `prompt + ${extraCount} 字段` : '文字改写') : '未选模型',
          f.readDownstream ? '同步下游' : '');
    }
    if (d.key === 'Materials') {
      const order = (f.selection || '').split(',').map(x => x.trim()).filter(Boolean);
      const mats = order.map(tok => {
        const [left] = tok.split(':'), [id, ver] = (left || '').split('@');
        return this.s.reg?.materials?.find(m => m.id === id && String(m.version) === ver);
      }).filter(Boolean);
      const grid = mats.length
        ? `<div class="mat-grid ${mats.length === 1 ? 'one' : ''}">${mats.slice(0, 4).map(m =>
            `<img alt="${esc(m.label)}" data-src="/api/materials/${m.id}/${m.version}">`).join('')}</div>`
        : `<div class="no-image">${icon('upload', 22)}<span>拖入图片或点击选择</span></div>`;
      return grid + foot('参考图素材', mats.length ? `${mats.length} 张` : '空');
    }
    if (d.key === 'Frame') return panel(pair('边框颜色', 'color') + colors(n)) + foot('边框宽度', `${f.width} px`);
    if (d.key === 'Card') return (photo || empty) + foot(value('scene') + ' · ' + value('palette'), '构图 ' + f.variant);
    if (d.key === 'Detail') return `<div class="quotation">${esc(f.caption)}</div>` + foot('拼接字段', kinds[f.valueType] || f.valueType);
    if (d.key === 'FixedText') return `<div class="quotation">${esc(out?.text?.text?.slice(0, 220) || '复用已存文字')}</div>` + foot('固定文本', '');
    if (d.key === 'Signature' || d.key === 'Tone' || d.key === 'Pick' || d.key === 'Select' || d.key === 'Merge') {
      const note = d.key === 'Merge' ? '合并分支' : d.key === 'Pick' ? `选第 ${f.index} 稿` :
        d.key === 'Tone' ? `${value('effect')} ${f.strength}%` : d.key === 'Select' ? `${value('rule')} ≥ ${f.threshold}` : value('name');
      return (photo || empty) + foot(note, step?.detail?.decision?.winner ? '#' + step.detail.decision.winner : '图像');
    }
    if (d.key === 'Judge' && group && ready && !this.s.stale) {
      const p = out.ballots.panel;
      const scores = group.map((_, j) => p.map(seat => seat.rows.find(v => seat.assignments[v.alias] === j).score));
      const rows = scores.map((row, j) => `<div><span>#${j + 1}</span>${row.map((v, i) =>
        `<b class="${v === Math.max(...scores.map(a => a[i])) ? 'best' : ''}">${v.toFixed(1)}</b>`).join('')}</div>`).join('');
      return `<div class="score-cells"><div><span>稿</span><span>一席</span><span>二席</span><span>三席</span></div>${rows}</div>` +
        foot(value('profile'), '盲审');
    }
    if (['Paint', 'Pair', 'Agent', 'Judge'].includes(d.key)) {
      const pics = group && ready ? `<div class="small-group">${group.map((p, j) => thumb(this.s.run.id, p, '查看第 ' + (j + 1) + ' 张')).join('')}</div>` : '';
      return (pics || empty) + foot(d.key === 'Judge' ? value('profile') : '多稿', d.key === 'Judge' ? '3 席' : (f.count || 2) + ' 张');
    }
    if (d.key === 'References') return panel(pair('对象', 'use') + pair('顺序', 'order')) + foot('内置色卡', '');
    if (d.key === 'Template') return `<div class="quotation mono">${value('pattern')}</div>` + foot('文本模板', '{text}');
    if (d.key === 'Switch') return panel(pair('关键词', 'keyword')) + foot('命中 ↗', '其他 ↘');
    return (photo || empty)+foot(esc(d.label),this.s.stale?'待试跑':hint);
  }

  headActions(n, d) {
    const run = this.s.run, delivered = d.key === 'Output' && run?.ready && !this.s.pending;
    if (delivered) {
      return `<div class="node-quick">${ib('download', 'download', '下载原图', `data-job="${run.id}"`, 14)}</div>`;
    }
    if (d.key === 'LLM') {
      const pinned = !!n.data.pinnedAction;
      const latest = run?.actions?.find(a => a.node === n.id && a.kind === 'text' && a.output?.hash);
      const pinBtn = pinned
        ? `<button type="button" class="ib pin-on" title="已固定输出，点击解除" aria-label="已固定输出，点击解除" data-act="node-unpin" data-id="${n.id}">${icon('pin', 14)}</button>`
        : latest ? ib('node-pin', 'pin', '固定本次输出，避免下次重跑', `data-id="${n.id}" data-action="${latest.id}" data-hash="${latest.output.hash}"`, 14) : '';
      return `<div class="node-quick">${pinBtn}${ib('model-step', 'play', '只运行到这里', `data-id="${n.id}"`, 13)}</div>`;
    }
    if (d.key === 'Generate') {
      return `<div class="node-quick">${ib('try', 'play', '运行工作流', '', 13)}${ib('inspect', 'more', '展开高级参数', `data-id="${n.id}"`, 15)}</div>`;
    }
    return `<div class="node-quick">${ib('inspect', 'more', '节点属性', `data-id="${n.id}"`, 15)}</div>`;
  }

  cardHtml(n) {
    const d = this.def(n), b = this.box(n), run = this.s.run, ready = !!run && !this.s.pending;
    const step = run?.trace?.find(t => t.id === n.id && t.type === n.type);
    const flag = this.s.stale ? '' : step?.status === 'failed' ? 'bad' : step?.status === 'skipped' ? 'skip' :
      this.s.pending && this.s.progress === n.id ? 'busy' : '';
    const pinned = d.key === 'LLM' && n.data.pinnedAction ? 'pinned' : '';
    return `<article tabindex="0" aria-label="${esc(d.label)}" data-node="${n.id}" data-type="${d.key}"
       class="node ${d.key} ${flag} ${pinned} ${this.ids.has(n.id) ? 'chosen' : ''} ${this.s.stale ? 'stale' : ''}"
       style="left:${b.x}px;top:${b.y}px;width:${b.w}px;height:${b.h}px">
      <header class="node-head">${chip(d)}<strong>${esc(d.label)}</strong>${this.headActions(n, d)}</header>
      <div class="node-body">${this.content(n, step, ready)}</div>
      ${this.ports(n, 'inputs')}${this.ports(n, 'outputs')}
    </article>`;
  }

  render(fit = false) {
    if (!this.s.flow) return;
    this.ids = new Set([...this.ids].filter(k => this.node(k)));
    if (!this.g.edges.some(e => e.id === this.edge)) this.edge = '';
    const container = $('nodes');
    const activeEl = document.activeElement;
    const focusedCard = activeEl?.matches?.('textarea, input') ? activeEl.closest('#nodes [data-node]') : null;
    const focusedId = focusedCard?.dataset?.node || '';

    // Incremental patch: preserve focused inline input card without destroying DOM/cursor
    const existing = new Map([...container.children].map(el => [el.dataset.node, el]));
    const wanted = new Set(this.g.nodes.map(n => n.id));
    for (const [id, el] of existing) if (!wanted.has(id)) el.remove();

    for (const n of this.g.nodes) {
      const old = existing.get(n.id);
      if (old && n.id === focusedId) {
        const b = this.box(n);
        Object.assign(old.style, {left: b.x + 'px', top: b.y + 'px', width: b.w + 'px', height: b.h + 'px'});
        old.classList.toggle('chosen', this.ids.has(n.id));
        old.classList.toggle('stale', !!this.s.stale);
        old.classList.toggle('pinned', short(n.type) === 'LLM' && !!n.data.pinnedAction);
        continue;
      }
      const tmp = document.createElement('div');
      tmp.innerHTML = this.cardHtml(n);
      const fresh = tmp.firstElementChild;
      if (old) old.replaceWith(fresh);
      else container.appendChild(fresh);
    }

    $('empty').hidden = !!this.g.nodes.length;
    this.renderEdges();
    this.paintSelection();
    this.ui.loadImages(container);
    if (fit) this.fit();
    else this.transform();
  }

  start(e) {
    if (e.button === 2 || !this.s.flow) return;
    this.ui.closeMenu();
    const port = e.target.closest('.port'), node = e.target.closest('[data-node]'), line = e.target.closest('[data-edge]');
    if (e.target.closest('button,textarea,select,input') && !port) return;
    if (e.pointerType !== 'touch') e.preventDefault();
    this.root.focus({preventScroll: true});
    const p = this.local(e);
    this.tool = {origin: p, id: e.pointerId, moved: false, left: this.left, top: this.top};
    const t = this.tool;
    if (e.button === 1 || this.mode === 'hand' || this.space) {
      t.kind = 'pan'; this.root.classList.add('grabbing');
    } else if (port) {
      t.kind = 'wire'; t.point = {...port.dataset}; t.element = port;
      this.root.classList.add('wiring');
      this.highlight(t.point);
    } else if (node) {
      t.kind = 'node'; t.key = node.dataset.node;
      const multi = e.shiftKey || e.ctrlKey || e.metaKey;
      t.multi = multi;
      if (multi) this.choose(this.ids.has(t.key) ? [...this.ids].filter(i => i !== t.key) : [...this.ids, t.key]);
      else if (!this.ids.has(t.key)) this.choose([t.key]);
      t.orig = new Map([...this.ids].map(id => [id, {...point(this.node(id))}]));
    } else if (line) {
      this.choose([], false, line.dataset.edge); this.tool = null;
    } else if (e.shiftKey || this.mode === 'box') {
      t.kind = 'box'; t.original = e.ctrlKey ? [...this.ids] : [];
      $('marquee').hidden = false;
      Object.assign($('marquee').style, {left: p.x + 'px', top: p.y + 'px', width: '0', height: '0'});
    } else {
      t.kind = 'pan'; this.root.classList.add('grabbing');
    }
  }
  highlight(port) {
    this.root.querySelectorAll('.port').forEach(p => {
      const match = port && p.dataset.kind === port.kind && p.dataset.side !== port.side && p.dataset.which !== port.which;
      const [from, to] = port?.side === 'outputs' ? [port, p.dataset] : [p.dataset, port];
      p.classList.toggle('eligible', !!match && !wireIssue(this.s, from, to));
      p.classList.toggle('from', !!port && p.dataset.which === port.which && p.dataset.side === port.side && p.dataset.handle === port.handle);
    });
  }
  move(e) {
    const t = this.tool;
    if (!t || e.pointerId !== t.id) return;
    const p = this.local(e), dx = p.x - t.origin.x, dy = p.y - t.origin.y;
    if (!t.moved && dist(p, t.origin) < 4) return;
    t.moved = true;
    if (t.kind === 'pan') {
      this.left = t.left + dx; this.top = t.top + dy; this.autoFit = false; this.transform();
    } else if (t.kind === 'box') {
      const x = Math.min(t.origin.x, p.x), y = Math.min(t.origin.y, p.y);
      Object.assign($('marquee').style, {left: x + 'px', top: y + 'px', width: Math.abs(dx) + 'px', height: Math.abs(dy) + 'px'});
      const a = this.toWorld({x, y}), b = this.toWorld({x: x + Math.abs(dx), y: y + Math.abs(dy)});
      const ids = this.g.nodes.filter(n => {
        const r = this.box(n);
        return r.x < b.x && r.x + r.w > a.x && r.y < b.y && r.y + r.h > a.y;
      }).map(n => n.id);
      this.ids = new Set([...t.original, ...ids]); this.paintSelection();
    } else if (t.kind === 'node' && t.orig.size) {
      t.positions = {};
      for (const [id, start] of t.orig) {
        const n = this.node(id);
        if (!n) continue;
        const x = clamp(Math.round(start.x + dx / this.scale), -50000, 50000);
        const y = clamp(Math.round(start.y + dy / this.scale), -50000, 50000);
        t.positions[id] = {x, y};
        n.ui_properties.position = t.positions[id];
        const r = this.box(n);
        Object.assign(this.root.querySelector(`[data-node="${id}"]`).style, {left: r.x + 'px', top: r.y + 'px'});
      }
      this.renderEdges(); this.updateWireBubble(); this.map();
    } else if (t.kind === 'wire') {
      const a = this.portPos(this.node(t.point.which), t.point.side, t.point.handle), b = this.toWorld(p);
      const wire = t.point.side === 'inputs' ? bend(b.x, b.y, a.x, a.y) : bend(a.x, a.y, b.x, b.y);
      $('pendingWire')?.remove();
      $('lines').insertAdjacentHTML('beforeend', `<path class="ghost" id="pendingWire" d="${wire}"/>`);
    }
  }
  resetDrag() {
    const t = this.tool;
    if (t?.kind === 'node' && t.positions) {
      for (const [id, p] of t.orig) if (this.node(id)) this.node(id).ui_properties.position = p;
    }
    this.tool = null;
    this.root.classList.remove('grabbing', 'wiring');
    $('pendingWire')?.remove(); $('marquee').hidden = true;
    if (t?.positions) this.render();
    this.highlight(this.connection);
  }
  cancelConnection() {
    this.connection = null;
    this.highlight(null); this.paintSelection();
  }
  end(e) {
    const t = this.tool;
    if (!t || t.id !== e.pointerId) return;
    this.resetDrag();
    if (t.kind === 'node') {
      if (t.moved && t.positions) {
        const g = structuredClone(this.g);
        for (const n of g.nodes) if (Object.hasOwn(t.positions, n.id)) n.ui_properties.position = t.positions[n.id];
        this.ui.commit(g);
      } else if (!t.multi && this.node(t.key)) {
        // Keep the second click on this card. Opening the inspector may pan
        // its title away or put a button directly under the mouse.
        const b = this.box(this.node(t.key)), v = this.viewport();
        const x = b.x * this.scale + this.left, y = b.y * this.scale + this.top;
        const inset = $('inspector').hidden ? parseFloat(getComputedStyle($('inspector')).width) + 16 : 0;
        const shift = x < v.x || x + b.w * this.scale > v.x + v.w - inset ||
          y < v.y || y + b.h * this.scale > v.y + v.h;
        if (shift) {
          const flow = this.s.flow;
          this.inspectTimer = setTimeout(() => {
            if (this.s.flow === flow && this.ids.has(t.key) && this.node(t.key) &&
                this.s.tab === 'canvas' && !$('modal').open) this.choose([t.key], true);
          }, 360);
        } else this.choose([t.key], true);
      }
    } else if (t.kind === 'wire') {
      const target = document.elementFromPoint(e.clientX, e.clientY)?.closest('.port');
      if (target && target !== t.element) this.link(t.point, target.dataset);
      else if (!t.moved && this.connection && this.connection.side !== t.point.side) this.link(this.connection, t.point);
      else if (!t.moved) {
        this.connection = t.point; this.choose(); this.highlight(t.point);
      } else if (!target && this.root.contains(document.elementFromPoint(e.clientX, e.clientY))) {
        this.cancelConnection();
        this.ui.palette(e.clientX, e.clientY, this.toWorld(this.local(e)), t.point);
      } else this.cancelConnection();
    } else if (t.kind === 'box') {
      this.choose([...this.ids]); this.setMode('cursor');
    } else if (t.kind === 'pan' && !t.moved) {
      this.cancelConnection(); this.choose();
    }
  }
  link(a, b) {
    this.cancelConnection();
    if (a.side === b.side || a.which === b.which || a.kind !== b.kind) {
      this.ui.toast(`端口类型不匹配（${kinds[a.kind] || a.kind} → ${kinds[b.kind] || b.kind}）`, true);
      return;
    }
    const [left, right] = a.side === 'outputs' ? [a, b] : [b, a];
    const issue = wireIssue(this.s, left, right);
    if (issue) { this.ui.toast(issue, true); return; }
    this.ui.link({op: 'connect', source: left.which, sourceHandle: left.handle, target: right.which, targetHandle: right.handle});
  }
  suggest(at, width = W) {
    if (at) {
      const near = {x: Math.round(at.x - width / 2), y: Math.round(at.y)}, candidates = [near];
      const height = width >= 300 ? 292 : H, gap = 46;
      const boxes = this.g.nodes.map(n => this.box(n));
      for (const b of boxes) {
        const middle = b.y + b.h / 2;
        const y = Math.abs(near.y - middle) < 16 ? middle : near.y;
        candidates.push({x: b.x + b.w + gap, y}, {x: b.x - width - gap, y},
          {x: near.x, y: b.y - height / 2 - gap}, {x: near.x, y: b.y + b.h + height / 2 + gap});
      }
      candidates.sort((a, b) => dist(a, near) - dist(b, near));
      for (const p of candidates) {
        if (Math.max(Math.abs(p.x), Math.abs(p.y)) > 50000) continue;
        if (!boxes.some(b => p.x + width + gap > b.x && b.x + b.w + gap > p.x &&
           p.y + height / 2 + 24 > b.y && b.y + b.h + 24 > p.y - height / 2)) return p;
      }
    }
    const v = this.viewport(), mid = this.toWorld({x: v.x + v.w / 2, y: v.y + v.h / 2});
    const tail = this.g.nodes.at(-1);
    if (!tail) return {x: mid.x - 300, y: mid.y};
    const origin = point(tail);
    for (let i = 0; i < 45; i++) {
      const x = origin.x + this.box(tail).w + 54, y = origin.y + (i % 2 ? -1 : 1) * Math.ceil(i / 2) * 250;
      if (!this.g.nodes.some(n => Math.abs(point(n).x - x) < 236 && Math.abs(point(n).y - y) < 220)) return {x, y};
    }
    return mid;
  }
}
