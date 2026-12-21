"""Code-drawn, unlettered layout plates and matching measurement overlays.

No images or paths from the scene are opened. The art is a deterministic model
of selected states, not a learned rendering or evidence about real anatomy.
"""
from __future__ import annotations

from functools import lru_cache
import hashlib
import math
import random
import re

from PIL import Image, ImageDraw, ImageFont

from .common import check
from .illustrations.caption import font_paths
from .scenelab_geometry import _size

INK = "#263C48"
PALE = "#FCF4DF"
CORAL = "#C55137"
GOLD = "#F1B64F"
TEAL = "#14616F"
RAIL = "#305569"
SKIN = "#F8C6A8"
SHADOW = "#D28A70"


def _blend(start, end, t):
    a, b = bytes.fromhex(start[1:]), bytes.fromhex(end[1:])
    return "#" + "".join(f"{round(x+(y-x)*t):02X}" for x, y in zip(a, b))


def _shade(colour, amount):
    return _blend(colour, "#FFFFFF" if amount > 0 else "#1D3441", abs(amount))


def _colour(text, default="#538B90"):
    if not text:
        return default
    if re.fullmatch(r"#[0-9A-Fa-f]{6}", text):
        return text
    for key, colour in (("湖蓝", "#5187A3"), ("墨蓝", "#344F69"), ("蜂蜜黄", "#E7AB46"),
                        ("青灰", "#78959A"), ("茶", "#9D543E"), ("栗", "#84473A"),
                        ("蓝", "#427AAB"), ("绿", "#458065"), ("黄", "#D6A435"), ("黑", "#354453"),
                        ("白", "#F9EDD8"), ("红", "#C35A45"), ("粉", "#DF9291"), ("紫", "#846AA6")):
        if key in text:
            return colour
    swatches = ("#3B8284", "#9C5966", "#CF8249", "#5C7196", "#547863", "#845E85", "#88543F")
    return swatches[hashlib.sha256(text.encode()).digest()[0] % len(swatches)]


def _bezier(*points, steps=18):
    path = []
    for index in range(steps+1):
        row = points
        t = index/steps
        while len(row) > 1:
            row = [(x + (a-x)*t, y + (b-y)*t) for (x, y), (a, b) in zip(row, row[1:])]
        path.append(row[0])
    return path


@lru_cache(maxsize=48)
def _font(size):
    return ImageFont.FreeTypeFont(str(font_paths()[0]), size, index=0, layout_engine=ImageFont.Layout.BASIC)


class _Stage:
    """The reference layout uses a height of 800 units. A wider output exposes more horizontal space."""
    def __init__(self, width, height):
        _size(width, height)
        self.aa = 2 if width*height <= 1_500_000 else 1
        self.width, self.height = width, height
        self.scale = self.aa * height / 800
        self.dx = self.aa * width / 2 - 600*self.scale
        self.left = 600 - width*400/height
        self.right = 1200 - self.left
        self.im = Image.new("RGB", (width*self.aa, height*self.aa), PALE)
        self.draw = ImageDraw.Draw(self.im)

    def point(self, x, y):
        return (round(x*self.scale + self.dx), round(y*self.scale))

    def box(self, x1, y1, x2, y2):
        return (self.point(min(x1, x2), min(y1, y2)), self.point(max(x1, x2), max(y1, y2)))

    def size(self, n):
        return max(1, round(n*self.scale))

    def line(self, points, colour=INK, width=2):
        self.draw.line([self.point(*point) for point in points], fill=colour,
                       width=self.size(width), joint="curve")

    def rect(self, x1, y1, x2, y2, colour, stroke=None, width=1, radius=0):
        box = self.box(x1, y1, x2, y2)
        if radius:
            self.draw.rounded_rectangle(box, self.size(radius), fill=colour, outline=stroke, width=self.size(width))
        else:
            self.draw.rectangle(box, fill=colour, outline=stroke, width=self.size(width))

    def dot(self, x, y, rx, ry, colour, stroke=None, width=1):
        self.draw.ellipse(self.box(x-rx, y-ry, x+rx, y+ry), fill=colour, outline=stroke, width=self.size(width))

    def poly(self, points, colour, stroke=None, width=1):
        path = [self.point(*point) for point in points]
        self.draw.polygon(path, fill=colour)
        if stroke:
            self.draw.line([*path, path[0]], fill=stroke, width=self.size(width), joint="curve")

    def gradient(self, start, end, lo=0, hi=800):
        strip = Image.new("RGB", (1, self.im.height))
        a, b = bytes.fromhex(start[1:]), bytes.fromhex(end[1:])
        rows = []
        for row in range(self.im.height):
            t = max(0, min(1, (row/self.scale-lo)/(hi-lo)))
            rows.append(tuple(round(x+(y-x)*t) for x, y in zip(a, b)))
        strip.putdata(rows)
        self.im.paste(strip.resize(self.im.size))

    def text(self, x, y, text, size=16, fill=PALE, anchor="mm", limit=None):
        face = _font(max(4, self.size(size)))
        if limit:
            cropped = False
            while text and face.getlength(text + ("…" if cropped else "")) > limit*self.scale:
                text, cropped = text[:-1], True
            if cropped:
                text += "…"
        self.draw.text(self.point(x, y), text, font=face, anchor=anchor, fill=fill)

    def finish(self):
        if self.aa == 1:
            return self.im
        return self.im.resize((self.width, self.height), Image.Resampling.LANCZOS)


