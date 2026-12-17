"""Pose library. Each drawing calls the shared garment, hair and face patterns."""

from .pen import at, p, l, rect, strokes, clip
from .fabric import (
    SKIN,
    CLOTH,
    HAIR,
    INK,
    NAVY,
    scarf,
    pin,
    brooch,
)
from .locks import cap, fringe
from .face import head, features
from .heads import (
    nape,
    frontface,
    expression,
    frontcap,
    bar,
    bowfront,
    sidelock,
    profile,
    profile_bow,
    sidehair,
)
from .uniform import torso, leg, skirt, arm, shin, hand
from .torso import cuff


def united(xs):
    return "".join(v for k, v in xs)


def tilted(mood="breeze", roll=26):
    return at(
        at(
            head() + features(mood) + cap() + fringe() + at(pin(), 181, 146, 1, 1, -4),
            -265,
            -239,
        ),
        0,
        107,
        0.681,
        0.681,
        roll,
    )


def forelock():
    return (
        p(
            "M65 141C66 214 49 239 66 301C78 345 105 366 131 334Q123 344 111 342Q95 339 90 303Q84 243 88 149",
            "@curl",
            HAIR,
            1.6,
        )
        + p("M66 167Q70 222 75 241L71 229Q68 297 91 331Q54 301 66 167", "@glaze")
        + l("M78 157Q58 236 95 324M56 174C69 247 28 350 113 355", HAIR, 1.02)
        + l("M85 199L84 219M85 233Q86 290 110 338", "fff6d6", 2)
    )


def album():
    return (
        rect(-63, -95, 126, 183, "554353", "443040", 2, 5)
        + rect(-60, -97, 123, 175, "fff1d6", "915f58", 1.4, 3)
        + l("M-50 83L59 83", "f7dcbe", 2.4)
        + rect(-63, -99, 126, 180, "658d93", "453e56", 1.8, 4)
        + rect(-56, -91, 112, 165, None, "e6c790", 1.5, 3)
        + l("M-48 -97L-48 80", "3d6473", 3)
        + rect(-20, -65, 50, 3, "f9dfaa")
        + rect(-11, -58, 32, 1.25, "efce94")
        + at(brooch(), 4, -13, 1.67)
        + l("M14 85L16 102L21 99L25 103L24 86", "b77163", 3.2)
    )


def folded():
    # Shoulder at 0,0. Elbow to the right, hand comes back across the book.
    return (
        p(
            "M-26 -6Q19 -36 33 24Q35 94 54 137Q63 152 45 189Q33 211 -30 216L-91 201L-85 147Q-59 143 -29 131Q-33 93 -39 59Q-45 24 -26 -6",
            "@cotton",
            CLOTH,
            1.91,
        )
        + p(
            "M-33 23Q-26 6 -6 -7Q-21 18 -13 63Q-24 51 -20 41Q-25 69 -6 126L-25 128Q-32 90 -34 69M-79 166Q-33 119 20 143Q-20 135 -27 159L-53 163L-42 174Q-50 179 -34 198Q9 206 32 185Q8 212 -39 212L-88 199",
            "@shade",
        )
        + l(
            "M-33 129Q-2 118 7 126M-6 135Q-28 137 -51 152M-57 174Q-6 191 16 178M14 115Q24 134 27 153M-26 45L-21 77",
            CLOTH,
            1.48,
        )
        + at(cuff(), -82, 174, 0.86, 0.89, 93)
        + p(
            "M-98 153Q-111 144 -119 143L-150 138Q-164 138 -158 146L-169 146Q-175 151 -168 154Q-175 162 -167 164Q-169 169 -162 172L-133 183L-99 187Z",
            "@hand",
            INK,
            1.64,
        )
        + l(
            "M-158 146L-137 151M-168 154L-139 158M-167 164L-141 169M-135 146L-122 150",
            SKIN,
            1.23,
        )
    )


