"""The school terrace and a messenger folded from a corner of a letter."""

from random import Random
from .pen import g, grad, rad, p, l, c, e, at, star, rect


def atmos():
    return (
        grad(
            "sky",
            (0, "669bcb"),
            (0.2, "91d3ec"),
            (0.46, "ffedcf"),
            (0.63, "fff4c9"),
            (1, "7ea8cb"),
            axis=(1, 0, 0.8, 0.96),
        )
        + grad("sea", (0, "a6dbdb"), (0.38, "8bc6d6"), (0.88, "678bb7"), (1, "617cb4"))
        + grad("stone", "8795bc", "bbbad0", "f5ecd7", axis=(1, 0.75, 0, 0.32))
        + grad("petal", "fffff2", "fff1e5", "ffb7bd", axis=(0.1, 0, 0.72, 0.7))
        + grad("leaf", "9fdfc5", "608fab", "3c638a", axis=(0, 0, 0.65, 1))
        + grad("pane", "ffedc5", "a0b3cb", "dfedec", axis=(0.2, 0.1, 0.9, 1))
        + rad(
            "sun",
            (0, "fffde4", 1),
            (0.27, "fffddc", 0.9),
            (0.58, "fffad5", 0.5),
            (1, "ffe6a5", 0),
        )
        + rad("azure", (0, "ddfefa", 0.9), (0.35, "d6fffe", 0.7), (1, "c2edff", 0))
    )


def petal():
    return p("M0 0 Q-18 -10 -8 -25L-3 -23L0 -28Q14 -16 0 0", "@petal") + l(
        "M-6 -22L0 -5", "fff6f2", 1.25
    )


def flower(r):
    return (
        "".join(
            at(
                petal(),
                0,
                0,
                r.uniform(0.57, 0.94),
                r.uniform(0.7, 1.14),
                i * 72 + r.uniform(-7, 7),
            )
            for i in range(5)
        )
        + c(0, 0, 5, "ffbc99")
        + c(-1, 1, 3, "fff1ac")
        + star(-3, -4, 6, "fffde4", 26)
    )


def sprig(seed):
    r = Random(seed)
    twig = l("M0 4Q13 -169 99 -229", "647b9b", 4)
    for j in range(17):
        x = j * j * 0.31
        y = -j * 13
        twig += at(
            p("M0 0Q18 -42 64 -20Q44 -2 0 0", "@leaf")
            + l("M0 0L42 -19", "a5c3c6", 1.13),
            x,
            y,
            (-1) ** j * r.uniform(0.64, 1.23),
            1,
            r.randrange(-38, 44),
        )
    for j in range(18):
        x = r.uniform(-48, 48)
        y = r.uniform(-244, -117)
        twig += at(
            flower(r),
            x + y * y * 0.0015,
            y,
            r.uniform(0.49, 1.04),
            r.uniform(0.57, 0.96),
            r.randrange(0, 93),
        )
    return twig


def clouds(r):
    buf = ""
    for x, y, s in [
        (-493, 200, 1.6),
        (-420, 437, 1.07),
        (249, 215, 0.78),
        (355, 350, 1.27),
        (73, 386, 1.34),
        (430, -90, 0.69),
    ]:
        cloud = ""
        for j in range(34):
            off = r.uniform(-185, 156)
            h = max(18, 127 - abs(off) * 0.7) * r.uniform(0.18, 1)
            cloud += e(
                off,
                -h * 0.58,
                h * r.uniform(0.6, 1.73),
                h * 0.63,
                "fff9df",
                o=r.uniform(0.25, 0.76),
            )
        cloud += p("M-235 10Q-101 -75 7 -31T240 -8L115 10L148 11L-5 26Z", "fffcf2")
        buf += at(g(cloud, o=0.69), x, y, s)
    return buf


