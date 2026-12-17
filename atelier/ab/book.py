"""A new continuity fixture, independent of all project artwork.

Table plane, bound leaves, fingers on different sides of the book, and the
punched personal slip are drawn separately. Local coordinates for the latter
survive different projections. No reference text or hand markers are needed.
"""

from math import sin
from pathlib import Path
import time
import shutil
import argparse

import cv2
import numpy as np
from PIL import Image

from ..common import verify
from .session import WORK, check, save, read, seal, utc, digest
from .pigment import Paper, oval, path, overlay, aplane, shadow, graded
from .plates import (
    rgb,
    rgba,
    quant,
    save_ora,
    thumbnail,
    pixel_sha,
    changes,
    get_guide,
    grow,
    soften_inner,
    feather,
    diff_plate,
)
from .evidence import artifact


def xy():
    v, u = np.ogrid[:1024, :1024]
    return u.astype(np.float32), v.astype(np.float32)


def table():
    """Procedural pale maple. Fine grain belongs to the surface, not the card."""
    x, y = xy()
    rng = np.random.default_rng(1864)
    wood = np.zeros((1024, 1024), np.float32)
    q = y - 0.091 * x + 6.5 * np.sin(0.011 * x + 0.012 * y) + 3.4 * np.cos(0.023 * y + 0.002 * x)
    for scale, stroke in ((22, 4.6), (8, 3.2), (1.9, 1.7), (0.8, 1.1)):
        field = rng.normal(size=(round(1200 / scale), 12)).astype(np.float32)
        wood += stroke * cv2.remap(
            field, (x * 0.010 + 0 * y), ((q + 120) / scale), cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT
        )
    stripe = (1 - np.clip((x + 0.64 * y - 788) / 120, 0, 1)) * 8
    shade = -12 * np.exp(-(((x + 0.65 * y - 1120) / 130) ** 2))
    shade += -12 * np.exp(-(((x + 0.62 * y - 402) / 42) ** 2))
    wood += stripe + shade + rng.normal(0, 1.9, q.shape).astype(np.float32)
    return graded(Image.new("RGBA", (1024, 1024), (232, 194, 155, 255)), wood)


def lower():
    x, y = xy()
    cover = Paper()
    cover.shape(
        "113 205 Q309 214 471 278 C572 235 777 170 866 185 L983 813 Q744 820 518 926 Q492 950 442 928 Q254 850 30 857Z",
        "686781",
        "51495e",
        3,
    )
    cover.line("103 442 51 838 Q262 837 438 912", "cfb784", 1.9)
    cover.line("501 911 Q726 812 964 793 L870 284", "cfb784", 1.9)
    cover.line("86 755 76 819 172 818", "f2d4a8", 1.52)
    cover.line("418 894 443 894 C451 943 502 938 513 895 L537 892", "564c62", 2)
    cover.shape(
        "435 899 Q472 900 494 900 C502 939 512 991 508 1026 L460 996 432 1016 Q443 964 435 899",
        "8994b1",
        "665576",
        1.6,
    )
    cover.line("487 924 Q494 971 497 1008", "e9e1cb", 1.8)
    binding = cover.finish()
    pages = Paper()
    pages.shape(
        "122 211 Q349 239 470 292 C611 237 751 197 862 197 L965 788 Q702 803 495 914 Q476 924 447 912 Q278 837 48 837Z",
        "e1c4ad",
        "a78879",
        1.7,
    )
    for u in (0, 4, 9, 12, 19, 27, 30, 34):
        pages.line(
            [(a, b + u) for a, b in path("55 793 Q270 783 456 874 Q474 886 499 875 Q700 765 959 752")],
            "bf9f8b" if u % 2 else "f4ddbd",
            1.11,
        )
    for u in (1, 4, 10):
        pages.line([(a + u, b) for a, b in path("848 208 L948 751")], "c9ad96", 1.15)
    sheets = pages.finish()
    base = Paper()
    base.shape(
        "123 190 Q294 177 471 291 C612 232 741 188 851 190 L950 751 Q732 758 483 870 Q472 875 451 866 Q273 776 56 795Z",
        "fff6e5",
        "a78578",
        1.72,
    )
    base.shape("123 190 Q300 177 471 291 L475 869 Q463 874 449 865 Q275 776 56 795Z", "fff8ed")
    base.line("123 190 Q300 177 471 291", "ad8780", 1.4)
    base.line("71 777 Q281 765 448 852", "eacbb0", 1.24)
    base.line("467 305 Q458 696 475 865", "b48f83", 1.7)
    base.line("471 311 Q464 717 476 867", "f6d7be", 2.4)
    pigment = base.finish()
    wash = -23 * np.exp(-(((x - 470) / 56) ** 2)) - 15 * np.exp(-(((x - 469) / 14) ** 2))
    wash = wash - 8 * (y / 1024)
    wash += 6 * np.exp(-(((x - 332) / 104) ** 2)) + 4 * np.cos((x + 0.55 * y) / 115)
    pigment = graded(pigment, wash, 0.02)
    return binding, sheets, pigment


