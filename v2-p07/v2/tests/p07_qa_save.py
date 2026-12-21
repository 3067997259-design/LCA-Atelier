"""Render.cmd --save on the default legacy release and an isolated RC1 publication.

Never resubmit on error. Only use the prior order.json for a read-only lookup.
"""
from __future__ import annotations

from pathlib import Path
import json
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_qa_lab import Lab, options, owned_paths, require, sha, wire, write
from p07_qa_protocol import FIXTURES, keygen, setup, with_target


def run(lab, label, body):
    folder = lab.root / ("单据 " + label)
    owned_paths(folder)
    require(not folder.exists(), "Empty destination required")
    n = lab.owner("run", "list")["total"]
    key = keygen()
    args = ["--body-stdin", "--key", key, "--submit-only", "--save", str(folder), "--json"]
    submitted = subprocess.run([str(lab.prog / "Render.cmd"), *args], input=wire(body),
                               env=lab.env, cwd=lab.prog, timeout=45, capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
    prior = json.loads((folder / "order.json").read_bytes())
    require(prior == dict(key=key, body=body), "Pre-submit order changed")
    found = lab.render("--body-stdin", "--key", prior["key"], "--lookup", payload=wire(prior["body"]))
    require(found["http"] == 200 and found["ok"], "No order for read-only lookup")
    job = found["job"]
    trace = submitted.stderr.decode("utf-8", "replace")
    frame = re.findall(r'render\.py", line (\d+)', trace, re.I)
    detail = "KeyError: target" if "KeyError: 'target'" in trace else None
    receipt = folder / "accepted.json"
    snapshot = json.loads(receipt.read_bytes()) if receipt.exists() else None
    result = dict(case=label, code=submitted.returncode, httpLookup=found["http"], job=job["id"],
                  release=job["release"], wroteOrder=True, wroteReceipt=receipt.exists(),
                  renderFrames=frame, error=detail, stderrSha=sha(submitted.stderr), orderSha=sha(wire(prior)))
    if submitted.returncode == 0:
        reply = json.loads(submitted.stdout)
        allowed = {k: reply[k] for k in ("key", "id", "release", "http", "state")}
        if "schema" in body:
            allowed["target"] = body["target"]
        require(snapshot == allowed and reply["http"] == 202 and reply["id"] == job["id"]
                and reply["key"] == key and not submitted.stderr, "Invalid accepted receipt")
        result.update(receiptSha=sha(wire(snapshot)), receiptFields=sorted(snapshot))
        # A second client with a different key must fail before sending if --save would overwrite.
        blocked = lab.render("--body-stdin", "--key", keygen(), "--submit-only", "--save", folder,
                             payload=wire(body), expected=(2,))
        require(blocked["code"] == "save" and json.loads(receipt.read_bytes()) == snapshot and
                json.loads((folder / "order.json").read_bytes()) == prior, "Overwrote a prior order")
        result["reusePrevented"] = True
    final = lab.render("--id", job["id"], "--out", lab.root / (label + ".png"))
    require(final["ok"] and final["job"]["ready"] and final["id"] == job["id"] and
            lab.owner("run", "list")["total"] == n + 1, "More than one request or no result")
    result.update(orders=1, png=final["sha256"])
    lab.log("receipt", **result)
    return result


def main():
    args = options().parse_args()
    lab = Lab(args)
    try:
        lab.preflight()
        lab.start_service()
        caps = lab.render("--capabilities")["capabilities"]
        require(caps["schemas"] == ["legacy"] and caps["target"]["mode"] == "local", "Expected V1")
        legacy = run(lab, "legacy", FIXTURES["legacy"])
        caps, _ = setup(lab)
        scene = run(lab, "scene", with_target(FIXTURES["orders"]["aisle"], caps["target"]))
    finally:
        lab.finish()
    data = dict(ok=legacy["code"] == scene["code"] == 0, legacy=legacy, scene=scene)
    write(lab.proof / "save.json", data)
    require(data["ok"], "A receipt could not be written. Both jobs looked up without resubmission.")
    print(json.dumps(dict(ok=True, legacy=legacy["job"], scene=scene["job"])))


if __name__ == "__main__":
    main()
