"""Original landscapes for the horizon and night-sky stationery."""

from math import cos, sin
from .ink import Canvas, HEIGHT, WIDTH, birds, leaf, mix, stars, tint


def _clouds(c, p, rng, evening):
    for x, y, w in ((-10, 175, 326), (154, 229, 266), (892, 176, 370),
                    (550, 254, 301), (650, 205, 223), (40, 80, 157)):
        color = mix(p.horizon, p.sky, y / -490 + (.96 if evening else .65))
        width = w/8
        for i in range(8):
            a = x + width*i
            r = (13+32*sin(i*.45)) * rng.uniform(.5, 1.3)
            c.oval(color, a-width*1.47, y-r, a+width*1.47, y+2)
        c.oval(color, x-width*2.1, y-7, x+w+width*1.3, y+5)
        c.oval(tint(p.horizon, 90), x-width*1.4, y-1, x+w, y+7)
        for i in range(11):
            a = x+rng.randrange(-34, w)
            b = y+rng.randrange(-6, 16)
            c.line(tint(p.sun, 90), 1.5, (a, b), (a+rng.randrange(14, 78), b))
    for _ in range(64):
        x, y = rng.randrange(WIDTH), rng.randrange(110, 306)
        c.oval(tint(p.horizon, 86), x, y, x+rng.randrange(32, 181), y+rng.randrange(1, 5))


def _coastal_town(c, p, rng):
    c.poly(p.far, (0, 211), (81, 229), (105, 260), (240, 287), (366, 321), (0, 321))
    walls = mix(p.far, p.ink, .4)
    for x in range(0, 272, 16):
        y = int((x-120)**2*.0009 + 256 + rng.randrange(31))
        w = rng.randrange(14, 30)
        color = rng.choice((p.far, walls, p.wood, p.air))
        c.box(color, x, y, x+w, 315)
        c.poly(walls, (x-3, y), (x+w*.6, y-12), (x+w+3, y))
        c.box(p.gilt, x+6, y+4, x+9, y+8)
    c.box(walls, 174, 215, 212, 302)
    c.poly(walls, (169, 217), (193, 158), (217, 217))
    c.box(p.gilt, 191, 155, 194, 165)
    c.dot(p.sun, 193, 233, 8)
    for x in (180, 190, 200):
        c.box(p.gilt, x, 247, x+4, 257)
    c.poly(p.near, (0, 262), (70, 286), (146, 283), (176, 301),
           (288, 297), (416, 320), (0, 322))
    for i in range(65):
        x = rng.randrange(240)
        c.dot(p.near, x, 285+x*.07+rng.randrange(-4, 14), rng.randrange(3, 14))


def _waves(c, p, rng, reflection):
    c.wash(mix(p.sea, p.air, .46), p.sea, 320, 430)
    c.wash(p.sea, p.near, 430, HEIGHT)
    c.line(p.sun, 2, (0, 320), (WIDTH, 320))
    for _ in range(640):
        x, y = rng.randrange(WIDTH), rng.randint(323, HEIGHT)
        w = (y-310)*rng.random()*.56+4
        depth = (y-317)/280
        color = (p.horizon if rng.random() < .33 else rng.choice((p.teal, p.ink)))
        c.poly(tint(color, rng.randrange(34, 138)), (x, y), (x+w*.8, y-depth*5),
               (x+w, y), (x+w*.4, y+depth*2))
    c.poly(tint(p.gilt, 39), (reflection-41, 321), (reflection+51, 321),
           (reflection+189, 608), (reflection-227, 608))
    for _ in range(234):
        y = rng.randint(321, HEIGHT)
        offset = rng.gauss(0, 30+(y-320)*.28)
        x = reflection+offset
        w = rng.randint(4, 61) * (1+(y-320)*.0027)
        color = (p.sun if abs(offset) < 52 else p.gilt)
        if rng.random() < .066:
            c.spark(color, x, y, w*.1)
        else:
            c.line(tint(color, rng.randrange(86, 247)), rng.uniform(.5, 3.6),
                   (x-w*.5, y), (x+w*.5, y))
    for x, y in ((221, 438), (345, 513), (600, 559), (442, 405), (269, 468)):
        c.curve(tint(p.sun, 164), 2, (x, y), (x+58, y+5, x+56, y-13, x+110, y-7),
                (x+129, y-4, x+154, y-6))


