"""Author-only isolation, conditional coverage and stale binding checks with synthetic data.

Passing a production-mode profile here never performs a provider request. The
only permitted destination in every positive send is the ephemeral HTTPS lab.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gemini_fixture import HEX, options, rig, sha, PROTOCOL, TEXT_MODEL
from model_fixture import graph, encode  # noqa: E402


def grant(a, version):
    return next(row for row in a.api("providers")["grants"] if row["target"] == version)


def insert(a, doc, wire, node, kind, **data):
    return a.api("edit", dict(graph=doc, op=dict(op="insert", wire=wire, id=node, type=kind, data=data)))[
        "graph"
    ]


def approve(cap=3):
    return dict(acceptCost="count", acceptOutput="variable", cap=cap, parallel=1, hours=1)


def verify_import(a):
    doc = a.create(paint=dict(preset="normal"))
    body = dict(flow=doc["id"], rev=1, request="打开的连接 " + HEX())
    path = a.temp / "portable.json"
    a.cmd("atelier.cmd", "flow", "show", "demo", "--out", str(path))
    clean = path.read_bytes()
    assert a.lab.key.encode() not in clean and b"https://" not in clean and b"credential" not in clean
    rows = []
    for k, v in (
        ("base", a.lab.base),
        ("grant", approve()),
        ("preset", "https://example.invalid"),
        ("contextKeys", "https://example.invalid"),
    ):
        untrusted = deepcopy(doc["graph"])
        untrusted["nodes"][1]["data"][k] = v
        path.write_text(encode(untrusted), encoding="utf-8")
        result = a.cmd("atelier.cmd", "flow", "inspect", "demo", "--file", str(path), check=False)
        assert not result["ok"]
        rows.append([k, result["code"]])
    doc["graph"]["nodes"][1]["data"]["preset"] = "elsewhere"
    path.write_text(encode(doc["graph"]), encoding="utf-8")
    result = a.cmd("atelier.cmd", "flow", "inspect", "demo", "--file", str(path))
    assert any("elsewhere" in note and "缺少" in note for note in result["bindingWarnings"])
    for name in ("id", "base", "name"):
        cfg = dict(kind="connection", id="oops", base=a.lab.base, rev=0, name="测试", key=a.lab.key)
        cfg[name] = ((a.lab.base + "/") if name == "base" else "") + a.lab.key
        a.deny("provider/change", cfg, "key_in_config")
    a.deny(
        "provider/change",
        dict(kind="model", id="oops", rev=0, connection="light", modelId=a.lab.key, capability="image"),
        "key_in_config",
    )
    for path in ("/api/providers", "/api/actions", "/api/flows/demo", "/api/runs"):
        assert a.http(path)[0] == 403
    for path in (
        "/api/provider/change",
        "/api/provider/control",
        "/api/provider/directory",
        "/api/preview",
        "/api/publish",
        "/api/stop",
    ):
        assert a.http(path, {})[0] == 403
    for key in ("model", "base", "approval", "grant", "preset"):
        assert a.send(HEX(), **{key: "forbidden"})[0] == 422
    assert a.n == 0 and len(a.api("providers")["connections"]) == 1
    a.record(
        "imports, misplaced key fields, missing preset and caller isolation",
        rejected=rows,
        exportSha=sha(clean),
        warnings=result["bindingWarnings"],
    )
    return body


def verify_branches(a):
    mixed = graph.template("branch")
    mixed["nodes"][2] = graph.node("Generate", "coast", 516, 0, preset="normal")
    a.api("new", dict(id="one", name="仅海边发给模型", graph=mixed))
    local = dict(flow="one", rev=1, request="湖边")
    remote = dict(local, request="海边")
    estimate = a.api("estimate", local)
    assert estimate["count"] == 0 and estimate["skipped"] == ["coast"]
    trial = a.preview(local)
    assert not trial["actions"] and a.n == 0
    plan = a.api("plan", dict(flow="one", rev=1, probeRun=trial["id"]))
    assert not plan["canPublish"] and plan["uncovered"] == ["coast"]
    a.deny("publish", dict(a.plan(trial), grant=approve()), "probe")
    assert a.api("state")["active"] == "V1"
    a.record("local arm, untested provider blocked", run=trial["id"], uncovered=plan["uncovered"])
    complete = a.preview(remote)
    a.publish(complete, cap=3)
    assert a.n == 1
    before = grant(a, "V2")
    code, item = a.send("lake-local", "傍晚的湖")
    assert code == 202 and not a.wait(item)["actions"] and a.n == 1
    assert grant(a, "V2") == before
    code, item = a.send("coast-remote", "傍晚的海")
    public = a.wait(item)
    assert code == 202 and len(public["actions"]) == 1 and a.n == 2
    assert set(a.http("/v1/renders/" + public["id"])[1]).isdisjoint(
        {
            "graph",
            "spec",
            "actions",
            "receipt",
            "trace",
            "request",
            "context",
            "assets",
            "node",
            "connection",
            "model",
        }
    )
    a.record(
        "published, local branch costs 0, selected branch costs 1", id=public["id"], balance=grant(a, "V2")
    )
    both = deepcopy(mixed)
    both["nodes"][3] = graph.node("Generate", "sky", 516, 250, preset="normal")
    a.api("new", dict(id="two", name="两条模型分支", graph=both))
    trial = a.preview(dict(local, flow="two"))
    assert a.n == 3 and [v["node"] for v in trial["actions"]] == ["sky"]
    plan = a.api("plan", dict(flow="two", rev=1, probeRun=trial["id"]))
    assert not plan["canPublish"] and plan["uncovered"] == ["coast"]
    a.deny("publish", dict(a.plan(trial), grant=approve()), "probe")
    assert a.api("state")["active"] == "V2"
    a.record("two model arms cannot borrow one proof", run=trial["id"], uncovered=plan["uncovered"])
    return complete


def verify_pending(a):
    a.model("text", "pen", "fix", TEXT_MODEL)
    g = graph.template("rewrite")
    g["nodes"][1]["data"].update(preset="fix", field="prompt")
    g["nodes"][2]["data"].update(preset="normal", contextKeys="place")
    g = insert(a, g, "e2", "cut", "Template", pattern="低视角 [ {text} ] 逆光。")
    a.api("new", dict(id="unknown", name="动态输入", graph=g))
    body = dict(flow="unknown", rev=1, request="雨天", context=dict(place="藏书室", other="不应发送-777"))
    preview = a.api("estimate", body)
    image = preview["actions"][1]
    assert (
        image["pending"]
        and image["prompt"] is None
        and all(s in image["previewText"] for s in ("低视角", "待生成", "→ prompt", "逆光", "藏书室"))
    )
    assert body["context"]["other"] not in encode(preview)
    a.lab.set(mode="text_json")
    result = a.preview(body)
    target = a.lab.rows()[-1]["prompt"]
    assert target == image["previewText"].replace(
        "⟪待生成 · rewrite → prompt⟫", result["actions"][0]["output"]["text"]
    )
    a.record("pending template literals and context match final", preview=image["previewText"], target=target)
    g = graph.template("branch")
    g["nodes"][2] = graph.node("Generate", "coast", 525, 0, preset="normal")
    g = insert(a, g, "e1", "before", "LLM", preset="fix", field="prompt")
    a.api("new", dict(id="choose", name="改写后选择", graph=g))
    task = dict(flow="choose", rev=1, request="海浪 " + HEX())
    a.deny("estimate", task, "branch_cost")
    count = a.n
    stopped = a.preview(dict(task, stopAt="before"), expected="partial")
    assert a.n == count + 1 and len(stopped["actions"]) == 1
    assert a.api("state")["latestPreviews"]["choose"] == stopped["id"]
    a.deny("plan", dict(flow="choose", rev=1, probeRun=stopped["id"]), "probe")
    a.record("branch needs fixed source, stop before the decision", run=stopped["id"])
    draft = a.create("draft", "rewrite", rewrite=dict(preset="fix", field="prompt"))
    first = dict(flow=draft["id"], rev=1, request="先确认构图，再决定绘图连接。")
    a.deny("estimate", first, "no_binding")
    provisional = dict(first, stopAt="rewrite")
    check = a.api("estimate", provisional)
    assert check["count"] == 1 and check["skipped"] == ["paint"]
    a.deny("preview", dict(first, approval=check["approval"], acceptCost="count"), "no_binding")
    before = a.n
    result = a.preview(provisional, expected="partial")
    assert len(result["actions"]) == 1 and a.n == before + 1 and result["actions"][0]["kind"] == "text"
    a.deny("plan", dict(flow=draft["id"], rev=1, probeRun=result["id"]), "no_binding")
    a.record(
        "only the LLM needs configuration for a partial trial", run=result["id"], skipped=check["skipped"]
    )


def verify_changes(a, body, private):
    before = a.n
    once = a.approved(body)
    with ThreadPoolExecutor(max_workers=6) as pool:
        replies = list(pool.map(lambda _: a.http("/api/preview", once, owner=True), range(6)))
    accepted = [r for c, r in replies if c == 202]
    refused = [r for c, r in replies if c == 409]
    assert (
        len(accepted) == 1
        and len(refused) == 5
        and all(r["code"] == "approval_used" and r["run"] == accepted[0]["id"] for r in refused)
    )
    item = a.wait(accepted[0])
    assert a.n == before + 1
    a.record("six confirmations share a one-use approval", id=item["id"], statuses=[c for c, _ in replies])
    leftover = a.approved(body)
    a.stop()
    a.start()
    a.deny("preview", leftover, "approval")
    a.deny("preview", once, "approval", "approval_used")
    assert a.n == before + 1
    a.record("restart rejects old approvals, including unused one")
    plan = a.plan(item)
    unused = a.approved(body)
    a.change("preset", "normal", 1, aspect_ratio="3:4")
    a.deny("preview", unused, "approval")
    a.deny("publish", dict(plan, grant=approve()), "probe")
    code, response = a.send("snapshot", "海湾")
    assert code == 202 and a.wait(response)["ready"] and a.lab.rows()[-1]["aspect_ratio"] == "16:9"
    a.record("old preset pinned on V2, stale preview and publish refused", public=response["id"])
    a.change("preset", "normal", 2, enabled=False)
    a.change("preset", "normal", 3, enabled=True)
    assert a.send(HEX(), "海湾")[0] == 409
    g = grant(a, "V2")
    assert g["status"] == "blocked" and g["remaining"] == 0 and g["unused"] == 1, g
    assert a.send("snapshot", "海湾")[0] == 200
    a.record("re-enabling does not restore old authorization", grant=g)
    fresh = a.preview(body)
    a.publish(fresh)
    assert a.api("state")["active"] == "V3"
    old = a.approved(body)
    count = a.n
    a.deny(
        "provider/change", dict(kind="connection", id="light", rev=1, base=a.lab.base.replace("/lab/", "/other/")), "no_key"
    )
    assert a.api("providers")["connections"][0]["rev"] == 1
    key = a.lab.rotate()
    a.keys.append(key)
    a.change("connection", "light", 1, key=key)
    a.deny("preview", old, "approval")
    a.deny("plan", dict(flow=body["flow"], rev=1, probeRun=fresh["id"]), "probe")
    code, error = a.send("wrong-binding", "海湾")
    assert code == 409 and error["code"] == "disabled" and set(error) == {"code", "error"}
    assert a.n == count
    assert a.wait(private)["sha256"] == private["sha256"]
    a.record("key rotation blocks old authorization, address change requires a new credential", blocked=error)
    new = a.preview(body)
    assert a.lab.rows()[-1]["auth"] and a.n == count + 1
    credential = a.approved(body)
    a.change("connection", "light", 2, forget=True)
    a.deny("preview", credential, "disabled")
    assert not any(p.name != "generation.dpapi" for p in (a.home / "provider-vault").glob("*.dpapi"))
    c = a.api("providers")["connections"][0]
    assert not c["enabled"] and not c["configured"]
    a.record("rotated key works only with fresh trial, revoked key removed", run=new["id"])


def verify_profiles(a):
    a.change("connection", "light", 3, key=a.lab.key, enabled=True)
    body = dict(flow="demo", rev=1, request="证书边界")
    trial = a.preview(body)
    a.publish(trial)
    private = a.plan(trial)
    count = a.n
    a.stop()
    a.env["ATELIER_TEST_CA"] = str(a.lab.bad_ca)
    a.start()
    assert not a.api("providers")["connections"][0]["configured"]
    a.deny("publish", dict(private, grant=approve()), "disabled")
    a.change("connection", "light", 4, key=a.lab.key, enabled=True)
    failed = a.preview(body, expected="failed")
    assert failed["code"] == "provider_tls" and failed["actions"][0]["state"] == "released" and a.n == count
    a.record("wrong trust root rejected before HTTP", id=failed["id"], error=failed["code"])
    a.stop()
    del a.env["ATELIER_TEST_CA"]
    a.start()
    assert not a.api("providers")["test"]
    official = "https://generativelanguage.googleapis.com/v1beta"
    a.deny("provider/change", dict(kind="connection", id="wrong", rev=0, base=official, protocol=PROTOCOL, key=a.lab.key),
           "provider_key")
    a.deny("provider/change", dict(kind="connection", id="wrong", rev=0, protocol=PROTOCOL, base=a.lab.base, enabled=False),
           "provider_target")
    a.deny("preview", dict(body, approval="0"*64, acceptCost="count", acceptOutput="variable"), "disabled")
    offline = a.cmd("atelier.cmd","connection","add","shape2","--protocol","google","--disable")
    assert offline["base"] == official and not offline["configured"]
    c = a.api("providers")["connections"][0]
    assert not c["configured"]
    a.deny("publish", dict(private, grant=approve()), "disabled")
    a.deny(
        "provider/change",
        dict(kind="connection", id="wrong", rev=0, base="https://api.openai.com/v1", key=a.lab.key),
        "provider_key",
    )
    a.deny(
        "provider/change",
        dict(kind="connection", id="wrong", rev=0, base=a.lab.openai_base, enabled=False),
        "provider_target",
    )
    local = a.change("connection", "shape", 0, base="https://api.openai.com/", enabled=False)
    assert local["base"] == "https://api.openai.com/v1" and not local["configured"]
    basic = a.change(
        "model", "manual", 0, connection="shape", modelId="no-asserted-parameters", capability="image"
    )
    assert basic["sizes"] == [""] and basic["qualities"] == [""]
    for opt in (dict(size="1024x1024"), dict(quality="low")):
        a.deny("provider/change", dict(kind="preset", id="p", rev=0, model="manual", **opt), "capability")
    a.record("undeclared model parameters omitted; unsupported overrides blocked")
    assert a.wait(trial)["sha256"] == trial["sha256"]
    assert a.n == count
    a.record(
        "normal startup refuses test proofs, keys and endpoints; local-only URL normalization",
        productionCalls=0,
        productionUploads=0,
        productionFees=0,
    )


if __name__ == "__main__":
    with rig(options()) as studio:
        studio.start().enroll(aspect_ratio="16:9",image_size="1K")
        proposal = verify_import(studio)
        proof = verify_branches(studio)
        verify_pending(studio)
        verify_changes(studio, proposal, proof)
        verify_profiles(studio)
        studio.record("PASS policy checks")
