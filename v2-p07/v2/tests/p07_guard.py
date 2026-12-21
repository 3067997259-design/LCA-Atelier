"""G1. Wrong edition, nested and redirected homes and authenticated cross-instance isolation.

v3.1's common.py (only) is copied as plain source into the disposable fixture. It is never
run in place. Neither a real old home nor any installed service is consulted.
"""
from __future__ import annotations
import _winapi
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from unittest.mock import patch

V=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(V),str(V/"tests")]
from p07_support import App,work,evidence_arg,write_json,version,fingerprint
from model_fixture import process_record
import atelier
import lca_sim
import render
from atelier2 import common,control,migration
from atelier2.common import Fault


def run(root,out):
    report=dict(version=version(),checks=[],processes=[],noOldRuntime=True,oldLibraries=0)
    cases=report["checks"]
    def save():
        if out:write_json(out/"guard.json",report)
    def noted(case,**detail):
        cases.append(dict(case=case,**detail))
        save()
    def refused(fn,*valid):
        try:fn()
        except (RuntimeError,render.Problem,Fault) as ex:
            code=getattr(ex,"code","runtime")
            assert code in valid,(code,valid,str(ex)[:180])
            return code
        raise AssertionError(("unexpected success",valid))
    root=root.resolve()
    assert root.is_relative_to(Path(os.environ["TMP"]).resolve()) and root.name.startswith("p07-test-")
    a,b=App(root,19269),App(root,19270)
    snap=root/"backup"
    snap.mkdir()
    marks=common.SPACE_MARKS
    for name in marks:
        shell=root/("parent-"+name)
        shell.mkdir()
        marker=shell/name
        marker.write_bytes(b"synthetic")
        token=fingerprint(marker)
        p=shell/"child"
        mock=root/"m"
        with patch.dict(os.environ,ATELIER_V2_HOME=str(p)):
            codes=[refused(common.home_path,"legacy_home"),
                   refused(render.home_dir,"legacy_home"),
                   refused(lambda:lca_sim.MockLCA(mock,p),"runtime"),
                   refused(lambda:lca_sim.MockLCA(p,b.home),"runtime"),
                   refused(lambda:migration._paths(snap,p),"restore_path")]
        assert not p.exists() and not mock.exists() and token==fingerprint(marker)
        noted("nested",marker=name,codes=codes,writes=0)
    partial=root/".partial-new"
    with patch.dict(os.environ,ATELIER_V2_HOME=str(partial)):
        for op in (common.home_path,render.home_dir):
            refused(op,"legacy_home")
    for prefix in ("", "v2","v2-m2","v2-m24","v2-m25","v2-m26","v2-m31"):
        # Lexical guards only. Do not even inspect an old data directory.
        path=V.parent.parent/prefix/"data"/"atelier-v2"
        assert common.legacy_home(path) and render.legacy_home(path) and lca_sim._is_legacy_home(path)
        noted("legacy-lexical",prefix=prefix,touched=False)
    fake=root/"old-m31"
    fake.mkdir()
    (fake/"edition.m31").write_bytes(b"atelier-m31-v1\n")
    (fake/"atelier.sqlite").write_bytes(b"synthetic-closed-old")
    initial={p.name:fingerprint(p) for p in fake.iterdir()}
    def cli(home,file,args,expected):
        env=dict(a.env,ATELIER_V2_HOME=str(home))
        p=subprocess.run([sys.executable,"-I","-B","-X","utf8",str(V/file),*args,"--json"],
                env=env,cwd=root,timeout=100,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
        obj=json.loads(p.stdout)
        assert p.returncode and obj.get("code") in expected, (file,args,obj.get("code"),p.returncode)
        return obj["code"]
    for file,args in [("atelier.py",["start","--no-browser"]),("atelier.py",["stop"]),
                ("atelier.py",["diagnose"]),("atelier.py",["backup"]),("atelier.py",["flow","list"]),
                ("render.py",["--capabilities"])]:
        code=cli(fake,file,args,["legacy_home"])
        noted("closed-fake-v3.1",app=file,operation=args[0],code=code)
    assert initial=={p.name:fingerprint(p) for p in fake.iterdir()}
    for port in common.LEGACY_PORTS:
        with patch.dict(os.environ,ATELIER_V2_PORT=str(port)):
            code=refused(atelier._port,"legacy_port")
        noted("protected-port",port=port,code=code,sockets=0)
    hard=root/"hard"
    hard.mkdir()
    (hard/"edition.p07").write_bytes(common.EDITION_MARK)
    (hard/"atelier.sqlite").hardlink_to(fake/"atelier.sqlite")
    with patch.dict(os.environ,ATELIER_V2_HOME=str(hard)):
        assert refused(atelier._prepare_home,"unsafe_path")
        assert refused(lambda:lca_sim._check_plain_path(hard/"atelier.sqlite"),"runtime")
        assert refused(lambda:render.local_path(hard/"atelier.sqlite"),"path")
    noted("hard-link",writes=0)
    junction=root/"redirect"
    _winapi.CreateJunction(str(fake),str(junction))
    try:
        assert junction.is_junction() and junction.resolve()==fake and junction.parent==root
        with patch.dict(os.environ,ATELIER_V2_HOME=str(junction/"nested")):
            for fn,code in [(atelier._prepare_home,"unsafe_path"),(render.home_dir,"path"),
                       (lambda:lca_sim.MockLCA(junction/"nested",b.home),"runtime"),
                       (lambda:migration._paths(snap,junction/"nested"),"unsafe_path")]:
                assert refused(fn,code)
        assert initial=={p.name:fingerprint(p) for p in fake.iterdir()}
        noted("junction",writes=0)
    finally:
        if junction.is_junction() and junction.parent==root and junction.resolve()==fake:
            junction.rmdir()
    lib=root/"read-only-regression"/"v2-m31"/"v2"/"atelier2"/"common.py"
    lib.parent.mkdir(parents=True)
    old_source=V.parent.parent/"v2-m31/v2/atelier2/common.py"
    shutil.copyfile(old_source,lib)
    spec=importlib.util.spec_from_file_location("oldcommon_p07",lib)
    copied=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(copied)
    print("directory guards",len(cases),flush=True)
    def track(app):
        meta=process_record(app.pid)
        assert meta and meta["alive"]
        report["processes"].append(meta)
    def has_exited():
        for p in report["processes"]:
            for _ in range(80):
                now=process_record(p["pid"])
                if now is None or now["ticks"]!=p["ticks"] or not now["alive"]:
                    p.update(exited=True)
                    break
                time.sleep(.1)
            assert p.get("exited")
    with a,b:
        track(a)
        track(b)
        src=a.home/"instance.json"
        dest=b.home/"instance.json"
        targets=[control.visit(x.home,"/api/state")["workspaceId"] for x in (a,b)]
        assert targets[0]!=targets[1] and a.port!=b.port
        with patch.dict(os.environ,ATELIER_V2_HOME=str(a.home)):
            try:copied.home_path()
            except copied.Fault as ex:assert ex.code=="legacy_home"
            else:raise AssertionError("v3.1 guard accepted p07")
            noted("reverse-v3.1-copied-common",source=fingerprint(lib),changed=False)
            assert refused(atelier.reset_demo,"demo_only")
            assert refused(lambda:lca_sim.MockLCA(a.home/"nested",b.home),"runtime")
        backup=src.read_bytes()
        info=json.loads(backup)
        assert info["pid"]==a.pid and process_record(a.pid)["ticks"]==report["processes"][0]["ticks"]
        assert info["port"]==a.port and a.home.resolve().parent==root
        for label,rewrite in (("foreign",dest.read_bytes()),("wrong_nonce",json.dumps(dict(info,instance="f"*32)).encode()),
                              ("wrong_pid",json.dumps(dict(info,pid=b.pid)).encode())):
            src.write_bytes(rewrite)
            try:
                codes=[cli(a.home,"atelier.py",["stop"],["not_running"]),
                       cli(a.home,"atelier.py",["diagnose"],["foreign"]),
                       cli(a.home,"render.py",["--capabilities"],["server"]),
                       refused(lambda:lca_sim._public_request(a.home,"GET","/v1/capabilities"),"runtime")]
            finally:
                src.write_bytes(backup)
            for i,app in enumerate((a,b)):
                meta=process_record(app.pid)
                assert meta["alive"] and meta["ticks"]==report["processes"][i]["ticks"]
                assert control.visit(app.home,"/api/state")["workspaceId"]==targets[i]
            noted("wrong-instance",variant=label,codes=codes,stillAlive=2)
        for app in (a,b):
            cap=render.Client(app.home,time.monotonic()+10).get_or_submit("/v1/capabilities")
            status,mime,raw=lca_sim._public_request(app.home,"GET","/v1/capabilities")
            assert status==cap[0]==200 and json.loads(raw)==cap[1]
        noted("real-identity",clients=["author","render","mock"],workspaces=len(targets))
    has_exited()
    checkout=root/"checkpoint"
    checkout.mkdir()
    target=checkout/"m"
    snap2=a.cli("backup")
    for name in marks:
        parent=root/("parent-"+name)
        assert refused(lambda:migration._paths(Path(snap2["path"]),parent/"child"),"restore_path")
    relocation=Path(snap2["path"])/"atelier-v2"
    with patch.dict(os.environ,ATELIER_V2_HOME=str(relocation)):
        refused(atelier._prepare_home,"legacy_home")
    for key in ["credentials/archive.dpapi","credentials/render.dpapi","credentials/owner.dpapi"]:
        path=a.home/key
        content=path.read_bytes()
        path.rename(target)
        try:
            code=a.cli("start","--no-browser",error="identity_missing")["code"]
            assert not path.exists() and not (a.home/"instance.json").exists()
            noted("missing-identity",file=key,code=code,regenerated=False)
        finally:
            target.rename(path)
        assert path.read_bytes()==content
    with a:
        track(a)
        assert control.visit(a.home,"/api/state")["workspaceId"]==targets[0]
    has_exited()
    assert initial=={p.name:fingerprint(p) for p in fake.iterdir()}
    report.update(passed=True,syntheticLegacyFilesUnchanged=True,protectedPortsOpened=0)
    save()
    print(len(cases),"checks",flush=True)


if __name__=="__main__":
    out=evidence_arg(sys.argv)
    with work() as temp:run(temp,out)