def terrace():
    r = Random(825)
    sky = rect(-506, -169, 1060, 1442, "@sky") + clouds(r)
    sky += p(
        "M-514 558L-520 483L-447 432Q-384 404 -352 442L-243 489Q-211 464 -174 465L-131 456L-79 480Q25 435 87 474L165 468Q218 464 253 431L325 411Q386 393 418 425Q430 405 500 376L563 354V554Z",
        "92b3cb",
    )
    sky += p(
        "M-534 430Q-413 459 -367 497L-295 484L-237 505L-127 492L-78 509L228 497L365 440Q382 442 453 482L569 408V561H-534Z",
        "7c9dbc",
    )
    for j in range(109):
        x = r.randrange(-509, 560)
        h = r.randrange(9, 38) + (x > 315) * r.randrange(5, 62)
        sky += rect(
            x,
            529 - h,
            r.randrange(9, 26),
            h,
            r.choice(("bbd4dc", "fff4db", "d9dde2", "d7e5e5")),
        )
    sky += rect(-520, 529, 1100, 462, "@sea")
    for j in range(412):
        x, y = r.randrange(-540, 561), r.randrange(532, 973)
        w = r.uniform(1, 81) * (y - 280) * 0.0017
        sky += e(
            x,
            y,
            w,
            w * r.uniform(0.02, 0.11),
            r.choice(("f1fff5", "d8fcff", "9cdae3", "f9f6cf")),
            o=r.uniform(0.15, 0.87),
        )
    for x, y, s in ((-364, 629, 0.71), (354, 577, 0.5), (398, 645, 0.86)):
        sky += at(
            p("M-28 -2H30L22 5H-19Z", "748ead")
            + p("M-21 -7L1 -63L-2 -8ZM4 -56L21 -8H5Z", "fff6e1")
            + l("M-16 9H17M-12 14H8", "fff2d5", 2),
            x,
            y,
            s,
        )
    sky += e(-300, 108, 679, 706, "@sun", o=0.84) + e(
        -312, 633, 247, 250, "@sun", o=0.78
    )
    rail = rect(-528, 961, 1100, 360, "@stone")
    for j in range(-7, 8):
        x = 70 + j * 149
        rail += l(f"M{x} 961L{x + j * 153} 1290", "8b9ab4", 1.9, 0.46)
    for y in (980, 1016, 1068, 1157, 1260):
        rail += l(f"M-510 {y}H552", "828eac", 2.2, 0.56) + l(
            f"M-510 {y + 4}H552", "fff1d6", 3.5, 0.58
        )
    rail += p("M-520 963H586V1003L-520 985Z", "7186ad", o=0.65)
    for i in range(-7, 9):
        x = i * 84 + 21
        rail += rect(x, 670, 14, 294, "9da9c3") + rect(x, 671, 5, 291, "fff7dc")
        rail += p(
            f"M{x} 963L{x + 17} 963L{x + 440} 1240L{x + 434} 1248Z", "6687ac", o=0.28
        )
    rail += (
        rect(-539, 666, 1100, 32, "@pane")
        + rect(-539, 664, 1100, 6, "fff9d7")
        + rect(-539, 690, 1100, 5, "6d8ab0")
        + rect(-539, 713, 1100, 8, "d9dfe1")
        + rect(-539, 947, 1100, 19, "@pane")
    )
    for x in (-458, 415):
        rail += (
            rect(x, 628, 54, 345, "@pane")
            + rect(x, 626, 8, 337, "fff2da")
            + rect(x - 9, 627, 72, 14, "fff7d5")
            + rect(x - 6, 941, 67, 28, "adb5c9")
            + c(x + 27, 602, 25, "@pane")
            + c(x + 20, 589, 8, "fffbe3")
        )
    rail += p(
        "M-49 1160L112 1134L158 1143L355 1106L495 1159L361 1190L506 1232L287 1213L131 1164Z",
        "786f99",
        o=0.38,
    )
    rail += e(-13, 1159, 86, 11, "6d6283", o=0.57) + e(
        -15, 1157, 42, 7, "535076", o=0.53
    )
    back = (
        sky
        + rail
        + at(sprig(16), -526, 1060, 1.34, 1.31, -2)
        + at(sprig(20), 532, 1072, -1.42, 1.37, -4)
    )
    back += at(sprig(84), -521, -281, -1.6, -1.2, -35) + at(
        sprig(32), 539, -308, 1.65, -1.37, 34
    )
    back += p("M-522 -200L-350 -173L556 897V1235Z", "fffdd2", o=0.21) + p(
        "M-341 -170L-300 -170L552 788V863Z", "fff9bc", o=0.19
    )
    return back


