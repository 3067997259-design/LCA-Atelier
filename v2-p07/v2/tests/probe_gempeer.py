"""HTTPS end-to-end acceptance, with generated inputs and a separate Gemini peer.

Use a fresh --temp, --out and loopback --port. The rig alone supplies all
synthetic secrets and test trust. No direct workspace, DB or graph-state edits.
The peer in gemini_lab.py runs in a separate process without product imports.
"""
from __future__ import annotations

import argparse
import base64
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import sys
import time

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gemini_fixture import HEX, MODEL, OLD_MODEL, OPENAI, PROTOCOL, TEXT_MODEL, V, draw, options, rig, sha  # noqa: E402
from gemini_lab import HIDDEN, PREFIX  # noqa: E402


def sources():
    files = list((V / "atelier2").glob("*.py"))
    files += [V / "tests" / f for f in (
        "provider_lab.py", "model_fixture.py", "gemini_lab.py", "gemini_fixture.py", "probe_gempeer.py")]
    return {p.relative_to(V).as_posix(): sha(p.read_bytes()) for p in sorted(files)}


def update(s, doc, **nodes):
    graph = deepcopy(doc["graph"])
    for key, fields in nodes.items():
        next(n for n in graph["nodes"] if n["id"] == key)["data"].update(fields)
    return replace(s, doc, graph)


def replace(s, doc, graph):
    return s.api("save", dict(flow=doc["id"], rev=doc["rev"], name=doc["name"], graph=graph))


def create(s, name, template="model", **nodes):
    doc = s.api("new", dict(id=name, name="独立收件测试 " + name, template=template))
    return update(s, doc, **nodes)


def request(doc, text=None, **kw):
    return dict(flow=doc["id"], rev=doc["rev"],
                request=text or ('夜间的合成风景，标牌写着 “微风”\n双引号 "中文" ' + HEX()), **kw)


def refused(s, tag, path, data, *codes, guest=False):
    before = s.n
    status, out = s.http("/api/" + path, data, owner=not guest)
    assert 400 <= status < 500, (tag, status, out.get("code"))
    if guest:
        assert status == 403
    if codes:
        assert out.get("code") in codes, (tag, out.get("code"))
    assert s.n == before
    s.record(tag, path=path, status=status, code=out.get("code"), delta=0)


def run(s, params, n=1, expected="delivered", mode="ok", delay=0):
    s.lab.set(mode, delay)
    before = s.n
    authorized = s.approved(params)
    assert s.n == before
    state = s.wait(s.api("preview", authorized), expected=expected)
    rows = s.lab.rows()[before:]
    assert len(rows) == n, (mode, state["state"], state.get("code"), len(rows), n)
    assert all(r["auth"] for r in rows), mode
    return state, rows


def claim(s, state, row, name, *, keep=False):
    """Compare the independently generated original, delivered PNG and receipt."""
    action = next(a for a in state["actions"] if a["kind"] != "text")
    path = "/api/originals/" + action["id"]
    status, original = s.http(path, owner=True)
    assert status == 200 and sha(original) == row["image_sha256"] == action["original"]
    assert original == (s.out / "peer" / row["image"]).read_bytes()
    assert s.http(path)[0] == 403
    status, png = s.http("/api/runs/" + state["id"] + "/image", owner=True)
    assert status == 200 and sha(png) == state["sha256"]
    with Image.open(BytesIO(original)) as raw, Image.open(BytesIO(png)) as delivered:
        assert delivered.format == "PNG" and delivered.mode == "RGB"
        assert raw.size == delivered.size == (state["width"], state["height"])
        assert row["size"] == "%sx%s" % raw.size
        if raw.mode == "RGB":
            assert raw.tobytes() == delivered.tobytes()
        if raw.mode == "RGBA":
            matte = Image.new("RGB", raw.size, "white")
            matte.paste(raw, mask=raw.getchannel("A"))
            assert matte.tobytes() == delivered.tobytes()
    if keep:
        s.export(name + "-delivered.png", png)
        s.write(name + "-run.json", state)
    return dict(run=state["id"], seq=row["seq"], image=row["image"], original=sha(original),
                delivery=sha(png), size=row["size"], pixelsMatch=True, action=action["id"])


def check_google(s, row, model, op="generations"):
    assert row["action"] == op and row["method"] == "POST"
    assert row["path"] == PREFIX + "/models/" + model + ":generateContent"
    assert row["target"] == s.lab.base and row["model"] == model
    assert row["auth_type"] == "x-goog-api-key" and row["auth"]
    assert row["status"] == 200 and row["accepted"]


