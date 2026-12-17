// All URLs in UI requests are local. Graph data contains references, never credentials.
import {icon, esc, byId as $, short, stamp, hex, sizeOf} from './icons.js';
import * as contract from './contract.js';

const btn=(act,label,cls='soft',attrs='',glyph='')=>
  `<button type="button" data-act="${act}" class="${cls}" ${attrs}>${glyph?icon(glyph,16):''}${esc(label)}</button>`;
const opt=(v,label,sel)=>`<option value="${esc(v)}" ${v===sel?'selected':''}>${esc(label)}</option>`;
const ref=(rows,id)=>rows.find(o=>o.id===id);
const fields=(key,label,html)=>`<label class="field"><span>${esc(label)}</span>${html}</label>`;
const input=(name,label,value='',attrs='')=>fields(name,label,`<input name="${name}" value="${esc(value)}" autocomplete="off" ${attrs}>`);
const choice=(name,label,values,current,attrs='')=>fields(name,label,`<select name="${name}" ${attrs}>${
  values.map(([k,v])=>opt(k,v,current)).join('')}</select>`);
const toggle=(name,label,yes=false,required=false)=>`<label class="opt-in"><input name="${name}" type="checkbox" ${yes?'checked':''} ${required?'required':''}><span>${esc(label)}</span></label>`;
const labels={connection:'连接',model:'模型',preset:'预设',material:'素材',grant:'授权',skill:'Skill'};
const tabs={connection:'连接',model:'模型',preset:'预设',material:'素材库',grant:'用量与授权',skill:'写作提示'};
const verbs={image:'文字生成图像',edit:'参考图编辑',text:'文字改写'};
const roles={actor:'可见人物',wide:'场景全景',close:'场景近景',object:'物品',style:'画风'};
const sizes={'':'不发送尺寸',auto:'自动','1024x1024':'1024 × 1024 · 方形','1536x1024':'1536 × 1024 · 横向','1024x1536':'1024 × 1536 · 竖向'};
const quality={'':'不发送质量',auto:'自动',low:'低',medium:'中',high:'高'};
const google='gemini-v1beta/1', openai='openai-v1-inline/1';
const protocols={[openai]:'OpenAI 同协议',[google]:'Google Gemini 原生'};
const protocolName=c=>protocols[c?.protocol]||'协议未知';
const routeName=c=>c.proxyPort?'本机 HTTP 代理 127.0.0.1:'+esc(c.proxyPort)+' · CONNECT':'直连';
const googleImages=p=>p?.actions?.some(a=>a.protocol===google && a.kind!=='text');
export const outputGrant=p=>googleImages(p)?{acceptOutput:'variable'}:{};
const params={
  size:{label:'尺寸',list:'sizes',values:sizes},
  quality:{label:'质量',list:'qualities',values:quality},
  aspect_ratio:{label:'画幅比例',list:'aspect_ratios',values:{'':'不发送比例'}},
  image_size:{label:'分辨率',list:'image_sizes',values:{'':'不发送分辨率'}}
};
const axes=protocol=>protocol===google?['aspect_ratio','image_size']:['size','quality'];
const axisList=(m,k)=>m?.[params[k].list]||[''];
const axisLabel=(k,value)=>value==='upstream'?'读取上游画幅':params[k].values[value]??value;
const used=(data,preset,key)=>data?.[key]==='omit'?'':data?.[key]||preset?.[key]||'';
const source=(data,key)=>data?.[key]==='upstream'?'上游':data?.[key]==='omit'?'节点不发':data?.[key]?'节点固定':'预设';
const issueFor=(reg,m,p,d,presetOnly=false)=>
  contract.frameIssue(reg,m,used(d,p,'aspect_ratio'),used(d,p,'image_size'),presetOnly);
const ruleText=r=>r.aspect_ratio?`${r.image_size} 与 ${r.aspect_ratio} 不可同用。`:
  `${r.image_size} 参考图编辑需指定画幅或读取上游画幅，以免跟随过宽或过高的参考图。`;
function localLimit(reg,m){
  const limit=reg?.definitions?.[m?.protocol]||m?.profile||m;
  const max=limit?.maxSide?'画室长边上限 '+limit.maxSide+' 像素。':'';
  const rules=contract.frameRules(reg,m).filter(r=>!m?.image_sizes||m.image_sizes.includes(r.image_size));
  return esc(max+rules.map(ruleText).join(''));
}
export function paramLine(protocol,preset,data=null){
  return axes(protocol).map(k=>axisLabel(k,used(data,preset,k))).join(' · ');
}
const origins={upstream:'上游',omit:'节点不发',node:'节点固定',preset:'预设',default:'供应商默认'};
function sourceTags(protocol,preset,data,recorded){
  return `<div class="param-sources">${axes(protocol).map(k=>{
    const origin=origins[recorded?.[k]]||(!data?.[k]&&!preset?.[k]?'供应商默认':source(data,k));
    return `<div><small>${params[k].label} · ${origin}</small><strong>${esc(origin==='上游'&&!used(data,preset,k)?'待生成':axisLabel(k,used(data,preset,k)))}</strong></div>`;
  }).join('')}</div>`;
}
function accepts(m,p,d,k){
  const range=axisList(m,k);
  if(k==='aspect_ratio'&&d?.[k]==='upstream')return range.some(Boolean);
  return range.includes(used(d,p,k));
}
function containsCompat(reg,m,p,d){
  if(!m || !p)return false;
  if(issueFor(reg,m,p,d))return false;
  return axes(m.protocol).every(k=>axisList(m,k).includes(p[k]||'') && accepts(m,p,d,k)) &&
    Object.keys(params).every(k=>axes(m.protocol).includes(k) || !(d?.[k]||p[k]));
}
const statuses={reserved:'已预留',sending:'正在发送或等待回执',confirmed:'已返回',unknown:'待核对',acknowledged:'已人工核销',blocked:'依赖已变，已拦截',
  rejected:'明确拒绝',released:'未发送',expired:'已过期',revoked:'已撤销',unbound:'需重新授权',active:'已批准',single:'仅限原试跑'};
