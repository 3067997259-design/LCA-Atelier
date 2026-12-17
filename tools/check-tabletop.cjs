// Local smoke test and independent, triangulated view of the analytic study.
const assert=require('node:assert/strict')
const fs=require('node:fs'),path=require('node:path')
const {pathToFileURL}=require('node:url')
const {chromium}=require(process.env.ATELIER_PLAYWRIGHT||'playwright')
const base=path.resolve(__dirname,'..','.local','browser')
fs.mkdirSync(base,{recursive:true})
process.env.TMP=process.env.TEMP=base
const dest=fs.mkdtempSync(path.join(base,'cup-'))
console.log(dest)
const source=path.resolve(process.argv[2])
async function main(){
 const browser=await chromium.launch({executablePath:process.env.ATELIER_BROWSER,headless:true,args:['--disable-gpu']})
 try{
 const page=await browser.newPage({viewport:{width:1470,height:1010},acceptDownloads:true,offline:true})
 const errors=[]
 page.on('pageerror',e=>errors.push(e.message))
 page.on('request',r=>{if(!/^(file:|data:|blob:)/.test(r.url()))errors.push("external request")})
 await page.goto(pathToFileURL(source).href)
 const q=id=>page.locator('#'+id)
 async function settle(){await page.waitForFunction(()=>document.getElementById("board").dataset.ready&& !scheduled,null,{timeout:5500})}
 async function click(id){await q(id).click();await settle()}
 async function download(id,name){
  const file=path.join(dest,name)
  const d=page.waitForEvent('download',{timeout:5500})
  await click(id);await (await d).saveAs(file);return file
 }
 async function capture(name){await page.screenshot({path:path.join(dest,name+'.png'),fullPage:true})}
 await settle()
 await capture("studio")
 assert.match(await q("facts").textContent(),/杯底/)
 const initial=JSON.parse(fs.readFileSync(await download('save','tea.json'),'utf8'))
 assert.equal(initial.side,1)
 const obj=fs.readFileSync(await download('obj','tea.obj'),'utf8')
 assert.ok((obj.match(/^f /gm)||[]).length>3000)
 assert.doesNotMatch(obj,/NaN|Infinity/)
 for(let name of ['id','normal','z','hidden']){
   await click(name)
   await download('png',name+'.png')
 }
 await capture('hidden-studio')
 await click('id');await click('mirror');await download('png','reflected.png')
 await click('empty')
 assert.match(await q('facts').textContent(),/茶面可见0 px/)
 await click('face')
 await q('board').press('ArrowUp');await settle()
 const edited=JSON.parse(fs.readFileSync(await download('save','edited.json'),'utf8'))
 assert.equal(edited.level,0);assert.equal(edited.elevation,initial.elevation+2)
 assert.equal(edited.side,-1)
 await download('png','edited.png')
 await q('open').setInputFiles({name:'test.json',mimeType:'application/json',buffer:Buffer.from('{"side":true}')})
 await page.waitForFunction(()=>document.getElementById("notice").textContent.includes('不支持'))
 assert.deepEqual(JSON.parse(fs.readFileSync(await download("save","after.json"),'utf8')),edited)
 await q('open').setInputFiles(path.join(dest,'tea.json'))
 await page.waitForFunction(()=>document.getElementById('notice').textContent.includes('已载入'))
 await settle()
 assert.deepEqual(JSON.parse(fs.readFileSync(await download('save','restored.json'),'utf8')),initial)
 await click('reset')
 const b=await q('board').boundingBox()
 await page.mouse.move(b.x+b.width*.4,b.y+b.height*.5);await page.mouse.down()
 await page.mouse.move(b.x+b.width*.6,b.y+b.height*.4,{steps:2});await page.mouse.up();await settle()
 assert.notEqual(Number(await q('azimuth').inputValue()),0)
 await page.setViewportSize({width:390,height:844})
 await click('reset')
 assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=390))
 await capture('mobile')
 assert.deepEqual(errors,[])
 console.log("PASS controls, keyboard, mirror, orbit, export PNG/JSON/OBJ, reload, offline, 2 sizes")
 } finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})

