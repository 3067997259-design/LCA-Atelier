"""P07 release tests. Always new synthetic workspaces with no external route."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import secrets
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_review_lab import Lab, digest  # noqa: E402
from p07_review_assert import PLAN, check_chain, fingerprint  # noqa: E402
from p07_review_history import history, single  # noqa: E402
from p07_review_faults import faults, revocations, static_paths, verdicts  # noqa: E402
from p07_review_permissions import permissions, embedded, seats, boxed, preset, permissions_reopen, wardrobe  # noqa: E402


def smoke(lab):
    lab.case("trial", "fallback")
    est, trial = lab.preview()
    lab.save("trial-receipts.json", lab.rows())
    lab.event("trial", receipts=len(lab.rows()), state=trial["state"], code=trial.get("code"),
              detail=trial.get("error"), actor=trial.get("errorNode"), keys=list(trial), estimate=list(est))
    assert trial["state"] == "delivered"
    check_chain(lab, trial, "trial", stage="fallback", sends=11, plan=est)
    body = lab.publish(trial, cap=11)
    lab.case("A03", "fallback", scale=True)
    code, item = lab.http("/v1/renders", body, secrets.token_hex(16))
    assert code in (200, 202), (code, item)
    run = lab.wait(item, "delivered")
    lab.save("A03-receipts.json", lab.rows())
    status, png = lab.http("/v1/renders/" + run["id"] + "/image")
    assert status == 200 and isinstance(png, bytes) and len(lab.rows()) == 11
    lab.save("A03.png", png)
    check_chain(lab, run, "A03", stage="fallback", sends=11, plan=est)
    lab.event("smoke", status=status, imageSha=digest(png), id=run["id"], receipts=len(lab.rows()))


def baseline(lab):
    lab.case("trial", "fallback")
    est, trial = lab.preview()
    lab.save("preflight.json", {k: est[k] for k in ("count", "images", "reservations", "seal", "cost")})
    assert est["count"] == len(PLAN) and est["images"] == 5 and est["variableOutput"]
    assert [q["node"] for q in est["reservations"]] == [row[0] for row in PLAN]
    assert all(q["conditional"] for q in est["reservations"][6:])
    assert not any(q["conditional"] for q in est["reservations"][:6])
    check_chain(lab, trial, "trial", stage="fallback", sends=11, plan=est)
    return est, trial


def grant(lab, body):
    matches = [g for g in lab.api("providers")["grants"]
               if g["scope"] == "api" and g["target"] == body["target"]["release"]]
    assert len(matches) == 1
    return {k: matches[0][k] for k in ("target", "status", "cap", "reserved", "confirmed", "unknown",
                                       "released", "remaining", "unused")}


def hold(lab, index):
    end = time.monotonic() + 70
    while len(lab.rows()) < index:
        assert time.monotonic() < end, "no receipt before stop"
        time.sleep(0.1)
    assert lab.rows()[-1]["held"]


def public_case(lab, plan, body, label, outcome, sends, *, race=False, scale=False):
    lab.case(label, outcome, scale=scale, holdAt=1 if race else 0)
    ledger_before = grant(lab, body)
    expected = "rejected" if outcome == "reject" else "delivered"
    route = "/v1/renders"
    if race:
        keys = [secrets.token_hex(16) for _ in range(8)]
        try:
            with ThreadPoolExecutor(max_workers=8) as group:
                replies = list(group.map(lambda k: lab.http(route, body, k), keys))
            codes = [code for code, _ in replies]
            assert codes.count(202) == 1 and codes.count(429) == len(keys)-1, codes
            key, job = keys[codes.index(202)], replies[codes.index(202)][1]
            hold(lab, 1)
            first = grant(lab, body)
            assert first["reserved"] == 11 and first["remaining"] == 0
            assert len(lab.rows()) == 1
            inflight = lab.api("runs/"+job["id"])
            assert len(inflight["actions"]) == 11
            assert [a["state"] for a in inflight["actions"]].count("sending") == 1
            lab.event("A06-race", replies=codes, before=ledger_before, atFirstSend=first,
                      actions=[a["state"] for a in inflight["actions"]])
        finally:
            lab.rpc(op="release")
    else:
        key = secrets.token_hex(16)
        code, job = lab.http(route, body, key)
        assert code == 202, (code, job)
    run = lab.wait(job)
    evidence = check_chain(lab, run, label, stage=outcome if expected == "delivered" else None,
                           sends=sends, state=expected, plan=plan)
    after = grant(lab, body)
    assert after["confirmed"]-ledger_before["confirmed"] == sends
    assert after["released"]-ledger_before["released"] == 11-sends
    assert after["unknown"] == after["reserved"] == 0
    assert after["remaining"] == ledger_before["remaining"] - sends
    status, same = lab.http(route, body, key)
    assert status == 200 and same["id"] == run["id"] and not same["can_retry"]
    status, lookup = lab.http(route+"/lookup", body, key)
    assert status == 200 and lookup == same
    status, changed = lab.http(route, dict(body, request="不同的镜头"), key)
    assert status == 409 and changed["code"] == "key_conflict"
    status, public = lab.http(route+"/"+run["id"])
    assert status == 200 and public == same
    if expected == "delivered":
        status, image = lab.http(public["image_url"])
        assert status == 200 and digest(image) == public["sha256"] == evidence["image"]["sha256"]
    else:
        assert public["code"] == "no_delivery" and not public["ready"]
    assert len(lab.rows()) == sends and grant(lab, body) == after
    lab.event(label+"-replay", before=ledger_before, after=after, sameId=True, sameReceipt=True,
              bodyConflict=409, callsAfterRead=len(lab.rows()))
    return run


def lost(lab, plan, trial):
    body = lab.publish(trial, cap=11)
    lab.case("A07", "main", dropAt=1)
    key = secrets.token_hex(16)
    code, job = lab.http("/v1/renders", body, key)
    assert code == 202, (code, job)
    run = lab.wait(job)
    assert len(lab.rows()) == 1 and lab.rows()[0]["drop"]
    check_chain(lab, run, "A07", stage=None, sends=1, state="unknown", unknown=1, plan=plan)
    record = grant(lab, body)
    assert record["unknown"] == 1 and record["remaining"] == record["released"] == 10
    first = fingerprint(lab.rows())
    pid = lab.server.pid
    lab.stop()
    lab.start()
    assert pid != lab.server.pid and grant(lab, body) == record
    code, item = lab.http("/v1/renders/lookup", body, key)
    assert code == 200 and item["id"] == run["id"] and item["state"] == "unknown" and not item["can_retry"]
    assert item["code"] == "pending_review"
    cli = lab.cli("render.py", "--body-stdin", "--lookup", "--key", key, body=body, check=False)
    assert cli.get("id") == run["id"] and cli.get("state") == "unknown", list(cli)
    code, blocked = lab.http("/v1/renders", dict(body, request="预算证明，另一笔订单"), secrets.token_hex(16))
    assert code == 429 and blocked["code"] == "budget"
    assert first == fingerprint(lab.rows()) and grant(lab, body) == record
    lab.event("A07-cold", before=pid, after=lab.server.pid, sameWorkspace=body["target"]["workspace_id"],
              oldIntent=fingerprint([key,body]), ledger=record, lookup={"HTTP": item["state"], "CLI": cli["state"]},
              unrelatedIntentBlocked=code, receiptHashBeforeAndAfter=first, receipts=1)


def cli_case(lab, plan, trial):
    body = lab.publish(trial, cap=11)
    lab.case("A03-CLI", "fallback")
    caps = lab.cli("render.py", "--capabilities")
    assert caps["capabilities"]["target"] == body["target"]
    key = secrets.token_hex(16)
    submitted = lab.cli("render.py", "--body-stdin", "--key", key, "--submit-only", body=body)
    assert submitted["ok"] and submitted["http"] == 202
    rid = submitted["id"]
    path = lab.temp / "cli-result.png"
    got = lab.cli("render.py", "--id", rid, "--out", str(path), "--timeout", "80")
    assert got["ok"] and got["id"] == rid and path.is_file()
    status = lab.cli("render.py", "--status", rid)
    assert status["state"] == "delivered" and got["job"] == status["job"]
    png = path.read_bytes()
    assert digest(png) == status["job"]["sha256"]
    data = check_chain(lab, lab.wait(rid), "A03-CLI", stage="fallback", sends=11, plan=plan, via_cli=png)
    assert grant(lab, body)["remaining"] == 0
    lab.event("CLI", id=rid, submitted=submitted["http"], status=status["job"]["state"],
              pngSha=data["image"]["sha256"], ledger=grant(lab,body))


def matrix(lab):
    plan, trial = baseline(lab)
    preferences = lab.api("providers")["preferences"]["safetyValve"]
    lab.case("A06-short", "main")
    body = lab.publish(trial, cap=10)
    before = grant(lab, body)
    code, data = lab.http("/v1/renders", body, secrets.token_hex(16))
    assert code == 429 and data["code"] == "budget", (code, data)
    assert not lab.rows() and grant(lab, body) == before
    lab.event("A06-short", receipts=0, charge=before, requested=11, http=code, reason=data["code"])
    body = lab.publish(trial, cap=11)
    public_case(lab, plan, body, "A01", "main", 6, race=True)
    body = lab.publish(trial, cap=30)
    public_case(lab, plan, body, "A02", "repair", 8)
    public_case(lab, plan, body, "A03", "fallback", 11, scale=True)
    public_case(lab, plan, body, "A04", "reject", 11)
    lost(lab, plan, trial)
    cli_case(lab, plan, trial)
    config = lab.api("providers")
    assert config["preferences"]["safetyValve"] == preferences and config["todayApiCount"] == 48
    lab.event("matrix", todayApiCount=config["todayApiCount"], unchangedSafetyValve=preferences)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--temp", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--port", required=True, type=int)
    modes = {"smoke": smoke, "matrix": matrix, "history": lambda lab: history(lab, baseline), "single": single,
             "faults": lambda lab: faults(lab, hold), "revoke": lambda lab: revocations(lab, hold),
             "decisions": verdicts, "paths": static_paths, "gui": None, "embedded": embedded,
             "seats": seats, "permissions": lambda lab: permissions(lab,baseline), "module": boxed, "preset": preset,
             "skill": lambda lab: preset(lab,"skill"), "reopen": permissions_reopen,
             "reopenbasic": lambda lab: permissions_reopen(lab,"basic"),
             "reopenworld": lambda lab: permissions_reopen(lab,"world"), "wardrobe": wardrobe}
    p.add_argument("--mode", required=True, choices=modes)
    args = p.parse_args()
    with Lab(args) as lab:
        lab.setup()
        if args.mode == "gui":
            from p07_review_gui import gui
            gui(lab,baseline)
        else:
            modes[args.mode](lab)


if __name__ == "__main__":
    main()
