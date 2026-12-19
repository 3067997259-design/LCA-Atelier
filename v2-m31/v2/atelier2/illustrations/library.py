"""Sun through an arched reading-room window, made from original shapes."""

from .ink import Canvas, HEIGHT, WIDTH, birds, leaf, mix, stars, tint
from .reader import reader


def _courtyard(c, p, rng, variant, evening):
    c.wash(p.sky, p.air, 0, 211)
    c.wash(p.air, p.horizon, 211, 348)
    c.wash(p.horizon, p.air, 348, 525)
    if evening:
        stars(c, rng, 180, 225)
    sun_x = (515, 428, 613)[variant]
    c.sun(p.sun, sun_x, 225, 86, crescent=evening)
    for _ in range(55):
        x, y = rng.randrange(170, 808), rng.randrange(47, 354)
        a = rng.randint(30, 70)
        c.oval(tint(p.sun, a), x, y, x+rng.randrange(12, 132), y+rng.randrange(1, 5))
    birds(c, p.near, 443, 108, .74)
    for j in (0, 1):
        color = mix(p.far, p.horizon, .46-j*.21)
        x = 176
        while x < 906:
            y, w = rng.randint(297, 344) + j*38, rng.randint(12, 50)
            c.box(color, x, y, x+w, 490)
            c.poly(color, (x-2, y+2), (x+w*.7, y-14), (x+w+2, y+2))
            if rng.random() > .8:
                c.box(color, x+w*.23, y-24, x+w*.34, y)
            x += w - 2

    # The high clock tower and a few lit windows are outside the glass.
    tower = mix(p.far, p.air, .34)
    c.box(tower, 324, 274, 375, 423)
    c.box(p.far, 322, 260, 379, 262)
    c.box(p.far, 321, 271, 380, 276)
    for x in range(324, 380, 10):
        c.box(tower, x, 261, x+2, 275)
    c.poly(p.far, (315, 259), (340, 229), (351, 175), (360, 230), (385, 259))
    c.dot(p.far, 351, 199, 4)
    c.dot(p.horizon, 351, 304, 17)
    c.line(p.far, 2, (341, 300), (351, 304), (356, 291))
    for x in range(330, 371, 10):
        c.box(p.air, x, 334, x+4, 351)

    for j, base in enumerate((417, 479)):
        color = mix(p.far, p.near, (.18, .63)[j])
        for x in range(200, 865, 32):
            y = base - rng.randrange(10, 42)
            c.line(color, 5, (x, y), (x, 512))
            c.box(color, x-23, y+6, x+23, 515)
            for _ in range(26):
                c.dot(color, x+rng.randrange(-26, 26), y+rng.randrange(-17, 18),
                      rng.randrange(3, 21))
            for _ in range(8):
                c.dot(tint(p.gilt, 110), x+rng.randrange(-19, 20), y-rng.randrange(12, 34),
                      rng.randrange(1, 4))


def _window(c, p, trim):
    edge = mix(p.ink, p.wood, .34)
    # Repeated arches, concentric molding and a brass rosette.
    for x in (255, 547):
        c.shape(edge, (x-15, 150), (x+6, -48, x+292, -48, x+307, 150),
                (x+307, -2), (x-15, -2))
        for color, w, d in ((p.wood, 19, -8), (p.gilt, 3, -6), (edge, 8, 1), (p.gilt, 1, 9)):
            c.curve(color, w, (x+d, 165), (x+d, -31+d, x+292-d, -31+d, x+292-d, 165))
        c.line(trim, 4, (x+146, 20), (x+146, 475))
        for k in (-1, 1):
            c.curve(edge, 4, (x+146, 126), (x+146+k*33, 48, x+146+k*116, 74))
        c.dot(edge, x+146, 81, 26)
        c.dot(trim, x+146, 81, 23)
        c.dot(p.gilt, x+146, 81, 18)
        c.dot(p.horizon, x+146, 81, 15)
        c.spark(p.sun, x+146, 81, 8)
    for y in (126, 334, 453):
        c.box(edge, 239, y, 867, y+6)
        c.box(tint(p.gilt, 168), 239, y+6, 867, y+8)
    for x in (251, 546, 842):
        c.box(edge, x-11, -1, x+11, 491)
        c.box(trim, x-7, -1, x-2, 471)
        c.box(tint(p.gilt, 192), x+5, -1, x+6, 470)
        for y in (8, 112, 126, 329, 449):
            c.box(p.wood, x-16, y, x+16, y+8)
            c.box(p.gilt, x-16, y+6, x+16, y+8)
    c.box(edge, 180, 467, 890, 539)
    c.box(p.wood, 180, 469, 890, 475)
    c.box(p.gilt, 180, 467, 890, 469)
    for x in range(251, 866, 48):
        c.box(p.wood, x, 483, x+42, 504)
        c.box(edge, x+3, 485, x+40, 505)
    c.box(p.wood, 162, 508, 930, 514)