def _cloud(c, x, y, width):
    for dx, dy, r in ((.2, -.02, .13), (.34, -.08, .16), (.5, -.11, .22), (.69, -.07, .14), (.78, -.045, .115)):
        c.dot(x+dx*width, y+dy*width, r*width, r*width*.54, "#FFF6DB")
    c.dot(x+.51*width, y+.01*width, .53*width, .04*width, "#FFF6DB")
    c.line([(x+.04*width, y+width*.057), (x+.84*width, y+.057*width)], "#EBEEDD", 4)


def _rail_ground(g):
    ground = (g["rail"] or {}).get("floorPx")
    return min(860, max(25, g["floorPx"] if ground is None else ground))


def _roof(c, g):
    rng = random.Random(6719)
    c.gradient("#8FC6D8", "#FFEBBD", 0, 492)
    c.dot(897, 177, 95, 95, "#EFD6A0")
    c.dot(897, 177, 89, 89, "#FDE6AE")
    c.dot(897, 177, 81, 81, "#FFEFBA")
    for cloud in ((65, 175, 220), (248, 194, 131), (910, 228, 286), (522, 97, 115)):
        _cloud(c, *cloud)
    for x, y, scale in ((382, 114, 1), (403, 107, .64), (825, 269, .86), (851, 262, .53)):
        c.line([(x-16*scale, y-5*scale), (x-5*scale, y-4*scale), (x, y),
                (x+5*scale, y-6*scale), (x+14*scale, y-9*scale)], "#537A81", 2.2)
    # The city horizon stays fixed while the user moves the guard rail.
    for layer, (paint, base, dy) in enumerate((("#B8D3CA", 432, 42), ("#99BEBB", 485, 56))):
        horizon = [(x, base+math.sin(x/81+layer)*dy*.5+math.cos(x/59)*dy*.16)
                   for x in range(math.floor(c.left)-30, math.ceil(c.right)+32, 18)]
        c.poly([(c.left, 800), *horizon, (c.right, 800)], paint)
    for layer, (baseline, tone) in enumerate(((490, "#AEC6BD"), (564, "#7FA7A4"))):
        x = c.left-30
        while x < c.right+60:
            w, y = rng.randint(31, 91), baseline-rng.randint(39, 130)
            tone1 = _shade(tone, rng.uniform(-.04, .1))
            c.rect(x, y, x+w, 770, tone1)
            c.rect(x, y, x+w*.19, 747, _shade(tone1, -.12))
            c.rect(x-2, y-4, x+w+2, y+2, _shade(tone1, .17))
            if rng.random() > .59:
                c.rect(x+w*.36, y-17, x+w*.76, y-5, tone1)
                c.line([(x+w*.48, y-14), (x+w*.48, y-31)], tone1)
            for row in range(4):
                for col in range(round(w/15)):
                    if rng.random() > .32:
                        wx, wy = x+w*.19+5+col*11, y+9+row*14
                        c.rect(wx, wy, wx+5, wy+6, _shade(tone1, .26 if rng.random() > .3 else -.09))
            x += w+rng.randint(1, 8)
    ground = _rail_ground(g)
    c.rect(c.left, ground, c.right, 801, "#DDD6BE")
    for x in range(math.floor(c.left)-100, math.ceil(c.right)+250, 134):
        c.line([(x, ground), (x+(x-545)*.23, 802)], "#B5C1B4", 1.7)
    for t in (.14, .42, .88):
        y = ground+(800-ground)*t
        c.line([(c.left, y), (c.right, y)], "#B8BFB1", 1.5)


def _railing(c, g):
    rail = g["rail"]
    if not rail or rail["topPx"] is None:
        return
    ground = _rail_ground(g)
    top, curb = rail["topPx"], rail["curbPx"]
    base = curb if curb is not None else ground
    if curb is not None and curb < ground:
        c.rect(c.left, curb, c.right, ground, "#A0BAB8")
        c.rect(c.left, curb-2, c.right, curb+7, "#DBDFCC")
        c.rect(c.left, curb+8, c.right, curb+16, "#7F9F9F")
        for x in range(math.floor(c.left)+12, math.ceil(c.right), 207):
            c.line([(x, curb+7), (x, ground)], "#789796", 1.6)
        c.line([(c.left, ground), (c.right, ground)], "#628283", 2)
    if top < base:
        for idx in range(math.floor((c.left-36)/53), math.ceil((c.right-36)/53)+1):
            x = 36+idx*53
            w = 11 if idx % 4 == 0 else 4.6
            c.rect(x-w/2, top, x+w/2, base, "#426776")
            c.rect(x-w/2, top, x-w/2+1.5, base, "#75999B")
            if idx % 4 == 0:
                c.rect(x-11, base-6, x+11, base+1, RAIL)
        for y in (top+20, base-14):
            if top+4 < y < base:
                c.line([(c.left, y), (c.right, y)], "#577C85", 4)
    # The upper physical edge starts at exactly the projected height. Use one ink only here.
    c.rect(c.left, top, c.right, top+11, RAIL)
    c.line([(c.left, top+8), (c.right, top+8)], "#719599", 1.6)


def _plant(c, x, y):
    c.dot(x+16, y, 51, 9, "#AF9373")
    c.poly([(x-30, y-65), (x+30, y-65), (x+21, y-2), (x-22, y-2)], "#A85C40", "#6E473C", 2)
    c.rect(x-35, y-68, x+35, y-54, "#C67B4D", "#865445", 2, 3)
    for i, (dx, dy) in enumerate(((-43, -145), (9, -158), (57, -137), (-58, -106),
                                  (33, -111), (-15, -126), (-79, -91), (72, -88))):
        c.line(_bezier((x, y-69), (x+dx*.29, y+dy+8), (x+dx, y+dy)), "#476657", 3)
        sign = 1 if dx > 0 else -1
        a, b = (x+dx*.55, y+dy+14), (x+dx+sign*13, y+dy-24)
        arc = _bezier(a, (a[0]+39*sign, a[1]+7), b) + _bezier(b, (a[0]-10*sign, a[1]-40), a)
        c.poly(arc, ("#557E61", "#62896A", "#75985D", "#3F7168")[i%4], "#406759", 1.4)
        c.line((a, b), "#9EAF70", 1.3)


