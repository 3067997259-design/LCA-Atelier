"""B3 offline fixed exercises. Structured ground truth is separate from the simulated votes."""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import time

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "tests"),str(V)]
from p07_support import App, work, version, hash_value, evidence_arg, write_json
from atelier2.common import Fault
from atelier2.control import visit


def mutate(doc, edits):
    doc = copy.deepcopy(doc)
    for key,value in edits.items():
        *parts, field = key.split(".")
        row = doc
        for part in parts:
            row = row[int(part) if part.isdigit() else part]
        assert field in row, key
        row[field] = value
    return doc


def check_case(key, compiled, batches, target):
    geo = compiled["geometry"]
    actors = geo["people"]
    props = geo["props"]
    if key == "S01":
        y = geo["rail"]["topPx"]
        heights = [round((y-a["headPx"][1])*size/(a["footPx"][1]-a["headPx"][1]), 3)
                   for size,a in zip([161,155],actors,strict=True)]
        return heights == [51,45], dict(aboveCm=heights,topPx=y,headPx=[a["headPx"] for a in actors])
    if key == "S02":
        p = actors[0]["reach"]
        facts = dict(held=props[0]["held"],gap=p["gapCm"],actors=[a["id"] for a in actors],
                     povHidden=not any("桃子" in compiled[k] for k in ("draw","director","judge")),
                     attempt=p["attempted"])
        return facts == dict(held=False,gap=5,actors=["qingxi"],povHidden=True,attempt=True), facts
    if key == "S03":
        facts = dict(holder=props[0]["holder"],object=props[0]["id"],actors=[a["id"] for a in actors],
                     explicit="甲册当前由晴汐持有" in compiled["judge"])
        return facts == dict(holder="qingxi",object="copy-a",actors=["taozi","qingxi"],explicit=True),facts
    if key == "S04":
        window = geo["window"]
        return window == dict(wall="west",screen="right",shelves="perpendicular"), window
    if key == "S05":
        facts = dict(observed=compiled["asOfDay"],fold=props[0]["crease"],version=props[0]["version"])
        return facts == dict(observed=13,fold=False,version=1),facts
    assert key=="S06"
    ballots = [b["accepted"] for b in batches]
    return ballots == [False,False,target=="delivered"], dict(passed=ballots)