def _floor(c, p, trim):
    c.wash(p.wood, mix(p.ink, p.wood, .28), 513, HEIGHT)
    for x in range(-700, 1690, 130):
        c.line(tint(p.ink, 113), 1.5, (x, HEIGHT), (500+(x-500)*.65, 513))
    for y in (525, 547, 582):
        c.line(tint(p.ink, 103), 2, (0, y), (WIDTH, y))
    for x, w in ((281, 121), (414, 121), (561, 125), (696, 125)):
        c.poly(tint(p.air, 150), (x-40, 515), (x+w-40, 515),
               (x+w-248, 608), (x-270, 608))
        c.line(tint(p.horizon, 129), 3, (x-40, 517), (x+w-40, 517))
    c.poly(tint(trim, 177), (810, 513), (1150, 581), (931, 608), (562, 608))
    c.line(tint(p.gilt, 160), 1, (803, 522), (600, 608))


def _shelves(c, p, rng, right):
    """The book rows share a vanishing point. Book spines remain vertical."""
    wood = mix(p.ink, p.wood, .72)
    side = 1 if right else -1
    edge = 856 if right else 238
    vp_x, vp_y = 520, 274

    def depth(x):
        return (x-vp_x) / (edge-vp_x)

    def at(x, y):
        return vp_y + (y-vp_y)*depth(x)

    def strip(color, y, h, start=edge):
        x1 = 1205 if right else -5
        c.poly(color, (start, at(start, y)), (x1, at(x1, y)),
               (x1, at(x1, y+h)), (start, at(start, y+h)))

    def spine(x, y, w, h, color, special=False):
        x1 = x + w*side
        top, top1 = at(x, y-h), at(x1, y-h)
        base, base1 = at(x, y), at(x1, y)
        c.poly(color, (x, top), (x1, top1), (x1, base1), (x, base))
        c.poly(tint(p.ink, 57), (x, top), (x1, top1), (x1, top1+11), (x, top+6))
        c.line(tint(p.sun, 91), 1.5, (x, top+1), (x, base-3))
        c.line(tint(p.ink, 96), 1, (x1, top1), (x1, base1))
        if w > 9:
            band = p.gilt if special else tint(p.horizon, rng.randrange(74, 187))
            for ry in (y-4, y-h+5, y-h+7):
                c.line(band, 1.5, (x, at(x, ry)), (x1, at(x1, ry)))
            cx = (x + x1) / 2
            cy = at(cx, y-h*.61)
            if special:
                c.spark(p.sun, cx, cy, 7)
                c.dot(p.gilt, cx, cy+16, 2.5)
            elif rng.random() < .55:
                c.box(band, cx-w*.27, cy-3, cx+w*.27, cy+6)
            else:
                c.line(band, 1.5, (cx, cy-4), (cx, cy+8))

    strip(p.ink, -100, 622)
    colors = [p.near, p.wood, p.far, p.sea, p.accent, p.teal, p.air, p.gilt]
    for y in (34, 119, 201, 279, 356, 432, 505):
        pick = right and y == 119
        flat = right and y == 432
        x = edge + (26 if pick else 8) * side
        while 0 < x < WIDTH:
            if flat and x > 1046:
                break
            w = rng.randint(6, 16) * depth(x)
            h = rng.randint(48, 63)
            color = mix(rng.choice(colors), p.ink, min(.7, .24 + (depth(x)-1)*.29))
            spine(x, y, w, h, color)
            x += side * (w + rng.choice((.6, 1.4, 1.7, 3)))
        if flat:
            for i, (h, length, jacket) in enumerate(((13, 151, p.far), (10, 134, wood),
                                                    (17, 156, p.sea), (8, 142, p.gilt))):
                a = 1078 + (i % 3)*4
                b = a + length
                y0 = y - (0, 14, 25, 43)[i]
                for color, up, down in ((jacket, h, 0), (p.ink, h-1.2, 1.2),
                                        (mix(p.wood, p.gilt, .34), h-1.8, 1.8)):
                    left = a if color == jacket else a+8
                    c.poly(color, (left, at(left, y0-up)), (b, at(b, y0-up)),
                           (b, at(b, y0-down)), (left, at(left, y0-down)))
                c.line(tint(p.gilt, 143), 1.5, (a+10, at(a+10, y0-h*.5)), (b, at(b, y0-h*.5)))
        strip(tint(p.ink, 57), y-74, 26)
        strip(wood, y, 12, edge-6*side)
        strip(p.wood, y, 4, edge-6*side)
        strip(tint(p.gilt, 166), y, 1.4, edge-6*side)
        strip(p.ink, y+11, 2, edge-6*side)

    # Ends of bookcases and the volume whose spine is lit up.
    for x in ([edge, 1059] if right else [edge, 63]):
        w = depth(x) * 12
        c.box(wood, x-w, -20, x+w, at(x, 521))
        c.box(p.ink, x-w*.4, -20, x+w*.4, at(x, 517))
        c.line(p.gilt, 2, (x-w*side, 0), (x-w*side, at(x, 516)))
        c.line(tint(p.air, 159), 1, (x-w*.6*side, 0), (x-w*.6*side, at(x, 521)))
        for y in (244, 489):
            h = depth(x) * 5
            c.box(p.wood, x-w*1.25, at(x, y), x+w*1.25, at(x, y)+h)
            c.spark(p.gilt, x, at(x, y)-h*1.5, h*.9)
    if right:
        c.glow(p.gilt, 79, 870, 81, 69)
        c.poly(p.wood, (854, 55), (860, 50), (860, 119), (854, 114))
        spine(860, 120, 23, 69, p.accent, special=True)
        c.poly(p.gilt, (864, 120), (868, 120), (868, 143), (865, 139), (863, 144))
        c.spark(p.sun, 896, 72, 5)


