"use strict";
// Local trial files only. Never accept an unknown digest. The source archive is
// read in memory and no paths inside the archive are opened on the computer.
const StackReader = (() => {
  const guard = (cond, what) => { if (!cond) throw new Error(what); };
  const text = a => new TextDecoder("utf-8", {fatal:true}).decode(a);
  async function hash(buffer) {
    guard(globalThis.crypto?.subtle, "请用支持本地文件校验的新版 Edge 或 Chrome 打开。");
    const digest = await crypto.subtle.digest("SHA-256",buffer);
    return Array.from(new Uint8Array(digest), n => n.toString(16).padStart(2,"0")).join("");
  }
  function unzip(raw) {
    const view = new DataView(raw.buffer,raw.byteOffset,raw.byteLength);
    const u16 = n => view.getUint16(n,true), u32 = n => view.getUint32(n,true);
    const chunks = new Map();
    let ptr = 0;
    while (ptr+30 <= raw.length && u32(ptr) === 0x04034b50) {
      guard(u16(ptr+6)===0 && u16(ptr+8)===0 && u32(ptr+18)===u32(ptr+22),
        "只支持本轮未压缩的 ORA 归档。");
      const nameEnd = ptr+30+u16(ptr+26), offset = nameEnd+u16(ptr+28);
      const end = offset+u32(ptr+18);
      guard(end<=raw.length && end>offset && chunks.size<40, "ORA 条目损坏。");
      const name = text(raw.subarray(ptr+30,nameEnd));
      guard(!chunks.has(name), "ORA 同名条目。");
      chunks.set(name,raw.subarray(offset,end));
      ptr=end;
    }
    guard(ptr+4<=raw.length && u32(ptr)===0x02014b50 &&
      text(chunks.get("mimetype"))==="image/openraster" && chunks.has("stack.xml"), "不是本轮的分层文件。");
    return chunks;
  }
  function paeth(a,b,c) {
    const aa=Math.abs(b-c), bb=Math.abs(a-c), cc=Math.abs(a+b-c-c);
    return (aa<=bb && aa<=cc) ? a : bb<=cc ? b : c;
  }
  async function png(data,w,h) {
    // Avoid premultiplication by the browser. RGB in pixels with alpha 0
    // must survive the layer comparison as well.
    guard(typeof DecompressionStream==="function", "请使用支持 DecompressionStream 的新版浏览器。");
    const view = new DataView(data.buffer,data.byteOffset,data.byteLength);
    const u32 = n => view.getUint32(n);
    guard(u32(0)===0x89504e47 && u32(4)===0x0d0a1a0a &&
      u32(12)===0x49484452 && u32(16)===w && u32(20)===h &&
      u32(24)===0x08060000 && data[28]===0, "层的格式或尺寸不符。");
    const pieces=[];
    for(let i=8; i+12<=data.length;) {
      const size=u32(i), tag=u32(i+4);
      guard(i+12+size<=data.length,"PNG 越界。");
      if (tag===0x49444154) pieces.push(data.subarray(i+8,i+8+size));
      if (tag===0x49454e44) break;
      i+=12+size;
    }
    const stream=new Blob(pieces).stream().pipeThrough(new DecompressionStream("deflate"));
    const raw=new Uint8Array(await new Response(stream).arrayBuffer());
    const stride=w*4, pixels=new Uint8Array(stride*h);
    guard(raw.length===(stride+1)*h, "PNG 行数错误。");
    let pos=0, out=0;
    for (let y=0; y<h; y++) {
      const mode=raw[pos++];
      guard(mode<=4, "PNG 行编码错误。");
      if(mode===0){
        pixels.set(raw.subarray(pos,pos+stride),out);
        pos+=stride;out+=stride;
        continue;
      }
      for(let x=0; x<stride; x++,pos++,out++){
        const a=x>=4?pixels[out-4]:0;
        const b=y?pixels[out-stride]:0;
        const c=y && x>=4 ? pixels[out-stride-4]:0;
        const delta=mode===1?a:mode===2?b:mode===3?(a+b)>>>1:paeth(a,b,c);
        pixels[out]=(raw[pos]+delta)&255;
      }
    }
    return pixels;
  }
  async function open(raw,table) {
    guard(raw.length>0 && raw.length<=8*1024*1024,"文件过大或为空。仅限本轮原件。");
    const id=await hash(raw);
    const entry=table[id];
    guard(entry && raw.length===entry.meta.length, "这份文件与本轮存档不一致。当前画面不会改变。");
    const files=unzip(raw);
    const xml=new DOMParser().parseFromString(text(files.get("stack.xml")),"application/xml");
    const root=xml.documentElement, meta=entry.meta;
    const w=Number(root.getAttribute("w")),h=Number(root.getAttribute("h"));
    guard(root.tagName==="image" && w===meta.size[0] && h===meta.size[1] &&
      root.children.length===1 && root.firstElementChild.tagName==="stack", "画布尺寸不符。");
    const elems=Array.from(root.firstElementChild.children).reverse();
    guard(elems.length===meta.layers.length && elems.length>0 && elems.length<=32, "图层数不符。");
    const layers=[];
    for (const [i,node] of elems.entries()) {
      const get=k=>node.getAttribute(k);
      const name=get("name"),src=get("src");
      const x=Number(get("x")),y=Number(get("y"));
      const visible=get("visibility")==="visible";
      const [expected,box,show,digest]=meta.layers[i];
      guard(node.tagName==="layer" && files.has(src) && /^data\/layer\d+\.png$/.test(src) &&
        get("composite-op")==="svg:src-over" && Number(get("opacity"))===1,
        "发现不支持的图层。");
      guard(name===expected && x===box[0] && y===box[1] && visible===show &&
        x>=0 && y>=0 && box[2]<=w && box[3]<=h, "图层顺序、覆盖范围或初始开关变化。");
      const pixels=await png(files.get(src),box[2]-x,box[3]-y);
      guard(await hash(pixels)===digest,"图层校验未通过 · "+name);
      layers.push({name,box,visible,pixels});
    }
    // Neither mergedimage.png nor the gallery PNG is a rendering input.
    const doc={id,w,h,layers,paths:entry.paths};
    doc.defaults=layers.flatMap((v,i)=>v.visible?[i]:[]);
    doc.original=compose(doc,doc.defaults);
    const actual=await hash(doc.original);
    guard(actual===meta.merged,"独立合成与存档不符 · "+entry.paths[0]+" · "+actual.slice(0,16));
    return doc;
  }
  const div255=x=>(x+(x>>>8))>>>8;
  function paste(dest,stride,layer) {
    // Straight-alpha source over. Use extra bits for the colour weights
    // so 8-bit intermediate rounding agrees with the reference compositor.
    const [x0,y0,x1,y1]=layer.box;
    const src=layer.pixels;
    let i=0;
    for (let y=y0; y<y1; y++) {
      let j=(y*stride+x0)*4;
      for (let x=x0; x<x1; x++,i+=4,j+=4) {
        const a=src[i+3];
        if (!a)continue;
        const b=dest[j+3];
        if (a===255 || !b) {
          dest[j]=src[i];dest[j+1]=src[i+1];dest[j+2]=src[i+2];dest[j+3]=a;
          continue;
        }
        const alpha=a*255+b*(255-a);
        const top=Math.floor(a*255*255*128/alpha), under=255*128-top;
        for (let n=0;n<3;n++) dest[j+n]=div255(src[i+n]*top+dest[j+n]*under+16384)>>>7;
        dest[j+3]=div255(alpha+128);
      }
    }
  }
  function compose(doc,ids) {
    const output=new Uint8ClampedArray(doc.w*doc.h*4);
    const on=new Set(ids);
    doc.layers.forEach((layer,i)=>{if(on.has(i)) paste(output,doc.w,layer);});
    return output;
  }
  async function states(doc,examples) {
    const selection=examples.find(x=>x.file===doc.id);
    if (!selection) return 0;
    for (const s of selection.states) {
      const visible=compose(doc,s.on);
      guard(await hash(visible)===s.hash,selection.title+" · "+s.title+" 的重放与存档不符。");
    }
    return selection.states.length;
  }
  return Object.freeze({open,compose,hash,states});
})();
