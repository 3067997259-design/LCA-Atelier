// The report always starts at the frozen author run. No read triggers a rerender.
import {byId as $, esc as e, hex, short} from './icons.js';
import {thumb} from './canvas.js';
import {field} from './views.js';
import * as models from './models.js';
import * as scene from './scene_view.js';
import {actions as patchActions} from './patch.js';

const stages = {main:'主线初审',repair:'返修复核',fallback:'兜底末审',final:'交付前复核'};
const roles = {draft:'起稿',main:'主线精修',repair:'返修',rebuild:'兜底起稿',fallback:'兜底精修',card:'直出',guide:'构图引导',
  draft_paint:'起稿',refine_paint:'主线精修',repair_gate:'返修',fallback_draft:'兜底起稿',fallback_refine:'兜底精修'};
const verdict = {pass:'合格',fail:'不合格',unknown:'无法判断',ok:'计入',abstain:'弃权'};
const localProfiles={balanced:'综合像素统计',light:'明暗统计',color:'色彩统计',scenario:'场景预设的合成判词'};
const ruleNames={mean:'平均分',median:'中位数',floor:'最低分',weighted:'加权'};
function ruleSummary(data,count){
  const tuple=kind=>Array.from({length:count},(_,k)=>data['seat'+(k+1)+kind]??0);
  const weights=data.rule==='weighted'?' · 权重 '+tuple('Weight').join(' / '):'';
  const limits=tuple('Min');
  return `门槛 ${e(String(data.threshold))} · ${e(ruleNames[data.rule]||data.rule)}${e(weights)}${limits.some(Boolean)?' · 各席最低分 '+e(limits.join(' / ')):''} · ${data.tiePolicy==='first'?'平票按匿名首位':'平票不交付'}`;
}
const tag = (x, colour='')=>`<span class="tag ${colour}">${e(x)}</span>`;
const fmt = x=>e(verdict[x]||x||'无记录');
const action = (key,label,index='',primary=false)=>`<button type="button" class="${primary?'accent':'soft'} mini" data-act="proof-${key}" data-index="${index}">${e(label)}</button>`;
const code = (value='')=>`<code title="${e(value)}">${e(String(value).slice(0,12))}</code>`;
const full = (title, value)=>`<details class="raw"><summary>${e(title)}</summary><pre>${e(JSON.stringify(value,null,2))}</pre></details>`;
const keyImage = x=>x && typeof x.sha256==='string' && /^[0-9a-f]{64}$/.test(x.sha256);

function pictures(r){
  const photos=[];
  function add(im,name,step){
    if(!keyImage(im)||photos.some(x=>x.sha256===im.sha256))return;
    photos.push({...im,name,node:step.id,ms:step.ms});
  }
  for(const step of r.trace||[]){
    if(step.status!=='completed')continue;
    const type=short(step.type),out=step.outputs,stage=step.data?.stage;
    const role=roles[stage] || roles[step.id] || (type==='ShotGuided'?'引导起稿':step.id);
    if(type!=='Output' && type!=='Materials' && type!=='References'){
      add(out?.image,role,step);
      if(['Paint','Agent','Pair','Frozen'].includes(type)){
        for(const [j,x] of (out?.batch?.items||[]).entries())add(x,role+' · '+(j+1),step);
      }
      add(step.detail?.repairOriginal,'返修原件',step);
    }
  }
  for(const b of r.reviewBatches||[])for(const c of b.candidates)add(c,stages[b.stage]||b.stage,{id:c.node});
  return photos;
}

function batchView(r,b,i){
  const result=b.decision, via=r.mode==='aggregate'?'复用原票':b.judgeMode==='model'?'模型席':'本机模拟';
  const header=`<div class="proof-line"><b>${e(stages[b.stage]||b.stage)}</b>
    ${tag(b.accepted?'通过':'无合格稿',b.accepted?'green':'')} ${tag(via+' × '+b.seatCount)}
    <small>${e(b.id)} · ${code(b.batchId)}</small></div>`;
  const candidates=b.mapping.map(m=>{
    const image=b.candidates[m.index-1]||b.candidates.find(c=>c.id===m.candidateId);
    const d=result.candidateResults?.find(v=>v.alias===m.alias)||{};
    const summary=`<div class="proof-line"><b>候选 ${e(m.alias)} · ${e(String(d.score??'—'))} 分</b>
      ${tag(d.selected?'入选':fmt(d.verdict),d.selected?'green':'')} ${e(d.reason||'')}</div>`;
    const seats=b.seats.map((s,n)=>{
      const checks=s.checks?.[m.alias], score=s.scores?.[m.alias];
      return `<li><b>第 ${n+1} 席 · ${score==null?fmt(s.status):e(String(score))+' 分'}</b>
        ${checks?`<small>必要项 ${fmt(checks.required)} · 偏好 ${fmt(checks.optional)}</small>`:''}
        <p>${e(s.reasons?.[m.alias]||s.reason||'本席未留评语')}</p></li>`;
    }).join('');
    return `<div class="proof-item"><div>${image?thumb(r.id,image,'放大候选 '+m.alias):'缺少原件'}
      <small>原稿 ${e(String(m.index))} · ${code(image?.sha256)}<br>送审 ${code(m.sentSha)}</small></div>
      <div>${summary}<ul>${seats}</ul></div></div>`;
  }).join('');
  return `<article class="proof-batch" data-proof-node="${e(b.id)}">${header}
    <p>${result.reason?e(result.reason)+' · ':''}${ruleSummary(b.settings,b.seatCount)}
      ${b.judgeMode==='model'?'':' · '+e(localProfiles[b.localProfile]||'本机')}</p>
    ${candidates}
    <div class="proof-line">${action('review','换评委复评',i)}${action('aggregate','只改汇总',i)}
      <small>票据 ${code(b.ticketsHash)} · 规则 ${code(b.policyHash)}</small></div>
    ${full('匿名映射、各席依据与原判词',b)}</article>`;
}