def _pendant(c, p, x, y, scale):
    r = 39 * scale
    c.line(p.ink, 3, (x, -2), (x, y))
    c.glow(p.sun, 125, x, y+r/3, r*2.4)
    c.dot(p.sun, x, y+r/3, r*.32)
    c.box(p.wood, x-r*.23, y-r*.52, x+r*.23, y)
    c.shape(p.ink, (x-r, y+r*.38), (x-r*.72, y-r*.7, x+r*.72, y-r*.7, x+r, y+r*.38))
    c.line(p.gilt, 3*scale, (x-r, y+r*.37), (x+r, y+r*.37))
    c.line(p.gilt, 2, (x-r*.18, y-r*.39), (x+r*.18, y-r*.39))


def _table(c, p):
    shade = mix(p.ink, "#130f26", .38)
    c.poly(p.wood, (0, 482), (422, 482), (386, 557), (0, 557))
    c.poly(shade, (0, 558), (386, 558), (386, 580), (365, 580), (365, 610), (0, 610))
    c.line(p.gilt, 2, (0, 558), (386, 558), (422, 482), (0, 482))
    c.line(p.wood, 1, (0, 571), (386, 571))
    c.line(tint(p.gilt, 110), 1.5, (0, 536), (296, 536), (385, 543))
    c.oval(tint(shade, 115), 205, 505, 363, 520)
    c.poly(tint(shade, 160), (0, 536), (74, 489), (249, 503), (249, 526), (193, 536))
    for x, y, w, h, color in ((52, 484, 198, 42, shade), (29, 457, 187, 27, p.wood),
                               (57, 425, 184, 32, p.near)):
        c.poly(mix(color, p.air, .31), (x, y), (x+21, y-12), (x+w+13, y-12), (x+w, y))
        c.poly(color, (x+w, y), (x+w+13, y-12), (x+w+13, y+h-11), (x+w, y+h))
        c.box(color, x, y, x+w, y+h)
        c.box(mix(p.gilt, p.wood, .58), x+w*.5, y+4, x+w, y+h-4)
        c.line(p.gilt, 2, (x, y), (x+w, y))
        c.line(p.gilt, 1, (x+w*.5, y+3), (x+w*.5, y+h-3))
        c.line(tint(p.paper, 86), 1, (x+w*.5, y+h*.58), (x+w, y+h*.6))
        c.box(shade, x, y+4, x+15, y+h)
        c.line(p.gilt, 2, (x+22, y+4), (x+22, y+h-4))
    c.poly(p.accent, (145, 498), (151, 498), (159, 529), (155, 526), (152, 532))
    c.line(p.gilt, 1, (153, 497), (232, 497))
    c.curve(p.ink, 12, (341, 462), (386, 439, 368, 495, 340, 487))
    c.curve(p.gilt, 1, (341, 456), (376, 440, 378, 472, 358, 484))
    c.shape(p.near, (283, 450), (290, 499, 286, 515, 322, 514),
            (351, 512, 347, 488, 350, 450))
    c.oval(p.paper, 282, 444, 351, 459)
    c.oval(shade, 285, 447, 348, 458)
    c.spark(p.gilt, 324, 483, 8)
    c.curve(tint(p.paper, 145), 2, (316, 442), (344, 417, 281, 410, 324, 384))
    c.curve(tint(p.paper, 107), 3, (324, 436), (339, 413, 312, 420, 328, 403))
    for x, y, angle, length in ((0, 369, -.08, 95), (7, 366, -.18, 91),
                                 (33, 400, -.06, 100), (36, 392, -.25, 116),
                                 (78, 358, -.10, 95), (88, 343, -.23, 99)):
        leaf(c, shade, x, y, length, angle, 22)
    c.line(shade, 6, (0, 486), (102, 314))
    c.line(shade, 6, (0, 433), (30, 362))


def draw(p, rng, variant, references, evening):
    c = Canvas()
    trim = references.get("library-wide", p.wood)
    cloth = references.get("qingxi-q2", p.teal)
    _courtyard(c, p, rng, variant, evening)
    _window(c, p, trim)
    _floor(c, p, trim)
    _shelves(c, p, rng, False)
    _shelves(c, p, rng, True)

    for x, y, w in ((814, 48, 92), (738, 108, 36), (681, 166, 128)):
        c.poly(tint(p.sun, 26), (x, y), (x-w, y+16), (x-574-w, 608), (x-432, 608))
    c.glow(p.sun, 126, 512, 242, 326)
    _pendant(c, p, 304, 104, 1)
    _pendant(c, p, 757, 39, .67)
    reader(c, p, cloth)

    for _ in range(98):
        x, y = rng.randrange(111, 1132), rng.randrange(38, 546)
        if 656 <= x <= 790 and 140 <= y <= 230:
            continue
        if rng.random() < .08:
            c.spark(tint(p.sun, 207), x, y, rng.uniform(2, 5))
        else:
            c.dot(tint(p.sun, rng.randint(81, 200)), x, y, rng.uniform(.5, 2.1))
    _table(c, p)
    return c.finish()
