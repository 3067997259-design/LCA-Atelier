// The graph and saved node data are authoritative. Presentation never changes a field ID.
import {icon, esc, byId as $, short, kinds} from './icons.js';

const button=(action,title,attrs='',glyph='add')=>`<button type="button" class="soft mini" data-act="${action}" ${attrs}>${icon(glyph,15)}${esc(title)}</button>`;
const typeOptions={string:'文字',enum:'枚举',bool:'布尔',number:'数值'};
const portName=item=>'f_'+item.id;
const pick=(list,id)=>list.find(o=>o.id===id);
const note=text=>`<p class="notice">${esc(text)}</p>`;
const choice=(id,name,value)=>`<option value="${esc(id)}" ${value===id?'selected':''}>${esc(name)}</option>`;

export function outputs(node){
  if(!['LLM','FixedText'].includes(short(node.type)))return [];
  const data=node.data;
  if(data.field==='layout')return [{id:'ratio',name:'aspect_ratio',type:'enum',required:true}];
  if(data.field!=='custom' || !data.structure)return [];
  try {
    const items=JSON.parse(data.structure);
    return Array.isArray(items)?items.filter(item=>item&&typeof item.id==='string'&&
      /^[A-Za-z][A-Za-z0-9_]{0,23}$/.test(item.id) && Object.hasOwn(typeOptions,item.type)):[];
  } catch {return []}
}

export function specification(s,node){
  const base=s.specs[node.type], d=node.data;
  if(['LLM','FixedText'].includes(base.key)){
    const extra=outputs(node).map(item=>({
      key:portName(item),label:item.name+(item.required?'':' · 可选'),kind:item.type
    }));
    if(extra.length)return {...base,outputs:[...base.outputs,...extra]};
  }else if(base.key==='Generate' && d.aspect_ratio==='upstream'){
    return {...base,inputs:[...base.inputs,{key:'ratio',label:'画幅比例',kind:'enum'}]};
  }else if(base.key==='Detail'){
    return {...base,inputs:base.inputs.map(p=>p.key==='value'?{...p,kind:d.valueType}:p)};
  }
  return base;
}

export function displaced(s,node,data){
  const next={...node,data:{...node.data,...data}};
  const info=specification(s,next);
  const previous=specification(s,node);
  return s.flow.graph.edges.filter(e=>{
    if(e.source!==node.id&&e.target!==node.id)return false;
    const output=e.source===node.id, side=output?'outputs':'inputs', key=output?e.sourceHandle:e.targetHandle;
    const a=previous[side].find(p=>p.key===key),b=info[side].find(p=>p.key===key);
    if(output&&e.targetHandle==='ratio'&&!outputs(next).find(item=>portName(item)===key)?.required)return true;
    return !a||!b||b.kind!==a.kind;
  });
}
export function lossMessage(wires){
  if(!wires.length)return '';
  return `<div class="cfg-delta"><b>${wires.length} 条连线将失效</b>${wires.map(e=>
    `<small>${esc(e.source)}.${esc(e.sourceHandle)} → ${esc(e.target)}.${esc(e.targetHandle)}　·　${esc(e.id)}</small>`).join('')}</div>
    <label class="opt-in"><input type="checkbox" name="allowDisconnection" required>
      <span>同时断开这些线。不会替我改接其他字段，可撤销。</span></label>`;
}
export function trimEdges(graph,wires,form){
  if(!wires.length)return;
  if(!form?.has('allowDisconnection'))throw Error('请确认断开失效的线，或取消修改。');
  graph.edges=graph.edges.filter(e=>!wires.some(old=>old.id===e.id));
}

function sourceNode(s,node){
  let current=node;
  const seen=new Set();
  while(current && !seen.has(current.id)){
    seen.add(current.id);
    const wire=s.flow.graph.edges.find(e=>e.target===current.id && e.targetHandle==='text');
    current=pick(s.flow.graph.nodes,wire?.source);
    if(!current)return null;
    const name=short(current.type);
    if(['FixedText','LLM'].includes(name))return current;
    if(!['Detail','Template','Materials'].includes(name))return null;
  }
  return null;
}

