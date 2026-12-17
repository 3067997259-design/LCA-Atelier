"""Read-only test of the stability of a proposed stroke, before any sampler.

Every strong fragment pixel of the selected guide is assigned to the triangle
which contributed the largest ink alpha in the actual rasterizer. If several
triangles tie it is reported and not treated as a unique match. We transport
the *same* barycentric location across the other two already frozen fits. Thus
nearby but unrelated ink cannot rescue a correspondence. This measures
sensitivity to yaw hypotheses only. It does not solve the out-of-plane angle,
occlusion, or correspondence to a newly generated head.
"""

import argparse
import itertools
import shutil
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from ..common import seal, verify
from .session import WORK, check, scoped, save, source, utc, digest
from .inheritance import setup
from .register import ANCHOR, SIZE, STEP, marks, fit, mesh, paper_draft, feather


def check_bounds(mask, keep, solve):
    """Require nonempty pixel sets and exact endpoints for a hard paste.

    White means take the new image, black means keep the source. The region
    between the declared sets can remain feathered. Locality during generation
    and correctness of either input must be checked separately.
    """
    check(mask.ndim == 2 and mask.dtype == np.uint8, "Expected a single 8-bit plane")
    for label, support in [("keep", keep), ("solve", solve)]:
        check(
            support.shape == mask.shape and support.dtype == bool, label + " must be a same-size binary set"
        )
        check(support.any(), label + " cannot be empty")
    check(not (keep & solve).any(), "The same pixel was claimed twice")
    exposed = int(np.count_nonzero(mask[keep]))
    constrained = int(np.count_nonzero(mask[solve] != 255))
    return dict(
        requested_fixed=int(keep.sum()),
        exposed=exposed,
        requested_replacement=int(solve.sum()),
        constrained=constrained,
        eligible=not exposed and not constrained,
    )


def contract(mask, keep, solve):
    def get(p):
        with Image.open(p) as f:
            check(f.mode in ("1", "L"), "Use opaque grayscale PNGs")
            return np.asarray(f.convert("L"))

    def binary(p):
        u = get(p)
        check(np.isin(u, (0, 255)).all(), "Declare regions using black and white only")
        return u == 255

    return check_bounds(get(mask), binary(keep), binary(solve))


def transport(query, domain, destinations):
    """Input is N × 2; output for each query is one position per triangle."""
    query = np.asarray(query, dtype=np.float64)
    domain = np.asarray(domain, dtype=np.float64)
    destinations = np.asarray(destinations, dtype=np.float64)
    check(query.ndim == 2 and query.shape[1] == 2 and len(query), "Empty coordinates")
    check(
        domain.shape == (3, 2) and destinations.ndim == 3 and destinations.shape[1:] == (3, 2),
        "Bad triangles",
    )
    check(all(np.isfinite(m).all() for m in [query, domain, destinations]), "Non-finite point")
    matrix = np.c_[domain, np.ones(3)]
    check(abs(np.linalg.det(matrix)) > 1e-8, "Collinear vertices")
    barycentric = np.linalg.solve(matrix.T, np.c_[query, np.ones(len(query))].T).T
    return np.einsum("ni,kij->nkj", barycentric, destinations), barycentric


def diameter(points):
    check(points.ndim == 3 and points.shape[1] >= 2 and points.shape[2] == 2, "Need a set of locations")
    return np.maximum.reduce(
        [np.linalg.norm(a - b, axis=1) for a, b in itertools.combinations(points.transpose(1, 0, 2), 2)]
    )


def vertices(hypothesis, labels):
    # Same floating-point order as register.mesh and the OpenCV triangle list.
    return (np.array([hypothesis["frontal"][k] for k in labels], np.float32) * STEP + ANCHOR).astype(
        np.float32
    )