def shapes(s):
    """G04. Check the actual field set, final dimensions, model restrictions and length."""
    s.connect(timeout=10)
    s.model(builtin=True)
    s.model(ref="legacy", model="models/" + OLD_MODEL, profile="small", builtin=True)
    s.change("preset", "wide", model="ink", aspect_ratio="16:9", image_size="1K")
    s.model(ref="evolving", profile="transition", builtin=True)
    modified = s.change("model", "evolving", 1, modelId=OLD_MODEL, builtin=True)
    assert modified["id"] == "evolving" and modified["image_sizes"] == [""]
    s.model(ref="manual", profile="narrow", model="manual-image-v1",
            aspect_ratios=["", "3:4"], image_sizes=[""])
    doc = create(s, "geometry", paint=dict(preset="normal", contextKeys="place"))
    assert s.n == 0
    for key, preset, ratio, size, wire_ratio, wire_size, wh in (
        ("default", "normal", "", "", "", "", "1024x1024"),
        ("preset", "wide", "", "", "16:9", "1K", "1376x768"),
        ("omit", "wide", "omit", "omit", "", "", "1024x1024"),
        ("square", "normal", "1:1", "1K", "1:1", "1K", "1024x1024"),
        ("portrait", "wide", "3:4", "2K", "3:4", "2K", "1792x2400"),
        ("legacy", "small", "16:9", "", "16:9", "", "1344x768"),
        ("manual", "narrow", "3:4", "", "3:4", "", "896x1200"),
        ("long", "normal", "21:9", "1K", "21:9", "1K", "1584x672"),
    ):
        doc = update(s, doc, paint=dict(preset=preset, aspect_ratio=ratio, image_size=size))
        context = {"place": "合成图", "excluded": "do-not-forward-" + HEX()}
        text = HEX().ljust(8192, "图") if key == "long" else None
        body = request(doc, text, context=context)
        result, (row,) = run(s, body)
        model = {"small": OLD_MODEL, "narrow": "manual-image-v1"}.get(preset, MODEL)
        check_google(s, row, model)
        fields = {}
        if wire_ratio:
            fields["aspectRatio"] = wire_ratio
        if wire_size:
            fields["imageSize"] = wire_size
        cfg = {"responseModalities": ["IMAGE"]}
        if fields:
            cfg.update(imageConfig=fields)
        assert row["config"] == cfg and row["size"] == wh
        assert row["prompt"] == body["request"] + '\n{"place":"合成图"}'
        assert row["fields"] == ["contents", "generationConfig"] and row["part_count"] == 1
        evidence = claim(s, result, row, key, keep=key == "portrait")
        s.record("G04/" + key, model=model, preset=preset, config=cfg,
                 length=len(body["request"]), **evidence)
    refused(s, "G04/too-long", "estimate", request(doc, "图" * 8193))
    for key, opts in (
        ("over-local-limit", dict(preset="normal", aspect_ratio="21:9", image_size="2K")),
        ("old-model-size", dict(preset="small", aspect_ratio="16:9", image_size="1K")),
        ("undeclared", dict(preset="narrow", aspect_ratio="4:3", image_size="")),
        ("wrong-protocol", dict(preset="normal", quality="high")),
    ):
        doc = update(s, doc, paint=opts)
        refused(s, "G04/" + key, "estimate", request(doc), "capability")
    base = dict(kind="model", id="invalid", connection="light", modelId=OLD_MODEL, capability="image", rev=0)
    for key, fields in (
        ("old-declaration", dict(image_sizes=["", "1K"])),
        ("ratio-outside", dict(aspect_ratios=["", "1:17"])),
        ("duplicate", dict(aspect_ratios=["", "3:4", "3:4"])),
        ("unknown-builtin", dict(modelId="unknown-model", builtin=True)),
        ("text-profile", dict(modelId=TEXT_MODEL)),
    ):
        refused(s, "G04/" + key, "provider/change", dict(base, **fields), "capability")
    assert s.n == 8


