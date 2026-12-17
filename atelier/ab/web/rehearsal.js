"use strict";
(() => {
  const $=id=>document.getElementById(id);
  const data=JSON.parse($("materials").textContent);
  $("materials").remove();
  const canvas=$("show"), ctx=canvas.getContext("2d",{alpha:false,willReadFrequently:true});
  const frame=$("viewport"), steps=Object.entries(data.cues), files=new Map();
  let actor=data.first, eye=0, lip=0, view="cast", close=false, epoch=0, pressing=false, cursor=0;
  const last=steps.length;
  const find=()=>steps.findIndex(([,v])=>v[0]===eye && v[1]===lip);
  const shown=()=>pressing?"before":view;
  const base=()=>data.actors.find(a=>a.key===actor);
  const pad=x=>String(x).padStart(2,"0");
  const label=()=>find()===-1?"自由组合":steps[find()][1][2];
  function prepare(png) {
    const img=new Image();
    img.src=png;
    return img.decode().then(()=>img);
  }
  function asset(layer) {
    if(!layer) return null;
    if(!files.has(layer)) files.set(layer,prepare(layer[2]));
    return files.get(layer);
  }
  function mark(el,on) {el.setAttribute("aria-pressed",String(on));}
  function zoom() {
    const [x,y,w]=base().face;
    const scale=1024/w;
    canvas.style.transform=close?"scale("+scale+") translate("+(-100*x/1024)+"%,"+(-100*y/1024)+"%)":"none";
    frame.dataset.near=String(close);
    mark($("zoom"),close);
    $("zoom").textContent=close?"看全图":"看脸";
  }
  function markSelection() {
    const a=base(), i=find(), state=shown(), title=label();
    $("key").textContent=a.label+" · "+a.key.slice(3);
    $("label").textContent=state==="before"?"修订前":state==="still"?"修订后":title;
    $("cue").textContent=title;
    $("position").textContent=i===-1?"自由组合":pad(i+1)+" / "+pad(last);
    $("message").textContent=state==="before"?"这里还未调整眼距和脸型。已保留当前试演，切回即可继续。":
      state==="still"?"此处只显示调整眼距和轮廓后的底稿。选择眼神或嘴型即可继续。":
      "当前搭配为「"+data.gazes[eye]+"」与「"+data.lips[lip]+"」。"+
      (i===-1?"这是自由组合，未作单独表演评审。":"可以单换任一项，另一项会保留。");
    for(const [j,b] of [...$("steps").children].entries()) mark(b,i===j);
    for(const [j,b] of [...$("eyes").children].entries()) mark(b,j===eye);
    for(const [j,b] of [...$("lips").children].entries()) mark(b,j===lip);
    for(const b of $("compare").children) mark(b,b.dataset.view===state);
    for(const b of $("heads").children) mark(b,b.dataset.actor===actor);
    canvas.setAttribute("aria-label",[a.label,$("label").textContent,$("message").textContent].join("　"));
  }
  async function paint() {
    const token=++epoch, a=base(), state=shown();
    frame.setAttribute("aria-busy","true");
    $("download").disabled=true;
    $("error").hidden=true;
    markSelection();
    const plates=state==="before"?[a.prev]:state==="cast"?[a.eye[eye],a.lip[lip]].filter(Boolean):[];
    try {
      if(!files.has(a)) files.set(a,prepare(a.base));
      const [paper,...images]=await Promise.all([files.get(a),...plates.map(asset)]);
      if(token!==epoch) return;
      ctx.drawImage(paper,0,0);
      images.forEach((im,k)=>ctx.drawImage(im,plates[k][0],plates[k][1]));
      zoom();
      canvas.dataset.frame=[a.key,state,eye,lip].join(":");
      $("download").disabled=false;
    } catch(err) {
      if(token!==epoch) return;
      $("error").hidden=false;
      $("error").textContent="画面加载失败，请用完整离线文件重开。";
      canvas.dataset.frame="failed";
      ctx.clearRect(0,0,1024,1024);
      console.error(err);
    } finally {
      if(token===epoch) frame.setAttribute("aria-busy","false");
    }
  }
  function change() {
    view="cast"; pressing=false;
    const c=find();
    if(c>=0) cursor=c;
    paint();
  }
  function perform(index) {
    const step=steps[(index+last)%last][1];
    [eye,lip]=step;
    change();
  }
  function load(k) {actor=k;paint();}
  function add(group,title,fn) {
    const b=document.createElement("button");
    b.type="button";
    b.textContent=title;
    b.addEventListener("click",fn);
    $(group).appendChild(b);
    return b;
  }
  steps.forEach(([id,v],i)=>{
    const b=add("steps",v[2],()=>perform(i));
    b.dataset.name=id;
    const count=document.createElement("i");
    count.textContent=pad(i+1);
    count.setAttribute("aria-hidden","true");
    b.prepend(count);
  });
  data.gazes.forEach((name,i)=>add("eyes",name,()=>{eye=i;change();}));
  data.lips.forEach((name,i)=>add("lips",name,()=>{lip=i;change();}));
  data.actors.forEach(a=>{
    const b=add("heads",a.label+" · "+a.key.slice(3,5),()=>load(a.key));
    b.title=a.label+" / "+a.key.slice(3);
    b.dataset.actor=a.key;
    const img=document.createElement("img");
    img.src=a.thumb; img.alt=""; img.width=112; img.height=112;
    b.prepend(img);
  });
  for(const b of $("compare").children) b.onclick=()=>{pressing=false;view=b.dataset.view;paint();};
  $("reset").onclick=()=>perform(0);
  $("back").onclick=()=>perform(cursor-1);
  $("forth").onclick=()=>perform(cursor+1);
  $("formal").onclick=()=>load(data.formal);
  $("sample").onclick=()=>load(data.first);
  $("zoom").onclick=canvas.onclick=()=>{close=!close;zoom();};
  $("download").onclick=()=>{
    const a=base(), state=shown();
    const label=state==="cast"?"eye-"+eye+"-mouth-"+lip:state;
    const link=document.createElement("a");
    link.download=a.key+"-"+label+".png";
    link.href=canvas.toDataURL("image/png");
    link.click();
  };
  window.addEventListener("keydown",ev=>{
    if(ev.ctrlKey||ev.altKey||ev.metaKey||ev.isComposing) return;
    if(ev.code==="KeyP"&&!pressing){pressing=true;paint();ev.preventDefault();}
    if(ev.key==="ArrowLeft"||ev.key==="ArrowRight") {
      perform(cursor+(ev.key==="ArrowLeft"?-1:1));
      ev.preventDefault();
    }
  });
  const release=()=>{if(pressing){pressing=false;paint();}};
  window.addEventListener("keyup",ev=>{if(ev.code==="KeyP") release();});
  window.addEventListener("blur",release);
  paint();
})();
