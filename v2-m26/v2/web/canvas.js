import {byId as $, icon, ib, esc, short, fieldValue, kinds, sizeOf, modes} from './icons.js';

import {paramLine} from './models.js';
import {outputs,specification,wireIssue} from './contract.js';

const W = 208, H = 192, BIG = 308;
const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
const point = n => n.ui_properties.position;
const accent = {
  Generate:'peach', LLM:'violet', Materials:'sky', FixedText:'mint', Detail:'sky',
  Request:'mint', Output:'peach', Card:'peach', Frame:'violet', Judge:'sky',
  Select:'sky', Signature:'peach', Pair:'sky', Pick:'sky', Tone:'violet',
  Agent:'peach', Paint:'peach', References:'mint', Switch:'mint', Merge:'violet'
};
export const swatches = {paper:'#f6ebd6',ink:'#192337',coral:'#e06a55',jade:'#295952'};
export function chip(def) {
  return `<span class="glyph ${accent[def.key] || 'mint'}">${icon(def.icon,16)}</span>`;
}
export function colors(n) {
  return `<div class="swatches">${Object.entries(swatches).map(([k,c],i)=>
     `<button class="swatch ${k===n.data.color?'chosen':''}" data-color="${k}" data-key="${n.id}" style="--swatch:${c}"
        aria-label="${['米白','墨蓝','珊瑚','松绿'][i]}" title="${['米白','墨蓝','珊瑚','松绿'][i]}">${k===n.data.color ? icon('check',15) : ''}</button>`).join('')}</div>`;
}
export const thumb = (id, obj, label='放大图片', extra='') =>
  `<button class="thumbnail ${extra}" data-act="view" data-job="${id}" data-sha="${obj.sha256 || ''}"
    aria-label="${esc(label)}" title="${esc(label)}"><img alt="${esc(label)}" data-src="/api/runs/${id}/${obj.sha256?'artifacts/'+obj.sha256:'image'}">
    <span class="popicon">${icon('expand',16)}</span></button>`;
const geometry = n => {
  const end = short(n.type) === 'Output', w = end ? BIG : W, h = end ? 278 : Math.max(H,40+30*outputs(n).length);
  return {x:point(n).x, y:point(n).y - h/2, w, h};
};
function offset(size, index, count) {
  return size / 2 + (index - (count-1)/2) * Math.min(60,(size-34)/Math.max(count-1,1));
}
function bend(x1,y1,x2,y2) {
  const r = Math.min(182, Math.max(23, Math.abs(x2-x1)*.45, Math.abs(y2-y1)*.18));
  return `M ${x1} ${y1} C ${x1+r} ${y1}, ${x2-r} ${y2}, ${x2} ${y2}`;
}
// A long scalar wire often passes a Detail node; keep it visible above or below that row.
function connectionPath(graph,edge,kind,start,end){
  const normal=()=>bend(start.x,start.y,end.x,end.y);
  if(!['enum','bool','string','number'].includes(kind)||end.x-start.x<218)return normal();
  const obstacles=graph.nodes.filter(n=>n.id!==edge.source&&n.id!==edge.target).map(geometry)
    .filter(box=>box.x>start.x+24&&box.x+box.w<end.x-24&&
      box.y<Math.max(start.y,end.y)+15&&box.y+box.h>Math.min(start.y,end.y)-15);
  if(!obstacles.length)return normal();
  const top=Math.min(...obstacles.map(o=>o.y))-22;
  const bottom=Math.max(...obstacles.map(o=>o.y+o.h))+22;
  const y=Math.abs(start.y-top)+Math.abs(end.y-top)<Math.abs(start.y-bottom)+Math.abs(end.y-bottom)?top:bottom;
  const x1=start.x, y1=start.y, x2=end.x, y2=end.y;
  const a=Math.min(42,(Math.min(...obstacles.map(o=>o.x))-x1)*.75);
  const b=Math.min(42,(x2-Math.max(...obstacles.map(o=>o.x+o.w)))*.75);
  return `M ${x1} ${y1} C ${x1+a} ${y1}, ${x1+a/3} ${y}, ${x1+a} ${y}`+
    ` L ${x2-b} ${y} C ${x2-b/3} ${y}, ${x2-b} ${y2}, ${x2} ${y2}`;
}
const dist = (a,b) => Math.hypot(b.x-a.x,b.y-a.y);

