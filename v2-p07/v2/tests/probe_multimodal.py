"""Independent two-peer M2.2 / M2.3 checks through the running application.

Only synthetic inputs in new isolated workspaces. No direct DB access. The
second, history-free workspace tests a real missing fixed input.
"""

import argparse
import base64
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import secrets
import sys

from PIL import Image, ImageDraw, PngImagePlugin

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model_fixture import TestStudio, V, options, sha  # noqa: E402
from provider_lab import Lab  # noqa: E402


def node(graph, key):
    return next(n for n in graph["nodes"] if n["id"] == key)


def sample(label, color):
    """A private test fixture with transparency and metadata to strip."""
    image = Image.new("RGBA", (256, 176), (25, 42, 60, 165))
    brush = ImageDraw.Draw(image)
    brush.rectangle((16, 16, 240, 160), fill=color)
    brush.ellipse((46, 28, 119, 101), fill="#fed68b")
    brush.text((52, 112), label, font_size=25, fill="white")
    buf, info = BytesIO(), PngImagePlugin.PngInfo()
    info.add_text("private-lab-label", "raw-only-" + secrets.token_hex(5))
    image.save(buf, "PNG", pnginfo=info)
    return buf.getvalue()


class Audit:
    def __init__(self, studio, writer):
        self.s = studio
        self.writer = writer
        self.painter = studio.lab
        self.events = []
        self.body = dict(request="临时构图“天文台的折纸”\n纸风筝里的蓝灯 " + secrets.token_hex(4),
                         context=dict(place="ridge", event_id="omit-" + secrets.token_hex(4),
                                      scene_revision=28))
        self.instruction = "为单张插画设计构图，输出 prompt、camera、notes 三个文字字段。"

    def counts(self):
        return self.writer.counts()["received"], self.painter.counts()["received"]

    def evidence(self, title, **fields):
        text, image = self.counts()
        self.events.append(dict(case=title, received=dict(text=text, image=image), **fields))
        self.s.write("multimodal.json", self.events)
        print(title, "text", text, "image", image, flush=True)

    def reject(self, title, path, data, *codes):
        before = self.counts()
        issue = self.s.deny(path, data, *codes)
        assert before == self.counts()
        self.evidence(title, blocked=issue["code"], node=issue.get("node"))
        return issue

    def create(self, key, template, **configs):
        doc = self.s.api("new", dict(id=key, name="独立验证 " + key, template=template))
        return self.update(doc, **configs)

    def update(self, doc, graph=None, **configs):
        graph = deepcopy(graph or doc["graph"])
        for key, config in configs.items():
            node(graph, key)["data"].update(config)
        return self.s.api("save", dict(flow=doc["id"], name=doc["name"], rev=doc["rev"], graph=graph))

    def request(self, doc, **changes):
        return {**self.body, "flow": doc["id"], "rev": doc["rev"], **changes}

    def picture(self, run, title):
        """Cross-check the owner original and decoded delivery against the peer."""
        entry = self.painter.rows()[-1]
        action = next(a for a in run["actions"] if a["kind"] in ("edit", "image"))
        status, original = self.s.http("/api/originals/" + action["id"], owner=True)
        assert status == 200 and sha(original) == action["original"] == entry["image_sha256"]
        assert self.s.http("/api/originals/" + action["id"])[0] == 403
        status, data = self.s.http("/api/runs/" + run["id"] + "/image", owner=True)
        assert status == 200 and sha(data) == run["sha256"]
        with Image.open(BytesIO(original)) as raw, Image.open(BytesIO(data)) as delivered:
            assert raw.size == delivered.size and delivered.mode == "RGB"
            assert raw.convert("RGB").tobytes() == delivered.tobytes()
        self.s.export(title + ".png", data)

    def prepare(self):
        self.s.change("connection", "writer", base=self.writer.base, key=self.writer.key, timeout=25)
        self.s.change("connection", "painter", base=self.painter.base, key=self.painter.key, timeout=25)
        self.s.model(kind="text", ref="writerModel", profile="draft", model="draft-model",
                     connection="writer", prefix="给出镜头。")
        self.s.model(kind="image", ref="imageModel", profile="square", model="image-model",
                     connection="painter", size="1024x1024", quality="low")
        self.s.change("preset", "portrait", model="imageModel", size="1024x1536", quality="high")
        self.s.model(kind="edit", ref="editModel", profile="references", model="edit-model",
                     connection="painter", size="1536x1024", quality="medium")
        self.s.model(kind="edit", ref="otherEdit", profile="different", model="another-model",
                     connection="writer", size="1024x1024")
        assert self.counts() == (0, 0)
        self.evidence("isolated configuration", writer=self.writer.base, writer_pid=self.writer.pid,
                      painter=self.painter.base, painter_pid=self.painter.pid)

    def rewrite(self):
        doc = self.create("rewriteProof", "rewrite", paint=dict(preset="square"),
                          rewrite=dict(preset="draft", pattern="标题如下\n{text}", instruction=self.instruction,
                                       contextKeys="place", field="prompt"))
        self.writer.set("text_json")
        for field in ("prompt", "camera", "notes"):
            doc = self.update(doc, rewrite=dict(field=field))
            before = self.counts()
            plan = self.s.api("estimate", self.request(doc))
            text, image = plan["actions"]
            assert text["kind"] == "text" and text["connection"] == "writer"
            assert image["kind"] == "image" and image["connection"] == "painter" and image["pending"]
            assert plan["count"] == 2 and plan["images"] == 1 and before == self.counts()
            run = self.s.wait(self.s.api("preview", dict(**self.request(doc), approval=plan["approval"],
                                                        acceptCost="count")))
            src, dest = self.writer.rows()[-1], self.painter.rows()[-1]
            assert self.counts() == (before[0] + 1, before[1] + 1)
            assert src["messages"][0] == {"role": "system", "content": self.instruction}
            assert text["prompt"] == src["prompt"] == (
                '给出镜头。\n标题如下\n' + self.body["request"] + '\n{"place":"ridge"}')
            selected = json.loads(src["text"])[field]
            assert src["marker"] in selected and selected == dest["prompt"]
            first, second = run["actions"]
            assert first["output"]["field"] == field and first["output"]["text"] == selected
            assert second["request"]["prompt"] == selected and second["original"] == dest["image_sha256"]
            assert first["receipt"]["requestId"] == src["request_id"]
            assert second["receipt"]["requestId"] == dest["request_id"]
            self.picture(run, field)
            self.evidence("selected " + field, run=run["id"], rev=doc["rev"], node_job=run["job"],
                          text_input=src["prompt"], system=src["messages"][0]["content"],
                          marker=src["marker"], selected=selected, image_prompt=dest["prompt"],
                          original=second["original"], delivery=run["sha256"])
            if field == "camera":
                self.publish_rewrite(run)
        doc = self.update(doc, rewrite=dict(field="prompt"))
        self.reject("previous field cannot approve", "plan",
                    dict(flow=doc["id"], rev=doc["rev"], probeRun=run["id"]), "probe")
        for mode in ("text_empty", "text_long", "text_invalid", "text_missing", "text_type", "text_extra",
                     "text_blank_field", "401", "drop"):
            self.writer.set(mode)
            before = self.counts()
            result = self.s.preview(self.request(doc), expected=None)
            first, second = result["actions"]
            assert result["state"] in ("failed", "unknown") and second["state"] == "released"
            assert self.counts() == (before[0] + 1, before[1]) and "sha256" not in result
            self.evidence("invalid text " + mode, run=result["id"], state=result["state"], code=result.get("code"),
                          text_action=first["state"], image_action=second["state"], image_receipts=0)
        doc = self.update(doc, rewrite=dict(field="text"))
        self.writer.set("text_inject")
        result = self.s.preview(self.request(doc))
        assert self.painter.rows()[-1]["prompt"] == self.writer.rows()[-1]["text"]
        assert self.writer.counts()["downloads"] == self.painter.counts()["downloads"] == 0
        self.evidence("model text is inert", run=result["id"])
        before = self.counts()
        bypass = self.s.api("edit", dict(graph=doc["graph"], op=dict(op="replace", type="bypass", ids=["rewrite"])))
        doc = self.update(doc, graph=bypass["graph"])
        direct = self.s.preview(self.request(doc))
        assert self.counts() == (before[0], before[1] + 1)
        assert self.painter.rows()[-1]["prompt"] == self.body["request"]
        self.evidence("bypass text", run=direct["id"], text_receipts=0)

    def publish_rewrite(self, run):
        before = self.counts()
        route = self.s.publish(run, cap=2, parallel=1)
        assert self.counts() == before
        key = "mixed-" + secrets.token_hex(10)
        body = json.dumps(dict(request="现场提交的星图 " + secrets.token_hex(4),
                               context=dict(place="coast", event_id="hidden-event"))).encode()
        args = ("Render.cmd", "--body-stdin", "--key", key)
        public = self.s.cmd(*args, input=body)
        assert public["http"] == 202 and public["release"] == route["active"]
        checked = self.s.wait(public)
        src, dest = self.writer.rows()[-1], self.painter.rows()[-1]
        assert src["marker"] in dest["prompt"] == json.loads(src["text"])["camera"]
        assert "hidden-event" not in src["prompt"] + dest["prompt"]
        assert all(a["state"] == "confirmed" for a in checked["actions"]) and len(checked["actions"]) == 2
        self.picture(checked, "published-camera")
        old = self.s.cmd(*args, input=body)
        assert old["http"] == 200 and old["id"] == public["id"] and old["sha256"] == public["sha256"]
        http, _ = self.s.send("new-" + secrets.token_hex(8), "缺少两个动作的额度")
        assert http == 429 and self.counts() == (before[0] + 1, before[1] + 1)
        self.evidence("published dynamic pair", release=route["active"], run=public["id"], original=dest["image_sha256"],
                      marker=src["marker"], delivery=public["sha256"], selected=dest["prompt"],
                      old_key=old["http"], another_key=http, spend=2)

    def freeze(self):
        doc = self.create("fixedProof", "rewrite", rewrite=dict(preset="draft", field="prompt"),
                          paint=dict(preset="square"))
        self.writer.set("text_json")
        before = self.counts()
        partial = self.request(doc, stopAt="rewrite")
        impact = self.s.api("estimate", partial)
        assert impact["count"] == 1 and impact["images"] == 0 and impact["skipped"] == ["paint"]
        self.reject("partial grant is not full", "preview",
                    dict(**self.request(doc), approval=impact["approval"], acceptCost="count"), "approval")
        step = self.s.api("preview", dict(**partial, approval=impact["approval"], acceptCost="count"))
        partial_run = self.s.wait(step, "partial")
        source, = partial_run["actions"]
        assert source["state"] == "confirmed" and source["kind"] == "text"
        assert self.counts() == (before[0] + 1, before[1])
        self.evidence("partial accepted", run=step["id"], source=source["id"], image_receipts=0)
        self.reject("partial cannot publish", "plan",
                    dict(flow=doc["id"], rev=doc["rev"], probeRun=step["id"]), "probe")
        self.s.stop()
        self.s.start()
        history = self.s.api("runs/" + step["id"])
        assert history["state"] == "partial" and history["actions"][0]["output"] == source["output"]
        output = source["output"]
        op = dict(op="replace", type="FixedText", ids=["rewrite"], id="pinned",
                  data=dict(source=source["id"], sourceHash=output["hash"]))
        pinned = self.s.api("edit", dict(graph=doc["graph"], op=op))
        doc = self.update(doc, graph=pinned["graph"])
        versions = []
        for preset in ("square", "portrait"):
            doc = self.update(doc, paint=dict(preset=preset))
            current = self.s.api("estimate", self.request(doc))
            assert current["count"] == current["images"] == 1
            assert current["actions"][0]["prompt"] == output["text"]
            result = self.s.preview(self.request(doc))
            assert self.painter.rows()[-1]["prompt"] == output["text"]
            self.picture(result, "fixed-" + preset)
            pin = next(item for item in result["trace"] if item["id"] == "pinned")
            assert pin["detail"]["source"] == source["id"] and pin["detail"]["hash"] == output["hash"]
            versions.append(dict(run=result["id"], rev=doc["rev"], preset=preset, image=result["sha256"],
                                 size=self.painter.rows()[-1]["size"]))
        assert self.counts() == (before[0] + 1, before[1] + 2)
        assert [v["size"] for v in versions] == ["1024x1024", "1024x1536"]
        self.evidence("one text, two image presets", partial=step["id"], source=source["id"],
                      output_hash=output["hash"], selected=output["text"], results=versions,
                      delta=dict(text=1, image=2))
        self.reject("changed input", "estimate", self.request(doc, request="另一个标题"), "fixed_input")
        self.reject("changed context", "estimate", self.request(doc, context={}), "fixed_input")
        wrong = self.update(doc, pinned=dict(sourceHash="0" * 64))
        self.reject("unmatched stored digest", "estimate", self.request(wrong), "fixed_input")
        return doc

    def import_asset(self, key, previous, purpose, color, *, same_label=None):
        label = key + str(previous + 1)
        raw = sample(same_label or label, color)
        incoming = dict(id=key, version=previous, label=label, purpose=purpose,
                        data=base64.b64encode(raw).decode("ascii"))
        row = self.s.api("material/import", incoming)
        assert row["version"] == previous + 1 and row["image"]["original"] == sha(raw)
        path = f"/api/materials/{key}/{row['version']}"
        status, approved = self.s.http(path, owner=True)
        assert status == 200 and sha(approved) == row["image"]["sha256"] != sha(raw)
        assert self.s.http(path)[0] == 403 and b"raw-only-" not in approved
        with Image.open(BytesIO(approved)) as png:
            assert png.mode == "RGB" and png.size == (256, 176)
        self.s.export(label + "-original.png", raw)
        self.s.export(label + "-normalized.png", approved)
        self.evidence("asset " + label, role=purpose, normalized=sha(approved), original=sha(raw))
        if previous == 1:
            self.reject("stale asset revision", "material/import", incoming, "conflict")
        return sha(approved)

    def permit(self, key, version, *, connection="painter", enabled=True, rev=0):
        return self.s.api("provider/change", dict(kind="permission", rev=rev, connection=connection,
                                                material=key, version=version, enabled=enabled, connectionRev=1))

    def combined_corruption(self, doc, raw, refs):
        """An approved writer must not run when a later edit has lost its source."""
        incoming = next(e for e in doc["graph"]["edges"] if e["target"] == "refs")
        op = dict(op="insert", type="LLM", wire=incoming["id"], id="rewrite",
                  data=dict(preset="draft", field="prompt", instruction=self.instruction))
        updated = self.s.api("edit", dict(graph=doc["graph"], op=op))
        doc = self.update(doc, graph=updated["graph"])
        self.writer.set("text_json")
        before = self.counts()
        trial = self.s.preview(self.request(doc))
        assert self.counts() == (before[0] + 1, before[1] + 1)
        assert [a["kind"] for a in trial["actions"]] == ["text", "edit"]
        src, dest = self.writer.rows()[-1], self.painter.rows()[-1]
        assert src["marker"] in dest["prompt"] == json.loads(src["text"])["prompt"]
        assert dest["refs"] == refs
        self.picture(trial, "combined")
        published = self.s.publish(trial, cap=2, parallel=1)
        self.evidence("combined live trial", run=trial["id"], marker=src["marker"], refs=refs,
                      release=published["active"], delivery=trial["sha256"])
        original = raw.read_bytes()
        assert raw.resolve().is_relative_to(self.s.temp) and sha(original) == raw.stem
        key = "damaged-" + secrets.token_hex(8)
        prompt = "本单需要完整的原件"
        baseline = self.counts()
        try:
            raw.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
            status, accepted = self.s.send(key, prompt)
            assert status == 202 and accepted["release"] == published["active"]
            stopped = self.s.wait(accepted, "failed")
            assert stopped["code"] == "file_mismatch" and not stopped["ready"]
            assert [a["state"] for a in stopped["actions"]] == ["released", "released"]
            assert all(not a["request"] for a in stopped["actions"])
            assert baseline == self.counts()
        finally:
            raw.write_bytes(original)
        same, old = self.s.send(key, prompt)
        assert same == 200 and old["id"] == stopped["id"] and old["state"] == "failed"
        grant = next(g for g in self.s.api("providers")["grants"] if g["target"] == published["active"])
        assert grant["remaining"] == grant["released"] == 2 and grant["reserved"] == 0
        assert baseline == self.counts()
        self.evidence("published corrupt original blocks first text", run=stopped["id"], http=status,
                      blocked=stopped["code"], old_http=same, remaining=grant["remaining"],
                      delta=dict(text=0, image=0), states=[a["state"] for a in stopped["actions"]])

    def assets(self):
        before = self.counts()
        q1 = self.import_asset("q", 0, "actor", "#3a8277")
        q2 = self.import_asset("q", 1, "actor", "#b55a6f")
        library = self.import_asset("lib", 0, "wide", "#556fa1")
        other = self.import_asset("other", 0, "actor", "#4c8a9d")
        assert len(set((q1, q2, library, other))) == 4
        forward = "q@2:actor,lib@1:wide"
        doc = self.create("referencesProof", "reference", refs=dict(selection=forward),
                          paint=dict(preset="references"))
        self.reject("no grant", "estimate", self.request(doc), "material_denied")
        self.permit("q", 1)
        self.permit("lib", 1)
        self.reject("v1 does not approve v2", "estimate", self.request(doc), "material_denied")
        self.permit("q", 2, connection="writer")
        self.reject("other connection", "estimate", self.request(doc), "material_denied")
        grant = self.permit("q", 2)
        old_token = self.s.approved(self.request(doc))
        revoked = self.permit("q", 2, rev=grant["rev"], enabled=False)
        self.reject("revoked before submission", "preview", old_token, "material_denied")
        active = self.permit("q", 2, rev=revoked["rev"])
        self.reject("regrant cannot revive old approval", "preview", old_token, "approval")
        for title, selection, preset, code in (
            ("missing close", "q@2:actor,shelf@1:close", "references", "material_missing"),
            ("wide cannot replace close", "q@2:actor,lib@1:close", "references", "material_role"),
            ("no text-only fallback", forward, "square", "capability"),
            ("target lacks location grant", forward, "different", "material_denied"),
        ):
            doc = self.update(doc, refs=dict(selection=selection), paint=dict(preset=preset))
            self.reject(title, "estimate", self.request(doc), code)
        assert self.counts() == before
        doc = self.update(doc, refs=dict(selection=forward), paint=dict(preset="references"))
        estimate = self.s.api("estimate", self.request(doc))
        spec = estimate["actions"][0]
        assert spec["connection"] == "painter" and spec["target"] == self.painter.base + "/images/edits"
        assert [(r["id"], r["version"], r["purpose"], r["image"]["sha256"]) for r in spec["refs"]] == [
            ("q", 2, "actor", q2), ("lib", 1, "wide", library)]
        first = self.s.preview(self.request(doc))
        assert self.painter.rows()[-1]["refs"] == [q2, library]
        assert first["actions"][0]["request"]["refs"] == [q2, library]
        self.picture(first, "refs-forward")
        release = self.s.publish(first, cap=3)
        assert self.counts() == (before[0], before[1] + 1)
        self.evidence("published two ordered refs", run=first["id"], release=release["active"], refs=[q2, library])
        q3 = self.import_asset("q", 2, "actor", "#a58240")
        status, reply = self.s.send("asset-" + secrets.token_hex(6), "仍然使用第二版角色")
        assert status == 202 and reply["release"] == release["active"]
        completed = self.s.wait(reply)
        assert self.painter.rows()[-1]["refs"] == [q2, library]
        self.picture(completed, "refs-published")
        self.evidence("v3 import leaves published v2 intact", run=completed["id"], refs=[q2, library])
        doc = self.update(doc, refs=dict(selection="lib@1:wide,q@2:actor"))
        self.reject("reversed graph cannot reuse old trial", "plan",
                    dict(flow=doc["id"], rev=doc["rev"], probeRun=first["id"]), "probe")
        second = self.s.preview(self.request(doc))
        assert self.painter.rows()[-1]["refs"] == [library, q2]
        self.picture(second, "refs-reversed")
        self.evidence("ordered refs reversed", run=second["id"], refs=[library, q2])
        identical = self.import_asset("q", 3, "actor", "#b55a6f", same_label="q2")
        assert identical == q2
        doc = self.update(doc, refs=dict(selection="lib@1:wide,q@4:actor"))
        self.reject("identical bytes do not inherit version grant", "estimate", self.request(doc), "material_denied")
        doc = self.update(doc, refs=dict(selection="lib@1:wide,q@2:actor"))
        # Reversible fault injection, only on the synthetic fixture's own object.
        png = self.s.home / "objects" / q2[:2] / (q2 + ".png")
        assert png.resolve().is_relative_to(self.s.temp)
        data = png.read_bytes()
        assert sha(data) == q2
        try:
            png.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
            self.reject("same-length material change", "estimate", self.request(doc), "file_mismatch")
        finally:
            png.write_bytes(data)
        source = sha((self.s.out / "q2-original.png").read_bytes())
        raw = self.s.home / "originals" / source[:2] / (source + ".bin")
        hold = raw.with_suffix(".held")
        assert raw.resolve().is_relative_to(self.s.temp) and hold.resolve().is_relative_to(self.s.temp)
        assert sha(raw.read_bytes()) == source and not hold.exists()
        raw.rename(hold)
        try:
            self.reject("missing raw asset", "estimate", self.request(doc), "file_missing")
        finally:
            hold.rename(raw)
        self.combined_corruption(doc, raw, [library, q2])
        self.permit("q", 2, rev=active["rev"], enabled=False)
        rejected, refusal = self.s.send("asset-" + secrets.token_hex(6), "撤销后的新请求")
        assert rejected == 409 and "q2" not in str(refusal.get("error", ""))
        status, claimed = self.s.http("/v1/renders/" + reply["id"] + "/image")
        assert status == 200 and sha(claimed) == completed["sha256"]
        assert self.counts() == (before[0] + 1, before[1] + 4)
        refs = [r["refs"] for r in self.painter.rows() if r["action"] == "edits"]
        assert refs == [[q2, library], [q2, library], [library, q2], [library, q2]]
        assert all(h not in pair for h in (q1, q3, other) for pair in refs)
        self.evidence("revocation blocks new use and keeps prior image", http=rejected,
                      excluded=[q1, q3, other], previous=sha(claimed))


