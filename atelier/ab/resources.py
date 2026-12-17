"""Per-attempt resource accounts, and a paired time calculation.

Use independent process totals for a user's wait. Encoder precomputations
are separate shared sessions, never amortised differently between arms.
This module reads existing receipts and has no inference route.
"""

from datetime import datetime
import csv
import json
import math
import shutil
import statistics
import time

from .session import WORK, read, check, seal, save, utc, manifest, T0
from .ledger import finished, journal

STEMS = {"glance": "desk", "think": "front"}


def charge_history():
    events = journal()
    closed = {a["folder"]: a for a in events if a["phase"] == "closed"}

    def spans(m):
        if m not in closed:
            return None
        return closed[m]["total"]

    ready = finished()
    lines = []
    holds = []
    ret = []
    for row in events:
        if row["phase"] == "debit":
            origin = next(v for v in events if v["phase"] == "prepared" and v["attempt"] == row["attempt"])
            directory = origin["folder"]
            elapsed = spans(directory)
            p = WORK / "attempts" / directory
            if elapsed is None:
                continue
            worker = read(p / "summary.json")
            yes = row["key"] in ready and ready[row["key"]]["attempt"] == row["attempt"]
            packet = read(p / (row["key"] + ".result.json")) if yes else {}
            raw = packet.get("audit", {})
            latent = raw.get("masked_delta", {})
            outcome = dict(
                ordinal=row["ordinal"],
                key=row["key"],
                kind=row["kind"],
                sent=row["at"],
                acceptance=row["stamp"] - T0,
                folder=directory,
                wall=elapsed,
                job_s=packet.get("elapsed_s"),
                sampler_s=packet.get("sample_s"),
                decode_s=packet.get("vae_s"),
                pre_s=packet.get("pre_s"),
                rss_mib=packet.get("rss_peak_mib"),
                private_mib=packet.get("private_peak_mib"),
                gpu_mib=packet.get("nvml_peak_mib"),
                available=packet.get("available_min_mib"),
                commit=packet.get("commit_free_min_mib"),
                group_size=len(worker["jobs"]),
                latent_out=latent.get("outside"),
                latent_active=latent.get("active"),
                codec_out=raw.get("changed_outside_mask_vs_codec"),
                success=yes,
                image=packet.get("filename"),
                sha256=packet.get("sha256"),
                request=row["sha"],
                prompt_id=packet.get("job"),
                exit=worker["exitcode"],
            )
            lines.append(outcome)
        elif row["phase"] == "hold" or (row["phase"] == "preflight" and not row["machine"]["ready"]):
            holds.append(row)
        elif row["phase"] == "series_return" and row["exitcode"]:
            ret.append(row)
    return lines, holds, ret


def timing_by_edit(key, rows):
    q, kind, seed = key.split("-")
    guide = read(WORK / "edits-v3" / (q + "-" + kind) / "report.json")
    comp = read(WORK / "composites" / key / "receipt.json")
    entry = next(x for x in rows if x["key"] == key and x["success"])
    check(entry["group_size"] == 1, "One sampler worker per image")
    return dict(
        guide=guide["guide_s"],
        cold_worker=entry["wall"],
        composite=comp["elapsed_s"],
        paid_per_edit=guide["guide_s"] + entry["wall"] + comp["elapsed_s"],
        without_reuse=entry["wall"] + comp["elapsed_s"],
        modified=comp["edit_px"],
        outside=comp["outside_px"],
        raw_unmatched=comp["raw_outside_vs_codec_px"],
        task=q,
        arm=kind,
        seed=seed,
    )


def payback(cost, rows):
    """Only pairs with both arms accepted belong in the denominator."""
    usable = [r for r in rows if r["flat"] and r["layers"]]
    s = statistics.mean([r["gain"] for r in usable]) if usable else None
    count = math.ceil(cost / s) if s and s > 0 else None
    return dict(
        matched=len(usable),
        incremental_s=cost,
        net_s=s,
        break_even=count,
        inputs=[r["seed"] for r in usable],
    )


def time_of(s):
    return datetime.fromisoformat(s).timestamp() - T0