def _sailboat(c, p, x, y, s):
    c.line(p.ink, 2, (x, y), (x, y-s))
    c.poly(p.sun, (x-s*.58, y-s*.1), (x-3, y-s*.95), (x-3, y-s*.15))
    c.poly(p.accent, (x+3, y-s*.15), (x+3, y-s*.74), (x+s*.5, y-s*.12))
    c.poly(p.ink, (x-s*.65, y-s*.07), (x+s*.6, y-s*.07),
           (x+s*.39, y+s*.05), (x-s*.42, y+s*.05))
    c.line(p.sun, 1.5, (x-s*.62, y+s*.06), (x+s*.82, y+s*.06))
    c.poly(tint(p.ink, 94), (x-s*.33, y+s*.09), (x+s*.41, y+s*.09),
           (x+s*.12, y+s*.16), (x-s*.28, y+s*.2))


def _headland(c, p, rng):
    c.poly(p.ink, (569, 464), (633, 435), (665, 393), (707, 370), (744, 333),
           (793, 314), (941, 316), (1108, 307), (1203, 244), (1203, HEIGHT),
           (860, HEIGHT), (828, 572), (773, 566), (749, 534), (681, 525),
           (666, 490), (610, 482))
    lit = mix(p.far, p.air, .33)
    c.poly(p.near, (574, 460), (642, 427), (676, 389), (706, 390), (661, 449),
           (655, 481), (615, 465))
    c.poly(lit, (592, 450), (623, 433), (668, 390), (698, 379), (668, 404), (638, 447))
    c.poly(p.near, (673, 421), (740, 328), (803, 313), (772, 413), (730, 442), (706, 492))
    c.poly(lit, (695, 385), (741, 325), (804, 314), (743, 354))
    c.poly(p.near, (682, 523), (705, 453), (745, 413), (720, 481), (731, 515))
    c.poly(lit, (664, 501), (704, 447), (747, 410), (718, 456), (685, 481))
    c.poly(p.near, (778, 429), (812, 338), (928, 319), (864, 448), (795, 526))
    c.poly(lit, (751, 446), (812, 333), (874, 320), (812, 364))
    c.poly(p.near, (793, 573), (841, 464), (895, 441), (872, 539))
    c.poly(lit, (755, 542), (832, 455), (897, 440), (844, 472), (796, 514))
    c.poly(p.near, (887, 442), (979, 322), (1110, 296), (1092, 420), (934, 540))
    c.poly(lit, (873, 419), (974, 319), (1084, 305), (964, 342))
    c.poly(p.near, (1078, 453), (1127, 304), (1203, 242), (1203, 408))
    c.poly(lit, (1106, 362), (1112, 295), (1203, 240), (1146, 307))
    for x, y, w in ((581, 463, 80), (654, 512, 83), (767, 563, 91)):
        c.curve(p.paper, 3, (x+25, y-23), (x-44, y+3, x+5, y+7, x+w, y+24))
        c.curve(tint(p.paper, 161), 2, (x-26, y+6), (x-31, y+19, x+w*.45, y+28))
        for _ in range(42):
            c.dot(tint(p.paper, rng.randint(62, 200)), x+rng.gauss(4, 22),
                  y+rng.gauss(-14, 13), rng.uniform(.3, 2.2))


def _lighthouse(c, p, rng, stripe, evening):
    # The keeper's house on the leeward side of the beacon.
    c.box(p.paper, 955, 263, 1061, 315)
    c.poly(p.gilt, (1045, 266), (1073, 231), (1098, 266), (1098, 319), (1045, 319))
    c.box(p.wood, 1004, 222, 1016, 242)
    c.poly(stripe, (949, 265), (977, 230), (1074, 230), (1045, 265))
    c.line(p.near, 4, (949, 265), (1045, 265), (1073, 230), (1102, 265))
    for x in (974, 1001, 1029, 1065):
        c.box(p.ink, x, 279, x+10, 304)
        c.box(p.gilt, x+2, 281, x+8, 292)

    c.poly(p.paper, (865, 109), (931, 109), (957, 328), (841, 328))
    c.poly(p.wood, (849, 254), (947, 254), (955, 296), (844, 296))
    for y in (120, 186, 252):
        w = (y-110)*.111
        c.poly(stripe, (865-w, y), (931+w, y), (936+w, y+39), (861-w, y+39))
    c.poly(tint(p.wood, 132), (903, 106), (931, 103), (957, 328), (903, 328))
    c.line(p.sun, 4, (864, 117), (842, 320))
    for y in (144, 207, 273):
        c.box(p.near, 884, y-11, 895, y+7)
        c.oval(p.near, 884, y-17, 895, y-6)
        c.box(p.gilt, 886, y-10, 890, y+2)
    c.poly(p.ink, (848, 104), (950, 104), (933, 119), (864, 119))
    c.box(p.ink, 868, 62, 928, 101)
    c.box(p.gilt, 873, 65, 923, 100)
    c.dot(p.sun, 890, 81, 13)
    c.poly(tint(p.sun, 67 if evening else 26), (0, 96), (891, 74), (891, 88), (0, 300))
    c.glow(p.sun, 228, 889, 79, 76)
    c.poly(stripe, (855, 62), (898, 28), (939, 62))
    c.line(p.ink, 2, (898, 14), (898, 36))
    c.dot(p.gilt, 898, 17, 4)
    c.box(p.ink, 854, 60, 940, 65)
    c.line(p.ink, 3, (846, 86), (950, 86))
    for x in range(846, 953, 13):
        c.line(p.ink, 2, (x, 86), (x, 104))
    for x in (872, 909, 923):
        c.line(p.ink, 3, (x, 63), (x, 104))
    ridge = [(x, 316 + 7*cos(x*.036) - max(x-1086, 0)*.54) for x in range(764, 1208, 4)]
    c.poly(p.ink, *ridge, (1203, 297), (1112, 327), (962, 351), (806, 330), (746, 357))
    for x, y in ridge:
        c.dot(rng.choice((p.near, p.ink, p.ink)), x, y, rng.randrange(3, 14))
        if rng.random() < .48:
            c.dot(tint(p.gilt, 155), x-3, y-10, rng.randint(2, 5))


