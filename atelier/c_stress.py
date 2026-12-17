"""Synthetic checks. Deliberately separate from MOSS first-sample evidence."""

from dataclasses import replace
from itertools import product
from time import perf_counter
import numpy as np
from PIL import Image, ImageDraw
from .common import new_run, seal, verify, save
from .vessel import audit3, project3, unproject3, parts, pair, propose3
from .tracer import (
    field,
    measurements,
    OUTER,
    RIM,
    TEA,
    SHAFT,
    LOOP,
    INNER,
    BOTTOM,
    BOWL,
)
from .experiments_c import paper_scene
from .desk import layers
from .canvas import render
from .paper_fix import solve, SIZE, polygon, paper_reference


def witness(s, m):
    """Reproject hit pixels. Compare to surface equations without reusing ray hits."""
    ii = m["id"]
    n = len(ii)
    y, x = np.nonzero(ii)
    uv = np.stack([x + 0.5, y + 0.5], axis=1)
    pos = unproject3(s, uv, m["depth"][y, x], n)
    screen, _ = project3(s, pos, n)
    back = float(np.max(abs(screen - uv)))
    p = parts(s)
    r = np.hypot(pos[:, 0] - p["cx"], pos[:, 1])
    z = pos[:, 2]
    labels = ii[y, x]

    def bound(kind, residual):
        return float(np.max(np.abs(residual[labels == kind]), initial=0.0))

    def tube(a, b, points):
        u = b - a
        k = np.clip((points - a) @ u / (u @ u), 0.0, 1.0)
        return np.linalg.norm(points - a - u * k[:, None], axis=1)

    loop_pts = pos[labels == LOOP]
    loop_err = (
        np.minimum.reduce(
            [tube(a, b, loop_pts) for a, b in zip(p["loop"], p["loop"][1:])]
        )
        - p["tube"]
    )
    shaft_err = tube(p["shaft_lo"], p["shaft_hi"], pos[labels == SHAFT]) - s.shaft
    bowl_err = (
        np.linalg.norm(
            (pos[labels == BOWL] - p["bowl"]) @ p["axes"].T / p["radii"], axis=1
        )
        - 1
    )
    residuals = dict(
        table=bound(1, z),
        wall=bound(OUTER, r - s.radius),
        inside=bound(INNER, r - p["inside"]),
        rim=bound(RIM, z - p["top"]),
        tea=bound(TEA, z - s.foot - s.level),
        floor=bound(BOTTOM, z - p["base"]),
        spoon=float(np.max(np.abs(shaft_err), initial=0.0)),
        ellipsoid_norm=float(np.max(np.abs(bowl_err), initial=0.0)),
        handle=float(np.max(np.abs(loop_err), initial=0.0)),
    )
    # A visible spoon surface must be in the cylindrical opening when below the rim.
    metal = (labels == SHAFT) | (labels == BOWL)
    buried = metal & (z < s.level + s.foot - 0.002)
    illegal = metal & (z < p["top"] - 0.001) & (r > p["inside"] + 0.002)
    return dict(
        max_projection_px=back,
        surfaces=residuals,
        illegal_visible_metal=int(np.count_nonzero(buried | illegal)),
    )


def geometry_suite():
    rows = []
    for side, elev, yaw, level, handle in product(
        (-1, 1), (24, 33, 53, 68), (-27, 0, 29), (0, 58, 72), (25, 36)
    ):
        s = replace(
            pair(side),
            elevation=elev,
            azimuth=yaw,
            level=level,
            handle=handle,
            focal=1350,
        )
        if not audit3(s)["ok"]:
            raise ValueError("Unexpected rejection")
        m = field(s, 128)
        stats = measurements(s, m)
        tests = witness(s, m)
        if (
            stats["ordering_errors"]
            or stats["normal_length_error"] > 1e-5
            or stats["visible_spoon"] + stats["hidden_spoon"] != stats["isolated_spoon"]
            or tests["illegal_visible_metal"]
            or tests["max_projection_px"] > 1e-4
            or max(tests["surfaces"].values()) > 0.001
        ):
            raise ValueError((s, tests))
        rows.append(
            dict(
                params=s.json(),
                evidence=tests,
                hidden=stats["hidden_spoon"],
                visible=stats["visible_spoon"],
                occlusion=stats["occluders"],
            )
        )
    faults = []
    for side, elev in product((-1, 1), (24, 33, 53, 68)):
        base = replace(pair(side), elevation=elev, focal=1350)
        for case, field_name, value, check in (
            ("hover", "foot", 6, "table"),
            ("sunk", "foot", -4, "table"),
            ("airborne", "spoon_lift", 12, "bottom"),
            ("pierce", "spoon_lift", -7, "rim_clear"),
            ("spill", "level", 94, "fill"),
            ("hidden-floor", "level", 3, "fill"),
            ("closed-loop", "handle", 9, "loop"),
            ("cut-frame", "focal", 2700, "framed"),
            ("unsupported", "board", 42, "table"),
            ("thin", "wall", 1.85, "wall"),
        ):
            s = replace(base, **{field_name: value})
            a = audit3(s)
            if a["checks"][check]:
                raise ValueError((case, s, a))
            suggestion = propose3(s)
            if suggestion and not audit3(suggestion)["ok"]:
                raise ValueError("Bad suggestion")
            faults.append(
                dict(
                    name=case,
                    expected=check,
                    found=True,
                    side=side,
                    elevation=elev,
                    suggested=bool(suggestion),
                )
            )
    return rows, faults