export class Board {
  constructor(s, ui) {
    this.s = s; this.ui = ui;
    this.root = $('surface');
    this.ids = new Set();
    this.edge = '';
    this.mode = 'cursor';
    this.space = false;
    this.tool = null;
    this.scale=1; this.left=100; this.top=260;
    $('edits').innerHTML = ib('undo','undo','撤销 · Ctrl + Z') + ib('redo','redo','重做 · Ctrl + Y') +
      '<b class="divider"></b>'+ib('duplicate','copy','新建副本')+ib('reload','refresh','重新读取 · 包括 CLI 修改')+
      ib('file','folder','工作流文件 · 导出与导入');
    $('rail').innerHTML = ib('palette','add','添加节点 · A','id="addBtn"',24)+'<hr>'+
      ib('pointer','cursor','选择和移动节点 · V')+ib('pan','hand','平移画布 · 空格')+
      ib('lasso','box','框选节点 · Shift 拖动')+'<hr>'+ib('layout','split','自动整理布局')+ib('guide','command','本机调用与命令行');
    $('zoomTools').innerHTML = ib('zoomOut','minus','缩小') +
      '<button class="plain ratio" data-act="actual" title="实际大小">100%</button>'+ib('zoomIn','add','放大')+
      '<b class="divider"></b>'+ib('fit','fit','适应画布 · F');
    this.setMode('cursor');
    this.root.addEventListener('pointerdown', e=>this.start(e));
    document.addEventListener('pointermove', e=>this.move(e));
    document.addEventListener('pointerup', e=>this.end(e));
    document.addEventListener('pointercancel', ()=>this.resetDrag());
    window.addEventListener('blur', ()=>{this.space=false; this.resetDrag()});
    this.root.addEventListener('wheel', e=>{
      e.preventDefault();
      const p=this.local(e);
      this.zoom(this.scale * Math.exp(-clamp(e.deltaY,-160,160)*.00165),p);
    }, {passive:false});
    this.root.addEventListener('contextmenu', e=>{
      e.preventDefault();
      const target=e.target.closest('[data-node]');
      if(target) this.choose([target.dataset.node],true);
      else this.ui.palette(e.clientX,e.clientY,this.toWorld(this.local(e)));
    });
    this.root.addEventListener('dblclick', e=>{
      if (e.target.closest('[data-node],button,[data-edge]')) return;
      this.ui.palette(e.clientX,e.clientY,this.toWorld(this.local(e)));
    });
    $('map').addEventListener('pointerdown', e=>{
      if(!this.mapBounds) return;
      const r=$('map').getBoundingClientRect(), [x,y,k]=this.mapBounds;
      const pt={x:x+(e.clientX-r.left)*170/r.width/k,y:y+(e.clientY-r.top)*108/r.height/k};
      this.center(pt); this.transform();
    });
    new ResizeObserver(() => {
      if (!this.s.flow || this.root.clientWidth===0) return;
      if(this.autoFit) this.fit();
      else this.map();
    }).observe(this.root);
  }

