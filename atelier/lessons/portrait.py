"""Original line drawings for the R7 exercise. Small rig, no bitmap input."""

from ..roles.pen import p, l, e, c, at, clip, grad, rad


INK = "624e4c"
HAIR = "886f62"


def stroke(d, col=INK, w=2.2, o=0.82):
    return l(d, col, w, o)


def shape(d, f, s=INK, w=2.6):
    return p(d, f, s, w)


def twin(fn):
    return "".join(at(fn(i), 0, 0, i, 1) for i in (-1, 1))


def materials():
    return "".join(
        [
            grad("skin", "fadaca", "fff0e8", "ffede4"),
            grad("locks", "ebd6c7", "f8e3d1", "eed5c1", "fee6ce"),
            grad("hair", "ebd2c4", "f1ddcb", "f7e3cf", "fce8d2"),
            grad("under", "b08d82", "e5c8b5", "f6e0c9"),
            grad("bow", "cecee9", "afb1d3", "c7c9e3"),
            grad("navy", "737897", "555d7c", "494f69"),
            grad(
                "iris", (0, "273c37"), (0.34, "506955"), (0.65, "94b48e"), (1, "e5e4ad")
            ),
            grad("white", "dfd2c9", "fff9f6", "fffefc"),
            grad("cloth", "fbf2e7", "fff9ed", "f6ebde"),
            rad("rose", (0, "f28883", 0.43), (0.58, "ffa497", 0.20), (1, "ffaca1", 0)),
            rad("shine", (0, "fffde3", 0.94), (1, "fff5cd", 0)),
            grad("pleat", "5b607e", "8990af", "555a78", axis=(0, 0, 1, 0)),
            grad("wood", "c49273", "93644d", "6f4943"),
            grad("shoe", "b48868", "825344", "603e3c"),
            grad("sock", "e6e1e1", "fffefa", "efe5d8", axis=(0, 0, 1, 0)),
            grad("leg", "ecc4b6", "ffebdb", "ffe3d5"),
            grad("gold", "fff6a6", "ffe09a", "e9b461"),
            grad("ink", "5a4743", "352e2c", "725952", axis=(0, 0, 1, 0)),
        ]
    )


def eye(sign, wide, soft, redrawn):
    # Single local coordinate system per eye. Catchlights remain on the lighting side.
    eyeid = "iris" + str(sign + 2)
    opening = "M-44 1 Q-39 -28 -15 -32 C11 -40 35 -25 41 1 Q37 23 12 30 Q-30 37 -44 1Z"
    inside = e(2, 1, 23.6, 31.3, "@iris", "494237", 2.3)
    inside += p("M-21 -2Q-10 2 -3 -5Q10 -11 25 1L26 -35H-21Z", "30483f", o=0.6)
    inside += p(
        "M-17 8Q-9 4 -4 2 Q-8 14 -4 17L-15 14Z M19 7L10 0L13 12Z", "d8ebbb", o=0.47
    )
    inside += e(1, -1, 7.5, 10.5, "37493c", "354334", 1.1) + e(
        1, -2, 5.5, 7, "758d70", o=0.65
    )
    inside += e(1, 20, 18, 13, "@shine") + e(2, 21, 10.7, 6.5, "f9f5c7", o=0.8)
    inside += stroke(
        "M-13 -3Q-15 4 -11 11M-15 -1L-11 1M-15 2L-12 4M-14 6L-11 8M15 3L18 5M15 6L18 8M14 10L16 12",
        "546d54",
        1.15,
        0.72,
    )
    inside += (
        at(e(0, 0, 7.3, 4.6, "fffef9"), -9 * sign, -17, 1, 1, -36 * sign)
        + c(-2 * sign, -12, 1.8, "fff")
        + at(e(0, 0, 4.1, 2.1, "fff"), 19, 12, 1, 1, -22)
        + e(-20, 12, 2.8, 1.6, "fff")
    )
    inside += p("M-40 -1Q-7 -37 43 -7V-42H-42Z", "62493d", o=0.16)
    if redrawn and sign == -1:
        opening = (
            "M-44 -6 Q-22 -32 4 -32 C39 -31 46 -11 36 8 Q26 32 5 30 Q-21 29 -44 -6Z"
        )
        inside = at(inside, 4, 0, 1, 1, 5)
    result = p(opening, "@white") + clip(eyeid, opening, inside)
    result += p(
        "M-45 9C-47 -16 -25 -37 -4 -38Q18 -40 36 -19 Q43 -9 45 -9L38 -11Q44 -3 43 10C34 -5 34 -29 4 -31 Q-26 -33 -45 9Z",
        "@ink",
    )

    result += p(
        "M23 -26Q37 -20 45 -29Q43 -21 33 -20 M35 -15Q44 -8 51 -11Q45 -6 40 -7 M40 -3Q49 3 55 0Q51 6 41 4",
        "594442",
    )
    result += stroke(
        "M-42 -8Q-26 -41 7 -35M-34 -28Q-18 -46 7 -41", "624842", 1.35, 0.62
    )
    result += p("M-14 28 Q-2 35 16 28 Q7 34 -10 32 Z", "775749") + stroke(
        "M26 23l2 1M30 21l2 1", "78544c", 1.3, 0.74
    )
    if redrawn and sign == -1:
        top = "M-47 0 Q-29 -33 1 -37 C30 -43 54 -18 37 12 Q41 -31 8 -29 Q-18 -32 -47 0Z"
        result = p(opening, "@white") + clip(eyeid, opening, inside) + p(top, "@ink")
        result += p(
            "M32 -28 Q42 -21 45 -28L39 -17 M38 -17 Q43 -10 50 -16Q47 -10 39 -7 M-13 24Q3 31 15 28Q2 34 -13 24Z",
            "58443d",
        )
        result += stroke(
            "M-37 -21 Q-10 -48 16 -39 M-35 -14Q-17 -35 5 -33 M28 23L30 22",
            INK,
            1.5,
            0.66,
        )
    if not soft:
        result += stroke("M-32 17Q-7 43 24 25", "765149", 1.25, 0.58)
    brow = p("M-44 -68Q-15 -100 42 -64Q-5 -90 -44 -65Z", "7c6259", o=0.89)
    return at(result + brow, 0, 0, wide * sign, 1)