def paper_tests():
    rows = []
    for c in "PMER":
        s = paper_scene(c)
        t = paper_reference(s)
        base = render(SIZE, layers(s)).convert("RGB")
        h = tuple(np.rint(t["hole"]).astype(int))
        for typ in (
            "correct",
            "lost",
            "extra-hole",
            "extra-mark",
            "blank",
            "protected",
            "no-budget",
            "turned",
        ):
            pic = base.copy()
            protect = None
            if typ == "lost":
                pic.paste(
                    pic.getpixel((h[0], h[1] + 39)),
                    mask=Image.fromarray(polygon(t["corners"])),
                )
            if typ == "extra-hole":
                x, y = np.asarray(t["corners"]).mean(axis=0)
                ImageDraw.Draw(pic).ellipse(
                    (x - 10, y - 10, x + 10, y + 10), "#d18a42", "#48312b", width=2
                )
            if typ == "extra-mark":
                simple = Image.new("RGB", SIZE, "#e3c59c")
                d = ImageDraw.Draw(simple)
                for x in [726, 869] if t["side"] == "right" else [76, 219]:
                    d.rectangle((x, 358, x + 72, 659), "#dedbd5", "#554940", width=2)
                    d.ellipse((x + 28, 373, x + 44, 389), "#e3c59c", "#554940")
                pic = simple
            if typ == "blank":
                pic = Image.new("RGB", SIZE, "white")
            if typ in ("protected", "turned", "no-budget"):
                old = paper_scene(c)
                old["bookmark"]["angle"] = -8 if c in "PE" else 8
                pic = render(SIZE, layers(old)).convert("RGB")
                if typ == "protected":
                    protect = Image.fromarray(polygon(t["corners"]))
            original = pic.tobytes()
            out, area, r = solve(
                pic, s, protect, attempts=0 if typ == "no-budget" else 2
            )
            outside = np.any(np.asarray(out) != np.asarray(pic), axis=2) & (
                np.asarray(area) == 0
            )
            expected = (
                "keep"
                if typ == "correct"
                else "corrected"
                if typ == "turned"
                else "review"
            )
            passed = bool(
                r["decision"] == expected
                and not outside.any()
                and (expected == "corrected" or original == out.tobytes())
            )
            rows.append(
                dict(
                    scene=c,
                    case=typ,
                    expected=expected,
                    decision=r["decision"],
                    reason=r["reason"],
                    passed=passed,
                    protection_errors=int(outside.sum()),
                )
            )
    return rows


def exercise():
    t = perf_counter()
    items, negative = geometry_suite()
    print("geometry", len(items), len(negative), flush=True)
    sheets = paper_tests()
    print("paper", len(sheets), [x for x in sheets if not x["passed"]], flush=True)
    if not all(x["passed"] for x in sheets):
        raise ValueError("Review unexpected decisions")
    folder = new_run("02c-stress")
    save(folder / "legal.json", items)
    save(folder / "faults.json", negative)
    save(folder / "paper.json", sheets)
    save(
        folder / "summary.json",
        dict(
            valid=len(items),
            invalid=len(negative),
            proposals=sum(v["suggested"] for v in negative),
            paper=len(sheets),
            elapsed_s=round(perf_counter() - t, 3),
            max_surface=max(max(x["evidence"]["surfaces"].values()) for x in items),
            max_projection_px=max(x["evidence"]["max_projection_px"] for x in items),
        ),
    )
    seal(folder)
    print(folder.name, verify(folder))


if __name__ == "__main__":
    exercise()
