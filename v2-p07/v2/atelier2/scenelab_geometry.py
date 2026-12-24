"""Centimetre-space articulated stick figures, level cameras and projected reference lines.

The origin is at the horizontal centre of the stage. +X points east, +Y up and
+Z away from the front camera. A reverse camera looks along -Z, reversing its
screen X axis. The camera never auto-fits the height or position of an actor.
"""
from __future__ import annotations

from math import cos, hypot, radians, sin, sqrt, tan

from .common import check
from .scenelab_model import (KNOWN, UNITS, by_id, effective_height, effective_place,
                             preview_shot, rail_top, select_shot, validate)

VARIANTS = ("A", "B", "C", "D")
ORTHO_SPAN = 260.0
DEFAULTS = dict(mode="ortho", distance=460.0, height=98.0, fov=32.0, reverse=False)
DEFAULT_WIDTH = 1200
DEFAULT_HEIGHT = 800


def _size(width, height):
    check(type(width) is int and type(height) is int and min(width, height) >= 128 and
          max(width, height) <= 3200 and width * height <= 6_000_000,
          "构图每边需为 128 至 3200 像素，且总像素不超过 600 万。", "scene_size")


def _distance(value, scale, default=None):
    # Normalize binary floating point noise after mm/cm/m substitution.
    return round(value * scale, 10) if value is not None else default


def _elbow(shoulder, hand, length, direction):
    """Bend two half-length segments towards the outside of the body."""
    ax, ay = shoulder
    bx, by = hand
    dx, dy = bx - ax, by - ay
    dist = max(.001, hypot(dx, dy))
    bend = sqrt(max(0, length**2 - dist**2)) / 2
    return [(ax + bx)/2 - direction*dy/dist*bend, (ay + by)/2 + direction*dx/dist*bend]


def _skeleton(x, support, shoe, h, heads, angle, facing, pose, rise, reach, target):
    """Hips pivot under a rigid spine. The head's centre follows the spine, its crown stays uppermost."""
    foot = support
    root = support + shoe + rise
    pivot = h * .535
    radius = h / (2 * heads)
    t = radians(angle)
    tilt, vertical = sin(t), cos(t)

    def spine(distance):
        return [x + tilt * (distance - pivot), root + pivot + vertical * (distance - pivot)]

    head_centre = spine(h - radius)
    crown = [head_centre[0], head_centre[1] + radius]
    shoulder_height = min(.808 * h, h - 2.05 * radius)
    middle = spine(shoulder_height)
    points = dict(foot=[x, foot], hip=[x, root + pivot], head=crown, face=head_centre,
                  neck=spine(h - radius * 1.9), shoulder=middle, waist=spine(.635 * h))
    # + and - identify opposite sides in the world. Camera reversal does not swap these labels.
    for side, label in ((-1, "L"), (1, "R")):
        active = side == facing
        foot_x = x + side * h * (.062 if active else .071)
        points["toe" + label] = [foot_x + facing*h*.042, support]
        points["heel" + label] = [foot_x - facing*h*.022, support + rise]
        points["ankle" + label] = [foot_x, root + h * .032]
        points["knee" + label] = [x + side*h*.052 + facing*h*.008, root + .273*h]
        points["hip" + label] = [x + side*h*.042, root + pivot]
        sh = [middle[0] + side * .081*h*vertical, middle[1] - side * .081*h*tilt]
        # Hands extended towards the lens foreshorten in this frontal proxy. The
        # trunk, hip pivot, shoulders and head dimensions do not change with pose.
        arm = .389*h
        elbow = None
        if pose == "reach" and active:
            sh = [sh[0] + facing*.027*h, sh[1] + .028*h]
            max_y = root + (reach if reach is not None else shoulder_height + arm)
            desired_y = min(max_y, target - .8) if target is not None else max_y
            hand = [sh[0] + facing*.017*h, max(sh[1] + h*.035, desired_y)]
            arm = max(h*.1, max_y-sh[1])
        elif pose == "offer" and active:
            hand = [x + facing * .288*h, root + .652*h]
        elif pose == "receive" and active:
            hand = [x + facing * .186*h, root + .643*h]
            elbow = [x + side*.104*h, root + .587*h]
        elif pose == "hold":
            hand = [x + side*h*(.038 if active else .022), root + h*(.659 if active else .64)]
            elbow = [x + side*.133*h, root + .608*h]
        elif pose == "offer":
            hand = [x + side*h*.043, root + h*.572]
            elbow = [x + side*.124*h, root + .607*h]
        elif pose == "lean" and active:
            # This is a planar change in posture, not a reach towards the
            # lens. Keep the two standing arm lengths while flexing the elbow.
            upper = hypot(.034*h, .49*arm)
            lower = hypot(.007*h, .502*arm)
            elbow = [sh[0] + facing*h*.021, sh[1] - sqrt(upper**2 - (.021*h)**2)]
            hand = [sh[0] + facing*h*.092, elbow[1] - sqrt(lower**2 - (.071*h)**2)]
        else:
            hand = [sh[0] + side*h*.041, sh[1] - arm*.992]
            elbow = [sh[0] + side*h*.034, sh[1] - arm*.49]
        points["shoulder" + label] = sh
        points["hand" + label] = hand
        points["elbow" + label] = elbow or _elbow(sh, hand, arm, -side)
    return points, radius


