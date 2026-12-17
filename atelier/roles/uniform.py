"""Shared clothing patterns in head-height units. Local limb coordinates permit rotation."""

from .pen import at, p, l, strokes, star, rect, clip
from .fabric import SKIN, NAVY, CLOTH, INK, scarf
from .torso import cuff


def mary(style="front"):
    if style == "profile":
        return (
            p(
                "M-24 -59Q-15 -67 17 -69Q38 -31 70 -26Q93 -24 96 -11Q97 1 76 0L33 0Q19 -8 8 -8L7 0L-24 0Z",
                "@leather",
                "533446",
                1.95,
            )
            + p(
                "M-23 -16Q0 -20 32 -10Q70 -3 95 -13L95 -6Q74 5 33 -1Q15 -9 8 -8L7 0L-24 0Z",
                "473443",
            )
            + p(
                "M-16 -65L14 -77Q22 -37 64 -28Q50 -31 43 -24Q31 -36 -4 -39Z",
                "@cream",
                CLOTH,
                1.2,
            )
            + p("M9 -41Q18 -59 30 -54L38 -48Q25 -52 19 -32Z", "@leather", INK, 1.5)
            + rect(10, -46, 11, 9, "@gold", INK, 1, 2)
            + l("M13 -42L20 -43", "8e523e", 1)
            + l("M56 -23Q73 -26 82 -19M-18 -27L-16 -40", "ffc195", 2)
            + l("M42 -5L77 -5", "b47660", 1.45)
        )
    if style == "back":
        return (
            p("M-24 -62Q0 -55 22 -62Q32 -8 25 0H-25Z", "@leather", "533446", 1.8)
            + p("M-25 -13H26L25 0H-25Z", "483647")
            + l("M-20 -46Q-3 -39 21 -46M-25 -15H25M-2 -41V-21", "d39377", 1.5)
        )
    return (
        p(
            "M-20 -69L19 -67Q22 -48 32 -25Q42 0 2 0Q-39 1 -32 -23Q-19 -42 -20 -69Z",
            "@leather",
            "553544",
            2,
        )
        + p("M-32 -22Q-37 -4 1 -5Q32 -4 34 -21Q39 0 1 0Q-38 1 -32 -22", "473240")
        + p("M-16 -70L15 -70L21 -35Q0 -41 -21 -34Z", "@cream", CLOTH, 1.4)
        + p("M-25 -55Q-2 -60 23 -54L25 -44Q0 -49 -24 -45Z", "@leather", INK, 1.6)
        + p("M-20 -55L-7 -56L-7 -46L-20 -45Z", "@gold", INK, 1)
        + rect(-18, -53, 8, 5, "98604e")
        + l("M-18 -51H-14", "f4c76b", 1.2)
        + l("M-27 -19Q-22 -32 -5 -30M0 -30L5 -29M27 -19L25 -24", "ffbf9d", 2.45)
        + l("M-29 -11Q0 -2 29 -11", "c58669", 1.45)
        + star(-21, -27, 3, "fffce5")
    )


def shin(style="front"):
    return (
        p(
            "M-31 0Q-31 43 -33 69Q-30 102 -22 140Q-16 195 -17 258L16 265Q21 206 29 147Q38 98 34 80Q25 40 29 0",
            "@peach",
            SKIN,
            1.84,
        )
        + p(
            "M-30 26Q-24 83 -17 101L-23 97Q-7 177 -10 235L-17 237Q-13 182 -29 110Q-35 67 -30 26",
            "@skinD",
        )
        + p(
            "M-24 227Q-29 212 -21 207L-24 193Q-19 187 -23 175Q-28 167 -21 162Q-4 158 24 162Q30 171 25 176Q31 192 22 200Q29 207 24 215Q25 232 19 236L19 282L-19 282L-21 242Q-27 237 -24 227Z",
            "@cream",
            CLOTH,
            1.65,
        )
        + p(
            "M-22 176Q-2 179 24 171Q10 179 -13 180Q-7 188 18 195L8 197Q13 201 22 202Q17 206 -15 195Q-2 218 17 218Q-9 219 -18 212Q-12 228 17 238L-13 236L-19 266L-21 232Q-24 224 -19 221Q-28 211 -19 206L-21 197Q-12 191 -22 176",
            "@shade",
        )
        + strokes(
            [
                (
                    "M-23 174Q-2 179 26 174M-22 190Q-19 186 -8 192M22 200L14 201M-18 220L0 229M-21 242L-13 247M22 210L18 212",
                    CLOTH,
                    1.13,
                )
            ]
        )
        + "".join(l(f"M{x} 164v8", "b8a0a2", 0.88) for x in range(-18, 23, 5))
        + at(mary(style), 0, 338)
    )