def directory(s):
    """G05. No silent lookup. A directory can never certify image capabilities."""
    from concurrent.futures import ThreadPoolExecutor

    s.connect(timeout=5)
    s.model(aspect_ratios=["", "1:1"], image_sizes=[""])
    s.connect("other", protocol=OPENAI)
    doc = create(s, "directory", paint=dict(preset="normal"))
    s.api("estimate", request(doc))
    provider = s.api("providers")
    saved = provider["models"]
    assert saved[0]["declared"] == "manual" and saved[0]["evidence"] is None
    assert not s.n
    path = "provider/directory"
    query = dict(id="light", rev=1, pages=2, confirm=True)

    def lookup(mode, pages, received, *, names=None, truncated=False, delay=0):
        s.lab.set(mode, delay)
        before = s.n
        status, data = s.http("/api/" + path, dict(query, pages=pages), owner=True)
        fresh = s.lab.rows()[before:]
        assert len(fresh) == received <= pages, (mode, len(fresh), received, status, data.get("code"))
        for n, row in enumerate(fresh, start=1):
            assert row["action"] == "queries" and row["auth_type"] == "x-goog-api-key" and row["auth"]
            assert row["page"] == n and row["page_size"] == 100 and row["method"] == "GET"
            assert row["target"] == s.lab.base and row["path"] == PREFIX + "/models"
            assert not row["body_bytes"] and not row["prompt"] and not row["refs"]
        if names is None:
            assert status == 409 and data["code"], (mode, status, list(data))
        else:
            assert status == 200 and data["source"] == "directory" and data["connection"] == "light"
            assert data["connectionRev"] == 1 and data["truncated"] is truncated and data["pages"] == received
            assert [m["modelId"] for m in data["models"]] == names
            for m in data["models"]:
                assert set(m) == {"modelId", "name", "version", "displayName", "inputTokenLimit",
                                  "outputTokenLimit", "supportedGenerationMethods"}
                assert m["name"] == "models/" + m["modelId"]
                assert m["inputTokenLimit"] == 17001 and m["outputTokenLimit"] == 4159
                if mode == "dir_wrong_method":
                    assert m["supportedGenerationMethods"] == ["countTokens"]
        assert s.api("providers")["models"] == saved
        s.record("G05/" + ("timeout" if delay else mode), status=status, delta=received, limit=pages,
                 response=data if status == 200 else data["code"], retainedManual=True)

    lookup("ok", 2, 2, names=[MODEL, OLD_MODEL])
    s.write("manual.json", saved)
    refused(s, "G05/ordinary-guest", path, query, guest=True)
    for tag, changes in (("no-confirm", dict(confirm=False)), ("confirm-string", dict(confirm="yes")),
                         ("overlimit", dict(pages=4)), ("zero", dict(pages=0)), ("bool", dict(pages=True)),
                         ("stale", dict(rev=2)), ("other-protocol", dict(id="other")),
                         ("extra-field", dict(request="no sending"))):
        refused(s, "G05/" + tag, path, dict(query, **changes))
    lookup("ok", 1, 1, names=[MODEL], truncated=True)
    lookup("dir_empty", 3, 1, names=[])
    lookup("dir_one", 3, 1, names=[MODEL])
    lookup("dir_many", 3, 3, names=[MODEL, OLD_MODEL, TEXT_MODEL], truncated=True)
    lookup("dir_wrong_method", 1, 1, names=[MODEL], truncated=True)
    for mode in ("dir_malformed", "dir_duplicate", "dir_junk", "dir_echo", "dir_bad_token", "dir_host",
                 "dir_oversize", "403", "429", "redirect", "echo", "bad_json", "huge_body"):
        lookup(mode, 3, 1)
    for mode in ("dir_loop", "dir_duplicate_page"):
        lookup(mode, 3, 2)
    lookup("ok", 3, 1, delay=6)
    # While the first page is in flight, another may not start. Revocation before
    # the second page is constructed must prevent another request entirely.
    s.lab.set("ok", 1.5)
    before = s.n
    with ThreadPoolExecutor(max_workers=1) as pool:
        reading = pool.submit(s.http, "/api/" + path, query, owner=True)
        s.lab.wait(before + 1)
        refused(s, "G05/second-click", path, query, "busy")
        s.change("connection", "light", 1, enabled=False)
        status, data = reading.result()
        assert status == 409 and data["code"] == "disabled", (status, data.get("code"))
    assert s.n == before + 1
    refused(s, "G05/disabled", path, dict(query, rev=2), "disabled")
    s.stop()
    s.start()
    final = s.api("providers")
    assert final["models"] == saved and final["presets"] == provider["presets"]
    assert not final["grants"] and s.n == before + 1
    assert all(r["action"] == "queries" for r in s.lab.rows())
    s.record("G05/revoked-during-first-page", retainedManual=True, retainedPresets=True,
             generations=0, hiddenQueries=0, retryAfterRestart=0)


def openai(s):
    s.connect("compat", protocol=OPENAI)
    for key, kind in (("otext", "text"), ("opicture", "image"), ("omodify", "edit")):
        fields = dict(sizes=["", "1024x1024"], qualities=["", "low"]) if kind != "text" else {}
        s.change("model", key, connection="compat", modelId="synthetic-" + key, capability=kind, **fields)
        cfg = dict(size="1024x1024", quality="low") if kind != "text" else {}
        s.change("preset", key + "preset", model=key, **cfg)