  get g() { return this.s.flow.graph }
  get single() { return this.ids.size===1 ? this.node([...this.ids][0]) : null }
  node(id) { return this.g.nodes.find(n=>n.id===id) }
  def(n) { return specification(this.s,n) }
  local(e) { const rect=this.root.getBoundingClientRect(); return {x:e.clientX-rect.left,y:e.clientY-rect.top} }
  toWorld(p) { return {x:Math.round((p.x-this.left)/this.scale),y:Math.round((p.y-this.top)/this.scale)} }
  viewport() {
    const w=this.root.clientWidth, h=this.root.clientHeight;
    const aside = !$('inspector').hidden && w>830 ? $('inspector').offsetWidth+14 : 0;
    const x=w>720?88:18;
    const top=w>720?66:54;
    const right = w>720 ? 40 : 18;
    const bottom = $('promptBox').offsetHeight+(w>720?44:66);
    return {x, y:top, w:Math.max(180,w-x-right-aside),h:Math.max(130,h-top-bottom)};
  }
  bounds() {
    const coords=this.g.nodes.map(geometry);
    if(!coords.length) return {x:0,y:0,w:1,h:1};
    const x=Math.min(...coords.map(b=>b.x)),y=Math.min(...coords.map(b=>b.y));
    return {x,y,w:Math.max(...coords.map(b=>b.x+b.w))-x,h:Math.max(...coords.map(b=>b.y+b.h))-y};
  }
  center(p) {
    const v=this.viewport();
    this.left=v.x+v.w/2-p.x*this.scale; this.top=v.y+v.h/2-p.y*this.scale;
  }
  revealIfEmpty(){
    // Removing a newly focused duplicate can leave all other cards offscreen.
    // Preserve intentional zoom and pan when a heading is still in reach.
    const v=this.viewport();
    if(!this.g.nodes.some(n=>{
      const b=geometry(n);
      const x=this.left+(b.x+b.w/2)*this.scale, y=this.top+(b.y+22)*this.scale;
      return x>=v.x && x<=v.x+v.w && y>=v.y && y<=v.y+v.h;
    }))this.fit();
  }
  fit() {
    if(!this.s.flow || !this.root.clientWidth) return;
    const v=this.viewport(),b=this.bounds();
    this.scale=this.g.nodes.length ? clamp(Math.min((v.w-24)/b.w,(v.h-16)/b.h),.26,1.24) : 1;
    this.center({x:b.x+b.w/2,y:b.y+b.h/2});
    this.autoFit=true;
    this.transform();
  }
  zoom(value,anchor) {
    const scale=clamp(value,.20,2.15), v=this.viewport();
    anchor ||= {x:v.x+v.w/2,y:v.y+v.h/2};
    this.left=anchor.x-(anchor.x-this.left)*scale/this.scale;
    this.top=anchor.y-(anchor.y-this.top)*scale/this.scale;
    this.scale=scale; this.autoFit=false; this.transform();
  }
  locate(id) {
    const n=this.node(id);
    if(!n) return;
    const b=geometry(n),v=this.viewport();
    if((b.x*this.scale+this.left<v.x-20) || ((b.x+b.w)*this.scale+this.left>v.x+v.w+12) ||
       (b.y*this.scale+this.top<v.y-12) || ((b.y+b.h)*this.scale+this.top>v.y+v.h+8)) {
      this.center({x:b.x+b.w/2,y:b.y+b.h/2}); this.autoFit=false; this.transform();
    }
  }
  transform() {
    $('world').style.transform=`translate(${this.left}px, ${this.top}px) scale(${this.scale})`;
    this.root.style.backgroundPosition=`${this.left}px ${this.top}px`;
    const dot=this.scale*(this.scale<.62?44:24);
    this.root.style.backgroundSize=`${dot}px ${dot}px`;
    $('zoomTools').querySelector('.ratio').textContent=Math.round(this.scale*100)+'%';
    this.map();
  }
  map() {
    if(!this.s.flow || !this.g.nodes.length) { $('map').hidden=true; return }
    const {x,y,w,h}=this.bounds(), v=this.viewport(), zoom=this.scale;
    const left=(v.x-this.left)/zoom,top=(v.y-this.top)/zoom;
    const k=Math.min(148/Math.max(w,v.w/zoom),88/Math.max(h,v.h/zoom));
    const ox=x+(w-170/k)/2,oy=y+(h-108/k)/2;
    this.mapBounds=[ox,oy,k];
    const box=(p,q,a,b,cls)=>`<rect x="${(p-ox)*k}" y="${(q-oy)*k}" width="${a*k}" height="${b*k}" class="${cls}" rx="2"/>`;
    $('map').hidden=false;
    $('map').innerHTML=`<svg viewBox="0 0 170 108">${box(left,top,v.w/zoom,v.h/zoom,'window')}${this.g.nodes.map(n=>{
      const b=geometry(n);return box(b.x,b.y,b.w,b.h,this.ids.has(n.id)?'current':'block');
    }).join('')}</svg>`;
  }
  setMode(mode) {
    this.mode=mode;
    this.root.dataset.mode=mode;
    for(const [name,type] of [['pointer','cursor'],['pan','hand'],['lasso','box']])
      $('rail').querySelector(`[data-act="${name}"]`).classList.toggle('selected',mode===type);
  }
  choose(ids=[],inspector=false,edge='') {
    this.ids=new Set(ids.filter(id=>this.node(id)));
    this.edge=edge;
    this.inspector=!!(this.ids.size && inspector);
    this.paintSelection();
    this.ui.inspect();
    this.map();
  }
  paintSelection() {
    for (const card of $('nodes').children) card.classList.toggle('chosen',this.ids.has(card.dataset.node));
    for (const line of $('lines').children) {
      line.classList.toggle('chosen',line.dataset.edge===this.edge);
      line.classList.toggle('linked',this.ids.has(line.dataset.from) || this.ids.has(line.dataset.to));
    }
    let html='';
    if(this.edge) {
      const wire=this.g.edges.find(e=>e.id===this.edge);
      if(wire) {
        const insert=this.insertable(wire).length?`<button data-act="insert">${icon('add',15)}插入节点</button>`:'';
        html=`<span>${wire.source}.${wire.sourceHandle} → ${wire.target}.${wire.targetHandle}</span>
        ${insert}<button data-act="remove" class="danger-text">${icon('close',14)}断开</button>${ib('clear','close','取消选择')}`;
      }
    } else if(this.ids.size>1) {
      html=`<span>已选 ${this.ids.size} 个节点</span><button data-act="replace">${icon('swap',16)}整段替换</button>
        ${ib('remove','trash','删除选中节点')}${ib('clear','close','取消选择')}`;
    } else if(this.connection) html=`<span>选择另一端的兼容端口</span>${ib('clear','close','取消连线')}`;
    $('selection').innerHTML=html;
  }
  insertable(wire) {
    const kind=this.def(this.node(wire.source)).outputs.find(p=>p.key===wire.sourceHandle).kind;
    return Object.values(this.s.specs).filter(d=>d.inputs.length===1&&d.outputs.length===1&&
      d.inputs[0].kind===kind && d.outputs[0].kind===kind);
  }
  portPos(n,side,key) {
    const entries=this.def(n)[side],b=geometry(n);
    return {x:b.x+(side==='inputs'?0:b.w), y:b.y+offset(b.h,entries.findIndex(p=>p.key===key),entries.length)};
  }
  renderEdges() {
    $('lines').innerHTML=this.g.edges.map(e=>{
      const p=this.portPos(this.node(e.source),'outputs',e.sourceHandle),
            q=this.portPos(this.node(e.target),'inputs',e.targetHandle),
            kind=this.def(this.node(e.source)).outputs.find(t=>t.key===e.sourceHandle).kind;
      const path=connectionPath(this.g,e,kind,p,q);
      return `<g data-edge="${e.id}" data-from="${e.source}" data-to="${e.target}" class="wire ${kind} ${e.id===this.edge?'chosen':''}">
        <title>${e.source}.${e.sourceHandle} → ${e.target}.${e.targetHandle} · ${kinds[kind]} · 单击插入节点或断开</title>
        <path d="${path}"/><path class="hit" d="${path}"/></g>`;
    }).join('');
  }
  ports(n,side) {
    const def=this.def(n), b=geometry(n), values=def[side];
    if (def.key==='Output' && side==='outputs') return '';
    return values.map((p,j)=>{
      const input=side==='inputs';
      const connected=this.g.edges.some(e=>input?e.target===n.id&&e.targetHandle===p.key:e.source===n.id&&e.sourceHandle===p.key);
      const label=`${n.id}.${p.key} · ${input?'输入':'输出'} ${p.label} (${kinds[p.kind]})`;
      return `<button class="port ${side} ${p.kind} ${connected?'connected':''}" data-handle="${p.key}" data-side="${side}" data-kind="${p.kind}" data-which="${n.id}" data-port-label="${!input&&p.key==='text'&&values.length>1?'prompt':esc(p.label)} · ${kinds[p.kind]}" title="${esc(label)}" aria-label="${esc(label)}" style="top:${offset(b.h,j,values.length)}px"><span></span></button>`;
    }).join('');
  }
  content(n, step, ready) {
    const d=this.def(n), f=n.data, value=k=>esc(fieldValue(d.fields.find(x=>x.key===k),f[k]));
    const out=step?.outputs, image=out?.image?.kind==='image' ? out.image : out?.png?.kind==='image' ? out.png : null;
    const group=out?.batch?.items || out?.ballots?.batch?.items;
    let photo=image && ready ? thumb(this.s.run.id,image,'查看'+d.label+'原图') : '';
    const skipped=step?.status==='skipped';
    const status=this.s.run?.state, rejected=step?.detail?.why?.kind==='rejected';
    const hint=rejected?'全部未通过':skipped?'未走此分支':this.s.pending?'执行中':
      status==='rejected'?'未选出合格原稿':status==='failed'?'运行失败':status==='unknown'?'待核对':
      this.s.error?'请检查试跑提示':'等待试跑';
    const empty=`<div class="no-image">${icon(skipped?'split':this.s.pending?'spin':'image',28)}<span>${hint}</span></div>`;
    const foot=(a,b='')=>`<div class="node-foot"><span>${a}</span><small>${b}</small></div>`;
    const pair=(label,k)=>`<p><span>${label}</span><strong>${value(k)}</strong></p>`;
    const panel=(children)=>`<div class="node-props">${children}</div>`;
    const count=[...this.s.request].length;
    if(d.key==='Request') return `<div class="quotation" data-snippet>${esc(this.s.request || '在下方输入画面描述…')}</div>`+
        foot('输入文字',`<span data-count>${count}</span> 字`);
    if(d.key==='Frame') return panel(pair('边框颜色','color')+colors(n))+
      foot(`边框宽度`,`${f.width} px`);
    if(d.key==='Output') {
      if (ready && this.s.run.ready) {
        const run=this.s.run;
        return thumb(run.id,{},'放大交付原图')+foot(sizeOf(run), this.s.error?'上次成功':this.s.stale?'改动前':modes[run.mode]);
      }
      return empty+foot('唯一交付口','PNG');
    }
    if(d.key==='Card') return (photo || empty)+foot(value('scene')+' · '+value('palette'),'构图 '+f.variant);
    if(d.key==='Generate' || d.key==='LLM'){
      const p=this.s.reg?.presets.find(r=>r.id===f.preset);
      const m=this.s.reg?.models.find(r=>r.id===p?.model);
      const c=this.s.reg?.connections.find(r=>r.id===m?.connection);
      const enabled=c?.configured && c.enabled && m?.enabled && p?.enabled;
      const label=!p?'点击选择预设':!enabled?'缺件或停用':this.s.reg.test?'隔离测试':'需授权';
      const summary=p?`<div class="model-hint"><strong>${esc(c?.name)} · ${esc(p.name)}</strong><span>${esc(m?.modelId)}</span>
        <small>${d.key==='LLM'?(outputs(n).length?'prompt + '+outputs(n).length+' 个字段':'文字 → '+esc(f.field)):esc(paramLine(c?.protocol,p,f))}</small></div>`:
        `<div class="no-image">${icon('tune',24)}<span>请先绑定模型</span></div>`;
      const result=out?.text?.text && ready?`<div class="quotation">${esc(out.text.text.slice(0,256))}</div>`:photo;
      return (result||summary)+foot(label,p?'r'+p.rev:'');
    }
    if(d.key==='Detail')return `<div class="model-hint"><strong>${esc(f.caption)}</strong>
      <small>文字模板 + ${kinds[f.valueType]}</small></div>`+foot('追加字段','文本');
    if(d.key==='FixedText')return `<div class="quotation">${esc(out?.text?.text?.slice(0,256)||'复用已存档的文字，不重发')}</div>`+
        foot('固定输出',esc(f.source.slice(0,8)));
    if(d.key==='Materials')return `<div class="quotation mono">${esc(f.selection||'点击选择参考图')}</div>`+
        foot('按版本取图',f.selection?f.selection.split(',').length+' 张':'待选择');
    if (d.key==='Signature' || d.key==='Tone' || d.key==='Pick' || d.key==='Select' || d.key==='Merge') {
      const note=d.key==='Merge'?'有效分支':d.key==='Pick'?`选中第 ${f.index} 张`:
        d.key==='Tone'?value('effect')+' '+f.strength+'%':d.key==='Select'?value('rule')+' ≥ '+f.threshold:value('name');
      return (photo || empty)+foot(note,step?.detail?.decision?.winner?'#'+step.detail.decision.winner:'图像');
    }
    if(d.key==='Judge' && group && ready && !this.s.stale){
      const panel=out.ballots.panel;
      const scores=group.map((_,j)=>panel.map(seat=>
        seat.rows.find(v=>seat.assignments[v.alias]===j).score));
      const rows=scores.map((row,j)=>`<div><span>#${j+1}</span>${row.map((v,i)=>
        `<b class="${v===Math.max(...scores.map(a=>a[i]))?'best':''}">${v.toFixed(1)}</b>`).join('')}</div>`).join('');
      return `<div class="score-cells"><div><span>稿</span><span>一席</span><span>二席</span><span>三席</span></div>${rows}</div>`+
        foot(value('profile'),'各席最高分标色');
    }
    if(['Paint','Pair','Agent','Judge'].includes(d.key)) {
      const pics=group && ready ? `<div class="small-group">${group.map((p,j)=>thumb(this.s.run.id,p,'查看第 '+(j+1)+' 张')).join('')}</div>`:'';
      return (pics || empty) + foot(d.key==='Judge'?value('profile'):'有序候选', d.key==='Judge'?'3 席':(f.count || 2)+' 张');
    }
    if(d.key==='References') {
      const missing=!this.s.stale && step?.detail?.notes?.some(n=>n.includes('缺少'));
      return panel(pair('对象','use')+pair('顺序','order'))+foot('本机色卡',
        missing?'<span class="warn">缺少架间近景</span>':f.exact?'精确':'允许推测');
    }
    if(d.key==='Template') return `<div class="quotation mono">${value('pattern')}</div>`+foot('替换文本','{text}');
    if(d.key==='Switch') return panel(pair('关键词','keyword'))+foot('命中 ↗','其他 ↘');
    return empty;
  }
  card(n) {
    const d=this.def(n),b=geometry(n),run=this.s.run,ready=!!run && !this.s.pending;
    const step=run?.trace?.find(t=>t.id===n.id && t.type===n.type);
    const delivered=d.key==='Output'&&run?.ready&&!this.s.pending;
    const action=delivered?(this.s.stale
      ?ib('view','eye',this.s.error?'查看上次成功的图片':'查看改动前的图片',`data-job="${run.id}"`,16)
      :ib('download','download','下载原图',`data-job="${run.id}"`,16)):
      (d.simulated?'<span class="sim">模拟</span>':
      `<button class="dots" aria-label="编辑${d.label}" title="编辑节点" data-act="inspect" data-id="${n.id}">${icon('more',19)}</button>`);
    const flag = this.s.stale?'':step?.status==='failed'?'bad':step?.status==='skipped'?'skip':
      this.s.pending && this.s.progress===n.id?'busy':'';
    return `<article tabindex="0" aria-label="${esc(d.label)} · ${n.id}" data-node="${n.id}" data-type="${d.key}"
       class="node ${d.key} ${flag} ${this.ids.has(n.id)?'chosen':''} ${this.s.stale?'stale':''}"
       style="left:${b.x}px;top:${b.y}px;width:${b.w}px;height:${b.h}px">
      <header class="node-head">${chip(d)}<strong>${d.label}</strong>${action}</header>
      <div class="node-body">${this.content(n,step,ready)}</div>
      ${this.ports(n,'inputs')}${this.ports(n,'outputs')}
    </article>`;
  }
  render(fit=false) {
    if (!this.s.flow) return;
    this.ids = new Set([...this.ids].filter(k=>this.node(k)));
    if(!this.g.edges.some(e=>e.id===this.edge)) this.edge='';
    $('nodes').innerHTML=this.g.nodes.map(n=>this.card(n)).join('');
    $('empty').hidden=!!this.g.nodes.length;
    this.renderEdges(); this.paintSelection(); this.ui.loadImages($('nodes'));
    if(fit) this.fit(); else this.transform();
  }

