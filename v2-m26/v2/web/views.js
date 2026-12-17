import {icon, ib, esc, stamp, hex, sizeOf, states, modes, fieldValue, kinds, short} from './icons.js';
import {thumb, chip} from './canvas.js';
import * as models from './models.js';
import * as contract from './contract.js';

export const button = (act, glyph, label, cls='soft', extra='') =>
  `<button type="button" class="${cls}" data-act="${act}" ${extra}>${glyph?icon(glyph,16):''}${esc(label)}</button>`;

export function field(f, value, prefix='p') {
  const id=prefix+'-'+f.key, attrs=`id="${id}" name="${f.key}" data-field="${f.key}"`;
  let input;
  if(f.kind==='choice'){
    input=`<select ${attrs}>${f.options.map(([v,l])=>`<option value="${esc(v)}" ${value===v?'selected':''}>${esc(l)}</option>`).join('')}</select>`;
  } else if (f.kind==='int'){
    input=`<input type="number" ${attrs} value="${value}" min="${f.min}" max="${f.max}" required step="1">`;
  } else if(f.kind==='bool'){
    input=`<input type="checkbox" ${attrs} ${value?'checked':''}>`;
  } else if (f.multiline) {
    input=`<textarea ${attrs} rows="3" maxlength="${f.max}" ${f.optional?'':'required'} spellcheck="false">${esc(value)}</textarea>`;
  } else {
    input=`<input ${attrs} value="${esc(value)}" maxlength="${f.max}" ${f.optional?'':'required'} autocomplete="off">`;
  }
  return `<label class="field ${f.kind}" for="${id}"><span>${esc(f.label)}</span>${input}</label>`;
}
export function value(field,input) {
  if(field.kind==='int') return input.valueAsNumber;
  if(field.kind==='bool') return input.checked;
  return input.value;
}

export function inspector(s, node) {
  const spec=contract.specification(s,node), g=s.flow.graph, run=s.run;
  const ports=['inputs','outputs'].map(side=>{
    const inp=side==='inputs';
    return spec[side].map(p=>{
      const links=g.edges.filter(e=>inp?e.target===node.id&&e.targetHandle===p.key:e.source===node.id&&e.sourceHandle===p.key);
      const target=e=>inp?e.source:e.target;
      return `<div class="port-detail"><span class="kind ${p.kind}"></span>${inp?'入':'出'} · ${esc(p.label)}
        <small>${kinds[p.kind]} / ${esc(p.key)}</small></div>
        ${links.map(e=>`<div class="connection"><button class="plain" data-act="inspect" data-id="${target(e)}">
          ${icon(inp?'back':'next',14)}${s.specs[g.nodes.find(n=>n.id===target(e)).type].label} · ${target(e)}</button>
          ${ib('disconnect','close','断开此线',`data-id="${e.id}"`,14)}</div>`).join('')}
        ${!links.length?`<div class="connection small">${p.kind==='png'?'交付原图':(inp?'还未连接':'可拖出新连线')}</div>`:''}`;
    }).join('');
  }).join('');
  const step=run?.trace?.find(t=>t.id===node.id && t.type===node.type);
  const maySkip=spec.inputs.length===1 && spec.outputs.length===1 && spec.inputs[0].kind===spec.outputs[0].kind;
  return `<div class="panel-top">${chip(spec)}<h3>${spec.label}</h3>${ib('clear','close','关闭属性')}</div>
    <div class="inspector-body"><div class="subtle mono">${node.id}</div><p>${spec.description}</p>
    ${spec.fields.length?`<form id="nodeForm" data-key="${node.id}" autocomplete="off">
      ${spec.fields.map(f=>contract.field(s,node,f)??models.nodeField(s,node,f,field(f,node.data[f.key]))).join('')}
      <p id="fieldNotice" class="warn" role="alert" hidden></p>
      <button type="submit" class="soft full">${icon('check',15)}应用参数</button></form>`:''}
    ${spec.key==='Request'?button('focus-input','text','编辑本次请求','soft full'):''}
    <div id="modelInspector">${models.inspector(s,node)}</div>
    ${spec.key==='References' || spec.key==='Agent'?`<div id="allowedRefs">${referencePanel(s,node)}</div>`:''}
    <div class="section-title">端口与连线</div>${ports}
    ${step?`<div class="section-title">${s.stale?'改动前的运行':'最近运行'}</div>${stepRow(s,step,run,0,true)}`:''}
    </div><div class="inspector-foot">
    ${maySkip?button('bypass','arrow','旁路','soft'):''}
    ${spec.inputs.length===1 && spec.outputs.length===1 && spec.key!=='Output'?button('replace','swap','替换','soft'):''}
    ${ib('copy-node','copy','复制节点')+ib('remove','trash','删除节点')}</div>`;
}

