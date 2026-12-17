"""A seated character exercise. Side-biased three-quarter composition."""

import math
from ..roles.pen import at, e, p, rect
from .portrait import stroke, shape, ribbon, back, head, INK
from .costume import cap, strands, uniform, CREAM, NAV

FLOOR = 1800
BOARD = 1090


def co(r, x, y):
    a = math.radians(r["lean"])
    return (
        145 + x * math.cos(a) + (y - 955) * math.sin(a),
        955 + (y - 955) * math.cos(a) - x * math.sin(a),
    )


def arrange(r, z):
    x, y = co(r, 0, 0)
    return at(z, x, y, 1, 1, -r["lean"])


def stool():
    z = e(39, 1819, 575, 47, "b49b87", o=0.18)
    for x in (-35, 304):
        z += at(
            shape("M-16 0H17L45 688Q25 696 16 689Z", "@wood", "694841", 3.4)
            + stroke("M-8 60L23 667", "e0ae84", 3),
            x,
            1110,
        )
    z += rect(-52, 1460, 385, 27, "@wood", "694841", 3, 7)
    z += rect(-99, BOARD, 455, 45, "@wood", "694841", 3, 19) + stroke(
        "M-69 1102H325", "efd1aa", 4, 0.72
    )
    return z


def leg(r, k):
    # The same shoe is projected on two depth planes, heel and toe on a common ground.
    near = k == 1
    tx = -125 if near else -329
    shear = 0.245 if near else 0.026
    # Keep the projected ankle offsets. Without a floor solve, let each free shank follow the same arc.
    scale = 1 if r["ground"] else math.sqrt(1 - shear**2)
    ty = 537 * (scale - 1)
    z = shape(
        "M-92 -43 Q-62 -109 3 -83L222 -89 Q229 -65 182 -41 Q72 0 50 44 Q27 154 44 241L-59 267 Q-91 185 -92 -43Z",
        "@leg",
        INK,
        3,
    )
    z += p(
        "M-56 -16Q-30 -68 0 -59L144 -65Q68 -12 43 17 Q-4 53 -21 68Q-39 0 -56 -16Z",
        "c47770",
        o=0.35,
    )
    z += e(-61, 32, 33, 56, "@rose")
    sock = shape(
        "M-70 204Q-54 182 42 176 Q57 180 56 196L47 221Q63 306 28 429 L0 559Q-58 583 -65 543Q-58 450 -68 383Q-83 306 -70 228Q-80 218 -70 204Z",
        "@sock",
        "886f6c",
        3,
    )
    sock += stroke(
        "M-67 225Q-10 199 45 213M-68 244Q-35 231 48 228M-56 505Q-21 522 0 508",
        "b59184",
        2.4,
        0.64,
    )
    sock += p(
        "M40 227Q44 268 25 342Q26 406 -2 511L-16 530L2 539Q53 311 51 232Z",
        "c7bcca",
        o=0.54,
    )
    z += sock
    if not near:
        z += p("M-77 -9L45 -19Q33 144 41 195L-1 525L-61 517L-68 369Z", "775b68", o=0.15)
    # Map to the knee before applying the ankle displacement.
    from ..roles.pen import g

    a = at(g(z, f"matrix(1,0,{shear},{scale},0,0)"), tx, 1125)
    x = tx + shear * 535
    shoe = shape(
        "M-72 0Q-137 45 -191 65 Q-235 82 -224 115Q-199 134 -131 128L-30 107L-28 128H27Q38 68 9 -8Q-18 23 -72 0Z",
        "@shoe",
        "533936",
        3.8,
    )
    shoe += p("M-158 56Q-98 18 -85 4Q-34 40 10 4Q3 61 -39 67Q-72 74 -158 56Z", "ece3da")
    shoe += shape("M-110 23Q-71 39 -52 80L-25 68Q-48 28 -95 9Z", "a87961", "684338")
    shoe += rect(-66, 45, 20, 22, "ead2a0", "634540", 2.5, 4)
    shoe += stroke("M-221 106Q-159 124 -76 102L23 81", "e1ac86", 2.5)
    shoe += shape(
        "M-224 114Q-159 127 -33 96L30 89L28 138L-29 138L-32 115L-146 138Q-218 140 -224 124Z",
        "674441",
        "573637",
    )
    shoe += stroke("M-202 86Q-189 77 -166 75", "e5b998", 4)
    return a + at(shoe, x, FLOOR - 138 + ty)


def dress(r):
    z = shape(
        "M13 857 Q125 876 277 834 Q314 897 314 966 C316 1033 293 1089 242 1090L-100 1088Q-122 1130 -175 1118 L-214 1132Q-245 1107 -272 1124L-306 1106L-363 1122L-374 1090Q-366 1048 -337 1031Q-223 976 -136 941Q-38 896 13 857Z",
        "@navy",
        NAV,
        3,
    )
    z += shape("M16 847Q125 869 272 831L290 887Q156 914 2 901Z", "@navy", NAV, 2.7)
    z += stroke("M12 889Q149 905 280 874", "b9b6ce", 2)
    z += p(
        "M15 907L-359 1092L-309 1066L-306 1106L-263 1051L36 910 M78 907Q-180 1056 -216 1127 L-161 1101Q-140 1033 78 907M157 907Q8 1020 -54 1087L-2 1087L244 1031Q258 967 241 896Z",
        "393d5a",
        o=0.54,
    )
    z += stroke(
        "M-359 1103Q-329 1085 -304 1090L-270 1104L-230 1097L-215 1110L-172 1097 M-285 1099Q-241 1026 52 906 M-135 1102Q-76 990 100 907 M-65 1075L181 905",
        NAV,
        3,
    )
    z += stroke(
        "M-366 1106Q-316 1080 -274 1106Q-255 1089 -218 1116L-181 1101Q-117 1116 -111 1074L78 1076",
        "eee8e0",
        5,
        0.92,
    )
    if r["leg"]:
        z += p(
            "M-229 1066Q-162 977 15 921Q-168 1009 -229 1066 M-135 1086Q-62 1016 118 953Q-94 1049 -135 1086 M-50 1070L140 993L22 1066",
            "c6bdd7",
            o=0.46,
        )
    return z


