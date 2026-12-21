"""P07 author-side identities. Only synthetic scenes in a new, local Windows workspace."""
from __future__ import annotations

import argparse
import base64
from copy import deepcopy
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_scene_crosscheck import call, check, crop, draw, provenance, ref, refusal
from p07_scene_patch_ui import browser_loopback
from p07_sequence_acceptance import PY, V, Server, require, sha, write, local_network
from p07_ui import browser, click, snap, submit


def manifest():
    return dict(provenance(), identity=sha(Path(__file__).read_bytes()),
                fields=sha((V/"web"/"scene_fields.js").read_bytes()))


def reject_wrong_scope(app):
    first = app.post("new", dict(id="scope", sample="library"))["doc"]

    def probe(key, doc, *, shot="catch", via=None, allowed=False):
        # Independent projects prevent the first deletion or revocation from masking later mistakes.
        base = current = app.post("new", dict(id=key, doc=first))
        source = draw(app, base, "catch")
        patch = crop(app, source, "synthetic")
        if via is not None:
            current = app.post("save", dict(**ref(current), doc=via))
        require(app.post("validate", dict(doc=doc))["valid"], key+" invalid test fixture")
        current = app.post("save", dict(**ref(current), doc=doc))
        before = app.ledger()
        stage = dict(flow="shot_card", rev=1)
        old = dict(**ref(base), shot="catch", variant="C")
        now = dict(**ref(current), shot=shot, variant="C")
        require(call(app, "estimate", **stage, scene=now)["count"] == 0, "new scene unavailable")
        attempts = {
            "export": lambda: app.post("export", dict(**ref(base), shot="catch")),
            "proposal": lambda: call(app, "patch/proposal", **ref(patch), description="local only"),
            "estimate": lambda: call(app, "estimate", **stage, scene=old),
            "fromRun": lambda: call(app, "estimate", **stage, scene=dict(now, fromRun=source)),
        }
        codes = {name: refusal(fn)[0] for name, fn in attempts.items()}
        reusable = call(app, "patch/get", **ref(patch))["reusable"]
        retained = sha(base64.b64decode(call(app, "patch/image", **ref(patch), part="source")["png"]))
        valid = reusable and not any(codes.values()) if allowed else (
            set(codes.values()) <= {"scene_revoked", "scene_scope"} and not reusable)
        check(app.report, key, valid and patch["source"]["sha256"] == retained and app.ledger() == before,
              sourceRev=1, currentRev=current["rev"], expectedReusable=allowed,
              codes=codes, reusable=reusable, retained=retained)

    revised = deepcopy(first)
    revised["people"][0]["height"] += 1
    revised["shots"][-1]["props"][0]["cover"] = "#553580"
    probe("ordinary_change", revised, allowed=True)
    for name in ("world", "branch", "event"):
        probe("different_"+name, dict(deepcopy(first), **{name: "second-"+name}))
    hidden = deepcopy(first)
    hidden["shots"][-1]["props"] = [dict(id="copy-a", visible=False)]
    probe("book_hidden", hidden)
    renamed = deepcopy(first)
    renamed["objects"][0]["id"] = "copy-b"
    for shot in renamed["shots"]:
        shot["props"][0]["id"] = "copy-b"
    probe("same_title_other_book_id", renamed)
    shifted = deepcopy(first)
    shifted["shots"][-1]["id"] = "catch-elsewhere"
    probe("same_title_other_shot_id", shifted, shot="catch-elsewhere")
    recycled = deepcopy(shifted)
    recycled["shots"].append(dict(deepcopy(first["shots"][-1]), step=5, day=17, previous="catch-elsewhere",
                                   title="另一天", request="两人又见面，查看已归还的书。"))
    probe("same_id_after_gap", recycled, via=shifted)
    different_book = deepcopy(first)
    different_book["objects"][0]["model"] = "全新案卷"
    probe("same_book_id_after_gap", different_book, via=renamed)
    switched = deepcopy(first)
    switched["objects"][0]["kind"] = "prop"
    probe("same_id_different_kind", switched)
    # _enum validates values, but may allow omission. Historical reuse must either
    # resolve the same default as the renderer or stop with a user-facing diagnosis.
    missing = deepcopy(first)
    missing["objects"][0].pop("kind")
    bad = deepcopy(missing)
    bad["objects"][0]["kind"] = None
    before = app.ledger()
    null_code, _ = refusal(lambda: app.post("new", dict(id="nilkind", doc=bad)))
    check(app.report, "explicit_null_kind", null_code == "scene_choice" and app.ledger() == before,
          code=null_code, unchanged=app.ledger() == before)
    code, old = refusal(lambda: app.post("new", dict(id="no_kind", doc=missing)))
    if code:
        check(app.report, "omitted_kind", code in ("scene_choice", "scene_scope", "scene_shape")
              and app.ledger() == before, create=code)
    else:
        altered = deepcopy(missing)
        altered["title"] = "保留无类别的历史试件"
        app.post("save", dict(**ref(old), doc=altered))
        before = app.ledger()
        export, _ = refusal(lambda: app.post("export", dict(**ref(old), shot="catch")))
        preview, plan = refusal(lambda: call(app, "estimate", flow="shot_card", rev=1,
                                            scene=dict(**ref(old), shot="catch", variant="C")))
        kind = None
        if plan:
            kind = next(o["kind"] for o in plan["scenePlan"]["compiled"]["selection"] if o["id"] == "copy-a")
        check(app.report, "omitted_kind", export == preview and app.ledger() == before
              and ((not preview and kind == "prop") or preview in ("scene_scope", "scene_choice")),
              create=code, export=export, estimate=preview, renderedAs=kind)