// For interactive feedback, mirror the finite set intersection used by the service.
// The server verifies the actual schema, source chain, frozen values and permissions.
export function frameRules(reg,model,presetOnly=false){
  const protocol=model?.protocol||'gemini-v1beta/1';
  const rows=reg?.definitions?.[protocol]?.excludedFrames??model?.excludedFrames??model?.profile?.excludedFrames??[];
  return rows.filter(rule=>rule.operation==='*'||!presetOnly&&rule.operation===model?.capability);
}
export function frameIssue(reg,model,ratio,resolution,presetOnly=false){
  return frameRules(reg,model,presetOnly).find(rule=>rule.image_size===resolution&&rule.aspect_ratio===ratio);
}
function commonRatios(s,node,row){
  const d=node.data, preset=pick(s.reg?.presets||[],d.preset);
  const model=pick(s.reg?.models||[],preset?.model);
  const range=model?.aspect_ratios||s.reg?.definitions?.['gemini-v1beta/1']?.aspect_ratios||[];
  const resolution=d.image_size==='omit'?'':d.image_size||preset?.image_size;
  return range.filter(v=>v&&!frameIssue(s.reg,model,v,resolution)&&(!row.options||row.options.includes(v)));
}

export function wireIssue(s,from,to){
  if(!['ratio','value'].includes(to.handle))return '';
  const target=pick(s.flow.graph.nodes,to.which);
  if(!target||!['Generate','Detail'].includes(short(target.type)))return '';
  const path=sourceNode(s,target);
  if(path&&from.which!==path.id)return '应从同一文字路径的 '+path.id+' 获取字段。';
  if(to.handle!=='ratio')return '';
  const node=pick(s.flow.graph.nodes,from.which);
  const row=node&&outputs(node).find(r=>portName(r)===from.handle);
  if(!row?.required||row.type!=='enum')return '画幅只能连接必填枚举。';
  if(!commonRatios(s,target,row).length)return '没有共同可用的比例。请核对枚举、模型和分辨率。';
  return '';
}

export function ratioMismatch(s,node){
  const wire=s.flow.graph.edges.find(e=>e.target===node.id&&e.targetHandle==='ratio');
  const source=wire&&pick(s.flow.graph.nodes,wire.source);
  const row=source&&outputs(source).find(r=>portName(r)===wire.sourceHandle);
  return row&&!commonRatios(s,node,row).length?wire.source+'.'+wire.sourceHandle:'';
}

export function field(s,n,f){
  const k=f.key, value=n.data[k]??'';
  if(k==='skill'){
    const list=s.reg?.skills||[], missing=value&&!pick(list,value);
    const preset=pick(s.reg?.presets||[],n.data.preset);
    const suggested=pick(s.reg?.models||[],preset?.model)?.skills||[];
    return `<label class="field"><span>写作提示 · Skill</span>
      <select id="p-skill" name="skill" data-field="skill">
        ${choice('','不附加',value)}${missing?choice(value,'缺失 · '+value,value):''}
        ${list.map(item=>choice(item.id,(suggested.includes(item.id)?'推荐 · ':'')+item.name+' · r'+item.rev+(item.enabled?'':'（已停用）'),value)).join('')}
      </select></label>`;
  }
  if(k==='structure' || (short(n.type)==='FixedText' && k==='field')){
    return `<input type="hidden" name="${k}" value="${esc(value)}" data-field="${k}" id="p-${k}">`;
  }
  if(k==='readDownstream'){
    return `<label class="opt-in contract-read">
      <input type="checkbox" id="p-${k}" name="${k}" data-field="${k}" ${value?'checked':''}>
      <span>读取下游绘图能力</span></label>
      <small class="cfg-sub">开启后，文字模型会收到下游允许的选项和约束。请先看预演。</small>`;
  }
  return null;
}

function badges(items){
  const rows=[{id:'text',name:'prompt',type:'text',required:true},...items];
  return `<div class="field-badges">${rows.map(item=>`<div>
    <span class="kind ${item.type}"></span><b>${esc(item.name)}<code>${item.type==='text'?'text':esc(portName(item))}</code></b><small>${kinds[item.type]}${item.required?'':' · 可选'}</small>
  </div>`).join('')}</div>`;
}