def reference(s):
    """G07. Track the actual normalized PNGs, not just material nicknames."""
    from PIL import PngImagePlugin

    s.connect()
    s.model(kind="edit", ref="editor", profile="modify", max_refs=2, aspect_ratio="4:5")
    s.model(kind="text", ref="scribe", profile="rewrite")
    s.model()
    openai(s)

    def material(ref, rev, purpose, color):
        tag = ref + str(rev + 1)
        buf = BytesIO()
        info = PngImagePlugin.PngInfo()
        info.add_text("Comment", "raw-only-" + HEX())
        with Image.open(BytesIO(draw(tag, color))) as img:
            img.save(buf, format="PNG", pnginfo=info)
        raw = buf.getvalue()
        result = s.api("material/import", dict(id=ref, version=rev, label=tag, purpose=purpose,
                                              data=base64.b64encode(raw).decode()))
        assert result["version"] == rev + 1 and result["image"]["original"] == sha(raw)
        path = f"/api/materials/{ref}/{rev + 1}"
        status, normalized = s.http(path, owner=True)
        assert status == 200 and sha(normalized) == result["image"]["sha256"] != sha(raw)
        assert b"raw-only-" not in normalized and s.http(path)[0] == 403
        s.export(tag + "-raw.png", raw)
        s.export(tag + "-normalized.png", normalized)
        return sha(normalized)

    def permit(ref, version, rev=0, enabled=True, target="light"):
        return s.api("provider/change", dict(kind="permission", rev=rev, connection=target,
                                             material=ref, version=version, enabled=enabled, connectionRev=1))

    a1 = material("figure", 0, "actor", "#3d8d88")
    scene = material("scene", 0, "wide", "#55557b")
    prop = material("book", 0, "object", "#db6743")
    initial = "figure@1:actor,scene@1:wide"
    reverse = "scene@1:wide,figure@1:actor"
    revised = "scene@1:wide,figure@2:actor"
    doc = create(s, "reference", "reference", refs=dict(selection=initial), paint=dict(preset="modify"))
    permit("figure", 1)
    permit("scene", 1)
    permit("book", 1)
    assert not s.n and len({a1, scene, prop}) == 3

    def generate(tag, doc, order, purposes=None):
        params = request(doc)
        plan = s.api("estimate", params)["actions"][0]
        assert [r["image"]["sha256"] for r in plan["refs"]] == order
        result, (row,) = run(s, params)
        action, = result["actions"]
        assert action["request"]["refs"] == row["refs"] == order
        assert row["prompt"] == params["request"] and row["action"] == "edits"
        if purposes:
            check_google(s, row, MODEL, "edits")
            assert row["purposes"] == plan["referenceLabels"] == purposes
            assert row["part_count"] == len(order) * 2 + 1
            assert row["body_bytes"] == plan["bodyBytes"] and not plan["boundOnly"]
        else:
            assert row["target"] == s.lab.openai_base and row["path"].endswith("/images/edits")
            assert row["auth_type"] == "Bearer"
        evidence = claim(s, result, row, tag, keep=True)
        s.record("G07/" + tag, hashes=order, purposes=purposes, bytes=row["body_bytes"], **evidence)
        return result

    first = generate("first", doc, [a1, scene], ["参考图 1（人物）", "参考图 2（场景全景）"])
    doc = update(s, doc, refs=dict(selection=reverse))
    labels = ["参考图 1（场景全景）", "参考图 2（人物）"]
    generate("reverse", doc, [scene, a1], labels)
    a2 = material("figure", 1, "actor", "#bf8841")
    assert a1 != a2
    doc = update(s, doc, refs=dict(selection=revised))
    refused(s, "G07/new-version-unapproved", "estimate", request(doc), "material_denied")
    permit("figure", 2)
    generate("replacement", doc, [scene, a2], labels)
    for tag, selection, profile, code in (
        ("missing", "figure@2:actor,shelf@1:close", "modify", "material_missing"),
        ("role", "scene@1:close,figure@2:actor", "modify", "material_role"),
        ("too-many", revised + ",book@1:object", "modify", "provider_refs"),
        ("image", revised, "normal", "capability"),
        ("text", revised, "rewrite", "capability"),
        ("other", revised, "omodifypreset", "material_denied"),
    ):
        doc = update(s, doc, refs=dict(selection=selection), paint=dict(preset=profile))
        refused(s, "G07/" + tag, "estimate", request(doc), code)
    permit("figure", 2, target="compat")
    permit("scene", 1, target="compat")
    generate("compat", doc, [scene, a2])
    doc = update(s, doc, paint=dict(preset="modify"))
    stale = s.approved(request(doc))
    permit("figure", 2, rev=1, enabled=False)
    refused(s, "G07/revoked", "preview", stale, "material_denied")
    refused(s, "G07/revoked-estimate", "estimate", request(doc), "material_denied")
    permit("figure", 2, rev=2)
    refused(s, "G07/regranted", "preview", stale, "approval")
    s.stop()
    s.start()
    record = s.api("runs/" + first["id"])
    assert record["actions"][0]["request"]["refs"] == [a1, scene]
    evidence = claim(s, record, s.lab.rows()[0], "reopen")
    assert s.n == 4
    s.record("G07/reopened-immutable-original", hashes=[a1, scene], **evidence)