const tab=(key)=>`data-kind="${key}"`;
const keyOf=(r)=>`data-id="${r.id}"`;
const stateTag=(ok,yes,no)=>`<span class="tag ${ok?'green':'warn'}">${ok?yes:no}</span>`;
const heading=(text,small='')=>`<div class="inline provider-title"><h3>${text}</h3>${small}</div>`;
const hint=(msg)=>`<p class="notice">${msg}</p>`;
const normalize='向模型发送去除元数据的白底 RGB PNG，像素尺寸不变。素材原始文件只在本机保存。';
function bind(reg,preset){
  const p=ref(reg.presets,preset), m=ref(reg.models,p?.model), c=ref(reg.connections,m?.connection);
  return {p,m,c,ok:p?.enabled && m?.enabled && c?.enabled && c.configured && !m.receiverChanged && m.protocol===c.protocol};
}
function operation(s,n){
  if(short(n.type)==='LLM')return 'text';
  const wire=s.flow.graph.edges.find(e=>e.target===n.id && e.targetHandle==='text');
  if(!wire)return null;
  const prior=ref(s.flow.graph.nodes,wire.source);
  return prior&&short(prior.type)==='Materials'?'edit':'image';
}
function proof(m,c){
  const r=m.evidence;
  const origin=m.declared==='builtin'?'内置档案':'人工声明';
  const summary=r?.modelRev===m.rev && r?.connectionRev===c?.rev ?
    `<small class="verified">${r.test?'隔离协议通过':'有成功回执'} · ${stamp(r.time)}<br>${verbs[r.kind]}${r.kind==='text'?'':' · '+esc(paramLine(c.protocol,r))}</small>`:
    '<small>当前配置未实测</small>';
  return `<div class="proof-source"><span>${origin}</span>${summary}</div>`;
}
function infoDetails(m,p){
  const modality=k=>({text:'文字',image:'图像'})[k]||'未知';
  const ranges=axes(m.protocol).map(k=>{
    const values=axisList(m,k),meta=m.fields?.[k];
    const range=values.map(v=>esc(axisLabel(k,v))).join(' / ');
    const hint=meta?`<small>${esc(meta.summary)}　·　${meta.canOmit?'可省略，默认不发送':'不可省略，请在预设中选值'}</small>`:'';
    return `<div class="field-meta"><small><b>${params[k].label}</b>　${esc(meta?.field||k)}</small>
      <small>${meta?.type==='string'?'枚举文字':'枚举'}　·　${esc(meta?.unit||'单位未知')}</small>
      <small>${range}</small>${hint}</div>`;
  }).join('');
  const context=m.context??p?.context;
  return `<details class="cfg-meta"><summary>能力与来源</summary>
    <small>${esc(m.protocol)}　·　${verbs[m.capability]}${m.capability==='edit'?' · 最多 '+esc(m.max_refs)+' 张 PNG 参考图':''}</small>
    <small>${m.inputs?.map(modality).join(' + ')||'未知'}　→　${modality(m.output)}</small>
    ${m.capability!=='text'?ranges+`<small>「不发送」省略该字段。${m.protocol===google?'比例为宽∶高，分辨率为输出档位。':'自动会显式发送 auto，尺寸为宽 × 高（像素）。'}</small>`:''}
    <small>上下文　${context?esc(context)+' tokens':'未知'}　·　价格　${esc(m.price??p?.price??'未知')}</small>
    <small>能力版本　${esc(m.edition||'未知')}　·　声明时连接 r${esc(m.declaredAtRev??'未知')}</small>
    ${m.declared==='builtin'&&p?.source?`<small>${esc(p.name)} · 内置资料 · ${esc(p.asOf)}<br>${esc(p.source)}</small>`:'<small>作者在本机声明。未验证的选项需按实际供应商文档核对。</small>'}
    ${p?.notes?`<small>${esc(p.notes)}</small>`:''}
    ${m.capability!=='text'&&m.protocol===google?`<small>${localLimit(null,m)}</small>`:''}
    </details>`;
}
function token(mat){return `${mat.id}@${mat.version}:${mat.purpose}`}
function previewRef(mat,i=''){
  return `<div class="material-ref">
    <img alt="${esc(mat.label)}" data-src="/api/materials/${mat.id}/${mat.version}">
    <div><b>${i!==''?(i+1)+' · ':''}${esc(mat.label)}　v${mat.version}</b>
    <small>${roles[mat.purpose]} · ${sizeOf(mat.image)} · ${mat.id}${mat.permissionRev?' · 许可 r'+mat.permissionRev:''}</small>
    <small title="${esc(mat.image.sha256)}">外发 PNG　${hex(mat.image.sha256)}</small></div></div>`;
}
const enable=(rec)=>toggle('enabled','启用此'+labels[rec.kind],rec.enabled!==false);
const edit=(kind,id)=>btn('model-edit','编辑','plain mini',tab(kind)+' data-id="'+id+'"','pen');
const change=(r)=>btn('model-toggle',r.enabled?'停用':'启用',r.enabled?'plain mini danger-text':'plain mini',tab(r.kind)+' '+keyOf(r));
const types=(arr)=>arr.map(o=>[o.id,displayName(o)]);
function displayName(o){return o.name+' · '+o.id+(o.enabled?'':'（已停用）')}
const attributes=(kind,record)=>tab(kind)+' '+keyOf(record);
const itemKey=(kind)=>kind+'_'+crypto.randomUUID().slice(0,8);
function links(reg,kind,rec) {
  const selected=reg.references.filter(r=>{
    if(r.release||kind==='skill')return r[kind]===rec.id;
    const {p,m,c}=bind(reg,r.preset);
    return ({connection:c?.id,model:m?.id,preset:p?.id})[kind]===rec.id;
  });
  return selected.length ? `<details class="usage-links"><summary>引用 · ${selected.length} 处</summary>
     ${selected.map(r=>`<small>${esc(r.release || r.flow+' · r'+r.rev)} › ${esc(r.node)}</small>`).join('')}</details>`:'';
}
function rows(reg,kind){
  const add=btn('model-edit',kind==='model'?'手填模型':kind==='material'?'导入素材':kind==='skill'?'添加 Skill':'添加'+labels[kind],['model','connection'].includes(kind)?'soft':'accent',tab(kind),'add');
  const deps=kind==='model' && !reg.connections.length?'connection':kind==='preset' && !reg.models.length?'model':null;
  const titles={connection:'连接到供应商', model:'模型档案',preset:'可复用的参数',material:'按版本保存的参考图',skill:'写作提示 · Skill'};
  const desc={skill:'将反复使用的画风说明或镜头要求存成本地纯文本，按节点选用。选用后会随提示词一起外发。',
    connection:'保存仅做本地检查。API Key 由当前 Windows 用户加密保管，不提供明文读回。',
    model:'可选用内置资料或手填模型 ID。目录信息仅供核对，实际能力以试跑为准。',
    preset:'在画布按预设选择模型。调整后请重新预演。更换发布设置需再次授权。',
    material:'新版本不会覆盖原件。选择可见主体和具体场景，默认所有素材仅限本机。'};
  const quick=kind==='connection'?btn('model-google','Google Gemini 原生','accent','','spark'):
      kind==='model'?btn('model-builtin','从内置选择','accent','','library'):'';
  let html=heading(titles[kind],deps?'':`<div class="inline cfg-tools">${quick}${add}</div>`)+`<p class="small">${desc[kind]}</p>`;
  if(deps) return html+btn('manage','先设置'+labels[deps],'soft',tab(deps),'back');
  const items=reg[kind+'s'];
  if(!items.length){
    const tips={skill:'在此添加第一份 Skill。节点中的「写作提示」可按需选择，也可以留空。',
      connection:'选「Google Gemini 原生」配置 Nano Banana，也可以添加 OpenAI 同协议连接。',
      model:'先选择连接，按用途建立文字生成图像、参考图编辑或文字改写档案。',
      preset:'将模型与常用参数存为预设。回到画布时，点击图像生成节点选择它。',
      material:'在本机保存后，可单独授权特定版本给指定连接。'};
    return html+`<div class="model-empty">${icon(kind==='material'?'library':'spark',29)}
      <strong>暂无${labels[kind]}</strong><small>${tips[kind]}</small></div>`;
  }
  const rendered=items.map(r=>{
    if(kind==='material'){
      const receivers=reg.permissions.filter(p=>p.material===r.id && p.version===r.version && p.enabled &&
          ref(reg.connections,p.connection)?.rev===p.connectionRev && ref(reg.connections,p.connection)?.configured);
      const use=reg.references.filter(v=>v.selection?.split(',').map(x=>x.trim()).includes(token(r)) ||
          v.refs?.some(a=>a.id===r.id && a.version===r.version));
      return `<article class="cfg-item">${previewRef(r)}
        <div class="perm">${receivers.length?'可发至 '+receivers.map(p=>esc(ref(reg.connections,p.connection)?.name)).join('、'):'仅限本机'}
        · ${use.length} 处引用</div>
        <details><summary>原件与引用</summary><small>${esc(r.image.format)} · SHA-256 ${r.image.original}</small>
        ${use.map(u=>`<small>${esc(u.release||u.flow)} › ${esc(u.node)}</small>`).join('')}</details>
        <footer>${btn('model-edit','导入新版','plain mini',attributes('material',r))}
        ${btn('material-permit','外发许可','soft mini',keyOf(r)+' data-version="'+r.version+'"')}</footer></article>`;
    }
    let info='';
    if(kind==='skill'){
      info=`<p class="skill">${esc(r.content)}</p><small>${[...r.content].length} 字 · SHA-256 ${hex(r.sha256)}</small>${r.source?`<small>来源 ${esc(r.source)} r${r.sourceRev}</small>`:''}`;
    }else if(kind==='connection'){
      info=`<code>${esc(r.base)}</code><small>${protocolName(r)} · ${routeName(r)} · ${r.timeout} 秒 · ${r.configured?'凭据已绑定 '+esc(r.keyRef):'请重新绑定 Key'}</small>`;
    }else if(kind==='model'){
      const c=ref(reg.connections,r.connection);
      info=`<code>${esc(r.modelId)}</code><small>${esc(c?.name)} · ${verbs[r.capability]}</small>${proof(r,c)}
      ${r.receiverChanged?hint('收件方已变，原声明暂不可用。请编辑此模型并重新核对。'):r.protocol!==c?.protocol?hint('连接协议已更改，请重新核对档案。'):''}
      ${r.skills?.length?`<small>推荐 Skill　${r.skills.map(id=>esc(ref(reg.skills,id)?.name||id)).join('、')}</small>`:''}
      ${infoDetails(r,r.profile)} `;
    }else{
      const {m,c,ok}=bind(reg,r.id);
      info=`<small>${esc(c?.name)} › ${esc(m?.modelId)} · ${verbs[m?.capability]}</small>
        <small>${m?.capability==='text'?'文字':esc(paramLine(c?.protocol,r))}${r.prefix?' · 含固定提示词':''}${!ok?' · 暂不可用':''}</small>`;
    }
    return `<article class="cfg-item">
      <div class="inline"><strong>${esc(r.name)}</strong>${stateTag(r.enabled,'已启用','已停用')}</div>
      <small>${esc(r.id)} · r${r.rev}</small>${info}${links(reg,kind,r)}
      <footer>${edit(kind,r.id)}
        ${kind==='connection'&&r.configured&&r.enabled&&r.protocol===google?btn('model-directory','读取目录','soft mini',keyOf(r),'search'):''}
        ${kind==='skill'?btn('model-skill-history','修订历史','soft mini',keyOf(r),'history')+
          btn('model-skill-copy','复制','plain mini',keyOf(r),'copy'):''}
        ${kind==='model'&&!r.receiverChanged?btn('model-copy','复制','plain mini',keyOf(r),'copy'):''}${kind==='connection' && r.configured?btn('model-forget','撤销密钥','plain mini',keyOf(r)):''}${change(r)}</footer></article>`;
  });
  const next={connection:'model',model:'preset'}[kind];
  return html+`<div class="cfg-list">${rendered.join('')}</div>`+
     (next?btn('manage','下一步 · '+tabs[next],'soft next-setting',tab(next),'next'):'');
}

function usage(reg,history){
  const u=reg.usage;
  return heading('本机外发账本',btn('manage','刷新','plain mini',tab('grant'),'refresh'))+
    `<div class="meter provider-usage"><span>已预留 <b>${u.reserved}</b></span><span>已确认 <b>${u.confirmed}</b></span>
       <span>待核对 <b>${u.unknown}</b></span><span>未发送 <b>${u.released}</b></span></div>
    <p class="small">单位为外部请求。已确认包括明确拒绝、已返回和人工核销。金额未知，用量与结算以供应商为准。停用连接可以阻止新外发。</p>
    <div class="section-title">发布授权 · 上限按动作次数计算</div>
    ${reg.grants.filter(g=>g.scope==='api').map(g=>`<article class="quota-row"><div>
      <strong>${g.target}　${statuses[g.status]} · 剩余 ${g.remaining} / ${g.cap}</strong>
      <small>预留 ${g.reserved}　已确认 ${g.confirmed}　待核对 ${g.unknown}　未用 ${g.unused}　并发 ${g.parallel}</small>
      <small>有效至 ${new Date(g.expires*1000).toLocaleString('zh-CN')}</small></div>
      ${['active','blocked'].includes(g.status)?btn('model-revoke','撤销授权','plain danger-text',keyOf(g)):''}</article>`).join('')||'<small>没有公开的外发授权</small>'}
    <div class="section-title">最近动作 · 选中一项查看供方回执</div>
    ${history.actions.map(a=>`<button type="button" class="quota-row jump" data-act="model-run" data-job="${a.run}">
       <div><strong>${esc(a.spec.model)} · ${verbs[a.kind]}</strong>
       <small>${stamp(a.created)} · ${hex(a.id)} · ${esc(a.node)}${a.spec.test?' · 隔离测试':''}</small></div>
       <span>${statuses[a.state]} ${icon('next',14)}</span></button>`).join('')||'<small>尚无外部动作</small>'}
     <details class="audit"><summary>近期授权和处置记录</summary><pre>${esc(JSON.stringify(history.events,null,2))}</pre></details>`;
}

