import {byId as $, icon, ib, esc, hex, sizeOf, states, modes, kinds, short} from './icons.js';
import {Board} from './canvas.js';
import * as views from './views.js';
const {button} = views;
const wait = ms=>new Promise(resolve=>setTimeout(resolve,ms));
const clone = structuredClone;
// Wire objects are canonicalized by the service. Property order is not a
// change, but the order of edges, candidate lists and references is.
function equal(a,b) {
  if(a===b)return true;
  if(!a || !b || typeof a!=='object' || typeof b!=='object' || Array.isArray(a)!==Array.isArray(b))return false;
  const keys=Object.keys(a);
  return keys.length===Object.keys(b).length && keys.every(k=>Object.hasOwn(b,k)&&equal(a[k],b[k]));
}
const tag=document.querySelector('meta[name=atelier-session]');
const auth=tag.content || sessionStorage.getItem('atelier-session');
tag.remove();
if (auth) sessionStorage.setItem('atelier-session',auth);
history.replaceState(null,'','/');
const s={state:null,tab:'canvas',flow:null,base:null,undo:[],redo:[],run:null,request:'',context:{},
         pending:false,stale:false,progress:'',remote:0,specs:{},historyId:null,offset:0,filter:'all',busy:0};
let board,toastTimer,menu,submitModal,epoch=0,spin=0;
const apiError=(message,details={})=>Object.assign(new Error(message),details);
const imageCache=new Map();
const safe=fn=>(...args)=>{
  try { Promise.resolve(fn(...args)).catch(report) } catch(error){report(error)}
};

