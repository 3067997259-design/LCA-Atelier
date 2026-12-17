"""One frontal rescue slot per seed, decided without seeing the other arms.

No reference photos and no point picking. A repair never invents an alternate
head. The result is counted only after a separate look at the complete portrait.
"""

import argparse
import shutil
import time

import cv2
import numpy as np
from PIL import Image
from ..common import verify
from .session import WORK, save, seal, utc, check, digest
from .plates import (
    pixel_sha,
    rgb,
    quant,
    rgba,
    feather,
    soften_inner,
    changes,
    get_guide,
    save_ora,
    diff_plate,
    thumbnail,
    grow,
)
from .graphs import lookup
from .ledger import mark_skip, journal
from .evidence import artifact
from .frontcheck import inspect, diagnostic
from .flat import PIN, marks


def barrette(base, frame):
    """Project only the clipped original barrette onto a plausible lock.
    The search follows the frontal hypothesis, not left/right in the crop."""
    d = frame["sep"]
    x, y = frame["mid"]
    art = rgb(base)
    r, g, b = art.astype(np.float32).transpose(2, 0, 1)
    hair = (r > 153) & (r >= g - 2) & (g >= b - 1) & (r - b > 7) & (r - b < 96) & (g > 118) & (r - g < 38)
    lines = cv2.Canny(art, 54, 134) > 0
    search = []
    for off_x in (0, -0.09, 0.09, -0.18):
        for off_y in (0, 0.105, 0.21, -0.1, 0.315):
            X = int(x + d * (0.76 + off_x))
            Y = int(y + d * (-1.035 + off_y))
            rx, ry = round(0.24 * d), round(0.23 * d)
            if not (rx < X < 1024 - rx and ry < Y < 1024 - ry):
                continue
            box = np.s_[Y - ry : Y + ry, X - rx : X + rx]
            fraction = float(hair[box].mean())
            edge = float(lines[box].mean())
            score = fraction + 0.15 * min(1, edge * 40) - 0.37 * abs(off_x) - 0.28 * abs(off_y)
            search.append((score, fraction, X, Y))
    if not search:
        return None
    score, fraction, X, Y = max(search, key=lambda r: r[0])
    if fraction < 0.30:
        return None
    # Transform only the actual marked gold strip and a narrow band of graphite.
    s = marks()
    mid = (s["barrette_top"] + s["barrette_end"]) * 0.5
    axis = s["barrette_end"] - s["barrette_top"]
    a = np.arctan2(0.31, 0.28) - np.arctan2(axis[1], axis[0])
    u = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]]) * (0.416 * d / np.linalg.norm(axis))
    m = np.column_stack((u, np.array([X, Y]) - u @ mid))
    flat = rgb(Image.open(WORK / "flat/flat.png"))
    keep = np.asarray(Image.open(WORK / "flat/labels.png")) == PIN
    paint = flat.astype(np.float32)
    # Select contour on the outline of the actual clip. No replacement of the head.
    mask = grow(keep, 1).astype(np.float32)
    contour = grow(keep, 1) & ~keep
    paint[contour] = 0.65 * paint[contour] + 0.35 * np.array([124, 81, 43])
    warped = cv2.warpAffine(paint, m, (1024, 1024), flags=cv2.INTER_CUBIC)
    alpha = feather(cv2.warpAffine(mask, m, (1024, 1024)), 0.76)
    return rgba(warped, alpha * 255), dict(
        x=X,
        y=Y,
        source="flat/original barrette",
        affine=m.tolist(),
        scale=float(d),
        support=fraction,
        score=score,
    )


def infer_expression(im, frame, body):
    """Only address strong binocular gaze or open mouth evidence."""
    x, y = frame["mid"]
    d = frame["sep"]
    luma = cv2.cvtColor(rgb(im), cv2.COLOR_RGB2GRAY)
    bias = []
    for c in frame["eyes"]:
        X, Y = c["x"], c["y"]
        left = int(max(0, X - 0.388 * d))
        top = int(max(0, Y - 0.305 * d))
        band = luma[top : int(Y + 0.08 * d), left : int(X + 0.388 * d)] < 123
        v, u = np.where(band)
        if u.size:
            bias.append((X - left - (np.percentile(u, 4) + np.percentile(u, 96)) * 0.5) / d)
    if len(bias) == 2 and abs(float(np.mean(bias))) > 0.104 and min(bias) * max(bias) > 0:
        return "gaze", dict(paired_bias=list(map(float, bias)))
    q = luma[
        int(y + 0.39 * d) : int(y + min(body["jaw"] - 0.12, 0.78) * d),
        int(x - 0.27 * d) : int(x + 0.27 * d),
    ]
    if q.size:
        covered = float((q < 127).mean())
        if covered > 0.092:
            return "expression", dict(mouth_dark_fraction=covered)
    return "", dict(note="no strong, safely localizable defect in the retained priorities")


