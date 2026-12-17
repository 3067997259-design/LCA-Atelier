"""Unidentified scale maquettes. Camera and paper position are invariant.
All distances are fractions of standing height. Positive Y points upwards.
"""

from math import sqrt, cos, sin, radians
import shutil
import numpy as np
from PIL import Image, ImageDraw

from .plates import save_ora
from .session import WORK, save, seal, check, utc

SIZE = (750, 1170)
M = 3
HEIGHT = 1000
HEAD = 1 / 5.75
WAIST = 0.607
SKIRT = 0.212
ANK = 0.038
SEAT = 0.248
TABLE = 0.495
PLUM = "#484656"
SKIN = "#dfb89c"
WASH = "#aac9bd"
ACCENT = "#bb5537"
INDIGO = "#49566b"
PAPER = "#faf7f0"


def norm(v):
    return float(np.linalg.norm(v))


def direction(q):
    return q / norm(q)


def hinge(a, b, l1, l2, bend):
    v = b - a
    s = norm(v)
    check(abs(l1 - l2) < s < l1 + l2, "Target unreachable")
    v = v / s
    forward = direction(bend - v * np.dot(v, bend))
    r = (l1 * l1 - l2 * l2 + s * s) / (2 * s)
    return a + r * v + np.sqrt(max(0, l1 * l1 - r * r)) * forward


def leg_lengths(height):
    refhip = np.array([-0.064, height + 0.006, 0.0])
    refankle = np.array([-0.054, ANK, 0.0])
    length = norm(refhip - refankle) * 1.001
    return length * 0.506, length * 0.494


def stand(height):
    thigh, shin = leg_lengths(height)
    hips = [np.array([-0.064, height + 0.006, 0.0]), np.array([0.037, height - 0.006, 0.0])]
    ankles = [np.array([-0.054, ANK, 0.0]), np.array([0.095, ANK, -0.032])]
    knees = [hinge(a, b, thigh, shin, np.array([-0.18, 0.0, 1.0])) for a, b in zip(hips, ankles)]
    shoulders = [np.array([-0.106, 0.767, 0]), np.array([0.09, 0.782, 0.026])]
    wrists = [np.array([-0.154, 0.463, 0.017]), np.array([0.123, 0.492, 0.105])]
    elbows = [
        hinge(a, b, 0.167, 0.154, np.array([sign * 0.66, -0.15, -1.0]))
        for a, b, sign in zip(shoulders, wrists, [-1, 1])
    ]
    lengths = [(norm(a - b), norm(b - c)) for a, b, c in zip(hips, knees, ankles)]
    err = max(max(abs(t - thigh), abs(s - shin)) for t, s in lengths)
    # Only a rough mass-projection plausibility check. No dynamic balance claim.
    com = (
        np.mean(hips, axis=0) * 0.24
        + np.mean(shoulders, axis=0) * 0.32
        + np.array([-0.009, 1 - HEAD * 0.5, 0.02]) * 0.18
        + np.mean(knees, axis=0) * 0.18
        + np.mean(ankles, axis=0) * 0.08
    )
    support = np.array(
        [
            [-0.095, -0.051],
            [-0.011, -0.051],
            [0.143, -0.072],
            [0.143, 0.034],
            [0.051, 0.034],
            [-0.095, 0.097],
        ]
    )
    inside = bool(ankles[0][0] - 0.04 < com[0] < ankles[1][0] + 0.04 and -0.03 < com[2] < 0.05)
    return dict(
        hips=hips,
        ankles=ankles,
        knees=knees,
        elbows=elbows,
        shoulders=shoulders,
        wrists=wrists,
        thigh=thigh,
        shin=shin,
        leg_error=err,
        support=support,
        approx_com=com,
        weight_projection_sanity=inside,
    )


