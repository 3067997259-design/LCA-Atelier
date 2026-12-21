"""Blank Chinese CLI image, receipts and protocol swap. Loopback only."""
from __future__ import annotations
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gemini_fixture import HEX, MODEL, OLD_MODEL, PROTOCOL, options, rig, sha  # noqa: E402


def first(s):
    s.start()
    seen = []

    def run(*args, expect=None, stdin=None):
        data = s.cmd("atelier.cmd", *map(str, args), check=expect is None, input=stdin)
        seen.append(dict(args=["<approval>" if i and args[i-1]=="--approval" else str(k).replace(str(s.temp), "TEMP") for i,k in enumerate(args)], expect=expect, received=s.n))
        s.write("commands.json", seen)
        if expect is not None:
            assert data["code"] in expect, (data.get("code"), expect)
        return data

    profiles = run("model", "profiles")
    assert {MODEL, OLD_MODEL} <= {k["modelId"] for k in profiles["profiles"]}
    c = run("connection", "add", "here", "--protocol", "google", "--base", s.lab.base, "--key-stdin",
            stdin=(s.lab.key+"\n").encode())
    assert c["configured"] and c["protocol"] == PROTOCOL
    d = run("connection", "directory", "here", "--expect", 1, "--pages", 2)
    assert not d["sent"] and d["pages"] == 2 and d["target"] == s.lab.base+"/models"
    m = run("model", "add", "paint", "--connection", "here", "--model-id", "models/"+MODEL,
            "--capability", "image", "--manual", "--aspect-ratios", "default,1:1,3:4,16:9",
            "--image-sizes", "default,1K,2K")
    assert m["modelId"] == MODEL and m["declared"] == "manual"
    assert run("model", "add", "small", "--connection", "here", "--model-id", OLD_MODEL,
               "--capability", "image", "--builtin")["image_sizes"] == [""]
    run("preset", "add", "bad", "--model", "small", "--image-size", "1K", expect=["capability"])
    run("preset", "add", "book", "--model", "paint", "--aspect-ratio", "1:1", "--image-size", "1K")
    run("preset", "set", "book", "--expect", 1, "--aspect-ratio", "16:9")
    run("preset", "set", "book", "--expect", 1, "--aspect-ratio", "1:1", expect=["conflict"])
    assert run("preset", "list")["presets"][0]["aspect_ratio"] == "16:9"
    run("flow", "new", "演练 · 零起点", "--id", "paper", "--template", "blank")
    run("node", "add", "paper", "Request", "--id", "start", "--expect", 1)
    run("node", "add", "paper", "Generate", "--id", "paint", "--param", "preset=book",
        "--param", "aspect_ratio=3:4", "--expect", 2)
    run("node", "add", "paper", "Output", "--id", "out", "--expect", 3)
    run("edge", "connect", "paper", "start.text", "paint.text", "--id", "a", "--expect", 4)
    run("edge", "connect", "paper", "paint.image", "out.image", "--id", "b", "--expect", 5)
    text = '蓝色纸舟漂在浅水中，橙色的清晨。\n一张写有 "纸舟-' + HEX() + '" 的小纸条。'
    path = s.temp / "样例.txt"
    path.write_text(text, encoding="utf8", newline="\n")
    body = ["paper", "--request-file", path, "--expect", 6]
    initial = run("run", "estimate", *body)
    assert initial["count"] == initial["images"] == 1 and initial["variableOutput"]
    item = initial["actions"][0]
    assert (item["aspect_ratio"], item["image_size"], item["prompt"]) == ("3:4", "1K", text)
    assert item["parameterSources"]["aspect_ratio"] == "node" and item["parameterSources"]["image_size"] == "preset"
    s.write("estimate.json", {k: v for k, v in initial.items() if k != "approval"})
    s.record("blank CLI graph / directory preview / preset CAS / manual and builtin", model=m["modelId"])
    run("run", "preview", *body, "--approval", initial["approval"], "--accept-cost", "count", expect=["output_unknown"])
    approved = run("run", "estimate", *body)
    assert s.n == 0
    confirm = [*body, "--approval", approved["approval"], "--accept-cost", "count", "--accept-output", "variable"]
    trial = run("run", "preview", *confirm, "--wait", 60)
    run("run", "preview", *confirm, expect=["approval_used"])
    assert trial["state"] == "delivered" and s.n == 1
    pic = s.claim(s.wait(trial), "first")
    row, = s.lab.rows()
    assert row["auth"] and row["prompt"] == text and row["image_sha256"] == pic["original"]
    assert row["aspect_ratio"] == "3:4" and row["image_size"] == "1K"
    assert row["target"] + row["path"].removeprefix("/lab/v1beta") == item["target"]
    original = run("action", "original", pic["id"], "--out", s.temp / "supplier")
    assert sha(Path(original["path"]).read_bytes()) == pic["original"] and s.n == 1
    s.record("one approval, one signed image; duplicate denied; both copies recovered",
             run=trial["id"], png=trial["sha256"], provider=pic["original"])
    s.stop()
    s.start()
    assert run("run", "show", trial["id"])["sha256"] == trial["sha256"]
    plan = run("flow", "plan", "paper", "--expect", 6, "--probe-run", trial["id"])
    publish = ["release", "publish", "paper", "--expect", 6, "--probe-run", trial["id"],
               "--approval", plan["approval"], "--epoch", plan["epoch"], "--accept-cost", "count",
               "--cap", 1, "--parallel", 1, "--hours", 1]
    run(*publish, expect=["output_unknown"])
    assert run(*publish, "--accept-output", "variable")["active"] == "V2" and s.n == 1
    run("release", "rollback", "V1", "--epoch", s.api("state")["epoch"])
    s.record("two explicit risks needed again at publication; rollback without new generation")
    run("node", "set", "paper", "paint", "aspect_ratio=omit", "image_size=omit", "--expect", 6)
    next_est = run("run", "estimate", "paper", "不发画幅和分辨率", "--expect", 7)
    assert not next_est["actions"][0]["image_size"] and not next_est["actions"][0]["aspect_ratio"]
    run("model", "set", "paint", "--expect", 1, "--builtin", "--model-id", OLD_MODEL)
    run("run", "estimate", "paper", "未修正的预设", "--expect", 7, expect=["capability"])
    run("preset", "set", "book", "--expect", 2, "--image-size", "default")
    assert run("run", "estimate", "paper", "换档案", "--expect", 7)["actions"][0]["model"] == OLD_MODEL
    run("connection", "set", "here", "--expect", 1, "--protocol", "openai", "--base", s.lab.openai_base, "--disable")
    assert not run("connection", "list")["connections"][0]["configured"] and s.n == 1
    s.record("explicit omission; incompatible preset blocked; protocol change forgets previous key")


if __name__ == "__main__":
    with rig(options()) as studio:
        first(studio)
