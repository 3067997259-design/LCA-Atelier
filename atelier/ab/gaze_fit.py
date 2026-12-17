"""Analysis of the observed lashes, visible iris and mouth on the portrait grid."""

import math
import numpy as np
import cv2
from PIL import ImageDraw

from .plates import rgb

# Relative coordinates, with the temporal side in the positive direction.
S = 240
X0 = 90
Y0 = 91
W = 198
H = 227
Y, X = np.mgrid[:H, :W].astype(np.float32)
U = (X - X0) / S
V = (Y - Y0) / S


def base_axes(stats, index):
    side = -1 if index == 0 else 1
    scale = stats["distance"] / S
    cx = stats["mid"][0] + side * 0.438 * stats["distance"]
    cy = stats["lids"][index]["y"]
    return cx, cy, side, scale


def extract(im, stats, index):
    cx, cy, side, scale = base_axes(stats, index)
    x = cx + scale * side * (X - X0)
    y = cy + scale * (Y - Y0)
    return cv2.remap(rgb(im), x, y, cv2.INTER_CUBIC).astype(np.float32)


def blur(im, d):
    return cv2.GaussianBlur(im.astype(np.float32), (0, 0), d)


def gray(arr):
    return cv2.cvtColor(arr.astype(np.float32), cv2.COLOR_RGB2GRAY)


def squash(v):
    return np.clip(v, 0.0, 1.0)


def feature(arr):
    r, g, b = arr.transpose(2, 0, 1)
    ink = squash((235 - gray(arr)) / 96.0)
    green = squash((16.0 - r + g) * 0.066) * squash((245 - g) / 38.0)
    return ink * 0.7 + green * 0.66


def samples(arr, x, y):
    z0, z1 = np.broadcast_arrays(x, y)
    # Coordinates are normally N x 16. OpenCV limits each axis to 32766.
    out = cv2.remap(
        arr, z0.astype(np.float32), z1.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
    )
    return out


def detect_iris(a):
    heat = blur(feature(a), 1.25)
    g = blur(gray(a), 0.86)
    # Each half must have visible contrast. A single hair or a seam does not qualify.
    u, r = np.meshgrid(np.arange(-26, 29, 1.5), np.arange(22.0, 39.1, 1.0))
    xs = X0 + u.reshape(-1, 1)
    width = r.reshape(-1, 1)
    ys = Y0 + np.arange(13.0, 57.0, 3.25)

    def both(x, y, aperture):
        terms = []
        for sign in (-1, 1):
            edge = x + sign * aperture
            inside = samples(heat, edge - 5.3 * sign, y)
            centre = samples(heat, edge, y)
            outside = samples(heat, edge + 5.5 * sign, y)
            slope = (samples(g, edge + 4.9 * sign, y) - samples(g, edge - 2.6 * sign, y)) / 91.0
            contrast = 0.66 * inside + 0.39 * centre - 1.22 * outside + 0.76 * slope
            terms.append(np.clip(contrast, -0.90, 1.52))
        return terms

    left_response, r = both(xs, ys, width)
    scores = (0.43 * (left_response + r) + 0.68 * np.minimum(left_response, r)).mean(axis=1)
    scores -= np.abs(xs[:, 0] - X0) * 0.008 + np.abs(width[:, 0] - 30) * 0.014
    i = scores.argmax()
    x0, r0 = float(xs[i, 0]), float(width[i, 0])
    # Fit the lateral arcs, allowing the centre height, vertical axis,
    # slant, and lateral radius to vary. No normalization by image colors.
    xx, yy, rx, ry, slant = np.meshgrid(
        np.arange(x0 - 4, x0 + 4.1, 2),
        np.arange(22.0, 58.0, 3),
        np.arange(r0 - 1.5, r0 + 5.1, 1.5),
        np.arange(30.0, 55.0, 3),
        [-0.18, -0.06, 0.06, 0.18],
    )
    x, y, sx, sy, sk = (v.reshape(-1, 1) for v in (xx, yy, rx, ry, slant))
    h = np.linspace(-0.70, 0.84, 17)
    xt = x + sy * h * sk
    yt = Y0 + y + sy * h
    aperture = sx * np.sqrt(1 - h * h)
    a1, a2 = both(xt, yt, aperture)
    valid = squash((yt - Y0 - 7.0) / 8.0)
    quality = (0.46 * (a1 + a2) + 0.49 * np.minimum(a1, a2)) * valid
    sides = quality.sum(axis=1) / (valid.sum(axis=1) + 0.5)
    base = Y0 + y + sy
    tip = Y0 + y - sy
    # Find where dark or green iris transitions to cheek, without chasing
    # the hatching much lower on the cheek.
    t = np.linspace(-0.66, 0.66, 13)
    yb = Y0 + y + sy * np.sqrt(1 - t * t)
    xb = x + sx * t + (yb - y - Y0) * sk
    edge = samples(heat, xb, yb - 2.8)
    to = samples(heat, xb, yb + 4.5)
    point = samples(heat, xb, yb)
    rim = (np.maximum(edge * 0.73, point) - to).mean(axis=1)
    merit = sides + 0.49 * rim
    merit -= 0.006 * np.abs((base[:, 0] - Y0) - 70) + 0.012 * np.abs(tip[:, 0] - Y0 + 2)
    merit -= 0.075 * (np.abs(sk[:, 0]) > 0.15)
    merit -= 0.015 * np.abs(sx[:, 0] - r0 - 1.5)
    merit -= 0.043 * np.abs(sy[:, 0] / sx[:, 0] - 1.27)
    j = merit.argmax()
    return dict(
        x=float(x[j, 0]),
        y=float(y[j, 0] + Y0),
        rx=float(sx[j, 0]),
        ry=float(sy[j, 0]),
        lean=float(sk[j, 0]),
        quality=float(merit[j]),
        sides=float(sides[j]),
        rim=float(rim[j]),
    )


