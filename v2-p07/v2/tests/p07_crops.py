"""G1/C3/P07. A crop is an independent, versioned image even before its first use."""
from pathlib import Path
import argparse
import io
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from p07_review_lab import Lab, digest, packed
from p07_ui import browser, version
from atelier2.migration import restore
from PIL import Image, ImageChops


def test(lab):
    lab.setup()
    lab.case("storedCrop","main")
    report=dict(version=version(),realModels=0,checks=[])
    def note(title,**kw):
        report["checks"].append(dict(title=title,**kw))
        lab.save("crops.json",report)
        print(title,kw,flush=True)
    api=lab.api
    b=lab.bindings[0]
    mat=lab.materials["qing-actor"]
    path="/api/materials/"+mat["id"]+"/1"
    code,source=lab.http(path,owner=True)
    assert code==200 and digest(source)==mat["image"]["sha256"]
    unique=[]
    for i,box in enumerate(([4,4,72,52],[22,14,147,103])):
        item=api("semantic/binding",dict(id=b,rev=i+1,cropBox=box))
        crop=item["croppedImage"]
        k=crop["sha256"]
        assert k not in unique and k!=digest(source)
        file="objects/"+k[:2]+"/"+k+".png"
        raw=(lab.home/file).read_bytes()
        x,y,w,h=box
        px=Image.open(io.BytesIO(source)).crop((x,y,x+w,y+h))
        assert digest(raw)==k and ImageChops.difference(px,Image.open(io.BytesIO(raw))).getbbox() is None
        unique.append(k)
    lab.stop()
    bundle=lab.cli("atelier.py","backup")
    dest=Path(bundle["path"])/"atelier-v2"
    kept=[]
    for k in unique:
        obj=dest/"objects"/k[:2]/(k+".png")
        kept.append(obj.is_file() and digest(obj.read_bytes())==k)
    note("two signed crops never used in a run",digests=unique,kept=kept)
    assert all(kept)
    reloaded=lab.temp/"cold-copy"
    migration=restore(Path(bundle["path"]),reloaded,apply=True,fingerprint=bundle["manifestSha256"])
    for k in unique:
        assert digest((reloaded/"objects"/k[:2]/(k+".png")).read_bytes())==k
    note("restored under new identity",files=migration["files"],restored=len(unique))
    lab.start()
    for i,k in enumerate(unique):
        url="/api/binding-crop/"+b+"/"+str(i+2)+"/"+k
        code,shown=lab.http(url,owner=True)
        assert code==200 and digest(shown)==k
        code,_=lab.http(url.replace(k,unique[1-i]),owner=True)
        assert code==404
    note("authorized display requires correct binding revision and digest")
    info=api("estimate",lab.args)
    assert not lab.rows()
    refs=[r for a in info["actions"] for r in a.get("refs",[]) if r.get("binding_id")==b]
    assert refs and all(r.get("binding_rev")==3 and r["image"]["sha256"]==unique[1] for r in refs)
    note("preflight uses current immutable crop",nodes=len(refs))
    lab.url=f"http://127.0.0.1:{lab.port}"
    lab.info={"entry":str(lab.home/"launch"/api("launch",{})["entry"])}
    with browser(lab,lab.temp/"crop-author",report,lab.out) as p:
        p.locator('[data-tab=canvas]').click()
        p.locator("#flowsBtn").click()
        p.locator('#popover [data-act=switch][data-id=p07review]').click()
        p.locator("#contextBtn").filter(has_text="场景").wait_for()
        p.locator("#contextBtn").click()
        text=p.locator("#modal textarea").first
        text.fill(json.dumps(lab.body,ensure_ascii=False))
        p.locator("#modal button[type=submit]").click()
        p.locator("#request").fill(lab.body["request"])
        p.locator('#try').click()
        p.locator('#modal.outbound .out-request').first.wait_for()
        projected=p.locator('#modal img[data-src*="binding-crop"],#modal img[data-crop]')
        projected.first.wait_for()
        assert projected.count()==len(refs)
        for el in projected.all():
            assert el.evaluate("async i=>{await i.decode();return [i.naturalWidth,i.naturalHeight]}")==[147,103]
        assert not lab.rows()
        p.locator("#modal .budget-row").last.wait_for()
        assert p.locator("#modal .budget-row").count()==11
        p.screenshot(path=str(lab.out/"budget.png"),animations="disabled",
                     mask=[p.locator("textarea,#modal pre")],mask_color="#33353b")
        p.locator("#modal [data-act=cancel-modal]").click()
        assert not lab.rows() and not report["sessions"][-1]["http"]
    note("author preflight shows cropped dimensions, eleven itemized recipients, cancel sends zero")
    call=lab.wait(api("preview",dict(lab.args,approval=info["approval"],acceptCost="count",acceptOutput="variable")))
    rows=lab.rows()
    lab.save("receipts.json",rows)
    pics=[i["sha256"] for x in rows for i in x["images"]]
    assert call["state"]=="delivered" and len(rows)==6 and unique[1] in pics
    assert digest(source) not in pics and unique[0] not in pics
    note("main path only sees current crop",wire=len(rows),instances=pics.count(unique[1]),original=0)
    report.update(passed=True)
    lab.save("crops.json",report)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--temp",required=True,type=Path)
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--port",required=True,type=int)
    parser.set_defaults(mode="gui")
    with Lab(parser.parse_args()) as lab:test(lab)
