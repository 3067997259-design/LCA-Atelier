"""Read only flat RGBA frames and anonymous row/column indices from stdin.

Nothing from the trial (layer names, prompts, coordinates, expected hashes or
other versions) is imported. Predictions are digests, never picture files.
"""

from collections import deque
import hashlib
import itertools
import json
import math
import os
import sys
import time
import zlib

import numpy as np


def require(ok, why):
    if not ok:
        raise ValueError(why)


def route(edges, target):
    """Bipartite graph. A signed sum along an odd path cancels the other parts."""
    adjacency = {}
    for e, m in edges:
        u, v = (0, e), (1, m)
        adjacency.setdefault(u, []).append((v, (e, m)))
        adjacency.setdefault(v, []).append((u, (e, m)))
    q = deque([((0, target[0]), [])])
    seen = set()
    while q:
        v, seq = q.popleft()
        if v == (1, target[1]):
            return seq
        if v in seen:
            continue
        seen.add(v)
        q.extend((u, seq + [edge]) for u, edge in adjacency.get(v, ()) if u not in seen)
    return []


def pixels(a):
    return hashlib.sha256(a).hexdigest()


def bounds(mask, extend=0.0):
    y, x = np.where(mask)
    if not len(x):
        return None
    a, b, c, d = int(x.min()), int(y.min()), int(x.max() + 1), int(y.max() + 1)
    pad = math.ceil(extend * max(c - a, d - b))
    return max(a - pad, 0), max(b - pad, 0), min(c + pad, mask.shape[1]), min(d + pad, mask.shape[0])


def coverage(flat):
    """Difference sites for each axis measured while the other stays fixed."""
    h, w = next(iter(flat.values())).shape[:2]
    masks = [np.zeros((h, w), bool) for _ in range(2)]
    for a, b in itertools.combinations(flat, 2):
        for index in (0, 1):
            if a[1 - index] == b[1 - index]:
                masks[index] |= np.any(flat[a] != flat[b], axis=2)
    return masks


def alternating(flat, seq):
    if not seq:
        return None
    require(len(seq) % 2 == 1 and len(seq) <= 31, "Invalid path")
    out = flat[seq[0]].astype(np.int16)
    for i, key in enumerate(seq[1:]):
        if i % 2 == 0:
            out -= flat[key]
        else:
            out += flat[key]
    if out.min() < 0 or out.max() > 255:
        return None
    return out.astype(np.uint8)


def estimate(flat, target, support):
    require(target not in flat, "Held-out code was supplied")
    same_row = next((k for k in flat if k[0] == target[0]), None)
    same_col = next((k for k in flat if k[1] == target[1]), None)
    row = dict(
        present=[same_row is not None, same_col is not None], path=None, tight=None, room=None, links=0
    )
    if same_row is None or same_col is None:
        return row
    seq = route(flat, target)
    combined = alternating(flat, seq)
    row.update(links=len(seq), path=None if combined is None else pixels(combined))
    if support.any():
        left = flat[same_row].copy()
        right = flat[same_col]
        left[support] = right[support]
        row["tight"] = pixels(left)
        x, y, u, v = bounds(support, 0.25)
        left[y:v, x:u] = right[y:v, x:u]
        row["room"] = pixels(left)
    return row


def differences(flat):
    """Data size for two lossless systems on just the named states.
    Frames of a single plate are already on one canvas. Excludes indexing.
    """
    first = next(iter(flat.values()))
    whole = edits = 0
    for item in flat.values():
        complete = len(zlib.compress(item, 1))
        whole += complete
        patch = np.bitwise_xor(item, first)
        coded = zlib.compress(patch, 1)
        require(zlib.decompress(coded) == patch.tobytes(), "Invalid compression")
        edits += complete if item is first else len(coded)
    return {"full_zlib": whole, "base_xor_zlib": edits}


def evaluate(flat, shape):
    rows, cols = shape
    target = set(itertools.product(range(rows), range(cols)))
    require(set(flat) < target, "Unexpected or complete grid")
    occupied = {v.shape for v in flat.values()}
    require(
        len(occupied) == 1 and all(v.dtype == np.uint8 and v.shape[2:] == (4,) for v in flat.values()),
        "Bad pictures",
    )
    a, b = coverage(flat)
    held = []
    for pair in sorted(target - set(flat)):
        held.append(dict(pair=pair, **estimate(flat, pair, b)))
    drop = []
    for pair in flat:
        rest = {k: v for k, v in flat.items() if k != pair}
        mask = coverage(rest)[1]
        drop.append(dict(pair=pair, **estimate(rest, pair, mask)))
    return dict(
        given=[dict(pair=k, pixels=pixels(v)) for k, v in flat.items()],
        held=held,
        removed=drop,
        supports=dict(
            row=int(a.sum()),
            column=int(b.sum()),
            overlap=int((a & b).sum()),
            box=bounds(b),
            room=bounds(b, 0.25),
        ),
        sizes=differences(flat),
    )


def guard(event, args):
    if event in ("open", "os.listdir", "os.scandir", "socket.__new__", "subprocess.Popen"):
        raise PermissionError("Flat packets only")


def main():
    # Preload optional array helpers before an audit hook forbids all file I/O.
    zero = np.zeros((2, 2, 4), dtype=np.uint8)
    evaluate({(0, 0): zero, (1, 0): zero, (0, 1): zero}, (2, 2))
    sys.addaudithook(guard)
    try:
        open("not-available.ora", "rb")
    except PermissionError:
        pass
    else:
        raise ValueError("Read guard failed")
    stream = sys.stdin.buffer
    line = stream.readline()
    meta = json.loads(line)
    n, m = meta["table"]
    h, w = meta["frame"]
    require(1 <= n <= 12 and 1 <= m <= 12 and 1 <= h <= 2048 and 1 <= w <= 2048, "Packet dimensions")
    require(1 < len(meta["codes"]) <= 16 and set(meta) == {"table", "frame", "codes"}, "Packet type")
    rows = {}
    for pair in meta["codes"]:
        key = tuple(pair)
        require(key not in rows, "Duplicate code")
        rows[key] = np.frombuffer(stream.read(h * w * 4), dtype=np.uint8).reshape(h, w, 4)
    require(not stream.read(1), "Unexpected tail")
    t0 = time.monotonic()
    result = evaluate(rows, (n, m))
    print(json.dumps(dict(pid=os.getpid(), guard="blocked", seconds=time.monotonic() - t0, **result)))


if __name__ == "__main__":
    main()
