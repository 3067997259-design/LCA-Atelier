"""Hands-on empty-product drill. Windows only. Never opens a pre-existing data directory.

Run only on a clean standalone P07 tree. Bootstraps both real default launcher paths
and leaves their *synthetic* libraries in place, stopped, for inspection by the operator.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import subprocess
import sys
import time

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V/"tests"), str(V)]
from p07_support import App, PY, evidence_arg, fingerprint, hash_value, work, version, write_json
from p07_ui import browser, click, close, guide, snap, submit
from model_fixture import process_record
from atelier2 import control

DATA = V.parent/"data"


def space(path):
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def checksum(folder):
    return {p.relative_to(folder).as_posix(): fingerprint(p) for p in folder.rglob("*") if p.is_file()}


class Launch(App):
    def __init__(self, folder, report, demo):
        super().__init__(folder, 19241 if demo else 19240)
        self.env.pop("ATELIER_V2_PORT")
        self.env.pop("ATELIER_V2_HOME")
        self.demo = demo
        self.home = DATA / ("demo" if demo else "atelier-v2")
        self.suffix = "Demo" if demo else "Atelier"
        self.report = report

    def invoke(self, name, *args, error=None):
        cmd = V/(name+".cmd")
        assert cmd.is_file()
        before = time.monotonic()
        cp = subprocess.run([str(cmd), *map(str,args), "--json"], env=self.env, cwd=V,
                            capture_output=True, timeout=120, creationflags=subprocess.CREATE_NO_WINDOW)
        ms = round((time.monotonic()-before)*1000)
        try:
            obj=json.loads(cp.stdout)
        except ValueError:
            raise AssertionError((name, args[:1], cp.returncode, cp.stderr.decode("utf8","replace")[-260:]))
        self.report["calls"].append(dict(command=name+".cmd", args=list(args[:2]) if name in ("atelier","Demo") else [],
                                         ms=ms, status=cp.returncode, error=obj.get("code")))
        if error:
            assert cp.returncode!=0 and not obj.get("ok") and obj["code"]==error, (name,obj.get("code"),error)
        else:
            assert not cp.returncode and obj.get("ok"), (name,args[:2],obj.get("code"),obj.get("error"))
        return obj

    def cli(self, *args, error=None):
        return self.invoke("Demo" if self.demo else "atelier", *args, error=error)

    def diagnose(self):
        return self.invoke("Diagnose-Demo" if self.demo else "Diagnose")

    def start(self):
        assert self.pid is None
        status = self.invoke("Start-"+self.suffix,"--no-browser")
        assert not status["reused"] and not status["opened"] and not status["alternate"]
        self.pid,self.url,self.info = status["pid"],status["url"],status
        self.meta=process_record(self.pid)
        assert self.meta["alive"]
        self.report["processes"].append(self.meta)
        assert self.url=="http://127.0.0.1:"+str(self.port)
        record = self.diagnose()
        assert record["running"] and record["pid"]==self.pid
        self.identity=record["workspaceId"]
        self.report["starts"].append(dict(name=self.suffix,workspace=self.identity,port=self.port,version=record["version"]))
        assert control.visit(self.home,"/api/state")["demo"] is self.demo
        return status

    def stop(self):
        if self.pid is None:return
        assert process_record(self.pid)["ticks"]==self.meta["ticks"]
        assert self.diagnose()["workspaceId"]==self.identity
        info=self.invoke("Stop-"+self.suffix)
        assert info["stopped"] and info["pid"]==self.pid
        for _ in range(100):
            now=process_record(self.pid)
            if not now or not now["alive"] or now["ticks"]!=self.meta["ticks"]: break
            time.sleep(.05)
        else: raise AssertionError("process has not exited")
        self.meta["exited"]=True
        self.pid=None
        assert not (self.home/"instance.json").exists() and not self.diagnose()["running"]


def run(folder, out):
    if not __debug__ or DATA.exists() or DATA.resolve()!=DATA or V.parent.name!="v2-p07":
        raise RuntimeError("Requires an empty P07 delivery with no data directory. No action taken.")
    report=dict(version=version(), calls=[], processes=[], starts=[], checks=[], realModels=0, passed=False,
                scope="Windows cmd --no-browser and private Chromium for the local one-use launch link")
    start=time.monotonic()
    def note(label,**kw):
        entry=dict(step=label, elapsed=round(time.monotonic()-start,3), bytes=space(DATA), **kw)
        print(entry, flush=True)
        report["checks"].append(entry)
        write_json(out/"day.json",report)
    demo,daily=Launch(folder,report,True),Launch(folder,report,False)
    try:
        with demo,daily:
            assert demo.identity!=daily.identity and demo.pid!=daily.pid
            old=demo.identity
            assert not demo.cli("scene","list")["scenes"] and not daily.cli("scene","list")["scenes"]
            demo.invoke("Reset-Demo",error="demo_busy")
            daily.invoke("Backup-Atelier",error="backup_busy")
            note("separate daily and demo, busy reset/backup refused")
            demo.cli("scene","new","--sample","roof","--id","terrace")
            row=demo.cli("scene","edit","terrace","--expect",1,"--set","people.1.height=165")
            assert row["rev"]==2 and row["doc"]["people"][1]["height"]==165
            assert demo.cli("scene","diff","terrace","--rev",1,"--other",2)["changes"]
            a=("terrace","--rev",2,"--shot","stand","--flow","shot_audit","--outcome","fallback")
            assert demo.cli("scene","estimate",*a)["count"]==0
            result=demo.cli("scene","run",*a,"--wait",60)
            assert result["state"]=="delivered" and result["ready"]
            assert not daily.cli("scene","list")["scenes"]
            note("five card commands", delivery=result["sha256"], run=result["id"], rev=2)
            with browser(demo,folder/"launch1",report,out) as p:
                p.locator("#scenes:not([hidden])").wait_for()
                assert p.locator("#models").is_disabled() and p.locator("#savePill").is_hidden()
                snap(p,out,"welcome")
                click(p,"open","terrace")
                guide(p)
                assert p.locator("#sc-metrics span").filter(has_text="标称差").text_content()=="标称差4 cm"
                click(p,"group","people")
                assert p.locator('[data-path="people.1.height"]').input_value()=="165"
                p.locator("#sc-flow").select_option("shot_guided")
                p.locator("#sc-variant").wait_for()
                assert p.locator("#sc-variant").input_value()=="D"
                click(p,"canvas")
                p.locator("#canvas:not([hidden]) #shotPick").wait_for()
                assert not p.locator("#request").is_visible() and p.locator("#publish").is_disabled()
                assert p.locator("[data-inline-request]").count()==0
                p.locator("#flowsBtn").click()
                p.locator(".flow-picker [data-act=new]").click()
                assert p.locator("#modal input[value=model]").count()==0
                assert p.locator("#modal input:checked").input_value()=="shot-card"
                close(p)
                p.locator("#flowsBtn").click()
                p.locator(".flow-picker [data-act=duplicate]").click()
                p.locator('#modal input[name=name]').fill("风过长廊 · 带引导")
                submit(p)
                p.locator("#flowName").filter(has_text="风过长廊").wait_for()
                snap(p,out,"guide-canvas")
                p.locator("#try").click()
                p.locator("#scenes:not([hidden]) #sc-flow option:checked").filter(has_text="风过长廊").wait_for(state="attached")
                guide(p)
                flow=p.locator("#sc-flow").input_value()
                assert flow!="shot_guided" and p.locator("#sc-variant").input_value()=="D", (flow,p.locator("#sc-variant").input_value())
                assert p.locator("#sc-outcome").is_enabled()
                p.locator("#sc-outcome").select_option("repair")
                click(p,"estimate")
                p.locator("dialog[open] .sc-sheet").first.wait_for()
                assert "0 外发" in p.locator("#modal").inner_text()
                submit(p)
                p.locator("#history:not([hidden]) .history-art img").wait_for(timeout=45000)
                p.locator("#detail .proof-batch").nth(1).wait_for()
                snap(p,out,"repair")
                assert not report["sessions"][-1]["http"]
            rows=demo.cli("scene","runs","terrace")["runs"]
            assert len(rows)==2 and rows[0]["outcome"]=="repair" and rows[0]["state"]=="delivered"
            note("custom guided template on canvas and exact demo history",runs=[i["id"] for i in rows])
            doc=daily.cli("scene","new","--sample","library","--id","ontour")
            plan=daily.cli("flow","plan","branch","--expect",1)
            new=daily.cli("release","publish","branch","--expect",1,"--epoch",plan["epoch"],"--approval",plan["approval"])
            assert new["active"]!=plan["active"]
            daily.cli("release","rollback",plan["active"],"--epoch",new["epoch"])
            note("daily published and rolled back", releases=[plan["active"],new["active"],plan["active"]])
            demo.restart()
            assert demo.identity==old and demo.cli("scene","runs","terrace")["runs"]==rows
            assert row["doc"]==demo.cli("scene","show","terrace")["doc"]
            with browser(demo,folder/"launch2",report,out,1600,900) as p:
                click(p,"open","terrace")
                guide(p)
                p.locator('[data-tab=history]').click()
                p.locator('#runRows [data-job="'+result["id"]+'"]').click()
                p.locator("#detail .proof-batch").nth(2).wait_for()
                assert "165" in p.locator("#detail .proof-head").inner_text()
                snap(p,out,"cold")
            assert daily.cli("scene","show","ontour")["doc"]==doc["doc"]
            note("second browser and same workspace after cold start")
        backup=daily.invoke("Backup-Atelier")
        assert Path(backup["path"]).parent==daily.home/"backups"
        demo_backup=demo.cli("backup")
        before=checksum(demo.home)
        rotated=demo.invoke("Reset-Demo")
        saved=Path(rotated["saved"])
        assert rotated["reset"] and saved.parent==DATA and saved.name.startswith("demo-saved-")
        assert before==checksum(saved) and not demo.home.exists()
        note("stopped saves, demo rotated without data loss", unchangedFiles=len(before),
             backup=backup["manifestSha256"],demoBackup=demo_backup["manifestSha256"])
        with demo:
            assert demo.identity!=old and not demo.cli("scene","list")["scenes"]
        with daily:
            assert daily.identity==report["starts"][1]["workspace"]
            assert daily.cli("scene","show","ontour")["doc"]==doc["doc"]
        assert all(p.get("exited") for p in report["processes"]) and version()==report["version"]
        report["passed"]=True
        note("fresh demo and independent daily reopen")
    finally:
        report["passed"]=report["passed"] and demo.pid is None and daily.pid is None
        report["netBeforeTestCleanup"]=space(DATA)
        write_json(out/"day.json",report)


if __name__=="__main__":
    out=evidence_arg(sys.argv)
    if not out:raise RuntimeError("Choose a new evidence directory")
    with work() as folder:run(folder,out)