def edit_in_browser(app, folder, out):
    sample = app.post("new", dict(id="relation_source", sample="library"))["doc"]
    scene = sample["shots"][2]
    scene["mustShow"] = ["taozi", "qingxi", "copy-a"]
    scene["facts"] = [dict(id="rule-"+str(i), subject="copy-a", property=prop, value=value,
                           use="visible", status="confirmed") for i, (prop, value) in enumerate([
        ("held_by", "qingxi"), ("location", sample["place"]["id"]), ("owner", sample["place"]["id"]),
        ("caption", "qingxi"),
    ])]
    # The person holding the book is its current location. Its owner is still the library.
    ledger = app.ledger()
    invalid = {}
    for name, location, owner, reason in (
            ("original", sample["place"]["id"], sample["place"]["id"], "location_conflict"),
            ("absent", "unregistered", sample["place"]["id"], "missing_relation"),
            ("wrong_owner", "qingxi", "qingxi", "owner_conflict")):
        probe = deepcopy(sample)
        facts = probe["shots"][2]["facts"]
        facts[1]["value"], facts[2]["value"] = location, owner
        result = app.post("validate", dict(doc=probe))
        invalid[name] = [i["code"] for i in result["issues"] if i["level"] == "error"]
        require(not result["valid"] and reason in invalid[name], "invalid relation passed: " + name)
    scene["facts"][1]["value"] = scene["props"][0]["location"] = "qingxi"
    sample["people"][0]["name"] = sample["people"][1]["name"]
    duplicate = deepcopy(sample)
    duplicate["people"][1]["id"] = duplicate["people"][0]["id"]
    code, _ = refusal(lambda: app.post("validate", dict(doc=duplicate)))
    check(app.report, "invalid_relations", code == "scene_duplicate" and app.ledger() == ledger,
          rejected=invalid, duplicateId=code, unchanged=app.ledger() == ledger)
    require(app.post("validate", dict(doc=sample))["valid"], "invalid relation input")
    row = app.post("new", dict(id="relations", doc=sample))
    before = app.ledger()
    with browser(app, folder/"relation-browser", app.report, out, width=1366, height=768) as page:
        page.locator("[data-tab=scenes]").click()
        click(page, "open", row["id"])
        click(page, "shot", 2)
        for group, field, new in (("people", "people.1", "new-reader"), ("people", "people.0", "new-observer"),
                                  ("place", "place", "new-location"), ("props", "objects.0", "new-book"),
                                  ("shot", None, "new-offer")):
            click(page, "group", group)
            click(page, "entity-id" if field else "shot-id", field)
            page.locator('#modal[open] input[name=id]').fill(new)
            submit(page)
            page.locator("#modal[open]").wait_for(state="hidden")
        click(page, "save")
        page.wait_for_selector('#sc-saved :text("r2")')
        snap(page, out, "renamed")
    old = app.post("get", ref(row))
    current = app.post("get", dict(id=row["id"]))
    doc = current["doc"]
    values = {f["property"]: f["value"] for f in doc["shots"][2]["facts"]}
    issues = app.post("validate", dict(doc=doc))["issues"]
    expected = dict(held_by="new-reader", location="new-reader", owner="new-location", caption="qingxi")
    links = dict(observer=doc["shots"][0]["observer"], mustShow=doc["shots"][2]["mustShow"],
                 previous=doc["shots"][3]["previous"],
                 propLocation=doc["shots"][2]["props"][0]["location"],
                 sameName=doc["people"][0]["name"] == doc["people"][1]["name"],
                 subjects=sorted({f["subject"] for f in doc["shots"][2]["facts"]}))
    wanted = dict(observer="new-observer", mustShow=["new-observer", "new-reader", "new-book"],
                  previous="new-offer", subjects=["new-book"], propLocation="new-reader", sameName=True)
    check(app.report, "rename_linked_values", values == expected and not issues and old["doc"] == sample
          and links == wanted and current["rev"] == 2 and doc["shots"][2]["props"][0]["holder"] == "new-reader"
          and doc["objects"][0]["owner"] == "new-location" and app.ledger() == dict(
              before, scene_revisions=before["scene_revisions"]+1), expected=expected, actual=values,
          links=links, expectedLinks=wanted, errors=[(i["shot"],i["code"],i["path"]) for i in issues],
          previousPreserved=old["doc"] == sample)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--ui", action="store_true")
    args = parser.parse_args()
    require(Path(sys.executable).resolve() == PY.resolve(), "use adjacent private Python")
    sys.addaudithook(browser_loopback if args.ui else local_network)
    scratch = Path(os.environ["TEMP"]).resolve()
    require(scratch.drive.lower() == "d:" and scratch == Path(os.environ["TMP"]).resolve(),
            "use a dedicated D: temporary directory")
    if args.out:
        args.out.mkdir(exist_ok=False)
    start = time.monotonic()
    report = dict(status="failed", source=manifest(), services=[], cli=[], http=[], cases={},
                  limits="Single-machine synthetic test. No world write or author decision.")
    with tempfile.TemporaryDirectory(prefix="p07-sequence-", dir=scratch) as temp:
        folder = Path(temp).resolve()
        (folder/"ownership").write_text(secrets.token_hex(12), encoding="ascii")
        app = Server(folder, "studio", report)
        try:
            app.start(19359)
            report["before"] = app.ledger()
            reject_wrong_scope(app)
            if args.ui:
                edit_in_browser(app, folder, args.out)
            report["after"] = app.ledger()
            require(report["after"]["external_actions"] == 0 and report["source"] == manifest(),
                    "outside action or changed implementation")
            require(all(c["ok"] for c in report["cases"].values()), "case failed, see report")
            report["status"] = "pass"
        except BaseException as err:
            report.update(error=type(err).__name__, code=getattr(err, "code", None))
            raise
        finally:
            try:
                app.stop()
            finally:
                report.update(seconds=round(time.monotonic()-start, 3),
                              stopped=all(s.get("stopped") for s in report["services"]))
                if args.out:
                    write(args.out/"records.json", report)
    print(json.dumps(dict(status=report["status"], seconds=report["seconds"],
                          cases=len(report["cases"]), stopped=report["stopped"])))


if __name__ == "__main__":
    main()
