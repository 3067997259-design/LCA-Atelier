const fs = require('node:fs')
const path = require('node:path')
const assert = require('node:assert/strict')
const { pathToFileURL, fileURLToPath } = require('node:url')
const { chromium } = require(process.env.ATELIER_PLAYWRIGHT || 'playwright')
const input = path.resolve(process.argv[2])
const base = path.resolve(__dirname,'..','.local','browser')
fs.mkdirSync(base,{recursive:true})
process.env.TEMP=process.env.TMP=base
const out=fs.mkdtempSync(path.join(base,'addendum-'))
console.log(out)
async function main() {
 const browser=await chromium.launch({headless:true,executablePath:process.env.ATELIER_BROWSER,args:['--disable-gpu']})
 try{
 const errors=[]
 const page=await browser.newPage({offline:true,viewport:{width:1150,height:890}})
 page.on("pageerror",e=>errors.push(e.message))
 page.on("request",r=>{if(!r.url().startsWith("file:"))errors.push(r.url())})
 await page.goto(pathToFileURL(input).href)
 for(const url of await page.locator("a").evaluateAll(els=>els.map(e=>e.href)))assert(fs.existsSync(fileURLToPath(url)))
 const sizes=await page.locator("img").evaluateAll(els=>Promise.all(els.map(async im=>{await im.decode();return im.naturalWidth})))
 assert.deepEqual(sizes,[1024,1024,1024,1024])
 await page.screenshot({path:path.join(out,"controls.png"),fullPage:true})
 await page.setViewportSize({width:390,height:844})
 assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
 assert.deepEqual(errors,[])
 console.log("PASS pair receipts, 4 images, local links, offline, narrow view")
 }finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})