def _camera(shot, variant, scale, width, height):
    camera = dict(DEFAULTS)
    pitch = 0.0
    if variant in ("C", "D"):
        raw = shot.get("camera", {})
        for k in ("mode", "reverse", "fov"):
            if raw.get(k) is not None:
                camera[k] = raw[k]
        for k in ("height", "distance"):
            camera[k] = _distance(raw.get(k), scale, camera[k])
        if raw.get("pitch") is not None:
            pitch = round(float(raw["pitch"]), 10)
    camera["verticalSpanCm"] = ORTHO_SPAN if camera["mode"] == "ortho" else None
    camera["focalPx"] = height / (2 * tan(radians(camera["fov"]) / 2)) if camera["mode"] == "perspective" else None
    camera["centrePx"] = [width/2, height/2]
    if pitch != 0.0:
        camera["pitch"] = pitch
        if camera["mode"] == "perspective":
            camera["horizonPx"] = height / 2 + camera["focalPx"] * tan(radians(pitch))
    return camera


def _projector(camera, width, height):
    sign = -1 if camera["reverse"] else 1
    pitch = camera.get("pitch", 0.0)
    tilted = camera["mode"] == "perspective" and pitch != 0.0
    cos_t = cos(radians(pitch)) if tilted else 1.0
    sin_t = sin(radians(pitch)) if tilted else 0.0

    def pixels_per_cm(z):
        if camera["mode"] == "ortho":
            return height / ORTHO_SPAN
        distance = camera["distance"] + sign * z
        return None if distance < 10 else camera["focalPx"] / distance

    def xy(x, y, z=0):
        if not tilted:
            factor = pixels_per_cm(z)
            return None if factor is None else [width / 2 + sign * x * factor,
                                               height / 2 - (y - camera["height"]) * factor]
        dz = camera["distance"] + sign * z
        dy = y - camera["height"]
        z_cam = dz * cos_t + dy * sin_t
        if z_cam < 10:
            return None
        y_cam = dy * cos_t - dz * sin_t
        factor = camera["focalPx"] / z_cam
        return [width / 2 + sign * x * factor, height / 2 - y_cam * factor]
    return xy, pixels_per_cm