def _flowers(c, p, rng, color):
    c.shape(p.ink, (-2, 411), (187, 477, 333, 528, 482, 610), (-2, 610))
    flowers = []
    for x in range(2, 425, 12):
        y = 436 + x*.40 + 16*sin(.015*x)
        dx = rng.randrange(-9, 30)
        h = rng.randrange(15, 77)
        c.line(p.ink, 3.5, (x, y+70), (x+dx, y-h))
        for j in range(3):
            leaf(c, p.ink, x+dx*.7, y-h*.42, rng.randrange(25, 63),
                 rng.choice((-.40, -.31, -.19, -.08)), 13)
        if rng.random() < .4 and x+dx > 21:
            flowers.append((x+dx, y-h))
    for x in range(8, 349, 22):
        y = rng.randrange(502, 671)
        leaf(c, p.near, x, y, rng.randrange(25, 60), rng.choice((-.38, -.12)), 10)
    for x, y in flowers:
        r = rng.randrange(6, 16)
        petal = mix(color, p.gilt, rng.choice((0, .09, .40)))
        angle = rng.random()
        for i in range(5):
            a = angle + i*1.257
            c.dot(petal, x+r*cos(a), y+r*sin(a), r*.83)
        c.dot(p.gilt, x, y, r*.69)
        c.dot(p.ink, x, y, r*.3)


def coast(p, rng, variant, references, evening):
    c = Canvas()
    c.wash(p.sky, p.air, 0, 218)
    c.wash(p.air, p.horizon, 218, 330)
    if evening:
        stars(c, rng, 194, 178)
    _clouds(c, p, rng, evening)
    x = (495, 434, 583)[variant]
    c.sun(p.sun, x, (229, 207, 192)[variant], 84, crescent=evening)
    _coastal_town(c, p, rng)
    _waves(c, p, rng, x)
    _sailboat(c, p, 367, 357, 63)
    _sailboat(c, p, 583, 335, 36)
    _headland(c, p, rng)
    _lighthouse(c, p, rng, references.get("library-wide", p.accent), evening)
    birds(c, p.ink, 573, 122, 1.8)
    birds(c, p.near, 354, 214, .8)
    _flowers(c, p, rng, references.get("qingxi-q2", p.accent))
    return c.finish()


def _pines(c, rng, color, x, y, h):
    for i in range(7):
        a = y-h+i*.115*h
        b = h*(.073+.015*i)
        c.poly(color, (x, a), (x-b, a+h*.24), (x, a+h*.21), (x+b, a+h*.24))
        if h > 90:
            c.line(color, h*.018, (x, a+h*.16), (x+rng.uniform(-b, b), a+h*.25))
    c.box(color, x-h*.017, y-h*.7, x+h*.017, y+h*.11)


