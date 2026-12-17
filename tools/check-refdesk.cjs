const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict')
const {pathToFileURL,fileURLToPath}=require('node:url')
const {chromium}=require(process.env.ATELIER_PLAYWRIGHT||'playwright')
const base=path.resolve(__dirname,'..','.local','browser')
fs.mkdirSync(base,{recursive:true});process.env.TEMP=process.env.TMP=base
const out=fs.mkdtempSync(path.join(base,'refdesk-'));console.log(out)
const file=path.resolve(process.argv[2])
const config=JSON.parse(fs.readFileSync(path.join(path.dirname(file),'manifest.json'),'utf8'))
async function run(){
 const browser=await chromium.launch({executablePath:process.env.ATELIER_BROWSER,headless:true,args:['--disable-gpu']})
 try{
  const page=await browser.newPage({offline:true,viewport:{width:1200,height:915}})
  page.setDefaultTimeout(5500)
  const errs=[]
  page.on('pageerror',e=>errs.push(e.message))
  page.on('request',r=>{if(!r.url().startsWith('file:')) errs.push(r.url())})
  page.on('requestfailed',r=>errs.push(r.url()))
  const click=id=>page.locator(id).click(),label=id=>page.locator(id).textContent()
  const tab=name=>click('[data-id="'+name+'"]')
  const fit=async()=>assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  const snap=async(name,selector)=>page.locator(selector).screenshot({path:path.join(out,name+'.png')})
  await page.goto(pathToFileURL(file).href)
  await page.waitForSelector('body[data-ready=yes]')
  assert.deepEqual(await page.locator('#faces canvas').evaluateAll(cs=>cs.map(c=>c.width)),[527,764,1581])
  await fit();await snap('face','#faces');await snap('desk','main');await snap('perspective','#turntest');assert((await label('#obs')).includes('288.1'))
  for(const link of await page.locator('a[href]').evaluateAll(els=>els.map(e=>e.href)))assert(fs.existsSync(fileURLToPath(link)),link)
  await tab('trial')
  if(config.previous){await click('#shot-before');await page.locator('#shot').evaluate(im=>im.decode());assert((await page.locator('#shot').getAttribute('src')).includes(config.previous))}
  for(const k of ['three','profile','warm','front','whole','pinch']){
   await click('#shot-'+k);await page.locator('#shot').evaluate(im=>im.decode())
   assert((await page.locator('#shot').getAttribute('src')).endsWith('/'+k+'.png'))
  }
  if(config.paint)await page.locator('#idea').evaluate(im=>im.decode())
  await fit();await snap('grip','#trial .grid:first-child')
  await tab('bank')
  const pix=async()=>page.locator('#plot').evaluate(c=>c.toDataURL())
  const initial=await pix()
  await page.locator('#yaw').press('Home');assert.notEqual(initial,await pix())
  await page.selectOption('#tag','');assert((await label('#count')).includes(String(config.counts.pose)))
  await page.fill('#search','81_01/132');assert.equal(await label('#name'),'81_01/132')
  await page.locator('#yaw').evaluate(el=>{el.value=54;el.dispatchEvent(new Event('input'))});await snap('pose','#bank')
  await page.fill('#search','missing_sample');assert(await page.locator('#next').isDisabled())
  for(const m of ['hands','gestures','cloth','lights','poses']){
   await page.selectOption('#mode',m);const n=await label('#name')
   await click('#next');assert.notEqual(n,await label('#name'));await click('#prev');assert.equal(n,await label('#name'))
   if(m==='gestures'){await page.selectOption('#tag','ok');assert((await label('#count')).includes('337'))}
   await fit()
  }
  await tab('art');assert.equal(await page.locator('#list .block').count(),config.counts.families);await fit()
  await page.setViewportSize({width:385,height:800})
  for(const id of ['face','bank','trial','art']){await tab(id);await fit()}
  assert.deepEqual(errs,[])
  console.log('PASS: local links, 3 registered crops, 6 views, '+(config.paint?'1 study, ':'')+'5 groups of samples, 14 illustration groups, desktop + mobile. No external calls.')
 }finally{await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1})