export function referencePanel(s,n) {
  const {use,order}=n.data;
  const ids=['qingxi-q2','library-wide'];
  if(order==='place-first')ids.reverse();
  const assets=ids.filter(k=>use==='auto'||use==='both'||(use==='actor'&&k==='qingxi-q2')||
    (use==='place'&&k==='library-wide')).map(k=>s.state.assets.find(a=>a.id===k)).filter(Boolean);
  return `<div class="section-title">${use==='auto'?'可用色卡 · 实际匹配见运行':use==='none'?'不使用色卡':'参考色卡 · 按输入顺序'}</div>${assetPanel(assets)}`;
}

export function assetPanel(assets) {
  if(!assets?.length) return '';
  return `<div class="ref-list">${assets.map(a=>`<div title="${a.sha256}"><img data-src="/api/assets/${a.id}" alt="">
    <span>${esc(a.label)} · ${esc(a.version)}<small>合成色卡 · ${hex(a.sha256)}</small></span></div>`).join('')}</div>`;
}

export function delta(change){
  const parts=[['added','新增'],['removed','移除'],['changed','改参数'],['moved','移动'],
               ['wiresAdded','接线'],['wiresRemoved','断线'],['rewired','重接']];
  const changes=parts.filter(([key])=>change[key]?.length);
  if(!changes.length) return '<p class="subtle">与当前发布图的节点及连线一致。</p>';
  return `<div class="diff">${changes.map(([key,label])=>
    `<div><span>${label}</span><code>${change[key].map(esc).join('、')}</code></div>`).join('')}</div>`;
}

export function planPanel(p,doPublish,specs,candidate='',trialText='',context={}) {
  const source=p.probeRun?'试跑 '+hex(p.probeRun):'内置书架请求';
  const toggle=candidate?button('probe','refresh',p.probeRun?'改回内置请求':'用刚才的试跑校验','soft',
    `data-job="${p.probeRun?'':candidate}" data-publish="${doPublish?'yes':'no'}"`):'';
  const refs=p.references.map(r=>{
    const def=specs['atelier.local.References'];
    const labels=def.fields.map(f=>fieldValue(f,r[f.key]));
    return `<div class="param-list"><code>${esc(r.node)}</code><span>${esc(labels[0])}</span>
      <span>${esc(labels[1])}</span><span>缺近景${r.exact?'停止':'提示'}</span></div>`;
  }).join('');
  const fields=p.parameters.map(({id,type,key,before,after})=>{
    const spec=specs[type], field=spec.fields.find(f=>f.key===key);
    const label=x=>esc(fieldValue(field,x));
    return `<div class="param-delta"><span title="${id}">${esc(spec.label)} · ${esc(field.label)}</span>
      <b>${label(before)}</b>${icon('arrow',15)}<strong>${label(after)}</strong></div>`;
  }).join('');
  return `<div class="route-line"><span class="tag green">${p.active} 在用</span>${icon('arrow')}
    <strong>${esc(p.name)} · 草稿 r${p.rev}</strong></div>
    <p>${p.nodes} 个节点 · 每次最多绘制 ${p.draws} 张 · 只使用本机工具</p>
    <div class="chip-list">${p.actions.map(s=>`<span>${esc(s)}</span>`).join('')}</div>
    ${doPublish?'':`<section class="probe-input current-trial">
      <strong>这次试跑的输入 · 未绘制</strong><p>${esc(trialText)||'尚未输入'}</p>
      ${Object.keys(context).length?raw(context,'试跑上下文'):''}
      <small>关闭预演，点「试跑」绘制此句。下方仅列出发布时另外使用的校验样例。</small>
    </section>`}
    <section class="probe-input"><div class="inline"><strong>发布校验 · ${source}</strong>${toggle}</div>
      <p>${esc(p.probe.request)}</p>
      ${Object.keys(p.probe.context||{}).length?raw(p.probe.context,'校验上下文'):''}
      ${!candidate?'<small>用当前修订成功试跑后，即可改用试跑输入。</small>':''}
    </section>
    ${p.assets.length?'<div class="section-title">可能用到的色卡 · 使用顺序见各节点</div>':''}
    ${assetPanel(p.assets)}${refs}
    <div class="section-title">相对当前发布</div>${fields}${delta(p.change)}
    <p class="mono small">${esc(p.flow)}　·　${p.entry} → ${p.exit}<br>SHA-256 · ${p.hash}</p>
    <p class="notice">${doPublish?'确认后重新绘制上面的校验请求。收到指定原图才切换，新版本只影响新单。':'预演只检查保存的草稿，不绘制，也不改变发布时的默认校验请求。'}</p>`;
}

