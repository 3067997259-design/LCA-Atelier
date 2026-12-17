"""Proportion boards use a clothed schematic and an explicitly chosen candidate."""

import argparse
import math
from PIL import ImageDraw, ImageFont
from ..common import new_run, save, read, digest, seal, verify
from ..c_measure import evidence, need
from .intake import HASH
from .pen import p, l, e, c, rect, at, svg, raster

PROPORTIONS = (5.5, 5.75, 6.0)
CHOICE = 5.75
BODY = {
    "head": 200,
    "jaw": 200,
    "eye": 128,
    "shoulder": 247,
    "bust": 312,
    "elbow": 408,
    "hem": 412,
    "waist": 442,
    "band": 465,
    "hip": 551,
    "wrist": 552,
    "skirt": 696,
    "knee": 812,
    "ankle": 1082,
    "toe": 1150,
}


def rig(heads):
    need(
        type(heads) in (float, int) and heads in PROPORTIONS, "Candidate out of bounds"
    )
    delta = round((heads - CHOICE) * BODY["head"])
    levels = {
        **BODY,
        "knee": 812 + delta / 2,
        "ankle": 1082 + delta,
        "toe": 1150 + delta,
    }
    joints = {
        "crown": [0, 0, 0],
        "eyes": [0, 128, 76],
        "jaw": [0, 200, 53],
        "neck": [0, 231, 0],
        "sternum": [0, 314, 0],
        "belt": [0, 465, 0],
        "pelvis": [0, 551, 0],
    }
    for key, sign in (("R", -1), ("L", 1)):
        for joint, x, y, z in (
            ("shoulder", 86, 247, 0),
            ("elbow", 112, 408, 2),
            ("wrist", 141, 552, 8),
            ("digit", 153, 622, 14),
            ("hip", 46, 551, 0),
            ("knee", 53, levels["knee"], 5),
            ("ankle", 64, levels["ankle"], 0),
            ("foot", 68, levels["toe"], 26),
        ):
            joints[key + "_" + joint] = [x * sign, y, z]
    return dict(
        schema="atelier.proportions/1",
        heads=heads,
        origin="crown without bow",
        units="illustration units, head height 200; down positive, depth toward camera",
        levels=levels,
        joints=joints,
        bounds=dict(
            shoulder_span=172, hip_span=92, sole_span=204, contact_height=levels["toe"]
        ),
        source="designed candidate from partial figure",
        confirmed_height=None,
        confirmed_age=None,
    )


def verify_rig(data):
    j = data["joints"]
    h = data["heads"]
    flags = {
        "height": abs(data["levels"]["toe"] - 200 * h) < 0.001,
        "both_feet": all(j[k + "_foot"][1] == data["levels"]["toe"] for k in "RL"),
        "support": j["R_foot"][0] < j["pelvis"][0] < j["L_foot"][0],
        "arms": all(
            j[s + "_shoulder"][1]
            < j[s + "_elbow"][1]
            < j[s + "_wrist"][1]
            < j[s + "_digit"][1]
            for s in "RL"
        ),
        "legs": all(
            j[s + "_hip"][1]
            < j[s + "_knee"][1]
            < j[s + "_ankle"][1]
            < j[s + "_foot"][1]
            for s in "RL"
        ),
    }
    for pair in [
        ("shoulder", "elbow"),
        ("elbow", "wrist"),
        ("hip", "knee"),
        ("knee", "ankle"),
    ]:
        r, k = (math.dist(*(j[s + "_" + a] for a in pair)) for s in "RL")
        flags["_".join(pair)] = abs(r - k) < 0.02 and min(r, k) > 130
    return flags


def chart(r):
    j = r["joints"]
    edge = "354c62"
    light = "c6dad9"
    mid = "93bec1"
    h = r["levels"]["toe"]
    parts = []
    for side in "RL":

        def xy(key):
            return " ".join(map(str, j[side + "_" + key][:2]))

        seq = [xy(k) for k in ["hip", "knee", "ankle"]]
        for w, col in ((53, edge), (49, light)):
            parts.append(l("M" + "L".join(seq), col, w))
        parts.append(e(-67 if side == "R" else 67, h - 23, 35, 23, "697896", edge, 2))
        path = "M" + "L".join(xy(k) for k in ("shoulder", "elbow", "wrist", "digit"))
        parts.extend([l(path, edge, 39), l(path, light, 35)])
    parts.extend(
        [
            rect(-29, 180, 58, 58, light, edge, 2),
            e(0, 100, 102, 100, "eadac5", edge, 2),
            p("M-87 247Q-48 224 0 224Q48 224 87 247L67 440H-67Z", light, edge, 2),
            p(
                "M-71 449H71Q109 520 153 689Q0 706 -153 689Q-109 520 -71 449Z",
                mid,
                edge,
                2,
            ),
            l("M-95 128H95 M0 4V696 M-86 247H86 M-50 551H50", edge, 1.6, 0.7),
        ]
    )
    for side in "RL":
        for group in (
            ("shoulder", "elbow", "wrist", "digit"),
            ("hip", "knee", "ankle", "foot"),
        ):
            xy = [j[side + "_" + k][:2] for k in group]
            parts.append(l("M" + "L".join(f"{x} {y}" for x, y in xy), edge, 2))
            for x, y in xy:
                parts.append(c(x, y, 6, "fffdf3", edge, 2))
    return "".join(parts)


def build(src):
    intake = evidence(src, "02d-intake")
    need(read(intake / "observations.json")["source_hash"] == HASH, "Source changed")
    folder = new_run("02d-body")
    candidates = []
    width = 1560
    body = rect(0, 0, width, 1550, "f7f4ee")
    for y in [0, 128, 200, 247, 465, 551, 696, 812, 1082, 1150]:
        body += l(f"M75 {y + 208}H1480", "b2bab6", 1.5, 0.8)
    for i, h in enumerate(PROPORTIONS):
        d = rig(h)
        checks = verify_rig(d)
        need(all(checks.values()), "Bad block")
        candidates.append(dict(figure=d, checks=checks))
        body += at(chart(d), 343 + i * 455, 208)
    proof = raster(svg((0, 0, 1560, 1550), body)).convert("RGB")
    draw = ImageDraw.Draw(proof)

    def title(x, y, t, size, face="georgia", col="#25405a"):
        font = ImageFont.truetype(
            "C:/Windows/Fonts/" + face + (".ttc" if face == "msyh" else ".ttf"), size
        )
        draw.text((x, y), t, font=font, fill=col, anchor="mm")

    title(780, 69, "身体比例候选    /    PROPORTION STUDIES", 42, "msyh")
    title(
        780,
        135,
        "同一上半身设计   ·   仅改变腿长    /    图示单位与实际身高无关",
        25,
        "msyh",
        "#65777c",
    )
    for y in [0, 128, 247, 465, 551, 696, 812, 1082, 1150]:
        title(43, 208 + y, str(y), 18)
    for i, h in enumerate(PROPORTIONS):
        title(
            343 + 455 * i,
            1462,
            f"{'ABC'[i]}     /     {h}  heads",
            28,
            col="#a05442" if h == CHOICE else "#25405a",
        )
    proof.save(folder / "board.png")
    save(
        folder / "body.json",
        dict(
            parent=src,
            selected=CHOICE,
            adopted=False,
            chosen_by="design proposal, middle candidate",
            choices=candidates,
            source=digest(__file__),
        ),
    )
    seal(folder)
    print("VERIFIED", folder.name, verify(folder))
    return folder


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--intake", required=True)
    build(a.parse_args().intake)
