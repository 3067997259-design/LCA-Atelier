"""Ten edits and portable handovers in ten isolated workspaces, with a final cold reader for each chain."""
from pathlib import Path
from decimal import Decimal
from copy import deepcopy
import json
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
from p07_ui import browser, snap, close, submit, guide, click
from p07_revision import field, open_scene, save
from p07_support import App, work, evidence_arg, write_json, version, hash_value, fingerprint, V
sys.path.insert(0,str(V))
from atelier2.scenelab_samples import sample


def scale(original,unit):
    # Fixture oracle, independent of save/import/conversion APIs. Only these keys in these
    # templates represent lengths. Integer, float, absent, null and boolean are distinguished.
    metres={"cm":Decimal(".01"),"m":Decimal(1),"mm":Decimal(".001")}
    factor=metres[original["unit"]]/metres[unit]
    dims={"height","distance","shoe","support","depth","x","reach","floor","rail","railDepth",
          "shelf","curb","heightOverride","toeLift"}
    def visit(x,field=""):
        if isinstance(x,dict):return {k:visit(v,k) for k,v in x.items()}
        if isinstance(x,list):return [visit(v) for v in x]
        if field in dims and type(x) in (int,float):
            n=Decimal(str(x))*factor
            return int(n) if n==int(n) else float(n)
        return x
    return dict(visit(original),unit=unit)


def normalized(obj):
    if isinstance(obj,dict):return {k:normalized(v) for k,v in obj.items()}
    if isinstance(obj,list):return [normalized(v) for v in obj]
    if type(obj) is float and obj.is_integer():return int(obj)
    return obj


def compare(expected,actual,stage,log):
    a,b=normalized(expected),normalized(actual)
    h1,h2=hash_value(a),hash_value(b)
    log[stage]=[h1,h2]
    def mismatch(x,y,p):
        if type(x) is not type(y):return p+" / "+str(type(x))+" vs "+str(type(y))
        if isinstance(x,dict):
            if set(x)!=set(y):return p+str(set(x)^set(y))
            return next(mismatch(x[k],y[k],p+"."+k) for k in x if hash_value(x[k])!=hash_value(y[k]))
        if isinstance(x,list):
            if len(x)!=len(y):return p+" length"
            return next(mismatch(v,y[i],p+f"[{i}]") for i,v in enumerate(x) if hash_value(v)!=hash_value(y[i]))
        return p+f" expected {x} found {y}"
    assert h1==h2,(stage,mismatch(a,b,"project"))


def upload(p,file):
    click(p,"import")
    p.locator('#modal[open] input[name=file]').set_input_files(file)
    with p.expect_response(lambda r:r.url.endswith("/api/scene/import-text")) as res:submit(p)
    key=res.value.json()["id"]
    p.locator("dialog[open]").wait_for(state="hidden")
    p.locator('#sc-list .on[data-key="'+key+'"]').wait_for()
    guide(p)
    return key


def gui_save(p,doc,index,rev):
    click(p,"group","people")
    name="澄　澄" if index%2 else "澄 澄"
    key="people.1.name"
    field(p,key).fill(name)
    if index==0:
        field(p,key).blur()
        click(p,"undo")
        assert field(p,key).input_value()==doc["people"][1]["name"]
        click(p,"redo")
        assert field(p,key).input_value()==name
    doc["people"][1]["name"]=name
    doc["people"][1]["revision"]+=1
    click(p,"group","place")
    head="rail" if doc["place"]["kind"]=="roof" else "shelf"
    val=(Decimal("90.3125" if head=="rail" else "198.75")+index)*{"mm":10,"cm":1,"m":Decimal(".01")}[doc["unit"]]
    p.locator("#sc-fields summary").filter(has_text="仅覆盖这一幕").click()
    field(p,"shots.0.overrides."+head).fill(str(val))
    doc["shots"][0]["overrides"][head]=float(val)
    guide(p)
    save(p,rev)


def cli_edit(cli,key,doc,index,rev,log):
    unit=("mm","m","cm","m","mm")[index]
    ideal=scale(doc,unit)
    ideal["title"]="图册 · 第"+str(index+1)+"次交接"
    ideal["people"][0]["name"]="澄澄"
    height=(Decimal("160.3125")+index)*{"mm":10,"cm":1,"m":Decimal(".01")}[unit]
    ideal["people"][0]["height"]=float(height)
    opt=["--unit",unit,"--set","title="+ideal["title"],"--set","people.0.name=澄澄",
         "--set","people.0.height="+str(height)]
    # Reach is optional; an explicit empty value is distinct from deleting it.
    if index%2:
        del ideal["people"][1]["reach"]
        opt.extend(["--unset","people.1.reach"])
    else:
        ideal["people"][1]["reach"]=None
        opt.extend(["--set","people.1.reach=null"])
    row=cli("scene","edit",key,"--expect",rev-1,*opt)
    # A changed stored profile acquires exactly one revision per project save,
    # even when a conversion and a rename occur in that same save.
    for prior,current in zip(doc["people"]+[doc["place"]],ideal["people"]+[ideal["place"]]):
        if prior!=current:current["revision"]=prior["revision"]+1
    compare(ideal,row["doc"],"cliEdit",log)
    return ideal


