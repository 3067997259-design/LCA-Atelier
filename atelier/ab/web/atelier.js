"use strict";
(() => {
  const record = JSON.parse(document.getElementById("record").textContent);
  const get = id => document.getElementById(id);
  const all = (sel, root = document) => [...root.querySelectorAll(sel)];
  const switcher = get("reveal");
  let show = false;
  const modes = new Map();
  const expanded = new Map();
  const make = (tag, klass, value) => {
    const n = document.createElement(tag);
    if (klass) n.className = klass;
    if (value !== undefined && value !== null) n.textContent = value;
    return n;
  };
  const control = (label, fn, klass) => {
    const b = make("button", klass, label);
    b.type = "button";
    b.addEventListener("click", fn);
    return b;
  };
  const link = (label, url) => {
    const a = make("a", "", label);
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener";
    return a;
  };
  function links(files) {
    const row = make("div", "files");
    Object.entries(files || {}).forEach(([name,url]) => row.append(link(name,url)));
    return row;
  }
  const picture = (url, label, eager) => {
    const img = make("img");
    img.loading = eager ? "eager" : "lazy";
    img.decoding = "async";
    const size = record.sizes?.[url];
    if (size) {
      img.width = size[0];
      img.height = size[1];
    }
    img.src = url;
    img.alt = label;
    return img;
  };
  let lightItems = [], focusIndex = 0;
  const light = get("light"), zoom = get("zoomed"), area = light.querySelector(".zoom-area");
  const scaleBtn = light.querySelector('[data-act="scale"]');
  const compareBtn = light.querySelector('[data-act="original"]');
  let pressedByKey=false;
  function original(use) {
    const target=lightItems[focusIndex];
    if (!target) return;
    const on=!!(use && target.dataset.base);
    zoom.src=on ? target.dataset.base : target.src;
    zoom.alt=on ? "原图" : target.alt;
    compareBtn.setAttribute("aria-pressed",String(on));
    compareBtn.textContent=on ? "返回此稿" : "对照原图";
    get("openfile").href=zoom.src;
    get("lightlabel").textContent=(focusIndex+1)+" / "+lightItems.length+"　"+(on?"原图 ↑ ":"")+target.alt;
  }
  function fit(actual) {
    area.classList.toggle("actual", actual);
    scaleBtn.textContent = actual ? "适应窗口" : "原尺寸";
    area.scrollTo(0,0);
  }
  function display(index, reset = true) {
    focusIndex = (index + lightItems.length) % lightItems.length;
    const img = lightItems[focusIndex];
    compareBtn.hidden=!img.dataset.base;
    pressedByKey=false;
    original(false);
    all('[data-act="next"],[data-act="prev"]',light).forEach(b => { b.disabled = lightItems.length < 2; });
    if (reset) fit(false);
  }
  function zoomButton(url,label,klass,eager = false) {
    const img = picture(url,label,eager);
    const button = control("",() => {
      const scope = img.closest(".gallery,.big,.entry,section");
      lightItems = all(".frame img,.singleview img",scope).filter(i => i.getClientRects().length);
      display(lightItems.indexOf(img));
      light.showModal();
    },klass);
    button.setAttribute("aria-label","查看大图　"+label);
    button.append(img);
    return button;
  }
  light.addEventListener("click", e => {
    const action = e.target.dataset.act;
    if (action === "prev") display(focusIndex - 1, false);
    if (action === "next") display(focusIndex + 1, false);
    if (action === "scale") fit(!area.classList.contains("actual"));
    if (action === "original") original(compareBtn.getAttribute("aria-pressed")!=="true");
    if (action === "dismiss" || e.target === light) light.close();
  });
  light.addEventListener("keydown", e => {
    if (e.code==="KeyP" && !e.repeat && !compareBtn.hidden && !e.ctrlKey && !e.altKey && !e.metaKey) {
      pressedByKey=compareBtn.getAttribute("aria-pressed")==="false";
      original(true);
    }
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      display(focusIndex + (e.key === "ArrowLeft" ? -1 : 1), false);
    }
  });
  function releaseOriginal() {
    if (pressedByKey)original(false);
    pressedByKey=false;
  }
  light.addEventListener("keyup",e => { if(e.code==="KeyP")releaseOriginal(); });
  window.addEventListener("blur",releaseOriginal);
  light.addEventListener("close",()=>{pressedByKey=false;});
  function frame(c, mode, isBig, eager) {
    const f = make("figure",isBig ? "big" : "plate");
    const value = c.views && c.views[mode];
    const src = value || c.src;
    const title = show ? (c.title || c.code) : (c.blind || c.code || c.title);
    const status = show && mode && mode !== "成稿" ? (value ? mode : "此格无该层，显示原格") : "";
    const hint = status ? title+" · "+status : title;
    const img = zoomButton(src,hint,isBig ? "singleview" : "frame", eager);
    if(c.baselines) {
      const base=c.baselines[value ? mode : "成稿"];
      if (base) img.querySelector("img").dataset.base=base;
    }
    if (c.ratio) img.style.setProperty("--ratio",c.ratio);
    const body = make("figcaption");
    const label = make("div","label");
    label.append(make("b","",hint));
    if (c.code && c.code !== title) label.append(make("i","",c.code));
    if (show && c.tag) label.append(make("span","tag "+(c.tone||""),c.tag));
    body.append(label);
    if (c.note && show) body.append(make("p","memo",c.note));
    if (c.caption) body.append(make("p","memo",c.caption));
    if (show && c.files) body.append(links(c.files));
    f.append(img,body);
    return f;
  }
  function choices(label,values,selected,callback) {
    const row = make("div","buttons");
    if (label) row.append(make("b","",label));
    for (const v of values) {
      const b = control(v, () => {
        all("button",row).forEach(x => x.setAttribute("aria-pressed", x===b ? "true" : "false"));
        callback(v);
      });
      b.setAttribute("aria-pressed", v===selected ? "true" : "false");
      row.append(b);
    }
    return row;
  }
  function plates(block) {
    const root = make("div", "plates");
    const nav = make("div","boardbar");
    const grid = make("div","gallery imagegrid");
    const n = block.cols || Math.min(block.cards.length,3);
    grid.style.setProperty("--n",n);
    grid.dataset.cols = n;
    const pref = modes.get(block.name) || {size:"适应", mode:"成稿"};
    const update = () => {
      grid.dataset.size = ({"缩图":"small","原尺寸":"actual"})[pref.size] || "fit";
      grid.replaceChildren(...block.cards.map(c => frame(c,show ? pref.mode : "成稿",false,block.eager)));
      modes.set(block.name,pref);
    };
    const variations = [...new Set(block.cards.flatMap(c => Object.keys(c.views || {})))];
    if (show && variations.length) nav.append(choices("查看",["成稿",...variations],pref.mode,v => {pref.mode=v;update();}));
    if (block.resize) nav.append(choices("",["适应","缩图","原尺寸"],pref.size,v => {pref.size=v;update();}));
    if (nav.childElementCount) root.append(nav);
    update();
    root.append(grid);
    return root;
  }
  function slider(b) {
    const wrap=make("div","comparison"), content=make("div","overlay");
    const range=make("input");
    range.type="range";
    range.setAttribute("aria-label",b.left+"与"+b.right+"的分界位置");
    range.min=0;
    range.max=100;
    range.value=50;
    range.addEventListener("input",() => content.style.setProperty("--cut",range.value+"%"));
    const second=picture(b.b,b.right);
    second.className="second";
    content.append(picture(b.a,b.left),second,make("span","rule"),range);
    const row=make("div","ends");
    row.append(make("span","",b.left),make("span","","拖动分界线"),make("span","",b.right));
    wrap.append(content,row);
    return wrap;
  }
  function distance(block) {
    const root=make("div","distance"), tools=make("div","distance-tools");
    const select=make("select"), pairs=make("div","distance-view");
    const top=make("div","distance-top"), sizes=block.heights.map(n=>String(n)+" px");
    const readout=make("output","distance-readout");
    const prev=control("上一对",()=>choose(-1));
    const next=control("下一对",()=>choose(1));
    select.setAttribute("aria-label","挑一对画面");
    let group;
    block.items.forEach((v,i)=>{
      const key=v.id.split("/");
      const category=i<block.favourites?"先看这几对":({
        formal:"正式编辑试验",angle:"斜脸 · 原角度",study:"桃子 · 后续尝试",
        revised:"修订稿 · "+key[1]
      })[key[0]];
      if(!group || group.label!==category) {
        group=make("optgroup");
        group.label=category;
        select.append(group);
      }
      const option=make("option","",v.title);
      option.value=String(i);
      group.append(option);
    });
    const view=make("div","distance-slot");
    view.tabIndex=0;
    view.setAttribute("aria-label","原比例显示，超出时可横向滚动");
    const shot=control("",()=>swap(),"distance-paper");
    const hint=make("div","distance-note");
    const note=make("span");
    const one=make("b","","第一张"), two=make("b","","第二张");
    const position=make("span");
    const change=control("切换前后",()=>swap());
    const files=make("span","files");
    let height=2,index=0,mode="原位",which=1;
    function choose(step) {
      index=(index+step+block.items.length)%block.items.length;
      select.value=String(index);
      which=1;
      render();
    }
    function swap() {
      if(mode==="并排") {
        row.querySelector("button").click();
        return;
      }
      which=1-which;
      display();
    }
    function display() {
      shot.querySelectorAll("img").forEach((img,i)=>img.hidden=mode==="原位" && i!==which);
      one.hidden=mode==="原位"&&which===1;
      two.hidden=mode==="原位"&&which===0;
      change.textContent=mode==="并排"?"原位对照":(which?"换回第一张":"切到第二张");
      shot.setAttribute("aria-label",change.textContent);
    }
    function center() {
      const both=shot.querySelectorAll("img");
      if(mode==="并排")position.textContent=(both[1].offsetTop>both[0].offsetTop?"按上下顺序":"按左右顺序");
      else position.textContent="点图换一张";
      view.scrollLeft=Math.max(0,(view.scrollWidth-view.clientWidth)/2);
    }
    function render() {
      const v=block.items[index];
      shot.replaceChildren();
      for(const [src,caption] of [[v.a,"第一张"],[v.b,"第二张"]]){
        const pic=picture(src,caption+" · "+v.title);
        pic.style.height=sizes[height].replace(" ","");
        pic.addEventListener("load",center,{once:true});
        shot.append(pic);
      }
      note.textContent=(index+1)+" / "+block.items.length;
      files.replaceChildren(link("第一张原图",v.a),link("第二张原图",v.b));
      pairs.dataset.mode=mode;
      const [n8,n16,n32,peak]=v.series.area[height];
      const checked=v.series.lanczos[height][1];
      readout.textContent="面积平均　差 ≥ 8 级 "+n8+" 像素　·　≥ 16 级 "+n16+"　·　≥ 32 级 "+n32+"　·　最大 "+peak+" 级。换用 Lanczos 缩小，≥ 16 级有 "+checked+" 个。";
      display();
      requestAnimationFrame(center);
    }
    select.addEventListener("change",()=>{ index=Number(select.value);which=1;render(); });
    const row=choices("",["原位","并排"],mode,v=>{mode=v;render();});
    const size=choices("画面高",sizes,sizes[height],s=>{height=sizes.indexOf(s);render();});
    const buttons=make("div","buttons");
    buttons.append(prev,next,note);
    top.append(select,buttons);
    tools.append(size,row,change);
    hint.append(one,two,position);
    view.append(shot);
    pairs.append(hint,view);
    root.append(top,tools,pairs,files,readout);
    render();
    return root;
  }
  function table(block) {
    const wrap=make("div","ledger");
    wrap.setAttribute("tabindex","0");
    wrap.setAttribute("aria-label", block.label || "数据表格");
    const tbl=make("table");
    const head=make("thead"),headRow=make("tr");
    block.cols.forEach(k=>headRow.append(make("th","",k)));
    head.append(headRow);
    const body=make("tbody");
    block.rows.forEach(row=>{
      const tr=make("tr");
      row.forEach(v=>{
        const td=make("td");
        if(v && typeof v==="object") {
          if (v.url) td.append(link(v.title,v.url));
          else td.append(links(v.files));
        } else td.textContent=v ?? "—";
        tr.append(td);
      });
      body.append(tr);
    });
    tbl.append(head,body);
    wrap.append(tbl);
    return wrap;
  }
  function node(b) {
    if((b.after && !show) || (b.before && show)) return null;
    if(typeof b === "string") return make("p","",b);
    let d;
    const group=(kind,attr="div")=>{
      const box=make(attr,kind);
      fill(box,b.items);
      return box;
    };
    switch(b.type) {
      case "distance": return distance(b);
      case "table": return table(b);
      case "stats":
        d=make("div","stats");
        b.rows.forEach(([v,k])=>{
          const x=make("div");
          x.append(make("b","",v),make("p","",k));
          d.append(x);
        });
        return d;
      case "text": return make("p",b.style || "subtle",b.text);
      case "files": return links(b.files);
      case "callout":
        d=make("div","endorse "+(b.warn ? "caution" : ""));
        if(b.title)d.append(make("strong","",b.title));
        d.append(make("p","",b.text));
        return d;
      case "stack": return group("notes");
      case "duo": return group("duo");
      case "spread":return group("spread");
      case "heading":
        d=make("div","entry");
        d.append(make("h3","",b.title));
        if(b.text)d.append(make("p","",b.text));
        return d;
      case "big": return frame(b.card,"",true);
      case "plate": return plates(b);
      case "compare":return slider(b);
      case "detail":
        d=make("details");
        d.open=expanded.has(b.name) ? expanded.get(b.name) : !!b.open;
        d.append(make("summary","",b.title));
        fill(d,b.items);
        d.addEventListener("toggle",()=>expanded.set(b.name,d.open));
        return d;
      case "list":
        d=make("div","notes");
        const ul=make("ul");
        b.items.forEach(v=>ul.append(make("li","",v)));
        d.append(ul);
        return d;
      default: throw new Error("Unknown content block "+b.type);
    }
  }
  function fill(parent, blocks) {
    for (const b of blocks || []) {
      const child=node(b);
      if(child)parent.append(child);
    }
  }
  function section(s) {
    const parent=make("section");
    parent.id=s.id;
    parent.append(make("p","eyebrow",s.kicker),make("h2","",s.title));
    if(s.intro)parent.append(make("p","sub",s.intro));
    fill(parent,s.items);
    if (show) {
      const titles = all(":scope > .entry", parent);
      const list = make("div","section-jumps");
      list.setAttribute("aria-label",s.title+" 分节");
      for (const [i, heading] of titles.entries()) {
        heading.id = "review-" + parent.id + "-" + (i+1);
        const a = make("a","",heading.querySelector("h3").textContent);
        a.href = "#" + heading.id;
        list.append(a);
      }
      if (titles.length > 1) parent.querySelector(".sub,h2:last-child")?.after(list);
    }
    return parent;
  }
  function current() {
    const views=all("main>section,#sections>section");
    return views.reduce((k,v)=>v.getBoundingClientRect().top<=108 ? v : k, views[0]);
  }
  function navredraw() {
    const target=current();
    all("nav a").forEach(a=>a.classList.toggle("active",a.hash==="#"+target.id));
  }
  function redraw() {
    document.body.classList.toggle("unmasked",show);
    switcher.setAttribute("aria-pressed",String(show));
    switcher.textContent=show ? "回到无标签看图" : "揭晓方法与复盘";
    get("intro").textContent=show ? record.reveal_intro : record.intro;
    const base=get("opening"),verdict=get("verdict"), log=get("log");
    base.replaceChildren();
    verdict.replaceChildren();
    log.replaceChildren();
    fill(base, record.opening);
    if (show)fill(verdict,record.verdict);
    get("sections").replaceChildren(...record.sections.map(section));
    log.append(make("p","eyebrow","07  /  ARCHIVE"),make("h2","","复核与存档"));
    fill(log,record.log);
    navredraw();
  }
  switcher.addEventListener("click",()=>{
    const src=current().id;
    const y=window.scrollY;
    show=!show;
    redraw();
    if(y>160 && src!=="start")get(src).scrollIntoView({block:"start"});
    else window.scrollTo(0,0);
  });
  window.addEventListener("scroll",navredraw,{passive:true});
  function route() {
    const key=location.hash.slice(1);
    if ((key==="review" || key.startsWith("review-")) && !show) {
      show=true;redraw();
    }
    if (key==="review") window.scrollTo(0,0);
    else if (key) {
      const target=get(key);
      if (target)target.scrollIntoView({block:"start"});
    }
  }
  redraw();
  route();
  window.addEventListener("hashchange",route);
})();