def _references(place, scale, variant, xy):
    numerical = variant != "A"
    layout = variant in ("C", "D")
    floor = _distance(place.get("floor"), scale, 0) if layout else 0
    shelf = _distance(place.get("shelf"), scale) if numerical else (
        183 if place.get("kind") == "library" else None)
    base = place.get("railBase") if numerical else "floor"
    depth = _distance(place.get("railDepth"), scale, 24) if layout else 24
    curb = _distance(place.get("curb"), scale) if numerical else 12
    rail = _distance(place.get("rail"), scale) if numerical else (96 if place.get("kind") == "roof" else None)
    top = rail_top(rail, base, curb)
    curb_y = xy(0, floor + curb, depth) if curb is not None else None
    line = xy(0, floor + top, depth) if top is not None else None
    railing = None
    if place.get("kind") == "roof" or top is not None:
        railing = dict(topCm=top, curbCm=curb, reference=base, inputCm=rail, depthCm=depth,
                       topPx=line[1] if line else None, curbPx=curb_y[1] if curb_y else None,
                       floorPx=(xy(0, floor, depth) or [None, None])[1])
    return floor, shelf, railing


def _window(place, camera):
    wall = place.get("windowWall")
    if not wall:
        return None
    screen = {"west": "left", "east": "right", "north": "centre", "south": "behind"}[wall]
    if camera["reverse"]:
        screen = {"left": "right", "right": "left", "centre": "behind", "behind": "centre"}[screen]
    return dict(wall=wall, screen=screen, shelves="perpendicular")


def geometry(doc, shot=None, variant="C", *, width=DEFAULT_WIDTH, height=DEFAULT_HEIGHT):
    validate(doc)
    return project(doc, preview_shot(select_shot(doc, shot)), variant, width=width, height=height)