def circle(iris):
    v = (Y - iris["y"]) / iris["ry"]
    u = (X - iris["x"] - iris["lean"] * (Y - iris["y"])) / iris["rx"]
    return u, v


def locate_pupil(a, iris):
    k = gray(a)
    u, v = circle(iris)
    # The pupil is often only a transparent oval, so compare opposite
    # flanks and emphasize the vertical sides as well as the centre.
    core = np.exp(-((u / 0.23) ** 2 + (v / 0.28) ** 2))
    score = (blur(k, 7.0) - blur(k, 2.5)) + 0.066 * (175 - blur(k, 3.4))
    score += core * 6.0
    support = (abs(u) < 0.36) & (abs(v) < 0.33)
    score[~support] = -1000
    peak = score.max()
    y, x = np.unravel_index(int(score.argmax()), score.shape)
    prob = support * np.exp(-0.008 * ((X - x) ** 2 + (Y - y) ** 2)) * np.maximum(score - peak * 0.50, 0.005)
    if peak > 6:
        xp, yp = float((X * prob).sum() / prob.sum()), float((Y * prob).sum() / prob.sum())
    else:
        xp, yp = iris["x"], iris["y"]
    return dict(x=xp, y=yp, peak=float(peak))


def initial_curve(stats, index):
    cx, cy, side, scale = base_axes(stats, index)
    x, y, d, c, linear, r = stats["lids"][index]["curve"]
    a = (cx + side * (X[0] - X0) * scale - x) / d
    return (y + d * (c + linear * a + r * a * a) - cy) / scale + Y0


def initial(im, stats):
    eyes = []
    for index in (0, 1):
        a = extract(im, stats, index)
        iris = detect_iris(a)
        pupil = locate_pupil(a, iris)
        eyelash = lids(a, stats, index, iris)
        eyes.append(dict(iris=iris, pupil=pupil, lash=eyelash))
    return eyes


def inspection(im, stats, fit):
    shown = im.convert("RGB")
    pen = ImageDraw.Draw(shown)
    for i, e in enumerate(fit):
        cx, cy, sgn, scale = base_axes(stats, i)

        def pair(x, y):
            return float(cx + (x - X0) * scale * sgn), float(cy + (y - Y0) * scale)

        def contour(x, y, col, width=2):
            pen.line([pair(xp, yp) for xp, yp in zip(x, y)], fill=col, width=width)

        iris = e["iris"]
        p = e["pupil"]
        t = np.linspace(0, math.tau, 80)
        v = iris["ry"] * np.sin(t)
        x = iris["x"] + iris["rx"] * np.cos(t) + iris["lean"] * v
        y = iris["y"] + v
        contour(x, y, "#16818a")
        a, b = pair(p["x"], p["y"])
        pen.ellipse((a - 3, b - 3, a + 3, b + 3), fill="#b41d37")
        if "lash" in e:
            z = e["lash"]
            xx = np.arange(z["medial"], z["temporal"] + 1)
            contour(xx, np.array(z["centre"])[xx], "#226054")
            contour(xx, np.array(z["bottom"])[xx], "#b51f36")
        else:
            contour(X[0, 26:-26], initial_curve(stats, i)[26:-26], "#b51f36")
    return shown