def leaf():
    """Raise one page. The top edge hides the trailing section of the card."""
    x, y = xy()
    p = Paper()
    p.shape(
        "471 292 C554 271 670 333 758 300 Q807 282 845 253 C826 486 846 636 942 734 C812 740 697 851 513 863 Q485 867 475 869 C463 674 476 416 471 292Z",
        "fffaec",
        "a6847b",
        1.71,
    )
    p.line("478 298 Q475 600 480 864", "d2ae96", 1.45)
    p.line("512 293 C608 286 727 363 837 263", "fffdf8", 2)
    p.line("849 622 C865 666 890 710 924 728", "edccb3", 1.18)
    p.shape(
        "838 261 Q814 668 942 734 C808 744 750 811 534 860 C742 820 819 753 921 722 C799 568 832 310 838 261",
        "f1dbc7",
    )
    p.line("845 254 C826 486 846 636 942 734 C812 740 697 851 513 863", "ab8478", 1.55)
    a = p.finish()
    h = -19 * np.exp(-(((x - 479) / 42) ** 2)) - 9 * np.exp(-(((x - 478) / 11) ** 2))
    h = h + 8 * np.exp(-(((x - 603) / 96) ** 2)) - 5 * np.exp(-(((x + 0.34 * y - 896) / 81) ** 2))
    h += 10 * np.exp(-(((x - 0.14 * y - 758) / 36) ** 2)) - (y - 213) / 128
    return graded(a, h, -0.15)


def slip(version):
    """Card own 94x450 pixel grid with a genuine through-hole at (47,44)."""
    p = Paper((96, 454))
    p.shape("4 3 L92 4 91 450 5 450Z", "c5c3c4", "797681", 1.8)
    p.line("6 446 6 6 89 6", "f7f3ec", 1.66)
    p.line("87 8 L86 446", "aca5ad", 0.9)
    p.shape(oval(47, 44, 12, 12), (0, 0, 0, 0), "f5f1e9", 1.65)
    p.line(oval(47, 44, 12, 12)[48:], "716875", 1.7)
    patch = p.finish()
    rng = np.random.default_rng(73)
    y, x = np.ogrid[:454, :96]
    a = rng.normal(0, 2.83, (454, 96)).astype(np.float32) + 6 * np.cos(y / 74) - x * 0.051
    if version == "v2":
        # D64 single diagonal fold. D13 remains byte-for-byte unchanged.
        here = y - 136 - 0.31 * x
        a += np.exp(-(((here - 2) / 2.4) ** 2)) * 29 - np.exp(-(((here + 1.0) / 1.27) ** 2)) * 53
        a -= np.exp(-(((here + 9) / 11) ** 2)) * 10
    return graded(patch, a, -0.2)


def project(image):
    src = np.array([[4, 3], [92, 4], [91, 450], [5, 450]], np.float32)
    dest = np.array([[646, 99], [732, 118], [618, 548], [531, 523]], np.float32)
    m = cv2.getPerspectiveTransform(src, dest)
    cast = cv2.warpPerspective(np.array(image.convert("RGBa")), m, (1024, 1024), flags=cv2.INTER_CUBIC)
    cast[:, :, :3] = np.minimum(cast[:, :, :3], cast[:, :, 3:])
    return Image.fromarray(cast, "RGBa").convert("RGBA"), m


