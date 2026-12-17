"""Counts from the sealed development reads. The route decision is distinct
from adoption. Never infer a judgement from how many pixels were edited.
"""

import shutil

from .blind import reveal, select
from .session import WORK, read, utc, save, seal

TARGET = {"glance": "抬眼", "think": "思考", "eyes": "看书", "relief": "释然", "insert": "夹入"}


def allowed_motion(g, n, outside):
    return bool(n["action"] == TARGET[g] and n["preserve"] and n["clear"] and outside == 0)


def main_b():
    correct = {}
    details = {}
    for group in ("glance", "think"):
        for k, n in reveal(group).items():
            if k.startswith("control/"):
                continue
            proof = read(WORK / "composites" / k / "receipt.json")
            correct[k] = allowed_motion(group, n, proof["outside_px"])
            details[k] = dict(
                clear=n["clear"],
                preserved=n["preserve"],
                reported=n["action"],
                expected=TARGET[group],
                outside=proof["outside_px"],
            )
    return correct, details


def front():
    choices = reveal("A2")
    seedset = (1729, 2718, 3141)
    results = {}
    for arm in ("Q0", "Q1", "Q2", "Q3"):
        m = {seed: choices.get(f"A2-{arm}-{seed}") for seed in seedset}
        good = [seed for seed, verdict in m.items() if verdict and verdict["continue"]]
        ok = [seed for seed, verdict in m.items() if verdict and verdict["gate"] == "pass"]
        shown = [seed for seed, verdict in m.items() if verdict]
        before = results.get("Q0", {"seeds": []})["seeds"]
        results[arm] = dict(
            seeds=good,
            ok=ok,
            n=len(good),
            seen=shown,
            rescue=[] if arm == "Q0" else [s for s in good if s not in before],
            lost=[] if arm == "Q0" else [s for s in before if s in shown and s not in good],
        )
    rescued = set(x for r in results.values() for x in r["rescue"])
    any_seed = rescued | set(results["Q0"]["seeds"])
    p, kind, _ = select()
    return dict(
        arms=results,
        distinct=sorted(any_seed),
        rescued=sorted(rescued),
        expand_hypothesis=len(any_seed) >= 2 and bool(rescued),
        chosen=p,
        kind=kind,
    )


def totals():
    usable, details = main_b()
    a = front()
    proc = {}
    for name in ("eyes", "relief", "insert"):
        status = {}
        for k, row in reveal(name).items():
            if k.startswith("control/"):
                continue
            path = WORK / ("scene-results" if name == "insert" else "transfer") / k / "report.json"
            metrics = read(path) if path.exists() else {}
            outside = 0 if name == "insert" else metrics["outside"]
            status[k] = allowed_motion(name, row, outside)
        proc[name] = status
    d = WORK / "verdict"
    d.mkdir()
    shutil.copyfile(__file__, d / "procedure.py")
    result = dict(at=utc(), a=a, b=usable, detail=details, extension=proc, author=None, independent=False)
    save(d / "screening.json", result)
    seal(d)
    print(a, usable, proc)
    return result


if __name__ == "__main__":
    totals()