def ownership(p, chosen, tri, drawn):
    original = np.array(Image.open(source("ink")).getchannel("A"))
    top = np.zeros((SIZE, SIZE), np.uint8)
    count = np.zeros_like(top)
    owner = np.full(top.shape, -1, np.int16)
    for i, info in enumerate(tri):
        if not info["accepted"]:
            continue
        labels = info["landmarks"]
        uv = np.array([p[k] for k in labels], np.float32)
        xy = vertices(chosen, labels)
        affine = cv2.getAffineTransform(uv, xy)
        x, y, w, h = cv2.boundingRect(xy)
        patch = np.zeros((h, w), np.uint8)
        cv2.fillConvexPoly(patch, np.rint(xy).astype(np.int32) - [x, y], 1)
        affine[:, 2] -= [x, y]
        value = cv2.warpAffine(original, affine, (w, h), flags=cv2.INTER_LINEAR) * patch
        coords = np.s_[y : y + h, x : x + w]
        upgrade = value > top[coords]
        ties = (value == top[coords]) & (value > 0)
        count[coords][upgrade] = 1
        count[coords][ties] += 1
        owner[coords][upgrade] = i
        top[coords][upgrade] = value[upgrade]
    check(np.array_equal(top, drawn), "Did not recover the original affine maximum")
    return owner, count


def support(p, sol):
    ink, trust, _, tri = mesh(p, sol)
    reg, _, _, x, y, _ = paper_draft(sol)
    lips = (np.abs(x) < 0.19) & (np.abs(y - sol["frontal"]["lips"][1]) < 0.082)
    accepted = (x > -0.25) & (x < 0.97) & (y > -0.50) & (y < 0.39)
    accepted |= lips
    accepted |= (x > 0.07) & (x < 0.46) & (y > -0.92) & (y < -0.35)
    accepted &= (reg > 0) & (trust > 0)
    strong = feather(accepted, 3) * ink / 255 > 0.2
    group = np.zeros_like(ink)
    group[strong] = 1
    group[strong & lips] = 2
    group[strong & (np.abs(x) < 0.96) & (np.abs(y) < 0.34)] = 3
    return dict(ink=ink, tri=tri, group=group)


def track(p, chosen, fits, states):
    selected = states[chosen["yaw"]]
    owner, count = ownership(p, chosen, selected["tri"], selected["ink"])
    y, x = np.where(selected["group"] != 0)
    identity = owner[y, x]
    check((identity >= 0).all(), "Unknown source triangle")
    same_tri = np.ones(len(x), bool)
    interior = np.ones(len(x), bool)
    positions = np.empty((len(x), len(fits), 2), float)
    for k in np.unique(identity):
        labels = selected["tri"][k]["landmarks"]
        keys = frozenset(labels)
        region = identity == k
        for h in fits:
            known = any(
                t["accepted"] and frozenset(t["landmarks"]) == keys for t in states[h["yaw"]]["tri"]
            )
            same_tri[region] &= known
        targets = [vertices(h, labels) for h in fits]
        positions[region], weights = transport(
            np.c_[x[region], y[region]], vertices(chosen, labels), targets
        )
        interior[region] = weights.min(axis=1) >= -1e-8
    keep = np.rint(positions).astype(int)
    check(keep.min() >= 0 and keep.max() < SIZE, "Outside raster")
    source_index = [f["yaw"] for f in fits].index(chosen["yaw"])
    error = np.max(np.abs(positions[:, source_index] - np.c_[x, y]))
    check(error < 1e-6, "Self-projection failed")
    groups = np.stack(
        [states[h["yaw"]]["group"][keep[:, i, 1], keep[:, i, 0]] for i, h in enumerate(fits)], axis=1
    )
    group = selected["group"][y, x]
    unique = count[y, x] == 1
    persist = (groups == group[:, None]).all(axis=1)
    return dict(
        spread=diameter(positions),
        points=positions,
        region=group,
        unique=unique,
        interior=interior,
        common=same_tri,
        covered=persist,
        eligible=unique & interior & same_tri & persist,
        same_view_error=float(error),
        x=x,
        y=y,
    )