export function report(r){
  if(r.pending)return '';
  const photos=pictures(r),a=r.sceneBinding,snap=a?.snapshot,c=snap?.compiled;
  const batches=r.reviewBatches||[];
  const guarded=r.graph?.nodes?.find(n=>short(n.type)==='Output')?.data?.reviewed;
  const decisions=batches.map((b,i)=>batchView(r,b,i)).join('');
  return `<section class="proof-report">
    ${patchActions(r)}
    ${r.reviewSource?`<p class="small">来源批次 ${e(r.reviewSource.sourceNode)} · ${code(r.reviewSource.batchId)} ·
      ${e(r.reviewSource.sourceSelections.map((id,i)=>'原件 '+(i+1)+' 取自 '+id).join('，'))}</p>`:''}
    ${snap?`<div class="proof-head"><div class="proof-line">
      <b>${e(snap.title)} · r${snap.rev} · ${e(snap.shot)}</b>
      ${tag(scene.variants[snap.variant]||snap.variant)}${tag(guarded?'受审交付':'直出')}
      ${action('latest','按最新场景另开')}</div>
      <small>${e(snap.world)} / ${e(snap.branch)} · 步骤 ${snap.step} · 快照 ${code(snap.digest)}</small>
      <p class="proof-request">${e(c.request)}</p>
      <p>${(c.geometry?.people||[]).map(p=>e(p.name)+' '+(p.nominalCm??'未知')+(p.nominalCm==null?'':' cm')).join('　')}
      ${c.geometry?.rail?`　护栏顶高程 ${c.geometry.rail.topCm==null?'未知':c.geometry.rail.topCm+' cm'}`:''}</p>
      <details><summary>当次约束、选材与适用范围</summary>${scene.sources(c)}
        ${full('锁定的艺术资产与来源',a.assets)}</details>
      ${c.geometry?`<details><summary>当次镜头的标尺</summary>${scene.ruler(c.geometry)}</details>`:''}
      ${a.fromRun?`<button type="button" class="plain" data-act="history-open" data-job="${e(a.fromRun)}">查看分支起点</button>`:''}</div>`:''}
    ${photos.length?`<div class="proof-line"><h3>沿途原稿</h3>
      ${photos.length>1?action('compare','放大并排对照','',true):''}
      <small>依执行顺序 · 相同原件只列一次</small></div>
      <div class="proof-film">${photos.map((x,i)=>`<div>${thumb(r.id,x,'放大 '+x.name)}
        <b>${i+1} · ${e(x.name)} ${x.sha256===r.sha256?' · 交付':''}</b>
        <small>${e(x.node)} · ${x.ms==null?'—':x.ms+' ms'}</small>
        ${code(x.sha256)}</div>`).join('')}</div>`:''}
    ${decisions?`<h3>逐批评审</h3><p>系统判断与作者采用分别记录。复评产生独立记录，不改原单。</p>${decisions}`:''}
    ${r.sha256?`<div class="proof-line">交付原件 ${code(r.sha256)}
      ${tag(r.ready?'本机可领取':'未就绪',r.ready?'green':'')}</div>`:''}
    ${full('查看执行回执与交付去向',{state:r.state,delivery:r.sha256,receipt:r.receipt})}
  </section>`;
}

