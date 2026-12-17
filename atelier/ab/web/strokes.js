"use strict";
(() => {
  const $ = id=>document.getElementById(id);
  const views=JSON.parse($("dossier").textContent);
  const images={};
  const scale=22, dx=64, dy=24;
  let name="desk", mode="diff", x0=0, y0=0, active=false;
  const describe = {plain:"原图", old:"旧分层", diff:"差异", new:"建议"};
  function box(ctx,x,y,w,h,c,dashes) {
    ctx.save();
    ctx.strokeStyle=c;
    ctx.lineWidth=2;
    if(dashes) ctx.setLineDash([10,7]);
    ctx.strokeRect(x,y,w,h);
    ctx.restore();
  }
  function mark(ctx,list,type) {
    const color={unchanged:"#16665e",reject:"#b72e27",recover:"#084fbb"}[type];
    for(const [u,v] of list) {
      let x=(u-x0)*scale,y=(v-y0)*scale;
      ctx.save();
      ctx.fillStyle=color;
      ctx.globalAlpha=.76;
      ctx.fillRect(x+1,y+1,scale-2,scale-2);
      ctx.restore();
      if(type!=="unchanged") {
        ctx.save();
        ctx.strokeStyle="white";
        ctx.lineWidth=2.6;
        ctx.lineCap="round";
        ctx.translate(x+scale/2,y+scale/2);
        if (type==="reject")ctx.rotate(Math.PI/4);
        ctx.beginPath();
        ctx.moveTo(-5.5,0);ctx.lineTo(5.5,0);
        ctx.moveTo(0,-5.5);ctx.lineTo(0,5.5);ctx.stroke();
        ctx.restore();
      }
    }
  }
  function paint() {
    if(!active)return;
    const q=views[name];
    const img=images[name];
    const [a,b,w,h]=q.extent;
    x0=Math.floor(a+(w-dx)/2);
    y0=Math.floor(b+(h-dy)/2);
    const n=$("near").getContext("2d"), z=$("zoom").getContext("2d");
    n.drawImage(img,0,0,600,600);
    box(n,2*x0-2,2*y0-2,dx*2+4,dy*2+4,"#fffefa",false);
    box(n,2*x0,2*y0,dx*2,dy*2,"#124f52",false);
    z.imageSmoothingEnabled=false;
    z.drawImage(img,x0,y0,dx,dy,0,0,dx*scale,dy*scale);
    const [x,y,ww,hh]=q.region;
    if(mode!=="plain"){
      box(z,(x-x0)*scale,(y-y0)*scale,ww*scale,hh*scale,"#8f705a",true);
      if(mode==="old"||mode==="new") {
        mark(z,[...q.unchanged,...q[mode==="old"?"reject":"recover"]],"unchanged");
      } else {
        for(const t of ["unchanged","reject","recover"])mark(z,q[t],t);
      }
    }
    for (let group of ["mode","camera"]) {
      $(group).querySelectorAll("button").forEach(el=>el.setAttribute("aria-pressed",
        String(el.dataset.id===(group==="mode"?mode:name))));
    }
    const desk=name==="desk";
    $("counts").textContent=(desk?"写字":"正面")+"　/　"+describe[mode]+"　·　旧分层 "+q.earlier+"　建议 "+q.proposed+" 像素";
    $("outcome").textContent=desk?"移出左下角的 4 个下颌像素，找回画面左侧那点短短的嘴角，共 2 个像素。":"正面作为对照。两小段笔迹都在范围内，27 个像素的归属完全一致。";
    $("cause").textContent=desk?"如果先把范围裁小，下颌只剩 4 个相连的点，刚好被当成一小段嘴。沿原图往外找，它其实连着 3,724 个像素构成的大片线条。另一端真正的短笔只有两个点，被最小面积的条件筛掉了。":"两段唇线分别占 9 和 18 个像素。先找完整笔迹，再判断它们是否属于嘴，结果和原来的方法相同。这张画没有出现下颌蹭进搜索范围的问题。";
    $("check").textContent=desk?"四张改眼神的稿子里，这一带的笔迹都原样保留。每次重新根据双眼推算嘴的位置，其中一张会找不到嘴。复用原有机位的位置，四张都能提取相同的 19 个像素。":"四张改眼神的稿子里，无论每次从双眼推算，还是直接复用原机位的位置，嘴的分区都没变。能复用的是这张对准的底稿，换一个机位需要重新检查。";
    $("locator").textContent="移动到放大图上查看原图坐标";
  }
  for (const id of ["camera","mode"]) {
    $(id).addEventListener("click",event=>{
      const b=event.target.closest("button[data-id]");
      if(!b)return;
      if(id==="camera")name=b.dataset.id;else mode=b.dataset.id;
      paint();
    });
  }
  function locate(e) {
    if(!active)return;
    const r=$("zoom").getBoundingClientRect();
    const x=x0+Math.floor(dx*(e.clientX-r.left-1)/(r.width-2));
    const y=y0+Math.floor(dy*(e.clientY-r.top-1)/(r.height-2));
    const labels={unchanged:"保留",reject:"从嘴层移出",recover:"补入嘴层"};
    const k=Object.keys(labels).find(p=>views[name][p].some(([a,b])=>a===x&&b===y));
    $("locator").textContent="原图 ("+x+", "+y+")　"+(k?labels[k]:"不属于两版的嘴层");
  }
  $("zoom").addEventListener("pointermove",locate);
  $("zoom").addEventListener("click",locate);
  Promise.all(Object.entries(views).map(async ([id,item])=>{
    const im=new Image();
    im.src=item.data;
    await im.decode();
    if(im.width!==300||im.height!==300)throw Error("裁切大小改变");
    images[id]=im;
  })).then(()=>{active=true;paint();}).catch(()=>{$("outcome").textContent="原图解码失败，请重新打开完整文件。";});
})();