export function panel(s,node){
  const type=short(node.type), d=node.data, parts=[];
  if(['LLM','FixedText'].includes(type) && ['layout','custom'].includes(d.field)){
    const items=outputs(node);
    parts.push(`<div class="contract-box">
      <div class="inline"><strong>${type==='LLM'?'结构化输出':'已固定的字段'}</strong>
        ${type==='LLM'?button('contract-edit','编辑字段',`data-id="${node.id}"`,'pen'):''}</div>
      ${badges(items)}
      <small>文字端口传递 prompt。其他字段按类型拖线。${d.field==='layout'?'将画幅连到图像生成的「画幅比例」输入。':''}</small>
      </div>`);
  }
  if(type==='Generate' && d.aspect_ratio==='upstream'){
    const link=s.flow.graph.edges.find(e=>e.target===node.id&&e.targetHandle==='ratio');
    const source=sourceNode(s,node);
    const list=source?outputs(source).filter(r=>r.type==='enum'&&r.required&&commonRatios(s,node,r).length):[];
    const active=link&&source?.id===link.source?list.find(r=>portName(r)===link.sourceHandle):null;
    parts.push(`<div class="contract-box"><strong>上游画幅</strong>
      ${link?active?
        `<small>${esc(link.source)}.${esc(link.sourceHandle)} · ${esc(active.name)}</small>
         <small>${short(source.type)==='FixedText'?'已固定，预演可见':'待生成'}　·　可用比例 ${esc(commonRatios(s,node,active).join('、'))}</small>`:
        note('请检查 '+link.source+'.'+link.sourceHandle+' → '+link.target+'.ratio。须接到同一文字路径的必填枚举，且至少一个比例可用。'):
        list.length?`<small>还需连线。选择同一文字路径上的必填枚举。</small>${list.map(item=>button('contract-link',
          '连接 '+item.name,`data-source="${source.id}" data-port="${portName(item)}" data-id="${node.id}"`,'link')).join('')}`:
        note('还需连线。请先连接输出画幅的改写节点，或添加含可用比例的必填枚举。')}
      </div>`);
  }
  if(['LLM','Generate'].includes(type)&&s.reg?.skills){
    const selected=pick(s.reg?.skills||[],d.skill);
    parts.push(`<div class="contract-skill">
      ${d.skill?selected?.enabled?`<details><summary>${esc(selected.name)} · r${selected.rev} · 将一同外发</summary><pre>${esc(selected.content)}</pre></details>`:
        note('写作提示缺失或已停用。请重新选择或关闭。'):''}
      ${button('manage','管理 Skill','data-kind="skill"','library')}</div>`);
  }
  return parts.join('');
}