function compare(ui,r){
  const photos=pictures(r);
  if(photos.length<2)throw Error('当前只有一张原稿。');
  const main=photos.findIndex(x=>x.node==='main'||x.name==='主线精修');
  const left=main>=0&&main<photos.length-1?main:0;
  const options=idx=>photos.map((x,i)=>`<option value="${i}" ${i===idx?'selected':''}>${i+1} · ${e(x.name)}　${e(x.node)}</option>`).join('');
  const box=(id,idx)=>`<div><select aria-label="${id}侧原件" class="proof-choose">${options(idx)}</select>
    <div class="proof-lens" tabindex="0"><img alt="${id}侧原稿"></div><small></small></div>`;
  ui.modal('并排复盘 · 原图',`<div class="proof-line"><label>同步放大
    <input id="proof-scale" type="range" min="100" max="450" value="100" step="25"></label>
    <b id="proof-scale-label">100%</b><small>放大后滚动任一侧，同步查看另一侧</small></div>
    <div class="proof-pair">${box('左',left)}${box('右',photos.length-1)}</div>`,'',null,'proof-wide');
  const panes=[...$('modal').querySelectorAll('.proof-lens')];
  let syncing=false;
  panes.forEach((pane,i)=>{
    const select=pane.previousElementSibling;
    function replace(){
      const x=photos[Number(select.value)],im=document.createElement('img');
      im.alt=x.name; im.dataset.src=`/api/runs/${r.id}/artifacts/${x.sha256}`;
      pane.replaceChildren(im);
      pane.nextElementSibling.textContent=x.width+' × '+x.height+'　'+x.sha256.slice(0,18);
      ui.loadImages(pane);
    }
    replace();select.onchange=replace;
    pane.onscroll=()=>{
      if(syncing)return;
      syncing=true;
      const other=panes[1-i];
      for(const [k,dim,d] of [['scrollTop','scrollHeight','clientHeight'],['scrollLeft','scrollWidth','clientWidth']]){
        other[k]=pane[k]*Math.max(0,other[dim]-other[d])/Math.max(1,pane[dim]-pane[d]);
      }
      requestAnimationFrame(()=>{syncing=false;});
    };
  });
  $('proof-scale').oninput=ev=>{
    const value=ev.target.value+'%';
    $('proof-scale-label').textContent=value;
    panes.forEach(p=>p.style.setProperty('--proof-factor',value));
  };
}

function selection(b,ui,r){
  const local=Object.entries(localProfiles);
  const available=r.sceneBinding?[]:models.enabledModels(ui.s.reg,'text');
  const rows=available.map(m=>`<option value="${e(m.id)}">${e(m.name||m.modelId||m.id)} · ${e(m.id)}</option>`).join('');
  return `<div class="proof-pick">${b.candidates.map((x,i)=>`<label><input type="checkbox" checked name="candidate" value="${e(x.selectionId||x.id)}">
      <img data-src="/api/runs/${r.id}/artifacts/${x.sha256}" alt="原稿 ${i+1}"><span>${i+1} · ${code(x.sha256)}</span></label>`).join('')}</div>
    <label class="field">新评委<select name="profile">
    ${local.map(([k,v])=>`<option value="${k}" ${b.localProfile===k?'selected':''}>本机 · ${v}</option>`).join('')}
    ${available.length?'<option value="external">更换为模型席 · 须确认外发</option>':''}</select></label>
    ${rows?`<div id="proof-models" hidden><p>请从第 1 席按顺序连续选填。评委只看本批候选与准许复用的依据。模型必须支持图像输入。</p>
    ${[1,2,3].map(n=>`<label class="field">模型席 ${n}<select name="seats"><option value="">不使用</option>${rows}</select></label>`).join('')}</div>`:
      `<p>${r.sceneBinding?'私有镜头仅可本机复评。':'当前没有启用的评委模型，可在模型页配置。'}</p>`}`;
}

