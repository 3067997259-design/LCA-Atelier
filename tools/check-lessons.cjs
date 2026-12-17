const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict')
const {pathToFileURL,fileURLToPath}=require('node:url')
const {chromium}=require(process.env.ATELIER_PLAYWRIGHT||'playwright')
const base=path.resolve(__dirname,'..','.local','browser')
fs.mkdirSync(base,{recursive:true});process.env.TEMP=process.env.TMP=base
const out=fs.mkdtempSync(path.join(base,'lessons-'));console.log(out)
const file=path.resolve(process.argv[2])
async function run(){
 const browser=await chromium.launch({executablePath:process.env.ATELIER_BROWSER,headless:true,args:['--disable-gpu']})
 try{
  const page=await browser.newPage({offline:true,viewport:{width:1320,height:920}})
  page.setDefaultTimeout(4700);let errs=[]
  page.on('pageerror',e=>errs.push(e.message))
  page.on('request',r=>{if(!r.url().startsWith('file:'))errs.push(r.url())})
  page.on('requestfailed',r=>{if(r.failure().errorText!=='net::ERR_ABORTED')errs.push(r.url())})
  const click=sel=>page.locator(sel).click(),txt=sel=>page.locator(sel).textContent()
  const tab=k=>click('[data-panel="'+k+'"]')
  const fit=async()=>assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  const shot=async(sel,name)=>page.locator(sel).screenshot({path:path.join(out,name+'.png')})
  const load=async(sel='img:visible')=>page.locator(sel).evaluateAll(xs=>Promise.all(xs.map(x=>x.decode())))
  const card=async id=>{await click('#results [data-id="'+id+'"]');await load('#img');assert((await txt('#details')).includes(id))}
  await page.goto(pathToFileURL(file).href);await load();await fit()
  await shot('#trio','trio');await shot('#refsheets','ref')
  await tab('compare')
  for(let j=3;j>=1;j--){
   await click('#pick button:nth-child('+j+')');await load();await fit();await shot('#pair','pair'+j)
  }
  await page.locator('#provenance button').filter({hasText:'C16'}).click();await load('#img')
  assert.equal(await page.locator('#refs button').count(),5)
  for(let i=1;i<=5;i++){await click('#refs button:nth-child('+i+')');await load('#img');assert((await txt('#source')).includes(String([102,103,103,104,104][i-1])))}
  await click('#hide');assert(await page.locator('#marks').isHidden())
  await click('#samples button:nth-child(4)');assert((await txt('#message')).includes('杯把'))
  await card('P063-3');await click('#samples button:nth-child(3)');await card('P065-3');assert.equal(await page.locator('#marks .dot').count(),3);await fit();await shot('#books','library')
  await click('#samples button:nth-child(5)');await card('K04');assert((await txt('#details')).includes('反例'))
  for(let [key,n] of Object.entries({all:134,pose:58,cloth:22,rule:29,design:22,negative:3})){
   await page.selectOption('#kind',key);await load('#img');assert.equal(await page.locator('#results button').count(),n)
  }
  await page.fill('#q','一手握杯');await page.locator('#q').press('Enter');assert(await page.locator('#card').isHidden())
  await page.fill('#q','穿灯笼袖一手拢发，侧面坐在椅子上');await page.locator('#q').press('Enter');await card('K32')
  for(const link of await page.locator('a[href]').evaluateAll(els=>els.map(e=>e.href)))assert(fs.existsSync(fileURLToPath(link)),link)
  await page.setViewportSize({width:383,height:835})
  for(let section of ['about','compare','works','books']){await tab(section);await load();await fit()}
  assert.deepEqual(errs,[])
  console.log('PASS paired images, card links, 5 study views, region toggles, 134 records, negatives, compound and zero results, mobile fit, no network')
 }finally{await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1})