function schemaEditor(ui,node){
  const {s,modal,commit,edited}=ui;
  let items=outputs(node).map(item=>({...item}));
  const originals=new Set(items.map(item=>item.id));
  if(!items.length)items=[{id:'ratio',name:'aspect_ratio',type:'enum',required:true}];
  const ratios=s.reg?.definitions?.['gemini-v1beta/1']?.aspect_ratios?.filter(Boolean);
  for(const row of items)if(row.type==='enum'&&!row.options)row.options=ratios||['1:1','3:4','16:9'];
  const build=()=>({field:'custom',structure:JSON.stringify(items)});
  modal('自定义输出字段',
    `<div class="schema-intro">
      <strong>prompt　·　必填文字</strong>
      <small>自动送入文字端口。可再加 1 至 6 个字段。字段 ID 用于连线，修改 JSON 键名会保留原线。</small>
      <small>名称为 1–24 个英文字母、数字或下划线，首位用字母。禁止密钥、地址、指令等保留名称。</small>
      <small>文字最多 2048 字，数值范围为 −1,000,000 至 1,000,000。为画幅连线时，请使用必填枚举。</small>
    </div>
    <div id="schema-items"></div>
    <div class="inline"><button id="more-field" type="button" class="soft">${icon('add',16)}添加字段</button><small id="schema-count"></small></div>
    <div id="schema-impact"></div>`,
    '应用结构',async form=>{
      const data=build(), lost=displaced(s,node,data);
      const graph=structuredClone(s.flow.graph);
      trimEdges(graph,lost,form);
      const next=await edited({op:'set',id:node.id,data},graph);
      commit(next.graph);
    },'provider-edit');
  const form=$('modalForm');
  const pattern='[A-Za-z][A-Za-z0-9_]{0,23}';
  function update(){
    const data=build();
    $('schema-count').textContent=items.length+' / 6 个字段　·　'+[...data.structure].length+' / 4096 字';
    $('more-field').disabled=items.length>=6;
    const lost=displaced(s,node,data);
    $('schema-impact').innerHTML=lossMessage(lost);
    for(const item of $('schema-items').querySelectorAll('.schema-item')){
      const row=items[Number(item.dataset.index)],out=item.querySelector('.schema-loss');
      const affected=lost.filter(edge=>edge.source===node.id && edge.sourceHandle===portName(row));
      out.hidden=!affected.length;
      out.textContent='将断开 '+portName(row)+' → '+affected.map(e=>e.target+'.'+e.targetHandle).join('、')+'。请在下方确认。';
    }
  }
  function render(){
    $('schema-items').innerHTML=items.map((item,i)=>`<article class="schema-item" data-index="${i}">
      <div class="inline"><strong>字段 ${i+1}</strong>
        <button type="button" class="plain mini" data-remove="${i}" ${items.length===1?'disabled':''}>${icon('trash',14)}移除</button></div>
      <div class="cfg-pair">
        <label class="field"><span>字段 ID</span><input name="id${i}" data-prop="id" required pattern="${pattern}"
          maxlength="24" value="${esc(item.id)}" ${originals.has(item.id)?'readonly':''}></label>
        <label class="field"><span>JSON 键名</span><input name="name${i}" data-prop="name" required
          pattern="${pattern}" maxlength="24" value="${esc(item.name)}"></label>
      </div>
      <div class="cfg-pair">
        <label class="field"><span>字段类型</span>
          <select name="type${i}" data-prop="type">${Object.entries(typeOptions).map(([key,v])=>choice(key,v,item.type)).join('')}</select>
        </label>
        <label class="opt-in"><input type="checkbox" name="required${i}" data-prop="required" ${item.required?'checked':''}><span>必填</span></label>
      </div>
      ${item.type==='enum'?`<label class="field"><span>允许值 · 每行一个，最多 12 项，每项最多 40 字</span>
        <textarea name="options${i}" data-prop="options" rows="3" required>${esc((item.options||[]).join('\n'))}</textarea></label>`:''}
      <small class="schema-loss notice" hidden></small>
      </article>`).join('');
    update();
  }
  $('schema-items').oninput=e=>{
    const key=e.target.dataset.prop;
    if(!key)return;
    const index=Number(e.target.closest('[data-index]').dataset.index);
    const row=items[index];
    row[key]=key==='required'?e.target.checked:key==='options'?e.target.value.split('\n'):e.target.value;
    if(key==='type'){
      if(row.type==='enum')row.options=[];
      else delete row.options;
      render();
      form.elements.namedItem('type'+index).focus();
    }else update();
  };
  $('schema-items').onclick=e=>{
    const remove=e.target.closest('[data-remove]');
    if(!remove||items.length<=1)return;
    items.splice(Number(remove.dataset.remove),1);
    render();
  };
  $('more-field').onclick=()=>{
    if(items.length>=6)return;
    let n=1;
    while(items.some(r=>[r.id,r.name].includes('field'+n))||originals.has('field'+n))n++;
    items.push({id:'field'+n,name:'field'+n,type:'string',required:true});
    render();
    form.elements.namedItem('id'+(items.length-1)).select();
  };
  render();
}

