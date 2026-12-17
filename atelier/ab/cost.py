"""Rebudget using end-to-end worker time rather than sampling-step runtime."""

import time
import statistics
from .session import WORK, MIB, utc, save, read, check, manifest, CUTOFF, T0, gates, LOCAL
from .ledger import journal
from .evidence import artifact, result


def footprint():
    folders = [WORK] + list((LOCAL / "sessions").glob("ab01-*"))
    return sum(p.stat().st_size for d in folders for p in d.rglob("*") if p.is_file()) / MIB


def completed(key):
    r = result(key)
    folder = artifact(key).parents[1]
    summary = read(folder / "summary.json")
    return dict(
        key=key,
        job_s=r["elapsed_s"],
        total_s=summary["seconds"],
        when=summary["when"],
        closed=summary["closed"],
        group=summary["jobs"],
        peak_card_MiB=r["nvml_peak_mib"],
        private_MiB=r["private_peak_mib"],
        min_ram_MiB=r["available_min_mib"],
        min_commit_MiB=r["commit_free_min_mib"],
        disk_MiB=sum(p.stat().st_size for p in folder.rglob("*") if p.is_file()) / MIB,
    )


def first_four():
    samples = [r["key"] for r in journal() if r["phase"] == "success" and r["kind"] == "sample"]
    check(len(samples) >= 4, "Wait for four closed sample attempts")
    rows = [completed(k) for k in samples[:4]]
    used = footprint()
    now = time.time()
    budget = manifest()["budget"]
    remaining = budget["max_sampling_attempts"] - 4
    wall_left = CUTOFF - now
    machine = gates()
    typical = statistics.median(r["total_s"] for r in rows)
    pessimistic = remaining * budget["max_attempt_minutes"] * 60 + 3 * 270
    info = dict(
        at=utc(),
        since_open=now - T0,
        until_closeout_s=wall_left,
        first_four=rows,
        machine=machine,
        used_MiB=used,
        max_more=remaining,
        median_s=typical,
        nominal_s=remaining * typical,
        largest_MiB=max(r["disk_MiB"] for r in rows),
        guide_space_MiB=4096 - used - remaining * max(r["disk_MiB"] for r in rows),
        reserved_s=pessimistic,
        reserve_covers_remaining=wall_left >= pessimistic,
        limitation="Does not predict waiting for memory, failures or gallery preparation. Recheck each group.",
    )
    save(WORK / "four-samples.json", info)
    print({k: round(v, 2) if isinstance(v, float) else v for k, v in info.items() if k != "first_four"})


if __name__ == "__main__":
    first_four()
