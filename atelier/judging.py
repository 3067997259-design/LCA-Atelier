"""Score manual observations independently of prompt manufacture. No repeated draws."""

from collections import Counter
from hashlib import sha256
import math
import statistics

from .prompting import ARMS, SEEDS, expected_layout
from .stage import sample

# Codes are stable across partial runs. The grading order is independent of generation order.
ORDER = sorted(
    [f"{a}_{s}" for a in ARMS for s in SEEDS],
    key=lambda t: sha256(("atelier02-v1|" + t.replace("_", "|")).encode()).hexdigest(),
)
IDS = {tag: f"Q{i:02d}" for i, tag in enumerate(ORDER, 1)}
CRITERIA = {
    "scene": "窗边木桌",
    "book": "可见摊开的书",
    "paper": "恰一张浅灰色矩形纸书签",
    "hole": "靠近短边有且仅有一处圆孔",
    "beside": "书旁分离，未压在书上",
    "clean": "无人物及可辨识的文字",
    "frame": "书与纸签完整入镜",
    "support": "书签完全落在桌面",
    "shorter": "纸签短于书页",
    "axis": "纸签与书脊方向一致",
    "gap": "二者间有可见桌面空隙",
    "plain": "书签无多余装饰",
    "blank": "书页留白",
}
CORE = list(CRITERIA)[:6]
LABEL = {
    "A": "短句",
    "B": "标签",
    "C": "扩写",
    "D": "标签与扩写",
    "E": "框定右侧",
    "R": "框定左侧",
}


def rect_area(box):
    x, y, r, b = box
    return (r - x) * (b - y)


def iou(obs, target):
    if obs is None:
        return None
    w = max(0, min(obs[2], target[2]) - max(obs[0], target[0]))
    h = max(0, min(obs[3], target[3]) - max(obs[1], target[1]))
    return round((w * h) / (rect_area(obs) + rect_area(target) - w * h), 4)


def center(box):
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def targets(arm):
    if arm not in ("E", "R"):
        return None
    scene = sample("left" if arm == "R" else "right")
    boxes = []
    for elt in expected_layout(scene)["items"]:
        y, x, b, r = elt["bbox"]
        w, h = scene["canvas"]
        boxes.append([x + w // 2, y + h // 2, r + w // 2, b + h // 2])
    return boxes


def validate_rating(observation):
    if type(observation) is not dict or set(observation) != {
        "codes",
        "side",
        "boxes",
        "note",
    }:
        raise ValueError("Invalid rating fields")
    codes = observation["codes"]
    if (
        type(codes) is not str
        or len(codes) != len(CRITERIA)
        or any(c not in "YN?" for c in codes)
    ):
        raise ValueError("Use Y, N or ? for every criterion")
    if observation["side"] not in ("left", "right", "other", "unknown"):
        raise ValueError("Invalid observed side")
    if type(observation["note"]) is not str or len(observation["note"]) > 700:
        raise ValueError("Invalid note")
    boxes = observation["boxes"]
    if type(boxes) is not list or len(boxes) != 2:
        raise ValueError("Expected two observations")
    for box in boxes:
        if box is None:
            continue
        if (
            type(box) is not list
            or len(box) != 4
            or any(type(v) is not int for v in box)
        ):
            raise ValueError("Invalid box")
        x, y, r, b = box
        if not (0 <= x < r <= 1024 and 0 <= y < b <= 1024):
            raise ValueError("Box out of bounds")
    if observation["side"] in ("left", "right") and any(box is None for box in boxes):
        raise ValueError("Side needs identifiable objects")
    if codes[4] == "Y" and any(box is None for box in boxes):
        raise ValueError("Missing object cannot count as beside")
    if observation["side"] in ("left", "right"):
        delta = center(boxes[1])[0] - center(boxes[0])[0]
        if (observation["side"] == "left" and delta >= 0) or (
            observation["side"] == "right" and delta <= 0
        ):
            raise ValueError("Side and annotated centres disagree")
    return observation


def score(tag, raw):
    v = validate_rating(raw)
    arm = tag.split("_")[0]
    bits = dict(zip(CRITERIA, v["codes"]))
    core = all(bits[k] == "Y" for k in CORE)
    expected = targets(arm)
    result = dict(
        code=IDS[tag],
        arm=arm,
        seed=int(tag.split("_")[1]),
        passed=core,
        all_pass=all(c == "Y" for c in bits.values()),
        unknown="?" in v["codes"],
        criteria=bits,
        **v,
    )
    if expected:
        desired = "right" if arm == "E" else "left"
        boxes = v["boxes"]
        result["layout"] = dict(
            expected=expected,
            target_side=desired,
            side_matched=desired == v["side"] and bits["beside"] == "Y",
            iou=[iou(x, y) for x, y in zip(boxes, expected)],
            offset_px=[
                round(math.dist(center(x), center(y)), 1) if x else None
                for x, y in zip(boxes, expected)
            ],
        )
    return result


def mean_or_none(seq):
    a = [x for x in seq if x is not None]
    return round(statistics.mean(a), 4) if a else None


def summarize(ratings):
    book = {}
    for code, tag in zip(IDS.values(), ORDER):
        if code in ratings:
            book[tag] = score(tag, ratings[code])
    if len(book) != len(ratings):
        raise ValueError("Unrecognized paper ID")
    groups = {}
    for arm in LABEL:
        a = [row for row in book.values() if row["arm"] == arm]
        if not a:
            continue
        g = dict(
            n=len(a),
            passed=sum(i["passed"] for i in a),
            all_pass=sum(i["all_pass"] for i in a),
            counts={k: dict(Counter(i["criteria"][k] for i in a)) for k in CRITERIA},
        )
        if targets(arm):
            valid = [i["layout"] for i in a]
            g.update(
                matched=sum(x["side_matched"] for x in valid),
                localized=sum(x["iou"][1] is not None for x in valid),
                mean_book_iou=mean_or_none(x["iou"][0] for x in valid),
                mean_paper_iou=mean_or_none(x["iou"][1] for x in valid),
                mean_paper_offset_px=mean_or_none(x["offset_px"][1] for x in valid),
            )
        groups[arm] = g
    flips = {}
    for seed in SEEDS:
        tags = [f"{k}_{seed}" for k in ("E", "R")]
        if all(t in book for t in tags):
            flips[str(seed)] = all(book[t]["layout"]["side_matched"] for t in tags)
    return dict(
        group=groups, pairs=flips, results=book, core=CORE, fields=CRITERIA, ids=IDS
    )
