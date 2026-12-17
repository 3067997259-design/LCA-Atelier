"""Read bounded safetensors diagnostics without a second Torch process."""

import hashlib
import json
from pathlib import Path
import struct

import numpy as np
from PIL import Image

from .session import check


def arrays(path):
    path = Path(path)
    check(8 < path.stat().st_size < 100 * 1024**2, "Unexpected tensor size")
    with path.open("rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        check(n < 1024**2, "Header limit")
        head = json.loads(f.read(n))
        for k, meta in head.items():
            if k == "__metadata__":
                continue
            a, b = meta["data_offsets"]
            f.seek(n + 8 + a)
            buf = f.read(b - a)
            kind = meta["dtype"]
            dtype = {
                "BF16": "<u2",
                "F16": "<f2",
                "F32": "<f4",
                "F64": "<f8",
                "I64": "<i8",
                "I32": "<i4",
                "BOOL": "?",
                "U8": "B",
            }[kind]
            data = np.frombuffer(buf, dtype=dtype).reshape(meta["shape"])
            if kind == "BF16":
                data = (data.astype("<u4") << 16).view("<f4")
            check(np.isfinite(data).all(), "Non-finite tensor: " + k)
            yield k, kind, hashlib.sha256(buf).hexdigest(), data


def report(path):
    d = {}
    for k, kind, h, a in arrays(path):
        d[k] = dict(
            sha256=h,
            dtype=kind,
            shape=a.shape,
            min=float(a.min()) if a.size else None,
            max=float(a.max()) if a.size else None,
            rms=float(np.sqrt(np.mean(np.square(a, dtype=np.float64)))) if a.size else None,
        )
    return d


def array(path, name):
    return next(a for k, _, _, a in arrays(path) if k == name).astype(np.float32)


def sample_audit(out, graph, cache, filename):
    folder = out / "output"
    r = {}
    for label, key in (("positive", "6"), ("negative", "7")):
        src = cache / "output" / graph[key]["inputs"]["conditioning_name"]
        loaded = folder / ("reloaded_" + label + "_00001_.safetensors")
        before, after = report(src), report(loaded)
        check(all(after.get(k) == v for k, v in before.items()), "Encoder cache did not round-trip")
        check(
            set(after) - set(before) == ({"concat_latent_image"} if "21" in graph else set()),
            "Extra tensors differ",
        )
        r[label] = after
    if "21" in graph:
        maps = r["positive"]["concat_latent_image"]
        check(maps == r["negative"]["concat_latent_image"], "Different positive/negative controls")
        check((maps["rms"] > 1e-7) == (graph["21"]["inputs"]["strength"] > 0), "Map signal")
    for name in ("before", "after"):
        r[name] = report(folder / (name + "_00001_.latent"))["latent_tensor"]
    check(r["after"]["rms"] > 1e-6, "Latents collapsed")
    x = np.asarray(Image.open(folder / filename).convert("RGB"))
    check(float(x.std()) > 1.0, "Nearly constant decoded output")
    r["pixel_std"] = float(x.std())
    if "17" in graph:
        mask = np.asarray(Image.open(out / "input/mask.png").convert("L"))
        actual = np.asarray(Image.open(folder / "actual_mask_00001_.png").convert("L"))
        check(np.max(np.abs(mask.astype(int) - actual)) <= 1, "Incorrect noise mask channel or polarity")
        codec = np.asarray(Image.open(folder / "codec_00001_.png").convert("RGB"))
        r["changed_outside_mask_vs_codec"] = int((np.any(x != codec, axis=2) & (mask == 0)).sum())
        a, b = [array(folder / (name + "_00001_.latent"), "latent_tensor") for name in ("before", "after")]
        d = np.abs(a - b).reshape(-1, *a.shape[-2:]).mean(axis=0)
        m = np.asarray(Image.fromarray(mask).resize(d.shape[::-1], Image.Resampling.BOX))
        check((m == 0).any() and (m > 128).any(), "Mask lost at latent resolution")
        r["masked_delta"] = dict(
            inside=float(d[m > 128].mean()),
            outside=float(d[m == 0].mean()),
            active=int((m > 128).sum()),
            shape=m.shape,
        )
    return r