def _shelf(c, x1, x2, baseline, rng, exclusions=()):
    shades = ("#986451", "#577C79", "#3E626B", "#C28D53", "#B95D47", "#82625F",
              "#BFAF82", "#738458", "#B87D5E", "#CC9F6D", "#688A88")
    x = x1 + 6
    while x < x2-13:
        w = rng.randint(9, 18)
        h = rng.randint(42, 72)
        y = baseline-h
        if not any(x < xmax and x+w > xmin for xmin, xmax in exclusions[:1]):
            shade = rng.choice(shades)
            band = rng.random() > .26
            label = w > 13 and rng.random() > .56
            # Reserve space without changing the random book sequence on unrelated shelves.
            if not any(x < xmax and x+w > xmin for xmin, xmax in exclusions[1:]):
                c.rect(x, y, x+w, baseline, shade, "#664D40", 1, 1)
                c.rect(x+1.5, y+2, x+3, baseline-2, _shade(shade, .19))
                if band:
                    c.rect(x+1.5, y+6, x+w-1.5, y+9, "#DFC69D")
                    c.rect(x+2, baseline-9, x+w-2, baseline-8, "#E8C587")
                if label:
                    c.rect(x+3, y+14, x+w-3, y+26, "#E9CEA1")
        x += w+rng.randint(1, 3)
    c.rect(x1, baseline, x2, baseline+11, "#A36C45", "#5B4238", 1.5)
    c.line([(x1, baseline+2), (x2, baseline+2)], "#E4AC6F", 2)


def _library(c, g):
    rng = random.Random(9636)
    c.gradient("#E7CDA4", "#F8E7C1", 0, 560)
    ground = min(690, max(490, g["floorPx"]-98))
    side = (g.get("window") or {}).get("screen")
    mirror = side == "right"
    win_x = 1026 if mirror else 174
    if side == "centre":
        win_x = 600
    if side and side != "behind":
        c.rect(win_x-142, 46, win_x+142, ground-76, "#DBAE72", "#996A41", 3, 3)
        c.rect(win_x-127, 61, win_x+127, ground-95, "#B9DADD")
        c.dot(win_x+49, 151, 60, 60, "#FFF1C1")
        _cloud(c, win_x-106, 205, 144)
        for j in range(3):
            y = ground-142-52*j
            for k in range(8):
                x = win_x-95+k*27
                c.dot(x, y-rng.randint(1, 59), rng.randint(21, 31), 46,
                      ("#8EA888", "#A1BFA0", "#BDD4B1")[j])
        for dx in (-129, 0, 129):
            c.rect(win_x+dx-6, 56, win_x+dx+6, ground-86, "#EED6A2", "#AB7547", 1.5)
        for y in (62, 253, ground-97):
            c.rect(win_x-136, y-5, win_x+136, y+5, "#FBE0AF", "#A8744A", 1.6)
        c.rect(win_x-151, ground-88, win_x+151, ground-72, "#FCE6BB", "#B38459", 2)
    # Built-in shelving runs perpendicular to the window. The same gap is kept after a copy is removed.
    x1, x2 = (c.left-10, 837) if mirror else (363, c.right+10)
    shelves = [(x1, x2)] if side != "centre" else [(c.left, 423), (777, c.right)]
    if not side or side == "behind":
        shelves = [(c.left-5, c.right+5)]
    shelf_height = g.get("shelfCm")
    y_target = 135
    if shelf_height is not None:
        cam = g["camera"]
        factor = 800/260 if g["mode"] == "ortho" else cam["focalPx"]/cam["distance"]
        y_target = 400 - (g["floorCm"]+shelf_height-cam["height"])*factor
    if on_shelf := next((p for p in g["props"] if p.get("location") == "shelf" and p.get("centrePx")), None):
        y_target = on_shelf["centrePx"][1]+.8*on_shelf["radiusPx"]
    # The shelf with the requested spine remains at the projection even at non-default camera settings.
    first = y_target - math.floor((y_target-47)/91)*91
    vacancies = [(578, 660)]
    for prop in g["props"]:
        if prop.get("centrePx") and prop.get("location") == "shelf":
            vacancies.append((prop["centrePx"][0]-20, prop["centrePx"][0]+20))
    for x1, x2 in shelves:
        if x2 <= x1:
            continue
        c.rect(x1, 0, x2, ground+7, "#634D3B", "#654337", 3)
        y = first
        while y < ground-10:
            _shelf(c, x1, x2, y, rng, vacancies if abs(y-y_target) < 1 else ())
            y += 91
        for x in (x1, x1+308, x1+616, x2):
            if x1 <= x <= x2:
                c.rect(x-9, 0, x+9, ground, "#91613F", "#543E37", 2)
                c.line([(x-6, 0), (x-6, ground)], "#D9A166", 3)
        c.rect(x1-11, ground-30, x2+9, ground+1, "#956743", "#69462F", 2)
    c.rect(c.left, ground, c.right, 802, "#C7976A")
    for y in (ground+19, ground+53, ground+99, ground+172):
        c.line([(c.left, y), (c.right, y)], "#AB7D55", 1.4)
    for x in range(math.floor(c.left)-150, math.ceil(c.right)+150, 97):
        c.line([(x, ground), (x+(x-540)*.4, 800)], "#A57350", 1.2)
    if side and side != "behind":
        direction = -1 if mirror else 1
        for offset in (0, 138):
            x = win_x+(offset-109)*direction
            c.poly([(x, ground+8), (x+direction*123, ground+8),
                    (x+direction*434, 802), (x+direction*245, 802)], "#EFC88F")
        _plant(c, win_x-48*direction, ground+72)