class Plane:
    def __init__(self, origin=0.355):
        self.frame = Image.new("RGBA", (SIZE[0] * M, SIZE[1] * M))
        self.d = ImageDraw.Draw(self.frame)
        self.x = origin

    def at(self, p):
        return (int(round((self.x + p[0]) * HEIGHT * M)), int(round((1.082 - p[1]) * HEIGHT * M)))

    def image(self):
        return self.frame.resize(SIZE, Image.Resampling.LANCZOS)

    def poly(self, color, *pts):
        self.d.polygon([self.at(p) for p in pts], fill=color)

    def line(self, color, width, *pts):
        self.d.line(
            [self.at(p) for p in pts], fill=color, width=max(1, round(width * HEIGHT * M)), joint="curve"
        )

    def oval(self, c, rx, ry, color):
        self.d.ellipse([self.at((c[0] - rx, c[1] + ry)), self.at((c[0] + rx, c[1] - ry))], fill=color)

    def box(self, x, y, w, h, color):
        self.d.rectangle([self.at((x, y + h)), self.at((x + w, y))], fill=color)

    def link(self, p, q, ra, rb, color):
        a = np.array(p[:2])
        b = np.array(q[:2])
        n = direction(b - a)
        n = np.array([-n[1], n[0]])
        self.poly(color, a + n * ra, a - n * ra, b - n * rb, b + n * rb)
        self.oval(a, ra, ra, color)
        self.oval(b, rb, rb, color)


def background(origin):
    f = Plane(origin)
    f.box(-0.5, -0.2, 1.5, 1.4, PAPER)
    for i in range(6):
        top = 1 - i * HEAD
        f.line("#dedacf", 0.001, (-origin + 0.038, top), (0.705 - origin, top))
        f.line("#b9b2a3", 0.003, (-origin + 0.033, top), (-origin + 0.049, top))
    f.line("#baae9f", 0.002, (-origin + 0.034, 0), (0.712 - origin, 0))
    return f.image()


def furniture(origin, sitting):
    f = Plane(origin)
    x = -0.111 if sitting else 0.142
    wood = "#d8c6a6"
    for xx in [x + 0.018, x + 0.233]:
        f.box(xx, 0, 0.018, SEAT, wood)
    f.box(x, SEAT - 0.018, 0.267, 0.018, wood)
    f.box(x, SEAT, 0.018, 0.251, wood)
    f.box(x, SEAT + 0.169, 0.036, 0.102, wood)
    table = 0.294 if sitting else 0.31
    f.box(table, TABLE - 0.021, 0.406, 0.021, "#bfa789")
    f.box(table + 0.055, 0, 0.025, TABLE - 0.016, "#bfa789")
    if sitting:
        f.box(table + 0.02, TABLE, 0.155, 0.019, "#697d7a")
        f.box(table + 0.022, TABLE + 0.004, 0.15, 0.012, "#eee4d1")
        f.line("#998b76", 0.0017, (table + 0.022, TABLE + 0.009), (table + 0.143, TABLE + 0.009))
    return f.image()


def head(f, x, top, side=False):
    h = HEAD
    c = (x, top - 0.467 * h)
    f.oval(c, 0.081, 0.467 * h, "#665866")
    f.poly(
        "#665866",
        (x - 0.081, top - 0.07),
        (x + 0.081, top - 0.07),
        (x + 0.073, top - 0.169),
        (x - 0.066, top - 0.173),
        (x - 0.089, top - 0.158),
    )
    s = 0.018 if side else 0.003
    f.oval((x + s, top - 0.102), 0.066, 0.067, SKIN)
    f.poly(
        SKIN,
        (x + s - 0.051, top - 0.126),
        (x + s + 0.055, top - 0.126),
        (x + s + 0.023, top - 0.168),
        (x + s, top - h),
        (x + s - 0.017, top - 0.169),
    )
    f.poly(
        "#665866",
        (x - 0.079, top - 0.099),
        (x - 0.063, top - 0.034),
        (x + 0.04, top - 0.014),
        (x + 0.079, top - 0.061),
        (x + 0.07, top - 0.104),
        (x + 0.034, top - 0.062),
        (x + 0.014, top - 0.077),
        (x + 0.019, top - 0.051),
        (x - 0.022, top - 0.079),
        (x - 0.015, top - 0.062),
        (x - 0.057, top - 0.092),
        (x - 0.069, top - 0.148),
    )
    if side:
        f.oval((x - 0.035, top - 0.098), 0.049, 0.066, "#665866")
        f.poly(SKIN, (x + 0.074, top - 0.09), (x + 0.091, top - 0.112), (x + 0.072, top - 0.122))