export async function refreshModels(s,request){
  s.reg=await request('/api/providers');
}

export async function manage(ui,kind='connection'){
  const {s,request,modal}=ui;
  await refreshModels(s,request);
  const reg=s.reg;
  const contents=kind==='grant'?usage(reg,await request('/api/actions')):rows(reg,kind);
  modal('模型管理',`<div class="models-grid"><aside>
    ${Object.entries(tabs).filter(([id])=>id!=='skill'||reg.skills).map(([id,label],i)=>btn('manage',label,'cfg-tab '+(id===kind?'on':''),tab(id),
        ['link','spark','tune','library','history','text'][i])).join('')}
    <p><span>Atelier · M2.4</span><br>${reg.test?'隔离测试 · 仅假密钥':'生产配置 · 无自动连接'}</p></aside>
    <div class="cfg-panel">${contents}</div></div>`,'',null,'provider-manager',
      btn('return-canvas','完成','soft mini','','check'));
}

function localComparison(record,m){
  const notes=[];
  if(record.inputTokenLimit&&m.context&&record.inputTokenLimit!==m.context){
    notes.push('目录输入上限 '+record.inputTokenLimit+'，本机档案上下文 '+m.context+'。两者可能口径不同。');
  }
  if(record.supportedGenerationMethods&&!record.supportedGenerationMethods.includes('generateContent')){
    notes.push('目录未列出本连接需要的 generateContent。');
  }
  if(m.capability!=='text'){
    notes.push('目录未列出图像输出和以下参数。');
    for(const k of axes(m.protocol))notes.push(params[k].label+' '+axisList(m,k).map(v=>axisLabel(k,v)).join(' / '));
  }
  return `<div class="catalog-match"><small class="warn">本机已有 ${esc(m.name)} · ${verbs[m.capability]} · ${m.declared==='builtin'?'内置档案':'人工声明'}，不会覆盖</small>
    ${notes.length?`<details><summary>对照差异</summary>${notes.map(note=>`<small>${esc(note)}</small>`).join('')}</details>`:''}</div>`;
}

// A stop request applies to this one read. It cannot recall any page already sent.
async function readDirectory(request,c,pages){
  const scope={id:c.id,rev:c.rev,ticket:crypto.randomUUID().replaceAll('-','')};
  const form=$('modalForm'), dismiss=form.querySelector('footer [data-act="dismiss"]');
  const locked=[...form.querySelectorAll('header button,select,input')];
  for(const field of locked)field.disabled=true;
  dismiss.hidden=true;
  const status=document.createElement('small'), stop=document.createElement('button');
  status.className='directory-note';
  status.setAttribute('role','status');
  status.textContent=pages>1?'已发出的请求无法收回。可以停止后续页。':'仅读取首页。已发出的请求无法收回。';
  form.querySelector('.modal-body').append(status);
  stop.type='button';
  stop.className='soft';
  stop.textContent='停止读取后续页';
  if(pages>1)dismiss.after(stop);
  stop.onclick=async()=>{
    stop.disabled=true;
    status.textContent='已向画室申请停止后续页…';
    try{
      const ack=await request('/api/provider/directory-cancel',scope);
      status.textContent=ack.cancelled?'已停止后续页，正在等待本页结束。':'本次读取已结束或未开始。';
      if(!ack.cancelled)stop.disabled=false;
    }catch{
      status.textContent='尚未确认停止，可能仍在读取。可再次申请停止。';
      stop.disabled=false;
    }
  };
  try{
    return await request('/api/provider/directory',{...scope,pages,confirm:true});
  }finally{
    stop.remove();status.remove();
    dismiss.hidden=false;
    form.elements.namedItem('confirmed').checked=false;
    for(const field of locked)field.disabled=false;
  }
}