def left():
    behind = Paper()
    behind.shape(
        "0 743 C20 725 26 683 17 640 Q2 605 23 584 C12 553 24 525 46 505 C49 486 77 452 105 447 Q160 435 180 490 L171 694 45 790Z",
        "deb09e",
        "865e5b",
        2.2,
    )
    behind.shape("27 578 Q13 537 64 499 L116 467 109 513 C60 527 39 544 27 578", "eeb8a3")
    behind.line("45 506 Q51 492 93 478", "955f63", 1.73)
    behind.line("22 585 Q27 553 98 527", "925c5f", 1.6)
    behind.line("13 627 Q25 600 83 578", "956365", 1.5)
    behind.shape("30 541 Q28 552 30 557 Q44 532 66 520 Q46 524 30 541", "f7d5bc")
    far = behind.finish()
    skin = Paper()
    skin.shape(
        "-16 740 C14 704 20 671 31 627 C36 608 58 572 79 555 C108 531 135 488 166 474 C196 459 207 476 199 505 C194 522 175 545 162 567 C151 588 153 608 155 629 C157 668 136 699 105 725 Q84 743 77 792 L1 848Z",
        "ffdfc8",
        "865d5a",
        2.05,
    )
    skin.shape(
        "190 477 C196 482 187 509 166 534 C146 558 135 581 139 614 C145 646 129 677 102 681 C81 683 80 698 60 722 Q23 784 7 783 L23 823 76 789 Q83 745 106 723 C140 692 157 664 153 631 C149 585 159 568 180 540 Q211 500 197 479Z",
        "efb6a7",
    )
    skin.shape("56 592 C76 552 134 487 177 476 Q150 497 124 543 C92 590 95 615 48 662Z", "ffead3")
    skin.shape(
        "164 489 C188 463 206 476 189 505 Q173 533 160 537 C150 535 142 529 140 521 Q143 511 164 489Z",
        "f9cbbc",
        "c4857a",
        1.09,
    )
    skin.shape("159 497 Q176 469 194 480 Q200 486 190 499 Q187 489 175 488Z", "fff0dc")
    skin.line("144 520 Q147 531 159 534", "ffe9d6", 1.88)
    skin.line("130 543 Q133 549 145 551", "c6847b", 1.4)
    skin.line("127 547 Q129 553 135 555", "df9b88", 1.0)
    skin.line("94 584 Q83 611 96 626", "da998d", 1.3)
    skin.line("97 716 Q154 669 151 611", "aa7067", 1.2)
    skin.line("79 555 C108 531 135 488 166 474 C196 459 207 476 199 505", "946266", 1.64)
    skin.line("195 514 Q184 535 174 547", "a36b66", 1.23)
    fore = skin.finish()
    cuff = Paper()
    cuff.shape(
        "-7 779 C47 786 98 812 142 866 Q178 899 175 928 Q226 972 241 1035 L-15 1035Z",
        "f8ead9",
        "927671",
        1.91,
    )
    cuff.shape(
        "-8 881 Q83 916 128 973 L103 938 Q163 970 171 1030 L183 1025 Q166 948 117 921 L74 879 -2 858Z",
        "e0cac1",
    )
    cuff.shape("72 1031 C71 981 48 948 22 925 Q62 978 51 1031Z", "e8d4c3")
    cuff.line("152 910 C123 966 66 977 32 984", "b5988d", 1.22)
    cuff.line("150 959 Q178 929 170 905", "ac8981", 1.61)
    cuff.shape(
        "-13 705 Q18 714 37 731 C66 743 94 754 107 775 C120 796 116 820 113 837 Q99 897 68 907 C40 890 9 875 -8 867Z",
        "fff4e6",
        "94736a",
        2,
    )
    cuff.shape("-4 803 Q39 823 94 862 L110 830 Q98 907 68 905 Q26 882 -4 866Z", "e6d3c6")
    for j in range(10):
        x = j * 12 - 7
        y = 715 + j * 6.2
        cuff.line([(x, y), (x - 9, y + 35), (x - 25, y + 77), (x - 35, y + 122)], "bea398", 1.2)
    cuff.line("-3 726 Q73 749 108 791", "fff9ef", 3)
    return far, fore, cuff.finish()


