"""Portable examples, CLI guide, and receipt version. Loopback only, no real account."""
from __future__ import annotations

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gemini_fixture import HEX, MODEL, V, options, rig, sha  # noqa: E402
from model_fixture import encode  # noqa: E402
from probe_compose import run  # noqa: E402

WRITER = "gemini-3.6-flash"


def track(s):
    s.start()
    s.connect("googleDesk")
    profiles = run(s, "model", "profiles")
    assert any(p["modelId"] == WRITER and p["capability"] == "text" for p in profiles["profiles"])
    run(s, "model", "add", "banana", "--connection", "googleDesk", "--connection-rev", "1",
        "--model-id", MODEL, "--capability", "image", "--builtin")
    run(s, "preset", "add", "boat", "--model", "banana", "--aspect-ratio", "3:4", "--image-size", "1K")
    run(s, "model", "add", "writerG", "--connection", "googleDesk", "--model-id", WRITER,
        "--capability", "text", "--builtin")
    run(s, "preset", "add", "composeG", "--model", "writerG")
    s.record("CLI built-ins for the guide", model=MODEL, writer=WRITER)
    for name, count in (("model", 1), ("layout", 2), ("custom", 2)):
        flow = "file_" + name
        run(s, "flow", "new", "从外部载入 · " + name, "--id", flow, "--template", "blank")
        p = V / "examples" / ("nano-" + name + ".json")
        raw = p.read_bytes()
        document = json.loads(raw)
        assert all(not any(n["data"].get(k) for k in ("preset", "skill", "contextKeys"))
                   for n in document["graph"]["nodes"])
        inspection = run(s, "flow", "inspect", flow, "--file", p)
        assert inspection["file_sha256"] == sha(raw)
        run(s, "flow", "save", flow, "--file", p, "--expect", 1, "--sha256", sha(raw))
        request = "水面与日出 " + HEX()
        if name == "custom":
            request = encode(dict(prompt=request, aspect_ratio="3:4", viewpoint="水面", indoor=False))
        s.deny("estimate", dict(flow=flow, rev=2, request=request), "no_binding")
        run(s, "node", "set", flow, "paint", "preset=boat", "--expect", 2)
        if count > 1:
            run(s, "node", "set", flow, "rewrite", "preset=composeG", "--expect", 3)
        data = dict(flow=flow, rev=2 + count, request=request)
        before = s.n
        est = s.api("estimate", data)
        assert est["count"] == count and est["images"] == 1 and s.n == before
        s.lab.set({"model": "ok", "layout": "ratio_landscape", "custom": "text_raw"}[name])
        result = s.preview(data)
        assert s.n - before == count
        action = s.claim(result, name)
        assert action["original"] == s.lab.rows()[-1]["image_sha256"]
        if name == "custom":
            assert action["request"]["aspect_ratio"] == "3:4"
            actual = s.lab.rows()[-1]["prompt"]
            assert "观察位置 水面" in actual and "室内 false" in actual and "楼层" not in actual
        if name == "layout":
            assert action["request"]["aspect_ratio"] == "16:9"
        versions = [item["receipt"]["modelVersion"] for item in result["actions"]]
        assert versions == ([WRITER, MODEL] if count == 2 else [MODEL])
        s.record("unbound example imported and run with explicit models", file=p.name, source=sha(raw),
                 run=result["id"], versions=versions, delivered=result["sha256"], original=action["original"],
                 calls=count)
    assert s.n == 5
    s.stop()
    s.start()
    assert s.n == 5 and sha(s.http("/api/runs/" + result["id"] + "/image", owner=True)[1]) == result["sha256"]
    s.record("example reopened and reclaimed without new calls", run=result["id"])


def guide(s):
    run(s, "flow", "new", "上游选择画幅", "--id", "layoutDemo", "--template", "layout")
    run(s, "node", "set", "layoutDemo", "rewrite", "preset=composeG", "--expect", 1)
    run(s, "node", "set", "layoutDemo", "paint", "preset=boat", "--expect", 2)
    line = "一只纸舟"
    args = ("run", "estimate", "layoutDemo", line)
    assert run(s, *args, "--expect", 3)["count"] == 2
    assert run(s, *args, "--expect", 3, "--stop-at", "rewrite")["count"] == 1
    run(s, "node", "schema", "layoutDemo", "rewrite", "--expect", 3, "--field", "ratio=aspect_ratio:enum:3:4,16:9",
        "--field", "view=viewpoint:string", "--field", "inside=indoor:bool", "--field", "level=floor:number?")
    ports = run(s, "node", "list", "layoutDemo")["ports"]["rewrite"]
    assert [row["key"] for row in ports["outputs"]] == ["text", "f_ratio", "f_view", "f_inside", "f_level"]
    run(s, "skill", "add", "dawn", "--name", "清晨", "--content", "画面色彩清淡，把视线引向纸舟。")
    run(s, "model", "set", "writerG", "--expect", 1, "--skills", "dawn")
    run(s, "node", "set", "layoutDemo", "rewrite", "skill=dawn", "--expect", 4)
    assert "纸舟" in run(s, *args, "--expect", 5)["actions"][0]["system"]
    run(s, "skill", "set", "dawn", "--expect", 1, "--content", "薄雾，斜射的晨光。")
    assert len(run(s, "skill", "history", "dawn")["versions"]) == 2
    run(s, "skill", "copy", "dawn", "--from-rev", 2, "--id", "mist")
    run(s, "skill", "rollback", "dawn", "--from-rev", 1, "--expect", 2)
    run(s, "node", "set", "layoutDemo", "rewrite", "skill=", "--expect", 5)
    run(s, "skill", "set", "dawn", "--expect", 3, "--disable")
    run(s, "model", "set", "writerG", "--expect", 2, "--skills", "-")
    assert "纸舟" not in run(s, *args, "--expect", 6)["actions"][0]["system"] and s.n == 5
    s.record("CLI.md schema, stable ratio handle and Skill guide", ports=ports, calls=0)


if __name__ == "__main__":
    with rig(options()) as studio:
        track(studio)
        guide(studio)
