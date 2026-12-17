"""Warm graphite outlines, glazed colour and reusable fittings."""

from .pen import grad, rad, p, l, c, at, star, strokes
from .design import PALETTE

INK = "674853"
HAIR = "94665e"
CLOTH = "78616a"
LILAC = "595277"
NAVY = "3e3d5d"
SKIN = "a46665"


def materials(colors=None):
    pal = colors or PALETTE
    return "".join(
        [
            grad(
                "skin",
                (0, "fbe0d8"),
                (0.28, "fff1e3"),
                (0.75, "ffebde"),
                (1, "ffc8be"),
                axis=(0, 0.1, 0.28, 1),
            ),
            grad("peach", "f6b8ac", "ffead9", "fff3e5", axis=(0.25, 0, 0.52, 0.96)),
            grad("skinD", "e19b9b", "ffcab6", "ffdcc6", axis=(0.4, 0, 0.56, 1)),
            grad("hand", "ffebd9", "fff1e2", "ffcfbd", axis=(0, 0, 1, 0.68)),
            rad(
                "skinFace",
                (0, "fff6e8"),
                (0.56, "fff0e0"),
                (0.87, "ffe1d4"),
                (1, "fcc7bd"),
                org=(0.48, 0.62, 0.56),
            ),
            rad("flush", (0, "ff8b87", 0.72), (0.53, "ff9f9e", 0.42), (1, "ff9190", 0)),
            rad("pearl", (0, "fffef2", 0.98), (0.5, "fff9dc", 0.7), (1, "fffdf1", 0)),
            grad(
                "hair",
                (0, "ffe9c8"),
                (0.23, "fff1cf"),
                (0.43, pal["hair"]),
                (0.76, "edc5ac"),
                (1, "d99892"),
                axis=(0.02, 0, 0.35, 1),
            ),
            grad(
                "glaze",
                (0, "fffbe0", 0.33),
                (0.23, "fff9d9", 0.95),
                (0.35, "fff2c6", 0.48),
                (0.76, "ffecce", 0.78),
                (1, "fffbe1", 0.42),
                axis=(0.23, 0, 0.44, 1),
            ),
            grad(
                "curl",
                (0, "c79985"),
                (0.32, "ecc4a7"),
                (0.59, "ffeac2"),
                (0.81, "ffebc3"),
                (1, "f0b99d"),
                axis=(0.11, 0, 0.7, 0.93),
            ),
            grad(
                "under",
                (0, "ce9b86"),
                (0.34, pal["under"]),
                (0.67, "e3aea0"),
                (1, "edcbab"),
                axis=(0.19, 0.15, 0.91, 1),
            ),
            grad(
                "hairTop",
                (0, "ffe5ba"),
                (0.18, "fff3d4"),
                (0.4, "ffe9c6"),
                (0.62, "f1d2b6"),
                (0.86, "eab6a3"),
                (1, "f4c6b1"),
                axis=(0.22, 0, 0.68, 0.86),
            ),
            grad("hairShade", "c28e80", "d89888", "e6b497", axis=(0.2, 0, 0.67, 0.96)),
            grad(
                "bow",
                (0, "eeedfe"),
                (0.2, "d2d7fa"),
                (0.43, pal["ribbon"]),
                (0.8, "8c91c3"),
                (1, "b9b2d8"),
                axis=(0.18, 0, 0.74, 1),
            ),
            grad("bowD", "544f80", "8185b9", "b7aed5", axis=(0.1, 0.05, 0.89, 1)),
            grad("bowL", "e4ebff", "a9b0dd", "817dab", axis=(0.85, 0, 0.42, 1)),
            grad(
                "cotton",
                (0, "fffef1"),
                (0.31, pal["jacket"]),
                (0.64, "fae9d6"),
                (1, "dfc2c2"),
                axis=(0.2, 0, 0.69, 1),
            ),
            grad(
                "silk",
                (0, "fffbf0"),
                (0.4, "fff9ec"),
                (0.7, "f6e7d9"),
                (1, "dfcdd0"),
                axis=(0.93, 0, 0.17, 0.89),
            ),
            grad("shade", "c3a8bb", "dfc6c5", "f0dacc", axis=(0.1, 0, 0.53, 1)),
            grad(
                "navy",
                (0, "8388af"),
                (0.4, pal["collar"]),
                (0.76, "48466b"),
                (1, "757ba0"),
                axis=(0.12, 0.1, 0.9, 1),
            ),
            grad(
                "night", "676d9a", "47486c", "363653", "605e86", axis=(0, 0, 0.89, 0.83)
            ),
            grad(
                "tie",
                "8c93bf",
                "646b99",
                "4c4c7a",
                "7778a5",
                axis=(0.15, 0.1, 0.73, 0.93),
            ),
            grad("pleat", "343457", "585982", "4a4d7a", "777ba0", axis=(0, 0, 0.25, 1)),
            grad("hem", "464d7d", pal["skirt"], "8081a6", axis=(0.85, 0, 0.62, 1)),
            grad(
                "leather",
                "ae7770",
                pal["shoe"],
                "643b47",
                "995e58",
                axis=(0.22, 0.1, 0.88, 1),
            ),
            grad(
                "gold",
                "fff5b5",
                pal["gold"],
                "c78a44",
                "f8d689",
                axis=(0.25, 0, 0.55, 1),
            ),
            grad(
                "cream",
                "d3bfcc",
                pal["sock"],
                "fff8e5",
                "e3cdce",
                axis=(0, 0.15, 1, 0.18),
            ),
            grad("sclera", "d5c1ce", "fffaf3", "fffffa"),
            grad(
                "iris",
                (0, "19263e"),
                (0.33, "284360"),
                (0.63, pal["iris"]),
                (0.83, "8edaac"),
                (1, "ffe9a1"),
            ),
            grad("lash", "583446", "38253b", "744052", axis=(0, 0, 1, 0.45)),
            rad("glow", (0, "ffffe6", 0.93), (0.37, "fff5ba", 0.75), (1, "ffe5b2", 0)),
        ]
    )


