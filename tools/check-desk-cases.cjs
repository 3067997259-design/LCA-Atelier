// Compare offline HTML design checks against the independent Python cases, not artwork.
const assert = require("node:assert/strict")
const path = require("node:path")
const fs = require("node:fs")
const {pathToFileURL} = require("node:url")
const crypto = require("node:crypto")
const { chromium } = require(process.env.ATELIER_PLAYWRIGHT || "playwright")
const entry=path.resolve(process.argv[2])
const cases=path.resolve(process.argv[3])
const base=path.resolve(__dirname,"..",".local","browser")
fs.mkdirSync(base,{recursive:true})
process.env.TEMP=process.env.TMP=base
const dest=fs.mkdtempSync(path.join(base,"desk-cases-"))
console.log(dest)

function verified(file) {
 const json=JSON.parse(fs.readFileSync(path.join(path.dirname(file),"SHA256.json"),"utf8"))
 const hash=crypto.createHash("sha256").update(fs.readFileSync(file)).digest("hex")
 assert.equal(hash,json[path.basename(file)])
 return hash
}

async function main(){
 const result={entry:verified(entry),cases:verified(cases)}
 const rows=JSON.parse(fs.readFileSync(cases,"utf8"))
 const browser=await chromium.launch({executablePath:process.env.ATELIER_BROWSER,headless:true,args:["--disable-gpu"]})
 try{
  const page=await browser.newPage()
  const errors=[]
  page.on('pageerror',error=>errors.push(error.message))
  await page.route(/^https?:/,route=>{errors.push(route.request().url());return route.abort()})
  await page.goto(pathToFileURL(entry).href)
  const answers=await page.evaluate(rows=>{
   const old=clone(s),results=[]
   for(const row of rows){
    validate(row.scene)
    s=clone(row.scene)
    observed=row.observed?verifyCorners(row.observed):null
    const a=assess()
    const record={name:row.id,tests:a.tests}
    if(a.ok&&!row.observed){
      record.boxes={book:bounds(a.pp),bookmark:bounds(a.qq)}
      record.layout=layout(a).text
    }
    if("centre" in row){
     $('repair').onclick()
     record.centre=assess().ok?[s.bookmark.cx,s.bookmark.cy]:null
     const previous=clone(row.scene)
     previous.bookmark.cx=s.bookmark.cx;previous.bookmark.cy=s.bookmark.cy
     if(JSON.stringify(previous)!==JSON.stringify(s))throw new Error('Unexpected correction')
    }
    results.push(record)
   }
   observed=null
   s=old
   select('bookmark')
   return results
  },rows)
  assert.equal(answers.length,rows.length)
  for(const [i,row] of rows.entries()){
    const report=answers[i]
    for(const key of ['boxes','checks','layout','centre']) {
     assert.deepEqual(report[key==='checks'?'tests':key],row[key],row.id+' '+key)
    }
  }
  assert.deepEqual(errors,[])
  Object.assign(result,{browser:browser.version(),rows:rows.length,html_checks:rows.length,
      corner_controls:rows.filter(r=>r.observed).length,repaired:rows.filter(r=>r.centre).length,
      layouts:rows.filter(r=>r.layout).length})
  fs.writeFileSync(path.join(dest,'parity.json'),JSON.stringify(result,null,2))
  console.log("PASS",JSON.stringify(result))
 }finally{await browser.close()}
}
main().catch(err=>{console.error(err);process.exitCode=1})