def right():
    hand = Paper()
    # The bent index goes behind the bookmark. Three tucked fingertips follow
    # under the palm. Their distal joints end before the thumb.
    hand.shape(
        "1056 222 C1006 193 943 155 916 132 Q879 109 807 90 Q784 83 765 92 C737 107 711 142 684 158 Q650 174 660 200 L732 279 C752 303 777 299 796 313 Q815 334 845 326 C877 325 902 343 945 359 L1050 432Z",
        "ffdfc6",
        "855b57",
        2.12,
    )
    hand.shape(
        "783 111 Q730 158 701 181 L667 190 710 261 801 309 C821 335 862 318 896 335 L1012 389 1047 303 Q937 274 896 230 L849 163Z",
        "efb7a5",
    )
    hand.shape(
        "812 136 Q782 122 770 128 Q729 161 702 173 C733 151 761 95 782 93 C811 91 855 112 888 132Z",
        "ffead2",
    )
    hand.shape(
        "834 204 C866 218 898 258 905 283 C903 300 885 311 863 306 C831 293 818 255 798 236 L809 201Z",
        "f2bba7",
        "b5746a",
        1.5,
    )
    hand.shape(
        "813 191 Q806 191 793 191 C816 252 810 263 829 280 C852 304 875 306 885 292 Q894 282 883 259Z",
        "e4a797",
    )
    hand.shape(
        "790 168 C821 170 850 201 854 230 Q864 264 856 287 C850 300 830 308 819 297 L761 239Z",
        "f6c0ac",
        "97605b",
        1.47,
    )
    hand.shape(
        "758 138 C793 134 825 173 825 215 C828 239 819 277 798 286 Q777 295 761 273 L718 224 704 183Z",
        "fac8b3",
        "94605e",
        1.69,
    )
    hand.shape("834 218 Q859 250 850 272 C845 288 838 295 830 295 Q810 288 808 257 L825 221Z", "edac9c")
    hand.shape("790 271 Q810 260 816 218 C818 178 796 157 777 148 Q787 175 778 206Z", "e9a992")
    hand.line("719 155 C755 144 775 134 790 147 Q804 157 814 175", "a26961", 1.61)
    hand.line("748 134 Q753 128 761 129", "d79688", 1.1)
    hand.line("777 111 Q798 107 809 119", "d79084", 1.02)
    hand.line("845 144 Q867 157 875 168", "d89282", 1.15)
    hand.line("825 181 Q848 204 849 213", "be7f73", 1.1)
    hand.line("802 91 Q883 110 922 136 C972 174 1015 200 1040 209", "936365", 1.74)
    palm = hand.finish()
    thumb = Paper()
    thumb.shape(
        "1005 298 Q928 222 875 212 C850 204 830 197 797 195 C770 190 749 179 707 176 C677 173 655 171 646 183 C631 203 650 229 679 242 Q705 256 742 261 C777 267 779 299 822 312 C855 329 877 323 904 336 L978 377Z",
        "ffddc4",
    )
    thumb.line(
        "893 223 C858 211 829 198 797 195 C770 190 749 179 707 176 C677 173 655 171 646 183 C631 203 650 229 679 242 Q705 256 742 261 C777 267 779 299 822 312 C855 329 877 323 904 336",
        "875b5b",
        2.12,
    )
    thumb.shape(
        "647 211 C668 241 727 239 764 251 C795 259 809 299 857 304 L923 309 Q959 327 975 367 L893 331 C825 319 799 311 775 284 Q759 260 731 258 Q660 245 647 211Z",
        "efb3a2",
    )
    thumb.shape(
        "653 190 Q661 181 688 183 L721 193 Q733 200 724 219 Q707 235 676 220 Q649 210 653 190Z",
        "f7c4b4",
        "c77d74",
        1.26,
    )
    thumb.shape("655 197 C653 169 699 183 722 194 Q674 186 660 203Z", "fff1dc")
    thumb.line("712 224 Q724 221 727 211", "ffe5d0", 2.25)
    thumb.line("752 195 Q760 211 751 219", "d39182", 1.15)
    thumb.line("763 202 Q768 210 763 215", "e3a08f", 1.22)
    thumb.line("790 231 Q804 244 802 253", "ce8b7b", 1.1)
    thumb.shape("794 203 C864 207 906 229 918 258 Q851 233 809 235 Q807 218 794 203Z", "ffe7cf")
    fore = thumb.finish()
    sleeve = Paper()
    sleeve.shape(
        "977 148 C995 138 1031 151 1068 149 L1051 527 Q1015 524 985 508 C971 500 957 472 949 447 L950 352Z",
        "f7e9d5",
        "95756f",
        1.73,
    )
    sleeve.shape("944 192 Q998 169 1040 220 L1043 362 Q1010 324 973 345 L957 391Z", "e7d4c3")
    sleeve.shape(
        "1000 177 C1048 218 1071 261 1063 379 Q1043 417 1013 444 C962 466 911 418 895 375 Q896 339 913 300 C929 261 947 204 977 183 Q988 173 1000 177Z",
        "fff4e4",
        "947269",
        2.13,
    )
    sleeve.shape(
        "923 296 Q922 353 991 415 C1014 430 1037 400 1042 377 Q1031 431 1009 444 Q955 457 898 376 Q901 348 923 296Z",
        "e5d1c5",
    )
    sleeve.line("910 315 Q899 341 900 362", "c29786", 1.6)
    for j in range(11):
        u = j / 10
        xx = 995 - u * 93 + 9 * sin(u * 3.14159)
        yy = 184 + 186 * u
        sleeve.line(
            [
                (xx, yy),
                (xx + 30 - 3 * u, yy + 18 + u * 14),
                (xx + 73, yy + 38 + u * 18),
                (xx + 94, yy + 46 + u * 18),
            ],
            "c4a598",
            1.22,
        )
    sleeve.line("995 185 Q946 216 911 349", "fffaf0", 3.01)
    return palm, fore, sleeve.finish()