def observe(s, result):
    """Independently reconcile reserved calls, consumed calls and run history."""
    actions = result["actions"]
    statuses = [a["state"] for a in actions]
    counts = dict(confirmed=statuses.count("confirmed") + statuses.count("rejected"),
                  unknown=statuses.count("unknown"), released=statuses.count("released"), reserved=0)
    assert sum(counts.values()) == len(actions), statuses
    grant = next(g for g in s.api("providers")["grants"] if g["id"] == actions[0]["grant_id"])
    assert all(grant[k] == v for k, v in counts.items()), (statuses, counts)
    assert grant["cap"] == len(actions) and grant["unused"] == counts["released"] and not grant["remaining"]
    if result["state"] in ("failed", "unknown"):
        # A stable polling URL exists even when the job never produced a file.
        assert not result["ready"] and "sha256" not in result
        assert result["image_url"] == "/api/runs/" + result["id"] + "/image"
        assert 400 <= s.http(result["image_url"], owner=True)[0] < 500
    return dict(id=result["id"], state=result["state"], code=result.get("code"), actions=statuses,
                accounting=counts, images=sum(int(bool(a["original"])) for a in actions),
                unused=grant["unused"], scope=grant["scope"])


def reopen(s, samples):
    before = s.n
    s.stop()
    s.start()
    for item in samples:
        result = s.api("runs/" + item["id"])
        assert observe(s, result) == item
    assert s.n == before
    s.record("reopened", runs=len(samples), retained=True, resent=0)


