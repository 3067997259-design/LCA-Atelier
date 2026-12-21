"""Stand-alone portability and mutation test. No running workbench or third party modules."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[3]
PRODUCT = Path(__file__).resolve().parents[1]


def require(test, note):
    if not test:
        raise ValueError(note)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def members(path):
    return {p.relative_to(path).as_posix(): sha(p) for p in sorted(path.rglob("*")) if p.is_file()}


def store(path, obj):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--copy", action="store_true", help="Create the initial independent copy in R/world-kit")
    ns = parser.parse_args()
    require(re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-atelier-v2-p07-[0-9a-f]{8}", ns.run), "Unexpected run id")
    require(re.fullmatch("[a-zA-Z0-9_-]{1,32}", ns.tag), "Invalid tag")
    start = time.monotonic()
    utc = datetime.now(timezone.utc).isoformat()
    tmp = ROOT / ".local" / ns.run / "qa"
    qa = ROOT / "runs" / ns.run / "qa"
    src = PRODUCT / "world-kit"
    pack = qa.parent / "world-kit"
    for p in (tmp, qa, src, pack):
        require(p.resolve() == p and (p.is_dir() or p == pack), "Unsafe root")
    if ns.copy:
        require(not pack.exists(), "Prior evidence must be preserved")
        shutil.copytree(src, pack)
    require(members(src) == members(pack), "Kit differs from production tree")
    proof = qa / ("world-" + ns.tag)
    work = tmp / ("独立 复核 " + ns.tag)
    proof.mkdir()
    work.mkdir()
    copy = work / "场景 样例"
    shutil.copytree(pack, copy)
    require(members(copy) == members(pack), "Copy mismatch")
    foreign = work / "新 目录"
    foreign.mkdir()
    env = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "WINDIR", "COMSPEC")}
    env["TEMP"] = env["TMP"] = str(foreign)
    log = []

    def call(*args, code=0, rule=None):
        cmd = [sys.executable, "-I", "-B", "-X", "utf8", str(copy / "check.py"), *map(str, args)]
        with subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, cwd=foreign, shell=False) as proc:
            result, error = proc.communicate(timeout=10)
            require(not error and proc.returncode == code, (args, result[:800], error[:200]))
            out = json.loads(result)
            require(not rule or out.get("rule") == rule, (args, rule, out))
            log.append({"args": [Path(arg).name for arg in args], "pid": proc.pid, "exit": proc.returncode,
                        "expectedExit": code, "expectedRule": rule, "actualRule": out.get("rule"),
                        "path": out.get("path")})
            return out

    files = call("--manifest")
    summary = call()
    trace = call("--trace")
    store(proof / "trace.json", trace)
    require(summary["draft_valid"] == 9 and summary["draft_rejected"] == 4 and summary["rc1_valid"] == 4
            and summary["rc1_rejected"] == 13 and summary["no_downgrade"], summary)
    where = copy / "snapshots"
    original = where / "03-offer.json"
    input_text = (ROOT / "docs/atelier-v2-world-engine-requirements.md").read_text(encoding="utf-8")
    raw = input_text.split(chr(96) * 3 + "json\n", 1)[1].split("\n" + chr(96) * 3, 1)[0]
    require(raw + "\n" == original.read_text(encoding="utf-8"), "Step 3 differs from requirements")
    contract = ROOT / "docs/atelier-v2-lca-contract"
    hashes = {}
    for name in ("scene-v1.schema.json", "job-v1.schema.json", "fixtures.json"):
        require(sha(contract / name) == sha(copy / "rc1" / name), "RC1 file changed")
        hashes[name] = sha(contract / name)
    for p in sorted(where.glob("*.json")):
        require(call("--check", p)["distribution"] == "local_only", p)
    for p, rule in [("double-holder", "unique_property"), ("observer-visible", "observer_hidden"),
                    ("new-version", "unsupported_version"), ("ungranted", "local_only")]:
        call("--check", copy / "invalid" / (p + ".json"), code=2, rule=rule)
    pair = call("--pair", original, where / "04-catch.json")
    require(pair["relations"] == {"copy-a": "same"}, "Instance mismatch")
    call("--pair", where / "02-branch.json", original, code=2, rule="scope_mismatch")
    call("--pair", where / "04-catch.json", original, code=2, rule="previous_mismatch")
    point = call("--pause")
    require(len(point["state"]["events"]) == 2 and point["visual"]["submitted"] == 1,
            "Did not pause after take")
    checkpoint = work / "第 2 步.json"
    store(checkpoint, point)
    resume = call("--resume", checkpoint)
    require(log[-2]["pid"] != log[-1]["pid"], "Expected separate processes")
    resumed = {k: resume[k] for k in ("state_sha256", "visual")}
    resumed["pausePid"], resumed["resumePid"] = log[-2]["pid"], log[-1]["pid"]
    require([page[3] for page in resume["state"]["pages"]] == [None, "qingxi", "qingxi", "taozi"],
            "Wrong holder")
    require(len(resume["state"]["copies"]) == 2 and
            resume["state"]["copies"]["copy-a"]["owner"] == "library-a", "Wrong owner")
    require(resume["state"] == trace["seen_and_state"] and
            set(trace["state_sha256"].values()) == {resume["state_sha256"]}, "World changed")
    require(resume["visual"] == {"submitted": 1, "accepted": [], "archived": [1], "resumes": 1}, "Wrong page")
    point["pending"][1] = "new-branch"
    tampered = work / "换分支.json"
    store(tampered, point)
    call("--resume", tampered, code=2, rule="expectation")
    cases = [
        ("unknown-key", "/command", "inert", "shape"),
        ("wrong-order", "/moment/step", 1.0, "positive_integer"),
        ("wrong-type", "/moment/history_revision", True, "positive_integer"),
        ("wrong-clock", "/moment/local_time", "24:08", "clock"),
        ("missing-subject", "/facts/0/subject", "nobody", "entity_ref"),
        ("wrong-owner", "/facts/3/value", "copy-a", "entity_ref"),
        ("unknown-plus-value", "/facts/4/value", "green", "no_implied_value"),
        ("wrong-units", "/facts/0/property", "height_mm", "property"),
        ("zero-height", "/facts/1/value", 0, "distance_cm"),
        ("invalid-use", "/facts/0/use", "grant", "fact_use"),
        ("self-link", "/continuity/previous", "snapshot-handoff-1", "self_link"),
        ("ambiguous", "/continuity/unknown_instances", ["copy-a"], "identity_conflict"),
        ("show-and-hide", "/shot/must_not_show", ["taozi"], "visibility_conflict"),
        ("wrong-char", "/request", "\u2067ab", "text"),
    ]
    for name, pointer, value, rule in cases:
        item = json.loads(raw)
        cursor = item
        parts = pointer.split("/")[1:]
        for k in parts[:-1]:
            cursor = cursor[int(k) if type(cursor) is list else k]
        cursor[parts[-1]] = value
        path = work / (name + ".json")
        store(path, item)
        call("--check", path, code=2, rule=rule)
    for name, content, rule in [
        ("dupe", b'{"x":2,"x":1}', "duplicate_key"),
        ("not-finite", b'{"x":1e999}', "nonfinite"),
        ("bad-utf", b'{"x":"\xff"}', "json"),
        ("too-large", b" " * (524288 + 1), "length"),
    ]:
        path = work / (name + ".json")
        path.write_bytes(content)
        call("--check", path, code=2, rule=rule)
    require(members(copy) == members(pack) == members(src), "Checker altered inputs")
    deliverable_bytes = sum(p.stat().st_size for p in copy.rglob("*") if p.is_file())
    info = {"ok": True, "run": ns.run, "tag": ns.tag, "utc": utc, "durationSec": round(time.monotonic()-start, 3),
            "interpreter": sys.version.split()[0], "isolated": True, "network": False,
            "folder": copy.name, "workingDirectory": foreign.name, "bytes": deliverable_bytes,
            "manifest": files, "sha256sums": sha(pack / "SHA256SUMS"), "contract": hashes, "original": sha(original),
            "summary": summary, "restart": resumed, "input_digests_unchanged": True,
            "freeD": shutil.disk_usage(ROOT).free, "checks": len(log), "calls": log,
            "scope": "standard library synthetic W1, independent process restart, no application or model"}
    store(proof / "verification.json", info)
    print(json.dumps({k: v for k, v in info.items() if k not in ("calls", "contract")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