def split(im, mask):
    """Front/back halves in the *same* page coordinate system."""
    a = np.asarray(im).copy()
    b = np.asarray(im).copy()
    a[mask] = 0
    b[~mask] = 0
    return Image.fromarray(a), Image.fromarray(b)


def light():
    x, y = xy()
    v = x + 0.635 * y
    alpha = 4.0 + 11 * np.exp(-(((v - 821) / 184) ** 2)) + 8 * np.exp(-(((v - 56) / 260) ** 2))
    rng = np.random.default_rng(37)
    return rgba((255, 240, 202), alpha + rng.normal(0, 2, (1024, 1024)).astype(np.float32))


def build_frame(version, approach=False):
    wood = table()
    binding, block, lower_page = lower()
    leaf_top = leaf()
    supporting, left_thumb, left_sleeve = left()
    fingertip, thumb, cuff = right()
    slip_asset = slip(version)
    card, m = project(slip_asset)
    if approach:
        # Start of insertion. The same grip and hole travel towards the
        # reader along the card's long axis, with recomputed occlusions.
        dx, dy = 18, -68

        def translate(p):
            frame = Image.new("RGBA", p.size)
            frame.paste(p, (dx, dy))
            return frame

        card, fingertip, thumb, cuff = map(translate, (card, fingertip, thumb, cuff))
        m = np.array([[1.0, 0.0, dx], [0.0, 1.0, dy], [0.0, 0.0, 1.0]]) @ m
    bottom = aplane(lower_page)
    upper = aplane(leaf_top)
    exposed, hidden = split(card, upper > 0.5)
    contact = aplane(thumb) * aplane(exposed) * aplane(fingertip)
    buried = aplane(hidden) * bottom
    anchoring = aplane(left_thumb) * bottom
    near = aplane(exposed)
    thumbshade = shadow(thumb, -3, 5, 4, 0.47, clip=near + aplane(fingertip))
    paper_shadow = shadow(card, 9, 15, 8, 0.27, clip=bottom)
    page_shadow = overlay(
        shadow(leaf_top, 5, 10, 7, 0.23), shadow(leaf_top, 9, -12, 10, 0.19, clip=bottom + aplane(card))
    )
    page_edge = shadow(leaf_top, 6, -8, 7, 0.21, clip=aplane(exposed))
    layers = [
        ("01 · maple desktop", wood),
        (
            "02 · weight on desk",
            overlay(shadow(binding, 11, 31, 18, 0.33), shadow(binding, 5, 12, 6, 0.22)),
        ),
        ("03 · far fingers support the book", supporting),
        ("04 · cover and ribbon", binding),
        ("05 · signatures", block),
        ("06 · lower spread", lower_page),
        ("07 · slip cast", paper_shadow),
        ("08 · hidden end of personal slip", hidden),
        ("09 · gap shadow from leaf", page_shadow),
        ("10 · lifted leaf", leaf_top),
        (
            "11 · grip pressure",
            overlay(
                shadow(left_thumb, 11, 11, 8, 0.33, clip=bottom),
                shadow(left_thumb, 3, 6, 3, 0.25, clip=bottom),
            ),
        ),
        ("12 · supporting thumb", left_thumb),
        ("13 · left cuff", left_sleeve),
        ("14 · right hand cast", shadow(overlay(fingertip, thumb, cuff), 20, 40, 23, 0.27)),
        ("15 · index behind slip and folded fingers", fingertip),
        ("16 · exposed end of personal slip", exposed),
        ("17 · contact at lifted edge", page_edge),
        ("18 · thumb pressure shadow", thumbshade),
        ("19 · gripping thumb", thumb),
        ("20 · right cuff", cuff),
        ("21 · bounced light", light()),
    ]
    combined = overlay(*(img for _, img in layers))
    corners = np.array([[[47, 44]], [[47, 435]], [[47, 98]]], np.float32)
    feature = cv2.perspectiveTransform(corners, m).reshape(-1, 2)
    x, y = xy()
    hx, hy = feature[0]
    hole = ((x - hx) ** 2 + (y - hy) ** 2) < 7**2
    check(not (aplane(card)[hole] > 0.12).any(), "Not punched through")
    exposed_core = (near > 0.95) & (aplane(thumb) < 0.08)
    hole_clear = 1.0 - float((aplane(thumb) * hole).sum() / hole.sum())
    i, j = np.where(contact > 0.95)
    entry = grow(upper > 0.5, 4) & (near > 0.5)
    vy, vx = np.nonzero(entry)
    facts = dict(
        homography=m.tolist(),
        features=feature.tolist(),
        hole_fraction=hole_clear,
        contact_pixels=int(i.size),
        pinch_center=[float(j.mean()), float(i.mean())] if i.size else [],
        insertion_center=[float(vx.mean()), float(vy.mean())] if vx.size else [],
        edge_px=int(vx.size),
        left_press=int((anchoring > 0.5).sum()),
        buried=int((buried > 0.5).sum()),
        visible=int(exposed_core.sum()),
        version=version,
    )
    facts["eligible"] = bool(
        i.size > 300
        and facts["buried"] > 7000
        and facts["visible"] > 3800
        and vx.size > 150
        and facts["left_press"] > 2000
        and hole_clear > 0.96
        and feature[0][1] < i.mean() < vy.mean() < feature[1][1]
    )
    # A given mask is independent of the rendered candidate or seed. Keep the
    # card and contact order under the fingers and across the lifted edge.
    protected = (aplane(card) > 0.01) | hole
    pressure = (contact > 0.02) | (anchoring > 0.6)
    preserve = grow(protected, 7) | grow(pressure, 4) | grow(entry, 10)
    # The hand may still be restyled. Lock only its interlocked edge, not all
    # skin. The hand geometry elsewhere is just a proposal.
    scene = (
        aplane(binding)
        + aplane(supporting)
        + aplane(fingertip)
        + aplane(cuff)
        + aplane(left_sleeve)
        + aplane(left_thumb)
        + aplane(thumb)
    ) > 0.02
    allowed = grow(scene, 40) & ~preserve
    alpha = quant(soften_inner(allowed, 14) * 255)
    mask = quant(feather(allowed, 5.75) * 255)
    overlay_img = overlay(
        combined,
        rgba((42, 112, 174), 130 * protected),
        rgba((159, 27, 60), 205 * (contact > 0.5)),
        rgba((182, 119, 0), 165 * (anchoring > 0.5)),
        rgba((25, 136, 122), 225 * grow(entry, 2)),
    )
    evidence = dict(
        base=combined.convert("RGB"),
        mask=Image.fromarray(mask),
        alpha=Image.fromarray(alpha),
        locked=Image.fromarray(quant(255 * preserve)),
        test=overlay_img,
        slip=card,
        lift=leaf_top,
        reach=Image.fromarray(quant(255 * contact)),
    )
    return layers, facts, evidence


