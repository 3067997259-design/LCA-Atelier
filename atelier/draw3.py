"""Render camera-space buffers and a coloured proposal without painting through objects."""

from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps
from .tracer import (
    field,
    measurements,
    DESK,
    OUTER,
    RIM,
    INNER,
    BOTTOM,
    TEA,
    LOOP,
    BOWL,
    SHAFT,
    NAMES,
    unit,
    rays,
    INF,
)
from .vessel import camera, parts, project3, pair
from .common import save
from .canvas import Layer, read_ora, write_ora, render

COLORS = np.uint8(
    [
        [37, 52, 75],
        [205, 151, 72],
        [99, 186, 179],
        [99, 186, 179],
        [99, 186, 179],
        [99, 186, 179],
        [190, 68, 86],
        [99, 186, 179],
        [132, 72, 176],
        [132, 72, 176],
    ]
)


def boundary(arr):
    e = np.zeros(arr.shape, bool)
    for dim in (0, 1):
        sl = (
            (slice(None, -1), slice(None))
            if not dim
            else (slice(None), slice(None, -1))
        )
        e[sl] |= np.diff(arr, axis=dim) != 0
    return e


def mask_image(v):
    return Image.fromarray(v.astype("uint8") * 255)


def depth_image(distance):
    valid = distance < INF / 2
    inv = np.where(valid, 1.0 / np.maximum(distance, 1), 0.0)
    lo = float(inv[valid].min())
    hi = float(inv[valid].max())
    if not hi > lo:
        raise ValueError("Not enough depth variation")
    a = np.where(valid, 15 + 240 * (inv - lo) / (hi - lo), 0)
    return Image.fromarray(np.rint(np.clip(a, 0, 255)).astype("uint8"))


def normal_image(s, m):
    axes = camera(s)[1].astype("float32")
    colors = (m["normal"] @ axes.T) * np.float32([0.5, -0.5, -0.5]) + 0.5
    colors[m["id"] == 0] = 0
    return Image.fromarray(np.uint8(np.clip(255 * colors + 0.5, 0, 255)))


def cast_shadow(s, n):
    """Parallel light. Project cylinder and loop silhouettes on to the table."""
    p = parts(s)
    v = np.array([s.light_side * 0.81, 0.46, 1.0])
    a = np.linspace(0, 2 * np.pi, 145)
    circle = np.stack(
        [s.radius * np.cos(a) + p["cx"], s.radius * np.sin(a), a * 0], axis=1
    )
    foot = circle + s.foot * np.array([-v[0], -v[1], 0])
    cap = circle - p["top"] * np.array([v[0], v[1], 0])

    def xy(shape):
        return [tuple(map(float, r)) for r in project3(s, shape, n)[0]]

    result = Image.new("L", (n, n))
    d = ImageDraw.Draw(result)
    b, c = xy(foot), xy(cap)
    d.polygon(b, fill=181)
    d.polygon(c, fill=181)
    for j in range(len(b) - 1):
        d.polygon([b[j], b[j + 1], c[j + 1], c[j]], fill=181)
    points = p["loop"]
    flat = points - v * points[:, 2, None]
    d.line(
        xy(flat),
        fill=167,
        width=round(2 * p["tube"] * n / 1024 * s.focal / s.distance),
        joint="curve",
    )
    return result.filter(ImageFilter.GaussianBlur(6 * n / 1024))