def _mountains(c, p, rng):
    c.poly(p.far, (0, 250), (270, 331), (348, 311), (498, 351),
           (653, 279), (681, 299), (819, 158), (883, 235),
           (924, 211), (1155, 309), (1200, 251), (1200, 444), (0, 460))
    c.poly(p.near, (819, 158), (882, 234), (924, 211), (1138, 301), (1096, 363),
           (940, 243), (979, 343), (839, 231), (822, 273), (784, 218))
    c.poly(p.paper, (707, 274), (819, 158), (879, 231), (829, 205), (813, 221),
           (816, 170), (781, 239), (778, 223), (743, 269), (751, 244))
    c.poly(p.air, (840, 274), (924, 211), (972, 231), (930, 223), (960, 259),
           (923, 238), (922, 219), (878, 261), (887, 241))
    c.poly(p.air, (522, 354), (650, 279), (681, 300), (654, 291), (630, 326),
           (637, 298), (604, 331), (609, 315))
    c.poly(p.near, (0, 279), (321, 348), (613, 423), (665, 405), (767, 363),
           (881, 368), (1020, 294), (1128, 311), (1203, 240),
           (1203, 468), (0, 463))
    ridge = [(x, 413-(x-541)*.18 + sin(x*.023)*17) for x in range(541, 1209, 6)]
    c.poly(p.near, *ridge, (1208, 438), (541, 438))
    for x, y in ridge:
        _pines(c, rng, p.near, x, y, rng.randint(8, 48))
    c.wash(mix(p.sea, p.horizon, .4), p.sea, 424, 610)
    for _ in range(350):
        x = rng.randrange(267, 1024)
        y = rng.randrange(426, 589)
        c.line(tint(rng.choice((p.near, p.paper, p.teal)), 84), rng.uniform(.5, 3),
               (x, y), (x+rng.randrange(5, 74), y))
    c.poly(mix(p.ink, p.near, .45), (685, 480), (814, 441),
           (991, 408), (1203, 355), (1203, 610), (543, 610),
           (694, 555), (888, 507))
    c.curve(p.gilt, 2, (690, 482), (768, 485, 906, 523, 927, 494))
    for x in range(781, 1230, 19):
        y = 468-(x-744)*.19 + sin(x*.023)*6
        _pines(c, rng, p.ink, x, y, rng.randint(21, 94))


def _dome(c, p, roof):
    # The open slit is visible, with the telescope fixed to its support ring.
    c.box(p.ink, 218, 263, 522, 406)
    c.box(p.near, 231, 281, 507, 397)
    c.box(p.far, 443, 283, 509, 390)
    c.dot(roof, 370, 259, 140)
    c.box(p.near, 228, 261, 510, 403)
    c.shape(mix(roof, p.near, .65), (230, 260),
            (229, 148, 334, 106, 391, 122),
            (308, 142, 309, 239, 310, 260))
    c.shape(p.ink, (378, 120), (425, 118, 479, 170, 493, 202),
            (438, 219), (412, 155, 344, 130, 345, 122))
    c.pen.arc((c.pt(230, 119), c.pt(510, 399)), 189, 273, p.sun, 3*c.scale)
    c.curve(p.ink, 2.5, (323, 258), (323, 170, 339, 139, 362, 119))
    c.curve(p.ink, 2.5, (486, 259), (482, 184, 426, 123, 371, 119))
    c.curve(p.ink, 2, (231, 231), (290, 243, 425, 244, 504, 232))
    c.poly(p.ink, (417, 155), (571, 58), (600, 113), (449, 197))
    c.poly(p.far, (421, 151), (570, 64), (580, 82), (432, 169))
    c.poly(p.paper, (430, 146), (563, 66), (565, 73), (434, 150))
    c.line(p.ink, 15, (558, 53), (598, 118))
    c.line(p.gilt, 3, (564, 48), (604, 113))
    c.line(roof, 12, (467, 118), (497, 169))
    c.line(p.gilt, 2, (468, 115), (499, 167))
    c.line(p.gilt, 2, (538, 72), (571, 129))
    c.line(p.ink, 3, (236, 242), (226, 260))
    c.box(p.ink, 208, 259, 533, 277)
    c.box(p.gilt, 205, 256, 536, 260)
    c.line(p.ink, 2, (208, 225), (531, 225))
    for x in range(208, 533, 18):
        c.line(p.ink, 2, (x, 225), (x, 258))
    c.box(p.ink, 429, 303, 477, 401)
    c.box(roof, 435, 309, 471, 403)
    c.box(p.sun, 441, 316, 465, 340)
    c.line(roof, 2, (453, 316), (453, 340))
    c.line(roof, 2, (441, 328), (465, 328))
    c.dot(p.sun, 442, 356, 3)
    for x in (254, 313, 372):
        c.box(p.ink, x-5, 306, x+30, 356)
        c.box(p.gilt, x, 311, x+25, 353)
        c.box(p.sun, x, 311, x+25, 326)
        c.line(p.near, 3, (x+12, 309), (x+12, 354))
        c.line(p.near, 2, (x, 327), (x+25, 327))
        c.glow(p.gilt, 131, x+9, 325, 55)
    c.glow(p.sun, 145, 594, 72, 54)