def line1(arr, sigma):
    return blur(np.asarray(arr, np.float32)[None, :], sigma)[0]


def soften(x):
    u = squash(x)
    return u * u * (3 - 2 * u)


def lids(a, stats, index, iris):
    origin = initial_curve(stats, index)
    ink = blur(gray(a), 1)
    r, g, b = a.transpose(2, 0, 1)
    darkness = squash((226.0 - ink) / 144.0)
    brown = squash((r - g + 2) * 0.044)
    k = darkness * (0.76 + 0.24 * brown)
    u, v = circle(iris)
    shadow = (u * u + v * v < 1.01) & (v > -0.69)
    k[shadow] *= 0.52
    k = blur(k, 1.56)
    # Stay near the fitted arch while following the dark centre of its ink.
    # A second lid fold must not pull the path too high over the iris.
    deviation = Y - origin
    p0 = Y0 + np.clip(origin - Y0, -18, 53)
    peak = Y0 + np.clip(iris["y"] - iris["ry"] - Y0, -13, 13)
    bias = p0 + 0.27 * np.clip(peak - Y0, -6, 8) * np.exp(-(((X - iris["x"]) / 33.0) ** 2))
    cost = k - 0.21 * ((Y - bias) / 13.0) ** 2
    cost[abs(deviation) > 21] = -1.0e4
    # Dynamic programming in a narrow window. Path slope has a smooth
    # baseline inherited from the coarse curve, including tilt.
    val = cost[:, 0]
    back = np.zeros((H, W), np.int32)
    ids = np.arange(H)
    for col in range(1, W):
        slopes = np.arange(-3, 4)[:, None]
        step = origin[col] - origin[col - 1]
        q = np.clip(ids - slopes, 0, H - 1)
        traces = val[q] - 0.054 * (slopes - step) ** 2
        parent = np.argmax(traces, axis=0)
        back[:, col] = q[parent, ids]
        val = cost[:, col] + traces[parent, ids]
    ys = np.zeros(W, np.int32)
    ys[-1] = val.argmax()
    for col in range(W - 1, 0, -1):
        ys[col - 1] = back[ys[col], col]
    centre = line1(ys, 2.4)
    response = line1(k[ys, np.arange(W)], 2.5)
    x = np.arange(W)
    ii = np.clip(np.rint(iris["x"]), 0, W - 1).astype(np.int32)

    def end(sign, low, high):
        xx = ii + sign * np.arange(low, high)
        dim = xx[response[xx] < 0.175]
        return int(dim[0]) if len(dim) else int(xx[-1])

    medial = end(-1, 31, 58)
    temporal = end(1, 44, 78)
    # Width of dark eyelash band, measured just inside the top boundary.
    rel = Y - centre
    central = abs(rel) < 8
    weight = squash((229 - ink) / 108) * central
    spread = line1(np.sqrt(0.3 + (weight * rel**2).sum(axis=0) / (0.2 + weight.sum(axis=0))), 4)
    thickness = np.clip(spread * 1.5, 3, 6)
    # An aperture estimate. The lower edge at either corner is constrained
    # by the upper lid, in the centre by the lower iris arc and visible dots.
    axis = iris["x"]
    v1 = iris["y"] + iris["ry"]
    v0 = centre[ii]
    rr = (x - axis) / np.where(x < axis, axis - medial, temporal - axis)
    falloff = np.maximum(0, 1.0 - rr**2)
    spline = v1 - (v1 - 0.45 * (centre[medial] + centre[temporal]) - 0.10 * v0) * (1.0 - falloff**0.47)
    line = centre + (spline - centre) * soften((1.0 - abs(rr)) / 0.28)
    line = np.maximum(centre, line)
    return dict(
        medial=medial,
        temporal=temporal,
        centre=centre.tolist(),
        bottom=line.tolist(),
        width=thickness.tolist(),
        response=response.tolist(),
    )