def test(root, out):
    spec = json.loads((V/"examples"/"scene-exam.json").read_bytes())
    cases = spec["cases"]
    report = dict(version=version(),specHash=hash_value(spec),scope="synthetic",cases=[],paidCalls=0,
                  authorReviews=0,adoption=None,costPerAdoption=None,actions=[])
    app = App(root,19268)
    def save():
        if out:
            write_json(out/"exam.json",report)
    def api(path, body=None):
        return visit(app.home,"/api/"+path,body)
    os.environ["ATELIER_V2_HOME"] = str(app.home)
    def run(project, shot, outcome):
        return api("preview",dict(flow=spec["flow"],rev=spec["workflowRevision"],
              scene=dict(id=project["id"],rev=project["rev"],shot=shot,outcome=outcome,variant=spec["variant"])))
    def wait(job):
        for _ in range(500):
            r = api("runs/"+job["id"])
            if r["state"] in ("delivered","rejected","failed","unknown","canceled"):
                return r
            time.sleep(.1)
        raise AssertionError("terminal state")
    try:
        with app:
            for case in cases:
                key = case["id"]
                current = api("scene/new",dict(id=key.lower(),sample=case["sample"]))
                assert current["doc"]["format"]==spec["source"] and current["rev"]==1
                source = current["digest"]
                for ok in (True,False):
                    start = time.monotonic()
                    expect = "delivered" if ok else case["negative"]
                    outcome = case["positiveOutcome" if ok else "negativeOutcome"]
                    if not ok and case["edit"]:
                        current = api("scene/save",dict(id=current["id"],rev=1,
                                                       doc=mutate(current["doc"],case["edit"])))
                        assert current["rev"]==2 and current["digest"]!=source
                    row = dict(question=key,name=case["title"],positive=ok,expected=expect,
                               sourceHash=source,targetHash=current["digest"],rev=current["rev"],
                               outcome=outcome,technicalPass=False,requests=0,draws=0,judges=0,
                               authorDecision=None,adopted=None)
                    report["cases"].append(row)
                    save()
                    blocked = expect not in ("delivered","rejected","outside_spec")
                    try:
                        job = run(current,case["shot"],outcome)
                    except Fault as ex:
                        row.update(actual=ex.code,state="blocked",technicalPass=ex.code==expect and blocked)
                    else:
                        r = wait(job)
                        assert not blocked and not r["actions"],(key,r["state"])
                        b = r["reviewBatches"]
                        snap = r["sceneBinding"]["snapshot"]
                        assert snap["digest"] == current["digest"] and snap["shot"] == case["shot"]
                        assert r["state"]==("rejected" if expect=="rejected" else "delivered"),r.get("error")
                        assert len(b)==(3 if key=="S06" else 1)
                        status,measures = check_case(key,snap["compiled"],b,expect)
                        actual = r["state"] if status else "outside_spec"
                        row.update(id=r["id"],state=r["state"],actual=actual,technicalPass=actual==expect,
                                   measures=measures,draws=r["counts"]["draws"],judges=r["counts"]["judges"],
                                   steps=[dict(id=t["id"],ms=t["ms"],status=t["status"]) for t in r["trace"]],
                                   ballots=[x["ticketsHash"] for x in b],compiled=snap["compiled"]["digest"])
                        if r["state"]=="delivered":
                            raw,mime=api("runs/"+r["id"]+"/image")
                            assert mime=="image/png" and hashlib.sha256(raw).hexdigest()==r["sha256"]==b[-1]["candidates"][0]["sha256"]
                            row["sha256"]=r["sha256"]
                            if out:
                                row["image"]=key+("-pass.png" if ok else "-err.png")
                                (out/row["image"]).write_bytes(raw)
                        else:
                            assert not r.get("sha256") and r["state"]=="rejected"
                            try:
                                api("runs/"+r["id"]+"/image")
                            except Fault as e:
                                row["retrievalBlocked"]=e.code
                            else:
                                raise AssertionError("rejected image became available")
                    row["elapsedMs"]=round(1000*(time.monotonic()-start))
                    print(key,ok,expect,row["actual"],row["elapsedMs"],flush=True)
                    save()
                    assert row["technicalPass"]
                if key in ("S01","S04"):
                    good,bad=report["cases"][-2:]
                    assert good["sha256"]!=bad["sha256"],"counterexample ignored"
                if key=="S04":
                    original=api("scene/get",dict(id="s04",rev=1))
                    other=api("scene/compile",dict(doc=original["doc"],shot="front"))
                    assert other["geometry"]["window"]==dict(wall="west",screen="left",shelves="perpendicular")
                assert api("scene/get",dict(id=current["id"],rev=1))["digest"]==source
            app.restart()
            for row in report["cases"]:
                if "id" in row:
                    r=api("runs/"+row["id"])
                    assert [b["ticketsHash"] for b in r["reviewBatches"]]==row["ballots"]
                    assert r["state"]==row["state"] and r.get("sha256")==row.get("sha256")
                    assert not r["actions"]
            restored=api("scene/get",dict(id="s06",rev=1))
            t=time.monotonic()
            rerun=wait(run(restored,"offer","repair"))
            assert rerun["state"]=="delivered" and not rerun["actions"] and len(rerun["reviewBatches"])==2
            assert rerun["id"]!=report["cases"][-1]["id"]
            assert api("runs/"+report["cases"][-1]["id"])["state"]=="rejected"
            report["separateRecovery"]=dict(id=rerun["id"],source=report["cases"][-1]["id"],
                outcome="repair",counts=rerun["counts"],state=rerun["state"],
                elapsedMs=round(1000*(time.monotonic()-t)),requests=len(rerun["actions"]))
            rows=report["cases"]
            report.update(technicalChecks=sum(x["technicalPass"] for x in rows),attempts=len(rows),
                delivered=sum(x["state"]=="delivered" for x in rows),
                conforms=sum(x["actual"]=="delivered" for x in rows),
                blocked=sum(x["state"]=="blocked" for x in rows),
                judgedReject=sum(x["state"]=="rejected" for x in rows),
                started=sum("id" in x for x in rows),passAll=True)
    finally:
        report.update(stopped=app.pid is None,processCalls=app.calls)
        save()


if __name__=="__main__":
    dest=evidence_arg(sys.argv)
    with work() as root:
        test(root,dest)
