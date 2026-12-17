"""Geometric controls for stage 02B, separate from the manual scoring of MOSS images."""

from copy import deepcopy
from math import cos, sin, radians
from random import Random
from pathlib import Path
from .stage import sample, rect, object_boxes, local_xy
from .geometry import audit, propose_move, projected
from .prompting import expected_layout
from .common import new_run, verify, save, seal, digest

SEED = 260214
CANVASES = (
    (1024, 1024),
    (1200, 864),
    (832, 1152),
    (1024, 768),
    (768, 1024),
    (1536, 1024),
    (512, 512),
    (1280, 960),
)


def bases(n=128):
    """Draw inside independent conservative ranges; never resample based on test outcome."""
    rng = Random(SEED)
    for i in range(n):
        side = "left" if i % 2 else "right"
        s = sample(side)
        s["canvas"] = list(CANVASES[(i // 2) % len(CANVASES)])
        scale = min(s["canvas"]) / 1024
        cam = s["camera"]
        cam.update(
            tilt=rng.randint(0, 48),
            distance=rng.randint(895, 1030),
            focal_px=round(scale * rng.randint(1530, 1730)),
            shift_y=round(scale * rng.randint(-20, 36)),
        )
        b, m = s["book"], s["bookmark"]
        b.update(
            cy=rng.randint(184, 205),
            cx=b["cx"] + rng.randint(-4, 4),
            angle=rng.randint(-6, 6),
            w=rng.randint(268, 292),
            h=rng.randint(214, 237),
        )
        m.update(
            w=rng.randint(40, 46),
            h=rng.randint(152, 178),
            angle=b["angle"] + rng.randint(-4, 4),
            cx=m["cx"] + rng.randint(-3, 5),
            cy=rng.randint(184, 209),
        )
        m["hole"].update(x=m["w"] / 2 + rng.randint(-3, 3), y=rng.randint(13, 20), r=6)
        yield s


def controls(source):
    yield "positive", deepcopy(source), None, None

    def edit(field, **changes):
        s = deepcopy(source)
        s[field].update(changes)
        return s

    b = source["book"]
    m = source["bookmark"]
    yield "on-book", edit("bookmark", cx=b["cx"], cy=b["cy"]), None, "overlap"
    yield (
        "off-table",
        edit("bookmark", cx=source["desk"]["w"] if source["side"] == "right" else 0),
        None,
        "support",
    )
    yield (
        "other-side",
        dict(source, side="right" if source["side"] == "left" else "left"),
        None,
        "side",
    )
    yield "large", edit("bookmark", h=b["h"] + 25), None, "scale"
    yield "rotation", edit("bookmark", angle=b["angle"] + 30), None, "axis"
    yield "punch", edit("bookmark", hole=dict(m["hole"], x=3)), None, "hole"
    yield "crop", edit("camera", focal_px=4000, shift_y=500), None, "framing"
    # A uniformly rotated pair, 4 mm apart, guarantees separation below the required 8 mm.
    x, y = local_xy(
        b,
        (b["w"] + m["w"] / 2 + 4) if source["side"] == "right" else -m["w"] / 2 - 4,
        b["h"] / 2,
    )
    yield "touch", edit("bookmark", cx=x, cy=y, angle=b["angle"]), None, "gap"
    observed = {k: v for k, v in projected(source).items() if k in ("book", "bookmark")}
    x, y = observed["book"][2]
    observed["book"][2] = (x + 6, y - 4)
    yield "warp", deepcopy(source), observed, "perspective"


def separate_axis(book, mark):
    """Independent separating axes test; no polygon clipping or ray inversion."""
    for obj in (book, mark):
        for angle in (obj["angle"], obj["angle"] + 90):
            u, v = cos(radians(angle)), sin(radians(angle))
            first = [x * u + y * v for x, y in rect(book)]
            second = [x * u + y * v for x, y in rect(mark)]
            if min(first) >= max(second) or min(second) >= max(first):
                return True
    return False


def stress_cases(n=128):
    for i, s in enumerate(bases(n)):
        for key, scene, corner, want in controls(s):
            result = audit(scene, corner)
            signed = separate_axis(scene["book"], scene["bookmark"])
            corners = rect(scene["book"]) + rect(scene["bookmark"])
            supported = all(
                0 <= x <= scene["desk"]["w"] and 0 <= y <= scene["desk"]["h"]
                for x, y in corners
            )
            correct = result["ok"] if not want else want in result["violations"]
            correct = (
                correct
                and signed == result["checks"]["overlap"]
                and supported == result["checks"]["support"]
            )
            payload = dict(
                id=f"{i:03d}-{key}",
                scene=scene,
                observed=corner,
                want=want,
                correct=correct,
                checks=result["checks"],
            )
            if key == "positive" and result["ok"]:
                payload.update(boxes=object_boxes(scene), layout=expected_layout(scene))
            if key == "on-book":
                proposed = propose_move(scene)
                if proposed is not None:
                    expected = deepcopy(scene)
                    expected["bookmark"].update(
                        cx=proposed["bookmark"]["cx"], cy=proposed["bookmark"]["cy"]
                    )
                    if proposed != expected or not audit(proposed)["ok"]:
                        raise ValueError(
                            "Correction changed unrelated geometry or failed recheck"
                        )
                    payload["centre"] = [proposed["bookmark"][k] for k in ("cx", "cy")]
                else:
                    payload["centre"] = None
            yield payload


def summary(items):
    positives = [i for i in items if i["want"] is None]
    misplaced = [i for i in items if "centre" in i]
    return dict(
        seed=SEED,
        total=len(items),
        positive=len(positives),
        errors_injected=len(items) - len(positives),
        false_alarm=sum(not i["correct"] for i in positives),
        faults_missed=sum(not i["correct"] and i["want"] is not None for i in items),
        correct=sum(i["correct"] for i in items),
        move_attempts=len(misplaced),
        valid_moves=sum(i["centre"] is not None for i in misplaced),
        distinct_canvases=[
            list(c) for c in sorted(set(tuple(i["scene"]["canvas"]) for i in items))
        ],
        scope="Synthetic desk scenes only. One requested flag per intervention plus independent intersection/support checks.",
        source_sha256=digest(Path(__file__)),
    )


def stress(args):
    rows = list(stress_cases())
    stats = summary(rows)
    folder = new_run("02-geometry")
    save(folder / "cases.json", rows)
    save(folder / "results.json", stats)
    seal(folder)
    verify(folder)
    print(folder)
    print(stats)
    if stats["correct"] != len(rows) or stats["valid_moves"] != stats["move_attempts"]:
        raise SystemExit("Review checks or the proposed correction")


def options(commands):
    commands.add_parser("stress-desk").set_defaults(run=stress)