export function flowList(s){
  const row=f=>`<div class="flow-row"><button class="flow-option ${s.flow.id===f.id?'selected':''}" data-act="switch" data-id="${f.id}">
      ${icon('canvas')}<span>${esc(f.name)}<small>${f.id} · r${f.rev}</small></span>${s.flow.id===f.id?icon('check',16):''}</button>
      ${['sample','branch','jury'].includes(f.id)?'':ib('shelf',f.archived?'return':'folder',f.archived?'重新显示':'收起草稿',`data-id="${f.id}"`,15)}
    </div>`;
  const saved=s.state.flows.filter(f=>f.archived);
  const shelf=saved.length?`<details class="shelf"><summary>${icon('folder',15)}已收起 · ${saved.length}</summary>${saved.map(row).join('')}</details>`:'';
  return `<div class="flow-picker"><header><strong>工作流</strong>${ib('rename','pen','重命名当前工作流')}</header>
    <section>${s.state.flows.filter(f=>!f.archived).map(row).join('')}${shelf}</section><footer>${button('new','add','新建工作流','accent')+button('duplicate','copy','新建副本')}</footer></div>`;
}
export const templates={
  blank:['grid','空白画布','从请求开始，自己连接每一步'],
  model:['spark','第一张模型图','支持 Nano Banana 或 GPT Image · 待选预设'],
  rewrite:['text','先改写再绘制','文字与图像模型独立选择，可分步确认'],
  layout:['spark','上游选择画幅','改写模型读取绘图能力，输出提示词与画幅'],
  reference:['library','参考图编辑','按版本选图，需单独许可和编辑预设'],
  sample:['frame','图书馆卡片','本机绘制、装裱、交付'],
  jury:['judge','三稿与盲审','合成参考、转写、三稿、程序评审与汇总'],
  branch:['split','条件分支','按关键词选择海岸或星空'],
  direct:['pen','单张直出','不经过评审，直接交付']
};
export function newForm(type,name){
  return `<label class="field"><span>工作流名称</span><input name="name" value="${esc(name)}" maxlength="40" autocomplete="off" autofocus required></label>
    ${type==='new'?`<div class="template-options">${Object.entries(templates).map(([k,[glyph,label,desc]])=>
       `<label><input type="radio" name="template" value="${k}" ${k==='blank'?'checked':''}>
       <span>${icon(glyph)}<b>${label}</b><small>${desc}</small></span></label>`).join('')}</div>`:
       (type==='duplicate'?'<p>保留这份画布的布局、参数和所有连线。原图和已发布版本不变。</p>':'')}`;
}
export function palette(specs, source, query='') {
  const needle=query.trim().toLocaleLowerCase(), groups=new Map();
  for(const d of Object.values(specs)){
    if(needle && ![d.key,d.label,d.description,d.group].join(' ').toLocaleLowerCase().includes(needle)) continue;
    const side=source?.side==='inputs'?'outputs':'inputs';
    let matches=source?d[side].filter(p=>p.kind===source.kind):[null];
    if(source?.side==='outputs' && ['enum','number','string','bool'].includes(source.kind)){
      if(d.key==='Detail')matches=[{key:'value',label:kinds[source.kind]}];
      if(d.key==='Generate' && source.kind==='enum')matches=[{key:'ratio',label:'比例'}];
    }
    for (const p of matches){
      const extra=p && (d[side].length>1||p.key==='ratio')?' · '+p.label:'';
      if(!groups.has(d.group)) groups.set(d.group,[]);
      groups.get(d.group).push(`<button data-act="add-node" class="palette-item" data-kind="${d.key}"
        data-port="${p?.key || ''}" title="${d.description}">${chip(d)}<span>${d.label}${extra}</span>
        ${d.simulated?'<span class="sim">模拟</span>':''}<small>${d.key}</small></button>`);
    }
  }
  return [...groups.entries()].map(([label,items])=>`<h4>${label}</h4>${items.join('')}`).join('') ||
     '<div class="empty-line">没有可连接的节点</div>';
}