def _trail(c, p, stone):
    # The path narrows as it climbs, with the widest and darkest steps nearest.
    c.shape(mix(stone, p.ink, .35), (431, 391),
            (243, 438, 420, 500, 222, 609), (466, 609),
            (529, 531, 331, 450, 468, 391))
    c.shape(tint(p.gilt, 67), (431, 392), (372, 419, 340, 447, 346, 483),
            (352, 530, 298, 568, 280, 584), (379, 512, 339, 484, 386, 446))
    for x, y, w, h in ((422, 397, 27, 2), (405, 405, 30, 2), (381, 419, 38, 4),
                       (358, 441, 57, 6), (346, 472, 73, 8), (334, 511, 106, 13),
                       (293, 569, 156, 17)):
        c.poly(tint(p.ink, 89), (x, y), (x+w, y), (x+w-2, y+h), (x+w*.15, y+h*.73))
        c.line(tint(p.sun, 151), max(1, h*.16), (x, y), (x+.6*w, y))
    # Posts, rails and a warm lantern.
    for x, y, h in ((215, 493, 77), (279, 470, 64), (330, 448, 54)):
        c.box(p.near, x-5, y-h, x+6, y)
        c.line(p.far, 2, (x+5, y-h), (x+5, y))
        c.line(p.gilt, 2, (x-5, y-h), (x+5, y-h))
    for dy in (0, 26):
        c.poly(p.near, (214, 423+dy), (332, 400+dy*.6), (332, 406+dy*.6), (214, 433+dy))
        c.line(p.far, 1.5, (214, 423+dy), (332, 400+dy*.6))
    c.box(p.near, 525, 352, 531, 474)
    c.line(p.far, 1, (525, 379), (525, 472))
    c.poly(p.ink, (510, 350), (528, 334), (546, 350), (540, 380), (516, 380))
    c.poly(p.sun, (514, 351), (542, 351), (537, 376), (518, 376))
    c.line(p.wood, 2, (528, 351), (528, 376))
    c.glow(p.gilt, 184, 527, 365, 93)
    c.oval(tint(p.gilt, 64), 478, 468, 555, 475)
    c.box(p.near, 520, 466, 534, 472)


def sky(p, rng, variant, references, evening):
    c = Canvas()
    c.wash(p.ink, p.sky, 0, 90)
    c.wash(p.sky, p.air, 90, 349)
    c.wash(p.air, p.horizon, 349, 430)
    c.glow(p.teal, 100, 635, 112, 401)
    for i in range(780):
        x = rng.randrange(WIDTH)
        y = x*.4 + rng.gauss(-128, 31)
        c.dot(tint(p.paper, rng.randint(20, 94)), x, y, rng.uniform(.5, 2))
    stars(c, rng, 369, 342)
    c.sun(p.sun, (1034, 966, 942)[variant], (125, 113, 91)[variant], 68, crescent=evening)
    for x, y, size in ((708, 132, 199), (157, 139, 94), (673, 251, 70)):
        c.poly(tint(p.paper, 153), (x-3, y-1), (x+size, y-size*.565), (x+3, y+2))
        c.spark(p.sun, x, y, 6)
        c.glow(p.sun, 127, x, y, 18)
    _mountains(c, p, rng)
    _dome(c, p, references.get("library-wide", p.sea))
    c.shape(p.ink, (-5, 331), (328, 492, 441, 286, 664, 466),
            (587, 475, 601, 513, 637, 547), (683, 609), (0, 610))
    c.poly(p.near, (568, 426), (646, 463), (560, 482), (613, 556), (486, 501))
    c.poly(p.far, (580, 416), (642, 447), (594, 441), (562, 452), (540, 412))
    _trail(c, p, references.get("qingxi-q2", p.air))
    c.poly(p.ink, (835, 610), (902, 572), (973, 562), (1105, 517), (1203, 500), (1203, 610))
    for x, y, h in ((89, 451, 226), (145, 478, 282), (188, 495, 122),
                    (1109, 561, 279), (1001, 571, 226), (925, 623, 189),
                    (1160, 597, 418), (35, 627, 491), (137, 622, 243)):
        _pines(c, rng, p.ink, x, y, h)
    for _ in range(88):
        x, y = rng.randint(20, 1192), rng.randint(398, HEIGHT)
        if y < 469 and x > 554:
            continue
        if x < 244 or x > 818 or y > 564:
            c.dot(tint(p.gilt, rng.randint(93, 233)), x, y, rng.uniform(.6, 2.5))
    return c.finish()
