"""G1. Live grants, active external release, local shots, history, permits and unknown receipts on restore."""
from __future__ import annotations

import argparse
from contextlib import closing
import json
from pathlib import Path
import secrets
import shutil
import sqlite3
import subprocess
import sys
import time

V=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(V),str(V/"tests")]
from p07_review_lab import Lab, identity, digest, packed
from p07_review_accept import grant
from atelier2.common import Fault


def test(lab):
    result={"checks":[],"cases":[]}
    lab.setup()
    api=lab.api
    def note(label,**record):
        result["checks"].append(label)
        result["cases"].append(dict(name=label,**record))
        lab.save("recovery.json",result)
        print(label,flush=True)

    before=api("state")["workspaceId"]
    api("provider/change",dict(kind="world_permission",connection="blue",connectionRev=1,
                               scopeType="world",scopeTarget="*",enabled=True,allowJudge=True))
    assert api("providers")["world_permissions"][0]["enabled"]
    item=api("scene/new",dict(id="page",sample="library"))
    old=lab.wait(api("preview",dict(flow="shot_audit",rev=1,
             scene=dict(id="page",rev=1,shot="offer",outcome="fallback"))),"delivered")
    assert len(old["reviewBatches"])==3
    batch=old["reviewBatches"][-1]
    options=dict(mode="aggregate",id=old["id"],batchNode=batch["id"],batchId=batch["batchId"],threshold=99)
    rec=lab.wait(api("fork",options),"rejected")
    edit=item["doc"]
    edit["people"][1]["height"]=165
    api("scene/save",dict(id="page",rev=1,doc=edit))
    child=api("scene/copy",dict(id="page",rev=2,branch="sibling",newId="aside",fromShot="take"))
    assert child["parent"]["id"]=="page"
    note("two revisions, branch and rejected child",source=old["id"],fork=rec["id"],image=old["sha256"])
    lab.case("authorize","main")
    _,trial=lab.preview()
    assert trial["state"]=="delivered" and len(lab.rows())==6
    body=lab.publish(trial,cap=24)
    assert grant(lab,body)["status"]=="active"
    lab.case("uncertain","main",dropAt=1)
    intent=secrets.token_hex(16)
    code,job=lab.http("/v1/renders",body,intent)
    assert code==202
    unknown=lab.wait(job,"unknown")
    assert len(lab.rows())==1
    ledger=grant(lab,body)
    assert ledger["status"]=="active" and ledger["unknown"]==1
    busy=lab.cli("atelier.py","backup",check=False)
    assert busy["code"]=="backup_busy"
    note("active grant, one lost receipt, running backup refused",ledger=ledger,onlineBackup=busy["code"])
    lab.stop()
    lab.start()
    code,recheck=lab.http("/v1/renders/lookup",body,intent)
    assert code==200 and recheck["id"]==unknown["id"] and recheck["state"]=="unknown"
    assert before==api("state")["workspaceId"] and len(lab.rows())==1
    assert grant(lab,body)==ledger
    lab.stop()
    note("same identity and original unknown after restart",state=recheck["state"],requests=1)
    start=time.perf_counter()
    backup=lab.cli("atelier.py","backup")
    path=Path(backup["path"])
    files=json.loads((path/"manifest.json").read_bytes())["files"]
    assert list((path/"atelier-v2"/"credentials").iterdir())==[path/"atelier-v2"/"credentials"/"archive.dpapi"]
    assert not any(k.startswith("provider-vault/") or k in ("credentials/render.dpapi","credentials/owner.dpapi")
                   for k in files)
    note("offline backup, only archive material",ms=round((time.perf_counter()-start)*1000),
         files=len(files),bytes=backup["bytes"],manifest=backup["manifestSha256"])
    recover=lab.temp.with_name(lab.temp.name+"-new")
    assert recover.parent == lab.temp.parent and recover.parent.name=="review" and not recover.exists()
    recover.mkdir()
    dest=recover/"workspace"
    def restore(*more, target=dest, err=None):
        cmd=[sys.executable,"-I","-B","-X","utf8",str(V/"atelier2/migration.py"),"--backup",str(path),
             "--to",str(target),"--json",*more]
        p=subprocess.run(cmd,cwd=lab.temp,env=lab.env,capture_output=True,timeout=100,creationflags=subprocess.CREATE_NO_WINDOW)
        data=json.loads(p.stdout)
        if err is None:
            assert p.returncode==0 and data["ok"],(p.returncode,data.get("code"),data.get("error"))
        else:
            assert p.returncode and data.get("code")==err,(err,data.get("code"))
        return data

    restore("--apply","--sha256","0"*64,err="restore_changed")
    restore("--apply",target=lab.home/"nested",err="restore_path")
    restore("--apply",target=lab.home,err="restore_exists")
    assert not dest.exists()
    preview=restore()
    assert not preview["applied"] and not dest.exists()
    start=time.perf_counter()
    result2=restore("--apply","--sha256",preview["manifestSha256"])
    assert result2["restoredWorkspaceId"]!=before and result2["externalPaused"] and result2["newCallerCredentials"]
    assert not (dest/"provider-vault").exists()
    restore("--apply",err="restore_exists")
    for kind in ("owner","render"):
        assert identity._load(lab.home,kind)!=identity._load(dest,kind)
    assert identity._load(lab.home,"archive")==identity._load(dest,"archive")
    new=identity.Identity(dest)
    for k in ("owner","render","archive"):
        assert new.actor("Bearer "+identity._load(lab.home,k)) is None
    with closing(sqlite3.connect((dest/"atelier.sqlite").as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
        assert db.execute("SELECT count(*) FROM provider_grants WHERE status='active'").fetchone()[0]==0
        states=[(k,json.loads(payload)["enabled"]) for k,payload in db.execute(
            "SELECT kind,payload FROM provider_settings WHERE kind IN ('connection','permission','judge_permission','world_permission') "
            "AND (kind,id,rev) IN (SELECT kind,id,max(rev) FROM provider_settings GROUP BY kind,id)")]
        assert {k for k,_ in states}=={"connection","permission","judge_permission","world_permission"}
        assert all(not active for _,active in states)
    note("new caller credentials, signed archive retained and grants revoked",
         ms=round((time.perf_counter()-start)*1000),newWorkspace=result2["restoredWorkspaceId"],oldWorkspace=before,
         providersDisabled=len(states),oldCallersAccepted=0,activeGrants=0,archiveCanAuthenticate=False)
    previous=lab.temp,lab.env,lab.home,lab.entry
    lab.temp=recover
    lab.home=dest
    lab.entry=dest/"instance.json"
    cert=recover/"peer.pem"
    shutil.copyfile(previous[0]/"peer.pem",cert)
    lab.env=dict(lab.env,TMP=str(recover),TEMP=str(recover),ATELIER_V2_HOME=str(dest),ATELIER_TEST_CA=str(cert))
    try:
        lab.start()
        assert api("state")["workspaceId"]==result2["restoredWorkspaceId"]
        providers=api("providers")
        assert providers["preferences"]["safetyValve"]["paused"]
        assert not any(c["enabled"] or c.get("configured") for c in providers["connections"])
        assert not any(p["enabled"] or p["allowJudge"] for p in providers["world_permissions"])
        assert all(g["status"]!="active" for g in providers["grants"])
        for prior in (old,rec,trial,unknown):
            now=api("runs/"+prior["id"])
            for k in ("parent","state","trace","reviewBatches","receipt","sceneBinding","sha256"):
                assert prior.get(k)==now.get(k),k
        status,png=lab.http("/api/runs/"+old["id"]+"/image",owner=True)
        assert status==200 and digest(png)==old["sha256"]
        for rev,h in ((1,155),(2,165)):
            assert api("scene/get",{"id":"page","rev":rev})["doc"]["people"][1]["height"]==h
        assert api("scene/get",{"id":"aside"})["parent"]==child["parent"]
        lab.deny("fork/estimate",options,"scene_workspace")
        stale,response=lab.http("/v1/renders",body,secrets.token_hex(16))
        assert stale>=400
        restarted=lab.wait(api("preview",dict(flow="shot_card",rev=1,scene=dict(id="aside",rev=1,shot="offer"))),"delivered")
        assert restarted["sceneBinding"]["snapshot"]["workspace"]==result2["restoredWorkspaceId"]
        assert len(lab.rows())==1
        note("restored history, stale target blocked, explicit offline branch reopens",stale=stale,
              staleResult=response.get("code"),requestsAfterRestore=0,pngSha=digest(png),
              oldTrace=digest(packed(old["trace"])),newLocalRun=restarted["id"])
        lab.stop()
        second=lab.cli("atelier.py","backup")
        assert second["manifestSha256"]!=backup["manifestSha256"]
        note("restored library can back up independently",files=second["files"])
    finally:
        if lab.server:
            lab.stop()
        cert.unlink(missing_ok=True)
        lab.temp,lab.env,lab.home,lab.entry=previous
    result.update(passed=True,externalReceipts=7,realCalls=0)
    lab.save("recovery.json",result)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--temp",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--port",required=True,type=int)
    with Lab(p.parse_args()) as lab:test(lab)