def paint(s, m):
    """Opaque ceramic, opaque tea, warm reflected light and brushed metal."""
    p = parts(s)
    n = len(m["id"])
    rgb = np.zeros((n, n, 3), np.uint8)
    shade = np.array(cast_shadow(s, n), np.float32) / 255
    light = unit(np.array([s.light_side * 0.81, 0.46, 1.0]))

    def g(x, w=1):
        return np.exp(-np.square(x / w))

    for y in range(0, n, 64):
        h = min(n, y + 64)
        org, d = rays(s, (0, y, n, h), n)
        ids = m["id"][y:h].ravel()
        z = m["depth"][y:h].ravel()
        normal = m["normal"][y:h].reshape(-1, 3)
        pos = org + d * np.where(ids, z, 0)[:, None]
        xw, yw, zw = pos.T
        x = xw * s.side
        xc = xw - p["cx"]
        lightness = normal @ light
        surf = np.clip(0.46 + 0.54 * lightness, 0, 1)
        view = unit(-d)
        refl = np.clip((unit(view + light) * normal).sum(axis=-1), 0, 1)
        fresnel = 1 - np.clip((view * normal).sum(axis=-1), 0, 1)
        grad = 1 - (zw - s.foot) / s.height
        # Window and frame behind the desk.
        u, v = d[:, 0] * s.side, -d[:, 2]
        col = np.array([251.0, 247.0, 228.0]) - (np.clip(0.84 - v, 0, 1) * 0.97)[
            :, None
        ] * [65, 28, -12]
        gleam = 12 * np.cos(u * 22 - v * 6) + 6 * np.cos(u * 91 + v * 15)
        col += gleam[:, None] * np.array([1, 0.8, 0.29])
        for centre in (-0.24, 0.095, 0.19):
            line = u - centre
            col[np.abs(line) < 0.010] = [254, 247, 228]
            col -= g(line - 0.011, 0.002)[:, None] * [38, 40, 37]
        # Wood in world coordinates with low amplitude non-periodic fibres.
        deck = ids == DESK
        if np.any(deck):
            wobble = (
                yw
                + 0.47 * np.sin(x * 0.052 + yw * 0.07)
                + 0.18 * np.cos(x * 0.018 - yw * 0.3)
            )
            grain = (
                3 * np.sin(wobble * 2.85)
                + 1.6 * np.cos(wobble * 10.25)
                + 1.6 * np.sin(wobble * 22.5 + x * 0.06)
                + 2 * np.sin(yw * 0.25)
            )
            stripes = 5 * np.cos((x - yw * 0.72) * 0.042) - 16 * g(
                (x - yw * 0.72) % 135 - 50, 3.7
            )
            shadow = shade[y:h].ravel()
            contact = g(np.maximum(np.hypot(xc, yw) - s.radius, 0), 3)
            wood = np.array([245.0, 216.0, 172.0]) + (
                stripes + grain - 0.07 * x - 0.04 * yw
            )[:, None] * [0.56, 0.95, 1.2]
            wood -= shadow[:, None] * [74, 83, 69] + contact[:, None] * [37, 43, 40]
            col[deck] = wood[deck]
        # Bowl and loop, inked rim, inset band, bounced amber and ceramic glints.
        base = np.array([207.0, 207.0, 211.0]) + surf[:, None] * [52, 45, 25]
        base = (
            base
            - grad[:, None] * [4, 8, 17]
            + g(grad - 0.93, 0.16)[:, None] * [5, 0, -7]
        )
        base += ((refl**46) * 58 + fresnel**4 * 12)[:, None]
        band = (ids == OUTER) & (
            ((grad > 0.073) & (grad < 0.109)) | ((grad > 0.135) & (grad < 0.146))
        )
        base[band] = np.array([48.0, 100.0, 112.0]) + surf[band, None] * [66, 79, 61]
        inside = ids == INNER
        base[inside] -= (16 + grad[inside, None] * 40) * np.array([0.57, 0.82, 1.28])
        rim = ids == RIM
        base[rim] = [255, 250, 233]
        body = np.isin(ids, [RIM, INNER, OUTER, BOTTOM, LOOP])
        col[body] = base[body]
        liquid = ids == TEA
        if np.any(liquid):
            radius = np.hypot(xc, yw)
            xx = xc * s.side
            edge = g(radius - p["inside"] + 1, 1.15)
            sun = (
                np.hypot(
                    xc + light[0] / light[2] * (s.height - s.level),
                    yw + light[1] / light[2] * (s.height - s.level),
                )
                < p["inside"]
            )
            ripple = g(radius - 27, 1.1) * g(xx + 16, 11)
            tea = np.array([146, 68, 26]) + (
                sun * 55 + np.cos(yw * 0.13) * 4 + xx * 0.38
            )[:, None] * [1, 1.05, 0.52]
            tea += edge[:, None] * [37, 31, 17] + ripple[:, None] * [62, 82, 55]
            col[liquid] = tea[liquid]
        steel = (ids == BOWL) | (ids == SHAFT)
        shine = np.clip(
            0.44 * surf
            + 0.46 * g(lightness - 0.44, 0.16)
            + 0.12 * fresnel
            + 0.32 * refl**32,
            0,
            1,
        )
        col[steel] = [93, 106, 122] + shine[steel, None] * [165, 150, 118]
        # Deterministic grain, reflected with the scene. Pixel centres are shared across passes.
        grain = 1.8 * np.sin(u * 19813 + v * 5481) * np.sin(v * 19013 + u * 1312)
        col += grain[:, None]
        rgb[y:h] = np.uint8(np.clip(col.reshape(h - y, n, 3) + 0.5, 0, 255))
    edge = mask_image(boundary(m["id"])).filter(ImageFilter.GaussianBlur(0.5))
    out = Image.fromarray(rgb)
    out.paste((107, 74, 58), mask=edge.point(lambda v: round(v * 0.70)))
    return out