def figures(p,cli,key,root,out,log):
    click(p,"group","people")
    field(p,"shots.0.cast.1.pose").select_option("lean")
    field(p,"shots.0.cast.1.lean").fill("18.5")
    click(p,"group","place")
    field(p,"shots.0.camera.mode").select_option("perspective")
    guide(p)
    save(p,4)
    data=cli("scene","show",key)["doc"]
    assert data["people"][1]["height"]==1550 and data["shots"][0]["cast"][1]["lean"]==18.5
    assert data["shots"][0]["camera"]["mode"]=="perspective"
    for label,args in [("guide",[]),("ruler-image",["--ruler"])]:
        click(p,label)
        guide(p)
        path=root/(label+" 浏览器.png")
        with p.expect_download() as dl:click(p,"export-guide")
        dl.value.save_as(path)
        image=cli("scene","guide",key,"--shot","stand","--rev",4,"--file",root/(label+" 终端.png"),*args)
        expect=fingerprint(root/(label+" 终端.png"))
        log[label]=[expect,fingerprint(path)]
        assert log[label][0]==log[label][1],log[label]
    assert log["guide"]!=log["ruler-image"]
    snap(p,out,"perspective")


def test(root,out):
    t=time.monotonic()
    report=dict(version=version(),handoffs=[],calls=[])
    def store():
        report["seconds"]=round(time.monotonic()-t,2)
        if out:write_json(out/"exchange.json",report)
    try:
        for reverse,name in ((True,"library"),(False,"roof")):
            doc=sample(name)
            path=None
            for i in range(6):
                row=dict(start=name,round=i+1,first="CLI" if reverse else "GUI",last=i==5,hashes={})
                report["handoffs"].append(row)
                log=row["hashes"]
                with work() as folder:
                    app=App(folder,19271)
                    cli=app.cli
                    with app,browser(app,folder/"desk",report,out) as p:
                        p.locator("[data-tab=scenes]").click()
                        assert not cli("scene","list")["scenes"]
                        if reverse:
                            key="book_"+str(i)
                            trial=(cli("scene","new","--sample",name,"--id",key) if not path
                                   else cli("scene","import","--file",path,"--id",key))
                            compare(doc,trial["doc"],"cliSource",log)
                            click(p,"refresh")
                            p.locator("#toast").filter(has_text="已刷新").wait_for()
                            open_scene(p,key)
                        elif not path:
                            with p.expect_response(lambda r:r.url.endswith("/api/scene/new")) as res:
                                click(p,"sample",name)
                            key=res.value.json()["id"]
                            guide(p)
                        else:
                            key=upload(p,path)
                        assert len(cli("scene","list")["scenes"])==1
                        saved=cli("scene","show",key)
                        compare(doc,saved["doc"],"source",log)
                        row.update(id=key,sourceUnit=doc["unit"],shots=[s["id"] for s in doc["shots"]])
                        store()
                        if i==5:
                            click(p,"group","people")
                            assert field(p,"people.1.name").input_value()==doc["people"][1]["name"]
                            assert field(p,"people.0.name").input_value()==doc["people"][0]["name"]
                            row["read"]=True
                            if out:snap(p,out,name+"-last")
                        else:
                            # Change the NodeTool layout in parallel to the project and read it back independently.
                            layout=cli("flow","show","shot_card")["graph"]
                            moved=deepcopy(layout)
                            next(v for v in moved["nodes"] if v["id"]=="card")["ui_properties"]["position"]={"x":831+i,"y":122+i}
                            cli("node","move","shot_card","card",831+i,122+i,"--expect",1)
                            if reverse:
                                gui_save(p,doc,i,2)
                                compare(doc,cli("scene","show",key)["doc"],"guiEdit",log)
                                doc=cli_edit(cli,key,doc,i,3,log)
                                click(p,"refresh")
                                p.locator("#sc-saved [data-sc=reload]").wait_for()
                                click(p,"reload")
                                p.wait_for_selector('#sc-saved :text("r3")')
                                guide(p)
                            else:
                                doc=cli_edit(cli,key,doc,i,2,log)
                                click(p,"refresh")
                                p.locator("#sc-saved [data-sc=reload]").wait_for()
                                click(p,"reload")
                                p.wait_for_selector('#sc-saved :text("r2")')
                                guide(p)
                                gui_save(p,doc,i,3)
                            compare(doc,cli("scene","show",key)["doc"],"both",log)
                            compare(moved,cli("flow","show","shot_card")["graph"],"canvas",log)
                            path=root/f"{name} 交接 {i+1}.json"
                            if reverse:
                                with p.expect_download() as dl: click(p,"export")
                                dl.value.save_as(path)
                            else:
                                cli("scene","export",key,"--rev",3,"--file",path)
                            compare(doc,json.loads(path.read_text(encoding="utf8")),"portable",log)
                            row.update(unit=doc["unit"],reach=doc["people"][1].get("reach","missing"),
                                       overrides=doc["shots"][0]["overrides"],fileSha=fingerprint(path))
                            if not reverse and i==0:
                                invalid=root/"无效输入.json"
                                invalid.write_text('{"format": "atelier.scene/1", "shots": [',encoding="utf8")
                                click(p,"import")
                                p.locator('#modal[open] input[name=file]').set_input_files(invalid)
                                submit(p)
                                p.locator("#modal .modal-error:visible").wait_for()
                                row["invalid"]=p.locator("#modal .modal-error").inner_text()[:160]
                                snap(p,out,"bad-file")
                                close(p)
                                assert len(cli("scene","list")["scenes"])==1
                                compare(doc,cli("scene","show",key)["doc"],"afterBadLoad",log)
                                figures(p,cli,key,folder,out,log)
                                assert len(report["sessions"][-1]["http"])==1
                            else:assert not report["sessions"][-1]["http"]
                    assert not app.pid
                    report["calls"].extend(app.calls)
                    row["stopped"]=True
                    print(name,i+1,"passed",flush=True)
                    store()
        report.update(passed=True,freshWorkspaces=12,handovers=10,cliFirst=5,guiFirst=5)
    finally:
        store()


if __name__=="__main__":
    target=evidence_arg(sys.argv)
    with work() as root:test(root,target)