def rewrite(s):
    """G08. Verify Google and OpenAI text, not just one all-Google path."""
    s.connect()
    s.model()
    s.model("text", "writer", "draft", builtin=True)
    openai(s)
    instruction = "只按给出的三个字段组织镜头。" + HEX()
    doc = create(s, "words", "rewrite",
                 rewrite=dict(preset="draft", field="prompt", contextKeys="place",
                              instruction=instruction, pattern="镜头\n{text}"),
                 paint=dict(preset="normal"))
    assert not s.n
    for key, profile, field, mode in (("native", "draft", "prompt", "text_json"),
                                      ("compat", "otextpreset", "camera", "text_json"),
                                      ("final-text", "draft", "text", "thought_text"),
                                      ("inert", "draft", "text", "text_inject")):
        doc = update(s, doc, rewrite=dict(preset=profile, field=field))
        params = request(doc, context=dict(place="图书馆", hidden="excluded-" + HEX()))
        result, (writer, image) = run(s, params, 2, mode=mode)
        assert writer["prompt"] == "镜头\n" + params["request"] + '\n{"place":"图书馆"}'
        assert writer["action"] == "chat"
        if profile == "draft":
            check_google(s, writer, TEXT_MODEL, "chat")
            assert writer["system"] == instruction
            assert writer["fields"] == ["contents", "systemInstruction"]
        else:
            assert writer["target"] == s.lab.openai_base and writer["auth_type"] == "Bearer"
            assert writer["path"].endswith("/chat/completions")
            assert writer["messages"][0] == dict(role="system", content=instruction)
        check_google(s, image, MODEL)
        output = writer["text"] if field == "text" else json.loads(writer["text"])[field]
        assert image["prompt"] == output
        assert result["actions"][0]["output"]["text"] == output
        assert result["actions"][1]["request"]["prompt"] == output
        if key != "inert":
            assert writer["marker"] in output
        assert HIDDEN not in output and params["context"]["hidden"] not in output
        evidence = claim(s, result, image, key, keep=key in ("native", "compat"))
        s.record("G08/" + key, field=field, output=output, textSeq=writer["seq"],
                 marker=writer["marker"], ledger=observe(s, result), **evidence)
    doc = update(s, doc, rewrite=dict(field="prompt", preset="draft"))
    failed = []
    for mode in ("text_empty", "text_invalid", "text_missing", "text_type", "text_extra",
                 "text_blank_field", "text_null", "text_long", "text_cut", "echo_success", "401", "drop"):
        result, (writer,) = run(s, request(doc), mode=mode, expected=None)
        assert result["state"] in ("failed", "unknown") and writer["action"] == "chat"
        first, second = result["actions"]
        assert first["kind"] == "text" and second["kind"] == "image" and second["state"] == "released"
        if mode in ("text_invalid", "text_missing", "text_type", "text_extra", "text_blank_field"):
            assert first["state"] == "confirmed" and first["fault"]["code"] == "schema_output"
        ledger = observe(s, result)
        failed.append(ledger)
        s.record("G08/" + mode, seq=writer["seq"], imagesReceived=0, textReceived=1, ledger=ledger)
    params = request(doc, context=dict(place="合成阅览区"))
    step, (writer,) = run(s, dict(params, stopAt="rewrite"), expected="partial", mode="text_json")
    assert writer["action"] == "chat"
    source, = step["actions"]
    output = source["output"]
    assert output["text"] == json.loads(writer["text"])["prompt"]
    assert writer["marker"] in output["text"]
    refused(s, "G08/partial-cannot-publish", "plan",
            dict(flow=doc["id"], rev=doc["rev"], probeRun=step["id"]), "probe")
    reopen(s, failed + [observe(s, step)])
    op = dict(op="replace", type="FixedText", ids=["rewrite"], id="pinned",
              data=dict(source=source["id"], sourceHash=output["hash"]))
    doc = replace(s, doc, s.api("edit", dict(graph=doc["graph"], op=op))["graph"])
    for ratio in ("3:4", "16:9"):
        doc = update(s, doc, paint=dict(aspect_ratio=ratio))
        params["rev"] = doc["rev"]
        result, (image,) = run(s, params)
        check_google(s, image, MODEL)
        assert image["prompt"] == output["text"] and image["aspect_ratio"] == ratio
        fixed = next(n for n in result["trace"] if n["id"] == "pinned")
        assert fixed["detail"]["source"] == source["id"] and fixed["detail"]["hash"] == output["hash"]
        s.record("G08/fixed", textReceived=0, source=source["id"], marker=writer["marker"],
                 ratio=ratio, **claim(s, result, image, "pinned"))
    refused(s, "G08/fixed-input", "estimate", dict(params, request="另一个请求"), "fixed_input")
    refused(s, "G08/fixed-context", "estimate", dict(params, context={}), "fixed_input")
    op = dict(op="replace", type="bypass", ids=["pinned"])
    doc = replace(s, doc, s.api("edit", dict(graph=doc["graph"], op=op))["graph"])
    params = request(doc)
    result, (image,) = run(s, params)
    assert image["prompt"] == params["request"] and image["action"] == "generations"
    s.record("G08/direct", textReceived=0, **claim(s, result, image, "direct"))