def buffers(s, m):
    raw = m["id"]
    silhouette = ImageOps.invert(mask_image(boundary(raw)))
    return dict(
        flat=paint(s, m),
        line=silhouette.convert("RGB"),
        depth=depth_image(m["depth"]),
        normal=normal_image(s, m),
        regions=Image.fromarray(COLORS[raw]),
        ids=Image.fromarray(raw),
        spoon=mask_image((raw == BOWL) | (raw == SHAFT)),
        hidden=mask_image((m["spoon_z"] < INF / 2) & (raw != BOWL) & (raw != SHAFT)),
        mug=mask_image((raw >= OUTER) & (raw <= LOOP)),
    )


def material_layers(img, m):
    ids = m["id"]
    out = []
    for name, k in [
        ("勺子可见段", (BOWL, SHAFT)),
        ("茶面", (TEA,)),
        ("杯柄", (LOOP,)),
        ("口沿与内壁", (RIM, INNER, BOTTOM)),
        ("杯身", (OUTER,)),
        ("桌面", (DESK,)),
        ("背景", (0,)),
    ]:
        a = img.convert("RGBA")
        a.putalpha(mask_image(np.isin(ids, k)))
        out.append(Layer(name, a))
    return out


def export_scene(s, folder, code, n=1024):
    folder = Path(folder)
    m = field(s, n)
    metrics = measurements(s, m)
    b = buffers(s, m)
    for name, im in b.items():
        im.save(folder / f"{code}_{name}.png")
    np.savez_compressed(folder / f"{code}_geometry.npz", **m)
    stack = [
        Layer(key, b[k].convert("RGBA"), visible=False)
        for key, k in [
            ("结构线", "line"),
            ("深度 · 近白", "depth"),
            ("相机法线", "normal"),
            ("物件分区", "regions"),
            ("被遮挡的勺子", "hidden"),
        ]
    ]
    stack += material_layers(b["flat"], m)
    target = folder / (code + ".ora")
    merged = write_ora(target, (n, n), stack)
    size, restored = read_ora(target)
    if (
        render(size, restored).tobytes() != merged.tobytes()
        or merged.convert("RGB").tobytes() != b["flat"].tobytes()
    ):
        raise ValueError("Layer mismatch")
    save(
        folder / f"{code}.json",
        dict(
            scene=s.json(),
            metrics=metrics,
            labels=NAMES,
            units="npz camera depth in mm, no hit = 1e9; world normal; preview is inverse depth, near white",
            colour_ids=COLORS.tolist(),
            layers=[layer.name for layer in stack],
        ),
    )
    return m


def export_pair(folder):
    a = export_scene(pair(), folder, "H")
    b = export_scene(pair(-1), folder, "L")
    stats = {}
    for k in ("id", "depth", "spoon_z", "back_id", "back_z", "normal"):
        v = b[k][:, ::-1]
        if k == "normal":
            v = v * np.array([-1, 1, 1])
        delta = np.abs(a[k].astype("float64") - v)
        stats[k] = dict(nonzero=int((delta > 1e-4).sum()), maximum=float(delta.max()))
        if delta.max() > 1e-4:
            raise ValueError("Unexpected reflection discrepancy: " + k)
    save(folder / "mirror.json", stats)
