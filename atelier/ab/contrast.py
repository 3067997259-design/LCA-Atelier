"""A2 mechanism check. Register the two actual requests for every seed.
All images and measurements are derived only after the visual decisions lock.
"""

from itertools import combinations
import shutil
import time

import numpy as np
from PIL import Image

from .blind import reveal
from .evidence import artifact, result
from .session import WORK, check, read, save, utc, seal, digest
from .plates import diff_plate, pixel_sha, rgb


def normal(job):
    key = job["tag"]
    graph = read(artifact(key).parents[1] / (key + ".api.json"))
    strength = graph["21"]["inputs"].pop("strength")
    graph["5"]["inputs"].pop("filename_prefix")
    return graph, strength


def scores(img, other, regions):
    v = abs(rgb(img).astype(np.int16) - rgb(other))
    a = v.max(axis=2)
    return {
        k: dict(
            area=int(mask.sum()),
            mean=float(v[mask].mean()),
            changed=int((a[mask] > 0).sum()),
            visible=int((a[mask] > 8).sum()),
            p90=float(np.percentile(a[mask], 90)),
        )
        for k, mask in regions.items()
    }


def compare(seed, regions, d):
    one, two = [f"A2-Q{x}-{seed}" for x in (1, 2)]
    f, g = map(result, [one, two])
    left, a = normal(f)
    right, b = normal(g)
    check(left == right and a == 0 and b == 1, "Q1 and Q2 requests differ in another way")
    paths = [artifact(k) for k in (one, two)]
    shots = [Image.open(p).convert("RGB") for p in paths]
    inputs = [digest(p.parent / "actual_mask_00001_.png") for p in paths]
    check(inputs[0] == inputs[1], "Actual edit masks differ")
    refs = {"before": f["audit"]["before"] == g["audit"]["before"]}
    control = {}
    for k in ["positive", "negative"]:
        first = f["audit"][k].copy()
        second = g["audit"][k].copy()
        pair = [v.pop("concat_latent_image") for v in (first, second)]
        refs[k] = first == second
        check(
            pair[0]["rms"] == 0 and pair[1]["rms"] > 0 and pair[0]["shape"] == pair[1]["shape"],
            "Control mismatch",
        )
        control[k] = pair
    check(control["positive"] == control["negative"], "Different control tensors")
    check(all(refs.values()), "Seed pair latent start or saved encodings differ")
    codec = [pixel_sha(Image.open(p.parent / "codec_00001_.png")) for p in paths]
    check(codec[0] == codec[1], "VAE round trips differ")
    diff_plate(*shots, factor=3.0).save(d / (str(seed) + "-x3.png"))
    return dict(
        fixed_inputs=refs,
        graph_only_control=True,
        strength=[a, b],
        control=control,
        mask=inputs[0],
        codec=codec[0],
        scores=scores(*shots, regions),
    )


def run():
    review = reveal("A2")
    t = time.monotonic()
    d = WORK / "a2-control"
    d.mkdir()
    shutil.copyfile(__file__, d / "source.py")
    lab = np.array(Image.open(WORK / "registration/region-id.png"))
    region = dict(
        all=np.ones_like(lab, bool),
        background=lab == 0,
        figure=lab > 0,
        skin=lab == 4,
        gold=lab == 7,
        hair=np.isin(lab, [2, 6]),
        bow=lab == 1,
    )
    out = {}
    seeds = [1729, 2718, 3141]
    for s in seeds:
        check(all(f"A2-Q{x}-{s}" in review for x in (1, 2)), "Incomplete pair")
        out[str(s)] = compare(s, region, d)
    between = {}
    for arm in ["Q0", "Q1", "Q2"]:
        changes_seed = {}
        for a, b in combinations(seeds, 2):
            seq = [Image.open(artifact(f"A2-{arm}-{s}")).convert("RGB") for s in (a, b)]
            changes_seed[str(a) + "-" + str(b)] = scores(*seq, region)
        between[arm] = changes_seed
    save(
        d / "measures.json",
        dict(
            at=utc(),
            time_s=time.monotonic() - t,
            pairs=out,
            between=between,
            scope="Absolute per-channel change of raw decodes on the original guide grid. >8 in any channel is a descriptive cut only. No automatic identity or aesthetic score.",
        ),
    )
    seal(d)
    print("pairs", [round(v["scores"]["figure"]["mean"], 2) for v in out.values()])
    print(
        "across seeds", {k: [round(z["figure"]["mean"], 2) for z in r.values()] for k, r in between.items()}
    )


if __name__ == "__main__":
    run()
