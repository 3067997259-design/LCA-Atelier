"""A shared facial animation drawing with explicit contours, reflections and gaze."""

from math import cos, sin, pi
from .pen import at, c, e, p, l, clip, star
from .fabric import SKIN, INK

EMOTIONS = ("still", "breeze", "smile", "shy", "puff", "mist", "surprise", "wonder")
LABELS = ("发呆", "微风", "眯眼笑", "害羞", "鼓气", "泛泪", "惊讶", "星光")


def eye(uid, mood="still", sign=1):
    closed = mood == "smile"
    tear = mood == "mist"

    brow = {
        "mist": "M-29 -45 Q-10 -38 19 -32",
        "shy": "M-30 -44Q-20 -37 22 -35",
        "puff": "M-30 -32Q-14 -29 23 -48",
        "surprise": "M-26 -45Q-3 -61 22 -45",
        "wonder": "M-26 -42Q-3 -56 22 -42",
    }.get(mood, "M-29 -40 Q-8 -46 20 -37")
    v = l(brow, "a46560", 2.3) + l(brow, "a46560", 0.83)
    v += e(8, 36, 45, 22, "@flush", o=0.66)
    if mood in ("puff", "mist", "shy"):
        v += e(-3, 30, 39, 11, "@flush", o=0.97 if mood == "shy" else 0.42)
    for i in range(3):
        x = -7 + 6.5 * i if sign == 1 else 2 + 8 * i
        v += l(f"M{x - 2 * sign} {40 - i}l{3.9 * sign} -10", "d07777", 2.05)
    v += e(26, 26, 4, 1.6, "fff4dc") + c(20, 27, 1.2, "fffbf1")
    if closed:
        return (
            v
            + p(
                "M-31 8Q-7 -25 28 -8L37 -13L32 -6L41 -8Q33 0 29 1C5 -13 -13 -7 -31 8",
                "@lash",
            )
            + l("M-22 -6Q-4 -20 17 -15", "c68077", 1.5)
        )
    win = "M-32 4 C-28 -19 -12 -26 4 -26 C24 -27 34 -15 32 0 Q27 26 2 26 Q-20 29 -32 4Z"
    base = p(win, "@sclera")
    # dark limbal ring / pupil / two crescents / refraction flecks / sky
    iris = e(0, 0, 22.3, 26.9, "@iris", "433648", 2.4) + p(
        "M-20 -3Q-16 23 4 24Q-17 20 -20 -3M21 -3Q18 23 2 24Q17 20 21 -3", "a9e4c7"
    )
    iris += p(
        "M-19 4 Q-10 20 4 12Q10 14 18 4Q13 24 -1 22 Q-16 21 -19 4", "daea9d", o=0.66
    )
    iris += (
        p("M-11 2Q-11 -19 0 -18Q12 -17 11 1Q8 13 0 13Q-9 12 -11 2", "234959")
        + e(0, -3, 8.8, 13, "243144")
        + e(0, 4, 5, 4, "355972")
    )
    for i in range(15):
        t = pi * (i + 2) / 18
        x, y = cos(t) * 17.7, sin(t) * 20.2
        iris += l(
            f"M{x:.2f} {y:.2f}l{-x * 0.2:.2f} {-y * 0.19:.2f}",
            ("ffd98a", "fff6c0", "adf2cb")[i % 3],
            1.7 if i % 3 else 0.8,
            0.91,
        )
    iris += p(
        "M-22 0Q-14 -13 -7 -7Q-3 -13 5 -11Q12 -12 21 -4L23 -32H-24Z", "21253e", o=0.64
    )
    iris += p("M-19 -8Q-3 -25 18 -12Q12 -17 1 -16Q-10 -13 -19 -8", "88b8cd", o=0.7)
    iris += p("M-17 7Q-11 18 -2 18L-6 15Q-8 16 -17 7M9 15L18 6L13 15Z", "fff0a8")
    iris += at(
        star(-12, -9, 7, "ffffff", -10)
        + e(-10.5, -9.5, 5, 5.6, "fffef5")
        + c(-3, -14, 2.2, "fffff5")
        + e(11, 10.5, 4, 2.8, "fffbe1")
        + c(6, 15, 1.8, "fffcea")
        + c(-16, 4, 2, "9ef4ec")
        + e(0, 21, 9.5, 5, "@glow"),
        0,
        0,
        sign,
        1,
    )
    if mood == "wonder":
        iris += star(0, 0, 13, "fff2ad", 8) + star(0, 0, 7, "fffffa", 8)
    gaze = {
        "shy": (-4 * sign, 5),
        "puff": (5 * sign, 0),
        "mist": (1, -3),
        "surprise": (0, 0),
        "breeze": (-3 * sign, -1),
    }.get(mood, (0, -1))
    base += clip(
        uid, win, at(iris, gaze[0], gaze[1], 0.81 if mood == "surprise" else 1)
    )
    base += l("M-28 -14Q-11 -36 18 -27", "aa6865", 1.35) + l(
        "M-22 -24Q-6 -37 13 -32", "cb8e7b", 1
    )
    base += p(
        "M-34 7C-31 -15 -20 -28 3 -29C12 -31 22 -27 28 -23L34 -26L32 -20Q37 -16 42 -21Q41 -16 36 -14L43 -13Q40 -10 37 -10Q39 0 29 9C34 -10 22 -23 3 -23Q-23 -22 -34 7",
        "@lash",
    )
    base += p(
        "M-23 -18Q-10 -33 9 -29Q23 -29 32 -36Q30 -31 24 -27Q32 -26 35 -28Q32 -23 22 -22Q-4 -31 -23 -18",
        "@lash",
    )
    base += (
        l("M-17 -21Q-6 -29 13 -26", "a07577", 1.2)
        + p("M8 25Q24 22 31 14Q27 25 8 25 M24 19L31 20L26 17", "6b4753")
        + l("M-15 23L-8 25", "a16460", 1.3)
    )
    if tear:
        base += (
            p(
                "M-19 20Q-11 26 10 20Q25 20 33 12Q37 24 28 26Q18 23 14 25Q-4 31 -19 20",
                "d1f1fa",
                "789fbd",
                0.65,
                0.92,
            )
            + l("M-10 24Q-2 26 11 22M19 21L29 19", "fffefc", 2.6)
            + e(31, 31, 3, 5, "e2f4ff", "9bb1c6", 1)
            + c(30, 30, 1.7, "ffffff")
        )
    k = {
        "shy": 0.84,
        "puff": 0.78,
        "mist": 0.97,
        "surprise": 1.09,
        "wonder": 1.07,
        "breeze": 0.91,
    }.get(mood, 1)
    return v + at(base, 0, 0, 1, k, -9 if mood == "puff" else 8 if tear else 0)