def pin():
    return (
        p(
            "M-1 3Q0 0 5 0L47 1Q53 1 54 5Q53 9 48 10L5 10Q0 10 -1 7Z",
            "@gold",
            "805346",
            1.6,
        )
        + p("M2 3Q4 1 7 1.5L45 2L35 4L20 4L16 5L3 5Z", "fff6c8")
        + l("M7 8L43 8", "c28043", 0.85)
        + c(47, 5, 2.1, "fff6bc")
        + star(10, 3.5, 3.5, "fffde4")
    )


def brooch():
    return (
        p("M-8 -4L0 -11L8 -4L7 5L0 11L-7 5Z", "@gold", "815755", 1)
        + p("M-5 -3L0 -8L5 -3L4 4L0 8L-4 4Z", "@iris", "725061", 0.75)
        + star(-1, -3, 3.9, "ffffee")
        + c(2, 3, 1, "fff3ad")
    )


def scarf():
    loop = (
        p(
            "M-5 -7C-24 -12 -53 -43 -69 -38Q-82 -29 -75 -10C-78 10 -70 27 -56 22Q-32 13 -6 10Z",
            "@tie",
            NAVY,
            1.65,
        )
        + p("M-6 7Q-40 -8 -67 10Q-76 26 -53 19Q-23 8 -6 10Z", "@night")
        + p(
            "M-9 -2Q-42 -10 -66 -34Q-57 -21 -45 -13L-53 -15Q-46 -9 -36 -6Q-45 -4 -52 0Q-18 -5 -9 4Z",
            "afb4d5",
            None,
            0,
            0.65,
        )
        + l("M-14 0Q-46 -3 -62 7M-17 -5Q-34 -10 -44 -17", NAVY, 1.15, 0.78)
        + l("M-66 -34Q-74 -27 -69 -10Q-73 -3 -69 10", "fff6e1", 2, 0.85)
    )
    tail = (
        p("M-3 2Q-9 52 -22 91Q-28 82 -34 75L-56 78Q-36 44 -19 7Z", "@tie", NAVY, 1.7)
        + p("M-15 11Q-17 42 -32 67Q-25 46 -27 48L-19 21L-30 38Z", "454469")
        + l("M-49 73L-33 70L-24 80", "cbcadd", 1.6)
    )
    return (
        tail
        + at(tail, 0, 0, -0.92, 1, -4)
        + loop
        + at(loop, 0, 0, -1, 1, -3)
        + p(
            "M-13 -11Q1 -16 12 -10Q16 2 11 14Q0 19 -10 14Q-16 6 -13 -11Z",
            "@navy",
            NAVY,
            1.8,
        )
        + l("M-9 -8 Q-3 -11 7 -9", "cac9e5", 1.6)
        + at(brooch(), 0, 2, 0.59)
    )


def ribbon():
    # Half-up rear knot. Local +y is down, behind the head.
    left = (
        p(
            "M-4 -10C-39 -16 -115 -92 -143 -69C-155 -57 -135 -19 -149 15C-154 39 -143 70 -117 61Q-65 50 -6 12Z",
            "@bow",
            LILAC,
            2.1,
        )
        + p(
            "M-132 54C-135 17 -84 5 -18 4Q-35 8 -51 18Q-30 9 -16 14Q-82 50 -109 56Q-126 62 -132 54",
            "@bowD",
        )
        + p(
            "M-138 -61Q-131 -31 -108 -15L-118 -24Q-111 -9 -79 -6L-95 -6Q-59 2 -23 -2Q-53 -2 -72 -20Q-81 -34 -115 -49Z",
            "e8e9ff",
            None,
            0,
            0.8,
        )
        + p("M-131 -64C-97 -52 -65 -24 -19 -13L-35 -22Q-97 -63 -131 -64", "fff9fa")
        + l(
            "M-140 -63Q-128 -24 -141 12Q-148 46 -129 54M-134 -55Q-126 -23 -136 13Q-141 34 -136 41",
            "f9f5ff",
            1.45,
        )
        + l(
            "M-15 -6Q-49 -7 -66 -19 M-18 5Q-91 -3 -118 22M-66 22Q-36 9 -27 12",
            "655584",
            1.5,
            0.83,
        )
        + star(-125, -37, 6, "fffbee")
    )
    knot = p(
        "M-21 -18Q-5 -26 20 -17Q28 2 17 19Q-3 26 -19 18Q-26 0 -21 -18Z",
        "@bowL",
        LILAC,
        2,
    )
    return (
        left
        + at(left, 0, 0, -1, 1)
        + knot
        + l("M-15 -14Q2 -18 13 -13 M-18 9L-16 15", "f8f2f8", 2.4)
    )


def trailing():
    return (
        p(
            "M-16 8C-52 74 -70 101 -124 175Q-155 209 -147 244Q-124 225 -96 230L-74 260C-67 205 -60 155 -32 121Q-15 87 0 29Z",
            "@bowL",
            LILAC,
            1.8,
        )
        + p("M-38 68Q-57 146 -110 200Q-100 183 -58 120L-83 149Z", "7f7fb0")
        + p("M-128 189Q-95 170 -69 132Q-80 156 -122 200Q-131 208 -138 220Z", "e5e6fd")
        + strokes(
            [
                ("M-142 232Q-123 220 -96 221L-77 245", "fff4eb", 2),
                ("M-15 23Q-28 67 -54 98", "625580", 1.5),
            ]
        )
    )
