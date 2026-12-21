"""Replay selected inherited model probes with fresh P07 homes and local HTTPS peers.

The private test interpreter sets the fixture CA only for the new test server.
The original drivers retain their assertions. No real credentials or endpoints.
"""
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
from p07_qa_lab import (FLAGS, PRODUCT, PY, ROOT, Lab, instance_start, options, owned_paths, port_free,
                        require, sha, write)
from p07_qa_legacy import RUN, TAG, bounded, site_packages

CASES = {
    "dual": ("probe_multimodal",),
    "dual-current": ("p07_qa_dual",),
    "limits": ("p07_qa_limits",),
    "receipt": ("p07_qa_receipt",),
    "directory": ("p07_qa_directory",),
    "proxy": ("p07_qa_proxy",),
    "transition": ("p07_qa_transition",),
    "native-cli": ("probe_native_cli",),
    "structure": ("probe_compose", "--case", "structure"),
    "skills": ("probe_compose", "--case", "skills"),
    "examples": ("probe_examples",),
    "native-policy": ("probe_native_policy",),
    "policy": ("probe_policy",),
    "native-orders": ("probe_native_orders", "--seconds", "121"),
    "orders": ("probe_models", "--seconds", "93"),
    "boundary": ("probe_boundaries", "--case", "boundary"),
    "expiry": ("probe_boundaries", "--case", "expiry"),
}
for suite in ("shapes", "directory", "reference", "rewrite", "response", "boundary"):
    CASES["gemini-" + suite] = ("probe_gempeer", "--suite", suite)
DEPENDENCIES = ("p07_qa_scope", "model_fixture", "gemini_fixture", "provider_lab", "gemini_lab",
                "probe_compose", "probe_native_policy", "probe_multimodal", "p07_qa_models", "p07_qa_legacy", "p07_qa_lab")
DUAL = ("dual", "dual-current")


def guard_fixture_edits(temp, out, port):
    """Verify process ownership immediately before injecting a corrupt or missing original."""
    home = temp / "workspace"

    def audit(event, args):
        if event == "open":
            if isinstance(args[0], int) or not (args[2] & (os.O_CREAT | os.O_TRUNC | os.O_WRONLY | os.O_RDWR)):
                return
            files = args[:1]
        elif event in ("os.rename", "os.replace", "os.remove"):
            files = args[:1] if event == "os.remove" else args[:2]
        else:
            return
        for name in files:
            file = Path(os.path.abspath(name))
            if not file.is_relative_to(home):
                continue
            owned_paths(file)
            record = json.loads((home / "instance.json").read_bytes())
            events = json.loads((out / "checks.json").read_bytes())
            launch = next(row for row in reversed(events) if row["test"] == "start")
            require((home / "edition.p07").read_bytes() == b"atelier-p07-v1\n" and
                    record["port"] == launch["port"] == port and record["pid"] == launch["server"] and
                    instance_start(record["pid"]) == launch["server_process"]["ticks"],
                    "No matching active synthetic server for this fault")
    sys.addaudithook(audit)


def child(case):
    require(case in CASES and sys.flags.isolated and sys.flags.dont_write_bytecode and
            sys.flags.utf8_mode and not sys.flags.optimize and Path(sys.executable) == PY,
            "Use p07_qa_models.py --case from the P07 runtime")
    group, tag = os.environ["ATELIER_QA_RUN"], os.environ["ATELIER_QA_TAG"]
    require(RUN.fullmatch(group) and TAG.fullmatch(tag), "Unexpected test name")
    private = ROOT / ".local" / group / "qa" / tag
    report = ROOT / "runs" / group / "qa" / tag
    program, *args = CASES[case]
    driver = PRODUCT / "tests" / f"{program}.py"
    temp, out = private / "sandbox", private / "details"
    for path in private, report, temp, out, driver:
        owned_paths(path)
    port = int(os.environ["ATELIER_V2_PORT"])
    require(Path.cwd() == private / "tmp" == Path(os.environ["TEMP"]) and
            not temp.exists() and not out.exists() and 19360 <= port <= 19396 and
            os.environ["ATELIER_QA_PEER_PORT"] == str(port + 2) and
            not any(os.getenv(k) for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "ATELIER_TEST_CA")),
            "Unexpected local test environment")
    bounded(private, report, group, tag, online=True)
    if case in (*DUAL, "orders", "native-orders"):
        guard_fixture_edits(temp, out, port)
    sys.argv = [str(driver), "--temp", str(temp), "--out", str(out), "--port", str(port), *args]
    runpy.run_path(str(driver), run_name="__main__")


def digest_tests(case):
    names = dict.fromkeys((*DEPENDENCIES, CASES[case][0]))
    manifest = {}
    for name in names:
        path = PRODUCT / "tests" / f"{name}.py"
        owned_paths(path)
        manifest[name] = sha(path.read_bytes())
    return manifest


def receipt_totals(lab, case, driver_exit):
    # Record aggregate peer evidence even if a later historical assertion fails.
    # Never copy fixture output wholesale: it includes private prompts and checks.
    sources = ("writer", "painter") if case in DUAL else ("peer",)
    rows = []
    for peer in sources:
        path = lab.root / "details" / peer / "counts.json"
        owned_paths(path)
        if not path.is_file():
            rows.append({"peer": peer, "received": None})
            continue
        raw = path.read_bytes()
        count = json.loads(raw)
        require(type(count.get("received")) is int and count["received"] >= 0, "Invalid peer receipt count")
        row = {name: count[name] for name in ("received", "accepted", "chat", "edits", "generations", "queries",
                                              "downloads", "unknown") if type(count.get(name)) is int}
        rows.append(dict(peer=peer, sha256=sha(raw), **row))
    total = sum(row["received"] for row in rows) if all(row["received"] is not None for row in rows) else None
    write(lab.proof / "peer-totals.json", dict(driverExit=driver_exit, suite=case, synthetic=True,
                                              aggregate=total, peers=rows))