def lips(mood):
    if mood in ("smile", "wonder"):
        shape = "M-16 -4Q-2 -1 16 -6 Q11 13 2 13Q-9 13 -16 -4Z"
        return (
            p(shape, "ab5663", INK, 1.75)
            + p("M-9 5Q0 1 11 5Q2 18 -9 5", "ffaaa0")
            + p("M-14 -3Q0 -1 13 -5Q7 0 -10 -1", "fff5df")
        )
    if mood == "surprise":
        return e(0, 1, 7, 10, "ac5061", INK, 1.6) + e(1, 5, 5, 4, "f99a98")
    if mood == "puff":
        return p("M-12 1Q-9 -6 -2 -2Q3 1 10 -4Q6 3 0 1Q-6 -2 -12 1", "934e5a") + l(
            "M13 0Q16 3 12 5", SKIN, 1.5
        )
    path = {
        "breeze": "M-16 -3 Q-3 6 14 -4Q2 8 -16 -3",
        "mist": "M-13 3Q-8 -3 -3 0Q5 -4 12 2Q6 0 -3 2Q-7 0 -13 3",
        "shy": "M-8 -2Q0 2 7 -2Q1 5 -8 -2",
    }.get(mood, "M-7 0Q-2 -3 6 1Q0 0 -7 1")
    return p(path, "8d5057", INK, 1.1) + e(0, 5, 4, 1.3, "fffdf4")


def features(mood="still"):
    return (
        at(eye("right", mood, -1), 228, 298, -0.69, 0.82, -41)
        + at(eye("left", mood), 305, 243, 1, 0.99, -28)
        + p("M242 319L246 314L249 319Z", "d58777")
        + c(246, 314, 1.4, "fffcec")
        + at(lips(mood), 275, 330, 0.95, None, -27)
    )


def ear():
    return (
        p(
            "M-12 -12C-2 -31 19 -32 23 -12C29 7 4 36 -6 29Q-14 24 -12 14Z",
            "@skin",
            SKIN,
            2,
        )
        + p(
            "M-8 -8 C-3 -26 20 -21 16 -5 Q13 5 6 9 Q8 -3 -4 -1Q-5 9 3 16Q-7 23 -9 16",
            "@skinD",
        )
        + l("M-6 -7C2 -28 21 -18 15 -3M-5 4Q8 3 2 14", "b86e68", 1.6)
        + e(2, 21, 3, 1.7, "fff3e3")
    )


def head():
    d = "M164 228Q204 125 303 134Q401 146 375 275Q356 325 334 348Q313 371 294 373Q263 371 241 365Q222 359 218 341Q214 326 197 314Q159 285 164 228Z"
    return (
        p(d, "@skinFace", INK, 2.65)
        + clip(
            "fringeShade",
            d,
            p(
                "M180 319Q196 301 208 246Q235 281 272 276Q250 250 243 227Q279 241 318 213Q337 238 356 238L369 295L408 219L308 106H128Z",
                "ea9c94",
                o=0.4,
            )
            + p(
                "M213 335Q222 358 251 363L296 372L309 370L264 386L186 365Z",
                "edac9b",
                o=0.5,
            ),
        )
        + at(ear(), 377, 254, 1, 1, -6)
        + l("M227 354Q249 376 296 374", "b46466", 0.95)
    )