function revise(ui,r,i,review){
  const b=r.reviewBatches?.[i];
  if(!b)throw Error('请在原记录中明确选择评审批次。');
  const fields=ui.s.specs['atelier.local.VisionAggregate'].fields.filter(f=>f.key!=='requireAllSeats');
  const mode=review?'review':'aggregate';
  const caption=`<p>${e(stages[b.stage]||b.stage)} · ${e(b.id)} · ${code(b.batchId)} · 原单 ${hex(r.id)}</p>`;
  ui.modal(review?'换评委 · 选择原稿':'只改汇总 · 固定原票',
    caption+(review?selection(b,ui,r):`<p>复用 ${b.candidates.length} 张原件和 ${b.seatCount} 席原票。只在本机重算。</p>`)+
    (b.settings.requireAllSeats?'<p>沿用原批次要求，任何一席缺席都不交付。</p>':'')+
    `<p class="small" id="proof-active" aria-live="polite"></p><div class="proof-rules">${fields.map(f=>field(f,b.settings[f.key]??f.default,'recount')).join('')}</div>`,
    '核对预演',async form=>{
      const opts={id:r.id,mode,batchNode:b.id,batchId:b.batchId};
      for(const f of fields){
        if(!form.has(f.key)&&f.kind!=='bool')continue;
        opts[f.key]=f.kind==='int'?Number(form.get(f.key)):f.kind==='bool'?form.has(f.key):form.get(f.key);
      }
      if(review){
        opts.candidateIds=form.getAll('candidate');
        if(!opts.candidateIds.length)throw Error('请保留至少一张原稿。');
        const profile=form.get('profile');
        if(profile==='external'){
          const chosen=form.getAll('seats');
          if(chosen.some((id,k)=>id&&k&&!chosen[k-1]))throw Error('请从第 1 席连续选填，留空会错用席位的准则和权重。');
          opts.models=chosen.filter(Boolean);
          if(!opts.models.length)throw Error('请明确选择一个评委模型。');
        }else opts.profile=profile;
      }
      const p=await ui.request('/api/fork/estimate',opts);
      const proceed=async()=>{
        const child=await ui.request('/api/fork',{...opts,...(p.count?{approval:p.approval,acceptCost:'count'}:{})});
        ui.s.offset=0;ui.s.filter='all';
        await ui.openHistory(child.id);
      };
      const seats=p.actions?.find(a=>a.kind==='judge')?.seats||[];
      const rules=seats.map((seat,k)=>{
        const i=k+1, weight=opts['seat'+i+'Weight'], floor=opts['seat'+i+'Min'];
        return `<p>席位 ${i} · ${e(seat.model)}${opts.rule==='weighted'?' · 权重 '+weight:''} · 独立最低分 ${floor} · ${seat.sendRefs?'可见参考图':'不附参考图'}</p>
          <blockquote>${e(seat.rubric||'本席使用默认评分准则')}</blockquote>`;
      }).join('');
      const operation=review?(p.count?p.count+' 次外发评审':'本机模拟评审 · '+localProfiles[opts.profile]+' × '+p.seatCount):'评审 0 次 · 复用原票 × '+p.seatCount;
      const originals=p.candidates.map((hash,k)=>{
        const i=b.candidates.findIndex(c=>(c.selectionId||c.id)===p.sourceSelections[k]);
        return `原稿 ${i+1} · ${code(hash)}`;
      }).join('　');
      ui.modal(review?'确认复评':'确认重新汇总',caption+
        `<p>原件 ${p.candidates.length} 张 · 绘制 0 次 · ${e(operation)}。不自动启动返修或兜底。</p>
         <p>汇总${ruleSummary(opts,p.seatCount)} · ${opts.rejectAllPolicy==='any'?'一票全拒即拦截':'过半全拒拦截'}${p.count||b.settings.requireAllSeats?' · 缺席不交付':''}</p>
         <p>${originals}</p>`+
        rules+(p.count?models.projection(p):'<p>0 外发。保留原票及原决定。</p>'),
        p.count?'授权本次评审外发':review?'本机复评':'本机重算',proceed,'proof-config');
    },'proof-config');
  const modeField=$('modal').querySelector('select[name=profile]');
  const update=()=>{
    const external=modeField?.value==='external', weighted=$('recount-rule').value==='weighted';
    if($('proof-models'))$('proof-models').hidden=!external;
    const seats=[...$('modal').querySelectorAll('select[name=seats]')];
    const count=!review?b.seatCount:external?seats.filter(s=>s.value).length:
      Math.max(b.minimumSeats||1,modeField.value==='scenario'?3:2);
    const gap=external&&seats.some((s,k)=>s.value&&k&&!seats[k-1].value);
    $('proof-active').textContent=gap?'请从第 1 席开始连续选填。':(review?'本次评审 ':'复用原票 ')+count+' 席 · '+
      (weighted?'权重按有效席位合计归一，总和需大于 0。':'仅在选择「加权」时使用席位权重。');
    for(let i=1;i<=3;i++){
      $('recount-seat'+i+'Weight').disabled=!weighted||i>count||gap;
      $('recount-seat'+i+'Min').disabled=i>count||gap;
    }
  };
  $('modal').querySelectorAll('select[name=profile],select[name=seats],#recount-rule').forEach(el=>el.addEventListener('change',update));
  update();
}

export function proofAction(ui,key,el,r){
  if(!r||r.pending)return;
  if(key==='proof-compare')return compare(ui,r);
  if(key==='proof-latest'){
    const f=r.sceneBinding.snapshot;
    return ui.room.guard(()=>ui.go('scenes',{id:f.id,shot:f.shot,variant:f.variant,
      fromRun:r.id,flow:r.flow,outcome:r.sceneBinding.outcome}));
  }
  if(key==='proof-review'||key==='proof-aggregate')return revise(ui,r,Number(el.dataset.index),key==='proof-review');
}
