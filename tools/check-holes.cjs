const fs = require("node:fs")
const path = require("node:path")
const { pathToFileURL, fileURLToPath } = require("node:url")
const { chromium } = require(process.env.ATELIER_PLAYWRIGHT || "playwright")
const assert = require("node:assert/strict")
const base = path.resolve(__dirname, "..", ".local", "browser")
fs.mkdirSync(base, { recursive: true })
process.env.TEMP = process.env.TMP = base
const out = fs.mkdtempSync(path.join(base, "holes-"))
console.log(out)
const input = path.resolve(process.argv[2])
const data = JSON.parse(fs.readFileSync(path.join(path.dirname(input), "measurements.json"), "utf8"))
async function main() {
  const browser = await chromium.launch({ executablePath: process.env.ATELIER_BROWSER, headless: true, args: ["--disable-gpu"] })
  try {
    const page = await browser.newPage({ offline: true, viewport: { width: 1280, height: 900 } })
    const errors = []
    page.on("pageerror", e => errors.push(e.message))
    page.on("request", r => { if (!r.url().startsWith("file:")) errors.push("external request") })
    const wait = async key => page.waitForFunction(k => document.getElementById("pairs").dataset.ready === k, key, { timeout: 4500 })
    const fit = async () => assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    await page.goto(pathToFileURL(input).href)
    await wait("region-1729")
    await fit()
    await page.screenshot({ path: path.join(out, "holes.png"), fullPage: true })
    const first = await page.locator("canvas").first().screenshot()
    await page.locator("#aim").uncheck()
    await wait("region-1729")
    assert.notDeepEqual(first, await page.locator("canvas").first().screenshot())
    let seen=0
    for (const arm of Object.keys(data.first)) {
      await page.locator('button[data-arm="'+arm+'"]').click()
      const seeds = new Set(data.rows.filter(x=>x.family===arm).map(x=>x.seed))
      for (const n of seeds) {
        await page.locator("#seed").selectOption(String(n))
        await wait(arm+"-"+n)
        const links = await page.locator("article a").evaluateAll(xs=>xs.map(x=>x.href))
        assert.equal(links.length, 6)
        for (const u of links) assert(fs.existsSync(fileURLToPath(u)))
        assert.equal(await page.locator("tbody tr.on").count(),1)
        const captures = await page.locator("article .samples").all()
        for(const visible of captures)assert((await visible.screenshot()).length>3200)
        seen+=2
      }
    }
    await page.setViewportSize({width:390,height:844})
    await fit()
    assert.equal(seen,data.rows.length)
    assert.deepEqual(errors, [])
    console.log("PASS", seen, "paired hole crops, mask toggles, link checks, narrow and wide views, local files only")
  } finally {
    await browser.close()
  }
}
main().catch(e => { console.error(e); process.exitCode=1 })

