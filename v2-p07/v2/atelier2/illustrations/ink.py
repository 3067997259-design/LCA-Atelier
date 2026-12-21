"""Small drawing vocabulary for the three original, local postcard illustrations."""

from functools import lru_cache
from math import cos, sin, tau

from PIL import Image, ImageColor, ImageDraw

from ..common import CARD_WIDTH

WIDTH, HEIGHT = CARD_WIDTH, 608
SCALE = 2  # antialias thin lines and silhouettes by reducing once at the end


@lru_cache(maxsize=128)
def rgb(color):
    return ImageColor.getrgb(color) if isinstance(color, str) else color


def mix(a, b, weight):
    return tuple(round(x + (y - x) * weight) for x, y in zip(rgb(a), rgb(b)))


def tint(color, opacity):
    return (*rgb(color)[:3], opacity)


def _segments(start, commands):
    """An end point is a line. One or two control points describe a Bézier."""
    yield start
    x, y = start
    for cmd in commands:
        if len(cmd) == 2:
            yield cmd
        elif len(cmd) == 4:
            a, b, u, v = cmd
            for j in range(1, 13):
                t = j / 12
                s = 1 - t
                yield s*s*x + 2*s*t*a + t*t*u, s*s*y + 2*s*t*b + t*t*v
        else:
            a, b, c, d, u, v = cmd
            for j in range(1, 17):
                t = j / 16
                s = 1 - t
                yield (s**3*x + 3*s*s*t*a + 3*s*t*t*c + t**3*u,
                       s**3*y + 3*s*s*t*b + 3*s*t*t*d + t**3*v)
        x, y = cmd[-2:]


class Canvas:
    def __init__(self, width=WIDTH, height=HEIGHT, scale=SCALE, x=0, y=0):
        self.scale = scale
        self.x, self.y = x, y
        self.size = width, height
        self.image = Image.new("RGB", (width * scale, height * scale))
        self.pen = ImageDraw.Draw(self.image, "RGBA")

    def pt(self, x, y):
        return round(self.x + x * self.scale), round(self.y + y * self.scale)

    def box(self, color, x0, y0, x1, y1):
        self.pen.rectangle((self.pt(x0, y0), self.pt(x1, y1)), fill=color)

    def oval(self, color, x0, y0, x1, y1):
        self.pen.ellipse((self.pt(x0, y0), self.pt(x1, y1)), fill=color)

    def dot(self, color, x, y, r):
        self.oval(color, x-r, y-r, x+r, y+r)

    def line(self, color, width, *points):
        self.pen.line([self.pt(*p) for p in points], color, max(round(width * self.scale), 1), "curve")

    def poly(self, color, *points):
        self.pen.polygon([self.pt(*p) for p in points], fill=color)

    def shape(self, color, start, *commands):
        self.poly(color, *_segments(start, commands))

    def curve(self, color, width, start, *commands):
        self.line(color, width, *_segments(start, commands))

    def spark(self, color, x, y, r):
        self.poly(color, (x, y-r*1.5), (x+r*.22, y-r*.23),
                  (x+r, y), (x+r*.22, y+r*.23), (x, y+r*1.5),
                  (x-r*.22, y+r*.23), (x-r, y), (x-r*.22, y-r*.23))

    def wash(self, top, bottom, y0=0, y1=HEIGHT, x0=0, x1=WIDTH):
        a, b = self.pt(x0, y0)
        c, d = self.pt(x1, y1)
        gradient = Image.new("RGB", (1, 256))
        gradient.putdata([mix(top, bottom, i / 255) for i in range(256)])
        self.image.paste(gradient.resize((c-a, d-b)), (a, b))

    def glow(self, color, strength, x, y, r):
        """Radial wash with no hard edge at the boundary of the mask."""
        a, b = self.pt(x-r, y-r)
        c, d = self.pt(x+r, y+r)
        m = Image.radial_gradient("L").point(lambda i: strength * max(0, 1 - i / 180)**2)
        self.image.paste(color, (a, b, c, d), m.resize((c-a, d-b)))

    def sun(self, color, x, y, r, crescent=False):
        self.glow(color, 124, x, y, r * 3.6)
        if crescent:
            self.shape(color, (x, y-r), (x-r*1.7, y-r*.4, x-r*.9, y+r*1.6, x+r*.5, y+r*.72),
                       (x+r*1.1, y+r*.3, x+r, y-.55*r),
                       (x+r*.8, y+r*.9, x-r*1.1, y+r*.1, x, y-r))
        else:
            self.dot(color, x, y, r)

    def finish(self):
        return self.image.resize(self.size, Image.Resampling.LANCZOS)


def stars(canvas, rng, number, bottom, color="#fff8db"):
    """A few sharply printed stars amid a field of pinpricks."""
    for _ in range(number):
        x, y = rng.randrange(WIDTH), rng.randrange(bottom)
        r = rng.randrange(40, 158) / 100
        if r > 1.5:
            canvas.spark(tint(color, 196), x, y, r * 3.2)
        else:
            canvas.dot(tint(color, rng.randint(75, 230)), x, y, r)


def leaf(c, color, x, y, length, angle, half_width):
    """One tapered leaf with a bent centreline. Angles are in turns."""
    u, v = cos(angle * tau), sin(angle * tau)
    w, h = -v * half_width, u * half_width
    a, b = x + u * length, y + v * length
    m, n = (x + a) / 2, (y + b) / 2
    c.shape(color, (x, y), (m+w*2, n+h*2, a, b), (m-w, n-h, x, y))


def birds(c, color, x, y, s=1):
    for dx, dy, w in ((0, 0, 13), (34, -15, 8), (56, 5, 6)):
        a, b, r = x + dx*s, y + dy*s, w*s
        c.shape(color, (a-r, b-r*.6), (a-r*.25, b-r*.48, a, b),
                (a+r*.35, b-r*.9, a+r, b-r*.9), (a+r*.32, b-r*.5, a, b+r*.36),
                (a-r*.35, b-r*.37, a-r, b-r*.6))