def run(args):
    with Lab(args.temp / "writer", args.out / "writer", args.port + 1) as writer, \
         Lab(args.temp / "painter", args.out / "painter", args.port + 2) as painter:
        assert writer.pid != painter.pid and writer.key != painter.key
        bundle = args.temp / "test-ca-bundle.pem"
        bundle.write_bytes(writer.ca.read_bytes() + painter.ca.read_bytes())

        def isolated(settings):
            app = TestStudio(settings, painter)
            app.keys.append(writer.key)
            app.env.update(ATELIER_TEST_CA=str(bundle))
            return app

        app = isolated(args)
        audit = Audit(app, writer)
        try:
            app.start()
            audit.prepare()
            audit.rewrite()
            doc = audit.freeze()
            audit.assets()
        finally:
            app.stop()
            app.scan()
        # Export only the graph, never the underlying historical record.
        blank = argparse.Namespace(temp=args.temp / "fresh", out=args.out / "fresh", port=args.port)
        blank.temp.mkdir()
        blank.out.mkdir()
        clean = isolated(blank)
        before = audit.counts()
        try:
            clean.start()
            clean.change("connection", "painter", base=painter.base, key=painter.key, timeout=25)
            clean.model(kind="image", ref="imageModel", profile="portrait", model="image-model",
                        connection="painter", size="1024x1536", quality="high")
            imported = clean.api("new", dict(name="没有历史的工作区", graph=doc["graph"]))
            issue = clean.deny("estimate", audit.request(imported), "action_missing", "fixed_input")
            assert before == audit.counts()
            audit.evidence("real missing fixed source after import", blocked=issue["code"], node=issue.get("node"))
        finally:
            clean.stop()
            clean.scan()
        assert all(r["auth"] and r["action"] == "chat" for r in writer.rows())
        assert all(r["auth"] and r["action"] in ("generations", "edits") for r in painter.rows())
        assert not any(audit.body["context"]["event_id"] in r["prompt"] for r in writer.rows() + painter.rows())
        app.write("result.json", dict(ok=True, text=writer.counts(), image=painter.counts(),
                                       files={p.name: sha(p.read_bytes()) for p in sorted((V / "atelier2").glob("*.py"))}))
        app.scan()


if __name__ == "__main__":
    run(options())
