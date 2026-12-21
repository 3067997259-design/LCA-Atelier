"""P07 replacement for probe_lifecycle. Four actual launchers, pressure and cold receipts.

No copied runtime, no previous workspace, no forced termination, one assigned loopback port.
Only the independent public Render client and launchers access product functionality.
"""
from __future__ import annotations

import concurrent.futures
import json
from pathlib import Path
import secrets
import socket
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_qa_lab import HOST, Lab, guarded_network, instance_start, options, owned_paths, port_free, require, sha, wire, write


def quiet(port):
    with socket.socket() as s:
        s.settimeout(.2)
        return s.connect_ex((HOST,port)) != 0


def run(lab):
    sys.path.insert(0,str(lab.prog))
    try:
        from render import Client, Problem, verify_png
    finally:
        sys.path.pop(0)
    guarded_network()
    descriptor = lab.home/"instance.json"
    owned_paths(lab.home)
    require(not lab.home.exists(),"A new synthetic library is required")
    tag = secrets.token_hex(5)
    info = {"source":"adapted probe_lifecycle", "inherited":sha((lab.prog/"tests/probe_lifecycle.py").read_bytes()),
            "tag":tag, "port":lab.port,"offline":True, "realCalls":0, "processes":[], "tests":[]}

    def save():
        write(lab.proof/"lifecycle.json",info)

    def note(name,**facts):
        fact = dict(name=name,**facts)
        info["tests"].append(fact)
        lab.log("case",**fact)
        print(name,round(time.monotonic()-lab.start,2),flush=True)

    def remember(start):
        record=lab.descriptor()
        require(record["pid"]==start["pid"] and start["url"]==f"http://{HOST}:{lab.port}" and
                not start["opened"], "P07 identity mismatch")
        created=instance_start(record["pid"])
        require(created and record["port"]==lab.port,"Not our running process")
        lab.desc=record
        lab.created=created
        info["processes"].append({"pid":record["pid"],"created":created})
        lab.log("started",service=record["pid"],created=created,port=lab.port)
        return record["pid"]

    def check_owner():
        require(lab.descriptor()==lab.desc and instance_start(lab.desc["pid"])==lab.created,
                "Ownership changed before fixture action")

    def verify_gone(index):
        meta=info["processes"][index]
        until=time.monotonic()+15
        while instance_start(meta["pid"])==meta["created"] and time.monotonic()<until:
            time.sleep(.08)
        require(instance_start(meta["pid"])!=meta["created"],"Original process still alive")
        meta["exited"]=True
        lab.log("exit",**meta)

    def lose_record(name):
        check_owner()
        owned_paths(descriptor)
        scratch=lab.root/(name+"-held.json")
        owned_paths(scratch)
        require(not scratch.exists() and descriptor.parent==lab.home and lab.home.parent==lab.root,
                "Expect test workspace only")
        current=descriptor.read_bytes()
        descriptor.rename(scratch)
        return current

    def launcher(script,*args):
        return lab.child(script+".cmd",[*args,"--json"],timeout=180,cmd=True)

    start_gate=threading.Barrier(4)

    def boot(i):
        start_gate.wait(timeout=12)
        start=launcher("Start-Atelier","--no-browser")
        link=Path(start["entry"])
        owned_paths(link)
        require(link.parent==lab.home/"launch" and link.is_file(),"Launch grant escaped")
        return start

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            grants=list(pool.map(boot,range(4)))
        first=remember(grants[0])
        require({g["pid"] for g in grants}=={first} and len({g["entry"] for g in grants})==4 and
                sum(not g["reused"] for g in grants)==1 and len({g["url"] for g in grants})==1,
                "Four launchers did not converge")
        check=launcher("Diagnose")
        require(lab.owner("run","list")["total"]==1 and check["active"]=="V1","Fresh check release")
        target=lab.render("--capabilities")["capabilities"]["target"]
        require(target["mode"]=="local" and target["release"]=="V1","Unexpected release")
        note("four_launchers",daemons=1,grants=4,pid=first,release=target["release"])
        for name in ("Diagnose","Start-Atelier"):
            previous=lose_record(name)
            status=launcher(name,*(["--no-browser"] if name=="Start-Atelier" else []))
            require(status["pid"]==first and status.get("running",status.get("reused")) and
                    descriptor.read_bytes()==previous,"Lost descriptor did not recover")
            note("lost_record",caller=name,pid=first,identicalBytes=True)

        client=Client(lab.home,time.monotonic()+235)
        barrier=threading.Barrier(24)

        def order(i,wait=False,lookup=False):
            request={"request":f"合成潮汐 {tag} · 第 {i+1} 号记录","context":{"encounter":i+1,"place":"coast"}}
            if wait:
                barrier.wait(timeout=15)
            try:
                return client.get_or_submit("/v1/renders/lookup" if lookup else "/v1/renders",
                                             body=wire(request),key=f"lifecycle-{tag}-{i}")
            except Problem as problem:
                if problem.http==429:
                    return 429,{}
                raise
        with concurrent.futures.ThreadPoolExecutor(max_workers=24) as pool:
            replies=list(pool.map(lambda i:order(i,True),range(24)))
        taken={i:x for i,(code,x) in enumerate(replies) if code==202}
        busy=[i for i,(code,_) in enumerate(replies) if code==429]
        require(16<=len(taken)<24 and len(taken)+len(busy)==24 and
                all(r["release"]=="V1" and r["pending"] for r in taken.values()) and
                len({x["id"] for x in taken.values()})==len(taken),"No pressure observed or duplicate ownership")
        repeat=max(taken)
        code,again=order(repeat)
        require(code==200 and again["id"]==taken[repeat]["id"],"Previously accepted key was charged again")
        note("pressure",sent=24,accepted=len(taken),busy=len(busy),sameAccepted=again["id"],
             distinctIds=[x["id"] for x in taken.values()])
        check_owner()
        begin=time.monotonic()
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            stop=pool.submit(launcher,"Stop-Atelier")
            while not quiet(lab.port) and time.monotonic()-begin<6:
                time.sleep(.045)
            require(quiet(lab.port) and descriptor.is_file() and not stop.done(),"No shutdown drain observed")
            note("restart_while_draining",portClosed=True,oldRecordPresent=True)
            reopen=pool.submit(launcher,"Start-Atelier","--no-browser")
            stopped=stop.result(timeout=180)
            new=reopen.result(timeout=180)
        verify_gone(0)
        second=remember(new)
        delta=round(time.monotonic()-begin,3)
        require(stopped["pid"]==first and second!=first and not new["reused"] and delta<150,
                "Old service did not drain cleanly")
        probe=launcher("Diagnose")
        require(probe["unknown"]==0 and probe["active"]=="V1" and probe["pid"]==second and
                lab.render("--capabilities")["capabilities"]["target"]==target, "Identity changed after restart")
        # P07 binds a live Client to PID, proof and instance. It must not continue on a new daemon.
        try:
            client.get_or_submit("/v1/capabilities")
        except Problem as problem:
            require(problem.code=="server","Wrong error on a stale connection")
        else:
            raise AssertionError("Stale process accepted")
        note("new_server",pid=second,drain_s=delta,unknown=0,stableWorkspace=True,staleClientRefused=True)
        client=Client(lab.home,time.monotonic()+160)
        records=lab.owner("run","list")
        require(records["total"]==len(taken)+1 and len({x["job"] for x in records["runs"]})==records["total"],
                "Repeated or unobserved submission")
        images={}
        for i,prior in taken.items():
            code,row=order(i,lookup=True)
            require(code==200 and row["state"]=="delivered" and row["id"]==prior["id"] and
                    row["release"]=="V1","Wrong job after restart")
            code,raw=client.get_or_submit(row["image_url"],image=True)
            verify_png(row,raw)
            require(code==200 and sha(raw)==row["sha256"],"Image integrity")
            images[row["id"]]=sha(raw)
            if i in (min(taken),repeat):
                detail=lab.owner("run","show",row["id"])
                require(detail["context"]["encounter"]==i+1 and not detail["actions"],"Wrong order context")
                with (lab.proof/f"item-{i:02d}.png").open("xb") as f:
                    f.write(raw)
        require(len(set(images.values()))==len(taken) and lab.owner("run","list")["total"]==records["total"],
                "Lookup altered state")
        # Only the first rejected key is explicitly resubmitted. No unknown result is retried.
        code,received=order(busy[0])
        require(code==202,"A never-accepted key became permanently blocked")
        outcome=lab.owner("run","show",received["id"],"--wait","60")
        require(outcome["state"]=="delivered" and not outcome["actions"] and
                lab.owner("run","list")["total"]==records["total"]+1, "Fresh acceptance after 429")
        require({p.name for p in lab.home.glob("credentials/*.dpapi")}==
                {"owner.dpapi","render.dpapi","archive.dpapi"},"Unexpected credentials")
        note("recover_receipts",restored=len(images),sha256=images,unknown=probe["unknown"],
             newAfter429=1,repostedOldAfterRestart=0)
        lose_record("Stop-Atelier")
        result=launcher("Stop-Atelier")
        require(result.get("stopped") and result["pid"]==second and not descriptor.exists(),"Missing stop")
        verify_gone(1)
        port_free(lab.port)
        lab.desc=None
        note("lost_record_stop",pid=second,descriptorRemoved=True,portReleased=True)
        info["passed"]=True
    finally:
        if lab.desc is None and descriptor.is_file():
            # A failed assertion during cold launch can still leave our own authenticated instance.
            # Resolve the workspace and prove the descriptor/instance before normal cleanup.
            current=lab.descriptor()
            check=launcher("Diagnose")
            require(check.get("pid")==current["pid"] and check.get("running"),"Foreign test target")
            lab.desc=current
            lab.created=instance_start(current["pid"])
        lab.finish()
        save()


def main():
    lab=Lab(options().parse_args())
    lab.preflight()
    run(lab)


if __name__=="__main__":
    main()