def foreground(r):
    # A bent arm supporting the near cheek, a second arm resting across the lap.
    x, y = co(r, 151, 521)
    u, v = co(r, 86, 453)
    ex, ey = -100, 938
    z = shape(
        f"M{x - 64} {y + 35}Q{x + 5} {y - 88} {x + 66} {y + 11}Q{x + 125} {y + 130} {ex + 66} {ey + 20}Q{ex - 12} {ey + 73} {ex - 65} {ey - 11}L{x - 58} {y + 114}Z",
        "@cloth",
        CREAM,
        3,
    )
    z += p(
        f"M{x + 68} {y + 61}Q{x - 13} {y + 159} {ex} {ey - 30}L{ex + 63} {ey + 5}Q{x + 97} {y + 87} {x + 68} {y + 61}",
        "b29984",
        o=0.30,
    )
    z += stroke(
        f"M{x + 37} {y + 103}Q{x - 72} {y + 208} {ex + 60} {ey - 44}", CREAM, 2, 0.52
    )
    z += shape(
        f"M{u - 52} {v + 7} Q{u - 58} {v + 151} {ex - 80} {ey - 77}Q{ex - 108} {ey + 11} {ex - 21} {ey + 33}Q{ex + 58} {ey + 45} {ex + 81} {ey - 45}Q{ex + 131} {ey - 116} {u + 39} {v - 20}Z",
        "@cloth",
        CREAM,
        3,
    )
    z += p(
        f"M{ex - 72} {ey - 18}Q{ex + 20} {ey + 46} {ex + 91} {ey - 112}Q{ex + 54} {ey + 134} {ex - 72} {ey - 18} M{u + 11} {v + 17}Q{ex + 99} {ey - 110} {ex + 12} {ey - 94}",
        "c5aea1",
        o=0.34,
    )
    z += stroke(
        f"M{u - 26} {v + 21}Q{u - 50} {v + 120} {ex - 35} {ey - 103} M{u} {v + 8}L{u + 22} {v + 105}",
        CREAM,
        2,
        0.61,
    )
    fingers = shape(
        "M-31 27Q-36 -13 -64 -36L-90 -48Q-93 -65 -76 -62L-48 -55L-72 -75Q-76 -86 -62 -87L-35 -75Q-45 -109 -33 -112Q-27 -115 -8 -92 Q-6 -119 6 -119L19 -91Q46 -69 43 -34L29 13L32 37Z",
        "@skin",
        INK,
        2.7,
    )
    fingers += stroke(
        "M-75 -62L-50 -53L-31 -39 M-35 -75L-17 -53 M-8 -92L9 -64 M-23 -13Q-13 -26 -11 -35",
        INK,
        2.1,
    )
    fingers += p(
        "M-45 -58L-72 -62L-45 -52L-23 -39 M-13 -89L-32 -108L-17 -77 M31 -12L13 18L30 26",
        "c1776a",
        o=0.38,
    )
    fingers += shape(
        "M-51 11Q-16 24 30 5 Q47 -1 52 20 L54 53Q-19 81 -59 46Z", "@cloth", CREAM
    )
    fingers += stroke(
        "M-35 19L-37 48M-13 39L-6 60M13 23L20 49M36 11L43 43", CREAM, 2, 0.61
    )
    return z + at(fingers, u, v)


def seated(r):
    z = stool()
    z += arrange(r, ribbon(r) + back(r))
    z += leg(r, -1) + leg(r, 1)
    z += shape("M7 707L-37 981L255 953L282 741Z", "@skin")
    z += dress(r)
    z += arrange(
        r,
        shape(
            "M-136 500Q-251 457 -245 716Q-276 847 -172 891L-45 822L-92 704Z",
            "@cloth",
            CREAM,
        )
        + uniform(r)
        + head(r)
        + strands(r)
        + cap(r),
    )
    # A resting hand under the near arm, with a loose end of the sleeve.
    x, y = co(r, -175, 771)
    z += shape(
        f"M{x - 32} {y - 46}Q{x - 105} {y + 41} -251 906L-207 955Q{x + 89} {y + 22} {x + 48} {y - 38}",
        "@cloth",
        CREAM,
    )
    z += shape(
        "M-253 896 Q-280 909 -298 929L-328 973Q-332 988 -320 986L-307 972 Q-331 1008 -312 1009Q-309 1017 -297 1009Q-289 1012 -280 1003L-242 957L-213 947Z",
        "@skin",
        INK,
    )
    z += stroke("M-318 982L-289 948M-312 1008L-277 965 M-297 1009L-266 971", INK, 2)
    z += shape(
        "M-264 893Q-220 889 -214 958L-180 942Q-186 870 -238 868Z", "@cloth", CREAM
    )
    z += stroke(
        "M-240 887L-220 875M-217 908L-195 895M-211 934L-186 924", CREAM, 2, 0.57
    )
    z += foreground(r)
    return z
