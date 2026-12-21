"""Fresh-workspace inherited CLI, HTTP and loopback receiver probes for P07."""
from __future__ import annotations
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_qa_lab import FLAGS, PY, Lab, guarded_network, options, owned_paths, port_free, require, sha, write
from p07_qa_legacy import source, stage, site_packages

CLIENT = ("probe_client3", "probe_public", "probe_cli")
PEERS = ("test_provider_lab", "probe_gemwire")
GROUPS = {"clients": CLIENT, "receivers": PEERS}
ALLOWED = (*CLIENT, *PEERS)


def child(name, mode, args):
    require(name in ALLOWED and mode in ("snapshot", "product"), "Unknown probe")
    script = source(name, mode == "snapshot")
    guarded_network()
    sys.path.insert(0, str(script.parent))
    from p07_qa_scope import scoped
    require(scoped(Path.cwd()) == Path(os.environ["TEMP"]) and all(
        not os.environ.get(k) for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")), "Probe isolation")
    if name in PEERS:
        site = Path(os.environ["P07_TEST_SITE"])
        require(site.is_absolute() and site.parts[-5:] == (
            "PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0", "LocalCache", "local-packages", "Python313",
            "site-packages"), "Local cryptography package missing")
        sys.path.append(str(site))
    sys.argv = [str(script), *args]
    runpy.run_path(str(script), run_name="__main__")


def summarize(name, out):
    def read(fn):
        return json.loads((out / fn).read_bytes())
    if name == "probe_client3":
        calls = [json.loads(row) for row in (out / "client.jsonl").read_bytes().splitlines()]
        return {"cases": len(calls), "calls": calls, "serverStarted": False}
    if name == "probe_public":
        doc = read("probe.json")
        fields = ("ok", "id", "release", "participants", "accepted", "distinct_runs", "simultaneous_posts",
                  "image", "negative_checks")
        return {k: doc[k] for k in fields}
    if name == "probe_cli":
        doc = read("cli.json")
        details = [{k: v for k, v in row.items() if k not in ("command", "error")} for row in doc["calls"]]
        return {"ok": doc["ok"], "cases": len(details), "initial": doc.get("starting_release"),
                "ending": doc.get("ending_release"), "calls": details}
    doc = read("self-check.json" if name == "test_provider_lab" else "selftest.json")
    counts = read("peer/counts.json")
    peer = read("peer/peer.json")
    ledger = [json.loads(r) for r in (out / "peer/events.jsonl").read_bytes().splitlines()]
    require(len(ledger) == 2 * counts["received"], "Peer ledger count")
    return {"selftest": doc, "counts": counts, "events": len(ledger), "peer": peer}


def drive(lab, args, name, seq):
    temp = lab.root / (name + "-temp")
    out = lab.root / (name + "-out")
    for p in (temp, out):
        owned_paths(p)
        require(not p.exists(), "Existing test directory")
    env = dict(lab.env, ATELIER_QA_RUN=args.run, ATELIER_QA_TAG=args.tag)
    if name in PEERS:
        env.update(ATELIER_QA_PEER_PORT=str(args.port + 2 + seq), P07_TEST_SITE=str(site_packages()))
        port_free(args.port + 2 + seq)
    if name in ("probe_public", "probe_cli"):
        if not lab.desc:
            lab.start_service()
        require(lab.descriptor() == lab.desc, "Service record changed")
        env.update(ATELIER_QA_PID=str(lab.desc["pid"]), ATELIER_QA_CREATED=str(lab.created))
        argv = ["--out-dir", str(out), *(["--expect-release", "V1"] if name == "probe_public" else ["--publish"])]
    else:
        argv = ["--temp", str(temp), "--out", str(out)]
    command = [str(PY), *FLAGS, str(Path(__file__).resolve()), "_probe", name,
               "snapshot" if args.snapshot else "product", *argv]
    lab.log("probe_begin", name=name)
    start = time.monotonic()
    proc = subprocess.run(command, cwd=lab.root / "tmp", env=env, stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=1200, creationflags=subprocess.CREATE_NO_WINDOW)
    output = proc.stdout + b"\n" + proc.stderr
    (lab.root / (name + ".txt")).write_bytes(output)
    rc = proc.returncode
    row = {"name": name, "exit": rc, "seconds": round(time.monotonic() - start, 3), "output_sha256": sha(output)}
    if name in PEERS:
        port_free(args.port + 2 + seq)
        row["port_released"] = True
    if rc == 0:
        summary = summarize(name, out)
        write(lab.proof / (name + ".json"), summary)
        row["cases"] = summary.get("cases") or summary.get("counts", {}).get("received")
    lab.log("probe_end", **row)
    print(name, rc, flush=True)
    return row


def main():
    if len(sys.argv) >= 5 and sys.argv[1] == "_probe":
        return child(sys.argv[2], sys.argv[3], sys.argv[4:])
    parser = options()
    parser.add_argument("--suite", required=True, choices=[*GROUPS, *ALLOWED])
    args = parser.parse_args()
    lab = Lab(args)
    try:
        names = GROUPS.get(args.suite, (args.suite,))
        deps = ("p07_qa_scope", "provider_lab", "gemini_lab") if set(names) & set(PEERS) else ("p07_qa_scope",)
        stage(lab, (*names, *deps), args.snapshot)
        if names != ("probe_client3",):
            lab.preflight()
        rows = [drive(lab, args, name, i) for i, name in enumerate(names)]
        result = {"ok": all(x["exit"] == 0 for x in rows), "suite": args.suite, "results": rows}
        write(lab.proof / "probes.json", result)
    finally:
        lab.finish()
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