def decision(im, summary):
    """Return a proposal and one edit mask or a specific refusal reason."""
    body = summary["body"]
    f = summary["frame"]
    if not body["usable"]:
        return None, "供体无法可靠保留整体关系，检查未过项为 " + ", ".join(body["problems"])
    pins = summary["detected"]
    right = [p for p in pins if p["side"] == "right"]
    x, y = f["mid"]
    d = f["sep"]
    blank = Image.new("RGBA", im.size)
    pin_layer = blank.copy()
    if len(pins) > 3:
        return None, "太多疑似金色发束，无法安全区分发卡与头发"
    if len(right) != 1 or len(pins) > 1:
        erase = np.zeros((1024, 1024), np.uint8)
        keep = max(right, key=lambda p: p["delta"] * p["purity"]) if right else None
        for p in pins:
            if p is not keep:
                cv2.fillConvexPoly(erase, np.array(p["points"], np.int32), 255)
        hole = grow(erase > 0, max(4, 0.047 * d))
        if hole.any():
            clean = cv2.inpaint(rgb(im), quant(hole * 255), max(4, 0.056 * d), cv2.INPAINT_TELEA)
        else:
            clean = rgb(im)
        extra = {}
        if not right:
            pin = barrette(im, f)
            if pin is None:
                return None, "没有可靠的右侧锁发位置"
            pin_layer, extra = pin
        guide = Image.alpha_composite(Image.fromarray(clean).convert("RGBA"), pin_layer)
        new = np.asarray(pin_layer.getchannel("A")) > 8
        area = grow(hole | new, round(0.133 * d) + 6)
        area[:] = area & (np.arange(1024)[:, None] < y - 0.153 * d)
        if keep:
            exc = np.zeros_like(erase)
            cv2.fillConvexPoly(exc, np.array(keep["points"], np.int32), 255)
            area &= ~grow(exc, 0.082 * d)
        if not area.any():
            return None, "发卡组找不到安全的局部编辑区"
        mode = "clip"
        diagnosis = dict(
            suspected="multiple"
            if len(pins) > 1
            else "wrong side"
            if pins
            else "undetected, risk of a false negative",
            reprojected=extra,
            erase_px=int(hole.sum()),
        )
    else:
        mode, diagnosis = infer_expression(im, f, body)
        if not mode:
            return None, "没有把握定位到需要补绘的发卡、视线或口眉问题"
        yy, xx = np.ogrid[:1024, :1024]
        relx = (xx - x) / d
        rely = (yy - y) / d
        area = ((np.abs(relx) - 0.49) / 0.444) ** 2 + ((rely + 0.08) / 0.44) ** 2 <= 1
        if mode == "expression":
            area |= (relx / 0.312) ** 2 + ((rely - 0.552) / 0.16) ** 2 < 1
        guide = im.copy()
    hard = quant(area * 255)
    alpha = quant(soften_inner(area, max(6, 0.044 * d)) * 255)
    mask = quant(feather(grow(area, 4), 3.6) * 255)
    info = dict(
        repair=mode,
        diagnosis=diagnosis,
        parent=pixel_sha(im),
        writable=int(area.sum()),
        final="same alpha cap as proposed, raw content; preserve all other pixels",
    )
    files = dict(
        base=guide.convert("RGB"),
        mask=Image.fromarray(mask),
        cap=Image.fromarray(hard),
        alpha=Image.fromarray(alpha),
        pin=pin_layer,
        original=im,
    )
    return (files, info), ""


