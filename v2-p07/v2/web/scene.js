// Atelier · private scene room. The editor owns no model key and issues no public orders.
import {byId as $, esc as e, icon, hex, states, short, stamp} from './icons.js';
import {scButton as button, options, editor} from './scene_fields.js';
import * as view from './scene_view.js';
import {RouteDesk} from './comparison.js';
import * as models from './models.js';

const clone=structuredClone;
const newId=prefix=>prefix+'-'+crypto.randomUUID().slice(0,8);
const numeric=x=>Number.isFinite(x);
const pairs=items=>items.map(x=>[x.id, x.name+' · r'+x.rev]);
const titleOf=(d,id)=>d.shots.find(x=>x.id===id)?.title||id;
const menu=(name, label, items, val, cls='')=>`<label class="sc-control ${cls}"><small>${label}</small>
  <select id="sc-${name}" aria-label="${label}" data-room="${name}">${options(items,val)}</select></label>`;
const iconBtn=(cmd, glyph, label,extra='')=>button(cmd,'',glyph,'ib','',`title="${e(label)}" aria-label="${e(label)}" ${extra}`);
const saveFile=(data,file,type='application/json')=>{
  const url=URL.createObjectURL(new Blob([data],{type}));
  const a=document.createElement('a'); a.href=url; a.download=file;
  document.body.append(a); a.click(); a.remove(); setTimeout(()=>URL.revokeObjectURL(url),30000);
};
const png=(obj,file)=>{
  const bytes=Uint8Array.from(atob(obj.png),c=>c.charCodeAt(0)); saveFile(bytes,file,'image/png');
};
const read=(o,path)=>path.split('.').reduce((p,k)=>p?.[k],o);
const assign=(o,path,v)=>{
  const parts=path.split('.'), key=parts.pop();
  let p=o;
  for(const part of parts){
    if(['constructor','prototype','__proto__'].includes(part))throw Error('无效的场景字段');
    if(p[part]==null)p[part]={};
    p=p[part];
  }
  if(['constructor','prototype','__proto__'].includes(key))throw Error('无效的场景字段');
  if(v===undefined)delete p[key]; else p[key]=v;
};
export const shotFlow=g=>g?.nodes?.some(n=>['ShotBrief','ShotPaint','ShotGuide','ShotFinish','ShotGuided'].includes(short(n.type)));
export class SceneRoom {
  constructor(ui){
    this.ui=ui; this.s=ui.s;
    this.drawings=new Map(); this.io=0; this.ticket=0; this.revision=0;
    this.row=null; this.d=null; this.i=0; this.group='shot'; this.query=''; this.runs=[]; this.entities=[];
    this.undo=[]; this.redo=[]; this.preview=null; this.origin=null;
    this.flow='shot_card'; this.outcome='main'; this.variant='C'; this.image='guide';
    this.panel= $('scenes'); this.list=[]; this.samples=[];
    const {safe}=ui;
    document.addEventListener('click',safe(async ev=>{
      const b=ev.target.closest('button[data-sc]');
      if(!b||b.disabled||this.ui.s.busy||this.pendingAction)return;
      ev.preventDefault();
      this.pendingAction=true;
      try{ await this.act(b.dataset.sc,b.dataset.key,b); }
      finally {this.pendingAction=false;}
    }));
    this.panel.addEventListener('input',safe(ev=>this.change(ev.target)));
    this.panel.addEventListener('change',safe(ev=>this.select(ev.target)));
    this.panel.addEventListener('focusout',()=>{this.groupEdit=null;});
  }
  get shot(){return this.d?.shots[this.i];}
  get invalid(){return this.panel.querySelector('#sc-fields input:invalid');}
  get dirty(){return !!this.row && (!!this.invalid||!this.ui.equal(this.d,this.row.doc));}
  checkFields(){
    const input=this.invalid;
    if(!input)return;
    const parent=input.closest('details');
    if(parent)parent.open=true;
    input.focus();input.reportValidity();
    throw Error('「'+input.getAttribute('aria-label')+'」格式错误。请修正数值后再继续，其他修改已保留在编辑区。');
  }
  get current(){return this.s.tab==='scenes';}
  get old(){return this.row && this.row.current!==this.row.rev;}
  get rev(){return {id:this.row.id,rev:this.row.rev};}
  api(k,args={}){return this.ui.request('/api/scene/'+k,args);}
  note(text){this.ui.toast(text);}
  store(){
    // Remember identifiers only. Do not cache text, images or material in browser storage.
    this.ui.remember('scene-room',this.row?{id:this.row.id,shot:this.shot.id,flow:this.flow}:null);
  }
  shortcut(ev){
    if(!(ev.ctrlKey||ev.metaKey))return;
    const k=ev.key.toLowerCase();
    if(k==='s'||k==='enter'){
      ev.preventDefault(); this.panel.querySelector(k==='s'?'[data-sc="save"]':'[data-sc="run"]')?.click();
    } else if((k==='z'||k==='y')&&!ev.target.matches('input,textarea,select')){
      ev.preventDefault(); this.restore(k==='z'&&!ev.shiftKey);
    }
  }
  async enter(target=null){
    await this.ui.refreshState();
    await this.refreshShelf();
    if(target?.id){
      await this.open(target.id,target.rev,target.shot);
      if(target.flow)this.pickFlow(target.flow);
      this.origin=target.fromRun||null;
      if(target.variant)this.variant=target.variant;
      if(target.outcome)this.outcome=target.outcome;
    }else if(!this.row && !this.atHome){
      const last=this.ui.recalled('scene-room',{})||{};
      if(this.list.some(x=>x.id===last.id)){
        await this.open(last.id,null,last.shot);
        if(last.flow)this.pickFlow(last.flow);
      }
    }
    this.pickFlow(target?.route||this.flow);
    this.render();
  }
  async refreshShelf(){
    const reply=await this.api('list',{q:this.query});
    this.list=reply.scenes;this.samples=reply.samples;
    if(this.current&&$('sc-list'))this.shelf();
  }
  async checkLatest(){
    if(!this.current||!this.row||this.pendingAction)return;
    const row=this.row;
    const reply=await this.api('list');
    const current=reply.scenes.find(x=>x.id===row.id);
    if(this.row===row&&current&&row.current!==current.rev){
      this.row.current=current.rev;
      if(!this.query)this.list=reply.scenes;
      this.shelf(); this.indicate();
    }
  }
  async guard(fn){
    if(!this.dirty)return fn();
    this.ui.modal('场景还有未保存的修改','<p>切换后将丢弃当前场景的本地编辑。取消可返回并保存。</p>','放弃修改并继续',fn);
  }
  pickFlow(id){
    const traits=this.s.state.flows.find(x=>x.id===id&&!x.archived)?.sceneTraits;
    if(!traits?.compatible||(traits.external&&this.s.state.demo))return false;
    this.flow=id;
    if(traits.guide)this.variant='D';
    else if(this.variant==='D')this.variant='C';
    if(!traits.scenario)this.outcome='main';
    this.store();
    return true;
  }
  async open(id,rev,shot){
    const row=await this.api('get',rev?{id,rev}:{id});
    // Explicitly opening a project or revision starts from its own facts.
    // Only the history entry point adds a parent run, after loading the scene.
    this.origin=null;
    await this.adopt(row,shot);
  }
  async adopt(row,shot=null){
    if(!row?.doc?.shots?.length)throw Error('场景里没有可打开的镜头。');
    const previous=this.row?.id;
    this.row=row; this.d=clone(row.doc);
    this.i=Math.max(0,this.d.shots.findIndex(x=>x.id===shot));
    this.atHome=false; this.undo=[]; this.redo=[]; this.preview=null; this.groupEdit=null;
    if(previous!==row.id){this.origin=null;this.group='shot';}
    this.runs=[]; this.entities=[];
    this.revision++; this.ticket++;
    this.store(); this.render();
    await Promise.all([this.refreshShelf(),this.history(),this.palette()]);
  }
  async palette(){
    if(!this.d)return;
    const world=this.d.world;
    const data=await this.api('palette',{world});
    if(this.d?.world===world){this.entities=data.entities;if(!this.panel.contains(document.activeElement))this.fields(true);}
  }
  async history(){
    if(!this.row)return;
    const row=this.row;
    const {runs}=await this.api('runs',this.rev);
    if(row===this.row){this.runs=runs;this.shelf();this.timeline();this.runStatus();}
  }
  async create(sample){
    const row=await this.api('new',{sample});
    this.query=''; this.group='shot';
    await this.adopt(row);
    this.note('已建独立场景 · r1');
  }
  async save(){
    this.checkFields();
    if(!this.row||!this.dirty)return;
    if(this.old)throw Error('当前修订已落后。请复制本稿，或刷新到最新修订。');
    const doc=clone(this.d), frame=this.shot.id, row=this.row;
    let result;
    try{result=await this.api('save',{...this.rev,doc});}
    catch(err){
      if(err.code==='conflict'){
        this.row.current=err.current||this.row.rev+1;this.indicate();
      }
      throw err;
    }
    if(this.row!==row)return;
    this.row=result;
    if(this.ui.equal(doc,this.d)){
      this.d=clone(result.doc); this.i=Math.max(0,this.d.shots.findIndex(x=>x.id===frame));
      this.undo=[]; this.redo=[]; this.groupEdit=null;
    }
    this.runs=[];this.revision++;this.render();
    await Promise.all([this.refreshShelf(),this.palette()]);
    this.note('已保存场景 r'+result.rev+' · 原修订保留');
  }
  capture(){
    return {doc:clone(this.d),i:this.i};
  }
  edit(op,redraw=true,token=null){
    if(!token||this.groupEdit!==token){
      this.undo.push(this.capture()); if(this.undo.length>50)this.undo.shift();
    }
    this.groupEdit=token;this.redo=[];op();this.revision++;
    this.preview=null;this.indicate();
    if(redraw)this.fields(true);
    this.timeline();this.schedule();
  }
  restore(back){
    const source=back?this.undo:this.redo;
    if(!source.length)return;
    (back?this.redo:this.undo).push(this.capture());
    const state=source.pop();
    this.d=state.doc;this.i=state.i;this.groupEdit=null;this.revision++;
    this.render();
  }
  render(){
    if(!this.current)return;
    this.panel.innerHTML=`<aside class="sc-shelf">
      <div class="sc-brand"><b>${icon('scene',18)} 场景</b>${iconBtn('refresh','refresh','刷新列表')}</div>
      ${button('home','新建场景','add','soft sc-new')}
      <input aria-label="查找场景" id="sc-search" type="search" placeholder="查找名称、地点或 ID" value="${e(this.query)}">
      <div id="sc-list"></div>
      ${this.row?button('compare','路线对照','judge','soft sc-new'):''}
      <div class="sc-io">${button('import','导入','upload','plain mini')}${button('export','导出','download','plain mini','',this.row?'':'disabled')}</div>
      </aside><section id="sc-desk"></section>`;
    this.shelf();
    if(!this.row){this.welcome();return;}
    $('sc-desk').innerHTML=`<header id="sc-head">
      <div class="sc-heading">${button('rename',this.d.title,'pen','plain sc-title')}
        <span id="sc-saved"></span></div>
      <div class="sc-line sc-toolbar">
        ${iconBtn('undo','undo','撤销修改')+iconBtn('redo','redo','重做修改')}
        ${button('diff','差异','swap','plain mini')}
        ${button('copy','复制','copy','plain mini')}
        ${button('branch','从此幕分支','branch','plain mini')}
        ${button('save','保存修订','save','soft')}
      </div></header>
      <div id="sc-grid"><section class="sc-stage">
        <div class="sc-stage-top">
          <div class="sc-switch">
            ${button('guide','构图','image')+button('ruler-image','标注','tune')}
          </div>
          <div class="sc-line">
            ${button('sources','选材与依据','stack','plain mini')}
            ${button('sequence','前后幕','pair','plain mini')}
            ${iconBtn('export-guide','download','下载当前示意图')+iconBtn('expand','expand','放大图像')}
          </div>
        </div>
        <div class="sc-paper" id="sc-paper"><div class="sc-empty">${icon('spin',25)} 正在核对投影…</div></div>
        <div id="sc-metrics"></div>
        <div id="sc-issues" role="status"></div>
        <div class="sc-story-head"><b>镜头序列</b>
          ${button('copy-shot','复制此幕','copy','plain mini')+button('add-shot','插入','add','plain mini')}
          ${button('multi','选择试跑','play','plain mini')+button('montage','逐镜导出','download','plain mini')}
        </div>
        <div id="sc-frames"></div>
      </section>
      <aside class="sc-editor"><nav id="sc-groups">${Object.entries(view.groups).map(([k,v])=>button('group',v,'','plain',k)).join('')}</nav>
        <section id="sc-fields"></section></aside></div>
      <div id="sc-route"></div>`;
    this.fields();this.indicate();this.timeline();this.controls();this.schedule(true);
  }
  shelf(){
    if(!$('sc-list'))return;
    $('sc-list').innerHTML=`<div class="sc-eyebrow">本机项目 · ${this.list.length}</div>
      ${this.list.map(x=>`<button class="sc-project ${this.row?.id===x.id?'on':''}" data-sc="open" data-key="${e(x.id)}"
        title="${e(x.title+' · '+x.id+' · '+x.world+'/'+x.branch)}"><b>${e(x.title)}</b>
        <small>${x.count} 幕 · r${x.rev} · ${e(x.branch)}</small></button>`).join('')||
        '<p class="sc-help">尚无匹配的场景</p>'}
      ${this.row?`<div class="sc-eyebrow">本版记录 · ${this.runs.length}${this.runs.length===100?'+':''}</div>
        ${button('all-runs','跨版本查看','history','plain mini')}${view.runList(this.runs.slice(0,8),this.d)}`:''}`;
    this.ui.loadImages($('sc-list'));
  }
  welcome(){
    const prompts={roof:'校准 6 cm 的身高差，切换前倾与景深',library:'第一人称够书，连续到两人递书',other:'同款的第二册，核对物件身份',reverse:'换机位，保持窗与墙的关系',bookmark:'第 100 天，翻回第 13 天的书页',blank:'从一句话开始，逐步添加人物与场地'};
    $('sc-desk').innerHTML=`<div class="sc-welcome"><header><span class="sc-eyebrow">ATELIER　 /　${this.s.state.demo?'离线演示':'场景工作台'}</span>
      <h1>从哪一幕开始？</h1><p>任选一份独立副本。下方示意图由本机生成，无需密钥。</p></header>
      <div class="sc-gallery">${this.samples.map(x=>`<button data-sc="sample" data-key="${e(x.id)}">
        <div class="sc-cover" data-poster="${e(x.id)}">${icon(x.id==='blank'?'add':'scene',35)}</div>
        <b>${e(x.title)}</b><span>${e(prompts[x.id])}</span></button>`).join('')}</div></div>`;
    for(const el of this.panel.querySelectorAll('[data-poster]')){
      const key=el.dataset.poster; if(key==='blank')continue;
      if(!this.drawings.has(key))this.drawings.set(key,this.api('sample',{id:key}));
      this.drawings.get(key).then(img=>{
        if(el.isConnected)el.innerHTML=`<img alt="" src="data:image/png;base64,${img.png}">`;
      }).catch(()=>this.drawings.delete(key));
    }
  }
  fields(keep=false){
    const target=$('sc-fields');
    if(!target||!this.d)return;
    const scroll=keep?target.scrollTop:0;
    const open=keep?[...target.querySelectorAll('details')].map(d=>d.open):[];
    target.innerHTML=editor(this.d,this.i,this.group,this.entities);
    target.querySelectorAll('details').forEach((d,i)=>{if(i<open.length)d.open=open[i];});
    target.scrollTop=scroll;
    this.panel.querySelectorAll('[data-sc="group"]').forEach(b=>b.classList.toggle('on',b.dataset.key===this.group));
  }
  indicate(){
    if(!$('sc-saved')||!this.row)return;
    const changed=this.dirty;
    const title=this.panel.querySelector('.sc-title');
    title.innerHTML=icon('pen',14)+`<span>${e(this.d.title)}</span>`;
    title.title=this.row.id;
    const badge=$('sc-saved');
    badge.innerHTML=`<button type="button" data-sc="revisions" class="plain mini">r${this.row.rev} ${icon('down',12)}</button>
      ${this.old?button('reload','已到 r'+this.row.current+' · 刷新','refresh','plain mini sc-danger'):changed?'<span class="sc-warn">待保存</span>':'<small>已保存</small>'}
      <span class="sc-tag">${this.d.distribution==='reviewed'?'须确认外发':'仅本机'}</span>`;
    for(const [s,ok] of [['save',changed&&!this.old],['undo',this.undo.length],['redo',this.redo.length]]){
      const b=this.panel.querySelector(`[data-sc="${s}"]`);
      if(b)b.disabled=!ok;
    }
    const tab=document.querySelector('[data-tab="scenes"]');
    tab.classList.toggle('sc-unsaved',changed);
  }
  timeline(){
    if(!$('sc-frames'))return;
    $('sc-frames').innerHTML=view.filmstrip(this.d,this.i,this.runs);
    $('sc-frames').querySelector('.on')?.scrollIntoView({block:'nearest',inline:'nearest'});
  }
  controls(){
    if(!$('sc-route'))return;
    const flows=this.s.state.flows.filter(f=>!f.archived&&f.sceneTraits?.compatible&&
      !(this.s.state.demo&&f.sceneTraits.external));
    const ids=['shot_card','shot_relay','shot_audit','shot_guided'];
    const ordered=[...ids.map(id=>flows.find(f=>f.id===id)).filter(Boolean),...flows.filter(x=>!ids.includes(x.id))];
    if(!ordered.length){
      $('sc-route').innerHTML='<span class="sc-alert">没有可以读取镜头的路线。请在画布中新建「工作台 · 直出构图」。</span>';
      return;
    }
    if(!ordered.some(x=>x.id===this.flow))this.pickFlow(ordered[0].id);
    const traits=ordered.find(x=>x.id===this.flow).sceneTraits;
    $('sc-route').innerHTML=`<div id="sc-status"></div><div class="sc-route-menu">
      ${menu('flow','工作流',pairs(ordered),this.flow,'sc-flow')}
      ${iconBtn('canvas','canvas','在画布中编辑所选路线')}
      ${menu('variant','输入变体',view.variants,this.variant)}
      ${menu('outcome','模拟条件',view.outcomes,this.outcome)}
      <div class="sc-line sc-actions">${button('estimate','预演','eye','soft')+button('run','试跑此幕','play','accent')}</div></div>`;
    this.runStatus();
    const condition=$('sc-outcome');
    condition.disabled=!traits.scenario;
    if(condition.disabled){
      condition.options[0].text='不适用';
      condition.title='需要包含本机演练评委的路线';
    }
    for(const el of $('sc-variant').options){
      if((el.value==='D')===traits.guide)continue;
      const alt=el.value==='D'?'shot_guided':'shot_audit';
      const swap=ids.includes(this.flow)&&ordered.some(x=>x.id===alt&&x.sceneTraits.guide===(el.value==='D'));
      el.disabled=!swap;
      if(swap)el.text+=' · 换路线';
    }
  }
  runStatus(){
    if(!$('sc-status'))return;
    const active=this.active;
    const current=this.runs.find(x=>x.shot===this.shot.id);
    const status=active?`${icon('spin',14)} ${e(active.step||'执行中')} · ${hex(active.id)}`
      :this.origin?button('detach','独立试跑设置','branch','soft mini')+' 从原单 '+hex(this.origin)+' 另起试跑'
      :current?button('history','本幕'+(states[current.state]||current.state)+' · 查看记录','history','plain mini',current.id)
      :this.s.state.demo?'离线演示 · 禁止外发':'先预演，可检查各节点输入';
    $('sc-status').innerHTML=status;
    this.panel.querySelector('[data-sc="run"]').disabled=!!active;
  }
  schedule(immediate=false){
    clearTimeout(this.compTimer); const seq=++this.ticket;
    if(!this.row)return;
    this.preview=null;
    if($('sc-paper'))$('sc-paper').classList.add('pending');
    this.compTimer=setTimeout(()=>this.fetchPreview(seq),immediate?0:310);
  }
  async fetchPreview(seq){
    if(seq!==this.ticket||!this.d)return;
    const args={doc:this.d,shot:this.shot.id,variant:this.variant,image:this.image};
    try{
      const c=await this.api('compile',args);
      if(seq!==this.ticket||!$('sc-paper'))return;
      this.preview=c;
      $('sc-paper').innerHTML=`<button data-sc="expand" title="放大查看 · 本机几何示意" aria-label="放大核对图"><img draggable="false"
        src="data:image/png;base64,${c.image.png}" alt="${e(this.shot.title)} · 合成构图"></button>
        <span class="sc-caption">本机示意 · ${c.geometry.mode==='ortho'?'正视':'透视'} · ${e(this.variant)} 组</span>`;
      $('sc-metrics').innerHTML=view.metrics(c);
      const others=(c.otherTimeline||[]).map(issue=>{
        const i=this.d.shots.findIndex(x=>x.id===issue.shot);
        if(i<0)return '';
        const label=(this.d.shots[i].locked?'已锁定 · ':'')+titleOf(this.d,issue.shot);
        return `<p class="sc-alert">${icon('warn',14)}<span>「${e(label)}」的前序时点冲突。
          ${e(issue.message)}请撤销或修改引用。${button('fix-time','去核对','next','plain mini',i)}</span></p>`;
      });
      $('sc-issues').innerHTML=others.join('')+view.issues(c);
    }catch(err){
      if(seq!==this.ticket||!$('sc-paper'))return;
      $('sc-paper').innerHTML=`<div class="sc-empty">${icon('warn',24)}<b>请检查当前编辑</b><p>${e(err.message)}</p></div>`;
      $('sc-metrics').replaceChildren(); $('sc-issues').replaceChildren();
    }finally{
      if(seq===this.ticket && $('sc-paper')){
        $('sc-paper').classList.remove('pending');
        for(const [cmd,k] of [['ruler-image','ruler'],['guide','guide']]){
          this.panel.querySelector('[data-sc="'+cmd+'"]').classList.toggle('on',this.image===k);
        }
      }
    }
  }
  async compiled(){
    if(!this.preview){
      clearTimeout(this.compTimer);
      await this.fetchPreview(++this.ticket);
    }
    if(!this.preview)throw Error('本幕还不能编译，请核对表单提示。');
    return this.preview;
  }
  async change(t){
    if(t.id==='sc-search'){
      this.query=t.value.trim().slice(0,96);
      clearTimeout(this.searchTimer); this.searchTimer=setTimeout(this.ui.safe(()=>this.refreshShelf()),240);return;
    }
    if(!t.dataset.path||t.type==='checkbox'||t.tagName==='SELECT')return;
    const {fmt,path}=t.dataset;
    let val=t.value;
    if(fmt==='lines')val=val.split('\n').map(x=>x.trim()).filter(Boolean);
    if(fmt==='num'||fmt==='int'){
      if(t.validity.badInput||t.validity.stepMismatch){
        t.setCustomValidity(fmt==='int'?'请填写完整整数。':'请填写有效的数字。');
        this.indicate();t.reportValidity();return;
      }
      t.setCustomValidity('');
      val=val===''?undefined:Number(val);
      if(val!==undefined&&!numeric(val))throw Error('请填写有效数字。');
    }
    if(fmt==='fact'&&/^-?(?:0|[1-9]\d*)(?:\.\d+)?$/.test(val))val=Number(val);
    this.edit(()=>assign(this.d,path,val),false,path);
  }
  async select(t){
    if(this.invalid&&(t.dataset.path||t.dataset.nodePermission!=null)){
      // A native control has already changed by the time its change event fires.
      // Restore its displayed selection without discarding the invalid draft.
      if(t.dataset.nodePermission!=null){
        t.checked=this.shot.facts[Number(t.dataset.nodePermission)].nodes?.includes(t.value)??false;
      }else if(t.type==='checkbox')t.checked=!!read(this.d,t.dataset.path);
      else if(t.tagName==='SELECT'){
        const old=read(this.d,t.dataset.path);
        t.value=(t.dataset.fmt==='slot'?old?.entity:old)??'';
      }
      this.checkFields();return;
    }
    if(t.dataset.room){
      const name=t.dataset.room;
      if(name==='flow'){
        this.pickFlow(t.value);
      }else{
        this[name]=t.value;
        if(name==='variant'){
          const guided=this.s.state.flows.find(f=>f.id===this.flow)?.sceneTraits?.guide;
          if((this.variant==='D')!==guided)this.pickFlow(this.variant==='D'?'shot_guided':'shot_audit');
        }
      }
      this.controls();this.schedule(true);this.store();return;
    }
    if(t.dataset.nodePermission!=null){
      const index=Number(t.dataset.nodePermission);
      this.edit(()=>{
        const fact=this.shot.facts[index], receivers=new Set(fact.nodes||[]);
        if(t.checked)receivers.add(t.value);else receivers.delete(t.value);
        fact.nodes=Array.from(receivers);
      });return;
    }
    const {path,fmt}=t.dataset;
    if(!path)return;
    if(t.tagName!=='SELECT'&&t.type!=='checkbox'){
      if(path==='world')await this.palette();
      return;
    }
    if(path==='unit'){
      try{
        const serial=this.revision;
        const doc=await this.api('convert',{doc:this.d,unit:t.value});
        if(serial!==this.revision)throw Error('换算期间又有编辑，请重选单位。');
        this.edit(()=>{this.d=doc;}); this.note('已按比例换算尺寸 · '+doc.unit);
      }catch(err){t.value=this.d.unit;throw err;}
      return;
    }
    let val=fmt==='check'?t.checked:fmt==='nullable'&&t.value===''?null:t.value;
    if(fmt==='slot'){
      const match=this.entities.find(x=>x.id===val);
      val=match?{entity:match.id,rev:match.rev}:undefined;
    }
    this.edit(()=>{
      assign(this.d,path,val);
      if(path.endsWith('.observer')&&val){
        this.shot.view='first_person';
        const actor=this.shot.cast.find(x=>x.id===val);
        if(actor)actor.visible=false;
        else this.shot.cast.push({id:val,visible:false});
      }
      if(path.endsWith('.view')&&val==='third_person')this.shot.observer=null;
      if(path.endsWith('.use')){
        const f=read(this.d,path.slice(0,-4));
        if(val==='nodes')f.nodes=['draw'];else delete f.nodes;
      }
      if(path.endsWith('.holder')){
        const item=read(this.d,path.slice(0,-7));
        if(val)item.location='hand';else if(item.location==='hand')delete item.location;
      }
      if(path.endsWith('.overrides.railBase')&&!val)assign(this.d,path,undefined);
    });
  }
  async inspectRoute(run=false){
    if(this.active)throw Error('已有试跑进行中，点开记录核对进度。');
    if(this.dirty)throw Error('请先保存修订或复制为新场景，再运行冻结的这一幕。');
    if(this.s.flow.id===this.flow&&this.ui.dirty())await this.ui.save(false);
    const metadata=this.s.state.flows.find(f=>f.id===this.flow);
    if(!metadata)throw Error('请更新列表并重选工作流。');
    const spec={...this.rev,shot:this.shot.id,variant:this.variant,outcome:this.outcome};
    if(this.origin)spec.fromRun=this.origin;
    const body={flow:metadata.id,rev:metadata.rev,scene:spec};
    const serial=this.revision;
    const impact=await this.ui.request('/api/estimate',body);
    if(impact.scenePlan?.attachment){
      const {image}=await this.api('compile',{doc:this.d,shot:spec.shot,variant:spec.variant,image:'guide'});
      if(image.sha256!==impact.scenePlan.attachment.sha256)throw Error('引导图已变化。请刷新场景，重新预演。');
      impact.scenePlan.guidePreview=image;
    }
    if(this.revision!==serial||this.dirty||this.flow!==body.flow||this.variant!==spec.variant||(spec.fromRun||null)!==this.origin||
       this.outcome!==spec.outcome||!this.current)throw Error('镜头或路线已变化，请重新预演。');
    if(run&&!impact.count)return this.run(body);
    const detail=view.projection(impact,metadata)+(impact.count?models.projection(impact):'');
    this.ui.modal(impact.count?'外发前请核对材料、目标与预算':'镜头预演 · 不调用模型',detail,
      impact.count?'本人确认并外发':'按此修订试跑',async()=>{
        if(this.revision!==serial||this.dirty)throw Error('镜头已变化，请重新预演。');
        const permit=impact.count?{approval:impact.approval,acceptCost:'count',...models.outputGrant()}:{};
        return this.run({...body,...permit});
      },'sc-wide outbound');
  }
  async run(body){
    if(this.active)throw Error('正在执行前一幕，请勿重复提交。');
    const job=await this.ui.request('/api/preview',body);
    this.active=job;this.runStatus();
    this.ui.safe(()=>this.watch(job))();
  }
  async watch(job){
    try{
      while(job.pending){
        await new Promise(resolve=>setTimeout(resolve,490));
        job=await this.ui.request(job.status_url);
        this.active=job;this.runStatus();
      }
      if(this.row)await this.history();
      this.ui.toast(job.ready?'已完成 · 可打开作品与记录核对':'已记录 · '+(job.error||states[job.state]),!job.ready);
      const snap=job.sceneBinding?.snapshot;
      if(this.current&&snap&&this.row?.id===snap.id&&this.row.rev===snap.rev&&this.shot?.id===snap.shot&&!this.dirty){
        this.ui.s.offset=0; this.ui.s.filter='all'; await this.ui.openHistory(job.id);
      }
    }catch(error){
      throw Error('请到作品与记录核对原单 '+job.id+'，请勿重复提交。'+error.message);
    }finally{this.active=null;this.runStatus();}
  }
  modal(title,html,action='',done=null,kind='sc-wide'){
    this.ui.modal(title,html,action,done,kind);
  }
  editId(path){
    const target=read(this.d,path), old=target.id;
    const isShot=path.startsWith('shots.');
    this.modal('编辑稳定 ID',`<label class="sc-field">新 ID<input autofocus name="id" required value="${e(old)}"></label>
      <p>同步调整同项目内引用。已有历史和其他分支保留原 ID。</p>`,'修改',form=>{
      const id=form.get('id').trim();
      const ids=(isShot?this.d.shots:[...this.d.people,...this.d.objects,this.d.place]);
      if(!id||ids.some(x=>x!==target&&x.id===id))throw Error('请填写未占用的 ID。');
      if(id===old)return;
      this.edit(()=>{
        target.id=id;
        if(!isShot){
          delete target.slot;
          for(const o of this.d.objects)if(o.owner===old)o.owner=id;
        }
        for(const s of this.d.shots){
          if(isShot){if(s.previous===old)s.previous=id;continue;}
          if(s.observer===old)s.observer=id;
          if(s.mustShow)s.mustShow=s.mustShow.map(x=>x===old?id:x);
          for(const item of [...s.cast,...s.props]){
            if(item.id===old)item.id=id;
            if(item.holder===old)item.holder=id;
            if(item.location===old)item.location=id;
          }
          for(const fact of s.facts||[]){
            if(fact.subject===old)fact.subject=id;
            if(['held_by','owner','location'].includes(fact.property)&&fact.value===old)fact.value=id;
          }
        }
        if(isShot)this.origin=null;
      });
    },'');
  }
  addEntity(person){
    const name=person?'人物':'物件';
    this.modal('添加'+name,`<label class="sc-field">名称<input name="name" required autofocus maxlength="96"></label>
      <label class="sc-field">稳定 ID<input name="id" required value="${newId(person?'actor':'obj')}"></label>
      ${person?`<label class="sc-field">标称身高（${e(this.d.unit)}）<input name="height" type="number" step="any" placeholder="可暂不指定"></label>`:
          `<label class="sc-field">类别<select name="kind">${options({book:'书',bookmark:'书签',prop:'道具',rail:'护栏',anchor:'参照物'})}</select></label>`}
      <label class="sc-check"><input name="appear" type="checkbox" checked>加入当前镜头</label>`,'添加',form=>{
      const id=form.get('id').trim(),name=form.get('name').trim();
      if(!id||!name||[...this.d.people,...this.d.objects,this.d.place].some(p=>p.id===id))throw Error('请填写名称和未占用的稳定 ID。');
      const entry={id,name,status:'confirmed',source:'作者录入',revision:1};
      this.edit(()=>{
        if(person){
          if(form.get('height'))entry.height=Number(form.get('height'));
          this.d.people.push({...entry,measurement:'自然直立，不含鞋底'});
        }else this.d.objects.push({...entry,kind:form.get('kind'),version:1});
        if(form.has('appear'))this.addToFrame(id,person);
      });
      $('sc-fields').scrollTop=$('sc-fields').scrollHeight;
    },'');
  }
  addToFrame(id,person){
    if(person){
      const n=this.shot.cast.length;
      const u={cm:1,mm:10,m:.01}[this.d.unit];
      this.shot.cast.push({id,visible:true,pose:'stand',x:(n===0?-35:35*n)*u,depth:0,shoe:0,support:0,lean:0});
    }else this.shot.props.push({id,visible:true,holder:null,identity:'unknown'});
  }
  editEntity(cmd,index){
    const person=cmd.endsWith('person'), list=this.d[person?'people':'objects'];
    const p=list[index], key=person?'cast':'props', part=this.shot[key].findIndex(x=>x.id===p.id);
    const drop=s=>{
      s[key]=s[key].filter(x=>x.id!==p.id);
      if(s.observer===p.id){s.observer=null;s.view='third_person';}
      if(s.mustShow)s.mustShow=s.mustShow.filter(id=>id!==p.id);
      for(const obj of s.props){
        if(obj.holder===p.id){obj.holder=null;if(obj.location==='hand')delete obj.location;}
        if(obj.location===p.id)delete obj.location;
      }
    };
    if(cmd.startsWith('toggle-')){
      this.edit(()=>part<0?this.addToFrame(p.id,person):drop(this.shot));return;
    }
    this.modal('移除整份档案',`<p>将从本项目所有镜头移除「${e(p.name)}」及其持有关系。单独记录的事实仍需核对，保存前可撤销。</p>`,
      '确认移除',()=>this.edit(()=>{list.splice(index,1); this.d.shots.forEach(drop);}), '');
  }
  frame(index){
    this.i=index;this.origin=null;this.groupEdit=null;
    this.revision++;this.store();this.timeline();this.fields();this.schedule(true);this.runStatus();
  }
  addShot(copy){
    const old=this.shot;
    const rest=this.d.shots.slice(this.i+1);
    const keepSteps=rest.some(x=>x.locked);
    const s=copy?clone(old):{title:'新镜头',request:'',cast:[],props:[],view:'third_person',
      camera:clone(old.camera||{}),day:old.day||1};
    const step=keepSteps&&rest[0].step<=old.step?old.step:Math.min(2147483647,old.step+1);
    Object.assign(s,{id:newId('shot'),step,previous:old.id,locked:false});
    if(copy)s.title=(old.title||'镜头').slice(0,82)+' · 副本';
    this.edit(()=>{
      this.d.shots.splice(this.i+1,0,s);
      if(!keepSteps)for(const next of rest)next.step=Math.min(2147483647,next.step+1);
    });
    this.group='shot'; this.frame(this.i+1);
    if(keepSteps)this.note('后面有锁定镜头，保留原步骤。新镜头可与相邻镜头共用事件步骤。');
  }
  async diff(){
    const body={...this.rev,doc:this.d};
    if(!this.dirty&&this.row.rev>1){
      body.rev--; // preceding revision → current editor
    }
    const result=await this.api('diff',body);
    this.modal('对比 r'+body.rev+' 与'+(this.dirty?'编辑中内容':' r'+this.row.rev),view.changes(result,this.d));
  }
  copy(branch){
    const fromShot=this.shot.id;
    const seed=branch?newId('take'):this.d.branch;
    this.modal(branch?'从「'+this.shot.title+'」创建分支':'复制场景',
      `<label class="sc-field">副本名称<input name="title" autofocus required maxlength="96" value="${e(this.d.title.slice(0,76)+(branch?' · 新分支':' · 副本'))}"></label>
       <label class="sc-field">分支 ID<input name="branch" required value="${e(seed)}"></label>
       <p>${branch?'将本幕改动的服装和封面延续到同一人的同一服装或同一册的后续镜头。手动锁定与已改动的内容将保留。':'保留当前编辑，独立复制一份。不会覆盖原场景或启动绘图。'}</p>`,
      branch?'查看影响':'创建副本', async form=>{
        const title=form.get('title').trim(), code=form.get('branch').trim();
        if(!title||!code)throw Error('请填写名称与分支 ID。');
        const spec={...this.rev,title,branch:code,doc:this.d};
        if(!branch){
          await this.adopt(await this.api('copy',spec),fromShot);
          return;
        }
        if(code===this.d.branch)throw Error('请设置一个不同的分支 ID。');
        const result=await this.api('propagate',{...this.rev,fromShot,branch:code,doc:this.d});
        this.modal('核对沿用与冲突',
          view.changes(result,this.d)+`<p>继续复用的镜头保留在原分支，可通过来源查看。不会自动重画。</p>
          <label class="sc-check"><input type="checkbox" name="extend" checked>对未锁定的兼容镜头应用以上延续</label>`,
          '建立分支',async f=>{
            const doc=f.has('extend')?result.doc:this.d;
            const child=await this.api('copy',{...spec,fromShot,doc});
            await this.adopt(child,fromShot);this.origin=null;
            this.note('分支已建立，可用「选择试跑」指定镜头。');
          });
      },'');
  }
  async importFile(){
    this.modal('导入本地场景',`<p>支持 atelier.scene/1 与约定的 W1 草案。只创建新项目，移除本机选材绑定，不执行素材或启动绘图。</p>
      <label class="sc-field">场景 JSON 文件<input name="file" type="file" accept=".json,application/json" required></label>`,
      '仅导入本机',async form=>{
        const f=form.get('file');
        if(!f||!f.size||f.size>512*1024)throw Error('请选择不超过 512 KiB 的场景 JSON。');
        const text=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(await f.arrayBuffer());
        const row=await this.api('import-text',{text});
        this.query='';await this.adopt(row); this.note('已在新项目中打开 · 仅本机');
      },'');
  }
  async exportProject(){
    if(this.dirty)throw Error('先保存修订，导出将按保存内容过滤受限字段。');
    const doc=await this.api('export',this.rev);
    let text=JSON.stringify(doc,null,2)+'\n';
    if(new Blob([text]).size>524288)text=JSON.stringify(doc);
    if(new Blob([text]).size>524288)throw Error('场景超出 512 KiB，未导出。');
    saveFile(text,this.row.id+'-r'+this.row.rev+'.json');
    this.note('已导出可移植场景 · 已过滤本机受限材料');
  }
  async act(cmd,key,el){
    if(!['undo','redo','open','home','reload','import','refresh'].includes(cmd))this.checkFields();
    if(cmd==='refresh'){await this.checkLatest();await this.refreshShelf();if(this.row)await this.history();this.note('已刷新，未覆盖本地编辑');return;}
    if(cmd==='home')return this.guard(()=>{
      this.row=null;this.d=null;this.atHome=true;this.ticket++;this.store();this.render();
      document.querySelector('[data-tab="scenes"]').classList.remove('sc-unsaved');
    });
    if(cmd==='sample')return this.create(key);
    if(cmd==='open'||cmd==='reload')return this.guard(()=>this.open(key||this.row.id,null,key?null:this.shot.id));
    if(cmd==='import')return this.guard(()=>this.importFile());
    if(cmd==='compare'&&this.row)return new RouteDesk(this,saveFile).menu();
    if(cmd==='export')return this.exportProject();
    if(cmd==='history'){
      $('modal').close(); this.s.offset=0; this.s.filter='all';
      return this.ui.openHistory(key);
    }
    if(!this.row)return;
    if(cmd==='detach'&&this.origin){
      return this.modal('从当前镜头独立试跑',
        `<p>当前关联原单 <code>${hex(this.origin)}</code>。如果这一幕换了观察者、人物或可见范围，画室会阻止沿用旧记录。</p>
        <p>解除关联后仅按当前镜头重新取材，原记录和本地编辑都保留。此操作不会发起绘制，保存后可先预演。</p>`,
        '解除原单关联',()=>{this.origin=null;this.runStatus();this.note('已解除关联 · 从当前镜头独立试跑');},'');
    }
    if(cmd==='all-runs'){
      const {runs}=await this.api('runs',{id:this.row.id,limit:500});
      return this.modal('本项目最近记录 · 含其他修订',runs.length?view.runList(runs,this.d):'<p>这个项目还没有运行记录。</p>');
    }
    if(cmd==='save')return this.save();
    if(cmd==='copy'||cmd==='branch')return this.copy(cmd==='branch');
    if(cmd==='undo'||cmd==='redo')return this.restore(cmd==='undo');
    if(cmd==='diff')return this.diff();
    if(cmd==='revisions'){
      const latest=await this.api('get',{id:this.row.id});
      return this.modal('修订记录',`<div class="sc-sheet"><p>${e(this.row.id)} · ${e(this.d.world)} / ${e(this.d.branch)}</p>
        ${this.row.parent?button('parent','打开分支来源 r'+this.row.parent.rev,'branch','soft'):''}
        ${latest.history.map(h=>`<button type="button" class="sc-project" data-sc="revision" data-key="${h.rev}">
          <b>r${h.rev} · ${e(h.title)}</b><small>${e(stamp(h.updated))} · ${hex(h.digest)}</small></button>`).join('')}</div>`,'',null,'');
    }
    if(cmd==='revision'||cmd==='parent'){
      const id=cmd==='parent'?this.row.parent.id:this.row.id, rev=cmd==='parent'?this.row.parent.rev:Number(key);
      $('modal').close();return this.guard(()=>this.open(id,rev,this.shot.id));
    }
    if(cmd==='rename'){
      return this.modal('重命名场景',`<label class="sc-field">项目名称<input name="name" autofocus required maxlength="96" value="${e(this.d.title)}"></label>`,
        '应用',form=>this.edit(()=>{this.d.title=form.get('name').trim();}),'');
    }
    if(cmd==='group'){this.group=key;this.fields();return;}
    if(cmd==='guide'||cmd==='ruler-image'){this.image=cmd==='guide'?'guide':'ruler';this.schedule(true);return;}
    if(cmd==='ruler')return this.modal('尺度与投影',view.ruler((await this.compiled()).geometry));
    if(cmd==='sources')return this.modal('取值、版本与节点可见范围',view.sources(await this.compiled()));
    if(cmd==='sequence'){
      const serial=this.revision;
      const validation=await this.api('validate',{doc:this.d});
      if(serial!==this.revision)throw Error('镜头已变化，请重新打开前后幕。');
      const ref=validation.issues.find(x=>[this.shot.id,this.shot.previous].includes(x.shot)
          && ['future_history','future_reference'].includes(x.code));
      if(ref)throw Error('未引用前序，请先修正时序。'+ref.message);
      return this.modal('镜头对照',view.sequence(this.d,this.i,this.dirty?[]:this.runs));
    }
    if(cmd==='expand'||cmd==='export-guide'){
      const c=await this.compiled();
      if(cmd==='expand')return this.modal('本机示意 · '+this.shot.title,`<img class="sc-proof" alt="核对图" src="data:image/png;base64,${c.image.png}">
        <p>${c.image.width} × ${c.image.height} · ${hex(c.image.sha256)} · ${this.dirty?'含未保存编辑':'r'+this.row.rev}</p>`,'',null,'sc-zoom');
      return png(c.image,`${this.row.id}-${this.dirty?'draft':'r'+this.row.rev}-${this.shot.id}-${this.image}.png`);
    }
    if(cmd==='shot'){this.frame(Number(key));return;}
    if(cmd==='fix-time'){this.group='shot';this.frame(Number(key));return;}
    if(cmd==='add-shot'||cmd==='copy-shot')return this.addShot(cmd==='copy-shot');
    if(cmd==='remove-shot'){
      const next=this.d.shots.find(s=>s.locked&&s.previous===this.shot.id);
      if(next)throw Error('「'+(next.title||next.id)+'」已锁定，不能删除它引用的前序。请先解锁并调整前序。');
      return this.modal('删除此幕','<p>将移除当前镜头，并清空后续对它的前序引用。原修订和图片保持不变。</p>',
      '确认删除',()=>{
        this.edit(()=>{
          const [removed]=this.d.shots.splice(this.i,1);
          this.d.shots.forEach(s=>{if(s.previous===removed.id)s.previous=null;});
          this.i=Math.min(this.i,this.d.shots.length-1);this.origin=null;
        });this.store();
      },'');
    }
    if(cmd==='move-left'||cmd==='move-right'){
      const j=this.i+(cmd==='move-left'?-1:1);
      const [first,second]=this.d.shots.slice(Math.min(this.i,j),Math.max(this.i,j)+1);
      if(second.locked&&second.previous===first.id){
        throw Error('「'+(second.title||second.id)+'」已锁定，不能移到所引用的前序之前。请先解锁或调整其他镜头。');
      }
      this.edit(()=>{
        const frames=this.d.shots;
        [frames[this.i],frames[j]]=[frames[j],frames[this.i]];
        this.i=j;
      });
      this.store();this.note('已调整顺序 · 事件步骤与时间未改，请核对前序引用。');return;
    }
    if(cmd==='entity-id'||cmd==='shot-id')return this.editId(key||'shots.'+this.i);
    if(cmd==='add-person'||cmd==='add-object')return this.addEntity(cmd==='add-person');
    if(/^(toggle|delete)-(person|object)$/.test(cmd))return this.editEntity(cmd,Number(key));
    if(cmd==='clear-overrides')return this.edit(()=>{this.shot.overrides={};});
    if(cmd==='add-fact'){
      this.edit(()=>{(this.shot.facts??=[]).push({id:newId('fact'),subject:this.d.place.id,property:'属性',status:'unknown',use:'local_only'});});
      return;
    }
    if(cmd==='delete-fact')return this.edit(()=>this.shot.facts.splice(Number(key),1));
    if(cmd==='empty-fact'||cmd==='unset-fact')return this.edit(()=>{
      if(cmd==='empty-fact')this.shot.facts[Number(key)].value=null;else delete this.shot.facts[Number(key)].value;
    });
    if(cmd==='scope'){
      if(this.d.w1)throw Error('W1 内容仅限本地。');
      if(this.d.distribution==='reviewed')return this.edit(()=>{this.d.distribution='local_only';});
      if(this.s.state.demo)throw Error('演示工作区禁用一切外发。');
      const c=await this.compiled();
      return this.modal('核对绘制简报的使用范围',
        `<p>这一设置作用于整个场景修订，运行时仍会检查各幕的资料范围、显示模型与预算，并再次要求确认。固定的本机素材不可随场景发送。</p>
         <p>当前幕将使用以下内容。选择 D 组时还会使用无字构图。</p><pre>${e(c.draw)}</pre>
         <label class="sc-check"><input required type="checkbox">我已核对本项目可用于模型绘制的文字和构图</label>`,
        '标记已核对',()=>this.edit(()=>{this.d.distribution='reviewed';}));
    }
    if(cmd==='canvas'){
      if(this.ui.dirty())await this.ui.save(false);
      await this.ui.openFlow(this.flow,{silent:true});return;
    }
    if(cmd==='estimate'||cmd==='run')return this.inspectRoute(cmd==='run');
    if(cmd==='strip-open')return this.continueStrip(await this.api('strip/show',{id:key}));
    if(cmd==='multi'||cmd==='montage')return this.sequenceActions(cmd);
  }
  stripView(plan){
    const labels={...states,not_started:'未执行',ready:'等待启动',completed:'全部完成'};
    return `<div class="sc-sheet"><h3>${e(plan.flow)} r${plan.flowRev} · 场景 r${plan.revision} · ${e(labels[plan.state]||'')}</h3>
      ${plan.items.map(x=>`<div class="sc-queue"><b>${e(x.shotTitle||x.shot)} · ${e(x.shot)}</b>
        <span>${e(labels[x.state]||x.state)} ${x.error?e(x.error):''}</span>
        ${x.run?button('history',hex(x.run),'history','plain mini',x.run):''}</div>`).join('')}
      <p>逐幕在本机运行。关闭窗口将保留已受理的镜头和剩余清单。遇到拒绝、失败或待核对时停止，不重新投递。</p>
      <code>${e(plan.id)}</code></div>`;
  }
  async continueStrip(row,start=false){
    if(this.activeStrip && this.activeStrip!==row.id)throw Error('另有一组任务正在执行。');
    const token=++this.io;
    this.activeStrip=row.id;
    const render=()=>{
      this.modal('连续试跑 · '+(row.state==='completed'?'已完成':row.state==='ready'?'等待启动':'进度'),
        this.stripView(row)+`<div id="sc-strip" data-id="${e(row.id)}"></div>`,
        row.state==='ready'&&!start?'继续未执行镜头':'',()=>this.continueStrip(row,true));
    };
    const watching=()=>token===this.io&&$('modal').open&&$('sc-strip')?.dataset.id===row.id;
    try{
      render();
      while(watching()){
        if(row.state==='ready'&&start){
          row=await this.api('strip/next',{id:row.id,index:row.next,rev:row.rev});
        }else if(['queued','running'].includes(row.state)){
          await new Promise(r=>setTimeout(r,540));
          row=await this.api('strip/show',{id:row.id});
        }else break;
        if(watching())render();
      }
    }finally{
      if(token===this.io)this.activeStrip=null;
      await this.history();
    }
  }
  async sequenceActions(cmd){
    if(this.dirty)throw Error('请先保存或复制本次修改。');
    if(cmd==='montage'){
      return this.modal('离线逐镜对照',
        '<p>保存一个可断网打开的 HTML。每幕含示意图、视角、持有人、时点与前后差异。文件内另附可在新库导入的本地项目，已移除受限事实和资产引用。</p>',
        '导出 HTML',async()=>{
          const report=await this.api('montage',this.rev);
          saveFile(report.html,this.row.id+'-r'+this.row.rev+'.html','text/html;charset=utf-8');
        },'');
    }
    const {strips}=await this.api('strip/list',{id:this.row.id});
    const selected=this.shot.id;
    const title=this.s.state.flows.find(f=>f.id===this.flow);
    const picks=this.d.shots.map((s,i)=>`<label class="sc-check"><input type="checkbox" name="shots" value="${e(s.id)}" ${s.id===selected?'checked':''}>
      ${i+1}　${e(s.title)} · ${e(s.id)}${s.locked?' · 手动锁定':''}</label>`).join('');
    this.modal('选择要试跑的镜头',`<div class="sc-sheet"><p>当前路线　${e(title.name)} r${title.rev} · ${e(view.variants[this.variant])}</p>
      ${picks}
      ${strips.length?'<h3>先前清单</h3>'+strips.slice(0,10).map(x=>button('strip-open',
        'r'+x.revision+' · '+x.items.filter(s=>s.state==='delivered').length+'/'+x.items.length+' 幕 · '+stamp(x.created),'history','plain',x.id)).join(''):''}
      </div>`,'预演所选镜头',async form=>{
        const args={...this.rev,flow:this.flow,flowRev:title.rev,variant:this.variant,outcome:this.outcome,shots:form.getAll('shots')};
        const plan=await this.api('strip/plan',args);
        this.modal('确认连续试跑',`<p>仅本机 · 0 外发。只启动下面 ${plan.items.length} 幕，其他记录不变。</p>
          ${plan.items.map(x=>`<p>${e(titleOf(this.d,x.shot))}　<code>${hex(x.seal)}</code></p>`).join('')}
          <p>途中关闭进度页，可通过「选择试跑 → 先前清单」继续未执行镜头。</p>`,
          '仅运行所选镜头',async()=>{
            const row=await this.api('strip/create',{plan:args,approval:plan.approval});
            this.ui.safe(()=>this.continueStrip(row,true))();
          },'');
      },'');
  }
}