def draw_standing(h, waist):
    r = stand(h)
    f = Plane()
    g = Plane()
    g.oval((0.008, 0), 0.213, 0.012, "#ede5d9")
    for i in [1, 0]:
        a, b, c = r["hips"][i], r["knees"][i], r["ankles"][i]
        x = c[0]
        k = SKIN if i == 0 else "#d6ae95"
        f.link(a, b, 0.049, 0.030, k)
        f.link(b, b * 0.66 + c * 0.34, 0.029, 0.032, k)
        f.link(b * 0.66 + c * 0.34, c, 0.032, 0.018, k)
        f.link(b * 0.43 + c * 0.57, c, 0.029, 0.021, "#d2d9da")
        fx = -0.019 if i == 0 else 0.024
        f.oval((x + fx * 0.5, 0.026), 0.035 + 0.28 * abs(fx), 0.026, PLUM)
        f.box(x + fx * 0.5 - 0.038, 0.0, 0.076, 0.014, PLUM)
        f.line("#7e787b", 0.003, (x + fx - 0.014, 0.038), (x + fx + 0.011, 0.038))
    # The head, shoulder and hand anchors are fixed across the four studies.
    f.link((-0.012, 0.845), (-0.009, 0.769), 0.031, 0.028, SKIN)
    for i in (0, 1):
        a, b, c = r["shoulders"][i], r["elbows"][i], r["wrists"][i]
        k = "#83afa8" if i == 0 else WASH
        f.link(a, b, 0.039, 0.031, k)
        f.link(b, c, 0.033, 0.024, k)
        d = c[:2] + direction(c[:2] - b[:2]) * 0.046
        f.link(c, d, 0.018, 0.015, SKIN)
    f.poly(
        WASH,
        (-0.113, 0.77),
        (-0.039, 0.79),
        (0.023, 0.79),
        (0.105, 0.78),
        (0.072, 0.665),
        (0.066, waist),
        (-0.096, waist),
        (-0.099, 0.68),
    )
    f.poly(
        INDIGO,
        (-0.08, 0.78),
        (-0.015, 0.70),
        (0.072, 0.783),
        (0.017, 0.794),
        (-0.009, 0.746),
        (-0.036, 0.791),
    )
    head(f, -0.012, 1)
    low = waist - SKIRT
    f.poly(
        INDIGO,
        (-0.096, waist),
        (0.067, waist),
        (0.134, low + 0.014),
        (0.096, low + 0.001),
        (-0.016, low - 0.005),
        (-0.153, low),
    )
    for ix in range(1, 7):
        u = ix / 7
        f.line("#718095", 0.002, (-0.096 + u * 0.163, waist - 0.018), (-0.151 + u * 0.28, low + 0.008))
    f.line("#394354", 0.015, (-0.095, waist - 0.007), (0.068, waist - 0.007))
    f.line("#e2bd8b", 0.004, (-0.021, waist - 0.008), (-0.007, waist - 0.008))
    a = Plane()
    for k, mid, end in [("hips", "knees", "ankles"), ("shoulders", "elbows", "wrists")]:
        for i in [0, 1]:
            pts = [r[n][i] for n in (k, mid, end)]
            a.line(ACCENT, 0.003, *pts)
            for j in pts:
                a.oval(j, 0.008, 0.008, "#fdfbf5")
                a.oval(j, 0.005, 0.005, ACCENT)
    a.line(ACCENT, 0.002, (-0.198, h), (0.213, h))
    a.line("#37736a", 0.002, (-0.198, waist), (0.213, waist))
    a.line("#9b896e", 0.002, (r["approx_com"][0], 0.664), (r["approx_com"][0], 0))
    info = dict(
        total_height=1,
        head_height=HEAD,
        hip_mean=float(np.mean(r["hips"], axis=0)[1]),
        waist=waist,
        hem_nominal=low,
        thigh=r["thigh"],
        shin=r["shin"],
        knee_floor=[float(j[1]) for j in r["knees"]],
        support_check=r["weight_projection_sanity"],
        approx_com=r["approx_com"].tolist(),
        bone_error=r["leg_error"],
        joints={
            k: [i.tolist() for i in r[k]]
            for k in ("hips", "knees", "ankles", "shoulders", "elbows", "wrists")
        },
    )
    check(r["leg_error"] < 1e-6 and info["support_check"], "Invalid stance")
    return [
        ("paper", background(0.355)),
        ("scale furniture", furniture(0.355, False)),
        ("contact", g.image()),
        ("maquette", f.image()),
        ("guides", a.image(), False),
    ], info