def draft(index):
    d = WORK / "development" / ("scene-" + index)
    d.mkdir(parents=True)
    started = time.monotonic()
    for name in ("pigment", "book"):
        shutil.copyfile(Path(__file__).with_name(name + ".py"), d / (name + ".py"))
    layers, facts, proof = build_frame("v1")
    for k in ("base", "mask", "test", "locked"):
        proof[k].save(d / (k + ".png"))
    for k in ("v1", "v2"):
        slip(k).save(d / (k + ".png"))
    save(d / "study.json", dict(at=utc(), seconds=time.monotonic() - started, **facts))
    seal(d)
    print(facts)


def action_key(k, version):
    if k != "own":
        raise ValueError("the shop's instance cannot inherit the personal slip")
    return f"personal-{version}.png"


def fetch(d, key, version):
    record = read(d / "continuity.json")
    entry = record["own"][version]
    file = d / action_key(key, version)
    check(digest(file) == entry["bytes"], "Changed history")
    image = Image.open(file).convert("RGBA")
    check(pixel_sha(image) == entry["rgba"], "Changed slip")
    return image


def commits(d):
    own = {}
    shop = {"id": "shop", "version": "unchanged", "image": "unknown", "linked_to_own": False}
    for k in ("v1", "v2"):
        asset = slip(k)
        asset.save(d / action_key("own", k))
        own[k] = dict(
            day=13 if k == "v1" else 64,
            bytes=digest(d / action_key("own", k)),
            rgba=pixel_sha(asset),
            hole=[47, 44, 12],
            crease=k == "v2",
            origin=None if k == "v1" else "v1",
            cause=None,
        )
    save(d / "continuity.json", dict(shop=shop, own=own, display="paper, unlit and unposed"))
    first = fetch(d, "own", "v1")
    later = fetch(d, "own", "v2")
    recovered = fetch(d, "own", "v1")
    try:
        fetch(d, "shop", "v2")
    except ValueError:
        shop_blocked = True
    else:
        shop_blocked = False
    change = changes(first, later)
    check(change.any() and shop_blocked and pixel_sha(recovered) == own["v1"]["rgba"], "Continuity failure")
    check((np.array(first.getchannel("A")) == np.array(later.getchannel("A"))).all(), "Hole moved")
    save(
        d / "lookup.json",
        dict(
            at=utc(),
            changed=int(change.sum()),
            v1=own["v1"]["rgba"],
            shop_blocked=shop_blocked,
            d100_v2=pixel_sha(later),
            d13_restored=pixel_sha(recovered),
            extraction_drawn=False,
            relit=False,
        ),
    )


