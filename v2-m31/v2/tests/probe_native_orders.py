"""Real loopback HTTPS, native graph, direct and asynchronous clients. Only synthetic fixtures."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time
from datetime import datetime

sys.path.insert(0, str(Path(__file__).resolve().parent))
import json
from gemini_fixture import HEX, MODEL, OLD_MODEL, options, rig, sha  # noqa: E402


def ordering(a, delay):
    a.start().enroll(aspect_ratio="1:1",image_size="1K")
    a.create(paint=dict(preset="normal", contextKeys="place"))
    context = dict(place="library", event_id="omit-" + HEX(), scene_revision=41)
    text = (
        "一盏小台灯照亮窗前，书页上写着“海边”。把这一行保留在画面外，突出暖白色与窗外雨幕的反差。\n" * 7
        + '代号 "窗-'
        + HEX()
        + '"'
    )
    data = dict(flow="demo", rev=1, request=text, context=context)
    a.deny("preview", data, "approval")
    permission = a.approved(data)
    a.deny("preview", dict(permission, acceptCost="hard"), "cost_unknown")
    a.deny("preview", dict(permission, acceptOutput="hard"), "output_unknown")
    a.deny("preview", dict(permission, request=text + "x"), "approval")
    a.deny("preview", dict(permission, context={}), "approval")
    a.deny("preview", dict(permission, base="https://example.invalid"), "extra_field")
    a.deny("preview", dict(permission, rev=2), "conflict")
    assert a.http("/api/providers")[0] == 403
    assert a.http("/api/provider/change", {})[0] == 403
    assert a.http("/api/material/import", {})[0] == 403
    assert a.http("/api/provider/control", {})[0] == 403
    assert a.n == 0
    a.record("offline edits/estimate and negative authorization checks", length=len(text))
    trial_id = a.api("preview", permission)
    denied = a.deny("preview", permission, "approval_used")
    assert denied["run"] == trial_id["id"]
    first = a.wait(trial_id)
    action = a.claim(first, "preview-A")
    row = a.lab.rows()[0]
    assert row["auth"] and row["prompt"] == text + '\n{"place":"library"}'
    assert row["aspect_ratio"] == "1:1" and row["image_size"] == "1K" and not row.get("quality")
    assert row["image_sha256"] == action["original"]
    assert a.n == 1
    a.record("private A; identical confirmation refused", trial=first["id"])
    base_plan = a.plan(first)
    a.deny("publish", base_plan, "not_authorized")
    a.deny("publish", dict(base_plan, grant=dict(cap=2, parallel=1, hours=1)), "cost_unknown")
    a.deny("publish", dict(base_plan, grant=dict(cap=2, parallel=1, hours=1, acceptCost="count")), "output_unknown")
    a.deny("publish", dict(base_plan, approval="f" * 64), "approval")
    broken = a.home / "originals" / action["original"][:2] / (action["original"] + ".bin")
    saved = broken.read_bytes()
    try:
        broken.rename(broken.with_suffix(".save"))
        a.deny("publish", base_plan, "file_missing")
        broken.write_bytes(saved[:-1] + bytes([saved[-1] ^ 1]))
        a.deny("publish", base_plan, "file_mismatch")
    finally:
        broken.with_suffix(".save").replace(broken)
    assert a.api("state")["active"] == "V1"
    a.stop()
    a.start()
    assert a.wait(first)["sha256"] == first["sha256"]
    p = a.publish(first, cap=4)
    assert p["active"] == "V2" and p["probe"] == first["id"]
    a.cmd("Diagnose.cmd")
    assert a.n == 1
    a.record("missing/corrupt originals blocked; cold restart and publish A", publication=p)
    # A new preview may use a different preset. Keep old API on A while trying B.
    a.model(ref="moon", profile="postcard", model=OLD_MODEL, aspect_ratio="3:4")
    doc = a.api("flows/demo")
    doc["graph"]["nodes"][1]["data"]["preset"] = "postcard"
    g = a.api(
        "edit",
        dict(
            graph=doc["graph"],
            op=dict(op="insert", wire="e2", id="border", type="Frame", data=dict(width=17)),
        ),
    )["graph"]
    updated = a.api("save", dict(flow=doc["id"], rev=1, graph=g, name=doc["name"]))
    a.deny("plan", dict(flow="demo", rev=updated["rev"], probeRun=first["id"]), "probe")
    second = a.preview(dict(data, request="竖构图 · 浅海 " + HEX(), rev=2))
    b = a.claim(second, "preview-B")
    assert second["width"] == b["image"]["width"]+34 and second["height"]==b["image"]["height"]+34
    assert b["image"]["width"] < b["image"]["height"]
    assert a.api("state")["active"] == "V2" and a.n == 2
    a.record("trial B is private and different", trial=second["id"], delivery=[second["width"], second["height"]])
    slow_key = HEX()
    event = dict(event_id="library-" + HEX(), scene_revision=41, place="library", observer="桃子",
                 subject="晴汐", encounter=2)
    message = dict(request="桃子的视角，晴汐踮脚伸向高处的书。" + HEX(), context=event)
    following = dict(event, scene_revision=42)
    fresh_request = "晴汐已经拿到蓝色书，桃子从右侧走过来。" + HEX()
    a.lab.set(delay=delay)
    start = time.monotonic()
    slow = a.cmd(
        "Render.cmd",
        "--body-stdin",
        "--submit-only",
        "--key",
        slow_key,
        "--save",
        str(a.temp / "A-client"),
        input=json.dumps(message, ensure_ascii=False).encode(),
    )
    assert slow["release"] == "V2" and slow["id"]
    a.lab.wait(3)
    a.lab.set()
    t = time.monotonic() - start
    assert t < delay and a.api("runs/" + slow["id"])["pending"]
    a.record("independent client exited while A was waiting", run=slow["id"], clientSeconds=t)
    assert json.loads((a.temp/"A-client"/"order.json").read_bytes())["body"] == message
    assert not a.cmd("Render.cmd","--status",slow["id"])["ready"]
    assert a.http("/api/runs/" + first["id"] + "/image",owner=True)[1] == (a.out/"preview-A.png").read_bytes()
    a.record("caller already advanced", event=following, original=event)
    p2 = a.publish(second, cap=6)
    assert p2["active"] == "V3" and a.n == 3
    code, receipt = a.send("new-b", fresh_request, context=following)
    assert code == 202 and receipt["release"] == "V3"
    fast = a.wait(receipt)
    a.claim(fast, "order-B", public=True)
    assert fast["context"] == following and fast["actions"][0]["spec"]["model"] == OLD_MODEL
    assert not any(k in a.lab.rows()[3]["prompt"] for k in ["event_id", "observer", "scene_revision"])
    assert a.api("runs/"+slow["id"])["pending"]
    a.cmd("atelier.cmd","node","set","demo","paint","preset=normal","--expect","2")
    assert a.api("flows/demo")["rev"] == 3
    a.record("r42 displayed, changed draft to r3, r41 still pending", revision=following["scene_revision"],
             display=fast["sha256"], run=fast["id"])
    assert a.n == 4
    a.activate("V2")
    a.cmd("Diagnose.cmd")
    assert a.n == 4
    a.record("publish B and rollback A with no new calls; only new order hit B", order=fast["id"])
    # All concurrent POSTs hit the real listener; none are retries.
    ids = a.race(["single"] * 20, "同一张新稿")
    codes = [code for code, receipt in ids]
    assert codes.count(202) == 1 and codes.count(200) == 19
    assert len(set(r["id"] for _, r in ids)) == 1
    assert a.send("single", "不同正文")[0] == 409
    same = a.wait(ids[0][1])
    assert same["release"] == "V2" and same["actions"][0]["spec"]["model"] == MODEL
    a.claim(same, "order-A2", public=True)
    assert a.n == 5
    a.record("twenty same-key posts; conflict 409", statuses=codes, run=same["id"], job=same["job"])
    # A graph edit and an offline preview while the slow call works.
    other = a.create("sun", "direct")
    offline = a.wait(a.api("preview", dict(flow=other["id"], rev=1, request="海边")))
    assert offline["state"] == "delivered" and a.n == 5
    a.record("offline preview and public fetch while A runs", run=offline["id"])
    old = a.wait(slow, timeout=delay + 40)
    a.claim(old, "order-slow-A", public=True)
    assert old["release"] == "V2"
    rows = a.lab.rows()
    elapsed = (
        datetime.fromisoformat(rows[2]["completed_utc"]) - datetime.fromisoformat(rows[2]["received_utc"])
    ).total_seconds()
    assert elapsed >= delay - 0.1 and rows[2]["model"] == MODEL and rows[3]["model"] == rows[1]["model"]
    assert rows[2]["marker"] != rows[4]["marker"]
    assert old["context"] == event and old["actions"][0]["spec"]["model"] == MODEL
    assert rows[2]["prompt"] == message["request"]+'\n{"place":"library"}'
    shown = fast["sha256"]
    trace = []
    for order in (fast, old):
        now = order["context"]
        applies = (now["event_id"], now["scene_revision"]) == (following["event_id"], following["scene_revision"])
        if applies:
            shown = order["sha256"]
        trace.append(dict(context=now, png=order["sha256"], applies=applies, shown=shown, run=order["id"]))
    assert shown == fast["sha256"] != old["sha256"] and [t["applies"] for t in trace] == [True, False]
    a.write("events.json", dict(current=following, arrivals=trace, simulated=True))
    a.record("A completed on its snapshot", actualPeerSeconds=elapsed, wallSeconds=time.monotonic() - start)
    a.stop()
    a.start()
    out = a.temp / "A-recovered.png"
    assert a.cmd("Render.cmd", "--id", slow["id"], "--out", str(out))["id"] == slow["id"]
    assert sha(out.read_bytes()) == old["sha256"] and a.n == 5
    assert a.send(slow_key, message["request"], context=event)[0] == 200
    # Different key, exactly one remaining credit afterwards.
    code, reply = a.send("different", "同一张新稿")
    assert code == 202 and a.wait(reply)["id"] != same["id"]
    a.activate("V1")
    a.activate("V2")
    assert a.n == 6
    last = a.race([HEX() for _ in range(12)], "最后一次额度")
    assert sum(c == 202 for c, r in last) == 1 and sum(c == 429 for c, r in last) == 11
    winner = a.wait(next(r for c, r in last if c == 202))
    assert a.n == 7
    grants = a.api("providers")["grants"]
    g = next(k for k in grants if k["target"] == "V2")
    assert g["confirmed"] == 4 and g["reserved"] == g["unknown"] == g["remaining"] == 0
    a.record("12-way final allowance race", statuses=[c for c, r in last], winner=winner["id"], grant=g)
    a.stop()
    a.start()
    assert a.send("no-credit", "无剩余额度")[0] == 429
    assert a.send("single", "同一张新稿")[0] == 200
    a.activate("V1")
    a.deny("activate", dict(release="V2", epoch=a.api("state")["epoch"]), "budget")
    a.activate("V3")
    balance = next(k for k in a.api("providers")["grants"] if k["target"] == "V3")
    a.api("provider/control", dict(id=balance["id"], op="revoke"))
    assert a.send("blocked", "已撤权")[0] == 409
    a.record("revocation blocks new requests", grant=balance["id"])
    a.change("connection", "light", 1, enabled=False)
    assert a.send("disabled", "停用后禁止下单")[0] == 409
    assert a.send("new-b", fresh_request, context=following)[0] == 200
    assert a.http("/v1/renders/" + fast["id"] + "/image")[1] == (a.out / "order-B.png").read_bytes()
    assert a.n == 7
    a.write("usage.json", a.api("providers"))
    a.record("no restored credit or new spend on deactivation; old images retrievable")
    a.activate("V1")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=121)
    args = options(parser)
    assert 20 <= args.seconds <= 150
    with rig(args) as a:
        ordering(a, args.seconds)