def upper():
    return (
        p(
            "M-50 0L48 2Q38 89 29 168Q32 204 29 207Q-1 216 -31 207Q-30 191 -36 173Q-52 102 -50 0",
            "@skin",
        )
        + l(
            "M-50 0Q-52 102 -36 173Q-30 191 -31 206M48 2Q38 89 29 168Q32 204 29 207",
            SKIN,
            1.87,
        )
        + p("M-49 54Q-25 91 37 79L46 9L-46 0Z", "@skinD")
        + p(
            "M-41 103Q-33 133 -19 157Q-32 147 -29 174Q-32 188 -17 199L-28 220Q-31 176 -35 173Z",
            "@skinD",
        )
    )


def leg(style, tilt=0):
    return (
        at(shin(style), 0, 202, 1, 1, tilt)
        + upper()
        + l("M-31 202L-31 216M29 199L29 213", SKIN, 1.8)
        + p("M-11 212Q0 215 12 209Q7 219 -9 217", "e5a09a", o=0.66)
    )


def skirt(width=1, view="front", breeze=0):
    # A soft fan of eight pleats. Both pinstripes follow the moving hem.
    taper = 101 if view == "profile" else 156

    def project(x, y):
        return (
            round(x * ((1 - y) * 72 + y * taper) * width + breeze * y * y, 1),
            round(
                465
                + 231 * y
                - (x * x * 19 + abs(x) * breeze * 0.095) * y
                - breeze * 0.19 * x * y,
                1,
            ),
        )

    def point(x, y):
        a, b = project(x, y)
        return f"{a} {b}"

    def stripe(y):
        return "M" + "L".join(point(i / 32, y) for i in range(-32, 33))

    shell = (
        "M"
        + point(-1, 0)
        + "Q"
        + point(-1.12, 0.46)
        + " "
        + point(-1, 1)
        + "L"
        + "L".join(point(i / 32, 1) for i in range(-31, 33))
        + "Q"
        + point(1.12, 0.46)
        + " "
        + point(1, 0)
        + "Q0 472 "
        + point(-1, 0)
        + "Z"
    )
    body = p(shell, "@pleat", NAVY, 2.3)
    folds = ""
    n = 5 if view == "profile" else 9
    for j in range(n):
        m = -1 + (2 * j + 1) / n
        a, b = m - 0.94 / n, m + 1.35 / n
        folds += p(
            f"M{point(a, 0.05)} Q{point(a - 0.02, 0.53)} {point(a - 0.01, 1.02)} L{point(b, 1.02)} Q{point(m + 0.62 / n, 0.6)} {point(m + 0.77 / n, 0.08)}Z",
            "@hem",
        )
        folds += p(
            f"M{point(b, 0.09)} L{point(m + 0.7 / n, 0.63)} L{point(b, 1.04)} L{point(b + 0.03, 1.04)}Z",
            "3e406a",
            o=0.86,
        )
        folds += l(
            f"M{point(a, 0.3)} Q{point(a, 0.65)} {point(a - 0.01, 1)}", NAVY, 1.1, 0.8
        ) + l(
            f"M{point(a + 0.014, 0.57)}L{point(a + 0.014, 0.86)}", "a8b1d9", 1.05, 0.9
        )
    detail = l(stripe(0.919), "fff7e5", 4) + l(stripe(0.953), "ffe9d6", 1.45)
    band = p("M-73 465Q0 474 73 465L77 492Q0 503 -77 492Z", "@navy", NAVY, 1.8) + l(
        "M-69 469Q0 477 69 469", "acafd2", 1.6
    )
    return (
        body
        + clip("fan", shell, folds + detail)
        + l(shell, NAVY, 2)
        + at(band, 0, 0, width, 1)
    )


def sleeve():
    # Measurement from shoulder pivot to cuff is 158+149.
    return (
        p(
            "M-31 -11Q-3 -28 19 -3Q35 14 29 52Q21 114 38 178Q47 201 45 217Q58 267 29 291L20 302Q-1 311 -24 298Q-52 279 -49 236Q-51 218 -41 201Q-28 130 -37 64Q-54 12 -31 -11Z",
            "@cotton",
            CLOTH,
            1.9,
        )
        + p(
            "M-35 -5Q-5 -21 12 -3Q-16 -10 -23 31Q-22 15 -16 10Q-31 42 -21 76Q-31 64 -32 32Q-46 49 -35 -5M-24 65Q-24 111 -12 147Q-18 131 -22 119Q-17 163 -38 212Q-28 205 -14 202Q-44 233 -12 285L-8 267L3 293Q22 276 24 253L26 281Q36 277 48 246Q44 288 11 300L-20 298Q-53 276 -46 220Q-24 156 -35 68Z",
            "@shade",
        )
        + p(
            "M10 9Q31 24 20 72L17 46L12 97Q0 62 4 45M-8 179Q21 125 29 194L22 180L32 220Q-5 183 -18 224L-4 192Z",
            "fffef4",
            o=0.85,
        )
        + strokes(
            [
                (
                    "M-39 81L-28 103M-33 191Q-27 170 -14 153M-32 216L-22 206M11 164Q36 188 32 216M-30 256L-19 281M12 290Q35 270 36 246M-19 82Q-30 42 -14 24M-31 -4Q-21 -9 -12 -7",
                    CLOTH,
                    1.26,
                )
            ]
        )
        + at(cuff(), 0, 300, 0.78, -0.87)
    )


