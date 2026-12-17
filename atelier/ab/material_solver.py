"""Linear colour diffusion on a sparse conductance grid.

CPU only. Fixed stroke barriers and explicit source unaries, no fitted model
and no network. This numerical diffusion is not a generative sampler.
"""

import time
from pathlib import Path
import shutil
import sys

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import splu

from .session import WORK, save, check, utc, scoped, digest, read


def solve(seeds, edges, strength):
    h, w, k = seeds.shape
    check(h * w <= 160000 and k < 20, "Grid too large")
    n = h * w
    label = np.arange(n, dtype=np.int32).reshape(h, w)
    starts = np.concatenate((label[:-1].ravel(), label[:, :-1].ravel()))
    ends = np.concatenate((label[1:].ravel(), label[:, 1:].ravel()))
    b = edges.ravel()
    height = np.maximum(b[starts], b[ends])
    conduct = np.exp(-strength * height**1.53).astype(np.float32) + 0.00008
    weights = sparse.csr_matrix((conduct, (starts, ends)), shape=(n, n))
    weights += weights.T
    copy = seeds.reshape(n, k).astype(np.float32)
    amount = copy.sum(axis=1)
    check(float(amount.sum()) > 1 and np.min(copy) >= 0, "No anchors")
    op = sparse.diags(np.asarray(weights.sum(axis=1)).ravel() + amount) - weights
    lu = splu(op.tocsc(), permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.0)
    values = lu.solve(np.asfortranarray(copy))
    check(np.isfinite(values).all(), "Unstable field")
    residual = op @ values - copy
    check(float(np.max(np.abs(residual))) < 0.0002, "Material residual")
    values = np.maximum(values, 0)
    values /= np.maximum(values.sum(axis=1, keepdims=True), 1.0e-7)
    return values.reshape(h, w, k), float(np.max(np.abs(residual)))


def compute(name):
    t = time.monotonic()
    p = scoped(WORK / "exploration", name)
    spec = read(p / "origin.json")
    check(digest(p / "unaries.npz") == spec["weights"], "Bad seeds")
    with np.load(p / "unaries.npz", allow_pickle=False) as raw:
        answer, err = solve(raw["seeds"], raw["barriers"], spec["strength"])
    q = p / "field.npz"
    with q.open("xb") as f:
        np.savez_compressed(f, data=answer.astype(np.float16))
    shutil.copyfile(Path(__file__), p / "material_solver.py")
    save(
        p / "solver.json",
        dict(
            at=utc(),
            data=digest(q),
            elapsed_s=time.monotonic() - t,
            shape=list(answer.shape),
            peak_residual=err,
        ),
    )
    print(name, answer.shape, round(time.monotonic() - t, 2), err)


if __name__ == "__main__":
    compute(sys.argv[1])
