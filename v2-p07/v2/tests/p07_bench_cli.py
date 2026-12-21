"""Independent reads and writes for strip, patch, image proposal and local adoption."""
from pathlib import Path
import sys, hashlib, json, base64, re
sys.path.insert(0,str(Path(__file__).resolve().parent))
from p07_support import App,work,version,evidence_arg,write_json


def test(folder,out):
    app=App(folder,19265)
    cli=app.cli
    result=dict(version=version(),calls=app.calls,checks=[])
    try:
        with app:
            cli("scene","new","--id","album","--sample","library")
            args=("album","--rev",1,"--flow","shot_card","--shot","catch","--shot","offer")
            plan=cli("strip","plan",*args)
            assert plan["count"]==0 and [x["shot"] for x in plan["items"]]==["offer","catch"]
            row=cli("strip","create",*args,"--approval",plan["approval"])
            assert row["next"]==0 and row["state"]=="ready"
            opts=("strip","next",row["id"],"--expect",1,"--index",0,"--wait",45)
            row=cli(*opts)
            assert row["next"]==1 and row["items"][1]["state"]=="not_started"
            cli(*opts,error="conflict")
            app.restart()
            status=cli("strip","show",row["id"])
            assert status==row
            row=cli("strip","next",row["id"],"--expect",2,"--index",1,"--wait",45)
            assert row["state"]=="completed" and len(cli("strip","list","--project","album")["strips"])==1
            report=cli("strip","export","album","--rev",1,"--file",folder/"逐镜 对照.html")
            html=Path(report["path"]).read_text(encoding="utf-8")
            match=re.search('data:application/json;base64,([^"]+)',html)
            assert html.count("data:image/png;base64,")==4 and match
            raw=base64.b64decode(match[1])
            assert hashlib.sha256(raw).hexdigest()==report["digest"]
            assert len(json.loads(raw)["shots"])==4 and "http://" not in html
            if out:(out/"montage.html").write_text(html,encoding="utf8")
            result.update(strip=row,montage=report["digest"])
            result["checks"].append("CLI strip rotation and duplicate prevention")
            orig,r2=(i["run"] for i in row["items"])
            crop=cli("patch","new",orig,"--name","微风","--target","copy-a","--box",565,390,68,47)
            def edit(op,p,*args,**kw):
                return cli("patch",op,p["id"],"--expect",p["rev"],*args,**kw)
            tint=edit("revise",crop,"--colour","#be4250","--note","合成色")
            assert tint["rev"]==2 and tint["reusable"] and tint["changedPixels"]>0
            edit("revise",crop,"--colour","#bb5030",error="conflict")
            prop=folder/"提案.json"
            assert not edit("proposal",tint,"--description","待定的局部设想","--file",prop)["submitted"]
            assert json.loads(prop.read_text(encoding="utf8"))["state"]=="unsubmitted"
            assert cli("patch","adoption",orig)["adopted"] is None
            p2=cli("patch","new",r2,"--name","接住","--target","copy-a","--box",470,357,74,63)
            p3=edit("revise",p2,"--replacement",tint["id"],"--source-rev",2)
            assert p3["changedPixels"]>0 and p3["transform"]["type"]=="replace"
            adoption=cli("patch","adopt",orig,"--expect",0,"--source","simulated","--state","adopted")
            assert adoption["adopted"] and cli("patch","show",tint["id"])["rev"]==2
            revoked=edit("revoke",tint)
            assert not cli("patch","show",p3["id"])["reusable"]
            original=edit("switch",revoked,"--target-rev",1)
            assert cli("patch","adoption",orig)["adopted"]
            paths={}
            for part,row0 in (("source",original),("result",original),("image",tint)):
                file=folder/(part+".png")
                data=cli("patch","image",row0["id"],"--rev",row0["rev"],"--part",part,"--file",file)
                paths[part]=hashlib.sha256(file.read_bytes()).hexdigest()
                assert data["file_sha256"]==paths[part]==row0[part]["sha256"]
            assert paths["source"]==paths["result"]
            result.update(patch=dict(paths=paths,adoption="simulated",restored=original["rev"],
                          proposal="unsubmitted",tintPixels=tint["changedPixels"],replacedPixels=p3["changedPixels"]))
            result["checks"].append("CLI patch cross-shot, proposal and simulated independent adoption")
            result["passed"]=True
    finally:
        result.update(stopped=app.pid is None)
        if out:write_json(out/"bench.json",result)
        print(result["checks"],result.get("passed",False))


if __name__=="__main__":
    out=evidence_arg(sys.argv)
    with work() as tmp:test(tmp,out)
