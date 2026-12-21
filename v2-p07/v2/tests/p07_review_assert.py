"""Independent receipt checks. No imports of product code, models or transport implementations."""
from __future__ import annotations

from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
from PIL import Image


def digest(data):
    return sha256(data).hexdigest()


def fingerprint(value):
    return digest(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


REFS1 = ["actor", "wide"]
REFS2 = ["face", "actor", "wide"]
REFS3 = ["actor", "face", "wide"]
PLAN = [
    ("director", "google", "text", "", []),
    ("draft_paint", "openai", "edit", "draft", REFS1),
    ("refine_paint", "google", "edit", "main", ["draft", *REFS2]),
    ("jury:model_seat_1", "openai", "judge", "main", ["main"]),
    ("jury:model_seat_2", "google", "judge", "main", ["main", *REFS3]),
    ("jury:model_seat_3", "openai", "judge", "main", ["main", *REFS3]),
    ("repair_gate:repair", "google", "edit", "repair", ["main", *REFS3]),
    ("repair_gate:rejudge", "openai", "judge", "repair", ["repair", *REFS3]),
    ("fallback_draft", "openai", "edit", "rebuild", REFS1),
    ("fallback_refine", "google", "edit", "fallback", ["rebuild", *REFS2]),
    ("fb_jury:model_seat_1", "google", "judge", "fallback", ["fallback", *REFS3]),
]


def rgb(raw):
    with Image.open(BytesIO(raw), formats=["PNG"]) as im:
        assert im.n_frames == 1
        im.load()
        return im.convert("RGB")


def resized(raw, edge):
    """Re-derive the single-step PNGs expected for these fixtures from independently fetched originals."""
    im = rgb(raw)
    if max(im.size) > edge:
        scale = edge/max(im.size)
        im = im.resize(tuple(round(v * scale) for v in im.size), Image.Resampling.LANCZOS)
    copy = Image.new("RGB", im.size)
    copy.paste(im)
    buf = BytesIO()
    copy.save(buf, format="PNG", compress_level=6)
    return buf.getvalue()


def artifact(lab, run, fingerprint):
    code, raw = lab.http("/api/runs/"+run["id"]+"/artifacts/"+fingerprint, owner=True)
    assert code == 200 and digest(raw) == fingerprint
    return raw


def reconcile(lab, run, label, *, planned=None):
    """Cross-check the application ledger against the separate TLS process's body-level receipts."""
    rows = lab.rows()
    lab.save(label + "-receipts.json", rows)
    actions = run["actions"]
    by_node = {a["node"]: a for a in actions}
    assert len(actions) == len(by_node) and all(a["run"] == run["id"] for a in actions)
    if planned:
        assert len(actions) == planned["count"] == len(planned["reservations"])
        for expected in planned["reservations"]:
            action = by_node[expected["node"]]
            assert all(expected[k] == action[k] for k in ("kind", "connection"))
            assert expected["protocol"] == action["spec"]["protocol"]
    ledger = Counter(a["state"] for a in actions)
    assert not ledger["sending"] and not ledger["reserved"]
    submitted = [a for a in actions if a["state"] != "released"]
    assert len(submitted) == len(rows), (ledger, len(rows), run.get("error"))
    details = []
    for index, row in enumerate(rows):
        assert row["index"] == index+1 and row["authOk"] and not row["privacyLeak"]
        assert 0 < row["bodyBytes"] <= (32*1024*1024 if row["protocol"] == "google" else 48*1024*1024)
        action = submitted[index]
        request = action["request"]
        assert action["kind"] == row["kind"] and request
        assert ("google" if action["connection"] == "green" else "openai") == row["protocol"]
        if row["kind"] == "judge":
            hashes = request["candSha"] + request["refSha"]
            assert request["candBytes"] + request["refBytes"] == [v["bytes"] for v in row["images"]]
            assert row["drop"] or action["receipt"]["durationMs"] >= 0
            prompt_hash = request["promptSha"]
        else:
            hashes = request["refs"]
            prompt_hash = digest(request["prompt"].encode("utf-8"))
        assert hashes == [entry["sha256"] for entry in row["images"]], (action["node"], hashes)
        assert row["promptHash"] == prompt_hash
        if row["protocol"] == "google":
            assert request["bodyBytes"] == row["bodyBytes"]
        if row.get("responseImage") and not row["drop"]:
            assert row["responseImage"] == action["original"]
            code, raw = lab.http("/api/originals/"+action["id"], owner=True)
            assert code == 200 and digest(raw) == row["responseImage"] and len(raw) == action["raw_size"]
            png = artifact(lab, run, action["image"]["sha256"])
            assert rgb(raw).tobytes() == rgb(png).tobytes()
        details.append(dict(node=action["node"], requestHash=action["digest"], imageHashes=hashes,
                            hashesMatch=True, promptHash=prompt_hash, bytes=row["bodyBytes"]))
    actions_view = [{"state": a["state"], "node": a["node"], "seq": a["seq"], "kind": a["kind"],
                     "connection": a["connection"], "reason": (a["fault"] or {}).get("code"),
                     "original": a["original"], "image": (a["image"] or {}).get("sha256")} for a in actions]
    batches = run.get("reviewBatches", [])
    for b in batches:
        assert b["decision"]["outcome"] in ("pass", "fail", "unknown")
        assert len(b["mapping"]) == len(b["candidates"])
        originals = b["candidates"]
        assert len({c.get("selectionId", c["id"]) for c in originals}) == len(originals)
        for m in b["mapping"]:
            assert 1 <= m["index"] <= len(originals)
            hit = originals[m["index"]-1]
            assert hit["sha256"] == m["sha256"] and hit["id"] == m["candidateId"]
            if b["judgeMode"] == "model":
                expected = resized(artifact(lab, run, m["sha256"]), 1024)
                assert digest(expected) == m["sentSha"]
        for seat in b["seats"]:
            if seat.get("status") == "ok":
                assert seat["input"]["candSha"] == [m["sentSha"] for m in b["mapping"]]
            if b["judgeMode"] == "model" and "input" in seat and run["mode"] != "aggregate":
                assert any(a["request"] == seat["input"] for a in submitted)
    return dict(run=run["id"], parent=run.get("parent"), mode=run["mode"], revision=run["rev"],
                release=run["release"], graphHash=run["hash"], state=run["state"], error=run.get("error"),
                errorCode=run.get("code"), node=run.get("errorNode"), actionStates=dict(ledger),
                receiptCount=len(rows), receiptByKind=dict(Counter(row["kind"] for row in rows)),
                counts=run["counts"], reservations=len(actions), actions=actions_view,
                receiptChecks=details, batches=batches, traceHash=(run.get("receipt") or {}).get("traceHash"),
                selected=(run.get("receipt") or {}).get("finalReview"),
                trace=[dict(node=s["id"], status=s["status"]) for s in run["trace"]])


def check_chain(lab, run, label, *, stage, sends, state="delivered", plan=None, old=False,
                unknown=0, via_cli=None):
    rows = lab.rows()
    result = reconcile(lab, run, label, planned=plan)
    result["expected"] = dict(state=state, sends=sends, stage=stage, unknown=unknown,
                              nodes=[node for node, *_ in PLAN[:sends]])
    lab.save(label + ".json", result)
    assert result["state"] == state, (result["state"], result["errorCode"], result["error"])
    assert len(rows) == sends
    total = 10 if old else len(PLAN)
    assert result["reservations"] == total, result["reservations"]
    expected = Counter(confirmed=sends-unknown, released=total-sends, unknown=unknown)
    assert Counter(result["actionStates"]) == expected, result["actionStates"]
    sent = [a for a in result["actions"] if a["state"] != "released"]
    for row, (node, proto, kind, role, inputs), action in zip(rows, PLAN, sent):
        actual = (action["node"], row["protocol"], row["kind"], row.get("role", ""))
        assert actual == (node, proto, kind, role), (actual, node)
        assert [m["role"] for m in row["images"]] == inputs, (node, [m["role"] for m in row["images"]], inputs)
        assert row["hasCritique"] == (role in ("repair", "rebuild") and kind == "edit"
                                      or old and role == "fallback" and kind == "edit"), (node, "critique")
        assert row["hasRequest"] == (not old or (role != "draft" and not (kind == "judge" and role == "main"))), (node, "request")
        assert row["hasDirector"] == ((old and kind != "text") or kind == "edit" and role in ("draft", "main")), (node, "director")
    if label in ("A1-original","A1-fixed","A03","A04"):
        # Inspect a geometry marker on the product's stored pixels, independently of the TLS peer's role tags.
        frames = []
        for action,row in zip(sent,rows):
            if action["kind"] != "edit":
                continue
            raw = artifact(lab,run,action["image"])
            im = rgb(raw)
            left = next(x for x in range(25,60)
                        if im.getpixel((int((x+0.5)*im.width/640),int(83.5*im.height/420))) != (202,183,155))
            name = label+"-"+action["node"].replace(":","-")+".png"
            lab.save(name, raw)
            frames.append(dict(node=action["node"],role=row["role"],file=name,firstSpineX=left,
                               sha256=digest(raw),original=action["original"],size=list(im.size),
                               promptHash=row["promptHash"],critique=row["hasCritique"]))
        assert [f["firstSpineX"] for f in frames] == [32,43,32,32,32]
        result["frames"] = frames
    if stage:
        assert run["ready"] and not run["pending"]
        chosen = next(a for a, row in zip(sent, rows) if row.get("role") == stage and row["kind"] == "edit")
        original = artifact(lab, run, chosen["image"])
        if via_cli is not None:
            png = via_cli
        elif run["mode"] == "api":
            status, png = lab.http("/v1/renders/" + run["id"] + "/image")
            assert status == 200
        else:
            status, png = lab.http("/api/runs/" + run["id"] + "/image", owner=True)
            assert status == 200
        assert len(png) == run["bytes"] and digest(png) == run["sha256"]
        w, h = rgb(png).size
        assert (w, h) == (run["width"], run["height"])
        scaled = run["mode"] == "api" and max(rgb(original).size) > 3200
        if scaled:
            x, y = rgb(original).size
            assert max(w, h) == 3200 and abs(w*y-h*x) <= max(x, y) and len(png) <= 16*1024*1024
            assert digest(original) != run["sha256"] and resized(original, 3200) == png
            lab.save(label + "-source.png", original)
        else:
            assert original == png
        if old:
            assert not result["selected"]
        else:
            final = result["selected"]
            assert final["original"] == chosen["image"] and final["stage"] == stage
            assert final["delivery"]["sha256"] == run["sha256"]
            assert final["delivery"]["conversion"] == ("rc1-lanczos-png6/1" if scaled else "identity")
            b = next(b for b in result["batches"] if b["batchId"] == final["batch"])
            assert b["accepted"] and b["ticketsHash"] == final["ticketsHash"]
            assert b["candidates"][b["decision"]["winner"]-1]["id"] == final["candidate"]
            assert b["policyHash"] == final["policyHash"]
        result["image"] = dict(sha256=run["sha256"], bytes=len(png), dimensions=[w,h], scaled=scaled,
                               sourceHash=chosen["image"], independentlyMatched=True)
        lab.save(label + ".png", png)
    else:
        assert not run["ready"] and not result["selected"]
        assert run.get("error") and "sha256" not in run
        if run["mode"] == "api":
            status, item = lab.http("/v1/renders/"+run["id"]+"/image")
            assert status == 409 and item["code"] == "not_ready"
    result.update(result="通过", receiver=label + "-receipts.json")
    lab.save(label + ".json", result)
    lab.event(label, state=run["state"], run=run["id"], receipts=len(rows),
              ledger=result["actionStates"], stage=stage)
    return result
