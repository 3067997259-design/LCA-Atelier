"""Rehearse the REVIEW.md author commands using a clean, network-guarded test studio."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_review_lab import Lab  # noqa: E402


def exercise(lab):
    def cli(*args, reject=False):
        result = lab.cli("atelier.py", *args, check=not reject)
        assert result["ok"] is not reject
        if reject:
            assert result["state"] == "rejected", result.get("code")
        return result

    def inspect(oid, label):
        run = cli("run", "show", oid)
        assert not run.get("actions")
        item = {"id": oid, "state": run["state"], "parent": run.get("parent"), "counts": run["counts"],
                "batches": [{k: b[k] for k in ("id", "stage", "batchId", "seatCount", "accepted",
                                                 "ticketsHash", "policyHash", "candidates")}
                            for b in run["reviewBatches"]],
                "sha256": run.get("sha256")}
        lab.event(label, **{k: item[k] for k in ("state", "counts")})
        lab.save(label+".json", item)
        return run

    lab.case("tour", "main")
    doc = cli("scene", "new", "--sample", "library", "--id", "checkbook")
    assert doc["rev"] == 1
    source = ["checkbook", "--rev", "1", "--shot", "offer", "--variant", "C", "--flow", "shot_audit"]
    approval = cli("scene", "estimate", *source, "--outcome", "fallback")
    assert approval["count"] == approval["images"] == 0
    expected = {"main": (2, 3, 1), "repair": (3, 6, 2), "fallback": (5, 9, 3),
                "reject": (5, 9, 3), "unknown": (5, 9, 3), "optional": (2, 3, 1)}
    originals = {}
    for mode, counts in expected.items():
        new = cli("scene", "run", *source, "--outcome", mode, "--wait", "60", reject=mode in {"reject", "unknown"})
        run = inspect(new["id"], mode)
        assert tuple(run["counts"][k] for k in ("draws", "judges", "aggregations")) == counts
        assert len(run["reviewBatches"]) == counts[-1]
        originals[mode] = run
    parent = originals["fallback"]
    batch, = [b for b in parent["reviewBatches"] if b["stage"] == "fallback"]
    assert batch["id"] == "fallback_gate"
    args = [parent["id"], "--batch-node", batch["id"], "--batch-id", batch["batchId"]]
    for op, flags in [("rereview", ["--candidate", batch["candidates"][0]["id"], "--profile", "scenario"]),
                      ("aggregate", ["--rule", "weighted", "--seat1-weight", "60", "--seat2-weight", "30",
                                     "--seat3-weight", "10", "--threshold", "70"])]:
        est = cli("run", op, *args, *flags, "--estimate")
        assert est["count"] == est["images"] == 0
        fresh = cli("run", op, *args, *flags, "--wait", "60")
        fork = inspect(fresh["id"], op)
        assert fork.get("parent") == parent["id"] and fork["state"] == "delivered"
        assert fork["sha256"] == parent["sha256"] and fork["counts"]["draws"] == 0
        assert fork["counts"]["judges"] == (3 if op=="rereview" else 0)
        assert (fork["reviewBatches"][0]["ticketsHash"] == batch["ticketsHash"]) == (op=="aggregate")
    denied = cli("run", "aggregate", *args, "--threshold", "99", "--wait", "60", reject=True)
    child = inspect(denied["id"], "threshold")
    assert not child["ready"] and not child["counts"]["draws"] and not child["counts"]["judges"]
    assert cli("run", "show", parent["id"]) == parent
    assert not lab.rows()
    lab.event("tour_pass", independentRuns=6, children=3, originalUnchanged=True, receivedRequests=0)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--temp", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--port", type=int, required=True)
    with Lab(p.parse_args()) as session:
        exercise(session)