def response(s):
    """G09 and G10. Distinguish output metadata, deliverability, and accounting."""
    s.connect(timeout=5)
    s.model(builtin=True, aspect_ratio="1:1", image_size="1K")
    doc = create(s, "responses", paint=dict(preset="normal"))
    samples = []
    for mode in ("ok", "mixed", "thought", "thought_final", "jpeg", "webp", "rgba",
                 "chunked", "response_key", "echo_header"):
        result, (row,) = run(s, request(doc), mode=mode)
        check_google(s, row, MODEL)
        receipt = result["actions"][0]["receipt"]
        assert receipt["images"] == row["output_images"] == 1
        assert receipt["usage"] == row["synthetic_usage"]
        if mode == "response_key":
            assert receipt["requestId"] in (None, row["request_id"])
        else:
            assert receipt["requestId"] == "gem_" + row["marker"]
        if mode == "thought":
            assert row["thought_images"] == 1 and row["thought_image_sha256"] != row["image_sha256"]
        ledger = observe(s, result)
        samples.append(ledger)
        evidence = claim(s, result, row, mode, keep=mode in ("thought", "jpeg", "rgba"))
        s.record("G09/" + mode, ledger=ledger, actualReturned=1, delivered=1, receipt=receipt, **evidence)

    expectations = {
        # Values count declared final inline image parts, not usable images.
        "thought_only": 0, "filtered": 0, "blocked": 1, "bad_refusal": 0, "no_candidates": 0,
        "no_parts": 0, "only_text": 0, "multiple": 2, "multi_candidates": 2,
        "bad_b64": 1, "mime_mismatch": 1, "truncated_image": 1, "oversize": 1,
        "bad_image": 1, "animated": 1, "wrong_size": 1, "wrong_area": 1, "url": 0,
        "bad_finish": 1, "bad_role": 1, "compound_part": 1, "invalid_thought": None,
        "json_error": None, "bad_json": None, "duplicate_field": None, "bad_mime": None, "html": None,
        "huge_body": None, "truncate": None, "no_length": None,
        "echo_blob": 1, "echo_mixed": 1, "echo_success": 0, "echo": None, "redirect": None,
        "400": None, "401": None, "403": None, "429": None, "408": None, "500": None, "503": None,
        "drop": None, "timeout": None,
    }
    for mode, reported in expectations.items():
        pending = mode == "timeout"
        result, (row,) = run(s, request(doc), expected=None, mode="ok" if pending else mode,
                             delay=6.2 if pending else 0)
        assert row["action"] == "generations" and row["auth"] and row["auth_type"] == "x-goog-api-key"
        action, = result["actions"]
        expected = "rejected" if mode in {"400", "401", "403", "429", "echo"} else "unknown"
        assert action["state"] == expected, (mode, action["state"], result.get("code"))
        assert result["state"] == ("failed" if expected == "rejected" else "unknown"), (mode, result["state"])
        fault = action["fault"]
        assert not action["original"] and not action["image"] and not action["receipt"]
        assert fault["code"].startswith("provider_")
        assert "images" in fault and fault["images"] == reported, (mode, fault, reported)
        if reported is not None:
            assert row["output_images"] == reported
            assert fault["usage"] == row.get("synthetic_usage", {})
        if mode == "redirect":
            assert fault["code"] == "provider_redirect"
        if mode in ("echo_blob", "echo_success", "echo_mixed"):
            assert fault["code"] == "provider_echo"
        if mode == "wrong_area":
            assert fault["code"] == "provider_size"
        if mode == "wrong_size":
            assert fault["code"] == "provider_ratio"
        assert s.http("/api/originals/" + action["id"], owner=True)[0] >= 400
        ledger = observe(s, result)
        samples.append(ledger)
        group = "G10" if (mode.isdigit() or mode.startswith("echo")
                          or mode in ("drop", "timeout", "redirect")) else "G09"
        s.record(group + "/" + mode, seq=row["seq"], ledger=ledger, delivered=0, delta=1,
                 peerDeclared=row.get("output_images"), parsedImages=reported, fault=fault)
    assert s.n == len(samples)
    reopen(s, samples)
    assert s.lab.counts()["generations"] == s.n
    assert all(r["path"] == PREFIX + "/models/" + MODEL + ":generateContent" for r in s.lab.rows())
    assert len({r["marker"] for r in s.lab.rows()}) == s.n
    s.record("G09+10/no-retry-no-follow", delivered=10, redirectsFollowed=0,
             failedWithoutDelivery=len(expectations), ledger=s.api("providers")["usage"])


