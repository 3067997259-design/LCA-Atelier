"""CMU MotionBuilder BVH, Y up. Decode channel order before retargeting any limb."""

import io
import numpy as np

NAMES = "Hips LowerBack Spine Spine1 Neck Neck1 Head LeftShoulder LeftArm LeftForeArm LeftHand RightShoulder RightArm RightForeArm RightHand LeftUpLeg LeftLeg LeftFoot LeftToeBase RightUpLeg RightLeg RightFoot RightToeBase".split()
PARENT = [-1, 0, 1, 2, 3, 4, 5, 3, 7, 8, 9, 3, 11, 12, 13, 0, 15, 16, 17, 0, 19, 20, 21]
# Sketch body units. Shoulder-to-elbow and elbow-to-wrist, projected thigh and shank lengths.
LENGTH = np.array(
    [
        0,
        0,
        138,
        144,
        0,
        50,
        45,
        0,
        86,
        161,
        147,
        0,
        86,
        161,
        147,
        55,
        261,
        270,
        70,
        55,
        261,
        270,
        70,
    ],
    float,
)


def euler(angles):
    z, y, x = np.moveaxis(np.radians(angles), -1, 0)
    a, b, c0 = np.cos([z, y, x])
    d, e, f = np.sin([z, y, x])
    return np.stack(
        [
            a * b,
            a * e * f - d * c0,
            a * e * c0 + d * f,
            d * b,
            d * e * f + a * c0,
            d * e * c0 - a * f,
            -e,
            b * f,
            b * c0,
        ],
        axis=-1,
    ).reshape(*angles.shape[:-1], 3, 3)


def load_bvh(path):
    hdr, rest = path.read_text(encoding="ascii").split("MOTION")
    names, parents, offsets, stack, channels = [], [], [], [], []
    for line in hdr.splitlines():
        q = line.split()
        if not q:
            continue
        if q[0] in ("ROOT", "JOINT"):
            names.append(q[1])
            parents.append(stack[-1] if stack else -1)
            active = len(names) - 1
        elif q[0] == "End":
            active = -1
        elif q[0] == "{":
            stack.append(active)
        elif q[0] == "}":
            stack.pop()
        elif q[0] == "OFFSET" and stack[-1] != -1:
            offsets.append(list(map(float, q[1:])))
        elif q[0] == "CHANNELS":
            channels.append(q[2:])
    for i, channel in enumerate(channels):
        required = ["Zrotation", "Yrotation", "Xrotation"]
        if not i:
            required = ["Xposition", "Yposition", "Zposition"] + required
        if channel != required:
            raise ValueError("Unsupported BVH axes")
    if stack or len(offsets) != len(names) or len(names) != len(channels):
        raise ValueError("Malformed hierarchy")
    lines = rest.strip().splitlines()
    raw = np.loadtxt(io.StringIO("\n".join(lines[2:])))
    if (
        raw.shape != (int(lines[0].split()[-1]), len(names) * 3 + 3)
        or not np.isfinite(raw).all()
    ):
        raise ValueError("Unexpected motion")
    dt = float(lines[1].split()[-1])
    # Frame 1 of the conversion is a rig setup pose. Sample the next frames at ~12 Hz.
    idx = np.arange(1, len(raw), max(1, round(1 / dt / 12)))
    r = euler(raw[idx, 3:].reshape(len(idx), len(names), 3))
    pos = np.zeros(r.shape[:-1])
    for i, parent in enumerate(parents):
        if parent == -1:
            pos[:, i] = raw[idx, :3] + offsets[i]
        else:
            pos[:, i] = pos[:, parent] + r[:, parent] @ offsets[i]
            r[:, i] = r[:, parent] @ r[:, i]
    return pos[:, [names.index(k) for k in NAMES]], idx + 1, dt, len(raw)


def unit(x):
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-10)


def upright(x):
    # Leave pitch, weight shifts, head/shoulder twist intact. Remove only world yaw.
    side = (x[:, 15] - x[:, 19]).copy()
    side[:, 1] = 0
    side = unit(side)
    vertical = np.broadcast_to([0.0, 1.0, 0.0], side.shape)
    basis = np.stack([side, vertical, np.cross(side, vertical)], axis=-1)
    return (x - x[:, :1]) @ basis


def resize(x, length=LENGTH):
    dst = np.zeros_like(x, dtype=float)
    for i, parent in enumerate(PARENT[1:], 1):
        dst[..., i, :] = (
            dst[..., parent, :] + unit(x[..., i, :] - x[..., parent, :]) * length[i]
        )
    return dst


def angle(a, b, c):
    return np.degrees(
        np.arccos(np.clip((unit(a - b) * unit(c - b)).sum(axis=-1), -1.0, 1.0))
    )


def metrics(q):
    knees = angle(q[:, [15, 19]], q[:, [16, 20]], q[:, [17, 21]])
    elbows = angle(q[:, [8, 12]], q[:, [9, 13]], q[:, [10, 14]])
    dist = np.linalg.norm(q[:, [10, 14]] - q[:, 6:7], axis=2)
    toe = q[:, [17, 18, 21, 22], 1]
    shoulder = q[:, 8] - q[:, 12]
    return np.column_stack(
        [
            knees,
            elbows,
            dist,
            abs(toe[:, :2].min(1) - toe[:, 2:].min(1)),
            np.degrees(np.arctan2(shoulder[:, 2], shoulder[:, 0])),
            q[:, 10, 1],
            q[:, 14, 1],
        ]
    )


def distinct(q, n=22):
    # Farthest-first on limb endpoints, stop once the nearest sample is within 18 illustration units RMS.
    pts = q[:, [6, 9, 10, 13, 14, 16, 17, 20, 21]].reshape(len(q), -1)
    indices = []
    residual = np.full(len(q), np.inf)
    j = len(q) // 2
    for _ in range(min(n, len(q))):
        indices.append(j)
        residual = np.minimum(residual, np.square(pts - pts[j]).sum(axis=1) / 9)
        j = int(residual.argmax())
        if residual[j] < 18**2:
            break
    return sorted(indices)


def records(path):
    raw, frames, dt, n = load_bvh(path)
    norm = upright(raw)
    adjusted = resize(norm)
    feats = metrics(adjusted)
    nd = np.linalg.norm(norm[:, [2, 8, 12]] - norm[:, [1, 7, 11]], axis=2)
    if not np.isfinite(feats).all() or not nd.min() > 0:
        raise ValueError("Invalid root")
    for i in distinct(adjusted):
        yield (
            int(frames[i]),
            round(float(dt * (frames[i] - 1)), 4),
            n,
            feats[i].round(3).tolist(),
            adjusted[i].round(3).tolist(),
            norm[i].round(5).tolist(),
        )