def messenger():
    return (
        p(
            "M0 0L-76 -27L-57 -55L-7 -27L15 -78L49 -38L19 -3L32 17L11 13L6 1L-24 17L-44 14Z",
            "fff9df",
            "c48177",
            1.25,
        )
        + p(
            "M-57 -55L0 0L-7 -27ZM0 0L15 -78L32 -22ZM-44 14L0 0L-24 17M11 13L24 11L18 -4Z",
            "f6a186",
        )
        + p("M-76 -27L-57 -55L-24 -20L-41 -23ZM15 -78L49 -38L37 -26Z", "fffdf0")
        + p("M-65 -39L-58 -50L-43 -36L-55 -39L-47 -32Z", "ffcc92")
        + l("M-41 -25L-63 -31M-44 -28L-61 -33M3 -4L11 -25M20 -61L40 -40", "d09579", 1.5)
        + star(17, -51, 9, "ffffff", 19)
        + star(-7, -1, 10, "fffdf1")
    )


def nearby():
    r = Random(49)
    air = (
        at(sprig(114), -444, 1380, 1.55, 1.78, -12)
        + at(sprig(45), 389, 1395, -1.33, 1.42, 30)
        + at(sprig(83), 596, 1343, -1.46, 2.02, 18)
    )
    air += e(-316, 161, 152, 152, "@sun", o=0.92) + at(
        messenger(), -282, 194, 1, 1, -18
    )
    air += p(
        "M-326 213C-678 551 294 864 519 462C312 873 -673 552 -326 213", "fffef0", o=0.91
    )
    air += p(
        "M-450 251C-675 742 453 959 573 363C468 943 -668 772 -450 251", "fffceb", o=0.8
    )
    air += p(
        "M-416 359C-364 846 350 1024 611 768C334 1027 -377 827 -416 359",
        "fef8df",
        o=0.87,
    )
    for j in range(114):
        x, y = r.randrange(-499, 544), r.randrange(-166, 1260)
        if abs(x) < 152 and y < 553:
            continue
        if j % 6 == 1:
            air += at(
                petal(),
                x,
                y,
                r.uniform(0.63, 1.35),
                r.uniform(0.35, 1.16),
                r.randrange(57, 298),
            )
        elif j % 3 == 0:
            air += c(x, y, r.randint(6, 59), "@azure" if j % 2 else "@sun", o=0.55)
        else:
            air += c(x, y, r.uniform(1, 5.9), "fffde7", o=r.uniform(0.6, 0.98))
    for x, y, s in [
        (-209, 144, 14),
        (-221, 207, 7),
        (-362, 186, 9),
        (-138, 45, 9),
        (245, 175, 15),
        (288, 372, 12),
        (-171, 541, 11),
        (234, 761, 17),
        (193, 789, 7),
        (-97, 1066, 9),
        (214, -16, 6),
    ]:
        air += c(x, y, s * 2, "@glow", o=0.7) + star(x, y, s, "fffff4", 11)
    for x, y, s, t in [
        (-320, 478, 1.2, 23),
        (-182, 597, 0.95, 80),
        (-111, 652, 0.72, 151),
        (8, 697, 0.84, 60),
        (174, 697, 1.15, 77),
        (332, 709, 2.3, 63),
        (-360, 1000, 2.3, -51),
        (131, 1116, 1.3, -26),
        (-157, 404, 0.53, 13),
    ]:
        air += at(petal(), x, y, s * 0.84, s, t)
    return air
