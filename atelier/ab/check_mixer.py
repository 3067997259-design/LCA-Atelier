"""Decode the self-contained viewer with no server and check every canvas."""

import argparse
import hashlib
import time

from PIL import Image

from .offline import local_page, layout
from .session import WORK, utc, digest, read, save, seal, check, scoped

SWEEP = r"""async keys=>{
 const by=id=>document.getElementById(id);
 const cv=by("show"),area=by("viewport");
 const ready=()=>new Promise(resolve=>{
   if(area.getAttribute("aria-busy")==="false") return resolve();
   const observer=new MutationObserver(()=>{
     if(area.getAttribute("aria-busy")==="false"){observer.disconnect();resolve();}
   });
   observer.observe(area,{attributes:true});
 });
 async function stamp(){
   await ready();
   if(cv.dataset.frame==="failed")throw new Error("Missing frame");
   const px=cv.getContext("2d").getImageData(0,0,1024,1024).data;
   const data=await crypto.subtle.digest("SHA-256",px);
   return [...new Uint8Array(data)].map(x=>x.toString(16).padStart(2,"0")).join("");
 }
 const all={};
 for(const key of keys) {
   document.querySelector('[data-actor="'+key+'"]').click();
   await ready();
   const states={}, checks={};
   for(const [i,e] of [...by("eyes").children].entries()) {
     e.click();
     for(const [j,m] of [...by("lips").children].entries()){
       m.click();
       states[i+"."+j]=await stamp();
       if(cv.dataset.frame!==key+":cast:"+i+":"+j)throw new Error("State binding failed");
     }
   }
   for(const b of [...by("steps").children]){
     b.click();
     checks[b.dataset.name]=await stamp();
     if(b.getAttribute("aria-pressed")!=="true") throw new Error("Wrong cue");
   }
   document.querySelector('[data-view="before"]').click();const prior=await stamp();
   document.querySelector('[data-view="still"]').click();const still=await stamp();
   by("reset").click();const reset=await stamp();
   all[key]={states,checks,prior,still,reset};
 }
 return all;
}"""


def check_frame(p, expected):
    p.wait_for_function(
        """name=>document.querySelector("#viewport").getAttribute("aria-busy")==="false"
        && document.querySelector("#show").dataset.frame===name""",
        arg=expected,
    )


def prove(tag, version):
    t = time.perf_counter()
    root = scoped(WORK / "rehearsal", tag)
    out = scoped(WORK / "rehearsal", version)
    out.mkdir(exist_ok=False)
    src = root / "rehearsal.html"
    manifest = read(root / "export.json")
    check(manifest["html"] == digest(src), "Version mismatch")
    sizes = {}
    with local_page(src) as p:
        check_frame(p, "A2-Q1-2718:cast:0:0")
        p.evaluate("document.fonts.ready")
        for w, h in [(1440, 960), (1024, 768), (768, 1024), (390, 844), (320, 600)]:
            p.set_viewport_size(dict(width=w, height=h))
            sizes[w] = layout(p)
            if w in (1440, 390):
                p.screenshot(path=out / f"page-{w}.png", full_page=True)
            p.locator("#zoom").click()
            layout(p)
            p.locator("#zoom").click()
        p.set_viewport_size(dict(width=1390, height=875))
        p.keyboard.press("ArrowRight")
        check_frame(p, "A2-Q1-2718:cast:1:0")
        p.keyboard.press("ArrowLeft")
        check_frame(p, "A2-Q1-2718:cast:0:0")
        p.locator('button[data-name="warm"]').click()
        p.locator("#zoom").click()
        check_frame(p, "A2-Q1-2718:cast:7:3")
        p.locator("#viewport").screenshot(path=out / "happy.png")
        p.keyboard.down("p")
        check_frame(p, "A2-Q1-2718:before:7:3")
        p.keyboard.up("p")
        check_frame(p, "A2-Q1-2718:cast:7:3")
        p.evaluate("""()=>{
           const b=[...document.querySelectorAll("#heads button")];
           for(let j=0;j<4;j++)for(const btn of b)btn.click();
           document.querySelector("#formal").click();
        }""")
        check_frame(p, "A2-Q0-2718:cast:7:3")
        p.locator("#sample").click()
        check_frame(p, "A2-Q1-2718:cast:7:3")
        with p.expect_download() as d:
            p.click("#download")
        im = Image.open(d.value.path()).convert("RGBA")
        signature = hashlib.sha256(im.tobytes()).hexdigest()
        check(
            im.size == (1024, 1024) and signature == manifest["rows"]["A2-Q1-2718"]["choices"]["7.3"],
            "Download changed",
        )
        im.save(out / "download-test.png")
        p.click("#zoom")
        actual = p.evaluate(SWEEP, list(manifest["rows"]))
        for key, stats in actual.items():
            row = manifest["rows"][key]
            check(stats["states"] == row["choices"], key + " viewer differs from ORA")
            for k, (i, j, _) in manifest["actor_states"].items():
                check(stats["checks"][k] == row["choices"][f"{i}.{j}"], "Wrong named expression")
            check(
                stats["prior"] == row["prior"] and stats["still"] == stats["reset"] == row["base"],
                "Wrong comparison or undo",
            )
        check(
            len(actual) == 9 and sum(len(s["states"]) for s in actual.values()) == 360, "Incomplete sweep"
        )
    elapsed = time.perf_counter() - t
    save(
        out / "verified.json",
        dict(
            at=utc(),
            sha=digest(src),
            sizes=sizes,
            download=signature,
            elapsed=elapsed,
            frames=actual,
            matches=360,
            named_matches=108,
            restore=9,
            prior=9,
            arrow_keys=True,
            press_p=True,
            rapid_change=True,
            external_requests=[],
        ),
    )
    seal(out)
    print(
        f"360 compositions, 108 presets, 9 pre-corrections and 9 resets match archived references in {elapsed:.2f}s"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("tag")
    parser.add_argument("version")
    args = parser.parse_args()
    prove(args.tag, args.version)
