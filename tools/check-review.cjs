// Optional headless integration test. Uses an existing Playwright install and browser.
const assert = require('node:assert/strict')
const { pathToFileURL } = require('node:url')
const path = require('node:path')
const fs = require('node:fs')
const { chromium } = require(process.env.ATELIER_PLAYWRIGHT || 'playwright')
const input = path.resolve(process.argv[2])
const base = path.resolve(__dirname,'..','.local','browser')
fs.mkdirSync(base,{recursive:true})
process.env.TEMP=process.env.TMP=base
async function check() {
 const browser=await chromium.launch({executablePath:process.env.ATELIER_BROWSER,headless:true})
 try {
  const page=await browser.newPage()
  const issues=[]
  page.on('pageerror', e=>issues.push(e.message))
  page.on('requestfailed',r=>issues.push(r.url()))
  await page.route(/^https?:/,route=>route.abort())
  await page.goto(pathToFileURL(input).href)
  for (const [w,h] of [[1280,880],[390,844]]) {
   await page.setViewportSize({width:w,height:h})
   for(let i=0;i<4;i++) {
    await page.locator('nav button').nth(i).click()
    const size=await page.evaluate(async()=>{await Promise.all([...document.images].map(i=>i.decode()))
      return [document.getElementById('edit').naturalWidth,document.documentElement.scrollWidth]})
    assert.equal(size[0],i<2?1254:512)
    assert.ok(size[1]<=w)
    assert.equal(await page.locator('#ora').isVisible(),i<2)
   }
   await page.locator('nav button').first().click()
   await page.locator('#zoom').click()
   await page.locator('input').press('Home')
   assert.equal(await page.locator('input').inputValue(),'0')
   await page.locator('input').press('End')
   assert.equal(await page.locator('input').inputValue(),'100')
   await page.locator('input').evaluate(e=>{e.value=64;e.dispatchEvent(new Event('input'))})
   if(w===1280) {
    await page.locator('#zoom').click()
    await page.screenshot({path:path.join(base,'desktop.png'),fullPage:true})
   }else await page.screenshot({path:path.join(base,'mobile.png'),fullPage:true})
  }
  assert.deepEqual(issues,[])
  console.log('PASS 4 modes, 2 viewports, slider, zoom, asset loading, no external requests')
 } finally {await browser.close()}
}
check().catch(e=>{console.error(e);process.exitCode=1})
