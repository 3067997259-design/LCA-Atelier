"""Compute two-dimensional constraints from retrieved lesson concepts and calibrated anchors."""

import math
from .costume import shape, stroke, CREAM, relaxed, cap, uniform, strands
from .portrait import twin, materials, head, ribbon, back, HAIR, INK
from ..roles.pen import p, at, svg


def solve(task, cards):
    concepts = {c.get("concept") for c in cards}
    ids = {r for c in cards for r in c["refs"]}
    position = next((c for c in cards if c["kind"] == "pose"), None)
    yaw = 0 if task == "hair" else 0.82 if task == "turn" else 0.94
    narrow = "eye_turn" in concepts
    chin = -yaw * (46 if "jaw_turn" in concepts else 18)
    widths = {-1: 1 - (0.30 if narrow else 0.06) * yaw, 1: 1 - 0.06 * yaw}
    eyes = {-1: -70 - yaw * (32 if narrow else 43), 1: 70 - 43 * yaw}
    # Local hand coordinates, positive x points outwards on each side.
    shoulder = "raise" in concepts
    grip = "grip" in concepts
    hand_x = 148
    if position and task == "hair" and shoulder:
        hand_x = round(172 - abs(position["head"][0] - position["focus"][0]) * 1.9)
    strand_x = hand_x - 41 if grip else 124
    angle = 0
    if position and task == "seat" and "seat" in concepts:
        dx = abs(position["head"][0] - position["hip"][0])
        dy = max(1, position["hip"][1] - position["head"][1])
        angle = min(19, round(0.62 * math.degrees(math.atan2(dx, dy * 1.29)), 2))
    return dict(
        task=task,
        turn=yaw,
        chin=chin,
        widths=widths,
        eyes=eyes,
        lash="lash" in concepts,
        redrawn=bool(yaw and narrow and "D134-1" in ids),
        wisps=task == "hair" and "D134-2" in ids,
        clip_turn=yaw if "clip_side" in concepts else 0,
        grip=grip,
        hand=hand_x,
        strand=strand_x,
        cuff="gather" in concepts and "C033-2" in ids,
        fold="C103-1" in ids,
        lean=angle,
        ground="foot" in concepts,
        seat="seat" in concepts,
        leg="C062-1" in ids,
    )


def sleeve(r, s):
    y = 634
    cuff = shape(
        "M-51 17 Q-54 -17 -41 -15Q-32 -12 -22 -5 Q-15 3 -6 1Q13 -3 24 -15Q48 -38 51 -19L64 14Q29 66 -40 51Z",
        "@cloth",
        CREAM,
    )
    if r["cuff"]:
        cuff += p(
            "M-45 -14Q-29 6 -17 2L-8 44Q-5 55 -21 48 M6 0L26 42L33 31L12 -4 M30 -21L52 18L39 21Z",
            "b9a494",
            o=0.45,
        )
        cuff += stroke(
            "M-42 -9Q-46 17 -24 40M-27 1Q-27 20 -16 30 M-7 7Q-12 27 -4 39M17 -7Q31 17 23 28M37 -19L48 11",
            CREAM,
            1.6,
            0.6,
        )
        cuff += stroke("M-40 42Q-26 51 -8 42Q16 51 33 30Q53 32 58 16", CREAM, 2.4)
    outer = shape(
        "M149 499Q196 496 213 606Q260 716 246 781 Q226 868 178 875Q112 876 94 820C76 747 111 701 99 658Q174 675 177 605Q161 540 151 482Z",
        "@cloth",
        CREAM,
    )
    outer += p(
        "M219 689Q253 761 209 825L198 832Q173 874 121 843Q177 909 220 840Q250 809 245 732Z M199 541Q210 608 178 658L190 694Q192 664 220 619Z",
        "ad9380",
        o=0.24,
    )
    outer += stroke(
        "M212 615Q224 658 226 696M223 741Q231 779 198 824 M176 681Q195 730 165 790",
        CREAM,
        1.65,
        0.43,
    )
    if r["cuff"]:
        outer += p(
            "M115 675Q140 718 108 803 Q150 753 129 676 M145 670Q163 714 134 763Q181 729 158 667 M175 649Q207 686 211 766Q214 725 188 649",
            "baa697",
            o=0.38,
        )
        outer += stroke(
            "M118 678Q134 728 112 771 M157 675Q165 705 153 728M169 673L190 721",
            CREAM,
            1.55,
            0.51,
        )
    return outer + at(cuff, r["hand"], y, 1, 1, 11)