def _generic(c, g):
    c.gradient("#DCEAE7", "#FFF2D3")
    y = g["floorPx"]
    c.rect(c.left, y, c.right, 805, "#D6C5A8")
    for x in range(math.floor(c.left), math.ceil(c.right)+100, 112):
        c.line([(x, y), (x+(x-600)*.35, 800)], "#BEB59F", 1)
    c.line([(c.left, y), (c.right, y)], "#92A598", 3)


def _band(c, p, q, a, b, fill, edge=INK, width=2.1):
    """A tapered stroke with rounded ends."""
    x, y = p
    u, v = q
    span = max(.001, math.hypot(v-y, u-x))
    dx, dy = -(v-y)/span, (u-x)/span
    for extra, colour in ((width, edge), (0, fill)):
        if not colour:
            continue
        aa, bb = a+extra, b+extra
        c.poly([(x+dx*aa, y+dy*aa), (u+dx*bb, v+dy*bb),
                (u-dx*bb, v-dy*bb), (x-dx*aa, y-dy*aa)], colour)
        c.dot(x, y, aa, aa, colour)
        c.dot(u, v, bb, bb, colour)


def _face(c, person, direction, hair, long):
    tx, ty = person["joints"]["face"]
    r = person["radiusPx"]

    def pt(x, y):
        return tx + x*r*direction, ty+y*r

    def curve(*points):
        return _bezier(*(pt(*point) for point in points))

    # One small visible ear and a turned profile; looking up only while reaching.
    eye_y = -.12 if person["pose"] == "reach" else .16 if person["pose"] == "lean" else .035
    c.dot(*pt(-.52, .2), r*.19, r*.23, SKIN, INK, 1.7)
    c.dot(*pt(-.5, .22), r*.065, r*.09, SHADOW)
    chin = (curve((-.45, -.4), (.18, -.88), (.86, -.66), (.83, eye_y-.06)) +
            curve((.83, eye_y-.06), (.88, eye_y+.11), (.94, eye_y+.12), (.8, eye_y+.18)) +
            curve((.8, eye_y+.18), (.73, .77), (.44, .92), (.28, .91)) +
            curve((.28, .91), (-.15, .86), (-.44, .62), (-.53, .32)))
    c.poly(chin, SKIN, INK, 2)
    c.line(curve((-.18, .64), (.04, .83), (.28, .85)), SHADOW, 2.2)
    for x, w in ((.05, .075), (.63, .052)):
        c.line(curve((x-.13, eye_y-.11), (x-.02, eye_y-.16), (x+.1, eye_y-.095)), INK, 1.8)
        c.dot(*pt(x, eye_y), r*w, r*.117, INK)
        c.dot(*pt(x+.016, eye_y-.054), r*.021, r*.027, PALE)
        c.line(curve((x-.1, eye_y-.25), (x, eye_y-.3), (x+.1, eye_y-.27)), hair, 1.6)
    c.dot(*pt(-.11, eye_y+.24), r*.145, r*.064, "#F09985")
    c.line(curve((.31, eye_y+.45), (.46, eye_y+.48), (.55, eye_y+.402)), "#AA5B58", 1.8)
    # Crown hair is bounded by the computed summit. Hair clips stay on their character.
    fringe = (curve((-.68, .45), (-.99, -.22), (-.77, -.92), (-.01, -.98)) +
              curve((-.01, -.98), (.6, -.98), (.94, -.57), (.9, -.1)) +
              [pt(.67, -.36), pt(.63, -.15), pt(.39, -.34), pt(.46, -.15)] +
              curve((.46, -.15), (.05, -.28), (.0, -.49), (-.23, -.49)) +
              curve((-.23, -.49), (-.27, -.22), (-.46, -.23), (-.41, .44)) +
              [pt(-.57, .21)])
    c.poly(fringe, hair, INK, 2)
    c.line(curve((-.68, -.31), (-.52, -.73), (-.15, -.86), (.35, -.71)), _shade(hair, .26), 2.3)
    c.line(curve((.16, -.73), (.55, -.57), (.57, -.37)), _shade(hair, .22), 1.4)
    c.line(curve((-.27, -.58), (-.35, -.16), (-.5, -.12)), _shade(hair, .23), 1.4)
    if long:
        for offset in (-.12, -.01):
            c.line([pt(-.81, -.14+offset), pt(-.56, -.28+offset)], "#F7C567", 3.3)