def package():
    t = time.monotonic()
    d = WORK / "scene"
    d.mkdir()
    for name in ("book", "pigment"):
        shutil.copyfile(Path(__file__).with_name(name + ".py"), d / (name + ".py"))
    commits(d)
    params = []
    for name, version, approach in (
        ("approach", "v1", True),
        ("proposal", "v1", False),
        ("fold", "v2", False),
    ):
        stack, info, images = build_frame(version, approach)
        check(info["eligible"], "Contact evidence missing")
        loaded = fetch(d, "own", version)
        check(pixel_sha(loaded) == pixel_sha(slip(version)), "Card version")
        output = save_ora(d, name, stack)
        check(not changes(output, images["base"]).any(), "OpenRaster differs from proposal")
        params.append(info)
        if name == "proposal":
            for k, v in images.items():
                if k != "base":
                    v.save(d / (k + ".png"))
        del images, stack
    before, after, fold = params
    check(
        before["buried"] + 2600 < after["buried"]
        and before["visible"] > after["visible"]
        and before["pinch_center"][1] < after["pinch_center"][1]
        and before["features"][0][1] < after["features"][0][1],
        "Insertion direction inconsistent",
    )
    diff = changes(Image.open(d / "proposal.png"), Image.open(d / "fold.png"))
    support = np.asarray(Image.open(d / "slip.png").getchannel("A")) > 0
    check(diff.sum() > 200 and not (diff & ~support).any(), "Unrelated fold change")
    info = dict(
        at=utc(),
        frames=params,
        fold_diff_px=int(diff.sum()),
        fold_outside=int((diff & ~support).sum()),
        elapsed_s=time.monotonic() - t,
        evidence="same slip and grip approach, insertion, simulated crease on same placement. No D100 drawing",
    )
    save(d / "report.json", info)
    seal(d)
    for arm in ("flat", "layers"):
        key = "insert-" + arm + "-3141"
        data = dict(base=Image.open(d / "proposal.png").convert("RGB"))
        if arm == "layers":
            data.update(
                mask=Image.open(d / "mask.png"),
                alpha=Image.open(d / "alpha.png"),
                locked=Image.open(d / "locked.png"),
            )
        get_guide(
            [key],
            key,
            data,
            dict(
                scene=digest(d / "SHA256.json"),
                arm=arm,
                contact=after["eligible"],
                ready_for_production_review=False,
            ),
        )
    print(before["buried"], after["buried"], info["fold_diff_px"], info["elapsed_s"])