def prepare(seed):
    t = time.monotonic()
    key = "A2-Q3-" + str(seed)
    q0 = lookup(key)["after"][0]
    check(
        not any(r.get("key") == key for r in journal() if r["phase"] in {"skip", "debit"}),
        "Already decided",
    )
    im = Image.open(artifact(q0)).convert("RGB")
    summary = inspect(im)
    proposed, why = decision(im, summary)
    d = WORK / "donors" / key
    d.mkdir(parents=True, exist_ok=False)
    for name in ("rescue", "frontcheck"):
        shutil.copyfile(WORK.parents[1] / "atelier/ab" / (name + ".py"), d / (name + ".py"))
    diagnostic(im, summary).save(d / "checks.png")
    if proposed:
        files, info = proposed
        get_guide([key], key, files, dict(**info, detector=summary))
    else:
        mark_skip(key, why)
    receipt = dict(
        parent=q0,
        sha256=digest(artifact(q0)),
        at=utc(),
        seconds=time.monotonic() - t,
        ready=bool(proposed),
        reason=why,
        info=proposed[1] if proposed else {},
        detector=summary,
    )
    save(d / "report.json", receipt)
    seal(d)
    print(key, receipt["ready"], why or receipt["info"]["repair"])


def assemble(key):
    """Composite exactly once within the prescribed support. The raw
    samples, no-op codec and guides remain individually viewable."""
    j = lookup(key)
    check(j["group"] == "A2", "Expected frontal job")
    t = time.monotonic()
    shot = artifact(key)
    out = WORK / "portraits" / key
    out.mkdir(parents=True, exist_ok=False)
    raw = Image.open(shot).convert("RGB")
    extra = {}
    if j["arm"] == "Q0":
        stack = [("direct visual prediction", raw)]
        cap = np.ones((1024, 1024), bool)
        base = raw
        donor = False
    else:
        donor = j["arm"] == "Q3"
        g = WORK / "guides" / (key if donor else "partial")
        verify(g)
        guide = Image.open(g / "base.png").convert("RGB")
        mask = np.array(Image.open(g / "mask.png").convert("L"))
        if donor:
            base = Image.open(g / "original.png").convert("RGB")
            check(pixel_sha(base) == pixel_sha(Image.open(artifact(j["after"][0]))), "Parent changed")
            cap = np.asarray(Image.open(g / "cap.png")) > 0
            alpha = np.asarray(Image.open(g / "alpha.png"))
        else:
            base = guide
            cap = mask > 0
            alpha = mask
        codec = Image.open(shot.parent / "codec_00001_.png").convert("RGB")
        stack = [
            ("parent" if donor else "partial proposal", base),
            ("submitted base", guide, False),
            ("proposed pixel support", rgba((55, 137, 166), mask), False),
            ("local prediction", rgba(rgb(raw), alpha)),
        ]
        diff_plate(guide, codec, 3.0).save(out / "codec-x3.png")
        extra.update(
            denoiser_outside_px=int((changes(codec, raw) & ~cap).sum()),
            codec_outside_px=int((changes(guide, codec) & ~cap).sum()),
            raw_outside_px=int((changes(base, raw) & ~cap).sum()),
            guide_pixel_sha=pixel_sha(guide),
        )
    final = save_ora(out, "portrait", stack)
    delta = changes(base, final)
    check(not (delta & ~cap).any(), "Outside portrait alpha cap")
    thumbnail(final).save(out / "thumbnail.png")
    if j["arm"] != "Q0":
        diff_plate(base, final, 3.0).save(out / "difference-x3.png")
    if donor:
        # Persistent clip as a visible diagnostic only. Not the scored answer.
        pin = Image.open(g / "pin.png").convert("RGBA")
        if pin.getbbox():
            alternative = Image.alpha_composite(final, pin)
            alternative.save(out / "add-pin-diagnostic.png")
            extra["overlay_is_unscored"] = True
    evaluated = inspect(final)
    diagnostic(final, evaluated).save(out / "checks.png")
    info = dict(
        at=utc(),
        seconds=time.monotonic() - t,
        raw_sha256=digest(shot),
        source_pixels=pixel_sha(base),
        sha256=pixel_sha(final),
        changed=int(delta.sum()),
        outside=int((delta & ~cap).sum()),
        detector=evaluated,
        **extra,
    )
    save(out / "report.json", info)
    shutil.copyfile(__file__, out / "source.py")
    seal(out)
    print(key, "complete")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["donor", "portrait"])
    p.add_argument("keys", nargs="+")
    a = p.parse_args()
    for key in a.keys:
        (prepare if a.action == "donor" else assemble)(key)