def head(r):
    q = r["turn"]
    d = r["chin"]
    mid = -q * 57
    face = f"M-154 155 C-161 212 -145 273 {-129 + q * 4} 316 Q{-117 + q * 2} 358 {-94 - q * 11} 369 C{-76 - q * 12} 386 {d - 13} 417 {d} 419 Q{d + 7} 421 {d + 19} 416 Q{100 - q * 31} 386 {113 - q * 12} 336 C149 273 164 170 102 89 Q-37 21 -154 155Z"
    a = at(
        shape("M-1 16C31 -42 57 43 1 67Z", "fbdacb")
        + stroke("M8 40Q21 1 23 30Q23 43 14 46"),
        116 - q * 17,
        269,
    )
    a += shape(face, "@skin", INK, 3)
    a += clip(
        "shadow",
        face,
        p(
            "M-157 175L-98 87 Q-109 186 -73 232 Q-80 200 -74 172 Q-60 246 8 286L1 255L37 272L33 155L112 242 L117 329Q181 222 178 42L-170 20Z",
            "cf8372",
            o=0.17,
        ),
    )
    for s in (-1, 1):
        x = r["eyes"][s]
        y = 277 + (1 if s == -1 else -1) * q * 3
        cheek = x + s * 9
        a += e(cheek, 328, 45, 26, "@rose")
        a += at(
            stroke(
                "M-12 -6l-5 12M-3 -7l-6 14M5 -6l-5 13M13 -5l-6 12", "cd7e70", 1.3, 0.67
            ),
            cheek,
            328,
        )
        a += at(eye(s, r["widths"][s], r["lash"], r["redrawn"]), x, y)
    a += e(mid, 315, 4.7, 5.5, "e5ac95", o=0.33) + stroke(
        f"M{mid + 0.6} 320v1.4", INK, 1.8
    )
    mx = d * 0.88 + mid * 0.12
    a += stroke(f"M{mx - 12} 364q3 -2 8 -2 M{mx + 5} 362q5 0 8 2", INK, 2.15)
    return a


def ribbon(r):
    u = r["turn"]

    def wing(s):
        tail = shape(
            "M69 -22C102 28 196 -14 238 91 Q241 124 208 155 C208 202 284 236 301 316 Q271 365 267 427 C276 478 303 475 265 514 Q236 555 171 509 L73 150Z",
            "@bow",
            "615d77",
            3,
        )
        tail += p(
            "M195 144Q239 191 267 236L228 184Q260 253 251 358Q263 344 272 343Q216 432 270 478Q257 412 294 327Q265 363 271 305Z M220 72Q160 13 87 38L161 196Z",
            "898cae",
            o=0.67,
        )
        tail += stroke(
            "M256 255Q259 320 287 328M272 460Q230 411 267 349", "79799b", 2, 0.65
        )
        tail += shape(
            "M8 -4Q74 -75 140 -53C162 -42 140 7 154 39Q161 69 124 64L19 24Z",
            "@bow",
            "615d77",
            3,
        )
        tail += p(
            "M11 4Q57 -33 84 -16Q84 -3 24 2Q81 -11 84 -16Q67 -4 16 12Z M148 -38Q140 17 84 36 Q147 61 148 43Z",
            "8c8cac",
            o=0.64,
        )
        tail += stroke("M10 6Q48 -19 73 -19 M22 14Q49 25 85 20", "767396", 2.2, 0.73)
        return at(tail, 0, 0, 1 + 0.08 * s * u, 1)

    return at(
        twin(wing)
        + shape("M-25 13Q-25 -25 -6 -17Q2 -11 11 -16Q27 -24 23 15Z", "@bow", "615d77"),
        u * 34,
        0,
    )


def back(r):
    z = shape(
        "M-192 130C-242 320 -160 405 -311 647Q-405 822 -281 919Q-174 989 -130 915Q36 973 129 922C378 1000 395 770 316 636C184 429 222 192 178 124Z",
        "@under",
        HAIR,
    )

    def tail(s):
        return (
            shape(
                "M170 186C227 352 167 415 299 646Q399 817 304 900Q330 824 273 788 Q222 698 161 637L152 502Q209 287 170 186Z",
                "@locks",
                HAIR,
            )
            + p("M185 345C196 488 308 642 303 718Q222 564 185 490Z", "b98670", o=0.34)
            + stroke(
                "M223 583C296 701 373 761 342 885M231 451C241 574 434 725 346 880 M217 648C260 717 304 775 274 898 M203 582Q287 744 291 801 M265 720Q328 813 307 872 M185 499Q251 635 250 701",
                HAIR,
                1.5,
                0.73,
            )
        )

    return z + twin(tail)
