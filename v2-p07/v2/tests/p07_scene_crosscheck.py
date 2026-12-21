"""Independent P07 joins: storyboard time, visual assets, and blind route trials.

Use only the adjacent private Python, a new disposable D: folder, and a private
loopback port.  The read-only SQL oracle inspects this test's own sandbox only.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import closing
from copy import deepcopy
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_sequence_acceptance import Fault, PY, V, Server, local_network, require, sha, source, visit, write


def provenance():
    return dict(product=source(), script=sha(Path(__file__).read_bytes()),
                web={name: sha((V/"web"/name).read_bytes()) for name in
                     ("scene.js", "scene_view.js", "patch.js", "comparison.js")})


def ref(row):
    return dict(id=row["id"], rev=row["rev"])


def check(report, name, condition, **record):
    require(name not in report["cases"], "duplicate case")
    report["cases"][name] = dict(ok=bool(condition), **record)
    print(name, "ok" if condition else "failed", flush=True)


def refusal(fn):
    try:
        return None, fn()
    except Fault as err:
        return err.code, None


def time_checks(app):
    r = app.report
    scene = app.post("new", dict(id="chronology", sample="library"))
    doc = deepcopy(scene["doc"])
    # Two outfits can mark a real transition. They must not flow backwards.
    marker = "FUTURE-COLOR"
    doc["shots"][0]["cast"][1]["outfit"] = marker
    original = app.post("save", dict(**ref(scene), doc=doc))
    old = app.post("montage", ref(original))
    require(marker in old["html"].split("<article>")[2], "missing positive predecessor")
    require(not app.post("validate", dict(doc=doc))["issues"], "unexpected baseline issue")
    before = app.ledger()
    probes = (
        ("late_clock", dict(time="19:57"), {}),
        ("late_day", dict(day=100, asOfDay=13), {}),
        ("late_clock_recall", dict(day=13, asOfDay=12, time="19:57"), {}),
        ("late_reference", {}, dict(asOfDay=12)),
    )
    for key, first, second in probes:
        changed = deepcopy(doc)
        changed["shots"][0].update(first)
        changed["shots"][1].update(second)
        bad = app.post("new", dict(id=key, doc=changed))
        issues = app.post("validate", dict(doc=changed))["issues"]
        errors = [e["code"] for e in issues if e["shot"] == "take" and e["level"] == "error"]
        ready = app.post("compile", dict(doc=changed, shot="take"))["ready"]
        code, result = refusal(lambda: app.post("montage", ref(bad)))
        article = result["html"].split("<article>")[2] if result else ""
        check(r, key, "future_reference" in errors and not ready and code == "future_reference",
              first=first, second=second, errors=errors, ready=ready, exportCode=code,
              articleSize=len(article), previousOutfitInSecondArticle=marker in article)
    invalid = deepcopy(doc)
    invalid["shots"][0]["time"] = "19:57"
    next_rev = app.post("save", dict(**ref(original), doc=invalid))
    replayed = app.post("montage", ref(original))
    check(r, "old_montage", replayed == old and next_rev["rev"] == 3 and app.ledger()["runs"] == before["runs"],
          sha256=sha(old["html"].encode()), replayed=sha(replayed["html"].encode()), revision=2, current=3)
    app.post("new", dict(id="valid_pair", doc=doc))


def call(app, kind, **fields):
    return visit(app.home, "/api/"+kind, fields)


def draw(app, row, shot):
    spec = dict(flow="shot_card", rev=1, scene=dict(**ref(row), shot=shot, variant="C"))
    plan = call(app, "estimate", **spec)
    require(plan["count"] == 0 and not plan["actions"], "not offline")
    item = call(app, "preview", **spec)
    deadline = time.monotonic()+70
    while item["state"] in ("running", "queued") and time.monotonic() < deadline:
        time.sleep(.12)
        item = visit(app.home, "/api/runs/"+item["id"])
    require(item["state"] == "delivered", "local shot did not finish")
    return item["id"]


def crop(app, run, name):
    return call(app, "patch/new", run=run, name=name, box=[510, 350, 100, 90], target="copy-a")


def tint(app, row, colour):
    return call(app, "patch/revise", **ref(row), colour=colour, strength=.76)


def substitute(app, target, replacement):
    return call(app, "patch/revise", **ref(target), replacement=ref(replacement))


def patch_clock(app):
    """Chronology is not fully ordered by step, scene revision, or observation date alone."""
    scene = app.post("new", dict(id="deskdraft", sample="library"))
    doc = deepcopy(scene["doc"])
    a, b = doc["shots"][:2]
    # Independent shots can be drawn out of order.  No predecessor is selected.
    a.update(day=72, asOfDay=12, time="14:00")
    b.update(day=30, asOfDay=13, time="14:01", previous=None)
    doc["shots"] = [a, b]
    scene = app.post("save", dict(**ref(scene), doc=doc))
    donor = tint(app, crop(app, draw(app, scene, "reach"), "later"), "#7D26A2")
    target = crop(app, draw(app, scene, "take"), "earlier")
    before = app.ledger()
    code, row = refusal(lambda: substitute(app, target, donor))
    check(app.report, "patch_scene_day", code == "patch_time" and app.ledger() == before,
          source=[72, 12, "14:00"], dest=[30, 13, "14:01"], sourceStep=1, destStep=2,
          code=code, acceptedRevision=row and row["rev"])
    # Keep the same observation dates but change the source clock and day.
    a.update(day=30, time="14:02")
    scene = app.post("save", dict(**ref(scene), doc=doc))
    donor = tint(app, crop(app, draw(app, scene, "reach"), "late_clock"), "#BD572A")
    target = crop(app, draw(app, scene, "take"), "early_clock")
    before = app.ledger()
    code, row = refusal(lambda: substitute(app, target, donor))
    check(app.report, "patch_scene_clock", code == "patch_time" and app.ledger() == before,
          source=[30, 12, "14:02"], dest=[30, 13, "14:01"], sourceStep=1, destStep=2,
          code=code, acceptedRevision=row and row["rev"])
    b.update(day=31, asOfDay=11, time="14:03")
    scene = app.post("save", dict(**ref(scene), doc=doc))
    target = crop(app, draw(app, scene, "take"), "earlier_observation")
    before = app.ledger()
    code, row = refusal(lambda: substitute(app, target, donor))
    check(app.report, "patch_observation_day", code == "patch_time" and app.ledger() == before,
          source=[30, 12, "14:02"], dest=[31, 11, "14:03"], sourceStep=1, destStep=2,
          code=code, acceptedRevision=row and row["rev"])


def hidden_ids(app, key):
    """Implement the harder case in which somebody already knows both private run IDs."""
    app.verify_owner()
    path = app.home/"atelier.sqlite"
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        raw = db.execute("SELECT payload FROM scene_records WHERE category='compare' AND id=? AND rev=1",
                         (key,)).fetchone()
        require(raw is not None, "missing trial row")
        return [m["run"] for m in json.loads(raw[0])["members"]]


def publish_local(app):
    """Switch an unrelated local public route while a private comparison is waiting."""
    before = app.ledger()
    scene = app.post("get", dict(id="valid_pair"))
    original = app.cli("release", "list")
    blocked, _ = refusal(lambda: call(app, "plan", flow="shot_card", rev=1))
    require(blocked == "scene_private" and original["active"] == "V1", "private route should not publish")
    app.cli("flow", "new", "模拟对照期间的本机版本", "--id", "desk_public", "--source", "sample", "--expect", 1)
    plan = app.cli("flow", "plan", "desk_public", "--expect", 1)
    require(plan["mode"] == "local" and not plan["external"] and not plan["network"] and plan["canPublish"],
            "publication must be local-only")
    activated = app.cli("release", "publish", "desk_public", "--expect", 1, "--epoch", plan["epoch"],
                        "--approval", plan["approval"])
    stale = app.cli("release", "rollback", "V1", "--epoch", original["epoch"], refused="conflict")
    changed = app.ledger()
    check(app.report, "switch_during_trial",
          activated["active"] == "V2" and activated["previous"] == "V1"
          and app.post("get", dict(id="valid_pair")) == scene and changed == dict(before, runs=before["runs"]+1),
          before=original["active"], after=activated["active"], staleRollback=stale["code"],
          privateRoute=blocked, newChecks=changed["runs"]-before["runs"])
    return activated


def trial_checks(app):
    r = app.report
    identity = dict(id="valid_pair", rev=1, shot="offer")
    plan = dict(**identity, variant="C", routes=[dict(flow=flow, rev=1) for flow in ("shot_card", "shot_relay")])
    before = app.ledger()
    prepared = call(app, "compare/plan", **plan)
    require(prepared["count"] == 0 and app.ledger() == before, "unexpected side effects during preview")
    params = dict(id=prepared["id"], approval=prepared["approval"], plan=plan)
    status = call(app, "compare/new", **params)
    key = status["id"]
    deadline = time.monotonic()+80
    while status["state"] == "pending" and time.monotonic() < deadline:
        time.sleep(.18)
        status = call(app, "compare/show", id=key)
    require(status["state"] == "open" and status["aliases"] == ["A", "B"], "two anonymous candidates required")
    ids = hidden_ids(app, key)
    require(app.ledger()["runs"] - before["runs"] == len(set(ids)) == 2, "incorrect trial size")
    anonymous = {}
    active = None
    for phase in ("open", "cold"):
        if phase == "cold":
            active = publish_local(app)
            app.stop()
            app.start(19357)
        before = app.ledger()
        reopened = call(app, "compare/new", **params)
        public = app.post("runs", identity)["runs"]
        reasons = []
        for run in ids:
            for name, fields in (
                ("patch/new", dict(run=run, box=[500, 340, 100, 80], name="hidden", target="copy-a")),
                ("patch/adoption", dict(run=run)),
                ("patch/adopt", dict(run=run, rev=0, source="simulated", state="viewed")),
                ("estimate", dict(flow="shot_card", rev=1, scene=dict(**identity, variant="C", fromRun=run))),
            ):
                code, _ = refusal(lambda: call(app, name, **fields))
                reasons.append([name, code])
        denied, _ = refusal(lambda: call(app, "compare/report", id=key))
        image_hashes = {}
        for alias in ("A", "B"):
            item = call(app, "compare/image", id=key, alias=alias)
            require(set(item) == {"alias", "png"} and item["alias"] == alias, "alias carries extra data")
            image_hashes[alias] = sha(base64.b64decode(item["png"], validate=True))
        if not anonymous:
            anonymous = image_hashes
        check(r, "hidden_"+phase, app.ledger() == before and reopened == status and not public
              and all(code == "compare_blind" for _, code in reasons) and denied == "compare_blind"
              and all(run not in json.dumps(status) for run in ids) and image_hashes == anonymous,
              reasons=reasons, forbiddenReport=denied, images=image_hashes, unchanged=before == app.ledger())
    current = app.cli("release", "list")
    require(current["active"] == active["active"] and current["epoch"] == active["epoch"],
            "inconsistent release on cold open")
    rolled = app.cli("release", "rollback", "V1", "--epoch", current["epoch"])
    check(r, "rollback_before_abstention", rolled["previous"] == "V2" and rolled["active"] == "V1"
          and call(app, "compare/show", id=key) == status and app.ledger() == before
          and not app.post("runs", identity)["runs"], previous=rolled["previous"], active=rolled["active"])
    report = call(app, "compare/vote", id=key, rev=1, source="simulated", choice="abstain")
    visible = app.post("runs", identity)["runs"]
    check(r, "abstention_reveals_only", set(ids) == {x["id"] for x in visible}
          and {x["run"] for x in report["candidates"]} == set(ids)
          and all(x["adoption"]["state"] == "unrated" and not x["selected"] for x in report["candidates"])
          and report["state"] == "revealed" and not report["calls"] and report["realFee"] is None,
          visibleRuns=len(visible), vote=report["vote"]["choice"], measurement=report["measurement"])
    return ids


def chain_checks(app, ids):
    """A -> B -> C lineage with a tint between edits and source withdrawal."""
    reported = app.report
    original = {rid: sha(visit(app.home, "/api/runs/"+rid+"/image")[0]) for rid in ids}
    first = crop(app, ids[0], "source")
    b1 = crop(app, ids[1], "middle")
    c1 = crop(app, ids[0], "leaf")
    donor = tint(app, first, "#C43683")
    b2 = substitute(app, b1, donor)
    b3 = tint(app, b2, "#C7A748")
    c2 = substitute(app, c1, b3)
    before = app.ledger()
    proposal = call(app, "patch/proposal", **ref(c2), description="local colour test")
    check(reported, "readonly_proposal", not proposal["submitted"] and not proposal["worldWrite"]
          and proposal["basis"]["image"] == c2["image"]["sha256"] and before == app.ledger()
          and all(call(app, "patch/adoption", run=rid)["state"] == "unrated" for rid in ids),
          parents=len(c2["parents"]), state=proposal["state"], unchanged=before == app.ledger())
    initial_hash = sha(base64.b64decode(call(app, "patch/image", **ref(c2), part="result")["png"]))
    withdrawn = call(app, "patch/revoke", **ref(donor))
    app.stop()
    app.start(19358)
    before = app.ledger()
    blocks = []
    for row in (b3, c2):
        seen = call(app, "patch/get", **ref(row))
        why, _ = refusal(lambda: call(app, "patch/proposal", **ref(row), description="no permission"))
        blocks.append([seen["reusable"], seen.get("blockedBy"), why])
    after_hash = sha(base64.b64decode(call(app, "patch/image", **ref(c2), part="result")["png"]))
    check(reported, "withdraw_parent_and_reopen",
          blocks == [[False, "patch_revoked", "patch_revoked"]]*2 and before == app.ledger()
          and after_hash == initial_hash, blocks=blocks, retained=after_hash, expected=initial_hash)
    again = call(app, "patch/switch", **ref(withdrawn), targetRev=donor["rev"])
    old = call(app, "patch/get", **ref(c2))
    restored = call(app, "patch/switch", **ref(c2), targetRev=1)
    final = sha(base64.b64decode(call(app, "patch/image", **ref(restored), part="result")["png"]))
    check(reported, "no_silent_reenable", again["image"] == donor["image"] and again["rev"] > donor["rev"]
          and not old["reusable"] and restored["reusable"] and final == original[ids[0]]
          and all(sha(visit(app.home, "/api/runs/"+i+"/image")[0]) == original[i] for i in ids),
          initial=original[ids[0]], restored=final, sourceVersion=again["rev"], leafVersion=restored["rev"])


def permissions_after_removal(app):
    base = app.post("get", dict(id="valid_pair"))["doc"]
    last = base["shots"][-1]
    last["facts"] = [dict(id="stamp", subject="copy-a", property="sample",
                          status="confirmed", use="visible", value="synthetic")]
    base["title"] = "撤回以后"
    first = current = app.post("new", dict(id="access_test", doc=base))
    run = draw(app, first, "catch")
    patch = crop(app, run, "scope")
    proposal = dict(**ref(patch), description="independent synthetic reference")
    require(not call(app, "patch/proposal", **proposal)["submitted"], "proposal should be read-only")
    for phase in ("narrowed", "deleted"):
        if phase == "narrowed":
            last["facts"][0]["use"] = "local_only"
        else:
            base["shots"].pop()
        current = app.post("save", dict(**ref(current), doc=base))
        before = app.ledger()
        export, _ = refusal(lambda: app.post("export", dict(**ref(first), shot="catch")))
        use, _ = refusal(lambda: call(app, "patch/proposal", **proposal))
        preview, _ = refusal(lambda: call(app, "estimate", flow="shot_card", rev=1,
                                          scene=dict(**ref(first), shot="catch", variant="C")))
        reusable = call(app, "patch/get", **ref(patch))["reusable"]
        retained = sha(base64.b64decode(call(app, "patch/image", **ref(patch), part="source")["png"]))
        check(app.report, "prior_scope_"+phase, export == use == preview == "scene_revoked" and not reusable
              and retained == patch["source"]["sha256"] and app.ledger() == before, retained=retained,
              rev=current["rev"], export=export, proposal=use, estimate=preview, reusable=reusable)


def browser_cases(app, folder, out):
    from p07_ui import browser, click, close, snap
    with browser(app, folder/"temporal-ui", app.report, out) as page:
        page.locator("[data-tab=scenes]").click()
        for key in ("valid_pair", "late_clock", "late_day", "late_clock_recall", "late_reference"):
            click(page, "open", key)
            page.locator('[data-sc="open"][data-key="'+key+'"].on').wait_for()
            click(page, "shot", 1)
            page.locator('[data-sc="shot"][data-key="1"].on').wait_for()
            previous = page.query_selector("#toast span")
            with page.expect_response(lambda res: res.url.endswith("/api/scene/validate")):
                click(page, "sequence")
            if key == "valid_pair":
                page.locator("#modal[open] .sc-pair").wait_for()
                items = page.locator("#modal[open] .sc-pair article").all_text_contents()
                check(app.report, "gui_pair", len(items) == 2 and "FUTURE-COLOR" in items[0]
                      and "FUTURE-COLOR" not in items[1], count=len(items))
                snap(page, out, "valid")
                close(page)
            else:
                if previous:
                    page.wait_for_function("element => !element.isConnected", arg=previous)
                page.locator("#toast").filter(has_text="请先修正时序").wait_for()
                check(app.report, "gui_"+key, not page.locator("#modal[open] .sc-pair").count(),
                      error=page.locator("#toast").inner_text()[:130])
                if key == "late_clock":
                    snap(page, out, "late")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--ui", action="store_true")
    parser.add_argument("--temporal-only", action="store_true")
    args = parser.parse_args()
    require(Path(sys.executable).resolve() == PY.resolve(), "use adjacent private Python")
    if args.ui:
        from p07_scene_patch_ui import browser_loopback
        sys.addaudithook(browser_loopback)
    else:
        sys.addaudithook(local_network)
    scratch = Path(os.environ["TEMP"]).resolve()
    require(scratch.drive.lower() == "d:" and scratch == Path(os.environ["TMP"]).resolve(),
            "use an isolated D: temporary folder")
    if args.out:
        args.out.mkdir(exist_ok=False)
    manifest = provenance()
    start = time.monotonic()
    report = dict(status="failed", source=manifest, services=[], http=[], cli=[], cases={},
                  limits="Windows local synthetic shots. No model, author, real world or live adoption.")
    with tempfile.TemporaryDirectory(prefix="p07-sequence-", dir=scratch) as temp:
        folder = Path(temp).resolve()
        (folder/"ownership").write_text(secrets.token_hex(12), encoding="ascii")
        app = Server(folder, "studio", report)
        try:
            app.start(19356)
            report["before"] = app.ledger()
            time_checks(app)
            patch_clock(app)
            if not args.temporal_only:
                permissions_after_removal(app)
                chain_checks(app, trial_checks(app))
            if args.ui:
                browser_cases(app, folder, args.out)
            report["after"] = app.ledger()
            require(report["after"]["external_actions"] == 0 and manifest == provenance(),
                    "outside action or unstable candidate")
            require(all(x["ok"] for x in report["cases"].values()), "case failed, see report")
            report["status"] = "pass"
        except BaseException as err:
            report.update(error=type(err).__name__, code=getattr(err, "code", None))
            raise
        finally:
            try:
                app.stop()
            finally:
                report.update(seconds=round(time.monotonic()-start, 3),
                              stopped=all(i.get("stopped") for i in report["services"]))
                if args.out:
                    write(args.out/"records.json", report)
    print(json.dumps(dict(status=report["status"], seconds=report["seconds"],
                          cases=len(report["cases"]), stopped=report["stopped"])))


if __name__ == "__main__":
    main()
