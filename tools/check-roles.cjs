const fs = require("node:fs")
const path = require("node:path")
const { pathToFileURL, fileURLToPath } = require("node:url")
const { chromium } = require(process.env.ATELIER_PLAYWRIGHT || "playwright")
const assert = require("node:assert/strict")
const base = path.resolve(__dirname, "..", ".local", "browser")
fs.mkdirSync(base, { recursive: true })
process.env.TEMP = process.env.TMP = base
const out = fs.mkdtempSync(path.join(base, "roles-"))
console.log(out)
const input = path.resolve(process.argv[2])
const data = JSON.parse(fs.readFileSync(path.join(path.dirname(input), "manifest.json"), "utf8"))
async function main() {
  const browser = await chromium.launch({ executablePath: process.env.ATELIER_BROWSER, headless: true, args: ["--disable-gpu"] })
  try {
    const page = await browser.newPage({ offline: true, viewport: { width: 1280, height: 900 } })
    const errors = []
    page.on("pageerror", e => errors.push(e.message))
    page.on("request", r => { if (!r.url().startsWith("file:") && !r.url().startsWith("blob:")) errors.push("external request") })
    const fit=async()=>assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    const load=async()=>{await page.locator('#target').evaluate(im=>im.decode());await fit()}
    await page.goto(pathToFileURL(input).href)
    await load()
    await page.screenshot({path:path.join(out,'board.png'),fullPage:true})
    for(const link of await page.locator('a').evaluateAll(nodes=>nodes.map(x=>x.href))){
      const target=fileURLToPath(link)
      assert(fs.existsSync(target));assert(path.basename(target)==="manifest.json" || data[path.basename(target)])
    }
    const tabs=page.locator('#tabs button')
    let seen=0
    for(let i=0;i<await tabs.count();i++){
      await tabs.nth(i).click()
      const choices=page.locator('#choice button')
      for(let j=0;j<await choices.count();j++){
        if(j>0)await choices.nth(j).click()
        await load()
        assert(await page.locator('#target').evaluate(im=>im.naturalWidth>0))
        seen++
      }
    }
    assert.equal(seen,30)
    await tabs.nth(1).click()
    await page.locator('#choice button').nth(4).click();await load()
    await page.locator('#rate').fill('76')
    assert.equal(await page.locator('#stack').evaluate(e=>e.style.opacity),'0.76')
    await page.locator('#bg').click()
    await page.setViewportSize({width:390,height:890})
    await fit()
    await page.screenshot({path:path.join(out,'proof.png'),fullPage:true})
    await page.locator('summary').click()
    await page.locator('#file').setInputFiles(path.join(path.dirname(input),'first.png'))
    await page.locator('#duo').waitFor({state:'visible',timeout:4900})
    await fit()
    await page.locator('#judge').click()
    assert((await page.locator('#reveal').textContent()).includes('未判分'))
    await page.locator('#agree').check()
    const scores=page.locator('#scores input')
    for(let i=0;i<10;i++)await scores.nth(i).fill('1')
    await page.locator('#stop').check();await page.locator('#judge').click()
    assert((await page.locator('#reveal').textContent()).includes('未判分'))
    await page.locator('#stop').uncheck();await page.locator('#judge').click()
    assert((await page.locator('#reveal').textContent()).includes(data['first.png']))
    await fit()
    await tabs.nth(0).click()
    assert(await page.locator('#duo').isHidden())
    await page.locator('#file').setInputFiles(path.join(path.dirname(input),'spec.json'))
    assert(await page.locator('#duo').isHidden())
    assert.deepEqual(errors,[])
    console.log('PASS offline',seen,'images, controls, first-draft dummy comparison, 390px')
  }finally{await browser.close()}
}
main().catch(err=>{console.error(err);process.exitCode=1})