def sit():
    """Small side-view support study. The forward wrist rests on a book."""
    h = 0.50
    l1, l2 = leg_lengths(h)
    origin = 0.216
    hp = np.array([0.0, SEAT + 0.061, 0.0])
    tibia_angle = radians(7.5)
    knee_y = ANK + l2 * cos(tibia_angle)
    knee = np.array([sqrt(l1 * l1 - (hp[1] - knee_y) ** 2), knee_y, 0.0])
    ankle = knee + np.array([l2 * sin(tibia_angle), -l2 * cos(tibia_angle), 0])
    a = radians(11)
    shoulder = hp + np.array([sin(a), cos(a), 0]) * (0.774 - h)
    wrist = np.array([0.316, TABLE + 0.039, 0.0])
    elbow = hinge(shoulder, wrist, 0.167, 0.154, np.array([0.0, -1.0, 0.0]))
    # Existing page and table geometry bound the elbow-to-wrist approach.
    hand = np.array([wrist[0] + 0.045, TABLE + 0.034, 0])
    f = Plane(origin)
    # Other ankle and knee solve the same lengths with a small depth offset.
    other = ankle + np.array([-0.073, 0.0, -0.046])
    knee2 = hinge(hp, other, l1, l2, np.array([1.0, 1.0, 0.0]))
    for i, k, c in [(1, knee2, other), (0, knee, ankle)]:
        col = "#d3a68e" if i else SKIN
        f.link(hp, k, 0.057, 0.034, col)
        f.link(k, k * 0.68 + c * 0.32, 0.031, 0.033, col)
        f.link(k * 0.68 + c * 0.32, c, 0.033, 0.019, col)
        f.link(0.44 * k + 0.56 * c, c, 0.028, 0.022, "#c7cece" if i else "#d7dddd")
        f.oval((c[0] + 0.028, 0.025), 0.065, 0.025, PLUM if not i else "#706775")
        f.box(c[0] - 0.029, 0, 0.114, 0.014, PLUM if not i else "#706775")
    waist = hp + (shoulder - hp) * ((WAIST - h) / (0.774 - h))
    f.link(hp, waist, 0.061, 0.058, INDIGO)
    f.link(hp, (knee[0] - 0.023, knee[1] + 0.028), 0.061, 0.043, INDIGO)
    f.poly(
        INDIGO,
        (waist[0] - 0.063, waist[1]),
        (waist[0] + 0.059, waist[1]),
        (0.211, knee[1] + 0.063),
        (0.204, knee[1] - 0.025),
        (0.144, SEAT),
        (0.0, SEAT),
    )
    for i in (0, 0.022, 0.044):
        f.line("#788399", 0.002, (0.077, waist[1] - 0.01 - i), (0.196, knee[1] + 0.041 - i))
    f.link(waist, shoulder, 0.059, 0.064, WASH)
    f.oval((shoulder[0], shoulder[1] - 0.041), 0.067, 0.08, WASH)
    f.link(shoulder, shoulder[:2] + (0.025, 0.08), 0.029, 0.029, SKIN)
    head(f, shoulder[0] + 0.051, shoulder[1] + (1 - 0.774) * 0.98, True)
    f.poly(
        INDIGO,
        (shoulder[0] - 0.07, shoulder[1] + 0.043),
        (shoulder[0] + 0.033, shoulder[1] + 0.04),
        (shoulder[0] + 0.076, shoulder[1] - 0.02),
        (shoulder[0] - 0.08, shoulder[1] - 0.037),
    )
    f.link(shoulder, elbow, 0.041, 0.032, "#83afa8")
    f.link(elbow, wrist, 0.032, 0.022, WASH)
    f.link(wrist, hand, 0.018, 0.015, SKIN)
    a = Plane(origin)
    a.line(ACCENT, 0.003, shoulder, hp, knee, ankle)
    a.line(ACCENT, 0.003, shoulder, elbow, wrist)
    for pt in (shoulder, hp, knee, ankle, elbow, wrist):
        a.oval(pt, 0.008, 0.008, "white")
        a.oval(pt, 0.005, 0.005, ACCENT)
    a.line("#37736a", 0.004, (-0.061, SEAT), (0.058, SEAT))
    a.line("#37736a", 0.004, (ankle[0] - 0.023, 0), (ankle[0] + 0.089, 0))
    a.line("#37736a", 0.004, (wrist[0] + 0.013, TABLE + 0.019), (hand[0] + 0.006, TABLE + 0.019))
    clearance = TABLE - 0.021 - max(knee[1], knee2[1]) - 0.066
    palm_gap = hand[1] - 0.015 - (TABLE + 0.019)
    bones = [
        (hp, knee, l1),
        (hp, knee2, l1),
        (knee, ankle, l2),
        (knee2, other, l2),
        (shoulder, elbow, 0.167),
        (elbow, wrist, 0.154),
    ]
    err = max(abs(norm(p - q) - length) for p, q, length in bones)
    report = dict(
        seat_gap=float(hp[1] - 0.061 - SEAT),
        ankle_height=float(ankle[1]),
        knee_clearance=float(clearance),
        hand_gap=float(palm_gap),
        hip=hp.tolist(),
        knee=knee.tolist(),
        other_knee=knee2.tolist(),
        ankle=ankle.tolist(),
        shoulder=shoulder.tolist(),
        elbow=elbow.tolist(),
        wrist=wrist.tolist(),
        bone_error=err,
        seat_to_knee_x=float(min(knee[0], knee2[0]) - 0.156),
        note="Sagittal-plane proxy, support geometry only. No dynamic balance or artistic acceptance.",
    )
    check(
        clearance > 0
        and report["seat_to_knee_x"] > 0
        and abs(palm_gap) < 1e-7
        and err < 1e-6
        and abs(ankle[1] - ANK) < 1e-6,
        "Contacts",
    )
    return [
        ("paper", background(origin)),
        ("furniture", furniture(origin, True)),
        ("maquette", f.image()),
        ("supports", a.image(), False),
    ], report


def build():
    d = WORK / "maquettes"
    d.mkdir()
    shutil.copyfile(__file__, d / "source.py")
    readings = {}
    frames = []
    for height in [0.48, 0.52]:
        for shift in [-0.02, 0.02]:
            code = f"h{round(height * 100)}" + ("up" if shift > 0 else "down")
            stack, data = draw_standing(height, WAIST + shift)
            readings[code] = data
            frames.append((code, stack))
    stack, readings["sit"] = sit()
    frames.append(("sit", stack))
    collage = Image.new("RGB", (len(frames) * 300, 468), PAPER)
    for index, (name, stack) in enumerate(frames):
        base = save_ora(d, name, stack)
        collage.paste(base.resize((300, 468), Image.Resampling.LANCZOS), (300 * index, 0))
        Image.alpha_composite(base, stack[-1][1]).save(d / (name + "-guide.png"))
    collage.save(d / "row.png")
    save(d / "geometry.json", dict(at=utc(), scale=HEIGHT, seat=SEAT, table=TABLE, studies=readings))
    seal(d)


if __name__ == "__main__":
    build()