def relax():
    top = torso()
    return [
        ("ribbons", at(bowfront(), -23, 3, 1, 1, -6)),
        ("hair", at(nape(), -20, 0, 0.95, 1, -2)),
        ("soft-leg", at(leg("front", 12), 37, 607, -1, 1, -7)),
        ("support", at(leg("front"), -55, 610, 1, 1, -1)),
        ("torso", at("".join(top[:2]), -16, 2, 1, 1, -1.7)),
        ("pleats", at(skirt(1, "front", 10), -1, -2, 1, 1, 1)),
        ("free", at(arm(), -91, 250, 1, 1, 11)),
        ("collar", at(top[2], -16, 2, 1, 1, -1.7)),
        (
            "face",
            at(frontface() + expression("shy") + frontcap() + bar(), -19, 2, 1, 1, -6),
        ),
        ("locks", at(sidelock(), -2, 1) + at(sidelock(), -21, 5, -1, 1)),
        ("journal", at(album(), -13, 385, 0.93, 0.91, 12)),
        ("hug", at(folded(), 78, 240)),
    ]


def bench():
    half = p("M-116 565L-99 566L-106 899L-124 899Z", "c69574", "754f51", 1.8) + l(
        "M-110 578L-118 891", "ffdb9f", 2
    )
    return (
        half
        + at(half, 10, 0, -1, 1)
        + p("M-110 756L111 756L111 771L-110 771Z", "b9896a", "754f51", 1.6)
        + rect(-151, 545, 318, 29, "bd8a6d", "765050", 1.6, 7)
        + rect(-153, 544, 322, 11, "f0c38d", "886356", 1.6, 4)
        + l("M-144 550H155", "fff1c7", 1.9)
    )


def lap():
    d = "M-80 454L46 451Q73 445 139 466Q176 468 205 479Q208 514 183 582Q151 581 123 563L91 559Q84 553 78 544L-83 544Q-100 541 -98 506Q-98 470 -80 454Z"
    return (
        p(
            "M107 463Q164 464 208 478Q239 489 231 540L224 568Q199 574 166 581L150 533L106 522Z",
            "@skin",
        )
        + l("M192 474Q240 479 231 540L225 561M166 562L163 585", SKIN, 1.6)
        + p(d, "@hem", NAVY, 2)
        + clip(
            "seated",
            d,
            p(
                "M-104 538Q-40 486 45 481Q-22 472 -100 522M-80 549Q19 516 49 495Q36 519 -12 538L120 502Q105 516 58 535L202 527L191 594H-76Z",
                "@night",
            )
            + p(
                "M28 462Q159 470 206 501Q148 480 43 471L72 481L40 478M109 525L210 511L205 517L146 522Z",
                "8288aa",
            )
            + strokes(
                [
                    (
                        "M-17 479Q85 463 193 494M17 491Q130 474 202 505M49 505Q111 494 202 510M-36 530Q53 478 163 502M66 534L201 518M119 543L189 536M104 549L193 548",
                        NAVY,
                        1.42,
                    ),
                    ("M186 471Q193 521 163 578", "fff0d9", 3.8),
                    ("M194 471Q200 521 171 584", "fff0d9", 1.65),
                ]
            ),
        )
        + l(d, NAVY, 1.8)
        + p("M-76 438L39 441L53 464Q-12 487 -91 469Z", "@navy", NAVY, 1.86)
        + l("M-78 444Q-29 456 37 446", "c8cbeb", 1.65)
    )


def lean():
    # near sleeve carrying the forearm to the lap
    return (
        p(
            "M-30 -6Q13 -33 29 15Q30 93 53 119Q121 142 148 191Q156 209 117 222Q52 212 11 185Q-21 169 -27 104Q-49 29 -30 -6",
            "@silk",
            CLOTH,
            1.84,
        )
        + p(
            "M-33 42Q-31 153 67 180L28 166Q60 209 119 198L107 211L120 221Q38 206 2 176Q-29 145 -33 42M44 113Q53 144 87 155Q57 151 41 138Q53 153 54 161Q14 139 15 62Z",
            "@shade",
        )
        + l(
            "M-1 139Q19 178 51 186M40 126L27 94M54 121Q57 140 79 143M116 187L80 181M105 165L119 180M10 49L5 72",
            CLOTH,
            1.33,
        )
        + at(hand(), 135, 199, 0.9, 0.91, -70)
        + at(cuff(), 134, 199, 0.8, 0.83, 119)
    )


