// Synthetic, local-only visual assets. The user must make three independent decisions:
// adoption of a delivered image, versioning a crop, and downloading a draft proposal.
import {byId as $, esc as e, stamp, short} from './icons.js';

const button=(act,txt,attr='')=>`<button type="button" class="soft mini" data-patch="${act}" ${attr}>${e(txt)}</button>`;
const names={crop:'原选区',tint:'局部调色',replace:'换版',revoke:'撤回',restore:'恢复',switch:'换回'};
const states={unrated:'未评价',viewed:'看过',adopted:'采用',declined:'不采用',withdrawn:'已撤回'};
const current=p=>({id:p.id,rev:p.rev});
const image=part=>'data:image/png;base64,'+part.png;
const option=(v,title)=>`<option value="${e(v)}">${e(title)}</option>`;
const uid=x=>`<code title="${e(x)}">${e(x.slice(0,12))}</code>`;
const clamp=(n,min,max)=>Math.min(max,Math.max(min,n));

export function actions(r){
  if(!r.ready||!r.sceneBinding||r.mode!=='preview'||r.actions?.length||
     !r.trace.some(t=>['ShotPaint','ShotFinish','ShotGuided','ShotGuide'].includes(short(t.type))&&t.outputs?.image?.sha256===r.sha256))return '';
  return `<div class="proof-line patch-bar">
     <button type="button" class="soft" data-act="patch-new">框选局部</button>
     <button type="button" class="soft" data-act="patch-list">本幕局部资产</button>
     <button type="button" class="soft" data-act="patch-decision">记录采用决定</button>
     <small>仅本机合成原件 · 不写回世界</small></div>`;
}

function download(contents,name,type='application/json'){
  const url=URL.createObjectURL(new Blob([contents],{type}));
  const link=document.createElement('a');
  link.href=url;link.download=name;
  link.click();setTimeout(()=>URL.revokeObjectURL(url),3000);
}

