(() => {
  const $=id=>document.getElementById(id);
  const {index,examples,count}=JSON.parse($("library").textContent);
  const canvas=$("drawing"), ctx=canvas.getContext("2d");
  const pad=n=>String(n).padStart(2,"0");
  const control=(label,action)=>{
    const b=document.createElement("button");
    b.type="button";
    b.textContent=label;
    b.addEventListener("click",action);
    return b;
  };
  const pressed=(b,on)=>b.setAttribute("aria-pressed",String(!!on));
  const names={
    "warm paper":"纸张","hair":"头发","face":"脸","eye_white":"眼白","iris":"虹膜底色",
    "ear":"耳","hand":"手","neck":"颈","blouse":"上衣","sailor":"水手领","blue_bow":"蝴蝶结",
    "tie":"领结","barrette":"发卡","hair and sunlight":"头发受光","cloth and skin contacts":"衣料与皮肤接触",
    "ribbon and neckwear":"发带与领口","collar trim":"领边","hair and clip light":"发丝与发卡亮部",
    "hair / soft depth":"发束阴影","cloth / depth":"衣料阴影","ribbon / depth":"发带阴影",
    "skin / soft contact":"接触阴影","skin / blush":"脸颊","eye / lid":"眼睑","diffuse light":"漫射光",
    "iris / construction centres":"瞳心与虹膜纹理","paper reflections":"眼中反光",
    "original studies in blue":"辅助蓝线","secondary pencil":"副笔迹","contact at blue boundaries":"蓝线附近的接触影",
    "original graphite":"原墨线","construction (off)":"原蓝线","underpainting":"底色","graphite":"原墨",
    "construction":"袖口在前","tress":"发束在前","construction in blue":"蓝线","original":"底稿",
    "down":"眼神下移","blink":"闭眼","smile":"笑眼","slight":"浅笑","voice":"说话",
    "parent":"底稿","requested edit":"眼眉变化","wash hair":"发色","wash bow":"蝴蝶结取色","wash collar":"领口取色",
    "under lids":"眼睑下方","page left":"看页首","page centre":"看页中","page right":"看页尾","quiet lids":"轻闭眼",
    "soft lids":"放松眼睑","happy lids":"笑眼","release brow":"松眉","soft cheek":"轻抬脸颊","lip air":"换气",
    "lip sigh":"松口气","lip speak":"应声","lip smile":"笑嘴","iris listen":"虹膜取色 · 听着",
    "iris page left":"虹膜取色 · 页首","iris page centre":"虹膜取色 · 页中","iris page right":"虹膜取色 · 页尾",
    "paper":"纸张","furniture":"桌椅","maquette":"轮廓","supports":"支撑位置","mouth":"嘴",
    "base · unassigned pixels":"底图剩余部分","brow0":"眉 1","brow1":"眉 2","iris0":"虹膜 1","iris1":"虹膜 2",
    "lid0":"眼睑 1","lid1":"眼睑 2","white0":"眼白 1","white1":"眼白 2",
    "maple desktop":"桌面","weight on desk":"桌面投影","far fingers support the book":"托书手指","cover and ribbon":"书皮与织带",
    "signatures":"书帖","lower spread":"展开的书页","slip cast":"纸签投影","hidden end of personal slip":"纸签被遮住的一端",
    "gap shadow from leaf":"页缝阴影","lifted leaf":"掀起的纸页","grip pressure":"接触影","supporting thumb":"托书的拇指",
    "left cuff":"左袖","right hand cast":"右手投影","index behind slip and folded fingers":"纸签后面的食指和屈指",
    "exposed end of personal slip":"纸签露出的一端","contact at lifted edge":"页边接触影","thumb pressure shadow":"拇指接触影",
    "gripping thumb":"按纸签的拇指","right cuff":"右袖","bounced light":"反光"
  };
  const label=name=>{
    const fields=name.match(/^(?:(push|loose|open) \/ )?(?:\d+ · )?(.+)$/);
    const hand={push:"压住",loose:"松指",open:"分开"}[fields[1]];
    const gloss=names[fields[2]];
    return gloss ? (hand ? hand+" · ":"")+gloss : name;
  };
  let serial=0,doc=null,example=null,active=0,visible=new Set(),solo=-1,crop=false,zoom=false;
  let current=null,now="",cache=null;
  const frame=$("frame");
  const notice=message=>{
    $("warning").hidden=!message;
    $("warning").textContent=message;
  };
  const changed=(a,b)=>{
    let count=0;
    const x=new Uint32Array(a.buffer),y=new Uint32Array(b.buffer);
    for(let i=0;i<x.length;i++) if(x[i]!==y[i])count++;
    return count;
  };
  function paint(){
    if(!doc || !current)return;
    const [x,y,w,h]=crop&&example?example.window:[0,0,doc.w,doc.h];
    canvas.width=w;canvas.height=h;
    ctx.putImageData(new ImageData(current,doc.w,doc.h),-x,-y);
    canvas.setAttribute("aria-label",$("title").textContent+" · "+now);
    pressed($("crop"),crop);
    pressed($("zoom"),zoom);
    $("zoom").textContent=zoom?"适应":"原尺寸";
    frame.classList.toggle("zoom",zoom);
    $("info").textContent=now+"　·　"+w+" × "+h;
    $("delta").textContent=solo>=0?"棋盘纹为透明区域":
      "与默认相差 "+changed(current,doc.original).toLocaleString("zh-CN")+" 像素";
  }
  function refresh(){
    const baseline=example?.states[active] || {title:"默认",on:doc.defaults};
    const same=baseline.on.length===visible.size && baseline.on.every(i=>visible.has(i));
    now=solo>=0 ? "单看 · "+label(doc.layers[solo].name) : same ? baseline.title : "临时隐藏";
    current=solo<0 && same && cache?cache:StackReader.compose(doc,solo>=0?[solo]:visible);
    $("record").textContent=(solo<0 && same)?"已核对像素":"临时查看";
    $("unsolo").hidden=solo<0;
    Array.from($("states").children).forEach((b,i)=>pressed(b,solo<0 && same && i===active));
    $("number").textContent=(solo<0?visible.size:1)+" / "+doc.layers.length+" 层";
    for(const line of $("stack").children) {
      const i=Number(line.dataset.position);
      const box=line.querySelector("input");
      box.checked=solo>=0?solo===i:visible.has(i);
      box.disabled=solo>=0 || !baseline.on.includes(i);
      const b=line.querySelector("button");
      pressed(b,solo===i);
      b.textContent=solo===i?"返回":"单看";
    }
    paint();
  }
  function choose(i){
    if(!doc)return;
    active=i;
    solo=-1;
    visible=new Set(example?.states[i].on || doc.defaults);
    cache=StackReader.compose(doc,visible);
    refresh();
  }
  function populate(){
    $("stack").replaceChildren();
    $("states").replaceChildren();
    $("title").textContent=example?.title || "本轮分层稿";
    $("filename").textContent=example?.source || doc.paths[0];
    $("caption").textContent=example?.comment ||
      "此稿按存档的初始设置显示。可以逐个隐藏已显示的图层或单独查看一层。";
    $("crop").hidden=!example;
    for (const [i,row] of (example?.states||[{title:"默认"}]).entries()) {
      const b=control(row.title,()=>choose(i));
      b.dataset.cue=String(i);
      $("states").append(b);
    }
    for(const b of $("examples").children)pressed(b,b.dataset.code===example?.code);
    for (let i=doc.layers.length-1;i>=0;i--) {
      const row=doc.layers[i], line=document.createElement("div");
      line.className="layer";line.dataset.position=String(i);
      const lab=document.createElement("label"),box=document.createElement("input");
      box.type="checkbox";
      box.addEventListener("change",()=>{
        if(box.checked)visible.add(i);
        else visible.delete(i);
        refresh();
      });
      const t=document.createElement("span");
      t.textContent=label(row.name);
      if(t.textContent!==row.name) {
        const k=document.createElement("small");k.textContent=row.name;t.append(k);
      }
      lab.append(box,t);
      const b=control("单看",()=>{solo=solo===i?-1:i;refresh();});
      b.setAttribute("aria-label","单看或返回 · "+label(row.name));
      line.append(lab,b);$("stack").append(line);
    }
    $("stack").scrollTop=0;
    choose(example?.active || 0);
    frame.scrollTo(0,0);
  }
  async function load(bytes) {
    const mark=++serial;
    frame.setAttribute("aria-busy","true");
    notice("");
    try {
      const found=await StackReader.open(await bytes(),index);
      if(mark!==serial)return;
      await StackReader.states(found,examples);
      if(mark!==serial)return;
      doc=found;
      example=examples.find(v=>v.file===doc.id);
      crop=false; zoom=false;
      populate();
      frame.dataset.source=doc.id;
    } catch(e) {
      if(mark===serial) {
        notice(e.message);
        if(!doc) {
          $("title").textContent="未能重开";
          $("info").textContent="请检查上面的说明。";
        }
      }
    } finally {
      if(mark===serial)frame.setAttribute("aria-busy","false");
    }
  }
  function loadExample(row) {
    return load(()=>{
      const raw=atob($("ora-"+row.code).textContent);
      const bytes=new Uint8Array(raw.length);
      for (let i=0;i<raw.length;i++) bytes[i]=raw.charCodeAt(i);
      return bytes;
    });
  }
  function take(file) {
    if(!file)return;
    return load(async()=>{
      if (file.size>8*1024*1024)throw new Error("此文件超过本次存档的大小范围。");
      return new Uint8Array(await file.arrayBuffer());
    });
  }
  $("count").textContent="内置 "+examples.length+" 份 · 另可拖入本轮 "+count.archives+" 份工程";
  $("pick").addEventListener("click",()=>$("file").click());
  $("file").addEventListener("change",e=>{take(e.target.files[0]);e.target.value="";});
  document.addEventListener("dragover",e=>{e.preventDefault();document.body.classList.add("dragging");});
  document.addEventListener("dragleave",e=>{if(!e.relatedTarget)document.body.classList.remove("dragging");});
  document.addEventListener("drop",e=>{
    e.preventDefault();
    document.body.classList.remove("dragging");
    if (e.dataTransfer.files.length===1)take(e.dataTransfer.files[0]);
    else notice("请一次拖入一个本轮 ORA 原件。");
  });
  for (const [i,row] of examples.entries()) {
    const b=control(row.title,()=>loadExample(row));
    b.dataset.code=row.code;
    const seq=document.createElement("b");
    seq.textContent=pad(i+1);
    b.prepend(seq);$("examples").append(b);
  }
  $("unsolo").addEventListener("click",()=>{solo=-1;refresh();});
  $("crop").addEventListener("click",()=>{if(example){crop=!crop;paint();frame.scrollTo(0,0);}});
  $("zoom").addEventListener("click",()=>{zoom=!zoom;paint();frame.scrollTo(0,0);});
  $("reset").addEventListener("click",()=>{notice("");choose(example?.active||0);});
  document.addEventListener("keydown",e=>{
    if(!doc || e.ctrlKey || e.metaKey || e.altKey)return;
    if(e.key==="Escape" && solo>=0){solo=-1;refresh();}
    if(e.key==="ArrowRight" || e.key==="ArrowLeft"){
      const total=$("states").children.length;
      if(total>1 && !zoom){e.preventDefault();choose((active+total+(e.key==="ArrowRight"?1:-1))%total);}
    }
  });
  loadExample(examples[0]);
})();