def seat():
    skin, blouse, collar = torso("profile")
    # Two knees and two feet, floor at 899. Side view, seat at 544.
    return [
        ("stool", bench()),
        (
            "far-leg",
            at(shin("profile"), 232, 522, 0.88, 1.115, 1)
            + p("M169 470Q249 452 258 489Q262 506 258 534L230 555L203 536Z", "@peach")
            + l("M178 467Q249 451 258 489Q262 506 258 534", SKIN, 1.81),
        ),
        ("hair", at(sidehair(), 9, 0, 0.99, 0.924)),
        ("skin", at(skin, -12, -4, 1, 0.97, 1)),
        ("body", at(blouse + collar, -12, -4, 1, 0.97, 1)),
        ("leg", at(shin("profile"), 202, 515, 1, 1.122, 6)),
        ("pleats", lap()),
        ("arm", at(lean(), -19, 246)),
        ("face", at(profile() + profile_bow(), 40, 2, 1, 1, 10)),
        ("lock", at(sidelock(), 82, 2, 0.7, 1, -1)),
        ("clip", at(pin(), 48, 46, 0.72, None, 28)),
    ]


def salute():
    # bent arm, elbow out. A hand tucks the front section behind the ear.
    return (
        p(
            "M-12 -5Q-43 11 -30 59Q4 141 62 141Q102 146 100 77Q98 31 61 -28Q38 -47 -1 -12Z",
            "@silk",
            CLOTH,
            1.91,
        )
        + p(
            "M-26 25Q-14 79 27 119Q-14 94 -28 64L-19 82Q11 141 60 140Q94 136 87 89Q58 124 20 76L14 88L-1 52M1 3Q43 44 74 116Q66 36 40 22L58 57L43 44L15 5",
            "@shade",
        )
        + l("M-4 0Q40 51 48 104M15 54L9 31M42 16Q80 44 83 86M17 98L38 118", CLOTH, 1.5)
        + p(
            "M13 6L-4 -22L-18 -59Q-21 -68 -14 -66L0 -46L-10 -77Q-8 -84 -3 -78L11 -54L4 -78Q6 -85 12 -80L25 -50L20 -69Q24 -77 30 -66Q36 -54 39 -41L43 -13Z",
            "@hand",
            INK,
            1.6,
        )
        + l("M1 -47L8 -33M11 -54L18 -37M25 -50L28 -40M10 -20L16 -28", SKIN, 1.22)
        + at(cuff(), 27, -8, 0.9, 0.85, -24)
    )


def bend():
    return (
        at(shin("profile"), 0, 202, -1, 1, -28)
        + p(
            "M-48 0L48 0Q37 159 32 181Q29 199 42 217Q13 248 -14 239Q-28 223 -31 201Z",
            "@skin",
        )
        + p("M-42 90Q-8 122 39 103L44 19L-44 8Z", "@skinD")
        + l(
            "M-48 0Q-43 125 -31 201Q-30 221 -14 239M48 0Q37 159 32 181Q29 199 42 217",
            SKIN,
            1.8,
        )
        + p("M-26 214Q-4 228 10 212Q0 231 -14 224", "eda696")
    )


def twist():
    body = torso("profile")
    return [
        ("bow", at(bowfront(), 20, 9, 0.9, 0.94, 6)),
        ("hair", at(nape(), 4, 4, 0.98, 1, -8)),
        ("rest", at(leg("profile"), -45, 610, -1, 1)),
        ("step", at(bend(), 33, 604, 1, 1, -6)),
        ("body", at("".join(body), 10, 0, -1.05, 1, 1.5)),
        ("arm", at(arm(), -58, 242, 0.8, 0.97, 17)),
        ("tie", at(scarf(), -52, 293, 0.41, 0.69, 6)),
        ("skirt", at(skirt(0.93, "front", 26), -3, 0)),
        ("face", tilted("breeze", 34)),
        ("locks", at(sidelock(), -4, 0) + forelock()),
        ("sleeve", at(salute(), 65, 225)),
    ]
