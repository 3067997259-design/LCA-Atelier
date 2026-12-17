"""Eye and mouth registration study in the color anchor's own crop coordinates.
Authored paths; no tracing engine, raster source, or other face in the SVG.
"""

import numpy as np
from .fetch import RAW
from .catalog import SOURCE
from ..roles.pen import p, l, at, e, clip, grad, rad, save_art
from ..common import new_run, save, digest, seal, verify
from ..c_measure import need, evidence

COLOR = (498, 471, 1025, 1057)
V1 = "20261214T151456Z-02d-package-42da1f25bb"
FIRST = (721, 681, 1485, 1531)
INK = "594c49"


def pen(points, widths, ink=INK, opacity=0.8):
    pts = np.array(points, dtype=float)
    widths = np.asarray(widths)
    need(pts.shape == (4, 2) and widths.shape == (4,), "Bezier controls")
    t = np.linspace(0, 1, 61)
    b = np.stack(
        [(1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t**3], axis=1
    )
    xy = b @ pts
    tang = np.gradient(xy, axis=0)
    normal = tang[:, ::-1] * np.array([-1, 1])
    delta = (
        normal
        / np.maximum(1e-8, np.linalg.norm(normal, axis=1, keepdims=True))
        * (b @ widths[:, None])
        / 2
    )
    contour = np.vstack((xy + delta, (xy - delta)[::-1]))
    return p(
        "M" + "L".join("%.2f %.2f" % tuple(pt) for pt in contour) + "Z", ink, o=opacity
    )


def eye():
    # Near eye drawn at full local scale, pigment extending well below the upper lid.
    d = "M238 209 Q252 154 311 139 Q404 110 444 169 Q436 228 409 236 Q377 252 345 259 Q247 280 238 209"
    iris = "M312 225 C293 190 302 147 330 139 C375 120 410 173 404 232 L351 258 Q333 254 317 240Z"
    inside = (
        p(iris, "@j", "4f4944", 5, 0.9)
        + clip(
            "irisArc",
            iris,
            p("M294 214Q339 181 367 189Q402 185 423 181L410 272H318Z", "d7efc5", o=0.43)
            + p(
                "M292 232Q346 183 346 173Q370 184 414 163L394 110L274 134Z",
                "334d49",
                o=0.56,
            )
            + p("M305 181Q342 176 355 138L328 139Z", "99c9b6", o=0.3)
            + e(357, 197, 15.5, 16.6, "35433b", "44463b", 1.7, 0.78)
            + at(e(0, 0, 24, 13, "fffacc", o=0.8), 369, 230, 1, 1, -22)
            + l(
                "M385 188Q391 198 387 211M383 193L391 194M385 199L393 200M385 205L390 208M326 202Q329 216 340 219",
                "45634c",
                2.3,
                0.65,
            ),
        )
        + p("M240 226Q292 137 427 171L445 120L299 107L224 182Z", "65515a", o=0.15)
    )
    return (
        clip("opening", d, p(d, "@ivory") + inside)
        + pen(
            [(230, 208), (260, 108), (408, 85), (458, 171)],
            (1, 37, 18, 4),
            "564847",
            0.73,
        )
        + pen(
            [(237, 217), (246, 142), (368, 86), (454, 170)],
            (5, 14, 31, 6),
            "423735",
            0.84,
        )
        + pen(
            [(248, 209), (269, 133), (389, 117), (432, 163)],
            (3, 11, 10, 0.5),
            "393333",
            0.74,
        )
        + pen(
            [(242, 199), (248, 157), (321, 96), (398, 128)],
            (2, 5, 8, 2),
            "725a55",
            0.61,
        )
        + pen(
            [(220, 163), (227, 150), (243, 139), (255, 132)],
            (4, 7, 5, 1),
            "625450",
            0.65,
        )
        + pen(
            [(237, 162), (249, 143), (270, 130), (299, 117)],
            (4, 9, 4, 0.6),
            "625450",
            0.48,
        )
        + pen(
            [(330, 264), (351, 256), (397, 234), (413, 231)],
            (1.2, 6, 7, 2),
            "645951",
            0.78,
        )
        + at(e(0, 0, 12, 9, "fffff9", o=0.96), 364, 163, 1, 1, 27)
        + e(356, 175, 2.8, 2.5, "fffef1")
        + pen(
            [(300, 241), (317, 232), (323, 225), (333, 225)],
            (6, 13, 11, 4),
            "fffcf8",
            1,
        )
    )


def far():
    d = "M58 355Q53 298 116 293Q179 298 182 374L153 402Q77 435 58 355"
    iris = "M121 381Q90 324 122 309C150 296 184 338 180 371L152 399Q137 396 121 381"
    return (
        clip(
            "farOpening",
            d,
            p(d, "@ivory")
            + p(iris, "@j", "5b5850", 5, 0.94)
            + p(
                "M106 321Q119 389 144 383Q138 362 159 340L158 294L122 296Z",
                "314d45",
                o=0.46,
            )
            + at(e(0, 0, 10.4, 15, "3e493f", o=0.87), 148, 349, 1, 1, -30)
            + at(e(0, 0, 14, 10, "fffac7", o=0.8), 162, 374, 1, 1, -38)
            + l("M131 355Q133 360 138 365M151 362L153 366", "5d7963", 2, 0.58),
        )
        + pen(
            [(56, 368), (37, 281), (122, 254), (163, 328)],
            (1, 20, 20, 1),
            "534341",
            0.64,
        )
        + pen(
            [(70, 399), (39, 347), (84, 253), (162, 307)],
            (8, 24, 20, 2),
            "422f32",
            0.84,
        )
        + pen(
            [(87, 406), (59, 378), (67, 281), (159, 312)], (4, 16, 5, 1), "4f3e40", 0.68
        )
        + pen(
            [(17, 336), (40, 372), (62, 388), (79, 398)], (3, 11, 13, 2), "483737", 0.8
        )
        + pen(
            [(37, 310), (65, 292), (132, 286), (168, 295)],
            (4, 10, 4, 2),
            "60514e",
            0.67,
        )
        + pen(
            [(149, 408), (154, 395), (170, 379), (186, 376)],
            (4, 8, 5, 2),
            "544343",
            0.74,
        )
        + at(e(0, 0, 9, 6.7, "fffffc"), 144, 325, 1, 1, 21)
        + e(140, 335, 2.4, 2.6, "fffffa")
        + pen(
            [(103, 397), (124, 389), (129, 376), (136, 374)],
            (7, 17, 11, 3),
            "fffcf9",
            1,
        )
    )


def drawing():
    skin = p(
        "M0 0H527V349Q495 385 474 440Q448 502 319 559Q233 574 134 514C97 476 145 488 48 391L0 326Z",
        "@milk",
    )
    cheek = e(374, 293, 85, 66, "@rose") + e(144, 435, 67, 57, "@rose")
    for x, y, h, k in [
        (354, 274, 50, -2),
        (373, 270, 46, -3),
        (390, 261, 32, -1),
        (128, 438, 36, 2),
        (142, 420, 36, 1),
        (160, 415, 34, 3),
    ]:
        cheek += pen(
            [(x, y), (x + k, y + 6), (x + k, y + h - 5), (x + k, y + h)],
            (4, 9, 7, 3),
            "a57169",
            0.57,
        )
    jaw = (
        pen([(12, 341), (75, 422), (82, 406), (114, 478)], (0, 9, 6, 9), "3c3134", 0.86)
        + pen(
            [(114, 478), (132, 547), (246, 567), (319, 559)],
            (8, 10, 6, 8),
            "433839",
            0.92,
        )
        + pen(
            [(319, 559), (432, 505), (468, 465), (500, 389)],
            (8, 6, 4, 2),
            "564548",
            0.72,
        )
    )
    fringe = p(
        "M0 0H527V159Q470 175 429 126Q340 133 268 102Q199 80 124 11Q188 181 223 280Q61 246 17 22L1 184Z",
        "@beige",
    )
    fringe += (
        pen([(121, 5), (189, 89), (302, 126), (402, 124)], (4, 8, 4, 1))
        + pen([(121, 6), (159, 134), (212, 323), (306, 329)], (6, 9, 5, 1))
        + pen([(87, -6), (108, 145), (159, 197), (241, 263)], (6, 7, 6, 2))
    )
    fringe += pen([(18, 9), (55, 238), (172, 271), (229, 280)], (5, 8, 5, 4))
    fringe += pen(
        [(121, 9), (181, 37), (281, 95), (412, 106)], (3, 4, 6, 2), "877466", 0.39
    )
    fringe += pen([(179, 64), (201, 40), (244, 30), (280, 32)], (7, 9, 5, 3))
    fringe += pen([(79, 265), (90, 259), (101, 259), (117, 261)], (4, 7, 6, 2))
    wisps = pen([(340, -10), (404, 88), (438, 221), (393, 358)], (4, 9, 7, 5)) + pen(
        [(385, 65), (430, 138), (430, 311), (394, 374)], (3, 4, 6, 6)
    )
    wisps += pen([(423, 139), (490, 335), (407, 483), (400, 562)], (3, 9, 5, 1)) + pen(
        [(15, 10), (-3, 159), (7, 283), (68, 399)], (6, 8, 7, 4)
    )
    wisps += pen([(0, 437), (13, 462), (66, 500), (107, 468)], (4, 7, 4, 2))
    return [
        ("paper", p("M0 0H527V586H0Z", "ebdace")),
        ("skin", skin),
        ("blush", cheek),
        ("face-edge", jaw),
        ("forehead", fringe),
        ("near", eye()),
        ("far", far()),
        (
            "lip",
            pen(
                [(256, 438), (262, 442), (284, 442), (291, 441)],
                (4, 9, 7, 3),
                "735f59",
                0.88,
            ),
        ),
        ("wisps", wisps),
    ]


def build():
    g = evidence(V1, "02d-package")
    need(digest(RAW / "color.jpg") == SOURCE, "Wrong color reference")
    defs = (
        grad("j", (0, "424e45"), (0.37, "527363"), (0.72, "a4be96"), (1, "e5e0b7"))
        + grad("ivory", "b1a09a", "fff9f4", "fffdfd")
        + grad("milk", "ead2c7", "ffebe3", "ffefe8", "f8d8cb")
        + grad("beige", "e6d0c1", "efddd1", "e1c4b5")
        + rad("rose", (0, "f6a99b", 0.65), (1, "f6b5ac", 0))
    )
    out = new_run("02d1-gaze")
    im = save_art(out, "pencil", (0, 0, 527, 586), drawing(), defs, 3)
    need(im.getextrema()[3] == (255, 255), "Incomplete backing")
    save(
        out / "trial.json",
        dict(
            hash=SOURCE,
            crop=COLOR,
            other=digest(g / "portrait.png"),
            other_crop=FIRST,
            method="Manually plotted face fragment with variable-width cubic strokes. Same pose study only. No imported bitmap or embedded image.",
            reused=[
                "eye reflections on the same side",
                "eyelid breaks",
                "low chroma",
                "short near-horizontal mouth",
            ],
            unknown=[
                "identity in a new view",
                "general automatic curve fitting",
                "unseen characters",
            ],
        ),
    )
    seal(out)
    print("GAZE", out.name, verify(out))


if __name__ == "__main__":
    build()