def hand():
    return (
        p(
            "M-17 1L-16 26L-25 42Q-25 51 -18 46L-12 39L-13 64Q-12 74 -6 69Q-2 80 3 71Q12 76 12 64Q19 66 19 57L19 31L16 15L15 0Z",
            "@hand",
            INK,
            1.55,
        )
        + p("M-16 5L15 5L15 17Q-2 12 -12 22L-13 34L-22 45L-16 27Z", "@skinD")
        + l("M-6 69L-5 45M3 71L4 45M12 64L12 44M-12 39L-10 31M-12 38L-6 34", SKIN, 1.21)
    )


def arm():
    return at(hand(), 0, 301) + sleeve()


def torso(view="front"):
    profile = view == "profile"
    slim = 0.76 if profile else 1
    skin = (
        p(
            "M-27 164L27 164L29 226L65 245L50 284L-57 282L-63 240Q-23 238 -27 164",
            "@peach",
            SKIN,
            1.7,
        )
        + p("M-27 186L27 175L27 204L-26 225Z", "@skinD")
        + at(
            p("M-64 375H64Q52 405 77 480H-77Q-54 411 -64 375", "@skin", SKIN, 1.65)
            + p("M-62 423Q-26 409 1 421T63 418V398H-62Z", "@skinD"),
            0,
            0,
            slim,
            1,
        )
    )
    if view == "front":
        skin += l("M0 439L-1 445", SKIN, 1.9)
    top = "M-80 239L-32 225L0 270L32 225L80 240L83 289Q83 342 71 372L83 403Q72 415 58 409Q43 404 32 412Q15 420 3 411Q-12 404 -27 411Q-42 417 -49 411Q-65 406 -78 412L-84 405Q-76 395 -72 366Q-88 319 -80 239Z"
    if profile:
        top = "M-48 245L-23 228L27 226Q43 244 55 288Q80 334 54 357L53 370L70 407Q54 401 42 411T11 412Q-8 404 -29 414L-66 407L-52 370Q-62 278 -48 245Z"
    texture = p(
        "M-91 266Q-46 283 -51 369L-38 339Q-34 359 -23 362Q-28 351 -24 345Q-15 361 8 360Q25 356 35 344Q40 355 29 362Q48 354 60 338L66 298Q84 274 90 257V412L68 418Q61 381 42 389L34 408Q33 390 15 389Q-3 382 -5 394L-17 384Q-44 378 -53 410L-98 421Z",
        "@shade",
    )
    texture += p("M-73 370Q0 389 71 370L78 379Q-5 393 -74 379Z", "fff7e6") + strokes(
        [
            (
                "M-75 373Q0 384 76 373M-47 406Q-41 398 -44 388M-20 399L-14 412M20 414Q28 407 25 394M62 406L58 392M-62 316Q-56 344 -31 353M64 327L52 350",
                CLOTH,
                1.15,
            ),
            ("M-70 402L-61 397M9 404L7 390M41 398L43 391", "fff8d5", 3.6),
        ]
    )
    blouse = p(top, "@cotton", CLOTH, 1.9) + clip("blouse", top, texture)
    if profile:
        collar = (
            p(
                "M-57 231Q-15 210 32 233L66 286L59 307Q29 245 -62 300Z",
                "@navy",
                NAVY,
                1.7,
            )
            + l("M-57 287Q22 243 59 293", "fff5e1", 2.5)
            + at(scarf(), 62, 289, 0.21, 0.7, -7)
        )
    elif view == "back":
        collar = p(
            "M-84 239Q0 208 84 239L79 315Q0 321 -79 315Z", "@navy", NAVY, 1.87
        ) + l("M-76 245L-71 307Q0 313 71 307L76 245", "fff2db", 3.5)
    else:
        half = p(
            "M-31 222Q-91 231 -102 256Q-55 249 0 302L0 271Q-26 247 -31 222Z",
            "@navy",
            NAVY,
            1.6,
        ) + l("M-90 249Q-47 248 -1 293", "fff2da", 3)
        collar = half + at(half, 0, 0, -1, 1) + at(scarf(), 0, 294, 0.627, 0.66)
    return skin, blouse + l(top, CLOTH, 1.75), collar
