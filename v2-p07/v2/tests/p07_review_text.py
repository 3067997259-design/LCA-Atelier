"""Check real exit codes and author-facing output for CLI commands without --json."""
from __future__ import annotations

import argparse
from io import BytesIO
from pathlib import Path
import re
import subprocess
import sys
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_review_lab import Lab, PRODUCT, digest, packed  # noqa: E402
from p07_review_assert import resized  # noqa: E402


def exercise(lab):
    reports = []
    def text(label, *args, contains=()):
        proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(PRODUCT/"atelier.py"), *args],
                              capture_output=True,cwd=lab.temp,env=lab.env,
                              input=b"",timeout=65,creationflags=subprocess.CREATE_NO_WINDOW)
        assert not any(k in proc.stdout+proc.stderr for k in [lab.key.encode(),lab.secret.encode()])
        stdout, stderr = proc.stdout.decode(),proc.stderr.decode()
        error=re.search(r"^(KeyError|AttributeError|TypeError|IndexError|NameError|ValueError): (.{1,96})$",stderr,re.M)
        missing=[term for term in contains if term not in stdout]
        observation=dict(label=label,code=proc.returncode, error=error.group(0) if error else None,
                         bytes=len(proc.stdout), sha=digest(proc.stdout), expected=list(contains),missing=missing,
                         traceback="Traceback" in stderr)
        observation["pass"]=not proc.returncode and not missing and not stderr
        reports.append(observation)
        lab.save("checks.json",reports)
        print(label,proc.returncode,observation["error"],missing, flush=True)

    lab.case("offline","main")
    doc=lab.cli("atelier.py","scene","new","--sample","library","--id","checkbook")
    assert doc["rev"]==1
    result=lab.cli("atelier.py","scene","run","checkbook","--rev","1","--shot","offer","--flow","shot_audit",
                   "--outcome","fallback","--wait","60")
    common=(result["id"], "main_gate", "fallback_gate")
    text("historyLocal","run","show",result["id"],contains=common)
    batch, = [b for b in result["reviewBatches"] if b["stage"]=="fallback"]
    text("rereviewLocal","run","rereview",result["id"],"--batch-node",batch["id"],"--estimate",
         "--profile","scenario",contains=(batch["batchId"],"0 外发","本机程序复评"))
    text("recount","run","aggregate",result["id"],"--batch-node",batch["id"],"--estimate",
         contains=(batch["batchId"],"0 外发","评审 0 次"))
    denied=lab.cli("atelier.py","run","aggregate",result["id"],"--batch-node",batch["id"],"--batch-id",
                   batch["batchId"],"--threshold","99","--wait","60",check=False)
    assert denied["state"]=="rejected"
    text("threshold","run","show",denied["id"],contains=(denied["id"],"decision"))
    assert not lab.rows()
    lab.setup()
    lab.case("full","fallback")
    file = lab.temp/"case.json"
    file.write_bytes(packed(lab.body))
    text("permissions","connection","permissions","green",contains=("评审许可","--connection-rev","逐版素材"))
    args = [lab.doc["id"],"--scene-file",str(file),"--expect",str(lab.doc["rev"])]
    text("estimate","run","estimate",*args,contains=("11","--approval","green","blue","fallback_refine"))
    assert not lab.rows()
    def owner(*args, codes=()):
        reply=lab.cli("atelier.py",*args,check=not codes)
        if codes:
            assert not reply["ok"] and reply["code"] in codes,reply.get("code")
        return reply
    target=lab.materials["qing-face"]
    draft=owner("binding","create","--entity","qing","--material",target["id"],"--version","1",
                "--purpose","face","--crop","3,7,111,96","--status","disabled")
    assert draft["cropBox"]==[3,7,111,96]
    for flags in (["--crop","1,2,3"], ["--crop","100,30,100,60"],["--crop","0,0,15,100"],
                  ["--crop","3,7,111,96","--clear-crop"],["--crop","0,0,20,20","--crop","0,0,22,22"]):
        owner("binding","update",draft["id"],"--expect","1",*flags,codes={"bad_crop","args","duplicate_option"})
    clear=owner("binding","update",draft["id"],"--expect","1","--clear-crop")
    assert clear["rev"]==2 and not clear.get("cropBox") and not clear.get("croppedImage")
    face=lab.bindings[1]
    crop=owner("binding","update",face,"--expect","1","--crop","3,7,111,96")
    assert crop["croppedImage"]["sha256"]==draft["croppedImage"]["sha256"]
    original=target["image"]["sha256"]
    status,raw = lab.http("/api/materials/"+target["id"]+"/1",owner=True)
    assert status==200 and digest(raw)==original
    part = crop["croppedImage"]["sha256"]
    status,blob=lab.http("/api/binding-crop/"+face+"/2/"+part,owner=True)
    assert status==200 and digest(blob)==part and part!=original
    with Image.open(BytesIO(raw)) as full,Image.open(BytesIO(blob)) as cut:
        assert cut.size==(111,96) and cut.tobytes()==full.crop((3,7,114,103)).tobytes()
    proof=(part,original,face+" r2","裁切 x,y,宽,高=3,7,111,96")
    text("estimateCrop","run","estimate",*args,contains=(*proof,"第 3 席","返修复审","条件触发"))
    assert not lab.rows()
    est,trial = lab.preview()
    lab.save("keys.json", [{
        "kind":a["kind"],"node":a["node"],"top":sorted(a),
        "refs":[sorted(ref) for ref in a.get("refs",[])],
        "seats":[sorted(seat) for seat in a.get("seats",[])],
        "repair":sorted(a.get("repairSpec",{})),"rejudge":sorted(a.get("rejudgeSpec") or {}),
    } for a in est["actions"]])
    assert len(lab.rows())==11 and trial["state"]=="delivered"
    sent=digest(resized(blob,1280))
    judge_hits=[a["index"] for a in lab.rows() if a["kind"]=="judge" and any(p["sha256"]==sent for p in a["images"])]
    assert judge_hits==[5,6,8,11],judge_hits
    lab.save("crop-receipts.json",lab.rows())
    lab.event("crop",original=original,part=part,judge=sent,visible=judge_hits,invalidRectanglesOrFlags=5,cleared=True)
    text("historyModel","run","show",trial["id"],contains=(trial["id"],"repair_gate:repair","fb_verdict",
         "--batch-id","--candidate","本单绘制 5 张","第 3 席",*proof))
    text("rereviewModel","run","rereview",trial["id"],"--batch-node","fb_verdict","--model","blueText",
         "--estimate",contains=("--approval","绘制 0 次","第 1 席",*proof))
    text("actions","action","list","--run",trial["id"],contains=(trial["id"],"repair_gate","fb_jury"))
    text("plan","flow","plan",lab.doc["id"],"--probe-run",trial["id"],"--expect",str(lab.doc["rev"]),
         "--scope-entities",",".join(lab.entities),"--scope-bindings",",".join(lab.bindings),
         contains=("完整试跑回执已匹配","预演摘要","11","fallback_refine",*proof))
    text("release","release","list",contains=("切换编号",))
    assert len(lab.rows())==11
    lab.event("console",predicates=len(reports),passed=sum(c["pass"] for c in reports),
              failed=[item["label"] for item in reports if not item["pass"]],readReceipts=0)
    assert all(r["pass"] for r in reports), [r["label"] for r in reports if not r["pass"]]


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--temp", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--port", type=int, required=True)
    with Lab(p.parse_args()) as client:
        exercise(client)
