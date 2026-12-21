"""G1. A parent budget never stands in for approvals or count/output consent."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_review_lab import Lab, common, packed
from p07_review_static import recipe
from p07_support import version


def exercise(lab):
    lab.setup()
    lab.case("batch", "main")
    args = recipe(lab, "batchTwo", kinds=("qing-actor",), director=True)
    estimates = [lab.api("estimate", args) for _ in range(2)]
    assert all(p["count"] == 2 and p["variableOutput"] for p in estimates)
    approvals = [p["approval"] for p in estimates]
    assert len(set(approvals)) == 2
    base = dict(name="预算与出图数量", flow=args["flow"], rev=args["rev"],
                body=dict(request=args["request"]), count=2, parentBudgetCap=4, approvals=approvals)
    full = dict(base, acceptCost="count", acceptOutput="variable")
    report = dict(version=version(), refusals=[], planned=4, sent=0)
    path = "experiments/batch"
    for title, attempt, expected in [
        ("duplicate", dict(base, approvals=approvals[:1]*2), "approval"),
        ("quick", dict(base, quickRun=True), "approval"),
        ("missingCount", base, "cost_unknown"),
        ("missingOutput", dict(base, acceptCost="count"), "output_unknown"),
        ("invalidOutput", dict(full, acceptOutput=True), "output_unknown"),
        ("noApproval", dict(full, approvals=[]), "approval"),
        ("diffIntent", dict(full, body={"request":"改过的请求"}), "approval"),
        ("cap", dict(full, parentBudgetCap=3), "budget"),
    ]:
        try:
            batch = lab.api(path, attempt)
            assert not batch["childRuns"] and batch["plannedActions"] == 0
            code = batch["submissionError"]["code"]
        except common.Fault as error:
            code = error.code
        report["refusals"].append(dict(case=title, expected=expected, actual=code, sent=len(lab.rows())))
        lab.save("batch.json", report)
        assert not lab.rows() and code == expected, (title, code)
    parent = lab.cli("atelier.py", "exp", "batch", "--stdin", body=full)
    assert parent["plannedActions"] == 4 and len(set(parent["childRuns"])) == 2, parent.get("submissionError")
    for cid in parent["childRuns"]:
        lab.wait(cid, "delivered")
    rows = lab.rows()
    lab.save("batch-receipts.json", rows)
    assert len(rows) == 4 and all(r["authOk"] and not r["privacyLeak"] for r in rows)
    assert [r["kind"] for r in rows] == ["text", "edit"]*2
    duplicate = lab.api(path, full)
    assert duplicate["submissionError"]["code"] == "approval_used" and not duplicate["childRuns"]
    lab.stop()
    lab.start()
    old = lab.cli("atelier.py", "exp", "show", parent["id"])
    assert old["deliveredCount"] == 2 and old["pendingCount"] == 0 and old["plannedActions"] == 4
    assert old["childRuns"] == parent["childRuns"] and lab.rows() == rows
    assert all(t.encode() not in packed(old) for t in approvals)
    report.update(sent=len(rows), replay="approval_used", reopened=old["childrenStatus"],
                  parent=old["id"], children=old["childRuns"], keepsApprovals=False, passed=True)
    lab.save("batch.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--temp", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--port", required=True, type=int)
    parser.set_defaults(mode="gui")
    with Lab(parser.parse_args()) as lab:
        exercise(lab)
