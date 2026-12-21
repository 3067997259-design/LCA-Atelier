import {esc as e, icon, hex, states as runStates, stamp} from './icons.js';
import {scButton as button, options, states} from './scene_fields.js';

export const outcomes={main:'初审通过', repair:'返修通过', fallback:'兜底通过',reject:'全部拒绝',unknown:'关键项未知',optional:'偏好未知'};
export const variants={A:'A · 仅题面', B:'B · 加数值', C:'C · 加布局', D:'D · 引导图'};
export const groups={shot:'镜头',people:'人物',place:'地点',props:'物件',facts:'依据'};
const roles={director:'导演',draw:'绘制',judge:'评审'};
const roleNames=names=>(names||[]).map(x=>roles[x]||x).join(' / ')||'本机';
const fmt=(n,precision=1)=>Number.isFinite(n)?String(Number(n.toFixed(precision))):'—';
const json=x=>typeof x==='string'?x:JSON.stringify(x);
const value=x=>x===undefined?'未指定':x===null?'明确为空':x===false?'否':x===true?'是':json(x);
const title=(d,id)=>d.shots.find(s=>s.id===id)?.title||id;
const list=(d,ids)=>(ids||[]).map(k=>title(d,k)).join('、')||'无';
export const nameOf=(d,k)=>d.people.find(p=>p.id===k)?.name||d.objects.find(p=>p.id===k)?.name||k;
const tablet=(titles,rows)=>`<div class="sc-table-wrap"><table class="sc-table"><thead><tr>${titles.map(x=>`<th>${e(x)}</th>`).join('')}</tr></thead><tbody>
  ${rows.map(row=>`<tr>${row.map(x=>`<td>${e(x)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
const pathName=k=>({rail:'护栏顶高度',curb:'挡台高度',railBase:'参照面',height:'身高',outfit:'服装',cover:'封面',name:'名称',
  holder:'持有人',status:'状态',unit:'单位',request:'题面',lean:'前倾',pose:'姿势',world:'世界',branch:'分支',event:'事件',
  revision:'档案修订',cast:'参与者',props:'物件',place:'地点',people:'人物',shots:'镜头'}[k]||k);
export const changes=(info,d)=>`<div class="sc-sheet">
  <h3>需要重新核对</h3><p>${e(list(d,info.affected))}</p>
  <p>不受影响　${e(list(d,info.reused))}${info.removed?.length?' · 已移除 '+e(list(d,info.removed)):''}</p>
  ${info.recheckScope?'<p class="sc-alert">世界、分支或使用范围有变化，素材与权限将重新检查。</p>':''}
  ${(info.conflicts||info.choices||[]).map(c=>`<p class="sc-alert">${e(title(d,c.shot))}　${c.field?e(pathName(c.field))+' · ':''}${e(c.message||c.code||json(c))}</p>`).join('')}
  ${info.changes.length?tablet(['变更位置','原值','新值'],info.changes.map(c=>[
    c.path.split('/').filter(Boolean).map(pathName).join(' / '),value(c.before),value(c.after)])):'<p>与基准修订内容一致。</p>'}</div>`;

export function sources(c){
  return `<div class="sc-sheet">
    <h3>材料顺序 · ${c.selection.length} 项</h3>
    ${c.selection.length?tablet(['对象','身份','版本','本幕状态','选材槽位'],c.selection.map(s=>[s.name,s.id,s.version??'—',
      s.outfit||s.holder||s.location||'—',s.slot?s.slot.entity+' r'+s.slot.rev:'档案'])):'<p>这一幕没有已选材料。</p>'}
    <h3>模型与本机节点各自可见的内容</h3>
    ${Object.entries(roles).map(([k,v])=>`<details ${k==='draw'?'open':''}><summary>${v}简报</summary><pre>${e(c[k])}</pre></details>`).join('')}
    <h3>取值来源</h3>
    <p>下表中的 r 表示人物或地点档案的独立修订号。道具使用外观版本。整幕所属的场景修订号在标题处。</p>
    ${tablet(['字段 / 路径','取值','依据及版本','优先级','接收节点'],c.sources.map(s=>[
       s.field+'\n'+s.path,value(s.value),[s.source,states[s.status]||s.status,s.version?'r'+s.version:''].filter(Boolean).join(' · '),
       s.priority,roleNames(s.to)]))}
    <p>快照编译摘要　<code>${e(c.digest)}</code></p>
    </div>`;
}

export function ruler(g){
  return `<div class="sc-sheet">
    <p>${e(g.mode==='ortho'?'正视标尺':'叙事透视')}　${g.width} × ${g.height} 像素 · 世界尺寸 cm</p>
    ${tablet(['人物','标称','脚底 xy','头顶 xy','头顶高程','高于栏杆','投影栏高比'],g.people.map(p=>[
      p.name,fmt(p.nominalCm),p.footPx?.map(x=>fmt(x)).join(', '),p.headPx?.map(x=>fmt(x)).join(', '),
      fmt(p.headCm),fmt(p.aboveRailCm),p.railRatio!=null?fmt(p.railRatio*100)+'%':'—']))}
    ${g.rail?`<p>护栏顶距站立面 ${fmt(g.rail.topCm)} cm · 挡台顶距站立面 ${fmt(g.rail.curbCm)} cm · 站立面高程 ${fmt(g.floorCm)} cm</p>`:''}
    ${g.people.filter(p=>p.reach).map(p=>`<p>${e(p.name)}　触及范围 ${fmt(p.reach.maxCm)} cm · 目标 ${fmt(p.reach.targetCm)} cm · 差 ${fmt(p.reach.gapCm)} cm · ${p.reach.held?'手持':p.reach.attempted?'尝试够取':'尚未取下'}</p>`).join('')}
    <h3>投影假设</h3>${g.assumptions.map(x=>`<p>${e(x)}</p>`).join('')}
    ${g.people.map(p=>`<details><summary>${e(p.name)} · 关键关节</summary>
      ${tablet(['骨架点','世界 x / y（cm）','图上 x / y（px）'],Object.entries(p.joints||{}).map(([k,v])=>
        [k,p.jointsCm?.[k]?.map(x=>fmt(x,2)).join(', '),v.map(x=>fmt(x,2)).join(', ')]))}</details>`).join('')}
  </div>`;
}

export function metrics(c){
  const g=c.geometry, metrics=[];
  if(g.rail) metrics.push(['栏顶',Number.isFinite(g.rail.topCm)?fmt(g.rail.topCm)+' cm':'未知']);
  if(g.nominalDifferenceCm!=null) metrics.push(['标称差',fmt(g.nominalDifferenceCm)+' cm']);
  for(const p of g.people){
    if(p.aboveRailCm!=null) metrics.push([p.name,fmt(p.aboveRailCm)+' cm'+(p.railRatio==null?'':' · '+fmt(p.railRatio*100)+'%')]);
    else if(p.reach?.targetCm!=null && (p.reach.attempted||p.reach.held)) metrics.push(
      [p.name,p.reach.held?'手持':p.reach.gapCm==null?'触及未知':p.reach.gapCm>0?'还差 '+fmt(p.reach.gapCm)+' cm':'在范围内']);
  }
  const w=g.window;
  if(w) metrics.push([{west:'西墙窗',east:'东墙窗',north:'北墙窗',south:'南墙窗'}[w.wall]||'窗',
                       {left:'画面左侧',right:'画面右侧',front:'前方',back:'背后'}[w.screen]||w.screen]);
  if(!metrics.length) metrics.push(['可见材料',c.selection.length+' 项'],['有效依据',c.facts.length+' 条']);
  return metrics.map(([a,b])=>`<span><small>${e(a)}</small>${e(b)}</span>`).join('')+
    button('ruler','量测详情','tune','plain mini');
}

export function issues(c){
  return (c.issues||[]).map(i=>`<p class="${i.level==='error'?'sc-alert':'sc-note'}">
    ${icon(i.level==='error'?'warn':'info',14)}<span>${e(i.message)} <small>${e(i.path)}</small></span></p>`).join('');
}

function holder(d,s){
  return s.props.filter(a=>a.visible).map(o=>{
    const item=nameOf(d,o.id);
    const who=o.holder?nameOf(d,o.holder):({shelf:'书架',page:'书页',ground:'地面'}[o.location]||o.location||'未指定');
    return item+' · '+who;
  }).join(' / ');
}
export function sequence(d, i, runs){
  const s=d.shots[i], prev=d.shots.find(x=>x.id===s.previous);
  const cells=frame=>{
    const meta=runs.find(x=>x.shot===frame.id && x.state==='delivered' && x.sha256);
    const shotDay=frame.asOfDay??frame.day;
    return `<article><h3>${e(frame.title)} · ${e(frame.id)}</h3>
      ${meta?`<img class="sc-previous" alt="本修订已交付图" data-src="/api/runs/${e(meta.id)}/image">`:'<p>无本修订成图，按镜头依据继续。</p>'}
      <p>步骤 ${e(frame.step)} · 第 ${e(frame.day??'—')} 天 · 所见第 ${e(shotDay??'—')} 天 · ${e(frame.time||'时间未指定')}</p>
      <p>${e(frame.view==='first_person'?'第一人称 · '+nameOf(d,frame.observer):'第三人称')} · ${frame.camera?.reverse?'反打':'正打'}</p>
      <p>${e(frame.request)}</p>
      ${frame.cast.filter(x=>x.visible).map(x=>`<p>${e([nameOf(d,x.id),x.outfit,x.action,x.emotion].filter(Boolean).join(' · '))}</p>`).join('')}
      <p>${e(holder(d,frame))}</p>
      ${frame.props.filter(x=>x.visible).map(o=>`<p>${e(o.id)} · ${e(o.identity==='same'?'同一件':o.identity==='different'?'不同件':'关系待定')} · v${e(o.version??d.objects.find(p=>p.id===o.id)?.version??'—')} · ${e(o.cover||'')} ${o.crease?'· 有折痕':''}</p>`).join('')}
      <p>场地　${e(d.place.name)} · r${d.place.revision||1} · ${e(d.place.windowWall||'')}</p></article>`;
  };
  const canUse=prev && d.shots.indexOf(prev)<i && (prev.asOfDay??prev.day??0)<=(s.asOfDay??s.day??Infinity);
  return `<div class="sc-sheet"><p>只列出本修订中当前镜头和合法前序。前序图仅供作者核对，不会自动发送。</p>
    <div class="sc-pair">${canUse?cells(prev):'<article>没有可引用的前一幕</article>'}${cells(s)}</div></div>`;
}

export function filmstrip(d,i,runs){
  return d.shots.map((s,j)=>{
    const latest=runs.find(r=>r.shot===s.id);
    const status=latest?runStates[latest.state]:'未试跑';
    return `<button type="button" data-sc="shot" data-key="${j}" class="sc-frame ${j===i?'on':''}" title="${e(s.request)}">
      <small>${String(j+1).padStart(2,'0')}　${e(status)} ${s.locked?' · 锁定':''}</small>
      <b>${e(s.title||s.id)}</b>
      <span>${e(holder(d,s)||(s.view==='first_person'?'第一人称':s.camera?.mode==='perspective'?'叙事透视':'正视标尺'))}</span>
    </button>`;
  }).join('');
}

export function runList(runs,d) {
  if(!runs.length)return '<p class="sc-help">未试跑。保存修改后，可在底部选择路线。</p>';
  return runs.map(r=>`<button type="button" class="sc-recent" data-sc="history" data-key="${e(r.id)}">
    ${r.sha256?`<img alt="" data-src="/api/runs/${e(r.id)}/image">`:icon('history')}
    <span>${e(r.shotTitle||r.shot)} · ${e(({aggregate:'原票重算',review:'复评'})[r.mode]||'试跑')} · ${e(runStates[r.state]||r.state)}
    <small>r${r.rev} · ${e(r.shot)} · ${e(stamp(r.created))} · ${hex(r.id)}</small></span></button>`).join('');
}

function branchDetails(b){
  const labels={request:'题面',draw:'绘制简报',director:'导演依据',judge:'评审依据',selection:'选材',
    geometry:'空间尺度',checks:'检查项',assets:'素材版本',outcome:'模拟条件',variant:'输入变体'};
  const change=b.changed.map(x=>labels[x]||x);
  const g=b.graphChanged, prefix='r'+b.oldRevision+' → r'+b.newRevision;
  const summary=[['新增',g.added],['移除',g.removed],['参数或类型',g.changed],['仅看位置变动',g.moved]]
    .filter(([,xs])=>xs.length).map(([label,xs])=>`${label} ${xs.join('、')}`);
  const wires=g.wiresAdded.length+g.wiresRemoved.length+g.rewired.length;
  if(wires)summary.push(`连线新增 ${g.wiresAdded.length}、移除 ${g.wiresRemoved.length}、改接 ${g.rewired.length}`);
  return `<section class="sc-impact"><h3>与原单对照 · ${e(prefix)}</h3>
    <p>原单 ${hex(b.parent)} 保持不变。将从头试跑本幕的 ${b.rerun.length} 个节点，条件分支按实际裁决跳过。</p>
    <p>场景　${e(change.join('、')||'镜头输入未变')}</p>
    <p>画布　${e(summary.join('。')||'节点与连线未变')}</p>
    ${b.direct.length?tablet(['直接变化的节点','改动原因'],b.direct.map(n=>[n.label+' · '+n.id,n.reasons.join('、')])):'<p>没有发现节点直接输入或配置变化。</p>'}
    ${b.downstream.length?`<details><summary>可能受影响的下游 · ${b.downstream.length}</summary>
       <p>${b.downstream.map(n=>e(n.label+' · '+n.id)).join('　')}</p></details>`:''}
    <p class="small">只移动卡片不会改变输入。上表是运行前的依赖分析，实际经过的节点和跳过原因可在作品记录中核对。</p></section>`;
}

export function projection(info, flow){
  const p=info.scenePlan, n=p.route.length, args=info.count||0;
  return `<div class="sc-sheet">
    <div class="sc-chips"><b>${e(flow.name)} · r${flow.rev}</b><b>${n} 个节点</b>
      <b>${p.delivery==='reviewed'?'受审交付':'直出'}</b>
      <b class="${args?'sc-danger':'sc-ok'}">${args?'最多 '+args+' 次外发':'仅本机 · 0 外发'}</b></div>
    <p>${e(p.id)} · r${p.rev} · ${e(p.shot)} · ${e(variants[p.variant])} · ${hex(p.digest)}</p>
    ${args?`<div class="sc-send-note">
      <strong>即将发往 ${e(info.actions[0].connectionName)} · ${e(info.actions[0].model)}</strong>
      <p><code>${e(info.actions[0].target)}</code></p>
      <p>按请求次数控制预算，实际金额未知，可能计费。${info.variableOutput?'Google 实际输出数量不确定，异常结果需核对。':''}取消将不发送。</p>
      ${p.attachment?`<figure><img src="data:image/png;base64,${p.guidePreview.png}" alt="将要发送的无字引导图">
        <figcaption>附图 1 · 无字引导图<br>${p.attachment.width} × ${p.attachment.height} PNG · ${p.attachment.bytes} 字节<br>
        <code>${e(p.attachment.sha256)}</code></figcaption></figure>`:'<p>此单只发下方「发送提示词」，不附图。</p>'}
    </div>`:''}
    ${p.delivery==='reviewed'?`<p>本机演练　${e(outcomes[p.outcome])}。票据与分支按实际执行记录，判词由合成条件驱动。</p>`:''}
    ${p.branch?branchDetails(p.branch):''}
    ${p.assets?.length?tablet(['主体','素材','版本','用途'],p.assets.map(a=>[a.subject,a.material,a.version,a.purpose])):''}
    <details><summary>执行节点与分支</summary><p>${p.route.map(e).join('　→　')}</p></details>
    ${sources(p.compiled)}
  </div>`;
}