export function select(ui,field){
  const {s,board,commit,modal}=ui;
  const node=board.node(field.form.dataset.key), type=short(node.type), key=field.dataset.field;
  const next=field.value, old=node.data[key];
  const shape=key==='field' && type==='LLM' || key==='valueType' && type==='Detail' ||
    key==='aspect_ratio'&&(next==='upstream'||old==='upstream');
  if(!shape||next===old)return false;
  field.value=old;
  if(key==='field' && next==='custom'){
    schemaEditor(ui,node);return true;
  }
  const patch={[key]:next};
  if(key==='field'&&'structure' in node.data)patch.structure='';
  const lost=displaced(s,node,patch);
  const apply=form=>{
    const graph=structuredClone(s.flow.graph);
    trimEdges(graph,lost,form);
    Object.assign(pick(graph.nodes,node.id).data,patch);
    commit(graph);
  };
  if(lost.length||key==='field'&&old==='custom'){
    modal('更改字段与连线',note('更改当前草稿的字段。保存前可撤销，已交付图片保持原样。')+lossMessage(lost),
      '确认修改',apply,'provider-edit');
  }else apply();
  return true;
}
export async function handle(ui,name,el){
  const {board,edited,commit}=ui;
  if(name==='contract-edit')return schemaEditor(ui,board.node(el.dataset.id));
  if(name==='contract-link'){
    const result=await edited({op:'connect',source:el.dataset.source,sourceHandle:el.dataset.port,
      target:el.dataset.id,targetHandle:'ratio'});
    commit(result.graph);
  }
}

export function matches(node,record){
  if(node.data.field!==record.field)return false;
  if(record.field!=='custom')return true;
  const rows=outputs(node);
  return rows.length===record.schema?.length && rows.every((row,i)=>{
    const source=record.schema[i];
    return ['id','name','type','required'].every(k=>row[k]===source[k]) &&
      JSON.stringify(row.options)===JSON.stringify(source.options);
  });
}
export function result(record){
  if(!record?.schema?.length)return '';
  return `<div class="typed-results">${record.schema.map(row=>{
    const value=record.values?.[row.id];
    return `<div>
      <small><span class="kind ${row.type}"></span>${esc(row.name)} · ${kinds[row.type]} · ${esc(portName(row))}</small>
      <strong>${esc(value??'本次未提供')}</strong></div>`;
  }).join('')}</div>`;
}

function downstream(policy){
  const labels={aspect_ratio:'画幅比例',image_size:'分辨率',size:'像素尺寸',quality:'质量'};
  const rows=Object.entries(policy.fields||{}).map(([key,field])=>{
    const value=field.locked?(field.omitted?'不发送':field.value):field.allowed.join(' / ');
    return `<div><small>${labels[key]||esc(key)} · ${field.locked?'已锁定':'允许上游选择'}</small><strong>${esc(value)}</strong></div>`;
  }).join('');
  const refs=policy.references;
  return `<div class="contract-box">
    <strong>读取下游绘图能力 · 发给文字模型</strong>
    <div class="param-sources">${rows}</div>
    ${refs?`<small>已选 ${refs.selected} 张参考图 · 最多 ${refs.allowed} 张。此处仅传数量。</small>`:''}
    <details class="cfg-meta"><summary>查看约束原文</summary><pre>${esc(JSON.stringify(policy,null,2))}</pre></details>
  </div>`;
}
export function outbound(a){
  const skill=a.skill;
  const policy=a.downstream;
  const schema=a.schema;
  const locked=Object.entries(a.restricted||{});
  const link=a.ratioBinding;
  return `${skill?`<details class="cfg-meta"><summary>写作提示 · ${esc(skill.name)} r${skill.rev}</summary>
       <small>${a.kind==='text'?'追加到系统提示词':'追加到绘图前缀'} · ${esc(skill.id)}　SHA-256 ${esc(skill.sha256?.slice(0,8))}</small><pre>${esc(skill.content)}</pre></details>`:''}
    ${policy?downstream(policy):''}
    ${schema?.length?`<details class="cfg-meta"><summary>结构化输出约定 · prompt + ${schema.length} 个字段</summary>
      ${badges(schema)}
      <pre>${esc(JSON.stringify(schema,null,2))}</pre></details>`:''}
    ${locked.length?`<div class="cfg-delta"><small>画室校验范围 · ${a.readDownstream?'也告知改写模型':'未自动附加下游能力'}</small>
      ${locked.map(([key,values])=>`<small>${esc(key)}　${values.map(esc).join(' / ')}</small>`).join('')}</div>`:''}
    ${link?`<div class="cfg-delta">
      <small>画幅来源　${esc(link.node)}.${esc(link.port)} · ${link.pending?'待生成':'已固定'}</small>
      <small>仅接受　${link.allowed.map(esc).join(' / ')}。不符合时不请求绘图。</small>
    </div>`:''}`;
}
