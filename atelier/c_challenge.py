"""Extra, deterministic challenge cases with soft edges, off-axis paper and asymmetric light.
The fixed masks are scored as design data; the detector only receives RGB and declared side.
"""

from dataclasses import replace
from time import perf_counter
from PIL import Image, ImageFilter
import numpy as np

from .common import new_run, seal, verify, save
from .stage import sample
from .geometry import audit
from .desk import layers
from .canvas import render
from .paper_fix import solve
from .vessel import pair, audit3
from .tracer import field, measurements
from .c_stress import witness


def draw_case(scene, i, rng):
    w, h = scene["canvas"]
    im = (
        render((w, h), layers(scene))
        .convert("RGB")
        .filter(ImageFilter.GaussianBlur((0.35, 0.78, 1.18)[i % 3]))
    )
    x = np.arange(w, dtype=np.float32)[None, :]
    y = np.arange(h, dtype=np.float32)[:, None]
    illumination = (
        0.93
        + 0.10 * np.sin(x * 0.008 + y * 0.004 + i)
        - 0.10 * np.exp(-(((x - 0.25 * y - 170 - i * 24) / 35) ** 2))
    )
    pixels = np.asarray(im, dtype="float32") * illumination[:, :, None]
    jitter = rng.normal(0.0, (1.1, 2.4, 4.8)[(i // 3) % 3], (h, w, 1)).astype(
        np.float32
    )
    return Image.fromarray(np.clip(pixels + jitter + 0.5, 0, 255).astype("uint8"))


def angled_cases(n, seed=772816):
    rng = np.random.default_rng(seed)
    count = 0
    for i in range(n * 12):
        t = sample("left" if count % 2 else "right")
        t["camera"].update(
            tilt=int(rng.integers(0, 31)),
            focal_px=int(rng.integers(1575, 1730)),
            shift_y=int(rng.integers(-12, 39)),
        )
        t["bookmark"].update(
            cy=int(rng.integers(156, 241)), angle=float(rng.uniform(-9.5, 9.5))
        )
        t["bookmark"]["hole"].update(
            x=int(rng.integers(12, 32)), r=int(rng.integers(4, 7))
        )
        if not audit(t)["ok"]:
            continue
        from copy import deepcopy

        original = deepcopy(t)
        mode = ("aligned", "rotation", "translated", "hole")[count // 2 % 4]
        b = original["bookmark"]
        if mode == "rotation":
            b["angle"] = (-1 if b["angle"] > 0 else 1) * float(rng.uniform(8, 11.5))
        elif mode == "translated":
            b["cy"] += 38 if b["cy"] < 197 else -38
        elif mode == "hole":
            b["hole"]["x"] = 33 if b["hole"]["x"] < 22 else 11
        if not audit(original)["ok"]:
            continue
        yield count, t, original, mode, draw_case(original, count, rng)
        count += 1
        if count == n:
            return
    raise RuntimeError("Not enough valid frames")


def paper_challenge(n=24, seed=772816):
    results = []
    for i, target, orig, mode, src in angled_cases(n, seed):
        img, mask, r = solve(src, target)
        desired = "keep" if mode == "aligned" else "corrected"
        outside = int(
            (
                np.any(np.asarray(img) != np.asarray(src), axis=2)
                & (np.asarray(mask) == 0)
            ).sum()
        )
        changed = src.tobytes() != img.tobytes()
        if outside or (changed and r["decision"] != "corrected"):
            raise ValueError("Protected area changed")
        results.append(
            dict(
                i=i,
                goal=target,
                original=orig,
                mode=mode,
                first=r["first"],
                last=r["last"],
                expected=desired,
                decision=r["decision"],
                reason=r["reason"],
                mechanism=r["mechanism"],
                outside=outside,
                passed=desired == r["decision"],
                changed=r["changed"],
            )
        )
    return results


def viewpoints():
    rows = []
    rng = np.random.default_rng(492147)
    for i in range(220):
        s = replace(
            pair(int(rng.choice((-1, 1)))),
            elevation=float(rng.uniform(21, 65)),
            azimuth=float(rng.uniform(-48, 48)),
            focal=float(rng.uniform(1280, 1800)),
            distance=float(rng.uniform(380, 500)),
            level=float(rng.uniform(54, 81)),
            radius=float(rng.uniform(35, 48)),
            handle=float(rng.uniform(20, 42)),
            spoon_yaw=float(rng.uniform(-58, 73)),
            spoon_tip=float(rng.uniform(117, 148)),
        )
        info = audit3(s)
        if not info["ok"]:
            continue
        m = field(s, 155)
        independent = witness(s, m)
        stats = measurements(s, m)
        valid = (
            not independent["illegal_visible_metal"]
            and independent["max_projection_px"] < 1e-5
            and max(independent["surfaces"].values()) < 0.001
            and not stats["ordering_errors"]
        )
        rows.append(
            dict(
                scene=s.json(),
                physical=independent,
                occluded=stats["hidden_spoon"],
                visible=stats["visible_spoon"],
                liquid=stats["pixels"]["tea"],
                passed=valid,
            )
        )
        if len(rows) == 48:
            break
    if len(rows) != 48:
        raise ValueError("Insufficient legal projections")
    return rows


def main():
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--paper-seed", default=772816, type=int)
    args = parser.parse_args()
    t = perf_counter()
    rows = viewpoints()
    print("viewpoints", sum(x["passed"] for x in rows), flush=True)
    sheets = paper_challenge(seed=args.paper_seed)
    out = new_run("02c-challenge")
    save(out / "cameras.json", rows)
    save(out / "sheets.json", sheets)
    report = {
        "scope": "additional procedural challenge; no diffusion or human validation",
        "cameras": len(rows),
        "camera_passed": sum(bool(x["passed"]) for x in rows),
        "paper_seed": args.paper_seed,
        "paper": len(sheets),
        "paper_passed": sum(x["passed"] for x in sheets),
        "run_s": round(perf_counter() - t, 3),
    }
    save(out / "summary.json", report)
    seal(out)
    print(out.name, verify(out), report)
    print(
        [
            (r["i"], r["mode"], r["decision"], r["reason"])
            for r in sheets
            if not r["passed"]
        ]
    )


if __name__ == "__main__":
    main()