def summarize(a, subset):
    d = a["spread"][subset]
    ok = a["eligible"][subset]
    check(d.size, "No sample in region")
    return dict(
        n=len(d),
        median=float(np.median(d)),
        q90=float(np.quantile(d, 0.90)),
        max=float(d.max()),
        ties=int((~a["unique"][subset]).sum()),
        exterior=int((~a["interior"][subset]).sum()),
        triangle_changed=int((~a["common"][subset]).sum()),
        support_changed=int((~a["covered"][subset]).sum()),
        eligible_before_spread=int(ok.sum()),
        counts={
            str(k): dict(positional=int((d <= k).sum()), conservative=int(((d <= k) & ok).sum()))
            for k in (1, 2, 4, 8)
        },
    )


def follow(a, subset, anchors):
    """Translate each fit by one existing landmark, without fitting to the ink."""
    centered = a["points"] - np.asarray(anchors)[None, ...]
    return summarize({**a, "spread": diameter(centered)}, subset)


def run(name):
    started = time.monotonic()
    d = scoped(WORK / "review", name)
    d.mkdir(exist_ok=False)
    verify(WORK / "review/support-02")
    mask, regions, *_ = setup()
    p = marks()
    chosen, choices = fit(p)
    fits = choices["hypotheses"]
    check([v["yaw"] for v in fits] == [20, 30, 40], "Check frozen angles")
    states = {h["yaw"]: support(p, h) for h in fits}
    baseline = states[chosen["yaw"]]["group"]
    check(
        np.array_equal(baseline > 0, regions["strong"])
        and np.array_equal(baseline == 3, regions["strong_eyes"]),
        "Different source",
    )
    a = track(p, chosen, fits, states)
    group = a["region"]
    selections = {
        "all": group > 0,
        "eyes_window": group == 3,
        "outside": group != 3,
        "lips_window": group == 2,
        "other": group == 1,
    }
    counts = {k: summarize(a, v) for k, v in selections.items()}
    offsets = {}
    for name0, label in [("lips_window", "lips"), ("eyes_window", "L_lash"), ("eyes_window", "L_iris")]:
        anchors = [vertices(h, [label])[0] for h in fits]
        after = follow(a, selections[name0], anchors)
        offsets[label] = dict(window=name0, anchors=np.array(anchors).tolist(), relative=after)
    rules = check_bounds(mask, (baseline > 0) & (baseline != 3), regions["eyes_window"])
    check(not rules["eligible"], "Expected the wide mask to fail a hard-lock request")
    save(
        d / "report.json",
        dict(
            at=utc(),
            seconds=round(time.monotonic() - started, 4),
            yaw=[v["yaw"] for v in fits],
            base=chosen["yaw"],
            loss=[v["loss"] for v in fits],
            counts=counts,
            relative=offsets,
            relative_definition="Subtract one pre-existing landmark per hypothesis, no refit. Example of translation sensitivity only. Each reference may itself be biased.",
            self_projection=a["same_view_error"],
            policy_example=rules,
            mask_sha=digest(WORK / "guides/partial/mask.png"),
            unit="1024px canvas. Max Euclidean distance over all pairs of yaw hypotheses, same triangle coordinates.",
            definition="Starting with strong pixels of the chosen yaw. Conservative count requires one winning triangle, nonnegative barycentric weights, accepted triangle in all 3 fits, and a strong pixel in the same window at the nearest sample in each fit. Failure counts may overlap.",
            limitation="Post-scoring sensitivity diagnostic, not accuracy, visibility, proof of correspondence to any output, or a claim of an actual hard-lock run. Labels denote rectangular windows, not semantic segmentation.",
        ),
    )
    shutil.copyfile(__file__, d / "source.py")
    seal(d)
    print(rules)
    for k, row in counts.items():
        print(
            k,
            row["n"],
            [round(row[m], 2) for m in ("median", "q90", "max")],
            [v["conservative"] for v in row["counts"].values()],
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(required=True, dest="mode")
    trial = sub.add_parser("review")
    trial.add_argument("name")
    check_mask = sub.add_parser("mask")
    for f in ("mask", "keep", "solve"):
        check_mask.add_argument(f, type=Path)
    args = parser.parse_args()
    if args.mode == "review":
        run(args.name)
    else:
        result = contract(args.mask, args.keep, args.solve)
        print(result)
        raise SystemExit(0 if result["eligible"] else 1)
