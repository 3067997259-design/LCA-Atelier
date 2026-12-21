"""Exercise explicit owner CLI permissions and actual approval gates on a new loopback-only pair."""
from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_review_lab import Lab, raster  # noqa: E402
from p07_review_assert import digest, resized  # noqa: E402
from p07_review_faults import permit  # noqa: E402


def exercise(lab):
    records = []
    lab.case("permissions", "main")
    lab.setup()

    def command(group, op, *args, fail=None):
        result = lab.cli("atelier.py", group, op, *map(str, args), check=not fail)
        if fail:
            assert result["ok"] is False and result["code"] in fail.split(), (op, fail, result.get("code"))
        else:
            assert result["ok"] is True
            assert all(word not in json.dumps(result) for word in ('"credential"', '"vault"', '"keyRef"'))
        row = dict(command=[group, op, *map(str, args)])
        row.update({k: v for k, v in result.items() if k in ("rev","code","ok","enabled","connectionRev",
                   "scopeType","scopeTarget","allowJudge","allowCandidates","allowReferences")})
        records.append(row)
        lab.save("permissions.json", records)
        return result

    def read():
        current = command("connection", "permissions", "green")
        assert all(v["connection"]=="green" for key in ("judge_permissions","world_permissions","permissions")
                   for v in current[key])
        return current

    def setopt(op, rev, *flags, connection=1, fail=None):
        return command("connection", op, "green", "--connection-rev", connection, "--expect", rev,
                       *flags, fail=fail)

    initial = read()
    assert initial["connection"]["rev"] == 1 and not initial["world_permissions"]
    assert initial["judge_permissions"][0]["rev"] == 1 and len(initial["permissions"])==3
    command("connection","permissions","missing",fail="connection_missing")
    for flags in ([], ["--candidates","--deny"], ["--candidates","--with-references"], ["--candidates","--candidates"]):
        setopt("judge",1,*flags,fail="args duplicate_option")
    command("connection","judge","green","--expect",1,"--deny",fail="args")
    command("connection","world","green","--connection-rev",1,"--world","demo","--allow",fail="revision_required args")
    for flags in (["--world","demo"], ["--with-judge"], ["--world","*","--allow"],
                  ["--entity","*","--allow"], ["--world","demo","--entity","qing","--allow"],
                  ["--all-worlds","--world","demo","--allow"], ["--world","demo","--allow","--with-judge"],
                  ["--world","demo","--world","demo","--allow"]):
        setopt("world",0,*flags,fail="args duplicate_option")
    setopt("judge",0,"--deny", fail="conflict")
    setopt("world",0,"--world","demo","--allow",connection=2,fail="conflict")
    assert read()==initial and not lab.rows()
    lab.event("negative", operations=len(records), receipts=0)
    off = setopt("judge",1,"--deny")
    assert off["rev"] == 2 and not any(off[k] for k in ("enabled","allowCandidates","allowReferences"))
    lab.deny("estimate",lab.args,"judge_denied")
    cand = setopt("judge",2,"--candidates")
    assert cand["enabled"] and cand["allowCandidates"] and not cand["allowReferences"]
    lab.deny("estimate",lab.args,"judge_denied")
    ok = setopt("judge",3,"--with-references")
    assert ok["enabled"] and ok["allowCandidates"] and ok["allowReferences"]
    assert not lab.rows() and lab.api("estimate",lab.args)["count"] == 11
    lab.event("judge", denyThenCandidateOnlyThenWithReferences=True, receipts=0)

    old = lab.materials["qing-face"]
    face = lab.api("material/import",dict(id=old["id"],version=old["version"],purpose="face",
                   label="limited",data=raster("#284ff5")))
    lab.materials["qing-face"] = face
    lab.api("semantic/binding",dict(id=lab.bindings[1],rev=1,material_version=face["version"]))
    permit(lab, True, conn="blue")
    def denied():
        lab.deny("estimate", lab.args,"material_denied","scope","permission","material_permission","asset_permission")
        assert not lab.rows()
    denied()
    for option, value in (("--entity","room"),("--world","wrong")):
        setopt("world",0,option,value,"--with-judge")
        denied()
    world = setopt("world",0,"--world","demo","--allow")
    assert world["enabled"] and world["scopeTarget"]=="demo" and world["allowJudge"] is False
    denied()
    entity = setopt("world",0,"--entity","qing","--with-judge")
    assert entity["scopeType"]=="entity" and entity["allowJudge"] and entity["scopeTarget"]=="qing"
    estimate = lab.api("estimate",lab.args)
    assert estimate["count"] == 11
    setopt("world",1,"--entity","qing","--deny")
    denied()
    wider = setopt("world",0,"--all-worlds","--with-judge")
    assert wider["scopeTarget"] == "*" and wider["allowJudge"]
    assert lab.api("estimate",lab.args)["count"] == 11
    setopt("world",1,"--all-worlds","--deny")
    denied()
    setopt("world",0,"--world","demo","--allow",fail="conflict")
    setopt("world",1,"--world","demo","--with-judge")
    assert lab.api("estimate",lab.args)["count"] == 11
    lab.event("world", adoptedVersion=face["version"], material=face["id"], receipts=0)

    def material(rev, mode, fail=None):
        return command("material","permission",face["id"],"--version",face["version"],"--connection","green",
                       "--connection-rev","1","--expect",rev,mode,fail=fail)
    material(0,"--deny")
    denied()
    material(0,"--allow",fail="conflict")
    denied()
    material(1,"--allow")
    setopt("world",2,"--world","demo","--deny")
    assert lab.api("estimate",lab.args)["count"] == 11 and not lab.rows()
    final = read()
    assert len(final["world_permissions"]) == 5 and len(final["permissions"])==4
    assert final["judge_permissions"][0]["rev"] == 4
    assert read() == final
    lab.event("material", explicitDenyWins=True, explicitAllowSurvivesStandingRemoval=True, receipts=0)

    _, run = lab.preview()
    assert run["state"]=="delivered" and len(lab.rows())==6
    lab.save("fresh-receipts.json",lab.rows())
    sent = digest(resized(base64.b64decode(raster("#284ff5")),1280))
    seen = [any(p["sha256"]==sent for p in a["images"]) for a in lab.rows() if a["kind"]=="judge"]
    assert seen == [False, True, True], seen
    lab.event("fresh", calls=6, sourceSha=face["image"]["sha256"], sentSha=sent, visibleBySeat=seen, mode="main")
    lab.case("stale","main")
    changed = lab.api("provider/change",dict(kind="connection",id="green",rev=1,name="changed"))
    assert changed["rev"] == 2
    setopt("judge",4,"--deny",fail="conflict")
    setopt("world",3,"--world","demo","--allow",fail="conflict")
    material(2,"--deny",fail="conflict")
    assert read()["judge_permissions"]==final["judge_permissions"]
    fresh = setopt("judge",4,"--candidates",connection=2)
    assert fresh["connectionRev"]==2 and fresh["rev"]==5 and fresh["allowReferences"] is False
    assert not lab.rows()
    lab.event("pass", operations=len(records), refused=sum(not r["ok"] for r in records),
              callsByConfiguration=0, callsByExplicitApproval=6, staleReceiverDenied=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--temp", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--port", type=int, required=True)
    with Lab(p.parse_args()) as client:
        exercise(client)
