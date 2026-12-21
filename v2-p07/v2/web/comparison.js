// Anonymous comparison uses an isolated dialog, with no flow identifiers or history links before the vote.
import {byId as $, esc as e, stamp} from './icons.js';
import {options,scButton} from './scene_fields.js';
import {outcomes,variants} from './scene_view.js';

const button=(cmd,txt,key='')=>`<button type="button" class="soft mini" data-round="${cmd}" data-key="${e(key)}">${e(txt)}</button>`;
const labels={pending:'执行中',open:'等待选择',revealed:'已揭示',rejected:'没有合格稿',delivered:'已交付',failed:'失败',unknown:'待核对'};
const choices={reject_all:'全部不选',abstain:'弃权'};
const pct=value=>value==null?'无定义':(value*100).toFixed(1)+'%';
const hint=count=>count?'仅看图作出选择。原作、评委意见与节点记录将在决定之后开放。':'本题没有可供选择的图，可弃权查看原因。';

export class RouteDesk{
  constructor(room,save){
    this.room=room; this.ui=room.ui;this.save=save;
  }
  post(k,body){return this.ui.request('/api/compare/'+k,body);}
  on(fn){
    const form=$('modalForm');
    form.addEventListener('click',this.ui.safe(async ev=>{
      const t=ev.target.closest('[data-round]');
      if(!t||this.ui.s.busy||!form.isConnected)return;
      t.disabled=true;
      try{await fn(t.dataset.round,t.dataset.key);}
      finally{t.disabled=false;}
    }));
  }
  async menu(){
    const room=this.room;
    const {comparisons}=await this.post('list',{project:room.row.id});
    const summary=await this.post('summary',{project:room.row.id});
    const flows=room.s.state.flows.filter(f=>!f.archived&&f.sceneTraits?.comparable);
    const byId=id=>flows.find(f=>f.id===id);
    const available=v=>flows.filter(f=>f.sceneTraits.guide===(v==='D'));
    const keys=['shot_card','shot_relay','shot_audit'];
    const initial=available(room.variant).length>=2?room.variant:available('C').length>=2?'C':'D';
    const hasRoutes=available(initial).length>=2;
    this.ui.modal('同一幕 · 匿名对照',
      `<div class="sc-sheet"><h3>${e(room.shot.title)} · 场景 r${room.row.rev}</h3>
      <p>选两到三条本机镜头路线。所有路线固定同一份输入，分别执行一次。练习题默认一份直出、一份接力和一份含兜底的受审稿。</p>
      <label class="field">输入变体<select name="variant">${options(variants,initial)}</select></label>
      <p data-route-note></p>
      ${keys.map((id,i)=>`<div class="route-setting"><label class="field">路线 ${i+1}
         <select name="flow"></select></label>
         <label class="field">模拟条件<select name="outcome">${options(outcomes,i===2?'fallback':'main')}</select></label></div>`).join('')}
      <p>模拟条件只影响支持预设判词的评审节点。未选择前，作品列表会隐藏本题结果。关闭弹窗后可在这里继续。</p>
      ${comparisons.length?`<h3>先前题目 · 本项目</h3>${comparisons.map(c=>`<div class="proof-line patch-row">
       ${button('open',labels[c.state],c.id)}<span>${stamp(c.created)} · r${c.revision} · ${e(c.shot)}</span><small>${c.size} 条路线</small></div>`).join('')}`:''}
      <details><summary>按选择和采用分别统计</summary>${this.stats(summary)}</details></div>`,
      room.dirty||!hasRoutes?'':'核对新题',async data=>{
        const conditions=[...$('modalForm').querySelectorAll('[name=outcome]')].map(s=>s.disabled?'main':s.value);
        const routes=data.getAll('flow').map((id,i)=>id?{flow:id,rev:byId(id).rev,outcome:conditions[i]}:null).filter(Boolean);
        if(routes.length<2||new Set(routes.map(r=>r.flow)).size!==routes.length)
          throw Error('请选择两到三条不同的本机镜头路线。');
        const plan={...room.rev,shot:room.shot.id,variant:data.get('variant'),routes};
        const proposed=await this.post('plan',plan);
        this.ui.modal('核对匿名对照',
          `<p>固定 r${proposed.revision} · ${e(proposed.shot)} · ${e(variants[proposed.variant])}。共运行 ${routes.length} 条路线，0 外发。</p>
           <p>同一镜头摘要　<code>${e(proposed.frozen.slice(0,20))}</code></p>
           ${proposed.routes.map(x=>`<p>${e(x.name)} r${x.rev} · ${e(outcomes[x.outcome])}</p>`).join('')}`,
          '开始本机对照',async()=>{
            const row=await this.post('new',{id:proposed.id,approval:proposed.approval,plan});
            this.wait(row);
          },'','',()=>this.menu());
      },'proof-config');
    const form=$('modalForm'), variant=form.querySelector('[name=variant]');
    const selectors=[...form.querySelectorAll('[name=flow]')];
    const conditions=[...form.querySelectorAll('[name=outcome]')];
    for(const opt of variant.options){
      opt.disabled=available(opt.value).length<2;
      if(opt.disabled)opt.text+=' · 需两条同类路线';
    }
    const adjust=()=>{
      const ids=selectors.map(s=>s.value);
      selectors.forEach((s,i)=>{
        for(const opt of s.options) opt.disabled=!!opt.value&&ids.some((id,k)=>i!==k&&id===opt.value);
        conditions[i].disabled=!byId(s.value)?.sceneTraits.scenario;
        if(conditions[i].disabled)conditions[i].value='main';
        conditions[i].options[0].text=conditions[i].disabled?'不适用':outcomes.main;
      });
    };
    let last=null;
    const refresh=()=>{
      const guided=variant.value==='D';
      if(guided===last)return;
      last=guided;
      const set=available(variant.value);
      const ordered=[...keys.map(id=>set.find(x=>x.id===id)).filter(Boolean),...set.filter(x=>!keys.includes(x.id))];
      const opts=[['','不参与'],...ordered.map(f=>[f.id,f.name+' · r'+f.rev])];
      selectors.forEach((s,i)=>{
        s.innerHTML=options(opts,ordered[i]?.id||'');
        conditions[i].value=ordered[i]?.id==='shot_audit'?'fallback':'main';
      });
      form.querySelector('[data-route-note]').textContent=!hasRoutes?
        '至少需要两条同类本机镜头路线。请先在画布中新建或复制一条路线。':
        guided?'只列包含无字引导图的本机路线。':'只列无引导图的本机路线。试 D 组可在画布复制并修改一份「引导图与三席受审」。';
      adjust();
    };
    refresh();
    variant.addEventListener('change',refresh);
    selectors.forEach(s=>s.addEventListener('change',adjust));
    if(room.dirty){
      const line=document.createElement('p');line.textContent='保存当前场景后可以开始新题。';
      $('modal').querySelector('.modal-body').prepend(line);
    }
    this.on(async(key,id)=>{
      const row=await this.post('show',{id});
      if(row.state==='pending')return this.wait(row);
      return this.render(row);
    });
  }
  stats(s){
    const line=(title,x)=>`<p>${title}　选中 ${x.selected} · 全拒 ${x.rejectedAll} · 弃权 ${x.abstained} · 选择率 ${pct(x.selectionRate)}</p>`;
    return `<p>总计 ${s.total} 题，已揭示 ${s.revealed} 题。${s.unrevealed} 题未揭示，不计入下方统计。</p>
      ${line('作者',s.rounds.author)}${line('模拟',s.rounds.simulated)}
      <p>选择率只统计选中和全部不选。已交付 ${s.delivered}/${s.runs}。作者明确采用 ${s.adopted}/${s.adoptionDecisions}，采用率 ${pct(s.adoptionRate)}。费用和单张采用成本未测。</p>`;
  }
  wait(row){
    this.ui.modal('本机对照 · 运行中',
      `<p id="round-wait">正在处理同一份冻结输入。关闭后可回到「路线对照」继续查看，不会重复启动。</p>`,'',null,'blind-stage');
    const marker=$('round-wait');
    this.ui.safe(async()=>{
      while(marker.isConnected&&$('modal').open&&row.state==='pending'){
        await new Promise(resolve=>setTimeout(resolve,550));
        row=await this.post('show',{id:row.id});
      }
      if(marker.isConnected&&$('modal').open)await this.render(row);
    })();
  }
  async render(row){
    const id=row.id;
    if(row.state==='revealed')return this.reveal(await this.post('report',{id}));
    const marker=$('modalForm');
    const cards=await Promise.all(row.aliases.map(async alias=>{
      try{
        const data=await this.post('image',{id,alias});
        return `<label class="route-card"><img src="data:image/png;base64,${data.png}" alt="候选 ${alias}">
          <span><input type="radio" name="pick" value="${alias}" aria-label="候选 ${alias}"> 候选 ${alias}</span></label>`;
      }catch(err){
        if(err.code!=='compare_missing')throw err;
        return `<p>候选 ${alias} 已不可用。请核对备份或弃权。</p>`;
      }
    }));
    if(!marker.isConnected||!$('modal').open)return;
    const demo=this.ui.s.state.demo;
    this.ui.modal('只看画面 · 匿名选择',`<p>${hint(cards.length)}${demo?'本次记录为模拟选择。':''}</p>
      <div class="route-cards" style="--route-count:${Math.max(cards.length,1)}">${cards.join('')}</div>
      <div class="proof-line route-choices">
        ${cards.length?'<label><input type="radio" name="pick" value="reject_all"> 全部不选</label>':''}
        <label><input type="radio" name="pick" value="abstain"> 弃权并查看路线</label>
        ${demo?'':'<label><input type="checkbox" name="exercise"> 只记为模拟练习</label>'}
        <small>提交后不能更改。不会记为作品采用。</small></div>
      <label class="field">选择理由（可选）<textarea rows="2" name="note" maxlength="512"></textarea></label>`,
      '记录并揭示',async data=>{
        const choice=data.get('pick');
        if(!choice)throw Error('请明确选一张、全部不选或弃权。');
        const result=await this.post('vote',{id,rev:row.rev,choice,note:data.get('note'),source:demo||data.has('exercise')?'simulated':'author'});
        await this.reveal(result);
      },'proof-wide blind-stage');
  }
  async reveal(report){
    const s=await this.post('summary',{project:report.project});
    const {choice,note,source}=report.vote;
    this.ui.modal('路线已揭示 · r'+report.revision,`<h3>${source==='author'?'作者选择':'模拟选择'}　${e(choices[choice]||'候选 '+choice)}</h3>
      <p>${e(note)}　·　本机合成，实际费用未测。</p>
      <div class="route-cards" style="--route-count:${report.size}">
      ${report.candidates.map(c=>`<article class="route-card ${c.selected?'picked':''}">
        ${c.alias?`<img alt="候选 ${c.alias}" data-src="/api/runs/${c.run}/image">`:'<div class="route-absent">未交付</div>'}
        <b>${c.alias||'—'} · ${e(c.name)} r${c.rev}</b>
        <small>${labels[c.state]||'未确认'} · ${c.elapsedMs} ms · 0 外发</small>
        <small>绘制 ${c.counts.draws??'—'} · 模拟席 ${c.counts.judges??'—'} · 汇总 ${c.counts.aggregations??'—'}</small>
        ${scButton('history','查看原记录','history','soft mini',c.run)}</article>`).join('')}</div>
      <div class="proof-line route-choices">${button('download','保存本题报告')+button('return','回到题目列表')}</div>
      <details><summary>项目统计和分母</summary>${this.stats(s)}</details>`,'',null,'proof-wide');
    this.on(k=>k==='return'?this.menu():this.save(JSON.stringify({report,summary:s},null,2)+'\n',report.id+'.json'));
    await this.room.history();
  }
}