// The catalog is opt-in and transient. It cannot create a model or grant by itself.
function directory(ui,c){
  if(c.protocol!==google || !c.enabled || !c.configured)throw Error('请先启用 Google 原生连接并绑定 Key。');
  const {s,modal,request}=ui;
  const back=btn('manage','返回连接','plain mini',tab('connection'),'back');
  modal('确认读取模型目录',
    `<p>${esc(c.name)}　·　${protocolName(c)}　·　r${c.rev}</p><code>GET　${esc(c.base)}/models</code>
    <small>${routeName(c)}</small>
    ${choice('pages','最多请求次数',[['1','1 次 · 只读首页'],['2','2 次 · 最多两页'],['3','3 次 · 最多三页']],'1')}
    ${hint('向上述地址发送此连接的 API Key。只读目录，不传场景或素材，也不生图。可能占用账号配额。可取消并手填模型。')}
    ${toggle('confirmed',s.reg.test?'同意仅向本机隔离服务读取目录。':'我已核对收件方，允许本次按所选上限读取目录。',false,true)}`,
    '仅读取目录',async form=>{
      if(!form.has('confirmed'))throw Error('请先确认本次目录请求。');
      let reply;
      try{reply=await readDirectory(request,c,Number(form.get('pages')))}
      catch(err){
        if(err.code!=='directory_cancelled')throw err;
        modal('已停止读取目录',hint('未再请求后续页。已发出的请求无法收回，本机档案没有改动。'),'',null,'provider-edit',back);
        return;
      }
      const found=reply.models.map((r,i)=>{
        const id=r.modelId, local=s.reg.models.filter(m=>m.connection===c.id && m.modelId===id);
        return `<article class="directory-row">
          <div><strong>${esc(r.displayName||id)}</strong><code>${esc(id)}</code>
          <small>${[r.version&&'版本 '+r.version,r.inputTokenLimit&&'输入 '+r.inputTokenLimit,r.outputTokenLimit&&'输出 '+r.outputTokenLimit,
            r.supportedGenerationMethods?.join('、')].filter(Boolean).map(esc).join(' · ')||'目录未提供更多信息'}</small>
          ${local.map(m=>localComparison(r,m)).join('')}</div>
          <button type="button" class="soft mini" data-directory="${i}">带入手动声明</button></article>`;
      }).join('');
      modal('目录结果',`<div class="inline"><b>${reply.models.length} 个模型</b><small>本次读取 ${reply.pages} 页${reply.truncated?' · 只显示已获准的部分':''}</small></div>
        <small class="directory-note">${esc(c.name)} · 仅供核对。目录中的 generateContent 不保证支持生图。手动带入 ID 后仍需选择用途并保存。</small>
        ${found||hint('没有可显示的型号。可回到模型页手动添加。')}`,'',null,'provider-edit',back);
      for(const pick of $('modalForm').querySelectorAll('[data-directory]')){
        pick.onclick=()=>editor(ui,'model',null,{row:reply.models[Number(pick.dataset.directory)],connection:c.id});
      }
    },'provider-edit',back);
  $('modalForm').dataset.waitFor='正在请求目录…';
  $('modalForm').elements.namedItem('pages').onchange=()=>{$('modalForm').elements.namedItem('confirmed').checked=false};
}
const originFor=(reg,k)=>reg.test?'':reg.definitions[k].base;
function connectionFields(reg,r){
  const protocol=r.protocol||openai;
  return choice('protocol','供应商协议',Object.entries(protocols),protocol,'required')+
    input('base','HTTPS 基址 · 包含路径前缀',r.base??originFor(reg,protocol),
      'required placeholder="请输入服务的 HTTPS 基址" maxlength="1024" spellcheck="false"')+
    `<div class="endpoint-preview"><small id="protocolHint"></small><code id="baseHint"></code><div id="customHost"></div></div>`+
    fields('vaultKey',r.configured?'轮换 API Key · 保留原目标时可留空':'API Key',
      `<input autocomplete="new-password" type="password" name="vaultKey" maxlength="4096" spellcheck="false"
      placeholder="${reg.test?'隔离环境只接收测试密钥':r.configured?'已加密保存，无法读回':'仅提交给本机画室'}">`)+
    `<div id="proxySettings" hidden>
      ${input('proxyPort','本机 HTTP 代理端口 · 可选',r.proxyPort||'',
        'type="number" min="1024" max="65535" placeholder="留空直连，例如 7897" disabled')}
      <small class="cfg-sub">使用 Clash 等代理时，填入 127.0.0.1 上的 HTTP 或混合端口。代理负责解析 Google 域名，画室仍验证 Google 证书。失败时不会改走直连。</small>
    </div>`+
    input('timeout','总传输时限 · 秒',r.timeout??180,'type="number" required min="5" max="600"')+
    `<small class="cfg-sub">${reg.test?'隔离测试。':'本机加密保存。'}保存时不会探活或读取目录。${r.rev?'修改后原授权将失效，换协议或地址须重新输入 Key。':''}</small>`;
}
function bindConnection(reg,r,field){
  const protocol=field('protocol'), base=field('base'), secret=field('vaultKey'), enabled=field('enabled');
  let prev=protocol.value;
  const update=()=>{
    const k=protocol.value, isGoogle=k===google;
    let target=base.value.replace(/\/$/,'');
    if(/^https:\/\/[^/]+$/.test(target))target+=isGoogle?'/v1beta':'/v1';
    const valid=/^https:\/\/[a-zA-Z0-9.:[\]_-]+(?:\/[a-zA-Z0-9._~-]+)*$/.test(target);
    const custom=valid&&!reg.test&&target!==reg.definitions[k].base;
    const localProxy=isGoogle&&!reg.test&&target===reg.definitions[google].base;
    $('proxySettings').hidden=!localProxy;
    field('proxyPort').disabled=!localProxy;
    $('baseHint').textContent=valid?target+(isGoogle?'/models/{模型 ID}:generateContent':'/images/generations'):'请填写 HTTPS 基址，不含 Key、查询串或操作后缀。';
    $('protocolHint').textContent=(reg.test?'隔离连接':custom?'自定义接收方':valid?'官方接收方':'请求预览')+' · '+
      (isGoogle?'x-goog-api-key · 生图、编辑、文字':'Bearer · 以下显示生图路径');
    $('customHost').innerHTML=custom?toggle('customConfirmed','我信任这个自定义接收方，知道它将收到密钥和获准内容。',false,true):'';
    const reuse=r.configured&&target===r.base&&k===r.protocol;
    secret.required=enabled.checked&&!reuse;
    secret.placeholder=reg.test?'隔离环境只接收测试密钥':reuse?'保留密钥可留空，无法读回':r.rev?'收件方已变化，请重新输入':'仅提交给本机画室';
  };
  protocol.onchange=()=>{
    secret.value='';
    // Never carry a typed secret or a previous vendor's endpoint across protocols.
    base.value=originFor(reg,protocol.value);
    if(!r.rev&&(!field('name').value||field('name').value===protocols[prev]))field('name').value=protocols[protocol.value];
    prev=protocol.value;
    if(!r.rev)$('modalForm').querySelector('h2').textContent=protocol.value===google?'添加 Google 连接':'添加连接';
    update();
  };
  base.oninput=()=>{secret.value='';update()};
  enabled.onchange=update;
  update();
}
function suggestedSkills(reg,r){
  if(!reg.skills?.length)return '';
  return `<details id="skill-options">
    <summary>推荐 Skill · 可选</summary>
    <small class="cfg-sub">最多推荐 6 份。在节点选用后才会发送。改写模型不会收到未选用的推荐内容。</small>
    ${reg.skills.map(v=>`<label class="opt-in">
      <input type="checkbox" name="skills" value="${esc(v.id)}" ${r.skills?.includes(v.id)?'checked':''}>
      <span>${esc(v.name)} · r${v.rev}${v.enabled?'':'（已停用）'}</span></label>`).join('')}
    </details>`;
}
function modelFields(reg,r){
  return choice('connection','所属连接',types(reg.connections),r.connection,'required')+
    choice('profile','能力来源',[],null)+
    input('modelId','供应商模型 ID · 按服务商提供的原文填写',r.modelId,'required spellcheck="false" maxlength="256"')+
    choice('capability','输入与输出',Object.entries(verbs),r.capability??'image')+
    `<div id="profileSummary"></div>
     <details id="model-options"><summary></summary><div id="axisChecks"></div></details>
     <div id="refCount"></div>${suggestedSkills(reg,r)}
     <small class="cfg-sub">每项能力单独成档。可以用同一模型分别建立生图与编辑档案。保存不会调用模型。${r.rev?'修改后，旧修订不再接收新单。':''}</small>`;
}
const needsReceiver=(r,c)=>!!r.rev&&(r.receiverChanged||r.connection!==c.id);
function bindModel(reg,r,field,quick){
  const connection=field('connection'), menu=field('profile'), modelId=field('modelId');
  const name=field('name'), operation=field('capability'), profiles=reg.profiles;
  const getConnection=()=>ref(reg.connections,connection.value);
  let suggested='';
  function describe(seed){
    const c=getConnection(), def=reg.definitions[c.protocol], known=menu.value!==''?profiles[Number(menu.value)]:null;
    const canEdit=operation.value==='edit', text=operation.value==='text';
    const exact=profiles.find(p=>p.modelId===modelId.value.replace(/^models\//,'') &&
      p.capability===operation.value && p.protocol===c.protocol);
    // Manual input can narrow a known model's limits, never expand them.
    const limit=known||exact||def;
    const summary=$('profileSummary');
    const rebind=needsReceiver(r,c);
    const replacing=r.rev&&(rebind||r.modelId!==modelId.value||
                      r.capability!==operation.value||(r.declared==='builtin')!==!!known);
    const previous=replacing?ref(reg.connections,r.connection):null;
    summary.innerHTML=`<div class="profile-box">
      <div class="inline"><strong>${protocolName(c)}</strong><span>${known?'内置档案':exact?'人工声明 · 有同名档案':'人工声明'}</span></div>
      <small>${esc(c.base)}</small>
      ${known?`<small>资料日期 ${esc(known.asOf)}　·　${esc(known.source)}</small>`:
        `<small>请按供应商文档勾选可用值。手填内容未经实测。</small>`}
      ${limit.notes?`<small>${esc(limit.notes)}</small>`:''}
      ${c.protocol===google&&!text?`<small>${localLimit(reg,{...limit,protocol:c.protocol,capability:operation.value})}</small>`:''}
    </div>`;
    if(replacing){
      summary.insertAdjacentHTML('beforeend',`<div class="cfg-delta">
        <small>原档案　${esc(r.modelId)} · ${verbs[r.capability]}</small>
        <small>${r.receiverChanged?esc(r.connection)+' · '+esc(r.protocol)+' · 原收件方已失效':esc(previous?.name)+'　'+esc(previous?.base)}</small>
        <small>保存会改变同名档案。引用它的预设和工作流需重新核对。</small>
      </div>`);
    }
    if(rebind){
      summary.insertAdjacentHTML('beforeend',`<div class="cfg-delta">
        <b>请重新核对收件方</b>
        <small>${esc(c.name)} · ${protocolName(c)} · r${c.rev}<br>${esc(c.base)}</small>
        <small>请重新声明模型 ID、用途和可用选项。旧能力和推荐 Skill 不会自动沿用。</small>
      </div>`+toggle('confirmReceiver','我已核对新收件方和本次模型声明。',false,true));
    }
    $('model-options').hidden=text;
    $('model-options').querySelector('summary').textContent=c.protocol===google?'声明支持的画幅与分辨率':'声明支持的尺寸与质量';
    $('axisChecks').innerHTML=text?'':`<div class="cfg-pair">${axes(c.protocol).map(k=>{
      const {list,label}=params[k], values=axisList(limit,k), current=seed?.[list]??(known?values:['']);
      if(values.length===1&&values[0]==='')return `<div><h4>${label}</h4><input type="hidden" name="${list}" value="">
        <small>${esc(axisLabel(k,''))}。此档案不能指定该参数。</small></div>`;
      return `<div><h4>${label}</h4>${values.map(v=>
        `<label class="opt-in"><input type="checkbox" name="${list}" value="${esc(v)}" ${current.includes(v)?'checked':''}>
        <span>${esc(axisLabel(k,v))}</span></label>`).join('')}</div>`;
    }).join('')}</div>`;
    const max=limit.max_refs||def.max_refs;
    $('refCount').innerHTML=canEdit?input('max_refs','可发送的参考图上限 · 1–'+max+' 张',
      Math.min(seed?.max_refs||max,max),'type="number" required min="1" max="'+max+'"'):'';
  }
  function selectProfile(seed){
    const p=menu.value===''?null:profiles[Number(menu.value)];
    modelId.readOnly=!!p;
    operation.disabled=!!p;
    if(p){
      modelId.value=p.modelId;
      operation.value=p.capability;
      if(!seed && (!name.value||name.value===suggested)){
        suggested=(p.name+' · '+verbs[p.capability]).slice(0,64);
        name.value=suggested;
      }
    }
    describe(seed);
  }
  function reset(initial=false){
    const protocol=getConnection().protocol;
    const all=profiles.map((p,i)=>({...p,index:String(i)})).filter(p=>p.protocol===protocol);
    const match=initial&&!r.receiverChanged&&r.declared==='builtin'&&all.find(p=>p.modelId===r.modelId&&p.capability===r.capability);
    const pick=match||(quick&&all.find(p=>p.capability==='image'));
    menu.innerHTML=opt('','手动声明',pick?.index||'')+all.map(p=>
      opt(p.index,p.name+' · '+verbs[p.capability]+' · '+p.modelId,pick?.index)).join('');
    if(!initial||r.receiverChanged)modelId.value='';
    if(!initial||r.receiverChanged)clearSuggestions();
    selectProfile(initial&&!r.receiverChanged&&(r.rev||r.capability)?r:null);
  }
  function clearSuggestions(){
    for(const option of $('modalForm').querySelectorAll('[name=skills]'))option.checked=false;
  }
  let bound=connection.value;
  connection.onchange=()=>{
    if(connection.value===bound)return;
    bound=connection.value;
    if(name.value===suggested)name.value='';
    reset();
  };
  menu.onchange=()=>{clearSuggestions();selectProfile()};
  operation.onchange=()=>{clearSuggestions();describe()};
  modelId.oninput=()=>{clearSuggestions();describe()};
  reset(true);
}
function presetFields(reg,r){
  return choice('model','绑定模型',reg.models.map(m=>[m.id,m.name+' · '+verbs[m.capability]+' · '+m.modelId]),r.model,'required')+
    `<div id="preset-notes"></div><div id="preset-options" class="cfg-pair"></div>
     <div id="preset-delta"></div>`+
    input('purpose','预设用途 · 仅本机备注',r.purpose,'maxlength="120"')+
    fields('prefix','固定前缀 · 每次一并外发，可留空',`<textarea name="prefix" rows="3" maxlength="4096">${esc(r.prefix)}</textarea>`)+
    `<small>已发布版本沿用原参数。停用后须重新批准才能恢复外发。</small>`;
}
function constrain(form,reg,model,preset=null){
  const select=k=>form.elements.namedItem(k), ratio=select('aspect_ratio'), res=select('image_size');
  if(!ratio?.options || !res?.options)return;
  const current={aspect_ratio:ratio.value,image_size:res.value};
  // A reusable preset may leave the choice of ratio to the node.
  const issue=values=>issueFor(reg,model,preset,values,!preset);
  const invalid=issue(current);
  for(const [key,input] of [['aspect_ratio',ratio],['image_size',res]]){
    for(const option of input.options){
      const problem=issue({...current,[key]:option.value});
      option.disabled=!!problem&&!option.selected;
      option.title=problem?ruleText(problem):'';
    }
    input.setCustomValidity(invalid?ruleText(invalid):'');
  }
  const guidance=form.querySelector('[data-frame-guidance]');
  if(guidance){
    const rule=invalid||contract.frameRules(reg,model).find(r=>!r.aspect_ratio&&axisList(model,'image_size').includes(r.image_size));
    guidance.hidden=!rule;
    guidance.classList.toggle('warn',!!invalid);
    guidance.textContent=rule?ruleText(rule):'';
  }
}
function bindPreset(reg,r,field){
  const form=$('modalForm'), target=field('model');
  const previous=ref(reg.models,r.model);
  let suggested='';
  function options(){
    const m=ref(reg.models,target.value), c=ref(reg.connections,m.connection);
    const text=m.capability==='text';
    const same=!previous||previous.protocol===m.protocol;
    if(!r.rev&&(!field('name').value||field('name').value===suggested)){
      suggested=m.name.slice(0,64);field('name').value=suggested;
    }
    $('preset-notes').innerHTML=`<div class="profile-box"><strong>${protocolName(c)} · ${verbs[m.capability]}</strong>
      <small>${esc(c.name)}　${esc(c.base)}</small><code>${esc(m.modelId)}</code>
      ${m.protocol===google&&!text?`<small>${localLimit(reg,m)}</small>`:''}</div>`;
    $('preset-options').innerHTML=text?'':axes(m.protocol).map(k=>{
      const range=axisList(m,k);
      const prior=same&&range.includes(r[k]||'')?r[k]||'':range[0];
      return choice(k,params[k].label,range.map(v=>[v,axisLabel(k,v)]),prior,range.length===1&&range[0]===''?'disabled':'');
    }).join('');
    changes();
    constrain(form,reg,m);
  }
  function changes(){
    if(!r.rev)return;
    const next=ref(reg.models,target.value);
    const before=ref(reg.connections,previous?.connection);
    const switched=next.id!==r.model;
    const summary=[];
    if(switched)summary.push('原模型 '+previous.modelId+' · '+before.name+' '+before.base);
    if(switched&&previous.protocol!==next.protocol)summary.push('协议已变化。请重新核对参数，尺寸与画幅不会互换。');
    for(const k of Object.keys(params)){
      const oldValue=r[k]||'', value=field(k)?.value||'';
      if(oldValue!==value)summary.push(params[k].label+'　'+axisLabel(k,oldValue)+' → '+axisLabel(k,value));
    }
    if(field('prefix').value!==r.prefix)summary.push('原外发前缀　'+(r.prefix||'无'));
    $('preset-delta').innerHTML=summary.length?`<div class="cfg-delta">${summary.map(v=>`<small>${esc(v)}</small>`).join('')}</div>`+
      (switched?toggle('switchConfirmed','我已核对新模型、参数与将发出的固定前缀。',false,true):''):'';
  }
  target.onchange=options;
  form.oninput=e=>{
    if(e.target.name==='switchConfirmed'||e.target===target)return;
    changes();
    constrain(form,reg,ref(reg.models,target.value));
  };
  options();
}

function skillChange(ui,current,from,copy){
  const {modal,request,toast}=ui;
  const action=copy?'复制为新 Skill':'回滚 Skill';
  const destination=copy?`<div class="cfg-pair">
      ${input('name','新名称',from.name.slice(0,56)+' · 副本','required maxlength="64" autofocus')}
      ${input('id','本机 Skill ID · 可保留自动值',itemKey('skill'),'required pattern="[A-Za-z][A-Za-z0-9_\\-]{0,47}"')}
    </div>`:
    hint('将当前 r'+current.rev+' 的名称和正文恢复到 r'+from.rev+'，另存为 r'+(current.rev+1)+
         '，保留当前启用状态。绑定到它的工作流需要重新预演和授权。');
  modal(action,`<b>${esc(from.name)} · r${from.rev}</b>
    <small class="cfg-sub">来源　${esc(from.id)}　·　SHA-256 ${hex(from.sha256)}</small>
    <pre>${esc(from.content)}</pre>${destination}
    <small class="cfg-sub">${copy?'副本不会绑定到任何节点。':''}本次操作只写入本机，不联系模型。</small>`,
    copy?'创建副本':'确认回滚',async form=>{
      await request('/api/provider/change',{kind:'skill',source:from.id,sourceRev:from.rev,
        ...(copy?{id:form.get('id'),name:form.get('name'),rev:0}:{id:current.id,rev:current.rev})});
      toast(copy?'已创建 Skill 副本':'已从历史恢复为新修订');
      await manage(ui,'skill');
    },'provider-edit',btn('model-skill-history','返回历史','plain mini',keyOf(current),'back'));
}
async function skillHistory(ui,current,before){
  const {modal,request}=ui;
  const result=await request('/api/provider/skill-history',{id:current.id,...(before?{before:Number(before)}:{})});
  if(!before&&result.versions[0]?.rev!==current.rev)throw Error('Skill 已有新修订。请重新打开模型管理后查看。');
  const rows=result.versions.map((r,i)=>`<article class="skill-revision">
    <div class="inline"><strong>r${r.rev}　${esc(r.name)}</strong>${r.rev===current.rev?'<span class="tag green">当前修订</span>':''}</div>
    <small>${stamp(r.created)}　·　${r.enabled?'已启用':'已停用'}　·　SHA-256 ${hex(r.sha256)}</small>
    ${r.source?`<small>来自 ${esc(r.source)} · r${r.sourceRev}</small>`:''}
    <pre>${esc(r.content)}</pre>
    <div class="inline">
      <button type="button" class="soft mini" data-copy-rev="${i}">复制此版</button>
      ${r.rev!==current.rev?`<button type="button" class="plain mini" data-restore-rev="${i}">回滚到此版</button>`:''}
    </div></article>`).join('');
  modal('Skill 修订历史',`<small>${esc(current.name)}　·　${esc(current.id)}　·　当前 r${current.rev}</small>
    ${rows}<div class="inline">
    ${before?btn('model-skill-history','返回最新修订','soft',keyOf(current)):''}
    ${result.next?btn('model-skill-history','更早修订','soft',keyOf(current)+' data-before="'+result.next+'"'):''}
    </div>`,'',null,'provider-edit',btn('manage','写作提示','plain mini',tab('skill'),'back'));
  for(const control of $('modalForm').querySelectorAll('[data-copy-rev],[data-restore-rev]')){
    const {copyRev,restoreRev}=control.dataset;
    control.onclick=()=>skillChange(ui,current,result.versions[Number(copyRev??restoreRev)],copyRev!==undefined);
  }
}
function skillFields(reg,r){
  return fields('content','写作提示 · 1–4096 字',`<textarea name="content" class="skill-content" maxlength="4096"
    required placeholder="例如，画面采用手绘水彩，保留纸张纹理，避免使用文字标记。">${esc(r.content)}</textarea>`)+
    `<small class="cfg-sub">改写节点追加到系统提示词，图像节点追加到外发前缀。仅接受纯文本，不支持文件路径、链接或凭据。请在预演核对全文。${r.rev?'更新或停用会影响使用它的工作流，请重新预演。':''}</small>`;
}
function editor(ui,kind,id,opts={}){
  const {s,modal,request,toast}=ui, reg=s.reg;
  if(kind==='material')return materialEditor(ui,id);
  const existing=ref(reg[kind+'s'],id);
  const r=opts.copy?{...existing,name:(existing.name.slice(0,54)+' · 副本')}:
    existing||{kind,rev:0,id:itemKey(kind)};
  if(opts.copy)Object.assign(r,{id:itemKey(kind),rev:0,enabled:true});
  if(opts.google)Object.assign(r,{protocol:google,name:protocols[google]});
  if(opts.builtin)r.connection=reg.connections.find(c=>c.protocol===google&&c.enabled)?.id;
  if(opts.row)Object.assign(r,{connection:opts.connection,modelId:opts.row.modelId,
    name:(opts.row.displayName||opts.row.modelId).slice(0,64)});
  const title=opts.copy?'复制模型':opts.google?'添加 Google 连接':opts.builtin?'选择内置模型':
       kind==='model'&&!r.rev?'手填模型':(r.rev?'编辑':'添加')+(kind==='skill'?' Skill':labels[kind]);
  const header=`<div class="cfg-pair">${input('name','显示名称',r.name,'required autofocus maxlength="64"')}
    ${input('id','本机'+(kind==='skill'?' ':'')+labels[kind]+' ID'+(r.rev?' · 不可更改':' · 可保留自动值'),r.id,'required pattern="[A-Za-z][A-Za-z0-9_\\-]{0,47}" '+(r.rev?'readonly':''))}</div>`;
  const content={connection:connectionFields,model:modelFields,preset:presetFields,skill:skillFields}[kind](reg,r);
  modal(title,header+content+enable(r),kind==='skill'?'保存 Skill':'保存'+labels[kind],async form=>{
    const v=name=>form.get(name), payload={kind,id:v('id'),rev:r.rev,name:v('name'),enabled:form.has('enabled')};
    if(kind==='connection'){
      Object.assign(payload,{base:v('base'),timeout:Number(v('timeout')),protocol:v('protocol'),
        proxyPort:Number(v('proxyPort')||0)});
      const field=$('modalForm').elements.namedItem('vaultKey');
      if(field.value)payload.key=field.value;
      field.value='';form.delete('vaultKey');
    }else if(kind==='model'){
      const c=ref(reg.connections,v('connection'));
      const builtin=v('profile')!=='', capability=builtin?reg.profiles[Number(v('profile'))].capability:v('capability');
      Object.assign(payload,{connection:c.id,connectionRev:c.rev,modelId:v('modelId'),capability,builtin});
      if(needsReceiver(r,c)){
        if(!form.has('confirmReceiver'))throw Error('请重新核对收件方。');
        payload.confirmReceiver=true;
      }
      if(reg.skills?.length){
        payload.skills=form.getAll('skills');
        if(payload.skills.length>6){
          $('skill-options').open=true;
          throw Error('最多推荐 6 份 Skill。');
        }
      }
      if(capability==='edit')payload.max_refs=Number(v('max_refs'));
      if(capability!=='text')for(const k of axes(c.protocol)){
        const {label,list}=params[k];
        payload[list]=form.getAll(list);
        if(!payload[list].length){
          $('model-options').open=true;
          throw Error('请至少保留一个'+label+'选项，也可选「不发送」。');
        }
      }
    }else if(kind==='skill'){
      payload.content=v('content');
    }else{
      Object.assign(payload,{model:v('model'),prefix:v('prefix'),purpose:v('purpose')});
      for(const k of Object.keys(params))payload[k]=v(k)||'';
    }
    try{await request('/api/provider/change',payload)}finally{delete payload.key}
    toast('已保存'+labels[kind]+' · 未连接供应商');
    await manage(ui,kind);
  },'provider-edit',btn('manage','返回','plain mini',tab(kind),'back'));
  const form=$('modalForm'), field=n=>form.elements.namedItem(n);
  if(kind==='connection')bindConnection(reg,r,field);
  else if(kind==='model')bindModel(reg,r,field,opts.builtin);
  else if(kind==='preset')bindPreset(reg,r,field);
}

function materialEditor(ui,id){
  const {s,modal,request,toast}=ui;
  const r=ref(s.reg.materials,id);
  modal(r?'导入同一素材的新版本':'导入本机素材',
    `<div class="cfg-pair">${input('id','稳定 ID',r?.id||itemKey('art'),'required '+(r?'readonly':''))}
      ${input('label','素材名称',r?.label,'required maxlength="64" autofocus')}</div>`+
    choice('purpose','用途',Object.entries(roles),r?.purpose)+
    `<label class="field"><span>选择一张 PNG、JPEG 或 WebP · ≤ 16 MiB，长边 ≤ 3200</span>
      <input type="file" name="image" required accept=".png,.jpg,.jpeg,.webp"></label>
     <small>将保存为 v${(r?.version||0)+1}。仅存到本机，授权需要逐版本确认。</small>`,
    '仅导入本机',async form=>{
      const file=form.get('image');
      if(!file?.size || file.size>16*1024*1024)throw Error('请选择一张 16 MiB 以内的图片。');
      const data=await new Promise((resolve,reject)=>{
        const reader=new FileReader();
        reader.onload=()=>resolve(reader.result.split(',')[1]);
        reader.onerror=()=>reject(Error('图片读取失败。'));reader.readAsDataURL(file);
      });
      await request('/api/material/import',{id:form.get('id'),version:r?.version||0,label:form.get('label'),
        purpose:form.get('purpose'),data});
      toast('已导入本机，尚未授权外发');
      await manage(ui,'material');
    },'provider-edit',btn('manage','返回','plain mini',tab('material'),'back'));
}

function permission(ui,id,version){
  const {s,modal,request,toast}=ui, reg=s.reg;
  const r=reg.materials.find(m=>m.id===id && m.version===Number(version));
  const find=c=>reg.permissions.find(p=>p.connection===c.id && p.material===id && p.version===r.version);
  modal('这一版的外发许可',previewRef(r)+hint(normalize+' 修改许可只影响发送权限，不会触发上传。')+
    reg.connections.map(c=>{
      const perm=find(c), allowed=perm?.enabled && perm.connectionRev===c.rev && c.configured;
      return `<div class="quota-row"><div><b>${esc(c.name)} · r${c.rev}</b><small>${esc(c.base)}</small></div>
        ${btn('permit-one',allowed?'撤销许可':'允许此连接',allowed?'plain danger-text':'soft',
          keyOf(c)+' '+(!allowed && (!c.enabled||!c.configured)?'disabled':''))}</div>`;
    }).join('')+(!reg.connections.length?'<p>请先配置接收方连接。</p>':''),
    '',null,'provider-edit',btn('manage','素材库','plain mini',tab('material'),'back'));
  for(const b of $('modalForm').querySelectorAll('[data-act=permit-one]')){
    const c=ref(reg.connections,b.dataset.id), p=find(c);
    const allowed=p?.enabled && p.connectionRev===c.rev && c.configured;
    b.onclick=()=>modal(allowed?'撤销这版许可':'允许此连接使用素材',previewRef(r)+hint(esc(c.name)+' · '+esc(c.base)+
        (allowed?'。撤销后禁止新的外发。':'。仅允许已批准的工作流使用本版处理后的参考图。'+normalize)),
      allowed?'确认撤销':'允许此版本',async()=>{
        await request('/api/provider/change',{kind:'permission',rev:p?.rev||0,material:id,version:r.version,
          connection:c.id,connectionRev:c.rev,enabled:!allowed});
        toast(allowed?'已撤销许可':'已记录许可 · 尚未发送');
        await manage(ui,'material');
      });
  }
}

export function nodeField(s,n,f,original){
  const reg=s.reg, kind=short(n.type);
  if(!reg)return original;
  if(kind==='Generate'&&Object.hasOwn(params,f.key)){
    const {p,m,c}=bind(reg,n.data.preset), k=f.key, value=n.data[k]||'';
    if(!p || !m || !c || !axes(c.protocol).includes(k) || m.capability==='text')
      return `<input type="hidden" name="${k}" id="p-${k}" value="${esc(value)}" data-field="${k}">`;
    const range=axisList(m,k), choices=[['','跟随预设 · '+axisLabel(k,p[k]||'')]];
    if(k==='aspect_ratio'&&range.some(Boolean))choices.push(['upstream','读取上游画幅']);
    for(const v of range)choices.push([v||'omit',axisLabel(k,v)]);
    if(!choices.some(([v])=>v===value))choices.push([value,'不可用 · '+value]);
    const readonly=range.length===1&&range[0]===''&&!value;
    return choice(k,params[k].label,choices,value,
      `id="p-${k}" data-field="${k}" ${readonly?'disabled':''}`)+
      (k==='image_size'?'<small class="cfg-sub" data-frame-guidance hidden></small>':'');
  }
  if(f.key!=='preset')return original;
  const options=reg.presets.map(p=> {
    const {m,c,ok}=bind(reg,p.id);
    const expected=operation(s,n);
    const match=expected?m?.capability===expected:m?.capability!=='text';
    return opt(p.id,(ok && match?'':'⚠ ')+p.name+' · '+c?.name+' / '+m?.modelId,n.data.preset);
  });
  const missing=n.data.preset && !ref(reg.presets,n.data.preset);
  return fields('preset','模型预设',`<select name="preset" id="p-preset" data-field="preset">
    ${opt('','请选择预设',n.data.preset)}${missing?opt(n.data.preset,'缺失 · '+n.data.preset,n.data.preset):''}
    ${options.join('')}</select>`);
}

// A switch is staged until the author has read the parameter and recipient diff.
// Cancelling (including Escape) leaves the graph and its undo history intact.
export function choosePreset(s,board,modal,commit,field){
  const reg=s.reg, n=board.node(field.form.dataset.key);
  const name=field.value, current=n.data.preset;
  if(name===current)return;
  field.value=current;
  const from=bind(reg,current), to=bind(reg,name), same=from.c&&from.c.protocol===to.c?.protocol;
  const graph=structuredClone(s.flow.graph), data=ref(graph.nodes,n.id).data;
  data.preset=name;
  const removed=[], retained=[];
  if(short(n.type)==='Generate'){
    for(const k of Object.keys(params)){
      if(!data[k])continue;
      const label=params[k].label+' '+axisLabel(k,used(n.data,from.p,k));
      if(!to.c||(!same&&current)||!axes(to.c.protocol).includes(k)||!accepts(to.m,to.p,data,k)){
        removed.push(label);data[k]='';
      }else retained.push(label);
    }
  }
  const lost=contract.displaced(s,n,data);
  const next=form=>{contract.trimEdges(graph,lost,form);commit(graph)};
  if(!current && !removed.length&&!lost.length){next();return}
  function values(binding,d){
    const {p,m,c}=binding;
    if(!p||!m||!c)return hint(d.preset?'找不到原预设':'解除绑定，暂时不能试跑此节点。');
    return `<div class="profile-box">
      <strong>${esc(p.name)}　·　${protocolName(c)}</strong>
      <small>${esc(c.name)}　${esc(c.base)}</small>
      <code>${esc(m.modelId)}</code>
      ${m.capability==='text'?'':sourceTags(c.protocol,p,d)}
      ${p.prefix?`<small>外发前缀　${esc(p.prefix)}</small>`:''}
      </div>`;
  }
  const incompatible=data.aspect_ratio==='upstream'&&contract.ratioMismatch(s,{...n,data});
  const combo=to.m?.capability!=='text'&&issueFor(reg,to.m,to.p,data);
  const skill=ref(s.reg.skills||[],data.skill);
  const change=!same&&from.c&&to.c?'跨协议更换不会换算尺寸、质量、比例或分辨率。请在更换后重新核对。':'';
  modal('更换模型预设',`<div class="cfg-pair"><div><small>当前</small>${values(from,n.data)}</div>
    <div><small>更换后</small>${values(to,data)}</div></div>
    ${retained.length?`<p>沿用　${esc(retained.join('、'))}</p>`:''}
    ${removed.length?hint('将移除不兼容的节点设置　'+esc(removed.join('、'))):''}
    ${combo?hint('新组合不可用，请在应用后修改。'+esc(ruleText(combo))):''}
    ${incompatible?hint('当前字段 '+esc(incompatible)+' 与新预设没有共同可用的比例。连线会保留，需先修改枚举或分辨率才能试跑。'):''}
    ${change?hint(change):''}
    ${skill&&to.c?hint('此节点仍会向 '+esc(to.c.name)+' 发送写作提示「'+esc(skill.name)+'」r'+skill.rev+'。可在节点的 Skill 列表中移除。'):''}
    ${contract.lossMessage(lost)}
    <small>只更改当前草稿，可以撤销。不会调用供应商。</small>`,'确认更换',next,'provider-edit');
}

export function limitNode(s,node,form){
  if(short(node.type)!=='Generate')return;
  const {p,m}=bind(s.reg,node.data.preset);
  constrain(form,s.reg,m,p);
}

function draftDelta(s,node){
  const old=ref(s.base?.graph?.nodes||[],node.id);
  if(!old||old.type!==node.type||!old.data.preset)return '';
  const prev=bind(s.reg,old.data.preset),changes=[];
  if(old.data.preset!==node.data.preset)changes.push('原预设　'+(prev.p?.name||old.data.preset));
  for(const k of Object.keys(params)){
    if((old.data[k]||'')===(node.data[k]||''))continue;
    const title=v=>!v?'跟随预设':axisLabel(k,v==='omit'?'':v);
    changes.push(params[k].label+'　'+title(old.data[k])+' → '+title(node.data[k]));
  }
  return changes.length?`<div class="cfg-delta"><small>相对已保存的草稿 · 可撤销</small>${changes.map(text=>`<small>${esc(text)}</small>`).join('')}</div>`:'';
}
export function inspector(s,node){
  const type=short(node.type), reg=s.reg, d=node.data;
  if(!reg || !['Generate','LLM','Materials','FixedText'].includes(type))return '';
  if(type==='FixedText')return contract.panel(s,node)+hint('读取历史输出，无需再次调用文字模型。请保持当时的输入不变。');
  if(type==='Materials') {
    const order=d.selection.split(',').map(x=>x.trim()).filter(Boolean);
    return `<div class="picked">${order.map((x,i)=>{
      const mat=reg.materials.find(m=>token(m)===x);
      return `<div>${mat?previewRef(mat,i):hint('缺件 · '+esc(x))}
        <div class="inline">${i?btn('art-up','上移','plain mini',`data-index="${i}"`):''}
        ${btn('art-drop','移除','plain mini',`data-index="${i}"`)}</div></div>`;
    }).join('')}</div>`+
    (reg.materials.length?choice('pickArt','依次选择参考图',reg.materials.map(m=>[token(m),
       m.label+' · v'+m.version+' / '+roles[m.purpose]]),'','id="pickArt"')+
       btn('art-add','追加到末尾','soft full','','add'):'')+
    btn('manage','打开素材库','plain full',tab('material'),'library');
  }
  const {p,m,c,ok}=bind(reg,d.preset);
  const latest=s.run?.actions?.find(a=>a.node===node.id && a.kind==='text' && a.output?.hash);
  let details=hint(d.preset?'预设缺失，请重新选择。':'先在模型管理中添加连接、模型与预设。');
  if(p&&m&&c){
    const want=operation(s,node);
    const expected=want?m.capability===want:m.capability!=='text';
    const supported=type==='LLM'||containsCompat(reg,m,p,d);
    const mismatch=m.receiverChanged||m.protocol!==c.protocol;
    details=`<div class="model-info">
      <strong>${esc(c.name)}　·　${verbs[m.capability]}</strong>
      <small>${protocolName(c)}　·　连接 r${c.rev}</small>
      <code>${esc(m.modelId)}</code><small>${esc(p.name)} r${p.rev}</small>${proof(m,c)}
      ${type==='Generate'?sourceTags(c.protocol,p,d):''}
      ${type==='Generate'&&c.protocol===google?`<small>${localLimit(reg,m)}</small>`:''}
      ${m.profile?.notes?`<small>${esc(m.profile.notes)}</small>`:''}
      ${m.capability==='edit'?`<small>最多 ${m.max_refs} 张已许可的版本参考图。</small>`:''}
      ${p.prefix?`<small>外发前缀　${esc(p.prefix)}</small>`:''}
      ${mismatch?hint('连接协议或收件方已更改。请在模型管理中核对档案，或选择其他预设。'):
        !ok?hint('缺少密钥或已停用'):!expected?hint(want?'此接线需要「'+verbs[want]+'」预设。':'预设与节点类型不兼容。'):
        !supported?hint('有参数不在模型允许范围。请核对预设和本节点。')+
          btn('model-reset','重置节点参数','soft full',keyOf(node),'reset'):''}
      </div>`;
  }
  return contract.panel(s,node)+details+draftDelta(s,node)+btn('manage','模型管理','plain full',tab(p?'preset':'connection'),'tune')+
    (type==='LLM'?`${['prompt','camera','notes'].includes(d.field)?hint('请在提示词要求模型只返回含 prompt、camera 和 notes 的 JSON 对象，三个值均为文字。'):''}
      ${btn('model-step','运行到这里','soft full',keyOf(node)+(s.pending?' disabled':''),'play')}
      ${contract.result(latest?.output)}${latest?btn('model-freeze','固定这份输出','soft full',keyOf(latest),'pin'):''}`:'');
}

const uncertain='目标交付一张图。Google 实际出图张数与金额未知，可能与请求目标不同。多张最终图将暂停交付，需人工核对，不自动重试。';
function previewAction(a,i){
  const controls=a.controls;
  const evidence=controls?infoDetails(controls,controls.profile):'';
  return `<article class="out-request">
    <div class="inline"><strong>${i+1}　${verbs[a.kind]}</strong><small>${esc(a.node)} · ${esc(a.presetName)} r${a.presetRev}</small></div>
    <p>${esc(a.connectionName)} › <b>${esc(a.model)}</b></p>
    <code>POST　${esc(a.target)}</code>
    <small>${protocolName(a)} · 连接 r${a.connectionRev} · 档案 r${a.modelRev} · ${a.protocol===google?'x-goog-api-key':'Bearer'} · 超时 ${a.timeout} 秒</small>
    <small>${routeName(a)}</small>
    <small>${a.contextKeys.length?'仅传上下文 '+esc(a.contextKeys.join('、')):'不传上下文字段'}${a.bodyBytes?' · 请求体'+(a.boundOnly?'上限 ':' ')+a.bodyBytes.toLocaleString('zh-CN')+' 字节':''}</small>
    ${a.images?sourceTags(a.protocol,a,null,a.parameterSources):''}
    ${evidence}${contract.outbound(a)}
    ${a.system?`<h4>系统提示词</h4><pre>${esc(a.system)}</pre>`:''}
    ${a.pending?hint('等上游文字模型返回后拼接。要逐字确认，请先运行到改写节点并固定输出。')+
          `<pre>${esc(a.previewText)}</pre>`:
          `<h4>实际发送的文字</h4><pre>${esc(a.prompt)}</pre>`}
    ${a.refs.map((m,j)=>(a.referenceLabels?.[j]?`<h4>随图标签　${esc(a.referenceLabels[j])}</h4>`:'')+previewRef(m,j)).join('')}
    ${a.refs.length?hint(normalize):''}
    </article>`;
}
export function projection(p,archived=false){
  const variable=googleImages(p);
  return `<div class="inline summary-bar">${stateTag(p.test,'隔离测试',p.count?'生产外发':'仅本机')}
    <b>${p.count} 次请求${p.images?'　'+(variable?'目标 ':'')+p.images+' 张图':''}</b><span>${esc(p.cost)}</span></div>
    ${variable?hint(uncertain):''}
    ${p.count&&!archived?'<small>本次试跑额度仅限所列请求，不占用发布授权。供应商账户余额未知。</small>':''}
    ${p.actions.map(previewAction).join('')}
    ${p.skipped.length?hint('本次不发送　'+p.skipped.map(esc).join('、')):''}`;
}
export function confirmTrial(p){
  const recipient=p.test?'仅向隔离服务':'仅向上述收件方';
  const risk=googleImages(p)?'我接受实际出图张数和金额未知，':'我接受费用金额未知，';
  return `<p>草稿 r${p.rev}　·　${p.stopAt?'只运行到 '+esc(p.stopAt):'仅限本次试跑'}。不会开放公共入口。</p>`+
    projection(p)+(p.count?toggle('confirmed',risk+'同意'+recipient+'按所列次数和内容范围发送。',false,true):'');
}

export function releasePlan(p){
  return `<p>当前 ${p.active} → ${esc(p.name)} · r${p.rev}　复核试跑 <code>${hex(p.probeRun)}</code></p>
    ${projection({...p.outbound,test:p.outbound.actions[0]?.test},true)}
    ${hint('以上为原试跑。发布不会重画。'+(p.outbound.fixedInput?
      '含固定文字的路径只接受原请求、原上下文和原上游文字。用新键下单仍会调用后续模型。':
      '新订单会用新的请求文字及允许的字段调用相同目标。')+'旧版本已有单据不变。')}
    <div class="cfg-trio">
      ${input('cap','累计外发次数',p.outbound.count,'type="number" min="'+p.outbound.count+'" max="1000" required')}
      ${input('parallel','并行单数',1,'type="number" min="1" max="2" required')}
      ${input('hours','有效小时',24,'type="number" min="1" max="720" required')}</div>
    <small id="maxRenders"></small>
    ${toggle('confirmed','允许调用方提交新单。'+(googleImages(p.outbound)?
      '我接受每单实际出图张数和金额未知，仅按所列请求次数和期限授权。':
      '每单目标 1 张，金额未知，仅按上面的次数和期限授权。'),false,true)}`;
}

function actionDetails(a){
  const info=a.receipt||a.fault;
  const count=info?.images;
  const usage=Object.entries(info?.usage||{}).map(([k,v])=>esc(k)+' '+esc(v)).join(' · ');
  return `<small>${protocolName(a.spec)}${a.spec.kind==='text'?'':a.spec.ratioBinding?.pending&&!a.request?'　上游画幅待生成':'　'+esc(paramLine(a.spec.protocol,a.request||a.spec))}</small>
    ${a.receipt?.modelVersion?`<small>供方回报型号　${esc(a.receipt.modelVersion)}</small>`:''}
    ${a.spec.ratioBinding?`<small>画幅来源　${esc(a.spec.ratioBinding.node)}.${esc(a.spec.ratioBinding.port)} · ${a.request?.aspect_ratio?'实际发送 '+esc(a.request.aspect_ratio):'尚无发送记录'}</small>`:''}
    ${a.spec.skill?`<details><summary>已选 Skill · ${esc(a.spec.skill.name)} r${a.spec.skill.rev}</summary>
      <small>SHA-256　${esc(a.spec.skill.sha256)}</small><pre>${esc(a.spec.skill.content)}</pre></details>`:''}
    ${a.spec.protocol===google&&a.kind!=='text'?`<small>可确认的返回图像　${Number.isInteger(count)?count+' 张':'未知'}　·　结算金额未知</small>`:''}
    ${usage?`<small>用量回执　${usage}</small>`:''}
    ${a.fault?.error?hint(esc(a.fault.error)):''}
    ${a.state==='unknown'?hint('供应商可能已收到请求。请先核对原单与账单，不会自动重发。'):''}`;
}
export function actions(r){
  if(!r.actions?.length)return '';
  const head=`<div class="inline section-title">外部动作 · ${r.actions.length} 步　${
    r.pending?btn('model-cancel','停止后续动作','plain danger-text',keyOf(r)):''}</div>`;
  return head+r.actions.map(a=>`<article class="action-log"><div class="inline">
    <b>${esc(a.node)}　·　${esc(a.spec.model)}</b>
    <span class="tag">${statuses[a.state]}</span>
    <small>${a.spec.test?'隔离测试':'生产'}${a.receipt?'　'+(a.receipt.durationMs/1000).toFixed(2)+' 秒':''}</small></div>
    ${actionDetails(a)}${contract.result(a.output)}
    ${a.output?.text?`<pre>${esc(a.output.text)}</pre>`:''}
    ${a.original?`<small>供应商 ${esc(a.receipt.format)} · SHA-256 ${a.original}</small>
      <small>${esc(a.receipt.normalization)}　${a.image?sizeOf(a.image)+' · '+hex(a.image.sha256):'未完成规范化'}</small>`:''}
    <div class="inline action-tools">
      ${a.original?btn('model-original','供应商原件','soft mini',keyOf(a),'download'):''}
      ${a.output?.hash?btn('model-freeze','固定这份输出','soft mini',keyOf(a),'pin'):''}
      ${a.state==='unknown'?btn('model-ack','记录人工核对','soft mini',keyOf(a),'check'):''}
    </div>
    <details><summary>请求、用量与回执 · ${hex(a.id)}</summary><pre>${esc(JSON.stringify(a,null,2))}</pre></details>
    </article>`).join('');
}

export async function handle(ui,name,el){
  const {s,request,modal,toast,inspect,board,commit,edited,render,openHistory}=ui;
  const {kind,id,version,job,index}=el.dataset;
  const reg=s.reg;
  if(name==='manage')return manage(ui,kind || 'connection');
  if(name==='return-canvas'){$('modal').close();render();return}
  if(name==='model-edit')return editor(ui,kind,id);
  if(name==='model-google')return editor(ui,'connection',null,{google:true});
  if(name==='model-builtin')return editor(ui,'model',null,{builtin:true});
  if(name==='model-copy')return editor(ui,'model',id,{copy:true});
  if(name==='model-directory')return directory(ui,ref(reg.connections,id));
  if(name==='model-skill-history')return skillHistory(ui,ref(reg.skills,id),el.dataset.before);
  if(name==='model-skill-copy'){
    const row=ref(reg.skills,id);
    return skillChange(ui,row,row,true);
  }
  if(name==='material-permit')return permission(ui,id,version);
  if(name==='model-toggle' || name==='model-forget'){
    const k=kind||'connection', old=ref(reg[k+'s'],id), forget=name==='model-forget';
    if(k==='model'&&old.receiverChanged&&!old.enabled)return editor(ui,'model',id);
    const action=(forget?'撤销密钥':old.enabled?'停用':'启用');
    return modal(action+labels[k],hint(esc(old.name)+' · '+esc(old.id)+'。'+(forget?
      '清除本机绑定，阻止后续调用。若要注销供应商账户上的密钥，请前往供应商处处理。':
      '已发送的动作可能产生费用。旧授权不会自动恢复，已归档图片仍可领取。'))+links(reg,k,old),
      '确认'+action,async()=>{
        await request('/api/provider/change',{kind:k,id,rev:old.rev,...(forget?{forget:true}:{enabled:!old.enabled})});
        await manage(ui,k);
      });
  }
  if(name.startsWith('art-')){
    const n=board.single, art=n.data.selection.split(',').map(x=>x.trim()).filter(Boolean);
    if(name==='art-add'){
      const token=$('pickArt').value;
      if(!token || art.includes(token) || art.length>=4)throw Error('最多 4 张参考，请勿重复选择。');
      art.push(token);
    }else if(name==='art-drop')art.splice(+index,1);
    else if(name==='art-up' && Number(index)>0)art.splice(+index-1,0,...art.splice(+index,1));
    const next=(await edited({op:'set',id:n.id,data:{selection:art.join(',')}})).graph;
    commit(next);return;
  }
  if(name==='model-reset'){
    const n=board.node(id);
    if(!n||short(n.type)!=='Generate')throw Error('请重新选择绘图节点。');
    const graph=structuredClone(s.flow.graph);
    const data=ref(graph.nodes,id).data;
    for(const k of Object.keys(params))data[k]='';
    const lost=contract.displaced(s,n,data);
    if(lost.length)return modal('重置节点参数',contract.lossMessage(lost),'重置并断开',form=>{
      contract.trimEdges(graph,lost,form);commit(graph);
    },'provider-edit');
    commit(graph);return;
  }
  if(name==='model-run'){$('modal').close();return openHistory(job)}
  if(name==='model-original'){
    const file=await request('/api/originals/'+id,undefined,true);
    const url=URL.createObjectURL(file),a=document.createElement('a');
    a.download='Atelier-source-'+id+'.'+file.type.split('/')[1];a.href=url;
    document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);return;
  }
  if(name==='model-freeze'){
    const r=s.tab==='history'?s.detail:s.run;
    const act=ref(r.actions,id);
    const n=board.node(act.node);
    if(!n || short(n.type)!=='LLM' || s.flow.id!==r.flow || s.flow.rev!==r.rev || ui.dirty())
      throw Error('请打开原工作流的同一修订后再固定，或在「固定文字」节点填写动作 ID 与输出摘要。');
    if(!contract.matches(n,act.output))throw Error('输出结构已变化，请回到当时的草稿修订再固定。');
    const structure=act.output.field==='custom'?JSON.stringify(act.output.schema):'';
    const restore=s.request!==r.request||JSON.stringify(s.context)!==JSON.stringify(r.context);
    return modal('固定这份文字输出',`<p>把当前草稿的「LLM 改写」换为本地读取。保留当时的请求和上下文，可撤销。</p>
        ${restore?hint('当前请求或上下文已变化。确认会恢复这次文字试跑时的输入。'):''}
        <pre>${esc(act.output.text)}</pre>${contract.result(act.output)}<small>${hex(r.id)} · ${esc(act.node)} → text · ${hex(act.output.hash)}</small>`,
      '固定并回到画布',async()=>{
        const g=await edited({op:'replace',ids:[act.node],type:'FixedText',data:{source:id,sourceHash:act.output.hash,field:act.output.field,structure}});
        s.request=r.request;s.context=structuredClone(r.context);
        commit(g.graph);await ui.go('canvas');board.choose(g.change.added,true);render(true);
        toast('已固定 · 再次试跑只会调用后续模型');
      });
  }
  if(['model-revoke','model-cancel','model-ack'].includes(name)){
    const action=name.split('-')[1], label={revoke:'撤销授权',cancel:'停止后续动作',ack:'记录人工核对'}[action];
    return modal(label,hint(action==='ack'?'请先在供应商处核对原单。核销只记账，不退回额度，不补图，不把未知交付改成成功。':
      '只阻止未发动作。已发出的操作无法撤回，仍可能计费。')+(action==='ack'?
        input('note','处置说明 · 不要填写 Key','','required maxlength="240"'):''),
      '确认'+label,async form=>{
        await request('/api/provider/control',{op:action,id,...(action==='ack'?{note:form.get('note')}:{})});
        if(action==='revoke')await manage(ui,'grant');
        else {toast('已记录');await openHistory(s.detail.id)}
      });
  }
}


