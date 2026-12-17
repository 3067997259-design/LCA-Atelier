"""Only stop the A+B heartbeat, by its prearranged END file. No process signals.

Backend lifetime and the command which supervised it are checked separately.
A reused numeric PID is not evidence that the original process is still alive.
This module is for the local psutil environment. All other validation is offline.
"""

import argparse
from collections import Counter
import datetime as dt
import json
import time

from .session import WORK, LOCAL, T0, check, digest, manifest, read, save, scoped, utc
from .ledger import journal


def classify(born, end):
    if born is None:
        return "absent"
    if born > end + 1:
        return "pid_reused"
    return "unresolved"


def birth(pid):
    import psutil

    try:
        return psutil.Process(pid).create_time()
    except psutil.NoSuchProcess:
        return None


def disposition(pid, end):
    created = birth(pid)
    result = classify(created, end)
    check(result != "unresolved", f"Outstanding recorded process {pid}")
    return dict(pid=pid, state=result, measured_creation=created, completed_by=end)


def held_before_debit(rows):
    held = []
    for i, r in enumerate(rows):
        if r["phase"] != "series_return" or r["exitcode"] == 0:
            continue
        pre = rows[i - 1] if i > 0 else {}
        taken = [e for e in rows if e["phase"] == "debit" and e["key"] == r["key"]]
        check(
            pre.get("phase") == "preflight" and not pre["machine"]["ready"],
            "Nonzero series exit without a resource hold",
        )
        check(
            len(taken) == 1 and taken[0]["stamp"] > r["stamp"] and taken[0]["ordinal"] == 1,
            "Unsettled or repeated attempt",
        )
        check(
            any(
                e["phase"] == "preflight"
                and e["machine"]["ready"]
                and r["stamp"] < e["stamp"] < taken[0]["stamp"]
                for e in rows
            ),
            "No fresh admission",
        )
        held.append(dict(hold=pre, command=r, first_debit=taken[0]["at"]))
    return held


def jobs():
    rows = journal()
    workers = [r for r in rows if r["phase"] == "worker"]
    closed = [r for r in rows if r["phase"] == "closed"]
    done = [r for r in rows if r["phase"] == "success"]
    accepted = [(r["key"], r["attempt"]) for r in rows if r["phase"] == "accepted"]
    charged = [(r["key"], r["attempt"]) for r in rows if r["phase"] == "debit"]
    check(
        accepted == charged == [(r["key"], r["attempt"]) for r in done],
        "Unresolved debits or receipt order",
    )
    plan = {j["id"] for j in manifest()["jobs"]}
    sampled = {r["key"] for r in done if r["kind"] == "sample"}
    skipped = {r["key"] for r in rows if r["phase"] == "skip"}
    check(sampled | skipped == plan and not sampled & skipped, "Incomplete or contradictory trial")
    check(len(workers) == len(closed) == len({w["folder"] for w in workers}) > 0, "Count mismatch")
    names = [w["folder"] for w in workers]
    check(names == [c["folder"] for c in closed], "Out of order closures")
    check(
        set(names) == {p.name for p in (WORK / "attempts").iterdir() if p.is_dir()},
        "Unrecorded job directory",
    )
    check([k for w in workers for k in w["jobs"]] == [r["key"] for r in done], "Job order")
    held_before_debit(rows)
    history = []
    last = T0
    for w, c in zip(workers, closed, strict=True):
        folder = w["folder"]
        check(folder.startswith("ab01-"), "Non-trial session")
        a = scoped(WORK / "attempts", folder)
        s = read(a / "summary.json")
        check(
            s["worker"] == w["pid"] and s["jobs"] == w["jobs"] and s["pid"] != s["worker"],
            "Different worker",
        )
        check(digest(a / "SHA256.json") == c["sha256"], "Changed evidence")
        check(
            s["status"] == c["status"] == "complete" and not c["guard"] and s["exitcode"] is not None,
            "Incomplete backend",
        )
        started = dt.datetime.fromisoformat(s["when"]).timestamp()
        check(
            last <= started + 1 and started <= w["stamp"] < c["stamp"], "Overlapping or unordered workers"
        )
        last = c["stamp"]
        inside = [r for r in done if r["folder"] == folder]
        check(
            [r["key"] for r in inside] == w["jobs"] == [r["tag"] for r in s["results"]],
            "Missing per-job result",
        )
        check(all(w["stamp"] < r["stamp"] < last for r in inside), "Late result")
        session = scoped(LOCAL / "sessions", folder)
        check(session.is_dir(), "No local session directory")
        history.append(
            dict(
                folder=folder,
                jobs=w["jobs"],
                closed=c["at"],
                exit=s["exitcode"],
                guarded=c["guard"],
                last_receipt=inside[-1]["at"],
                backend=disposition(w["pid"], last),
                supervisor=disposition(s["pid"], last),
                session_bytes=sum(p.stat().st_size for p in session.rglob("*") if p.is_file()),
            )
        )
    return history


