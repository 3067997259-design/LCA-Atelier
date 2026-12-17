"""Read-only verification. Copy sits next to index.html after closeout.
Run python -B verify_trial.py in a copy of the original sealed directory.
Requires the Python standard library only. It checks integrity relative to the
local manifest. It is not a signature and makes no artistic judgement.
"""

import hashlib
import json
from pathlib import Path
from collections import Counter


def assert_ok(condition, why):
    if not condition:
        raise ValueError(why)


def sha256(path):
    obj = hashlib.sha256()
    with path.open("rb") as f:
        while data := f.read(1024 * 1024):
            obj.update(data)
    return obj.hexdigest()


def replay_records(trace, stage, stop, digests):
    """Re-read relationships without any external dependencies or live workers."""
    observed = [r for r in trace if r["phase"] == "worker"]
    closures = [r for r in trace if r["phase"] == "closed"]
    finished = [r for r in trace if r["phase"] == "success"]
    charged = [r for r in trace if r["phase"] == "debit"]
    accepted = [r for r in trace if r["phase"] == "accepted"]
    attempts = [e["attempt"] for e in charged]
    assert_ok(len(set(attempts)) == len(attempts) == stop["receipts"], "Duplicate or unresolved request")
    assert_ok(
        attempts == [r["attempt"] for r in accepted] == [r["attempt"] for r in finished], "Receipt order"
    )
    assert_ok(
        len(closures) == len(observed) == len(stop["workers"]) == stage["closed"], "Mismatched closure"
    )
    for w, c, proof in zip(observed, closures, stop["workers"]):
        assert_ok(w["folder"] == c["folder"] == proof["folder"], "Worker ordering drift")
        assert_ok(
            w["pid"] == proof["backend"]["pid"] and not c["guard"] and c["status"] == "complete",
            "Worker not closed cleanly",
        )
        assert_ok(digests["attempts/" + w["folder"] + "/SHA256.json"] == c["sha256"], "Changed request")
    assert_ok(
        digests["events.jsonl"] == stop["events"]
        and digests["machine.jsonl"] == stop["machine"]
        and stop["observer"]["last"]["closed"],
        "Unsettled machine log",
    )
    assert_ok(
        {f for f in digests if f.endswith(".ora")} == {r["path"] for r in stage["oras"]}
        and all(r["diff_pixels"] == 0 for r in stage["oras"]),
        "Layer verification incomplete",
    )
    for log, entry in (
        ("verification/release-01/inspection.json", "review final receipt"),
        ("review/contents.json", "gallery inventory"),
        ("report.md", "report"),
    ):
        assert_ok(log in digests, "Missing " + entry)


def verify(directory):
    directory = Path(directory).resolve()

    def read(name):
        name = directory / name
        return json.loads(name.read_text(encoding="utf-8"))

    digests = read("SHA256.json")
    paths = {p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_file()}
    assert_ok(set(digests) | {"SHA256.json"} == paths, "File set changed")
    for k, v in digests.items():
        item = (directory / k).resolve()
        assert_ok(item.is_relative_to(directory) and sha256(item) == v, "Changed file " + k)
    print(len(digests), "verified file digests")
    trace = [json.loads(s) for s in (directory / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    requests = [r for r in trace if r["phase"] == "debit"]
    samples = [r["key"] for r in requests if r["kind"] == "sample"]
    encoders = [r["key"] for r in requests if r["kind"] == "encode"]
    good = [r for r in trace if r["phase"] == "success"]
    skipped = {r["key"] for r in trace if r["phase"] == "skip"}
    expected = {j["id"] for j in read("frozen/plan.json")["jobs"]}
    stage = read("audit.json")
    replay_records(trace, stage, read("shutdown.json"), digests)
    release = read("verification/release-01/inspection.json")
    assert_ok(
        release["gallery"]["sha"] == digests["index.html"]
        and release["release"]["checksum"] == digests["report.md"],
        "Delivery changed",
    )
    assert_ok(len(samples) == stage["sampling"] <= 32, "Sample budget")
    assert_ok(len(encoders) == stage["encoding"], "Encoding budget")
    assert_ok(
        max(Counter(samples).values()) <= 2 and len(samples) - len(set(samples)) <= 2, "Retry accounting"
    )
    assert_ok(set(samples) | skipped == expected and not set(samples) & skipped, "Incomplete ledger")
    assert_ok(len(good) == len({r["key"] for r in good}), "Duplicate receipts")
    for r in good:
        name = "attempts/" + r["folder"] + "/output/" + r["filename"]
        assert_ok(digests[name] == r["sha256"], "Result drift " + r["key"])
    assert_ok(
        stage["comprehensive"] and stage["workers"] == stage["closed"] and not stage["remaining"],
        "Incomplete audit",
    )
    print(len(samples), "sample submissions,", len(encoders), "encodings,", len(skipped), "skips")
    print(len(good), "saved receipts.", len(stage["oras"]), "recorded ORA reopens.")
    print("Checksum of SHA256.json", sha256(directory / "SHA256.json"))


if __name__ == "__main__":
    verify(Path(__file__).parent)
