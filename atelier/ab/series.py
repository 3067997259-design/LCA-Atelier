"""Run a short list of fixed shots sequentially, without unattended retries."""

import argparse
import os
import subprocess
import sys
import time

from .session import ROOT, check, gates, manifest, utc
from .ledger import available, append, finished, journal


def submit(keys, perform):
    jobs = [j["id"] for j in manifest()["jobs"]]
    check(keys and len(keys) == len(set(keys)) and all(k in jobs for k in keys), "Unknown submission")
    check([jobs.index(k) for k in keys] == sorted(jobs.index(k) for k in keys), "Plan order")
    remaining = [k for k in keys if k not in finished()]
    print(utc(), "Sample list", remaining, flush=True)
    if not perform:
        return
    available(seconds=len(remaining) * 960)
    for i, key in enumerate(remaining):
        check(all(r.get("key") != key for r in journal() if r["phase"] in ("skip", "debit")), "No re-entry")
        available(seconds=(len(remaining) - i) * 960)
        for delay in (0, 600, 1200):
            t = time.monotonic() + delay
            while time.monotonic() < t:
                available(seconds=(len(remaining) - i) * 960)
                time.sleep(min(10, max(0, t - time.monotonic())))
            state = gates()
            if state["ready"]:
                break
            append("hold", key=key, machine=state)
            print("Resource hold", state, flush=True)
        check(state["ready"], "Deferred group: 30 min without required margins")
        env = {**os.environ, "MKL_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
        cmd = [
            sys.executable,
            "-s",
            "-B",
            "-X",
            "utf8",
            "-u",
            "-m",
            "atelier.ab.run",
            "sample",
            key,
            "--go",
        ]
        t = time.monotonic()
        r = subprocess.run(cmd, env=env, cwd=ROOT, creationflags=subprocess.CREATE_NO_WINDOW)
        append("series_return", key=key, exitcode=r.returncode, elapsed_s=time.monotonic() - t)
        check(r.returncode == 0 and key in finished(), "Stopped for inspection: " + key)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("keys", nargs="+")
    p.add_argument("--go", action="store_true")
    args = p.parse_args()
    submit(args.keys, args.go)
