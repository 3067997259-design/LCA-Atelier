"""Deterministic offline panel simulation. A seat receives only anonymous rasters."""
from __future__ import annotations

from PIL import Image, ImageStat
import random
import secrets
import statistics

from .common import check, digest, uid


def _metrics(image):
    small = image.resize((128, 80), Image.Resampling.BOX)
    lum = ImageStat.Stat(small.convert("L"))
    saturation = ImageStat.Stat(small.convert("HSV").getchannel(1))
    return round(lum.mean[0]), round(lum.stddev[0]), round(saturation.mean[0])


def _seat(number, profile, exhibits):
    """Inputs deliberately exclude model, prompt, execution order, prior scores and producer name."""
    rows = []
    for alias, pixels in exhibits:
        light, spread, color = _metrics(pixels)
        targets = ((153, 68, 101), (142, 57, 121), (168, 75, 85))[number]
        weights = [0.32, 0.28, 0.4]
        if profile == "light":
            weights = [0.65, 0.25, 0.10]
        if profile == "color":
            weights = [0.15, 0.10, 0.75]
        diffs = [abs(v - t) for v, t in zip((light, spread, color), targets)]
        distance = sum(w * d for w, d in zip(weights, diffs))
        score = round(max(0, 98 - distance * 0.91), 1)
        words = ("平均明度", "明暗反差", "平均饱和度")
        best = min(range(3), key=lambda i: diffs[i])
        worst = max(range(3), key=lambda i: diffs[i] * weights[i])
        rows.append({"alias": alias, "score": score,
                     "reason": f"{words[best]}最接近本席目标，偏差 {diffs[best]}",
                     "concern": f"{words[worst]}影响最大，偏离目标 {diffs[worst]}",
                     "metrics": [light, spread, color], "targets": list(targets)})
    return rows


def judge(archive, batch, profile, run, job, node):
    count = len(batch["items"])
    check(1 <= count <= 4, "评审需要 1 至 4 张有序候选", "invalid_batch")
    images = [archive.get(record).convert("RGB") for record in batch["items"]]
    ballots = []
    ordering = list(range(count))
    rng = random.SystemRandom()
    rng.shuffle(ordering)
    for j in range(3):
        # Balanced rotations after a fresh shuffle. Never give a seat filenames or metadata.
        order = ordering[j % count:] + ordering[:j % count]
        mapping = {secrets.token_hex(6): i for i in order}
        blind = [(a, Image.frombytes("RGB", images[k].size, images[k].tobytes())) for a, k in mapping.items()]
        votes = _seat(j, profile, blind)
        ballots.append(dict(seat=j + 1, assignments=mapping, rows=votes))
    return {"kind": "ballots", "id": uid(), "run": run, "job": job, "node": node,
            "batch": batch, "batchHash": digest(batch), "profile": profile, "panel": ballots}


def aggregate(tickets, rule, threshold):
    batch = tickets["batch"]
    count = len(batch["items"])
    check(tickets["batchHash"] == digest(batch) and len(tickets["panel"]) == 3,
          "票据未绑定这批原图", "bad_votes", 409)
    by_candidate = [[] for _ in range(count)]
    for idx, seat in enumerate(tickets["panel"]):
        lookup = seat["assignments"]
        check(seat["seat"] == idx + 1 and sorted(lookup.values()) == list(range(count)) and
              sorted(r["alias"] for r in seat["rows"]) == sorted(lookup), "票据顺序或匿名映射缺失", "bad_votes", 409)
        for vote in seat["rows"]:
            by_candidate[lookup[vote["alias"]]].append(vote)
    reduce_scores = {"mean": statistics.mean, "median": statistics.median, "floor": min}[rule]
    results = []
    for index, votes in enumerate(by_candidate):
        score = round(reduce_scores(v["score"] for v in votes), 2)
        results.append({"index": index + 1, "score": score, "reason": max(votes, key=lambda v: v["score"])["reason"],
                        "concern": min(votes, key=lambda v: v["score"])["concern"]})
    top = max(r["score"] for r in results)
    winner = next(r["index"] for r in results if r["score"] == top) if top >= threshold else None
    for r in results:
        if winner == r["index"]:
            reason = f'入选 · {top:g} 分达到门槛。同分时按原始顺序。{r["reason"]}'
        elif r["score"] < threshold:
            reason = f'未达 {threshold} 分门槛。{r["concern"]}'
        elif r["score"] == top:
            reason = f'同分时序号靠后。{r["concern"]}'
        else:
            reason = f'比首选低 {top - r["score"]:.2f} 分。{r["concern"]}'
        r["decision"] = reason
    return {"winner": winner, "results": results, "rule": rule, "threshold": threshold,
            "ticketsHash": digest(tickets), "batch": batch["id"]}