def paired(rows, allowed):
    groups = {}
    for task, stem in STEMS.items():
        costs = {}
        pairs = []
        for seed in ("1729", "2718"):
            k1, k2 = [f"{task}-{arm}-{seed}" for arm in ("flat", "layers")]
            f, layered = [timing_by_edit(k, rows) for k in (k1, k2)]
            costs[k1] = f
            costs[k2] = layered
            pairs.append(
                dict(
                    seed=seed,
                    flat=bool(allowed[k1]),
                    layers=bool(allowed[k2]),
                    gain=f["paid_per_edit"] - layered["paid_per_edit"],
                    prep_gain=f["guide"] - layered["guide"],
                    cold_gain=f["cold_worker"] - layered["cold_worker"],
                )
            )
        c = read(WORK / "library" / stem / "parent.json")["seconds"]
        groups[task] = dict(costs=costs, pairs=pairs, payback=payback(c, pairs))
    return groups


def peak(items, select):
    a = [i for i in items if i["kind"] == select]
    stats = {}
    for k, fn in [
        ("wall", statistics.median),
        ("rss_mib", max),
        ("private_mib", max),
        ("available", min),
        ("commit", min),
        ("gpu_mib", max),
    ]:
        b = [i[k] for i in a if i.get(k) is not None]
        if b and (select == "sample" or k != "wall"):
            stats[k] = fn(b)
    count = {r["folder"]: r["wall"] for r in a}
    stats.update(n=len(a), sessions=len(count), total=sum(count.values()))
    return stats


def write_csv(path, entries):
    with open(path, "x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(entries[0]))
        writer.writeheader()
        writer.writerows(entries)


def memory_floor():
    series = [
        json.loads(s) for s in (WORK / "machine.jsonl").read_text(encoding="utf8").splitlines() if s.strip()
    ]
    return dict(
        first=series[0],
        last=series[-1],
        measurements=len(series),
        minima={
            k: min(row[k] for row in series if k in row)
            for k in ("commit_KiB", "ram_KiB", "C_MiB", "D_MiB")
        },
    )


def export(allowed):
    d = WORK / "accounts"
    rows, holds, returns = charge_history()
    done = finished()
    skip = [x for x in journal() if x["phase"] == "skip"]
    pending = set(i["id"] for i in manifest()["jobs"]) - set(done) - {x["key"] for x in skip}
    check(not pending, "Incomplete sampler account")
    check(all(r["success"] for r in rows), "Needs retry/failed receipt accounting")
    # Some conditions have the same name as their group (glance, think).
    # They are encoder receipts and cannot have an artistic verdict.
    expected = {row["id"] for row in manifest()["jobs"] if row["group"] in STEMS}
    check(expected == set(allowed) and expected.issubset(done), "Missing paired verdict")
    compute = paired(rows, allowed)
    sample = peak(rows, "sample")
    enc = peak(rows, "encode")
    check(len(rows) == len([r for r in journal() if r["phase"] == "debit"]), "Open worker")
    pre = [e for e in journal() if e["phase"] == "worker"]
    check(len(pre) == sample["sessions"] + enc["sessions"], "Worker count")
    m = memory_floor()
    observer = read(WORK / "first-hour/inventory.json")
    prep = observer["material"]
    times = dict(
        flat=prep["original-ink flat"]["seconds"],
        draft_guide=prep["desk guide only"]["seconds"],
        A1raw=observer["ready"]["A1-color-1729"],
        A1three=prep["value"]["seconds"],
        portrait=observer["ready"]["A2-Q0-1729"],
        screen=observer["ready"]["A2-Q1-1729"],
        first_flat_edit=time_of(read(WORK / "composites/glance-flat-1729/receipt.json")["at"]),
        first_package_edit=time_of(read(WORK / "composites/glance-layers-1729/receipt.json")["at"]),
        first_undo=min(time_of(i["at"]) for i in read(WORK / "replay/seal-b.json")["toggles"]),
        last_worker=max(r["stamp"] - T0 for r in journal() if r["phase"] == "closed"),
        complete_set=None,
        author_confirmed=None,
    )
    d.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(__file__, d / "reference.py")
    payload = dict(
        at=utc(),
        t0=T0,
        elapsed=time.time() - T0,
        times=times,
        charges=rows,
        hold=holds,
        nonzero_return=returns,
        breakdown=compute,
        sample=sample,
        encode=enc,
        skipped=skip,
        observer=m,
        method="Trial measurements. Shared caches charged once separately. Per new edit sums CPU guide + worker cold wall + compositor. Repeats reused each guide, no duplicate CPU in actual totals.",
    )
    save(d / "account.json", payload)
    write_csv(d / "jobs.csv", rows)
    seal(d)
    print(sample, enc, times)
    return payload