def _figure(c, person, reverse):
    j = person["joints"]
    h = person["heightCm"]*person["scale"]
    r = person["radiusPx"]
    if h < 7 or h > 3700:
        return
    sign = person["facing"]*(-1 if reverse else 1)
    appearance = person.get("appearance") or ""
    long = "长发" in appearance
    hair = "#774135" if long else "#293E55" if "短发" in appearance else "#54463E"
    jacket = _colour(person["outfit"], "#828F72")
    trousers = "#365269" if long else "#475268"
    active, far = ("R", "L") if person["facing"] == 1 else ("L", "R")
    u = h/480
    line = min(4.5, max(1.2, 2.3*u))
    cx, cy = j["face"]
    bottom = cy+r*(2.28 if long else 1.01)
    if long:
        arcs = (_bezier((cx-r*.88*sign, cy), (cx-r*.93*sign, cy+r),
                        (cx-r*1.12*sign, bottom-r*.31), (cx-r*1.85*sign, bottom-r*.22)) +
                _bezier((cx-r*1.85*sign, bottom-r*.22), (cx-r*.85*sign, bottom+r*.22),
                        (cx+r*.32*sign, bottom), (cx+r*.56*sign, cy+r*.52)))
        c.poly(arcs, hair, INK, line)
        c.line(_bezier((cx-r*.76*sign, cy+.45*r), (cx-r*.84*sign, bottom-.16*r),
                       (cx-r*1.45*sign, bottom-.15*r)), _shade(hair, .25), 2.1)
    c.dot(cx-.11*r*sign, cy+.05*r, .85*r, 1.03*r, hair, INK, line)
    # Legs and shoes end at the exact sole. Tiptoe lifts only the heel and ankle chain.
    for side in (far, active):
        leg = _shade(trousers, -.15) if side == far else trousers
        _band(c, j["hip"+side], j["knee"+side], .044*h, .028*h, leg, width=line)
        _band(c, j["knee"+side], j["ankle"+side], .028*h, .022*h, leg, width=line)
        kx, ky = j["knee"+side]
        ax, ay = j["ankle"+side]
        c.line([(kx+6*sign*u, ky+3*u), (ax+5*sign*u, ay-4*u)], _shade(leg, .2), 1.8*u)
        c.line([(kx-6*u, ky-3*u), (kx+4*u, ky+2*u)], _shade(leg, -.32), 1.5*u)
        tx, ty = j["toe"+side]
        hx, hy = j["heel"+side]
        c.poly([(hx-3*sign*u, hy-4*u), (hx-4*sign*u, hy-13*u), (ax+8*sign*u, ay-2*u),
                (tx+6*sign*u, ty-11*u), (tx+10*sign*u, ty-7*u), (tx+9*sign*u, ty-2*u),
                (tx-5*sign*u, ty-2*u)], "#F2DDC0", INK, line)
        c.line([(hx-3*sign*u, hy-2*u), (tx-5*sign*u, ty-u), (tx+10*sign*u, ty-u)], INK, 2*u)
        for i in range(2):
            c.line([(tx-(9+i*5)*sign*u, ty-11*u), (tx-(7+i*5)*sign*u, ty-7*u)], "#AF7857", 1.3*u)
    hips = sorted([j["hipL"], j["hipR"]])
    middle_x, middle_y = j["hip"]
    if long:
        # Pleats in the skirt share the same hip anchor as the articulated legs.
        bottom_y = (middle_y+j["kneeL"][1])*.5
        points = [(middle_x-33*u, middle_y-22*u), (middle_x+33*u, middle_y-22*u),
                  (middle_x+59*u, bottom_y), (middle_x+23*u, bottom_y+5*u),
                  (middle_x-11*u, bottom_y+7*u), (middle_x-55*u, bottom_y+2*u)]
        c.poly(points, "#40596A", INK, line)
        for i in (-2, -1, 0, 1, 2):
            c.line([(middle_x+12*u*i, middle_y-2*u), (middle_x+19*u*i, bottom_y)], "#688294", 1.5*u)
    else:
        c.poly([(hips[0][0]-17*u, hips[0][1]-6*u), (hips[1][0]+17*u, hips[1][1]-6*u),
                (hips[1][0]+13*u, hips[1][1]+34*u), (middle_x, middle_y+20*u),
                (hips[0][0]-13*u, hips[0][1]+34*u)], trousers)
    _band(c, j["neck"], j["shoulder"], 10.5*u, 12*u, SHADOW, width=line)

    def arm(side, back):
        colour = _shade(jacket, -.15) if back else jacket
        shoulder, elbow, hand = (j[k+side] for k in ("shoulder", "elbow", "hand"))
        dx, dy = hand[0]-elbow[0], hand[1]-elbow[1]
        span = max(1, math.hypot(dx, dy))
        dx, dy = dx/span, dy/span
        wrist = (hand[0]-dx*24*u, hand[1]-dy*24*u)
        cuff = (hand[0]-dx*30*u, hand[1]-dy*30*u)
        _band(c, shoulder, elbow, 13*u, 11*u, colour, width=line)
        _band(c, elbow, wrist, 12*u, 9*u, colour, width=line)
        _band(c, wrist, (hand[0]-dx*4*u, hand[1]-dy*4*u), 5.7*u, 5.2*u, SKIN, width=line*.77)
        _band(c, cuff, wrist, 9*u, 8.1*u, _shade(colour, .33), width=line*.82)
        c.line([(elbow[0]+4*u, elbow[1]-6*u), (elbow[0]-4*u, elbow[1]+3*u)],
               _shade(colour, -.32), 1.8*u)
        c.line([(hand[0]-dx*7*u, hand[1]-dy*7*u), (hand[0]+sign*u*5, hand[1]-dy*4*u)],
               SHADOW, 2.2*u)

    if person["pose"] not in ("hold", "offer"):
        arm(far, True)
    left, right = sorted([j["shoulderL"], j["shoulderR"]])
    sx, sy = j["shoulder"]
    wx, wy = j["waist"]
    body = [(left[0]-9*u, left[1]+4*u), (left[0]+1*u, left[1]-12*u), (sx, sy-17*u),
            (right[0]-2*u, right[1]-12*u), (right[0]+9*u, right[1]+4*u),
            (wx+36*u, wy), (middle_x+43*u, middle_y+4*u), (middle_x+8*u, middle_y+9*u),
            (middle_x-38*u, middle_y+5*u), (wx-33*u, wy)]
    c.poly(body, jacket, INK, line)
    c.poly([(sx-16*u, sy-14*u), (sx+13*u, sy-14*u), (wx+3*u, wy-26*u)], "#FFF0CF", INK, line*.72)
    c.line([(wx+3*u, wy-25*u), (middle_x+4*u, middle_y+6*u)], _shade(jacket, -.48), line*.8)
    for b in range(3):
        c.dot(wx+4*u+(middle_x-wx)*b/3, wy-12*u+b*18*u, 2.8*u, 2.8*u, "#FFE3A0", INK, 1)
    c.line([(wx-27*u, wy+10*u), (wx-9*u, wy+15*u)], _shade(jacket, -.43), line)
    c.line([(wx+12*u, wy+13*u), (wx+28*u, wy+7*u)], _shade(jacket, -.43), line)
    c.line([(left[0]+3*u, left[1]-5*u), (wx-26*u, wy-4*u)], _shade(jacket, .23), line)
    _face(c, person, sign, hair, long)
    if person["pose"] in ("hold", "offer"):
        arm(far, True)
    arm(active, False)