def boundary(s):
    """G10. Credentials and approvals do not cross targets, protocols or CAs."""
    cfg = s.connect()
    assert cfg["configured"] and not set(cfg) & {"key", "credential", "vault"}
    s.model(builtin=True)
    doc = create(s, "security", paint=dict(preset="normal"))
    body = request(doc)
    result, (first,) = run(s, body)
    check_google(s, first, MODEL)
    s.record("G10/control", **claim(s, result, first, "control"))
    before = s.n
    # No real hosts or DNS. Invalid local bases are rejected at configuration time.
    base = s.lab.base
    invalid = dict(id="blocked", kind="connection", rev=0, key=s.lab.key, protocol=PROTOCOL)
    for index, address in enumerate((
        base.replace("https://", "http://"), base.replace("127.0.0.1", "127.0.0.2"),
        base.replace("127.0.0.1", "localhost"), base.replace("127.0.0.1", "[::1]"),
        base.replace("127.0.0.1", "user@127.0.0.1"), base + "?debug=1", base + "#fragment",
        base + "/models", base + "/v1beta", base + "/../v1beta", base + "/%2F/v1beta",
        base + r"\bad/v1beta", s.lab.openai_base,
    )):
        refused(s, f"G10/address-{index}", "provider/change", dict(invalid, base=address), "provider_target")
    for index, model in enumerate((
        "models/", "models/models/abc", ".", "a..b", "/other", "a/b", "a%2Fb",
        "model:generateContent", "model?param=1", "prefix#suffix", "id\\path", "a\r\nx", "x" * 257,
    )):
        refused(s, f"G10/model-{index}", "provider/change",
                dict(id="badmodel", kind="model", rev=0, modelId=model, capability="image", connection="light"))
    for path, data in (
        ("provider/change", dict(kind="connection", id="light", rev=1, enabled=False)),
        ("provider/directory", dict(id="light", rev=1, confirm=True, pages=1)),
        ("preview", s.approved(body)), ("estimate", body), ("providers", None), ("actions", None),
    ):
        refused(s, "G10/guest-" + path.split("/")[-1], path, data, guest=True)
    accepted = s.approved(body)
    for field, code in (("acceptCost", "cost_unknown"), ("acceptOutput", "output_unknown")):
        invalid = dict(accepted)
        del invalid[field]
        refused(s, "G10/missing-" + field, "preview", invalid, code)
    for name, change in (
        ("other-protocol", dict(protocol=OPENAI)), ("other-base", dict(base=base.replace("/lab/", "/alt/"))),
    ):
        refused(s, "G10/" + name, "provider/change",
                dict(kind="connection", id="light", rev=1, **change), "no_key")
    assert s.n == before
    # The remote peer rotates its synthetic key first. Exactly one explicit test
    # fails at authentication. A local rotation invalidates prior consent.
    s.keys.append(s.lab.rotate())
    rejected = s.preview(request(doc), expected="failed")
    row = s.lab.rows()[-1]
    assert s.n == before + 1 and not row["auth"] and not row["accepted"] and row["status"] == 401
    assert rejected["actions"][0]["state"] == "rejected"
    s.record("G10/rotated-by-peer", ledger=observe(s, rejected), matched=False, delta=1)
    stored = s.change("connection", "light", 1, key=s.lab.key)
    assert stored["configured"] and stored["keyRef"] != cfg["keyRef"]
    refused(s, "G10/rotated-stale-consent", "preview", accepted, "approval")
    current, (good,) = run(s, body)
    check_google(s, good, MODEL)
    s.record("G10/rotation", **claim(s, current, good, "new-key"))
    stale = s.approved(body)
    s.stop()
    s.start()
    refused(s, "G10/reopen-stale-consent", "preview", stale, "approval")
    assert s.n == 3
    current = s.change("connection", "light", 2, forget=True)
    assert not current["configured"] and not current["enabled"]
    refused(s, "G10/forgotten", "estimate", body, "disabled")
    refused(s, "G10/reactivate-without-key", "provider/change",
            dict(kind="connection", id="light", rev=3, enabled=True), "no_key")
    # Real TLS using a synthetic leaf and a deliberately unrelated trust root.
    s.stop()
    s.env["ATELIER_TEST_CA"] = str(s.lab.bad_ca)
    s.start()
    s.connect("invalid")
    s.model(ref="untrusted", profile="badca", connection="invalid")
    doc = update(s, doc, paint=dict(preset="badca"))
    bad, empty = run(s, request(doc), n=0, expected="failed")
    assert not empty and bad["code"] == "provider_tls"
    assert bad["actions"][0]["state"] == "released"
    s.record("G10/tls-before-http", ledger=observe(s, bad), delta=0)
    refused(s, "G10/tls-directory", "provider/directory",
            dict(id="invalid", rev=1, confirm=True, pages=2), "provider_tls")
    s.stop()
    s.env["ATELIER_TEST_CA"] = str(s.lab.ca)
    s.start()
    assert not any(c["configured"] for c in s.api("providers")["connections"])
    refused(s, "G10/mismatched-environment", "estimate", request(doc), "disabled")
    assert s.n == 3
    s.record("G10/no-retry", receivedGood=2, authRejected=1, wrongTlsHttp=0, credentialsScanned=len(s.keys))


SUITES = {"shapes": shapes, "directory": directory, "reference": reference, "rewrite": rewrite, "response": response, "boundary": boundary}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", required=True, choices=SUITES)
    args = options(parser)
    start = sources()
    t0 = time.monotonic()
    with rig(args) as s:
        s.write("source.json", start)
        s.start()
        SUITES[args.suite](s)
        s.stop()
        final = sources()
        changed = [k for k in sorted(set(start) | set(final)) if start.get(k) != final.get(k)]
        s.write("result.json", dict(suite=args.suite, elapsed=round(time.monotonic() - t0, 2),
                                    counts=s.lab.counts(), checks=len(s.log), changed=changed))
        print("Passed", args.suite, s.n, "changes", changed, flush=True)


if __name__ == "__main__":
    main()