function values(obj,run) {
  if(!obj) return '';
  if(obj.kind==='text') return `<p>${esc(obj.text)}</p>${assetPanel(obj.refs)}
    ${obj.notes?.length?`<p class="subtle">${obj.notes.map(esc).join(' · ')}</p>`:''}`;
  if(obj.kind==='image') return `<div class="trace-images">${thumb(run.id,obj,'放大中间原图')}</div>`;
  if(obj.kind==='batch') return `<div class="trace-images">${obj.items.map((it,i)=>thumb(run.id,it,'查看原稿 '+(i+1))).join('')}</div>`;
  if(obj.kind==='ballots') {
    return `<div class="votes">${obj.panel.map(seat=>`<details><summary>第 ${seat.seat} 席 · ${seat.rows.length} 票</summary>${
      seat.rows.map(v=>`<p><strong>#${seat.assignments[v.alias]+1} · ${v.score} 分</strong> 盲号 ${hex(v.alias)}<br>${esc(v.reason)}。${esc(v.concern)}。</p>`).join('')
    }</details>`).join('')}</div>`;
  }
  if(['enum','number','string','bool'].includes(obj.kind))return `<p>${kinds[obj.kind]} · ${esc(obj.value??'本次未提供')}</p>`;
  if(obj.kind==='skipped') return `<p>分支 ${esc(obj.branch)} 已选择 ${esc(obj.selected)}，此处跳过。</p>`;
  return `<p>${esc(obj.reason || '')}</p>`;
}
export function raw(obj,label='查看完整数据'){
  return `<details class="raw"><summary>${esc(label)}</summary><pre>${esc(JSON.stringify(obj,null,2))}</pre></details>`;
}
function selectionTable(step,run) {
  const decision=step.detail.decision, batch=step.inputs.ballots?.batch;
  if(short(step.type)==='Pick'){
    const item=step.outputs.image;
    return `<div class="section-title">按序选片 · ${esc(step.id)}</div>
      <p class="picked" data-step="${esc(step.id)}">从 ${esc(step.inputs.batch.node)} 取第 ${step.data.index} 稿
        · 图像来源 ${esc(item.node)} · ${hex(item.sha256)}</p>`;
  }
  if(!decision || !batch) return '';
  return `<div class="section-title">汇总选片 · ${esc(step.id)}　批次 ${esc(batch.node)} · ${decision.threshold} 分通过</div>
    <div class="decisions" data-step="${esc(step.id)}">${decision.results.map(r=>
      `<article>${thumb(run.id,batch.items[r.index-1],'放大第 '+r.index+' 稿')}<div>
        <strong>#${r.index} · ${r.score} 分</strong> <span class="tag ${decision.winner===r.index?'green':''}">${decision.winner===r.index?'本组入选':'本组落选'}</span>
        <small>${esc(batch.items[r.index-1].node)} · ${hex(batch.items[r.index-1].sha256)}</small>
        <p>${esc(r.decision)}</p></div></article>`).join('')}</div>`;
}
function stepRow(s,step,run,i,solo=false){
  const spec=s.specs[step.type], title=spec?.label || '固定旧原件';
  const meta=step.status==='completed'?'完成':step.status==='skipped'?'已跳过':'失败';
  const details=step.detail || {}, outputs=Object.entries(step.outputs);
  const main=step.outputs[details.selected] || outputs[0]?.[1];
  return `<details class="step" ${solo || step.status==='failed'?'open':''}>
    <summary>${icon('next',14)}<b>${esc(title)}</b><code>${esc(step.id)}</code>
      <small>${meta} · ${step.ms} ms</small></summary>
    <div class="step-body">${step.error?`<p class="error">${esc(step.error)}</p>`:''}
      ${spec?.fields?.length?`<div class="param-list">${spec.fields.map(f=>`<span>${esc(f.label)} · ${esc(fieldValue(f,step.data[f.key]))}</span>`).join('')}</div>`:''}
      ${details.selected?`<p>生效端口 · ${esc(details.selected)}</p>`:''}
      ${details.references && main?.kind!=='text'?assetPanel(details.references):''}
      ${details.notes && main?.kind!=='text'?`<p class="subtle">${details.notes.map(esc).join(' · ')}</p>`:''}
      ${outputs.length>1 ? outputs.map(([port,value])=>
        `<div class="trace-port" data-port="${esc(port)}"><b>${esc(port)} · ${port===details.selected?'生效':'跳过'}</b>${values(value,run)}</div>`
       ).join('') : values(main,run)}
      ${raw({inputs:step.inputs,outputs:step.outputs,detail:step.detail},'输入、输出与依据')}</div>
    </details>`;
}
const stateBadge=r=>`<span class="tag ${r.state==='delivered'?'green':r.pending?'':'warn'}">${states[r.state]}</span>`;
const idAttr=id=>`data-job="${id}"`;
export function runRows(runs,selected,releases) {
  if (!runs.length) return '<p class="empty-line">暂无这类运行</p>';
  return runs.map(r=>`<button class="run-item ${r.id===selected?'selected':''}" data-act="history-open" data-job="${r.id}">
    <div class="inline"><strong>${modes[r.mode]}</strong><small>${r.release || releases.find(v=>v.probe===r.id)?.id || 'r'+r.rev}</small>${stateBadge(r)}</div>
    <div class="run-source" title="${esc(r.flowName)} · ${r.flow}">${esc(r.flowName)} · r${r.rev}</div>
    <p>${esc(r.request)}</p>
    <div class="row-time"><code>${hex(r.id)}</code><small>${stamp(r.created)}</small></div></button>`).join('');
}
export function runDetail(s, r){
  const choices=r.trace.filter(t=>t.status==='completed' && (t.detail?.decision || short(t.type)==='Pick'));
  const notes=[...new Set(r.trace.flatMap(step=>step.detail?.notes || []))];
  return `<div class="detail-shell">
    <div class="inline detail-head"><div><div class="eyebrow">${modes[r.mode]} · ${r.release || '草稿 r'+r.rev}</div>
      <h2>${esc(r.flowName || r.flow)} ${stateBadge(r)}</h2></div>
      <div class="inline push">${button('branch-copy','canvas','复用当时的图','soft',idAttr(r.id))}
      ${button('retry','copy','用此请求试画','soft',idAttr(r.id))}
      ${r.ready?button('download','download','下载原图','accent',idAttr(r.id)):''}</div></div>
    ${['preview','step'].includes(r.mode) && !r.pending && s.state.flows.some(f=>f.id===r.flow && f.rev===r.rev)?
      `<div class="inline history-return">${button('restore-trial','back','回到此草稿','soft mini',idAttr(r.id))}
       <small>打开这次试跑和原输入，不重画。${r.state==='unknown'?'请先核对未决动作。':''}</small></div>`:''}
    <p class="run-text">${esc(r.request)}</p>
    ${notes.length?`<p class="ref-notes">${notes.map(esc).join(' · ')}</p>`:''}
    ${Object.keys(r.context || {}).length?raw(r.context,'请求上下文'):''}
    ${r.error?`<div class="notice error">${esc(r.error)}${r.errorNode?' · '+esc(r.errorNode):''}</div>`:''}
    ${r.ready?`<div class="history-art">${thumb(r.id,{},'放大交付原图')}</div>
      <div class="download-info">${sizeOf(r)} · PNG <span>SHA-256　${r.sha256}</span></div>`:''}
    ${r.pending?`<p>${icon('spin')} 正在处理 · ${esc(r.step||'已受理')}</p>`:''}
    ${models.actions(r)}
    ${r.receipt?`<div class="meter"><span>本次绘制 <b>${r.counts.draws}</b> 张</span>
      <span>程序评审 <b>${r.counts.judges}</b> 席</span><span>汇总 <b>${r.counts.aggregations}</b> 次</span>
      ${r.canReview?`<div class="inline push">${button('review','judge','固定原图重评','soft',idAttr(r.id))}${button('aggregate','select','只改汇总','soft',idAttr(r.id))}</div>`:''}
      </div>`:''}
    ${choices.some(t=>t.detail?.decision) && !r.canReview && r.reviewUnavailable?`<p class="notice">${esc(r.reviewUnavailable)}</p>`:''}
    ${r.parent?button('history-open','back','回到原运行 '+hex(r.parent),'plain',idAttr(r.parent)):''}
    ${choices.length>1?'<p class="notice">每次选片只对自己的候选组生效。后续节点还可改选和加工，交付以最后的 PNG 出口为准。</p>':''}
    ${choices.map(step=>selectionTable(step,r)).join('')}
    <div class="section-title">执行记录 · ${r.trace.length} 步</div>
    <div class="trace">${r.trace.map((step,i)=>stepRow(s,step,r,i)).join('')}</div>
    <div class="meta-info"><span>运行号</span><code>${r.id}</code>
      <span>作业号</span><code>${r.job}</code><span>已用草稿</span><code>${r.flow} · r${r.rev}</code>
      <span>请求与出口</span><code>${r.entry} → ${r.exit}</code><span>实际图摘要</span><code>${r.hash}</code></div>
    ${raw({graph:r.graph,receipt:r.receipt,assets:r.assets,seal:r.seal},'冻结工作流与原始回执')}</div>`;
}