def summary(lab, dual=False):
    out = lab.root / "details"

    def read(name):
        path = out / name
        owned_paths(path)
        return json.loads(path.read_bytes())

    checks = read("checks.json")
    markers = read("canary.json")
    if dual:
        checks.extend(read("fresh/checks.json"))
        fresh = read("fresh/canary.json")
        require(fresh["found"] == 0 and fresh["markers"] == 2, "Fresh library escaped marker")
        done = read("result.json")
        writer = read("writer/counts.json")
        painter = read("painter/counts.json")
        require(done["ok"] and writer == done["text"] and painter == done["image"] and
                writer["received"] == writer["chat"] and painter["received"] ==
                painter["generations"] + painter["edits"], "Peer isolation")
        counts = {"received": done["text"]["received"] + done["image"]["received"]}
        remote = {"received": writer["received"] + painter["received"],
                  "text": writer["received"], "image": painter["received"]}
    else:
        counts = read("counts.json")
        remote = read("peer/counts.json")
    starts = [row for row in checks if row["test"] == "start"]
    stops = [row for row in checks if row["test"] == "stop"]
    require(markers["found"] == 0 and markers["markers"] > 0, "Credential markers")
    require(counts["received"] == remote["received"], "Peer count mismatch")
    require(starts and len(starts) == len(stops), "Missing shutdown records")
    for begin, end in zip(starts, stops):
        require(begin["server"] == end["pid"] and begin["server_process"]["ticks"] == end["ticks"]
                and begin["port"] == lab.port and begin["peer_port"] == lab.port + 2 and end["exited"]
                and instance_start(end["pid"]) != end["ticks"], "Unexpected process identity")
    marker = lab.root / "sandbox/workspace/edition.p07"
    owned_paths(marker)
    require(marker.read_bytes() == b"atelier-p07-v1\n" and not (marker.parent / "instance.json").exists(),
            "Expected an inactive P07 test home")
    result = {
        "received": remote["received"],
        "counts": {k: v for k, v in remote.items() if type(v) is int and re.fullmatch("[A-Za-z_-]+", k)},
        "checks": [{"test": e["test"], "received": e["received"]} for e in checks],
        "checkpoints": len(checks),
        "services": [{"pid": e["pid"], "ticks": e["ticks"], "exited": e["exited"]} for e in stops],
        "peerPids": sorted({row["provider"] for row in starts}),
        "markers": markers,
    }
    if dual:
        entries = read("multimodal.json")
        setup = next(row for row in entries if row["case"] == "isolated configuration")
        require(setup["writer_pid"] != setup["painter_pid"], "Shared peer process")
        result["peerPids"] = [setup["writer_pid"], setup["painter_pid"]]
        result["multimodal"] = [
            {key: row[key] for key in ("case", "received", "blocked") if key in row} for row in entries
        ]
    if (out / "thoughts.json").is_file():
        result["privateParts"] = read("thoughts.json")
        require(all(v == 0 for k, v in result["privateParts"].items() if k.endswith("Found")), "Hidden parts")
    return result


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "_driver":
        return child(sys.argv[2])
    parser = options()
    parser.add_argument("--case", choices=sorted(CASES), required=True)
    args = parser.parse_args()
    require(not args.snapshot, "Run from an isolated copy or a fixed product directory")
    lab = Lab(args)
    try:
        lab.preflight()
        port_free(lab.port + 2)
        tests = digest_tests(args.case)
        write(lab.proof / "tests.json", tests)
        env = dict(lab.env, ATELIER_QA_RUN=lab.run, ATELIER_QA_TAG=args.tag,
                   ATELIER_QA_PEER_PORT=str(lab.port + 2), P07_TEST_SITE=str(site_packages()))
        if args.case in DUAL:
            port_free(lab.port + 1)
            env["P07_QA_SPLIT_PEERS"] = "1"
        lab.log("model_begin", suite=args.case, peer=lab.port + 2)
        cmd = [str(PY), *FLAGS, str(Path(__file__).resolve()), "_driver", args.case]
        proc = subprocess.run(cmd, cwd=lab.root / "tmp", env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=1500, creationflags=subprocess.CREATE_NO_WINDOW)
        output = proc.stdout + b"\n" + proc.stderr
        (lab.root / "driver.txt").write_bytes(output)
        lab.log("model_driver", exit=proc.returncode, outputSha=sha(output))
        receipt_totals(lab, args.case, proc.returncode)
        port_free(lab.port)
        port_free(lab.port + 2)
        if args.case in DUAL:
            port_free(lab.port + 1)
        require(tests == digest_tests(args.case), "Driver changed mid-run")
        require(proc.returncode == 0, "Inherited assertion blocked. Review private driver.txt in this QA tag.")
        report = summary(lab, args.case in DUAL)
        if args.case in ("limits", "receipt", "directory", "transition", "proxy"):
            name = args.case + ".json"
            controls = json.loads((lab.root / "details" / name).read_bytes())
            write(lab.proof / name, controls)
            require(controls["ok"], f"See {name} for model or branch controls")
        lab.log("model_end", received=report["received"], portsReleased=True)
    finally:
        lab.finish()
    report.update(ok=True, suite=args.case, elapsed=round(time.monotonic() - lab.start, 3),
                  scope="P07 synthetic workspace and loopback HTTPS fixture",
                  port=lab.port, peerPort=lab.port + 2, portsReleased=True)
    write(lab.proof / "model.json", report)
    print(json.dumps({k: report[k] for k in ("ok", "suite", "elapsed", "received", "checkpoints")}))


if __name__ == "__main__":
    main()