export class PatchDesk{
  constructor(ui,r){
    this.ui=ui;
    this.r=r;
    this.snap=r.sceneBinding.snapshot;
  }
  api(op,body){return this.ui.request('/api/patch/'+op,body);}
  listen(fn){
    const form=$('modalForm');
    form.addEventListener('click',this.ui.safe(async ev=>{
      const target=ev.target.closest('button[data-patch]');
      if(!target||this.ui.s.busy||!form.isConnected)return;
      await this.ui.exclusive(()=>fn(target.dataset.patch,target.dataset));
    }));
  }
  async open(op){
    if(op==='patch-new')return this.crop();
    if(op==='patch-decision')return this.decision();
    return this.list();
  }
  async decision(){
    const row=await this.api('adoption',{run:this.r.id}), demo=this.ui.s.state.demo;
    const opts=['viewed','adopted','declined','withdrawn'].filter(x=>x==='withdrawn'?
      ['adopted','declined'].includes(row.state):x==='viewed'?!['adopted','declined'].includes(row.state):true);
    this.ui.modal('整张图的采用记录',`<p>原图 ${uid(this.r.sha256)} · ${states[row.state]} · r${row.rev}</p>
      <p>${demo?'演示库只记模拟决定。':'仅保存本人明确选择。'}局部版本、提案与世界事实均保持原状。</p>
      <label class="field">这次决定<select name="decision" required>${option('','请选择')+opts.map(x=>option(x,states[x])).join('')}</select></label>
      <label class="field">说明<textarea name="note" rows="3" maxlength="320"></textarea></label>
      ${row.history.map(h=>`<p>r${h.rev} · ${stamp(h.created)} · ${states[h.state]} · ${h.source==='simulated'?'模拟':'作者'}　${e(h.note||'')}</p>`).join('')}`,
      '仅记录本图',async data=>{
        const result=await this.api('adopt',{run:this.r.id,rev:row.rev,state:data.get('decision'),
          note:data.get('note'),source:demo?'simulated':'author'});
        this.ui.toast('已记下「'+states[result.state]+'」 · r'+result.rev);
      });
  }
  crop(){
    const r=this.r,c=this.snap.compiled,g=c.geometry;
    const possible=c.selection.filter(i=>i.kind!=='person'), xy=['左','上','宽','高'];
    const title='框选局部 · 从合成原图建立 r1';
    this.ui.modal(title,`<div class="patch-layout"><div><div class="patch-base">
      <img data-src="/api/runs/${r.id}/image" alt="原始交付图" draggable="false">
      <div class="patch-mask"></div></div>
      <p>拖动画框或直接填写像素。明亮区域可编辑，外围受保护。原图 ${r.width} × ${r.height}。</p></div>
      <div><label class="field">来源物件<select name="target">
        ${option('','独立区域')+possible.map(x=>option(x.id,x.name+' · '+x.id)).join('')}</select></label>
      <label class="field">资产名称<input name="name" value="画面局部" maxlength="80" required></label>
      <div class="proof-rules">${xy.map((v,i)=>`<label class="field">${v} / px<input name="coord" type="number" min="${i>1?1:0}" max="${i%2?r.height:r.width}" step="1" required></label>`).join('')}</div>
      <label class="field">选区说明<textarea name="note" maxlength="512" rows="2"></textarea></label>
      <small>来源 ${uid(r.id)} · ${e(this.snap.shot)} · r${this.snap.rev}</small></div></div>`,
      '创建局部资产',async f=>{
        const p=await this.api('new',{run:r.id,target:f.get('target'),name:f.get('name'),note:f.get('note'),
          box:f.getAll('coord').map(Number)});
        await this.view(p);
      },'proof-wide');
    const form=$('modalForm');
    const target=form.elements.target, inputs=[...form.querySelectorAll('[name=coord]')];
    const canvas=form.querySelector('.patch-base'), mask=canvas.querySelector('.patch-mask');
    const w=r.width,h=r.height;
    function paint(x,y,width,height){
      x=clamp(Math.round(x),0,w-1);y=clamp(Math.round(y),0,h-1);
      const values=[x,y,clamp(Math.round(width),1,w-x),clamp(Math.round(height),1,h-y)];
      inputs.forEach((f,i)=>f.value=values[i]);
      show();
    }
    function show(){
      const [x,y,a,b]=inputs.map(f=>f.valueAsNumber);
      mask.hidden=!(a>0&&b>0&&x>=0&&y>=0&&x+a<=w&&y+b<=h);
      if(!mask.hidden)Object.assign(mask.style,{left:x/w*100+'%',top:y/h*100+'%',width:a/w*100+'%',height:b/h*100+'%'});
    }
    inputs.forEach(f=>f.oninput=show);
    const prop=id=>g?.props?.find(x=>x.id===id&&x.centrePx&&x.radiusPx);
    target.onchange=()=>{
      const p=prop(target.value);
      if(p){
        const [x,y]=p.centrePx, d=p.radiusPx;
        paint((x-d)*w/g.width,(y-d*.77)*h/g.height,2*d*w/g.width,1.54*d*h/g.height);
      }
      form.elements.namedItem('name').value=(possible.find(x=>x.id===target.value)?.name||'画面')+'局部';
    };
    paint(w*.37,h*.38,w*.26,h*.24);
    target.value=possible.find(o=>prop(o.id))?.id||'';
    target.onchange();
    let anchor;
    const point=ev=>{
      const box=canvas.getBoundingClientRect();
      return [clamp((ev.clientX-box.left)*w/box.width,0,w),clamp((ev.clientY-box.top)*h/box.height,0,h)];
    };
    canvas.onpointerdown=ev=>{
      if(ev.button!==0||!ev.isPrimary)return;
      ev.preventDefault();canvas.setPointerCapture(ev.pointerId);
      anchor=point(ev);
    };
    canvas.onpointermove=ev=>{
      if(!anchor||!canvas.hasPointerCapture(ev.pointerId))return;
      const [x,y]=point(ev),[a,b]=anchor;
      paint(Math.min(a,x),Math.min(b,y),Math.abs(x-a),Math.abs(y-b));
    };
    canvas.onpointerup=canvas.onpointercancel=canvas.onlostpointercapture=()=>anchor=null;
  }
  async items(){
    return (await this.api('list',{project:this.snap.id})).patches;
  }
  async list(){
    const items=(await this.items()).filter(x=>x.shot===this.snap.shot);
    this.ui.modal('本幕局部资产',`<p>包含这一幕不同修订的所有合成来源。选中后核对原图和版本。</p>
      ${button('new','从当前图新建')}
      ${items.map((x,i)=>`<div class="proof-line patch-row">
        ${button('view',x.name+' · r'+x.rev,'data-i="'+i+'"')}
        <span>${x.reusable?'可复用':x.enabled?'限查看':'已撤回'}</span>
        <small>场景 r${x.sceneRev} · ${uid(x.run)} · ${stamp(x.created)}</small></div>`).join('')||'<p>还没有局部资产。</p>'}`);
    this.listen((key,d)=>key==='new'?this.crop():this.view(items[Number(d.i)]));
  }
  async view(entry){
    const p=await this.api('get',current(entry));
    const [before,after,result,all]=await Promise.all([
      ...['crop','image','result'].map(part=>this.api('image',{...current(p),part})),this.items()]);
    const eligible=all.filter(x=>x.reusable&&x.id!==p.id&&x.target===p.target&&x.branch===p.branch&&
       x.world===p.world&&x.sceneRev<=p.sceneRev);
    const latest=p.current===p.rev;
    const version=`<div class="proof-line">${button('list','返回列表')} ${uid(p.run)}
      <span>场景 r${p.sceneRev} · ${e(p.shot)} · ${e(p.target||'独立区域')}</span>
      <small>选区 ${p.box.join(', ')} px</small></div>`;
    const revision=p.history.map(h=>button('view','r'+h.rev+' '+(names[h.op]||h.op)+(h.rev===p.rev?' ✓':''),'data-rev="'+h.rev+'"')).join('');
    const edit=p.reusable?`<label class="field">替换来源<select name="replacement">
      ${option('','以当前版本调色')+eligible.map((x,i)=>option(String(i),x.name+' r'+x.rev+' · '+x.shot)).join('')}</select></label>
      <div class="proof-line" id="patch-tint"><label>调色 <input name="colour" type="color" value="#b64926"></label>
       <label>强度 <input name="strength" type="number" value="0.6" min="0.01" max="1" step="0.01"></label></div>
      <label class="field">换版说明<textarea name="note" rows="2" maxlength="512"></textarea></label>
      <p>替换时会再核对地点、时间和来源。只改框内，选区外的变化会阻止保存。</p>`:'';
    this.ui.modal(p.name+' · r'+p.rev+(latest?'':' · 历史只读'),version+
      `<div class="patch-layout"><div>
        <img class="patch-result" src="${image(result)}" alt="局部变更后的合成图">
        <div class="proof-line">${button('download','保存合成 PNG')}
        <small>框内变化 ${p.changedPixels} 像素 · 保护区 ${p.protectedPixels} 像素未变</small></div>
        <p>${e(p.note||'')}　原始摘要 ${uid(p.source.sha256)} · 合成摘要 ${uid(p.result.sha256)}</p>
        <div class="proof-line">${revision}</div>
        <p>仅记录本机视觉版本，原图与采用状态保持不变。</p></div>
        <div><div class="patch-pair"><label>原框<img src="${image(before)}" alt="选区原图"></label>
          <label>r${p.rev}<img src="${image(after)}" alt="当前版本"></label></div>
        ${edit}
        ${p.enabled?'':'<p>这一版已撤回。点左侧可用旧版，再选「恢复为新修订」。</p>'}
        ${p.blockedReason?`<p>${e(p.blockedReason)}</p>`:''}
        <div class="proof-line">
          ${p.reusable?button('proposal','导出候选提案'):''}
          ${latest&&p.enabled?button('revoke','撤回复用'):''}
          ${!latest&&p.enabled?button('switch','恢复为新修订'):''}</div>
        </div></div>`,p.reusable?'保存新版本':'',async f=>{
          const other=f.get('replacement');
          const body={...current(p),note:f.get('note')};
          if(other!=='')body.replacement=current(eligible[Number(other)]);
          else Object.assign(body,{colour:f.get('colour'),strength:Number(f.get('strength'))});
          await this.view(await this.api('revise',body));
        },'proof-wide');
    const selector=$('modalForm').elements.replacement;
    if(selector)selector.onchange=()=>{$('patch-tint').hidden=selector.value!=='';};
    this.listen((key,d)=>{
      if(key==='list')return this.list();
      if(key==='view')return this.view({id:p.id,rev:Number(d.rev)});
      if(key==='download'){
        const link=document.createElement('a');
        link.href=image(result);link.download=p.id+'-r'+p.rev+'.png';link.click();return;
      }
      if(key==='proposal')return this.ui.modal('导出本地候选 · 未提交',
        `<p>记录框选来源与提案，无世界写入。不含图片、授权或绘图请求。</p>
        <label class="field">候选说明<textarea name="description" required maxlength="512" rows="4"></textarea></label>`,
        '保存 JSON',async f=>{
          const doc=await this.api('proposal',{...current(p),description:f.get('description')});
          download(JSON.stringify(doc,null,2),p.id+'-r'+p.rev+'-proposal.json');
          await this.view(p);
        },'','',()=>this.view(p));
      const restore=key==='switch';
      return this.ui.modal(restore?'恢复历史视觉版本':'撤回局部复用',
        `<p>${restore?'将 r'+p.rev+' 的内容恢复为新版本。':'受影响的引用需要重新选材。原件与历史仍可查看。'}</p>`,
        restore?'确认恢复':'确认撤回',async()=>{
          const msg=restore?{id:p.id,rev:p.current,targetRev:p.rev}:current(p);
          await this.view(await this.api(key,msg));
        },'','',()=>this.view(p));
    });
  }
}