def _bird(c, x, y, size, colour):
    a = [(x-size, y-size*.35), (x-size*.35, y-size*.24), (x, y+size*.21),
         (x+size*.6, y-size*.4), (x+size, y-size*.46)]
    b = [(x+size*.65, y-size*.15), (x, y+size*.57), (x-size*.39, y-size*.02)]
    c.poly(a+b, colour)


def _book(c, prop):
    if not prop.get("centrePx"):
        return
    colour = _colour(prop.get("cover"), "#3F8382")
    light = _shade(colour, .43)
    x, y = prop["centrePx"]
    u = prop["radiusPx"]/30
    if prop.get("location") == "shelf" and not prop["held"]:
        c.rect(x-11*u, y-24*u, x+11*u, y+24*u, colour, INK, 1.9*u, 2.2*u)
        for offset in (-19, -15, 17):
            c.line([(x-9*u, y+offset*u), (x+9*u, y+offset*u)], GOLD, 2*u)
        _bird(c, x, y-2*u, 7*u, PALE)
    else:
        c.poly([(x-32*u, y-20*u), (x+29*u, y-23*u), (x+33*u, y+17*u),
                (x-28*u, y+22*u)], colour, INK, 2*u)
        c.line([(x-28*u, y+17*u), (x+31*u, y+13*u)], PALE, 4*u)
        c.line([(x-24*u, y-19*u), (x-21*u, y+14*u)], light, 2*u)
        _bird(c, x+4*u, y-4*u, 13*u, "#F9D48A")
        if prop["held"]:
            c.dot(x, y+20*u, 6*u, 3.8*u, SKIN, INK, 1.5*u)
        if prop.get("crease"):
            c.poly([(x-32*u, y-20*u), (x-18*u, y-21*u), (x-31*u, y-8*u)], light, INK, 1.2*u)


def _object(c, prop):
    """Compact non-text markers for loose objects. A marker is not a claim about the real object."""
    if not prop.get("centrePx") or prop["kind"] not in ("book", "prop", "bookmark"):
        return
    if prop["kind"] == "book":
        _book(c, prop)
        return
    x, y = prop["centrePx"]
    u = prop["radiusPx"]/30
    fill = _colour(prop.get("cover"), "#458391")
    light, shadow = _shade(fill, .36), _shade(fill, -.29)
    if prop["kind"] == "bookmark":
        c.rect(x-8*u, y-26*u, x+8*u, y+24*u, fill, INK, 1.6*u, 1.2*u)
        c.line([(x-5*u, y+17*u), (x+5*u, y+17*u)], GOLD, 1.6*u)
        if prop.get("hole"):
            c.dot(x, y-18*u, 2*u, 2*u, PALE, INK, .8*u)
        if prop.get("crease"):
            c.poly([(x-8*u,y-26*u), (x+2*u,y-26*u), (x-8*u,y-15*u)], light, INK, u)
        _bird(c, x, y+2*u, 5*u, PALE)
    else:
        w = 14 if prop.get("location") == "shelf" else 21
        bottom = 21.5 if prop["held"] else 24
        c.poly([(x-w*u,y-21*u), (x-(w-5)*u,y-25*u), (x+(w+4)*u,y-25*u),
                (x+w*u,y-21*u)], light, INK, 1.4*u)
        c.poly([(x+w*u,y-21*u), (x+(w+4)*u,y-25*u), (x+(w+4)*u,y+(bottom-5)*u),
                (x+w*u,y+bottom*u)], shadow, INK, 1.4*u)
        c.rect(x-w*u, y-21*u, x+w*u, y+bottom*u, fill, INK, 1.8*u, 1.4*u)
        c.line([(x-(w-3)*u, y-18*u), (x-(w-3)*u, y+(bottom-3)*u)], light, 1.5*u)
        c.rect(x-(w-6)*u, y-16*u, x+(w-5)*u, y-10*u, "#F5DFC0", shadow, .9*u, 1.1*u)
        c.line([(x-(w-5)*u,y+(bottom-5)*u), (x+(w-3)*u,y+(bottom-5)*u)], shadow, 1.2*u)
    if prop["held"]:
        c.dot(x, y+21*u, 5*u, 3.5*u, SKIN, INK, 1.5*u)


