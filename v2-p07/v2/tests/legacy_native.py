"""A disconnected image request retains its upstream Gemini result and spend."""
from __future__ import annotations

# P07 keeps this historical source for comparison only.
if __name__ == "__main__":
    raise SystemExit("此历史测试依赖旧程序和运行库。P07 已停用此入口，请按 TESTING.md 在新测试目录复核。")


import json
from pathlib import Path
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gemini_fixture import GeminiStudio, Lab, options  # noqa: E402


class Interrupted:
    def __init__(self, studio, writer):
        self.s, self.writer, self.painter = studio, writer, studio.lab

    def counts(self):
        return [p.counts()["received"] for p in (self.writer, self.painter)]

    def grant(self):
        return next(g for g in self.s.api("providers")["grants"] if g["scope"] == "api" and g["target"] == "V2")

    def retained(self, order):
        run = self.s.api("runs/" + order["id"])
        assert run["state"] == "unknown" and not run.get("sha256")
        a, b = run["actions"]
        assert a["state"] == "confirmed" and b["state"] == "unknown"
        assert a["kind"] == "text" and b["kind"] == "image" and b["fault"]["code"] == "provider_interrupted"
        output = a["output"]
        src, dest = self.writer.rows()[-1], self.painter.rows()[-1]
        assert output["text"] == json.loads(src["text"])["prompt"] == dest["prompt"] == b["request"]["prompt"]
        assert a["receipt"]["requestId"] == "gem_" + src["marker"]
        assert src["marker"] in output["text"] and not b["original"] and not b["image"]
        assert self.s.http("/api/originals/" + b["id"], owner=True)[0] == 404
        assert self.s.http("/v1/renders/" + order["id"] + "/image")[0] == 409
        return a["id"], output

    def exercise(self):
        s = self.s
        s.start()
        s.connect(name="writer", base=self.writer.base, key=self.writer.key)
        s.connect(name="painter")
        s.model(kind="text", ref="writerModel", profile="pen", connection="writer")
        s.model(kind="image", ref="painterModel", profile="colors", connection="painter",
                aspect_ratio="1:1", image_size="1K")
        d = s.create("disconnected", template="rewrite", rewrite=dict(preset="pen", field="prompt"),
                     paint=dict(preset="colors"))
        self.writer.set("text_json")
        prompt = "请画一枚红色回形针，右侧有蓝色的短影。"
        preview = s.preview(dict(flow=d["id"], rev=d["rev"], request=prompt))
        assert self.counts() == [1, 1] and s.publish(preview, cap=4, parallel=1)["active"] == "V2"
        assert self.grant()["remaining"] == 4 and self.counts() == [1, 1]
        s.record("approved", writerCalls=1, painterCalls=1, remaining=4)
        self.painter.set("drop")
        key = secrets.token_hex(14)
        status, order = s.send(key, prompt)
        assert status == 202
        s.wait(order, expected="unknown")
        text, result = self.retained(order)
        grant = self.grant()
        assert grant["remaining"] == 2 and grant["unknown"] == grant["confirmed"] == 1
        assert self.counts() == [2, 2]
        s.record("interruption", upstream=text, outputHash=result["hash"], run=order["id"], unknown=1, remaining=2)
        s.stop()
        s.start()
        assert self.retained(order) == (text, result)
        assert s.send(key, prompt)[0] == 200 and s.send(key, prompt + "！")[0] == 409
        assert self.counts() == [2, 2]
        # A new author decision can reuse the already confirmed text. The failed
        # image order remains unknown, with no transition to a delivered state.
        op = dict(op="replace", type="FixedText", ids=["rewrite"], id="frozen",
                  data=dict(source=text, sourceHash=result["hash"]))
        fixed = s.api("edit", dict(graph=d["graph"], op=op))
        doc = s.api("save", dict(flow=d["id"], rev=d["rev"], name=d["name"], graph=fixed["graph"]))
        inputs = dict(flow=doc["id"], rev=doc["rev"], request=prompt)
        impact = s.api("estimate", inputs)
        assert impact["count"] == impact["images"] == 1 and impact["actions"][0]["prompt"] == result["text"]
        assert self.counts() == [2, 2]
        self.painter.set("ok")
        fresh_order = s.preview(inputs)
        assert self.counts() == [2, 3] and self.painter.rows()[-1]["prompt"] == result["text"]
        assert fresh_order["id"] != order["id"] and fresh_order["state"] == "delivered"
        s.claim(fresh_order, "new-approval")
        assert s.api("runs/" + order["id"])["state"] == "unknown" and self.grant()["remaining"] == 2
        s.record("new image confirmation, previous text fixed", previousOrder=order["id"],
                 run=fresh_order["id"], writer=2, painter=3, previousUnknown=1)
        s.change("connection", "painter", rev=1, enabled=False)
        s.stop()
        closed = s.cmd("Backup-Atelier.cmd")
        assert not (Path(closed["path"]) / "atelier-v2/provider-vault").exists()
        s.start()
        blocked = self.grant()
        assert blocked["status"] == "blocked" and blocked["remaining"] == 0 and blocked["unknown"] == 1
        same, reply = s.send(key, prompt)
        assert same == 200 and reply["id"] == order["id"] and reply["state"] == "unknown"
        assert s.send(secrets.token_hex(12), prompt)[0] == 409
        assert self.counts() == [2, 3]
        s.record("disabled after restart", oldKey=200, otherKey=409, remaining=0, unknown=1, counts=self.counts())
        s.write("summary.json", dict(ok=True, writer=2, painter=3, automaticResend=0, previousUnknown=1,
                                      previousRun=order["id"], upstream=text, freshImage=fresh_order["id"],
                                      newImageCalls=1, newTextCalls=0, grant="blocked", remaining=0))


def main():
    args = options()
    assert args.port == 19100 and args.temp.parent.parent.name == "legacy"
    with Lab(args.temp / "writer", args.out / "writer", port=19101) as writer, \
            Lab(args.temp / "painter", args.out / "painter", port=19102) as painter:
        ca = args.temp / "bundle.pem"
        ca.write_bytes(writer.ca.read_bytes() + painter.ca.read_bytes())
        s = GeminiStudio(args, painter)
        s.keys.append(writer.key)
        s.env["ATELIER_TEST_CA"] = str(ca)
        try:
            Interrupted(s, writer).exercise()
        finally:
            s.stop()
            s.scan()
    print("PASS interrupted image / preserved upstream / explicit new approval")


if __name__ == "__main__":
    main()