def passive_probes():
    data = {}
    for p in sorted((WORK / "revision-test").glob("anchor-*/proof.json")):
        r = read(p)
        check(r["exit"] == 0 and r["worker"]["guard"] == "blocked", "Incomplete isolated read")
        data[p.parent.name] = disposition(
            r["worker"]["pid"], dt.datetime.fromisoformat(r["at"]).timestamp()
        )
    check(len(data) == 3, "Incomplete probe register")
    for group, count in (("pair-raw-01", 10), ("move-raw-01", 18)):
        register = read(WORK / "revision-test" / group / "receipt.json")["workers"]
        check(len(register) == count, "Missing worker receipts")
        for name, r in register.items():
            check(r["exit"] == 0 and r["guard"] == "blocked", "Failed isolated read")
            data[f"{group}/{name}"] = disposition(r["pid"], r["finished"])
    return data


def monitor():
    return [
        json.loads(s) for s in (WORK / "machine.jsonl").read_text(encoding="utf8").splitlines() if s.strip()
    ]


def observer_pid(first, launcher):
    import psutil

    check(first["awake"], "No observer thread request")
    proc = psutil.Process(first["pid"])
    check(proc.ppid() == launcher, "Unrelated launcher")
    for p in (proc, psutil.Process(launcher)):
        check(
            T0 < p.create_time() <= first["stamp"] and first["stamp"] - p.create_time() < 15,
            "Observer identity changed",
        )
        check(p.cmdline()[-3:] == ["-m", "atelier.ab.session", "observe"], "Not the observer")


def run(launcher, finish):
    check(not (WORK / "SHA256.json").exists() and not (WORK / "shutdown.json").exists(), "Already audited")
    history = jobs()
    extra = passive_probes()
    native = read(WORK / "native/studio-01/verified.json")
    check(
        len(native["cli"]) == 15 and all(r["exit"] == 0 for r in native["cli"]), "Missing export receipts"
    )
    editor = [disposition(r["pid"], r["stamp"]) for r in native["cli"]]
    records = monitor()
    first = records[0]
    path = WORK / "END"
    check(not (WORK / "STOP").exists(), "STOP already present")
    if not path.exists():
        observer_pid(first, launcher)
    codes = dict(Counter(str(w["exit"]) for w in history))
    n = sum(len(w["jobs"]) for w in history)
    print(
        "closed", len(history), "receipts", n, "exit codes", codes, "observation", first["pid"], flush=True
    )
    if not finish:
        return
    if not path.exists():
        save(
            path,
            dict(
                at=utc(),
                stamp=time.time(),
                reason="all scheduled comparisons settled",
                launcher=launcher,
                observer=first["pid"],
            ),
        )
    end = read(path)
    check(end["launcher"] == launcher and end["observer"] == first["pid"], "Observer record mismatch")
    deadline = time.monotonic() + 27
    while True:
        records = monitor()
        last = records[-1]
        if last.get("closed") and all(
            classify(birth(p), last["stamp"]) != "unresolved" for p in (first["pid"], launcher)
        ):
            break
        check(time.monotonic() < deadline, "Await original heartbeat closure")
        time.sleep(0.45)
    check(
        {r["pid"] for r in records} == {first["pid"]} and end["stamp"] <= last["stamp"],
        "Heartbeat identity",
    )
    check(len([r for r in records if r.get("closed")]) == 1, "Multiple closures")
    check(all(r["awake"] for r in records[:-1]), "Inconsistent thread request")
    check((WORK / "observer.err").stat().st_size == 0, "Observer error stream")
    stamp = time.time()
    save(
        WORK / "shutdown.json",
        dict(
            at=utc(),
            elapsed_s=stamp - T0,
            trial_seconds_at_marker=end["stamp"] - T0,
            receipts=n,
            workers=history,
            exit_codes=codes,
            held_before_debit=held_before_debit(journal()),
            explanation="Backend monitor terminates its own process tree after result capture and waits. exit is backend termination status. Execution and debit evidence are separately checked in audit.json. PID reuse is tested by creation time without signalling any process.",
            independent_readers=extra,
            editor_exports=editor,
            editor_bytes=native["totals"]["scratch_bytes"],
            observer=dict(
                first=first,
                last=last,
                readings=len(records) - 1,
                signal=end,
                monitor=disposition(first["pid"], last["stamp"]),
                launcher=disposition(launcher, last["stamp"]),
            ),
            sessions_bytes=sum(s["session_bytes"] for s in history),
            events=digest(WORK / "events.jsonl"),
            machine=digest(WORK / "machine.jsonl"),
        ),
    )
    print("observer exited", last, "seconds", round(stamp - T0, 2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--launcher", type=int, required=True)
    parser.add_argument("--finish", action="store_true")
    options = parser.parse_args()
    run(options.launcher, options.finish)