def _bookmark(c, prop):
    rng = random.Random(1364)
    c.gradient("#A27050", "#CD9660")
    for i in range(48):
        y = rng.randint(0, 800)
        c.line(_bezier((c.left, y), (430, y+4), (730, y-2), (c.right, y)), "#A97751", 1.4)
    c.rect(128, 113, 1096, 722, "#805537", radius=23)
    c.rect(113, 89, 1082, 700, "#39636A", "#2B4753", 4, 19)
    for side in (-1, 1):
        x0, x1 = 600, 600+side*447
        c.poly([(x0, 124), (x1, 103), (x1, 666), (x0, 683)], "#DFCDA5", INK, 2)
        for k in range(4):
            c.line([(x0, 679-k*4), (x1, 662-k*4)], "#A4916C", 1)
        border = (_bezier((x0, 126), (x0+side*115, 74), (x1-side*103, 103), (x1, 89)) +
                  _bezier((x1, 645), (x1-side*95, 663), (x0+side*126, 613), (x0, 666)))
        c.poly(border, "#FFF1CF" if side < 0 else "#FFF7DE", "#AD8E64", 2)
        for k in range(17):
            y = 194+k*23
            width = rng.randint(163, 324) if k in (3, 10, 16) else rng.randint(306, 333)
            c.line(_bezier((x0+side*51, y+9), (x0+side*136, y-11),
                           (x0+side*(width+49), y+2)), "#DDCBA5", 3.5)
    c.line([(600, 128), (600, 663)], "#AE936E", 3)
    c.line([(600, 128), (594, 657)], "#ECD6AC", 6)
    x0, y0 = 592, 142
    def pt(x, y):
        return x0+x*.952-y*.305, y0+x*.305+y*.952
    colour = _colour(prop.get("cover"))
    corners = [(0, 0), (144, 0), (144, 443), (0, 443)]
    c.poly([(x+11, y+10) for x, y in map(lambda v: pt(*v), corners)], "#C4B28E")
    c.poly([pt(*v) for v in corners], colour, INK, 3)
    c.poly([pt(*v) for v in ((8, 9), (135, 9), (135, 432), (8, 432))], colour, "#F0CB7E", 1.8)
    c.dot(*pt(72, 217), 50, 50, _shade(colour, -.17), GOLD, 2)
    _bird(c, *pt(72, 217), 42, "#FBE6AE")
    for y in (123, 304, 353):
        c.line([pt(34, y), pt(109, y)], "#DEB570", 2)
        c.poly([pt(x, y+k) for x, k in ((67, 0), (72, -6), (77, 0), (72, 6))], "#EAC982")
    if prop.get("hole"):
        a = pt(72, 40)
        c.dot(*a, 12, 12, GOLD, "#93693F", 2)
        c.dot(*a, 7, 7, "#FCF1D0", INK, 1)
        rope = _bezier(a, (611, 48), (724, 166), (797, 56), steps=48)
        c.line(rope, "#963F32", 8)
        c.line(rope, "#DB7355", 4)
        for k in range(8):
            c.line([(796, 56), (820+k*4, 35+k*2)], "#B7523E", 2)
    if prop.get("crease"):
        c.poly([pt(*v) for v in ((0, 0), (59, 0), (0, 68))], "#E7D5B1", INK, 2)
        c.poly([pt(*v) for v in ((0, 68), (59, 0), (66, 61))], "#9BC4BF", INK, 2.5)
        c.line([pt(0, 71), pt(61, 3)], "#FFF1B9", 3)


def _tag(c, x, y, text, *, width=214, fill=INK, size=16):
    c.rect(x-width/2, y-14, x+width/2, y+14, fill, radius=5)
    c.text(x, y-1, text, size, PALE, limit=width-13)


def _fmt(value):
    return f"{value:.1f}".removesuffix(".0")