export function versions(s){
  const state=s.state, active=state.active;
  return `<article class="versions-body"><div class="inline page-head"><div><div class="eyebrow">本机发布入口</div><h1>版本与回滚</h1></div>
    ${button('guide','command','独立调用','soft push')}</div>
    <section class="live-card"><div><b><span class="dot"></span> ${active} 在用</b>
      <p>${esc(state.releases.find(x=>x.id===active)?.name)} · ${esc(state.alias)} · 入口序号 ${state.epoch}</p></div>
      <code>POST　${location.origin}/v1/renders</code></section>
    <p class="subtle">切换只影响新单。已接收的任务、原图与画布草稿都保持原样。</p>
    <div class="section-title">已批准的工作流</div>
    <div class="versions-table">${state.releases.map(v=>`<section>
      <div class="version-num">${v.id}</div><div class="version-name"><b>${esc(v.name)}</b>
      <small>${v.flow} · r${v.rev} · ${v.legacy?'旧版 · 需重新发布':v.external?'模型外发':'仅本机'} · ${stamp(v.created)}</small></div>
      <code title="${v.hash}">${hex(v.hash)}</code>
      <div class="inline push">${button('branch-copy','copy','另存草稿','plain',idAttr(v.probe))}
        ${button('history-open','eye','校验图','plain',idAttr(v.probe))}
      ${v.id===active?'<span class="tag green">使用中</span>':button('activate','reset',v.seq<state.releases.find(a=>a.id===active).seq?'回滚到 '+v.id:'切换到 '+v.id,'soft',`data-id="${v.id}"`)}</div>
      </section>`).join('')}</div>
    <div class="section-title">入口切换记录</div>${state.routes.map(r=>`<div class="route-event">
      <span>${r.previous||'首次启用'} ${icon('arrow',13)} <b>${r.release}</b></span>
      <span>${r.action==='publish'?'发布':'回切'}</span><small>${stamp(r.created)}</small></div>`).join('')}
  </article>`;
}