def hand(r, layers=False):
    # Local lock passes under the finger pads and continues outside the wrist.
    if r["grip"]:
        over = p("M-38 15Q-58 58 -44 89L-21 105Q-14 59 24 38L15 35Z", "bf836e", o=0.3)
    else:
        over = ""
    palm = shape(
        "M-47 124Q-42 99 -55 69Q-65 56 -57 40L-55 23 Q-59 14 -53 9L-43 3Q-30 -11 -18 -9L5 2Q24 11 30 38 L50 103Q11 135 -47 124Z",
        "@skin",
        INK,
        2.8,
    )
    palm += over
    palm += p(
        "M-42 111Q-36 77 -31 73L-39 65L-41 82Z M46 101Q27 72 21 41Q28 92 5 109Z",
        "d68c78",
        o=0.22,
    )
    lock = r["strand"] - r["hand"]
    hair = at(
        shape(
            "M64 -164C42 -83 -8 -96 -18 13Q-24 96 -53 151 C-90 229 -23 258 -6 209Q-61 237 -22 143 Q6 104 13 70 C12 7 22 -63 55 -98Q61 -119 64 -164",
            "@locks",
            HAIR,
            1.9,
        )
        + stroke(
            "M35 -93 C-1 -41 19 53 -19 122Q-40 165 -42 175 M-9 94Q13 50 -1 13",
            HAIR,
            1.4,
            0.52,
        ),
        lock,
        0,
    )
    if r["wisps"]:
        hair += at(
            stroke(
                "M-6 -46Q-11 -29 -20 7 M7 52 C-4 140 -127 231 -47 248 M-37 139 Q-90 221 -21 221 M24 -37 Q14 -9 20 33",
                HAIR,
                1.4,
                0.71,
            )
            + stroke("M-30 148Q-55 179 -45 203 M0 -41L-8 -20", "fffae8", 2.5, 0.8),
            lock,
            0,
        )
    fingers = shape(
        "M25 33Q20 9 8 3L-18 -13 Q-28 -18 -47 -7L-75 10Q-70 22 -54 15L-30 6L-24 11 L-48 14Q-63 13 -63 26 Q-71 37 -61 46Q-62 64 -49 69 L-29 77Q-28 80 -32 86",
        "@skin",
        INK,
        2.5,
    )
    fingers += p(
        "M-61 28Q-54 34 -22 31Q-35 38 -62 34 M-60 49L-24 53Q-48 60 -60 55M-74 10Q-65 18 -52 8Q-68 22 -74 10",
        "de9f88",
        o=0.54,
    )
    fingers += stroke(
        "M-62 27Q-43 32 -14 28M-60 46Q-41 52 -18 48 M-28 77Q-28 71 -16 71M-24 11L-8 16 M-60 11L-66 12",
        INK,
        2.05,
    )
    fingers += p("M-33 4L-26 1L-15 12L-25 10Z", "a15e4c", o=0.38)
    thumb = shape(
        "M-22 43Q-41 38 -69 29Q-81 23 -76 14Q-71 8 -59 12L-16 20Z", "@skin", INK, 2.2
    )
    if layers:
        return thumb, hair, fingers
    return palm + thumb + hair + fingers


def torso(r):
    skin = shape("M-104 784Q-113 868 -136 984H136Q111 875 106 784Z", "@skin")
    z = skin + uniform(r)
    if r["fold"]:
        z += twin(
            lambda s: p(
                "M77 693Q25 747 24 776Q53 741 77 693 M64 727L103 698L97 688Z",
                "b99883",
                o=0.28,
            )
        )
    return z + head(r) + strands(r) + cap(r)


def bust(r):
    z = ribbon(r) + back(r)
    hair = r["task"] == "hair"
    if not hair:
        z += relaxed()
    z += torso(r)
    if hair:

        def arm(i):
            h = at(hand(r), r["hand"], 516)
            return at(sleeve(r, i) + h, 0, 0 if i > 0 else 7)

        z += twin(arm)
    return z


def render(r):
    if r["task"] == "seat":
        from .seat import seated

        return svg((-745, -130, 1390, 2070), seated(r), materials(), 1)
    return svg((-409, -90, 818, 1010), bust(r), materials(), 2)