def _annotate(c, info):
    g = info["geometry"]
    variant = info["variant"]
    both = g["people"]
    rail = g["rail"]
    left, right = c.left, c.right
    available = right-left
    if available < 500:
        _tag(c, 600, 30, "合成示意 · " + variant, width=max(50, available-20))
        return
    title = "本机合成   /   " + variant + "   /   " + ("正投影" if g["mode"] == "ortho" else "透视投影")
    if variant in ("A", "B"):
        title += "   /   临时假设"
    _tag(c, left+174, 34, title, width=310, fill=INK, size=17)
    cam = g["camera"]
    spec = (f"机位 {_fmt(cam['height'])} cm   ·   " +
            ("垂直视野 260 cm" if g["mode"] == "ortho" else f"垂直视场角 {_fmt(cam['fov'])}°"))
    if available >= 722:
        _tag(c, right-170, 34, spec, width=302, size=16)
    if g["place"] == "roof" and g["mode"] == "ortho":
        x = left+56
        y0 = g["floorPx"]
        c.line([(x, y0), (x, y0-202*800/260)], TEAL, 1.8)
        for step in range(0, 201, 10):
            y = y0 - step*800/260
            c.line([(x-6, y), (x+(12 if step%20 == 0 else 5), y)], TEAL, 2)
            if step%20 == 0:
                c.text(x-12, y, str(step), 15, INK, "rm")
    if rail and rail["topPx"] is not None:
        for y, label, value in ((rail["topPx"], "护栏顶", rail["topCm"]),
                                (rail["curbPx"], "挡台", rail["curbCm"])):
            if y is not None and 65 < y < 728:
                c.line([(right-225, y), (right-30, y)], CORAL, 2)
                c.dot(right-225, y, 4, 4, CORAL, PALE, 1)
                _tag(c, right-117, y-15, label + "  " + _fmt(value) + " cm", width=169, fill=CORAL)
    for p in both:
        j = p["joints"]
        for side in ("L", "R"):
            for chain in (("hip", "knee", "ankle"), ("shoulder", "elbow", "hand")):
                points = [j[name+side] for name in chain]
                c.line(points, "#FFF2C7", 1.6)
                for x, y in points:
                    c.dot(x, y, 3.8, 3.8, GOLD, INK, 1.2)
        c.line([j["hip"], j["shoulder"]], "#FFE8AB", 1.7)
        for marker in ("foot", "head"):
            x, y = j[marker]
            c.line([(x-32, y), (x+32, y)], CORAL, 2.4)
            c.dot(x, y, 4.5, 4.5, CORAL, PALE, 1.5)
        x, y = p["headPx"]
        if y > 95 and p["pose"] != "reach":
            label = f"{p['name']}  {_fmt(p['heightCm'])} cm" if not p["illustrative"] else f"{p['name']}  示意"
            _tag(c, max(left+108, min(right-108, x)), y-25, label, width=185, fill=TEAL)
    if g["place"] == "roof" and both:
        bits = []
        if g["heightDifferenceCm"] is not None:
            bits.append(f"身高差 {_fmt(g['heightDifferenceCm'])} cm")
        for p in both:
            if p["railRatio"] is not None:
                bits.append(f"{p['name']}  头顶高出 {_fmt(p['aboveRailCm'])} cm   栏高占比 {p['railRatio']*100:.1f}%")
        caption = "     /     ".join(bits)
    elif any(p["kind"] == "bookmark" for p in g["props"]):
        bookmark = next(p for p in g["props"] if p["kind"] == "bookmark")
        day = info.get("asOfDay")
        prefix = f"依据第 {day} 天   /   " if day else ""
        caption = prefix + bookmark["name"] + "   /   " + (
            "左上角有折痕" if bookmark["crease"] else "无折痕" if bookmark["crease"] is False else "折痕未知")
    else:
        bits = []
        for p in both:
            if p["reach"]["attempted"]:
                gap = p["reach"]["gapCm"]
                bits.append(p["name"] + (f" 离目标还差 {_fmt(gap)} cm" if gap is not None and gap > 0 else
                                        " 尝试伸手，未据此认定成功"))
        for prop in g["props"]:
            if prop["kind"] in ("book", "prop", "bookmark"):
                holder = next((p["name"] for p in both if p["id"] == prop["holder"]), None)
                label = holder + "持有" if holder else "书架上" if prop["location"] == "shelf" else "持有状态待核"
                bits.append(prop["name"] + " · " + label)
        if g.get("window"):
            window = g["window"]
            wall = dict(west="西墙", east="东墙", north="北墙", south="南墙")[window["wall"]]
            side = dict(left="左", right="右", centre="中", behind="镜头外")[window["screen"]]
            bits.append(f"{wall}窗 · 画面{side}")
        caption = "      /      ".join(bits)
    if not caption:
        caption = "合成构图示意   /   无可核算的精确参照"
    _tag(c, 600, 762, caption, width=min(available-40, 984), fill=INK, size=17)


def _layer(c, g, ordered, props):
    for p in ordered:
        x, y = p["footPx"]
        radius = min(190, p["scale"]*24)
        c.dot(x, y+3, radius, radius*.103, "#A7A590" if g["place"] == "roof" else "#A77757")
        if p["supportCm"] > g["floorCm"]:
            c.rect(x-radius, y, x+radius, y+(p["supportCm"]-g["floorCm"])*p["scale"],
                   "#93AFA8", "#5E7B7A", 2)
            c.line([(x-radius, y), (x+radius, y)], PALE, 2)
    for prop in props:
        if not prop["held"] and prop["location"] != "ground":
            _object(c, prop)
    for person in ordered:
        _figure(c, person, g["camera"]["reverse"])
    for prop in props:
        if prop["held"] or prop["location"] == "ground":
            _object(c, prop)


def render(info, *, annotated=False, width=1200, height=800):
    """Return RGB at the requested size. An unannotated guide contains no text."""
    check(type(annotated) is bool, "是否标注应为布尔值。", "scene_annotation")
    c = _Stage(width, height)
    g = info["geometry"]
    bookmark = next((p for p in g["props"] if p.get("kind") == "bookmark"), None)
    if bookmark and not g["people"] and bookmark.get("location") == "page":
        _bookmark(c, bookmark)
        for prop in g["props"]:
            if prop is not bookmark:
                _object(c, prop)
    else:
        {"roof": _roof, "library": _library}.get(g["place"], _generic)(c, g)
        reverse = g["camera"]["reverse"]
        ordered = sorted(g["people"], key=lambda p: p["depthCm"], reverse=not reverse)
        props = g["props"]
        if g["place"] == "roof" and g["rail"] and g["rail"]["topPx"] is not None:
            # Draw the rail between the actors it separates. A held item's
            # plane follows the holder, other objects use the ground Z=0.
            sign = -1 if reverse else 1
            depth = g["rail"]["depthCm"]
            depths = {p["id"]: p["depthCm"] for p in ordered}
            split = sum(sign * (z-depth) > 0 for z in depths.values())
            rear, front = [], []
            for prop in props:
                z = depths.get(prop["holder"], 0)
                (rear if sign * (z-depth) > 0 else front).append(prop)
            _layer(c, g, ordered[:split], rear)
            _railing(c, g)
            props, ordered = front, ordered[split:]
        _layer(c, g, ordered, props)
    if annotated:
        _annotate(c, info)
    return c.finish()