def project(doc, shot, variant, *, width=DEFAULT_WIDTH, height=DEFAULT_HEIGHT):
    """Compute one shot from a checked scene. All image coordinates are floating-point pixels."""
    _size(width, height)
    check(variant in VARIANTS, "构图变体需要 A、B、C 或 D。", "scene_variant")
    numerical = variant != "A"
    layout = variant in ("C", "D")
    scale = UNITS[doc["unit"]]
    place = effective_place(doc, shot)
    camera = _camera(shot, variant, scale, width, height)
    xy, ppm = _projector(camera, width, height)
    floor, shelf, rail = _references(place, scale, variant, xy)
    people, props, issues = [], [], []
    assumptions = ["尺寸统一换算为厘米。屏幕坐标原点在左上，向右、向下为正。",
                   "世界坐标向东为 X 正向，Y 向上，Z 向北。正打向北，反打向南。"]
    if not numerical:
        assumptions.append("A 为通用构图示意。示意人高 160 cm、护栏 96 cm、挡台 12 cm、书架目标 183 cm 均非场景测量值。")
    if not layout:
        assumptions.append("A、B 使用默认正投影、均匀站位和同一平面。前倾取示意角度，不读取镜头站位和相机。")
    if camera["mode"] == "ortho":
        assumptions.append("正投影垂直视野固定 260 cm。移动景深不会放大人物。")
    else:
        assumptions.append("水平针孔镜头，视场角为垂直角。按各点相机距离投影。")
    assumptions.append("头部保持直立，躯干绕髋关节转动。骨架、头身比与脚尖抬高均是构图假设。")
    assumptions.append("直立与前倾保持手臂两段长度。递接、够取和手持使用二维简化姿态，不能据此反推真实臂长。")

    def issue(path, code, message, level="warning"):
        issues.append(dict(path=path, shot=shot["id"], code=code, message=message, level=level, stage="geometry"))

    if rail and rail["topCm"] is not None and rail["topPx"] is None:
        issue("/place/railDepth", "clipped_depth", "护栏在相机后方或过近，请调整景深或相机距离。", "error")
    profiles, objects = by_id(doc["people"]), by_id(doc["objects"])
    shown = [a for a in shot["cast"] if a["visible"] and a["id"] in profiles]
    heads = doc.get("art", {}).get("heads") or 6.5
    for rank, a in enumerate(shown):
        p = profiles[a["id"]]
        if p.get("status") in ("absent", "conflict"):
            continue
        known = p.get("status", "confirmed") in KNOWN
        nominal = _distance(p.get("height"), scale) if numerical and known else None
        h = _distance(effective_height(p, a), scale) if numerical else 160
        if h is None:
            continue
        pose = a.get("pose") or "stand"
        default_x = (rank - (len(shown) - 1) / 2) * min(88, 300 / max(1, len(shown)))
        x = _distance(a.get("x"), scale, default_x) if layout else default_x
        z = _distance(a.get("depth"), scale, 0) if layout else 0
        support = floor + (_distance(a.get("support"), scale, 0) if layout else 0)
        shoe = _distance(a.get("shoe"), scale, 0) if numerical else 0
        rise = (_distance(a.get("toeLift"), scale) if layout else None)
        rise = rise if rise is not None else (4 if pose == "reach" else 0)
        reach = _distance(p.get("reach"), scale) if numerical and known else None
        facing = -1 if x > 0 else 1
        degree = a.get("lean") if layout else None
        if degree is None:
            degree = 30 if pose == "lean" else 0
        angle = degree * facing
        target = floor + shelf if shelf is not None else None
        points, radius = _skeleton(x, support, shoe, h, heads, angle, facing, pose, rise, reach, target)
        px_per_cm = ppm(z)
        if px_per_cm is None:
            issue("/cast", "clipped_depth", "人物位于镜头后方或过近。请检查人物景深和相机距离。", "error")
            continue
        joints = {k: xy(*v, z) for k, v in points.items()}
        head, foot = joints["head"], joints["foot"]
        if any(not (0 <= u < width and 0 <= v < height) for u, v in [head, foot]):
            issue("/camera", "out_of_frame", "头顶或脚底超出取景框。请调整机位或视场角。")
        ratio, above = None, None
        if rail and rail["topPx"] is not None:
            ratio = (foot[1] - rail["topPx"]) / (foot[1] - head[1])
            above = points["head"][1] - floor - rail["topCm"]
        max_y = support + shoe + rise + reach if reach is not None else None
        gap = target - max_y if target is not None and max_y is not None else None
        result = "unknown" if gap is None else ("short" if gap > 1e-8 else "within")
        owns = any(prop["visible"] and prop.get("holder") == a["id"] and
                   objects.get(prop["id"], {}).get("kind", "prop") in ("book", "bookmark", "prop")
                   for prop in shot["props"])
        attempt = pose == "reach"
        if attempt and result == "short" and owns and a.get("unassisted") and p.get("status", "confirmed") == "confirmed":
            issue("/cast", "reach_conflict", "本幕指定无外力取下，但指尖未到目标。请核对支撑面、触及范围和动作时点。", "error")
        people.append(dict(id=a["id"], name=p["name"], nominalCm=nominal, heightCm=h,
                           appearance=(p.get("appearance") or "") if known else "",
                           illustrative=not numerical, pose=pose, leanDeg=angle, facing=facing,
                           outfit=a.get("outfit") or "", xCm=x, depthCm=z, supportCm=support,
                           toeLiftCm=rise, shoeCm=shoe, headCm=points["head"][1], headPx=head,
                           footPx=foot, scale=px_per_cm, radiusPx=radius*px_per_cm,
                           railRatio=ratio, aboveRailCm=above, jointsCm=points, joints=joints,
                           reach=dict(maxCm=max_y, targetCm=target, gapCm=gap, status=result,
                                      attempted=attempt, held=owns)))
    people_map = by_id(people)
    if any((a.get("toeLift") is None or not layout) and a.get("pose") == "reach" and a["id"] in people_map
           for a in shown):
        assumptions.append("伸手姿态未采用具体踮脚高度时按 4 cm 示意，不作为实测值。")
    shown_holders = {a["id"] for a in shown}
    # Use only this frame's public catalogue. A person's pose and a neighbour
    # changing hands must not move a different copy on the shelf. Hidden props
    # cannot affect the public drawing, even indirectly via a reserved slot.
    visible_props = {p["id"] for p in shot["props"] if p["visible"]}
    shelf_keys = [k for k, obj in objects.items() if k in visible_props and
                  obj.get("status") not in ("absent", "conflict")]
    shelf_slots = {key: idx for idx, key in enumerate(shelf_keys)}
    shelf_used = False
    ground_index = 0
    held_count = {}
    for prop in shot["props"]:
        if not prop["visible"] or prop["id"] not in objects:
            continue
        obj = objects[prop["id"]]
        if obj.get("status") in ("absent", "conflict"):
            continue
        holder = prop.get("holder")
        person = people_map.get(holder)
        key = obj.get("kind", "prop")
        position = None
        radius = None
        if person:
            sign = "R" if person["facing"] > 0 else "L"
            point = person["joints"]["hand" + sign]
            radius = person["scale"] * 10
            slot = held_count.get(holder, 0)
            shift = (-1 if slot % 2 else 1) * radius*.38 if slot else 0
            position = [point[0] + shift, point[1] - radius*(.72 + slot*.89)]
            held_count[holder] = slot+1
        elif not holder and prop.get("location") == "shelf" and shelf is not None:
            slot = shelf_slots[prop["id"]]
            sx = 16 * ((slot+1)//2) * (1 if slot % 2 else -1)
            position = xy(sx, floor+shelf+8)
            radius = ppm(0)*10
            shelf_used = True
        elif not holder and prop.get("location") == "ground":
            sx = 26 * ((ground_index+1)//2) * (-1 if ground_index % 2 else 1)
            position = xy(sx, floor+8)
            radius = ppm(0)*10
            ground_index += 1
        if key in ("prop", "book", "bookmark"):
            if position is None and not (key == "bookmark" and prop.get("location") == "page" and not people):
                issue("/props", "prop_position_unknown",
                      "道具缺少可定位的支撑面或手部。保留文字，核对图暂不画此道具。")
            elif position and not (0 <= position[0] < width and 0 <= position[1] < height):
                issue("/props", "prop_out_of_frame", "道具中心在画面外，请检查机位、书架目标与持有人。")
        props.append(dict(id=prop["id"], kind=key, name=obj["name"], version=prop.get("version", obj.get("version")),
                          holder=holder if holder in shown_holders else None, held=holder is not None,
                          identity=prop.get("identity"), cover=prop.get("cover"),
                          location=prop.get("location") if not holder or holder in shown_holders else None,
                          crease=prop.get("crease"), hole=prop.get("hole"), centrePx=position, radiusPx=radius))
    if any(p["kind"] == "prop" for p in props):
        assumptions.append("其他道具以近似色块示意单件、位置和配色。形状与大小须以作者资料为准。")
    if shelf_used:
        assumptions.append("架上物件按本幕可见物件的档案顺序，从 Z=0 的架面中央向两侧每隔 16 cm 示意。手持物件保留原槽位。")
    if ground_index:
        assumptions.append("地面道具没有横向坐标，暂从画面中央向两侧排列。")
    if any(count > 1 for count in held_count.values()):
        assumptions.append("同一人携带的多件道具在手边错开示意，不代表各件的真实握法。")
    difference = abs(people[0]["heightCm"] - people[1]["heightCm"]) if len(people) == 2 else None
    nominal_difference = (abs(people[0]["nominalCm"] - people[1]["nominalCm"]) if len(people) == 2 and
                          all(p["nominalCm"] is not None for p in people) else None)
    return dict(width=width, height=height, unit="cm", mode=camera["mode"], camera=camera, rail=rail,
                floorCm=floor, shelfCm=shelf, floorPx=xy(0, floor)[1],
                window=_window(place if layout else {"windowWall": "west"} if place.get("kind") == "library" else {}, camera),
                people=people, props=props, heightDifferenceCm=difference, nominalDifferenceCm=nominal_difference,
                place=place.get("kind", "generic"), heads=heads, assumptions=assumptions, issues=issues)
