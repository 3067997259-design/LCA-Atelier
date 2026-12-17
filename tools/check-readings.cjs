// Test generated pages without loading a model or contacting a service.
const fs=require("node:fs"),path=require("node:path"),assert=require("node:assert/strict")
const {pathToFileURL,fileURLToPath}=require("node:url")
const {chromium}=require(process.env.ATELIER_PLAYWRIGHT||"playwright")
const base=path.resolve(__dirname,"..",".local","browser");fs.mkdirSync(base,{recursive:true})
process.env.TEMP=process.env.TMP=base
const dest=fs.mkdtempSync(path.join(base,"readings-"))
console.log(dest)
const file=path.resolve(process.argv[2]),home=path.dirname(file)
const D=JSON.parse(fs.readFileSync(path.join(home,'results.json'),'utf8'))
function present(url){
 const p=fileURLToPath(url)
 assert.equal(path.resolve(p).toLowerCase().startsWith(path.resolve(home,'..').toLowerCase()+path.sep),true)
 assert.equal(fs.existsSync(p),true,p)
}
async function main(){
 const browser=await chromium.launch({headless:true,executablePath:process.env.ATELIER_BROWSER,args:['--disable-gpu']})
 try{
 const errors=[]
 const page=await browser.newPage({viewport:{width:1490,height:987},offline:true})
 const checkLinks=async()=>{
  for(let s of await page.locator('a').evaluateAll(els=>els.map(e=>e.href)))present(s)
 }
 const fits=async()=>assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
 const snap=async(name)=>{
   await page.evaluate(async()=>{
     const visible=Array.from(document.images).filter(im=>im.getClientRects().length)
     for(const im of visible) im.loading="eager"
     await Promise.all(visible.map(im=>im.decode()))
     await document.fonts.ready
     await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))
   })
   await page.screenshot({path:path.join(dest,name+'.png'),fullPage:true})
 }
 page.on('pageerror',e=>{console.error(e.message);errors.push(e.message)})
 page.on("requestfailed",r=>{if(r.failure()?.errorText!=='net::ERR_ABORTED')errors.push(r.url())})
 page.on('request',r=>{if(!r.url().startsWith('file:'))errors.push('external')})
 const el=id=>page.locator('#'+id)
 const mode=async v=>{
  await page.locator('button[data-mode="'+v+'"]').click()
  await page.waitForFunction(key=>document.getElementById('picture').dataset.ready?.endsWith('-'+key),v,{timeout:5400})
 }
 const pick=async (key)=>{
   await el('choice').selectOption(key)
   await page.waitForFunction(k=>document.getElementById('picture').dataset.ready===k+'-compare',key,{timeout:5500})
   await checkLinks()
 }
 await page.goto(pathToFileURL(file).href)
 await page.waitForFunction(()=>!!document.getElementById('picture').dataset.ready,null,{timeout:6000})
 await checkLinks();await fits()
 assert.equal(await page.locator('#choice option').count(),D.cards.length)
 await snap('desktop')
 await el('zoom').click()
 await el('outline').check()
 await el('ratio').fill('68')
 await snap('paper')
 for(let k of ['raw','result','flat','regions','diff','area','compare'])await mode(k)
 await el('next').click();await el('prev').click()
 for(let k of ['keep','review','corrected','all']){
   await el('decision').selectOption(k)
   assert.equal(await page.locator('#choice option').count(),D.cards.filter(c=>k==='all'||c.decision===k).length)
 }
 const ink=D.cards.find(c=>c.mode==="line")
 if(ink){await pick(ink.key);await mode('line')}
 const other=D.cards.find(c=>c.other)
 if(other){await pick(other.key);await mode('other')}
 for(let c of D.cards){
   for(let s of [c.api,c.raw,c.path+"result.png",c.path+"original.png",c.path+"area.png",c.path+"difference.png",c.path+"project.ora",c.path+"check.json",c.guide+"regions.png",c.guide+"flat.png"])present(new URL(s,pathToFileURL(file)))
 }
 if(D.calibration){
  const pairs=Object.keys(D.calibration.pairs)
  assert.equal(pairs.length,D.cards.filter(c=>['line','flat'].includes(c.mode)).length)
  const id=pairs.find(k=>k.startsWith("lineP"))||pairs[0]
  await pick(id);await mode("vae")
  await el("gainTab").click();await fits();await checkLinks()
  assert.equal(await el('pair').locator('option').count(),pairs.length)
  await snap("triptych")
  for(const k of pairs){
    await el("pair").selectOption(k);await checkLinks()
    assert.equal(await el("triples").getAttribute("data-key"),k)
    assert.equal(await page.locator('#families tbody .on').count(),1)
    const sources=await page.locator("#triples img").evaluateAll(els=>Promise.all(els.map(async i=>{await i.decode();return i.src})))
    assert.equal(sources.length,3)
    assert(sources[0].endsWith('/input/'+D.calibration.pairs[k].source))
    assert(sources[1].endsWith('/output/'+D.calibration.pairs[k].reconstruction))
    assert.equal(sources[2],new URL(D.cards.find(c=>c.key===k).raw,pathToFileURL(file)).href)
  }
  await el("magnify").check()
  await page.locator("#triples img").first().hover()
  const scales=await page.locator("#triples img").evaluateAll(els=>els.map(e=>e.style.transformOrigin+" "+e.style.transform))
  assert.equal(new Set(scales).size,1);assert(scales[0].includes("3.5"))
  await el('pairPrev').click();await el("pairNext").click()
  await el("pair").selectOption(id);await el("inspect").click()
  assert.equal(await el("choice").inputValue(),id)
  await page.goto(pathToFileURL(path.join(home,"gain.html")).href+"#"+id)
  assert.equal(await el("pair").inputValue(),id)
  await fits();await checkLinks();await snap("lines")
  await page.setViewportSize({width:390,height:844});await fits()
  await page.setViewportSize({width:1490,height:987})
  await page.goto(pathToFileURL(file).href)
 }
 const cup=D.cards.find(c=>c.suite==='cup'&&c.arm!=='plate')
 if(cup){
  await pick(cup.key)
  await el("outline").check()
  await mode('depth');await mode('hidden');await mode('raw');await snap('cup')
  const tea=D.cards.find(c=>c.surface?.decision==="candidate")
  if (tea) {
   await pick(tea.key);await mode('opaque')
   assert((await el("status").innerText()).includes("茶面另存候选"))
   assert((await el("edits").innerText()).includes("另存茶面候选"))
   assert.equal(await el("picture").getAttribute("data-ready"),tea.key+"-opaque")
   await checkLinks()
  }
  const held=D.cards.find(c=>c.decision==="keep"&&c.surface?.decision==="review")
  if(held){await pick(held.key);assert((await el("status").innerText()).includes("茶面待审"))}
  const plate=D.cards.find(c=>c.arm==='plate');if(plate){await pick(plate.key);assert(await el('zoom').isDisabled())}
 }
 await page.setViewportSize({width:390,height:844});await fits();await snap('mobile')
 await page.locator("button[data-tab=grid]").click();await fits()
 await page.locator("button[data-group=all]").click()
 assert.equal(await page.locator("#gallery button").count(),D.cards.length)
 await el('post').click()
 await el('seed').selectOption('1729')
 assert.equal(await page.locator('#gallery button').count(),D.cards.filter(c=>c.seed===1729).length)
 await page.locator('#gallery button').first().click()
 assert(await el('detail').isVisible())
 await page.locator("button[data-tab=audit]").click()
 await fits();await checkLinks()
 await page.setViewportSize({width:1570,height:1090})
 await page.goto(pathToFileURL(path.join(home,'evidence.html')).href);await fits();await checkLinks();await snap('audit')
 for(let group of ["main","position","ink","cups","zonly"]){
  await page.goto(pathToFileURL(path.join(home,'overview.html')).href+"#"+group)
  if(!await page.locator('button[data-group="'+group+'"]').count())continue
  await page.locator('button[data-group="'+group+'"]').click()
  await page.waitForFunction(()=>Array.from(document.querySelectorAll('#gallery img')).every(x=>x.complete&&x.naturalWidth===1024),null,{timeout:10000})
  await fits();await snap(group+"-grid")
 }
 if(D.opaque){
   const detail=path.join(home,"..",D.opaque,"index.html")
   await page.goto(pathToFileURL(detail).href);await fits();await checkLinks()
   assert.equal(await page.locator("tbody tr").count(),D.cards.filter(c=>c.surface).length)
   assert.equal(await page.locator("section img").count(),D.cards.filter(c=>c.surface?.decision==="candidate").length*2)
   await snap("surface")
   await page.setViewportSize({width:390,height:844});await fits()
   await page.setViewportSize({width:1440,height:1010})
 }
 if(D.placement){
   const placement=path.join(home,"..",D.placement,"index.html")
   await page.goto(pathToFileURL(placement).href);await fits();await checkLinks()
   assert.equal(await page.locator("section img").count(),D.moves.length*3)
   await snap("placement")
   await page.setViewportSize({width:390,height:844});await fits()
 }
 if(D.route){
  const root=path.join(home,"..",D.route), meta=JSON.parse(fs.readFileSync(path.join(root,"results.json"),"utf8"))
  await page.setViewportSize({width:1420,height:950})
  await page.goto(pathToFileURL(path.join(root,"index.html")).href)
  await fits();await checkLinks();await snap("route")
  const keys=Object.keys(meta.rows)
  assert.equal(await page.locator("#source option").count(),keys.length)
  for(let key of keys){
    await el("source").selectOption(key)
    for(let [tag,v] of Object.entries(meta.rows[key].edits)){
      await page.locator('button[data-step="'+tag+'"]').click()
      await checkLinks()
      const sources=await page.locator("article img").evaluateAll(els=>Promise.all(els.map(async i=>{await i.decode();return i.src})))
      assert(sources[0].endsWith("/cards/"+key+"/result.png"))
      assert(sources[1].endsWith("/"+key+"/"+tag+"/result.png"))
      assert((await el("coords").innerText()).includes(v.target[2]+"°"))
      if(tag==="return")assert((await el("verdict").innerText()).includes("已调回"))
    }
  }
  await page.locator('button[data-step="across"]').click()
  await el("mask").click()
  assert((await el("after").getAttribute("src")).endsWith("/area.png"))
  await snap("route-mask");await el("mask").click()
  await page.setViewportSize({width:390,height:844});await fits()
  await page.goto(pathToFileURL(path.join(root,"index.html")).href+"#"+keys.at(-1))
  assert.equal(await el("source").inputValue(),keys.at(-1))
 }
 assert.deepEqual(errors,[])
 console.log('PASS',D.cards.length,'cards, overlays, filters, links, audit, codec pairs, position routes, offline, desktop and mobile')
 }finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})