def resolve(key):
    d = WORK / "scene-results" / key
    src = WORK / "scene"
    guide = WORK / "guides" / key
    verify(src)
    verify(guide)
    check(key in ("insert-layers-3141", "insert-flat-3141"), "Wrong key")
    raw = Image.open(artifact(key)).convert("RGB")
    t = time.monotonic()
    d.mkdir(parents=True)
    base = Image.open(src / "proposal.png").convert("RGBA")
    check(pixel_sha(base) == pixel_sha(Image.open(guide / "base.png")), "Incorrect book frame")
    protected = np.asarray(Image.open(src / "locked.png")) > 0
    flat = key == "insert-flat-3141"
    if flat:
        alpha = np.full(protected.shape, 255, np.uint8)
    else:
        alpha = np.asarray(Image.open(guide / "alpha.png"))
    stack = [("unmodified proposal", base), ("new paint", rgba(rgb(raw), alpha))]
    out = save_ora(d, "scene", stack)
    changed = changes(base, out)
    fold = Image.open(src / "fold.png").convert("RGBA")
    updated = overlay(fold, stack[-1][1])
    updated.save(d / "fold-at-same-angle.png")
    if not flat:
        check(not (changed & protected).any(), "Edited protected grip")
        check(not (changes(out, updated) & ~protected).any(), "Fold moved outside retained area")
    thumbnail(out, 500).save(d / "thumbnail.png")
    diff_plate(base, out, 3).save(d / "change-x3.png")
    receipt = dict(
        at=utc(),
        elapsed=time.monotonic() - t,
        raw=digest(artifact(key)),
        original=pixel_sha(base),
        display=pixel_sha(out),
        hold_px=int(protected.sum()),
        raw_hold_diff=int((changes(base, raw) & protected).sum()),
        change_px=int(changed.sum()),
        hold_diff=int((changed & protected).sum()),
        fold_automatically_visible_px=int(changes(out, updated).sum()),
    )
    save(d / "report.json", receipt)
    seal(d)
    print(receipt)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["draft", "package", "resolve"])
    p.add_argument("items", nargs="*")
    a = p.parse_args()
    if a.mode == "draft":
        draft(*a.items)
    elif a.mode == "package":
        package()
    else:
        for item in a.items:
            resolve(item)