function toast(message, bad=false, lifetime=bad?6000:2600) {
  clearTimeout(toastTimer);
  $('toast').hidden=false;
  $('toast').className=bad?'bad':'';
  $('toast').innerHTML=icon(bad?'warn':'check',17)+`<span>${esc(message)}</span>`;
  toastTimer=setTimeout(()=>$('toast').hidden=true,lifetime);
}
function report(err){
  if(['offline','unauthorized','storage'].includes(err.code))serviceNotice(err.message);
  if(err.code==='conflict') {
    if(err.current) s.remote=err.current;
    safe(refreshState)();
    top();
  }
  const message=(err.message || '本地操作未完成，请查看运行记录。')+
    (err.run?' 请在「运行记录」核对 '+err.run.slice(0,8)+'。':'');
  if($('modal').open && $('modal').querySelector('.modal-error')){
    const out=$('modal').querySelector('.modal-error'); out.textContent=message; out.hidden=false;
  } else toast(message,true);
  if (err.node && s.flow && board.node(err.node) && s.tab==='canvas' && !$('modal').open) {
    board.choose([err.node],true); board.locate(err.node);
  }
}
async function request(path, body, png=false) {
  if(!auth) throw apiError('请双击 v2 文件夹里的 Start-Atelier.cmd 打开本机画室。');
  const headers={'Authorization':'Session '+auth,'X-Atelier':'workbench'};
  const options={method:body===undefined?'GET':'POST',headers,redirect:'error',credentials:'omit',cache:'no-store'};
  if(body!==undefined){
    headers['Content-Type']='application/json';
    options.body=path==='/api/inspect-file' ? body : JSON.stringify(body);
  }
  let res;
  try{ res=await fetch(path,options) }
  catch { throw apiError('画室没有回复。请重新启动，并核对运行记录后再操作。',{code:'offline'}) }
  if(png && res.ok && res.headers.get('Content-Type')==='image/png') return res.blob();
  const result=await res.json().catch(()=>({error:'服务返回了无法识别的结果'}));
  if(!res.ok || png) throw apiError(result.error || '读取失败',result);
  return result;
}
async function exclusive(fn) {
  if(s.busy) return;
  s.busy++;
  document.body.classList.add('writing');
  const hold=setTimeout(()=>document.body.classList.add('working'),350);
  try {return await fn()}
  finally {
    clearTimeout(hold); s.busy--;
    document.body.classList.remove('writing','working');
  }
}
function imageUrl(path) {
  if(!imageCache.has(path)){
    const pending=request(path,undefined,true).then(blob=>URL.createObjectURL(blob)).catch(err=>{
      imageCache.delete(path);throw err;
    });
    imageCache.set(path,pending);
    if(imageCache.size>60){
      const oldest=imageCache.keys().next().value,old=imageCache.get(oldest);
      old.then(url=>URL.revokeObjectURL(url)).catch(()=>{});
      imageCache.delete(oldest);
    }
  }
  return imageCache.get(path);
}
function loadImages(parent){
  for (const img of parent.querySelectorAll('img[data-src]')){
    const path=img.dataset.src;
    imageUrl(path).then(url=>{if(img.isConnected) img.src=url}).catch(err=>{
      if(img.isConnected){
        const el=img.closest('.thumbnail');
        if(el){el.textContent='原件不可用';el.title=err.message;el.classList.add('missing')}
        else img.alt='色卡缺失';
      }
    });
  }
}
async function download(id, sha='') {
  const path=`/api/runs/${id}/${sha?'artifacts/'+sha:'image'}`;
  const blob=await request(path,undefined,true);
  const url=URL.createObjectURL(blob),a=document.createElement('a');
  a.download=`Atelier-${id}${sha?'-'+sha.slice(0,10):''}.png`;a.href=url;
  document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);
  toast('已交给浏览器下载 PNG 原图');
}
function forgetImages(id) {
  for(const [path,pending] of imageCache){
    if(path.startsWith('/api/runs/'+id+'/')){
      pending.then(url=>URL.revokeObjectURL(url)).catch(()=>{});
      imageCache.delete(path);
    }
  }
}
async function refreshOriginal(id){
  if(!id)return;
  const item=await request('/api/runs/'+id);
  if(s.run?.id===id && (item.state!==s.run.state || !item.ready && s.run.ready)){
    forgetImages(id);s.run=item;render(false,true);
  }
  if(s.tab==='history' && s.detail?.id===id && s.detail.state!==item.state){
    forgetImages(id);await openHistory(id);
  }
}
async function viewImage(id,sha='') {
  const run=s.tab==='history'?s.detail:s.run;
  const changed=s.tab==='canvas' && s.stale && id===s.run?.id;
  const image=`/api/runs/${id}/${sha?'artifacts/'+sha:'image'}`;
  let blob;
  try {blob=await request(image,undefined,true)}
  catch(err) {forgetImages(id);safe(refreshOriginal)(id);throw err}
  const url=URL.createObjectURL(blob);
  const prior=changed && s.error;
  const title=(prior?'上次的':changed?'改动前的':'')+(sha?'节点原图':'交付原图');
  const caption=run?.id===id?
    `<figcaption><span>${esc(runTitle(run))} · ${hex(id)}</span>${esc(run.request)}</figcaption>`:'';
  modal(title,
    `${prior?'<div class="stale-note">本次试跑未确认。下方为上一次的图片，请先查看运行记录。</div>':
        changed?'<div class="stale-note">画布或请求已更改。关闭图片后，点「试跑」生成新图。</div>':''}
    <figure class="full-art"><img src="${url}" alt="放大原图">${caption}</figure>`,'',
    null,'viewer',button('download','download',prior?'下载上次的图':changed?'下载改动前的图':'下载原图','accent',`data-job="${id}" data-sha="${sha}"`));
  $('modal').addEventListener('close',()=>URL.revokeObjectURL(url),{once:true});
}
function modal(title,html,confirm='',fn=null,kind='',tools=''){
  closeMenu();
  const d=$('modal');
  d.className=kind;
  submitModal=fn;
  d.innerHTML=`<form id="modalForm" autocomplete="off">
    <header><h2>${esc(title)}</h2>${tools}${ib('dismiss','close','关闭')}</header>
    <section class="modal-body">${html}<div class="notice error modal-error" hidden></div></section>
    ${confirm?`<footer>${button('dismiss','','取消','plain')}<button class="accent" type="submit">${esc(confirm)}</button></footer>`:''}</form>`;
  if(!d.open) d.showModal();
  d.querySelector('input[autofocus]')?.select();
  loadImages(d);
}
function confirmAction(title,description,action,fn){
  modal(title,`<p>${esc(description)}</p>`,action,fn);
}
function closeMenu(){
  $('popover').hidden=true; menu=null;
}
function showAt(x,y,width=292) {
  const p=$('popover');
  p.hidden=false;
  p.style.width=Math.min(window.innerWidth-24,width)+'px';
  p.style.left=Math.min(Math.max(12,x),window.innerWidth-p.offsetWidth-12)+'px';
  p.style.top=Math.min(Math.max(12,y),window.innerHeight-p.offsetHeight-12)+'px';
}
function storage(label){
  return 'atelier:'+s.state.space+':'+label;
}
function remember(label,obj){
  try {localStorage.setItem(storage(label),JSON.stringify(obj))} catch {}
}
function recalled(label,other=null) {
  try{return JSON.parse(localStorage.getItem(storage(label)) || 'null') ?? other} catch{return other}
}
function snapshot(){
  return {name:s.flow.name,graph:s.flow.graph};
}
function dirty(){return !!s.flow && (s.flow.name!==s.base.name || !equal(s.flow.graph,s.base.graph))}
function active(){return s.state.releases.find(r=>r.id===s.state.active)}
function runTitle(r){
  return modes[r.mode]+' · '+(r.release || 'r'+r.rev);
}
function syncStale(){
  s.stale=!!s.run && (!!s.error || s.request!==s.run.request || !equal(s.context,s.run.context || {}) || !equal(s.run.graph,s.flow.graph));
}
function top(){
  if(!s.flow) return;
  $('flowName').textContent=s.flow.name;
  $('draft').textContent='草稿 r'+s.flow.rev;
  $('active').innerHTML=`<span class="dot"></span>${s.state.active} 在用`;
  $('active').title=`当前入口 · ${active().name} r${active().rev}，点击回滚或查看记录`;
  $('save').disabled=!dirty();
  $('save').title=dirty()?'保存草稿 · Ctrl + S':'已保存 · Ctrl + S';
  $('save').classList.toggle('changed',dirty());
  $('changes').innerHTML=s.remote?
    `<button class="warn" data-act="reload">${icon('warn',15)}有新修订 r${s.remote} · 重新读取</button>`:
    (dirty()?`<span class="unsaved">●</span> 未保存`:icon('check',14)+'已保存');
  $('edits').querySelector('[data-act=undo]').disabled=!s.undo.length;
  $('edits').querySelector('[data-act=redo]').disabled=!s.redo.length;
  for(const b of $('tabs').querySelectorAll('button')) b.classList.toggle('selected',b.dataset.tab===s.tab);
  $('publish').disabled=s.pending;
  document.title=(dirty()?'● ':'')+s.flow.name+' · Atelier 画室';
}
function prompt(){
  if($('request').value!==s.request) $('request').value=s.request;
  const count=[...s.request].length;
  $('letterCount').textContent=count+' / 96';
  $('letterCount').classList.toggle('error',count>96);
  const ctx=Object.keys(s.context).length;
  $('contextBtn').innerHTML=icon(ctx?'tune':'add',13)+(ctx?'上下文 · '+ctx:'上下文');
  $('try').innerHTML=icon(s.pending?'spin':'play',16)+(s.pending?'执行中':'试跑');
  $('try').disabled=s.pending;
  let last=icon('info',14)+'仅试跑草稿，不影响发布版';
  if(s.pending) last=icon('spin',14)+'正在运行'+(s.progress?' · '+esc(s.progress):'…');
  else if(s.error) last=`<button class="plain danger-text" data-act="last-error" title="${esc(s.error)}">${icon('warn',15)}${esc(s.error)}</button>`;
  else if(s.run) {
    const run=s.run;
    const label=(s.stale?'改动前 · ':'')+(run.ready ? runTitle(run) : states[run.state]);
    last=`<button class="plain ${run.ready?'':'danger-text'}" data-act="history-open" data-job="${run.id}" title="打开本次执行记录">
      ${icon(run.ready?'history':'warn',15)}${esc(label)}${icon('next',13)}</button>`;
  }
  $('last').innerHTML=last;
}
function inspect(){
  const p=$('inspector'), n=board.single, before=p.hidden;
  p.hidden=!(board.inspector && n);
  $('canvas').classList.toggle('inspecting',!p.hidden);
  if(p.hidden) p.replaceChildren();
  else{
    const old=p.querySelector('form')?.dataset.key===n.id?p.querySelector('.inspector-body').scrollTop:0;
    p.innerHTML=views.inspector(s,n);
    p.querySelector('.inspector-body').scrollTop=old;
    loadImages(p);
  }
  if (before!==p.hidden && board.autoFit) board.fit();
}
function render(fit=false, keepForm=false){
  syncStale();top();prompt();board.render(fit);
  if(!keepForm) inspect();
}
function commit(graph,{name=s.flow.name,keep=false,group='',fit=false}={}){
  if (equal(snapshot(),{name,graph})) return;
  if(!group || group!==s.editGroup){
    s.undo.push(clone(snapshot()));
    if(s.undo.length>100)s.undo.shift();
  }
  s.editGroup=group;s.redo=[];
  s.flow={...s.flow,name,graph};
  if(group && equal(s.undo.at(-1),snapshot())) {s.undo.pop();s.editGroup=''}
  s.error='';
  render(fit,keep);
}
function navigateUndo(back){
  const from=back?s.undo:s.redo,to=back?s.redo:s.undo;
  if(!from.length)return;
  to.push(clone(snapshot()));
  s.flow={...s.flow,...from.pop()}; s.editGroup='';
  board.inspector=false; board.ids.clear(); board.cancelConnection();
  render(true);toast(back?'已撤销':'已重做');
}
async function edited(op,g=s.flow.graph){
  return request('/api/edit',{graph:g,op});
}
async function change(op,options={}){
  const result=await edited(op);
  commit(result.graph,options);
  return result;
}
function guardForm(){
  const form=$('nodeForm');
  if(form && !form.reportValidity()) throw apiError('请先修正节点参数');
}
function serviceNotice(message=''){
  const el=$('serviceNotice');
  el.textContent=message+(message && dirty()?' 可点左上文件夹导出当前画布，保留未保存的编辑。':'');
  el.hidden=!message;
}
async function refreshState(){
  const state=await request('/api/state');
  s.state=state;
  serviceNotice(state.storageBlocked?'写入中断，已暂停接单。请检查磁盘空间，停机重开并核对原单。':
    state.outdated?'当前发布与本机绘制版本不符。请恢复配套文件，或试跑后重新发布。':
    state.assetIssue?'合成参考异常 · '+state.assetIssue+' 不依赖它的草稿和历史原图仍可使用。':'');
  s.specs=Object.fromEntries(state.catalog.map(d=>[d.type,d]));
  if(s.flow){
    const current=state.flows.find(f=>f.id===s.flow.id);
    s.remote=current && current.rev>s.flow.rev ? current.rev : 0;
    top();
  }
}
async function save(show=true){
  if(board.tool)throw apiError('请先完成拖动，或按 Esc 取消。');
  guardForm();
  if(s.remote) throw apiError('这份工作流已在其他窗口更新。请重新读取或将本地改动另存副本。',{code:'conflict'});
  if(!dirty()){
    if(show) toast('已是最新草稿');
    return;
  }
  const editing=s.flow;
  const saved=await request('/api/save',{flow:editing.id,rev:editing.rev,...snapshot()});
  if(s.flow.id!==saved.id)return;
  const changed=s.flow!==editing;
  s.flow=changed?{...s.flow,rev:saved.rev,updated:saved.updated}:saved;
  s.base=clone(saved); s.editGroup=''; s.remote=0;
  const form=$('nodeForm');
  const savedNode=form && saved.graph.nodes.find(n=>n.id===form.dataset.key);
  if(savedNode)for(const field of form.querySelectorAll('[data-field]'))field.beforeEdit=savedNode.data[field.name];
  const activeFlow=s.state.flows.find(f=>f.id===saved.id);
  Object.assign(activeFlow || {},{rev:saved.rev,name:saved.name,updated:saved.updated});
  render(false,!!$('nodeForm')?.contains(document.activeElement));
  if(changed && dirty()) {
    const message=`草稿 r${saved.rev} 已保存，之后的编辑仍在画布上，请再次保存。`;
    if(!show)throw apiError(message);
    toast(message,true);
  }else if(show)toast(`草稿 r${saved.rev} 已保存，发布版保持不变`);
}
function _rememberRun(r){
  remember('run:'+r.flow,r.id);
}
async function openFlow(id,{silent=false,prior=null}={}){
  const ticket=++epoch;
  const flow=await request('/api/flows/'+id);
  if(ticket!==epoch)return;
  let run=null;
  const key=s.state.latestPreviews?.[id] || recalled('run:'+id) ||
    s.state.releases.find(v=>v.flow===id && v.rev===flow.rev)?.probe;
  if(typeof key==='string' && /^[a-f0-9]{32}$/.test(key)){
    try{run=await request('/api/runs/'+key)}catch{}
  }
  if(ticket!==epoch) return;
  if(run && run.flow!==id) run=null;
  s.flow=flow;s.base=clone(flow);s.run=run;s.undo=[];s.redo=[];s.editGroup='';s.remote=0;s.error='';
  s.progress=run?.step || '';s.pending=!!run?.pending;
  s.request=prior?.request || run?.request || s.state.example;
  s.context=clone(prior?.context || run?.context || {});
  remember('current',flow.id);
  board.ids.clear();board.inspector=false;board.edge='';board.connection=null;board.setMode('cursor');
  await go('canvas');
  render(true);
  if(!silent) toast('已打开「'+flow.name+'」');
  if(run?.pending)safe(()=>preview(run))();
}
async function reload(){
  const apply=async()=>{await refreshState();await openFlow(s.flow.id,{prior:s})};
  if(dirty()) return confirmAction('读取最新修订','未保存的编辑将被丢弃。如需保留，请先新建副本。','丢弃并读取',apply);
  await apply();
}
async function switchFlow(id){
  if(id===s.flow.id) return reload();
  if(dirty()) return confirmAction('切换工作流','当前有未保存的改动。保存后打开另一份工作流。','保存并切换',async()=>{await save(false);await openFlow(id)});
  await openFlow(id);
}
async function flows(){
  await refreshState();
  $('popover').innerHTML=views.flowList(s);
  menu={kind:'flows'};
  const r=$('flowsBtn').getBoundingClientRect();
  showAt(r.left-8,r.bottom+12,338);
}
function shelf(id){
  const flow=s.state.flows.find(f=>f.id===id);
  if(!flow)return;
  if(s.flow.id===id && dirty()) throw apiError('请先保存这份草稿，再收起。');
  const archived=!flow.archived;
  const apply=async()=>{
    await request('/api/archive',{flow:flow.id,rev:flow.rev,archived});
    await refreshState();
    if(archived && s.flow.id===flow.id)await openFlow('sample',{silent:true});
    toast(archived?'已收起 · 可在工作流列表底部找回':'草稿已重新显示');
  };
  if(!archived)return exclusive(apply);
  confirmAction('收起「'+flow.name+'」','草稿会移至列表底部的「已收起」。所有原件、运行和发布继续保留。','收起草稿',apply);
}
function newFlow(type){
  const title=({duplicate:'新建副本',new:'新建工作流',rename:'重命名工作流'})[type];
  const name=type==='new'?'我的工作流':s.flow.name+(type==='duplicate'?' · 副本':'');
  modal(title,views.newForm(type,name.slice(0,40)),type==='rename'?'应用名称':'创建并打开',async form=>{
    const next=form.get('name').trim();
    if(!next)throw apiError('请填写工作流名称');
    if(type==='rename'){commit(s.flow.graph,{name:next});return}
    const prior=type==='duplicate'?{request:s.request,context:clone(s.context)}:null;
    let data;
    if(type==='new') {
      if(dirty()) await save(false);
      data={name:next,template:form.get('template')};
    } else if(dirty() || s.remote) {
      data={name:next,graph:s.flow.graph};
    } else data={name:next,source:s.flow.id,rev:s.flow.rev};
    const flow=await request('/api/new',data);
    await refreshState();await openFlow(flow.id,{prior});
  });
}
function fileMenu(){
  const message=dirty()?'当前画布有未保存的编辑，导出会一并保留。':'包括节点、参数、布局和接线。';
  modal('工作流文件',
    `<p>${esc(s.flow.name)} · r${s.flow.rev}　${message}</p>
     <p>只导出工作流。图片、请求、上下文、版本记录和凭据不写入文件。</p>
     ${button('save-file','download','导出当前画布','accent')}
     <div class="section-title">从本机新建</div>
     <p>请选择本机画室或 CLI 导出的工作流 JSON。先检查内容，确认后另建草稿。</p>
     <label class="choose-file">选择工作流文件<input type="file" accept=".json,application/json" name="workflow" required></label>`,
    '检查文件',async form=>{
      const file=form.get('workflow');
      if(!file || !/\.json$/i.test(file.name) || !file.size || file.size>524288)
        throw apiError('请选择小于等于 512 KiB 的工作流 JSON。');
      let raw;
      try {raw=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer())}
      catch {throw apiError('无法读取文件，请使用 UTF-8 格式的工作流。')}
      const doc=await request('/api/inspect-file',raw);
      const names=doc.graph.nodes.map(n=>s.specs[n.type].label);
      modal('导入为新草稿',
        `<label class="field"><span>新草稿名称</span><input autofocus name="name" required maxlength="40" value="${esc(doc.name)}"></label>
        <p>来源 ${esc(doc.id)} · r${doc.rev}　${names.length} 个节点 · ${doc.graph.edges.length} 条线</p>
        <div class="chip-list">${names.map(n=>`<span>${esc(n)}</span>`).join('')}</div>
        ${views.raw(doc.graph,'查看参数与连线')}
        <p class="notice">${dirty()?'将先保存当前草稿。':''}只创建新工作流，不覆盖原稿，不执行或切换发布。</p>`,
        '创建并打开',async fields=>{
          if(dirty())await save(false);
          const opened=await request('/api/new',{graph:doc.graph,name:fields.get('name').trim()});
          await refreshState();await openFlow(opened.id);
        });
    });
}
function saveFile(){
  const {id,name,rev,graph}=s.flow;
  const blob=new Blob([JSON.stringify({id,name,rev,graph},null,2)+'\n'],{type:'application/json'});
  const a=document.createElement('a');
  a.href=URL.createObjectURL(blob);
  a.download=`Atelier-${id}-r${rev}${dirty()?'-draft':''}.json`;
  document.body.appendChild(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  $('modal').close();
  toast('已交给浏览器下载工作流 JSON。草稿的保存状态不变。');
}
function palette(x=78,y=120,at=null,source=null){
  menu={kind:'palette',at,source};
  const title=source?'连接'+kinds[source.kind]:'添加节点';
  $('popover').innerHTML=`<div class="palette"><div class="menu-title">${title}${ib('close-menu','close','关闭节点库','',15)}</div>
    <label class="search">${icon('search',16)}<input id="find" type="search" placeholder="搜索节点" autocomplete="off"></label>
    <section id="options">${views.palette(s.specs,source)}</section></div>`;
  showAt(x,y,268);$('find').focus();
  $('find').oninput=()=>$('options').innerHTML=views.palette(s.specs,source,$('find').value);
}
async function addNode(kind, opt={}, location=null, data={}) {
  const placing=location || menu || {};
  closeMenu();
  const at=board.suggest(placing.at,kind==='Output'?308:208);
  const result=await edited({op:'add',type:kind,...at,data});
  const id=result.change.added[0];
  let doc=result.graph;
  if(placing.source) {
    const p=placing.source;
    const wire=p.side==='inputs'?
      {source:id,sourceHandle:opt.port,target:p.which,targetHandle:p.handle}:
      {source:p.which,sourceHandle:p.handle,target:id,targetHandle:opt.port};
    doc=(await edited({op:'connect',...wire},doc)).graph;
  }
  board.choose();commit(doc,{fit:!placing.at});
  board.setMode('cursor'); board.choose([id]);board.locate(id);
}
async function remove(){
  if(board.edge) return change({op:'disconnect',id:board.edge});
  if(!board.ids.size) return;
  const ids=[...board.ids];
  await change({op:'remove',ids});board.choose();
  board.revealIfEmpty();
  toast('已移除选区，可用 Ctrl + Z 撤销');
}
function insert(){
  const id=board.edge;
  const wire=s.flow.graph.edges.find(e=>e.id===id);
  if(!wire)return;
  const allowed=board.insertable(wire);
  const menu=allowed.map(d=>`<label><input type="radio" name="kind" value="${d.key}" ${d===allowed[0]?'checked':''}>
    <span>${icon(d.icon)}<b>${esc(d.label)}</b><small>${esc(d.description)}</small></span></label>`).join('');
  modal('在线上插入节点',`<p>${esc(wire.source)} → ${esc(wire.target)}　自动接好两端，可撤销。</p>
    <div class="template-options">${menu}</div>`,'插入并编辑',async form=>{
    const result=await change({op:'insert',wire:id,type:form.get('kind')},{fit:true});
    board.choose(result.change.added,true);board.fit();
    toast('两端已连接，可以直接改参数');
  });
}
function replace(){
  const ids=[...board.ids],g=s.flow.graph,chosen=new Set(ids);
  const incoming=g.edges.filter(e=>chosen.has(e.target)&&!chosen.has(e.source));
  const out=g.edges.filter(e=>chosen.has(e.source)&&!chosen.has(e.target));
  if(incoming.length!==1 || !out.length || new Set(out.map(e=>e.source+'.'+e.sourceHandle)).size!==1)
    throw apiError('请框选具有一个输入和一个对外输出的连续节点，保留选区两侧的连线。');
  const first=incoming[0], last=out[0];
  const input=s.specs[board.node(first.target).type].inputs.find(p=>p.key===first.targetHandle).kind;
  const output=s.specs[board.node(last.source).type].outputs.find(p=>p.key===last.sourceHandle).kind;
  const allowed=Object.values(s.specs).filter(d=>d.inputs.length===1 && d.outputs.length===1 &&
     d.inputs[0].kind===input && d.outputs[0].kind===output);
  if(input===output) allowed.push({key:'bypass',label:'直接旁路'});
  if (!allowed.length) throw apiError('当前没有匹配这一段端口的本机节点。');
  const best=allowed.find(x=>x.key==='Agent' && ids.length>1) || allowed.find(x=>x.type!==board.node(ids[0]).type) || allowed[0];
  const content=`<p>${ids.map(i=>s.specs[board.node(i).type].label).join('、')}</p>
    <div class="route-line"><code>${first.source}.${first.sourceHandle}</code>${icon('arrow')}<span class="tag">${kinds[input]} → ${kinds[output]}</span>${icon('arrow')}<code>${last.target}.${last.targetHandle}</code></div>
    <label class="field"><span>替换为</span><select name="type">${allowed.map(a=>`<option value="${a.key}" ${a===best?'selected':''}>${a.label}${a.simulated?' · 模拟':''}</option>`).join('')}</select></label>
    <p>保留选区外的节点、布局与跨界连线。兼容参数会一起带过去，可一次撤销。</p>`;
  modal('整段替换',content,'替换选区',async form=>{
    const result=await change({op:'replace',ids,type:form.get('type')},{fit:true});
    board.choose(result.change.added);toast('已换段 · 可撤销或试跑');
  });
}
function layout(){
  // Presentation-only levels. Execution order stays inside NodeTool.
  const g=clone(s.flow.graph);
  const col=Object.fromEntries(g.nodes.map(n=>[n.id,0]));
  for(let i=0;i<g.nodes.length;i++)for(const e of g.edges)col[e.target]=Math.max(col[e.target],col[e.source]+1);
  const amounts={},seen={};
  for(const c of Object.values(col))amounts[c]=(amounts[c] || 0)+1;
  for(const n of g.nodes){
    const c=col[n.id], k=seen[c]||0;seen[c]=k+1;
    n.ui_properties.position={x:c*258,y:(k-(amounts[c]-1)/2)*248};
  }
  commit(g,{fit:true});board.fit();
}

async function preview(existing=null){
  if(s.pending && !existing)return;
  if(!existing)guardForm();
  const text=s.request;
  if(!existing && (!text.trim() || [...text].length>96 || text.split('\n').length>3)) {
    $('request').focus();
    throw apiError('请填写 1 至 96 个字的请求，最多三行。');
  }
  const token=epoch;
  const context=clone(s.context);
  s.error='';s.progress='';s.pending=true;
  render(false,true);
  let job=existing;
  try{
    if(!existing)await exclusive(async()=>{
      await save(false);
      job=await request('/api/preview',{flow:s.flow.id,rev:s.flow.rev,request:text,context});
    });
    if(!job)return;
    // Some local edits fail before a job exists. Keep the previous receipt
    // in that case, and clear it only when the next job has an identity.
    s.run=null;
    _rememberRun(job);
    while (job.pending && epoch===token){
      await wait(400);
      job=await request(job.status_url);
      if(epoch!==token)return;
      if(s.progress!==job.step){
        s.progress=job.step || '';
        prompt(); board.render();
      }
    }
    if(epoch!==token)return;
    s.run=job;
    if(job.ready) toast('试跑完成 · '+sizeOf(job)+' PNG');
    else if(job.error) toast(job.error,true);
  }catch(err){
    if(epoch===token) s.error=err.message;
    throw err;
  }finally{
    if (token===epoch) {
      s.pending=false;s.progress='';
      render(false,!!$('nodeForm')?.contains(document.activeElement));
      if (s.tab==='history' && job && s.historyId===job.id) await openHistory(job.id);
    }
  }
}
async function plan(publish,probeRun=''){
  await save(false);
  const args={flow:s.flow.id,rev:s.flow.rev};
  if(probeRun)args.probeRun=probeRun;
  const p=await request('/api/plan',args);
  const candidate=s.run?.mode==='preview' && s.run.ready && !s.stale &&
    s.run.rev===p.rev && s.run.flow===p.flow ? s.run.id : '';
  modal(publish?'发布草稿':'运行预演',views.planPanel(p,publish,s.specs,candidate),publish?'确认发布':'',publish?async()=>{
    const result=await request('/api/publish',{...args,approval:p.approval,epoch:p.epoch});
    await refreshState();
    if(s.tab==='versions') $('versions').innerHTML=views.versions(s);
    toast(`已发布 ${result.active} · 原有订单继续使用受理时版本`);
  }:null);
}
function activate(id) {
  const nonce=s.state.epoch;
  const dest=s.state.releases.find(v=>v.id===id);
  confirmAction('确认切换至 '+id,`将入口从 ${s.state.active} 切换到 ${id}「${dest.name}」。请等右上角显示「${id} 在用」再发新单。切换完成前的订单仍按旧版执行，草稿不变。`,'确认切换',async()=>{
    const result=await request('/api/activate',{release:id,epoch:nonce});
    await refreshState();$('versions').innerHTML=views.versions(s);
    toast('入口已切换到 '+result.active);
  });
  $('modalForm').dataset.waitFor='正在切换至 '+id+'，请稍候';
}
function contextBox(){
  const keys=['place','observer','subject','encounter','outfit'], labels=['地点','观察者','主体','第几次相遇','服装版本'];
  modal('本次请求的上下文',`<p>选填。只用于本次本地试跑。留空时由节点读取文字。</p>
    ${keys.map((k,i)=>`<label class="field"><span>${labels[i]}</span><input name="${k}" autocomplete="off" ${i===3?'type="number" min="1" max="9999"':'maxlength="60"'} value="${esc(s.context[k])}" placeholder="${['图书馆','桃子','晴汐','2','q2'][i]}"></label>`).join('')}
    ${button('clear-context','','清空上下文','plain')}`,'应用',form=>{
    const next={...s.context};
    for(const key of keys){
      const v=form.get(key).trim();
      if(!v) delete next[key];
      else if(String(s.context[key])!==v) next[key]=key==='encounter'?Number(v):v;
    }
    s.context=next;render();
  });
}

async function go(tab){
  s.tab=tab;
  closeMenu();
  for(const k of ['canvas','history','versions']) $(k).hidden=tab!==k;
  top();
  if(tab==='canvas'){
    ++spin;
    if(board.autoFit) board.fit();
    board.map();
  } else if(tab==='history'){
    await openHistory();
  } else {
    ++spin;
    await refreshState();
    $('versions').innerHTML=views.versions(s);
  }
}
function rows(){
  const all=s.page?.runs || [], selected=s.filter==='all'?all:all.filter(r=>r.mode===s.filter);
  $('runRows').innerHTML=views.runRows(selected,s.historyId,s.state.releases);
  $('runPrev').disabled=!s.offset;
  $('runNext').disabled=s.offset+all.length>=s.page.total;
  $('range').textContent=`${s.offset+1}–${s.offset+all.length} / ${s.page.total}`;
}
async function openHistory(id=null){
  const seq=++spin;
  if(s.tab!=='history'){
    s.tab='history';$('canvas').hidden=true;$('versions').hidden=true;$('history').hidden=false;top();
  }
  const page=await request('/api/runs/page/'+s.offset);
  if(seq!==spin) return;
  s.page=page;
  if(!id || page.runs.some(r=>r.id===id)){
    if(!id) id=page.runs.find(r=>s.filter==='all'||r.mode===s.filter)?.id;
  }
  s.historyId=id;
  $('history').innerHTML=`<aside class="history-side">
    <div class="inline"><h2>运行记录</h2>${ib('update-history','refresh','刷新记录')}</div>
    <select id="filter" aria-label="筛选这一页的来源">${[['all','全部来源'],...Object.entries(modes)].map(([k,v])=>`<option value="${k}" ${s.filter===k?'selected':''}>${v}</option>`).join('')}</select>
    <div id="runRows"></div><footer>${ib('prev-page','back','上一页','id="runPrev"')}<small id="range"></small>${ib('next-page','next','下一页','id="runNext"')}</footer></aside>
    <article class="history-detail" id="detail"><p class="empty-line">${id?'正在读取记录…':'这一页没有对应记录。'}</p></article>`;
  rows();
  $('filter').onchange=()=>{s.filter=$('filter').value;safe(openHistory)()};
  $('runRows').querySelector('.selected')?.scrollIntoView({block:'nearest'});
  if(!id) return;
  do{
    const r=await request('/api/runs/'+id);
    if(seq!==spin)return;
    s.detail=r;
    $('detail').innerHTML=views.runDetail(s,r);
    loadImages($('detail'));
    const job=page.runs.find(j=>j.id===r.id);
    if(job && job.state!==r.state){Object.assign(job,r);rows()}
    if(!r.pending) break;
    await wait(680);
  }while(seq===spin);
}
function fork(r,mode){
  const review=mode==='review';
  const select=r.trace.find(t=>short(t.type)==='Select' && t.detail.decision);
  const tickets=select.inputs.ballots;
  const fields=[...(review?s.specs['atelier.local.Judge'].fields:[]), ...s.specs['atelier.local.Select'].fields];
  const values={profile:tickets.profile,...select.data};
  modal(review?'固定候选，只换评审':'固定原票，只改汇总',
    `<p>从 ${hex(r.id)} 的 ${tickets.batch.items.length} 张原稿另开一笔。原件缺失或校验失败时停止。</p>
    <div class="notice">新增绘制 0 张 · 新增评审 ${review?3:0} 席 · 汇总 1 次</div>
    ${r.finishing?.length?`<p>选中后沿用原来的处理步骤　${r.finishing.map(esc).join(' → ')}</p>`:''}
    ${fields.map(f=>views.field(f,values[f.key],'fork')).join('')}`,review?'开始重评':'重新汇总',async form=>{
      const opts={};
      for(const f of fields) opts[f.key]=f.kind==='int'?Number(form.get(f.key)):form.get(f.key);
      const child=await request('/api/fork',{id:r.id,mode,...opts});
      s.offset=0;s.filter='all';safe(openHistory)(child.id);
    });
}
async function retry(r){
  s.request=r.request;s.context=clone(r.context);s.error='';
  await go('canvas');board.choose();render();
  $('request').focus();
  toast('已带入原请求。点击试跑将按当前草稿重新绘制。');
}
async function historicalCopy(id){
  guardForm();
  const r=await request('/api/runs/'+id);
  const doc=await request(`/api/flows/${r.flow}/revisions/${r.rev}`);
  const title=doc.name.slice(0,26)+' · r'+doc.rev+' 副本';
  const source=(r.mode==='review'||r.mode==='aggregate')?'取最初绘制用的完整草稿。':'';
  modal('复用当时的工作流',`<p>${esc(doc.name)} · r${doc.rev}　原运行 ${hex(id)}</p>
    <p>${esc(r.request)}</p><label class="field"><span>新草稿名称</span>
    <input name="name" maxlength="40" required autofocus value="${esc(title)}"></label>
    <p class="notice">${source}${dirty()?'会先保存当前编辑。':''}复制原稿和输入，不影响当前发布。点击「试跑」才会重新绘制。</p>`,'创建并打开', async form=>{
      const name=form.get('name').trim();
      if(!name)throw apiError('请输入草稿名称');
      if(dirty())await save(false);
      const copy=await request('/api/new',{name,graph:doc.graph});
      await refreshState();await openFlow(copy.id,{prior:r});
    });
}
function help(cli){
  const html=cli?
    `<p>在 v2 文件夹打开 PowerShell，保持画室服务运行。</p>
      <pre>.\\Render.cmd "今天的图书馆，蓝色书签 0731"</pre>
      <p>默认发新单，取当前发布版。关闭浏览器后仍能领图。用 <code>--id 运行号</code> 领旧图。</p>
      <pre>.\\atelier.cmd flow list
.\\atelier.cmd flow show ${s.flow.id}
.\\atelier.cmd flow plan ${s.flow.id} --expect ${s.flow.rev}</pre>
      <p>作者命令写入同一份草稿。写入需明确修订号。切回画布点击刷新即可查看修改。</p>
      <div class="notice">本机入口 <code>POST ${location.origin}/v1/renders</code>。调用与管理凭据各自保存在本机。详见 v2 文件夹的 CLIENT.md 和 CLI.md。</div>`:
    `<div class="manual"><h3>第一张图</h3><p>在下方写一句话，点「试跑」。点击图片放大。装裱节点的四个色块可以直接换色。</p>
      <h3>编辑与复用</h3><p>点击顶部工作流名称新建空白图或副本。按 A 加节点，拖动圆点连接。点节点编辑，点线插入节点或断开。框选一段可以整体替换。用「版本」或「运行记录」可把当时的工作流另存为新草稿。</p>
      <h3>交给调用方</h3><p>保存和试跑只影响草稿。「发布」先校验，再切换入口。用「版本」回滚，「运行记录」取原图或只重评。</p>
      <div class="key-row"><kbd>Ctrl S</kbd>保存 <kbd>Ctrl Z</kbd>撤销 <kbd>Ctrl ↵</kbd>试跑 <kbd>F</kbd>适应画布</div>
      <p class="notice">本机离线版 · 仅限自制非私有文字。三种场景为程序插画，Agent 和评委用程序模拟，不接模型。关页面后画室继续运行，双击 Stop-Atelier.cmd 停止。</p>
      ${button('guide','command','查看独立调用方法','soft full')}</div>`;
  modal(cli?'本机调用':'画室操作指南',html);
}
function fillInspector(form){
  const n=board.node(form.dataset.key);
  if(!n)return false;
  const next=clone(s.flow.graph);
  const data=next.nodes.find(it=>it.id===n.id).data;
  const invalid=[];
  for(const f of s.specs[n.type].fields) {
    const input=form.elements.namedItem(f.key);
    if(input.validity.valid)data[f.key]=views.value(f,input);
    else{
      data[f.key]=input.beforeEdit ?? n.data[f.key];
      invalid.push(f.label+'应为'+(f.kind==='int'?f.min+'–'+f.max+' 的整数':'有效文字')+
        '。关闭将保留原值「'+data[f.key]+'」。');
    }
  }
  const notice=$('fieldNotice');
  notice.hidden=!invalid.length;
  notice.textContent=invalid.join(' ');
  commit(next,{keep:true,group:form.dataset.key+':'+document.activeElement?.name});
  if($('allowedRefs')){
    $('allowedRefs').innerHTML=views.referencePanel(s,board.node(n.id));
    loadImages($('allowedRefs'));
  }
  return !invalid.length;
}
function hookForms(){
  $('request').addEventListener('input',()=>{
    s.request=$('request').value;s.error='';
    syncStale();prompt();
    for(const text of document.querySelectorAll('[data-snippet]')) text.textContent=s.request || '在下方输入画面描述…';
    for(const count of document.querySelectorAll('[data-count]')) count.textContent=[...s.request].length;
    board.render();
  });
  $('inspector').addEventListener('focusin',e=>{
    const field=e.target;
    if(!field.dataset.field || !field.form)return;
    s.editGroup='';
    field.beforeEdit=board.node(field.form.dataset.key)?.data[field.name];
  });
  $('inspector').addEventListener('input',e=>{
    if(e.target.dataset.field && e.target.form)fillInspector(e.target.form);
  });
  $('inspector').addEventListener('submit',safe(async e=>{
    e.preventDefault();
    if(fillInspector(e.target)){
      const n=board.single;
      await edited({op:'set',id:n.id,data:n.data});
      s.editGroup='';
      board.choose();
      toast('参数已应用到画布');
    }
  }));
  $('modal').addEventListener('submit',safe(async e=>{
    e.preventDefault();
    if(!submitModal || s.busy)return;
    const callback=submitModal,form=e.target;
    const data=new FormData(form);
    const submit=form.querySelector('button[type="submit"]');
    const old=submit.innerHTML;
    submit.innerHTML=icon('spin',16)+esc(form.dataset.waitFor || '处理中…');submit.disabled=true;
    form.querySelector('.modal-error').hidden=true;
    try{
      await exclusive(()=>callback(data));
      if(submitModal===callback)$('modal').close();
    } finally{submit.innerHTML=old;submit.disabled=false}
  }));
  $('modal').addEventListener('cancel',e=>{if(s.busy)e.preventDefault()});
  $('modal').addEventListener('click',e=>{if(e.target===$('modal')&&!s.busy)$('modal').close()});
  $('modal').addEventListener('close',()=>{if(!$('modal').open)submitModal=null});
  document.addEventListener('pointerdown',e=>{
    if(!$('popover').hidden && !$('popover').contains(e.target) && !e.target.closest('[data-act="palette"],[data-act=flows]')) closeMenu();
  });
  window.addEventListener('beforeunload',e=>{
    if(dirty()){e.preventDefault();e.returnValue=''}
  });
}

function act(name,el){
  if(s.busy || !s.flow) return;
  const {id,job,sha,kind,port}=el?.dataset || {};
  if(!['palette','flows','add-node'].includes(name)) closeMenu();
  switch(name) {
    case 'flows': return menu?.kind==='flows'?closeMenu():flows();
    case 'new':case 'duplicate':case 'rename':return newFlow(name);
    case 'file':guardForm();return fileMenu();
    case 'save-file':return saveFile();
    case 'switch':return switchFlow(id);
    case 'shelf':return shelf(id);
    case 'reload':return reload();
    case 'save':return exclusive(()=>save());
    case 'undo':return navigateUndo(true);
    case 'redo':return navigateUndo(false);
    case 'palette':return menu?.kind==='palette'?closeMenu():palette(82,Math.min(145,window.innerHeight*.18));
    case 'close-menu':return closeMenu();
    case 'add-node':return exclusive(()=>addNode(kind,{port}));
    case 'add-request':return exclusive(()=>addNode('Request'));
    case 'pointer':return board.setMode('cursor');
    case 'pan':return board.setMode('hand');
    case 'lasso':return board.setMode('box');
    case 'layout':return layout();
    case 'zoomOut':return board.zoom(board.scale/1.2);
    case 'zoomIn':return board.zoom(board.scale*1.2);
    case 'fit':return board.fit();
    case 'actual':return board.zoom(1);
    case 'clear':board.cancelConnection();board.choose();return;
    case 'inspect':board.choose([id],true);board.locate(id);return;
    case 'disconnect':return exclusive(()=>change({op:'disconnect',id}));
    case 'replace':return replace();
    case 'insert':return insert();
    case 'bypass':return exclusive(async()=>{
      await change({op:'replace',ids:[...board.ids],type:'bypass'});board.choose();toast('已旁路节点，可用撤销恢复');
    });
    case 'remove':return exclusive(remove);
    case 'copy-node':{
      const n=board.single, p=n.ui_properties.position;
      return exclusive(()=>addNode(short(n.type),{},{at:{x:p.x+125,y:p.y+230}},n.data));
    }
    case 'focus-input':board.choose();$('request').focus();return;
    case 'context':return contextBox();
    case 'clear-context':s.context={};$('modal').close();render();return;
    case 'last-error':return modal('这次试跑未完成','<p>'+esc(s.error)+'</p>');
    case 'try':return preview();
    case 'publish':case 'plan':return exclusive(()=>plan(name==='publish'));
    case 'probe':return exclusive(()=>plan(el.dataset.publish==='yes',job));
    case 'activate':return activate(id);
    case 'history-open':if(s.tab!=='history'){s.offset=0;s.filter='all'}return openHistory(job);
    case 'update-history':s.offset=0;return openHistory();
    case 'prev-page':s.offset=Math.max(0,s.offset-40);return openHistory();
    case 'next-page':s.offset+=40;return openHistory();
    case 'retry':return retry(s.detail);
    case 'branch-copy':return exclusive(()=>historicalCopy(job));
    case 'review':case 'aggregate':return fork(s.detail,name);
    case 'view':return viewImage(job,sha);
    case 'download':return download(job,sha);
    case 'help':case 'guide':return help(name==='guide');
    case 'dismiss':$('modal').close();return;
  }
}
function listeners(){
  hookForms();
  document.addEventListener('click',safe(async e=>{
    const target=e.target.closest('button');
    if(!target || target.disabled || s.busy)return;
    const {tab,act:action,key,color}=target.dataset;
    if(tab){
      if(tab==='history'){s.offset=0;s.filter='all'}
      return go(tab);
    }
    if(color) {
      const g=clone(s.flow.graph);
      g.nodes.find(n=>n.id===key).data.color=color;
      commit(g);
      return;
    }
    if(action)return act(action,target);
  }));
  let drag;
  document.addEventListener('pointerdown',e=>{
    const option=e.target.closest('.palette-item');
    if(!option || e.button!==0)return;
    drag={x:e.clientX,y:e.clientY,option};
  });
  document.addEventListener('pointermove',e=>{
    if(!drag)return;
    if(!drag.copy && Math.hypot(e.clientX-drag.x,e.clientY-drag.y)>6){
      drag.copy=drag.option.cloneNode(true);
      drag.copy.classList.add('drag-copy');
      document.body.append(drag.copy);
    }
    if(drag.copy)Object.assign(drag.copy.style,{left:e.clientX+'px',top:e.clientY+'px'});
  });
  document.addEventListener('pointerup',safe(async e=>{
    const item=drag;drag=null;
    if(!item?.copy) return;
    item.copy.remove();
    if(e.target.closest('#surface')){
      const location={...menu,at:board.toWorld(board.local(e))};
      closeMenu();
      await exclusive(()=>addNode(item.option.dataset.kind,item.option.dataset,location));
    }
  }));
  document.addEventListener('pointercancel',()=>{drag?.copy?.remove();drag=null});
  document.addEventListener('keydown',safe(async e=>{
    if(!s.flow || s.busy || $('modal').open)return;
    const key=e.key.toLowerCase(),cmd=e.ctrlKey || e.metaKey;
    if(key==='escape'){
      e.preventDefault();
      if(menu) {closeMenu();return}
      board.resetDrag();board.setMode('cursor');return act('clear');
    }
    if(board.tool || drag) {
      if(cmd && ['s','enter','z','y'].includes(key))e.preventDefault();
      return;
    }
    if(cmd && key==='s'){e.preventDefault();return act('save')}
    if(cmd && key==='enter' && s.tab==='canvas'){e.preventDefault();return act('try')}
    if(e.target.matches('input,textarea,select,[contenteditable]')){
      if(e.target.id==='find' && key==='enter') $('options').querySelector('button')?.click();
      return;
    }
    if(s.tab!=='canvas')return;
    if(cmd && (key==='z'||key==='y')){
      e.preventDefault();return act(e.shiftKey||key==='y'?'redo':'undo');
    }
    if(e.altKey||cmd)return;
    if(key===' '&&!e.target.closest('button')){e.preventDefault();board.space=true;return}
    if(key==='enter' && e.target.dataset.node){board.choose([e.target.dataset.node],true);return}
    const action={a:'palette',v:'pointer',f:'fit',delete:'remove',backspace:'remove','?':'help'}[key];
    if(action && !e.repeat){e.preventDefault();return act(action)}
  }));
  document.addEventListener('keyup',e=>{if(e.key===' ')board.space=false});
  let reloading=false;
  async function sync(){
    if(document.hidden || reloading || s.busy || s.pending || !s.flow || $('modal').open || board.tool) return;
    reloading=true;
    try{
      await refreshState();
      if(s.tab==='versions')$('versions').innerHTML=views.versions(s);
      if(s.tab==='canvas' && s.run?.id && !board.tool)await refreshOriginal(s.run.id);
      if(s.tab==='history' && s.detail?.id && !s.detail.pending)await refreshOriginal(s.detail.id);
    }catch(error){
      serviceNotice(error.message || '工作区暂不可用，请先核对诊断。');
    }finally{reloading=false}
  }
  window.addEventListener('focus',sync);document.addEventListener('visibilitychange',sync);
  setInterval(sync,7500);
}

async function boot(){
  document.querySelectorAll('[data-icon]').forEach(i=>i.outerHTML=icon(i.dataset.icon,17));
  await refreshState();
  board=new Board(s,{commit,inspect,palette,toast,loadImages,closeMenu,
    link:op=>safe(()=>exclusive(()=>change(op)))()});
  const last=recalled('current');
  const id=s.state.flows.find(f=>f.id===last && !f.archived)?.id || 'sample';
  $('studio').hidden=false;
  await openFlow(id,{silent:true});
  $('splash').hidden=true;
  listeners();
  requestAnimationFrame(()=>board.fit());
}
boot().catch(error=>{
  $('studio').hidden=true;$('splash').hidden=false;
  $('splashText').textContent=error.message || '工作台无法打开。请运行 Diagnose.cmd。';
});