  start(e) {
    if (e.button===2 || !this.s.flow) return;
    this.ui.closeMenu();
    const port=e.target.closest('.port'),node=e.target.closest('[data-node]'),line=e.target.closest('[data-edge]');
    if(e.target.closest('button') && !port) return;
    if (e.pointerType!=='touch') e.preventDefault();
    this.root.focus({preventScroll:true});
    const p=this.local(e), world=this.toWorld(p);
    this.tool={origin:p,id:e.pointerId,moved:false,left:this.left,top:this.top};
    const t=this.tool;
    if(e.button===1 || this.mode==='hand' || this.space) {
      t.kind='pan'; this.root.classList.add('grabbing');
    } else if(port) {
      t.kind='wire'; t.point={...port.dataset}; t.element=port;
      this.root.classList.add('wiring');
      this.highlight(t.point);
    } else if(node) {
      t.kind='node'; t.key=node.dataset.node;
      const multi=e.shiftKey || e.ctrlKey || e.metaKey;
      t.multi=multi;
      if(multi) this.choose(this.ids.has(t.key)?[...this.ids].filter(i=>i!==t.key):[...this.ids,t.key]);
      else if(!this.ids.has(t.key)) this.choose([t.key]);
      t.orig=new Map([...this.ids].map(id=>[id,{...point(this.node(id))}]));
    } else if (line) {
      this.choose([],false,line.dataset.edge); this.tool=null;
    } else if(e.shiftKey || this.mode==='box') {
      t.kind='box'; t.original=e.ctrlKey?[...this.ids]:[];
      $('marquee').hidden=false;
      Object.assign($('marquee').style,{left:p.x+'px',top:p.y+'px',width:'0',height:'0'});
    } else {
      t.kind='pan'; this.root.classList.add('grabbing');
    }
  }
  highlight(port) {
    this.root.querySelectorAll('.port').forEach(p=>{
      const match=port && p.dataset.kind===port.kind && p.dataset.side!==port.side && p.dataset.which!==port.which;
      const [from,to]=port?.side==='outputs'?[port,p.dataset]:[p.dataset,port];
      p.classList.toggle('eligible',!!match&&!wireIssue(this.s,from,to));
      p.classList.toggle('from',!!port && p.dataset.which===port.which && p.dataset.side===port.side && p.dataset.handle===port.handle);
    });
  }
  move(e) {
    const t=this.tool;
    if(!t || e.pointerId!==t.id) return;
    const p=this.local(e),dx=p.x-t.origin.x,dy=p.y-t.origin.y;
    if(!t.moved && dist(p,t.origin)<4) return;
    t.moved=true;
    if(t.kind==='pan'){
      this.left=t.left+dx; this.top=t.top+dy; this.autoFit=false; this.transform();
    } else if(t.kind==='box') {
      const x=Math.min(t.origin.x,p.x), y=Math.min(t.origin.y,p.y);
      Object.assign($('marquee').style,{left:x+'px',top:y+'px',width:Math.abs(dx)+'px',height:Math.abs(dy)+'px'});
      const a=this.toWorld({x,y}), b=this.toWorld({x:x+Math.abs(dx),y:y+Math.abs(dy)});
      const ids=this.g.nodes.filter(n=>{
        const r=geometry(n);
        return r.x<b.x && r.x+r.w>a.x && r.y<b.y && r.y+r.h>a.y;
      }).map(n=>n.id);
      this.ids=new Set([...t.original,...ids]); this.paintSelection();
    } else if(t.kind==='node' && t.orig.size) {
      t.positions={};
      for (const [id,start] of t.orig){
        const n=this.node(id);
        if(!n) continue;
        const x=clamp(Math.round(start.x+dx/this.scale),-50000,50000),y=clamp(Math.round(start.y+dy/this.scale),-50000,50000);
        t.positions[id]={x,y};
        n.ui_properties.position=t.positions[id];
        const r=geometry(n);
        Object.assign(this.root.querySelector(`[data-node="${id}"]`).style,{left:r.x+'px',top:r.y+'px'});
      }
      this.renderEdges(); this.map();
    } else if(t.kind==='wire') {
      const a=this.portPos(this.node(t.point.which),t.point.side,t.point.handle), b=this.toWorld(p);
      const wire=t.point.side==='inputs'?bend(b.x,b.y,a.x,a.y):bend(a.x,a.y,b.x,b.y);
      $('pendingWire')?.remove();
      $('lines').insertAdjacentHTML('beforeend',`<path class="ghost" id="pendingWire" d="${wire}"/>`);
    }
  }
  resetDrag() {
    const t=this.tool;
    if(t?.kind==='node' && t.positions) {
      for (const [id,p] of t.orig) if (this.node(id)) this.node(id).ui_properties.position=p;
    }
    this.tool=null;
    this.root.classList.remove('grabbing','wiring');
    $('pendingWire')?.remove(); $('marquee').hidden=true;
    if(t?.positions) this.render();
    this.highlight(this.connection);
  }
  cancelConnection() {
    this.connection=null;
    this.highlight(null); this.paintSelection();
  }
  end(e) {
    const t=this.tool;
    if(!t || t.id!==e.pointerId) return;
    this.resetDrag();
    if(t.kind==='node'){
      if(t.moved && t.positions) {
        const g=structuredClone(this.g);
        for (const n of g.nodes) if(Object.hasOwn(t.positions,n.id)) n.ui_properties.position=t.positions[n.id];
        this.ui.commit(g);
      } else if(!t.multi) {
        this.choose([t.key],true);
        this.locate(t.key);
      }
    } else if(t.kind==='wire'){
      const target=document.elementFromPoint(e.clientX,e.clientY)?.closest('.port');
      if(target && target!==t.element) this.link(t.point,target.dataset);
      else if(!t.moved && this.connection && this.connection.side!==t.point.side) this.link(this.connection,t.point);
      else if(!t.moved) {
        this.connection=t.point; this.choose(); this.highlight(t.point);
      } else if(!target && this.root.contains(document.elementFromPoint(e.clientX,e.clientY))){
        this.cancelConnection();
        this.ui.palette(e.clientX,e.clientY,this.toWorld(this.local(e)),t.point);
      } else this.cancelConnection();
    } else if(t.kind==='box') {
      this.choose([...this.ids]); this.setMode('cursor');
    } else if(t.kind==='pan' && !t.moved) {
      this.cancelConnection(); this.choose();
    }
  }
  link(a,b) {
    this.cancelConnection();
    if (a.side===b.side || a.which===b.which || a.kind!==b.kind) {
      this.ui.toast(`端口不兼容 · ${kinds[a.kind]} → ${kinds[b.kind]}，请从输出连接同类型输入`,true);
      return;
    }
    const [left,right]=a.side==='outputs'?[a,b]:[b,a];
    const issue=wireIssue(this.s,left,right);
    if(issue){this.ui.toast('端口不兼容 · '+issue,true);return}
    this.ui.link({op:'connect',source:left.which,sourceHandle:left.handle,target:right.which,targetHandle:right.handle});
  }
  suggest(at, width=W) {
    if(at) {
      // Keep dropped nodes clear of existing handles. Move only the new node.
      const near={x:Math.round(at.x-width/2),y:Math.round(at.y)}, candidates=[near];
      const height=width===BIG?278:H, gap=44;
      const boxes=this.g.nodes.map(geometry);
      for(const b of boxes){
        const middle=b.y+b.h/2;
        const y=Math.abs(near.y-middle)<16?middle:near.y;
        candidates.push({x:b.x+b.w+gap,y},{x:b.x-width-gap,y},
          {x:near.x,y:b.y-height/2-gap},{x:near.x,y:b.y+b.h+height/2+gap});
      }
      candidates.sort((a,b)=>dist(a,near)-dist(b,near));
      for(const p of candidates){
        if (Math.max(Math.abs(p.x),Math.abs(p.y))>50000) continue;
        if(!boxes.some(b=>p.x+width+gap>b.x && b.x+b.w+gap>p.x &&
           p.y+height/2+24>b.y && b.y+b.h+24>p.y-height/2)) return p;
      }
    }
    const v=this.viewport(), mid=this.toWorld({x:v.x+v.w/2,y:v.y+v.h/2});
    const tail=this.g.nodes.at(-1);
    if(!tail) return {x:mid.x-320,y:mid.y};
    const origin=point(tail);
    for(let i=0;i<45;i++){
      const x=origin.x+geometry(tail).w+50,y=origin.y+(i%2?-1:1)*Math.ceil(i/2)*244;
      if(!this.g.nodes.some(n=>Math.abs(point(n).x-x)<230&&Math.abs(point(n).y-y)<215)) return {x,y};
    }
    return mid;
  }
}
