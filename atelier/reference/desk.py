"""Display-only local study. No service, network, runtime path choices or live inference."""

import argparse
import json
from pathlib import Path
import shutil
import numpy as np
from .catalog import connect, SOURCE
from .fetch import RAW
from .fk import PARENT
from .gaze import V1
from .perspective import study
from ..common import new_run, read, save, digest, seal, verify
from ..c_measure import need, evidence


def library(db):
    poses = []
    for key, action, tags, xyz in db.execute(
        "select p.id,action,tags,xyz from pose p join clip c on p.clip=c.id order by clip,frame"
    ):
        poses.append([key, action, tags, np.rint(json.loads(xyz)).astype(int).tolist()])
    hands = [
        [name, gap, list(json.loads(j).values())]
        for name, gap, j in db.execute(
            "select kind,gap_mm,joints from hand order by gap_mm"
        )
    ]
    gestures = [
        [
            key,
            kind,
            np.frombuffer(buf, dtype="<f4")
            .reshape(21, 2)
            .astype(float)
            .round(4)
            .tolist(),
        ]
        for key, kind, buf in db.execute(
            "select i,class,xy from gesture order by class,i"
        )
    ]
    cloth = [
        [key, sag, json.loads(model)]
        for key, sag, model in db.execute(
            "select id,sag_mm,model from cloth order by id"
        )
    ]
    lights = list(db.execute("select file,az,el,share,r,g,b from light order by file"))
    groups = list(
        db.execute(
            "select group_concat(distinct d.file), family, replace(group_concat(distinct tags),',','  |  '), count(*),credit,terms,min(member) from drawing d join source s on d.file=s.file group by family,credit,terms order by family"
        )
    )
    return dict(
        poses=poses,
        hands=hands,
        gestures=gestures,
        cloth=cloth,
        lights=lights,
        groups=groups,
        parents=PARENT,
    )


def build(proxy, gaze, paint=None, previous=None):
    pr = evidence(proxy, "02d1-proxy")
    g = evidence(gaze, "02d1-gaze")
    v = evidence(V1, "02d-package")
    case = evidence(read(pr / "cameras.json")["experiment"], "02d1-transfer")
    t = read(case / "trial.json")
    bank = evidence(t["library"], "02d1-library")
    face = read(g / "trial.json")
    need(
        face["hash"]
        == digest(RAW / "color.jpg")
        == SOURCE
        == t["baseline"]["identity"],
        "Different anchors",
    )
    need(face["other"] == digest(v / "portrait.png"), "Different first draft")
    db = connect(bank / "references.sqlite")
    try:
        data = library(db)
    finally:
        db.close()
    counts = read(bank / "catalog.json")["counts"]
    for name, k in zip(
        ("poses", "hands", "gestures", "cloth", "lights", "groups"),
        ("pose", "hand", "gesture", "cloth", "light", "families"),
        strict=True,
    ):
        need(len(data[name]) == counts[k], "Inconsistent " + name)
    model = None
    if paint:
        m = evidence(paint, "02d1-paint")
        status = read(m / "summary.json")
        need(
            status["status"] == "complete" and len(status["results"]) == 1,
            "Not complete",
        )
        pic = m / "output" / "cloth_pin_1729_00001_.png"
        need(
            digest(pic) == status["results"][0]["sha256"],
            "Different inspiration result",
        )
        model = "../" + m.name + "/output/" + pic.name
    if previous:
        prev = evidence(previous, "02d1-proxy")
        prior = read(prev / "cameras.json")
        need(
            prior["experiment"] == case.name
            and prior["views"] == read(pr / "cameras.json")["views"],
            "Moved camera or hand",
        )
    contact = read(pr / "contact.json")
    need(
        min(
            contact["final"][k]
            for k in ("shaft_margin", "other_pad_margin", "body_margin")
        )
        > 0,
        "Strand collision",
    )
    summary = dict(
        contact=contact,
        previous=previous,
        counts=counts,
        proxy=pr.name,
        gaze=g.name,
        library=bank.name,
        transfer=case.name,
        first=v.name,
        face=face,
        perspective=study(),
        paint=model,
    )
    data.update(summary, trial=t)
    out = new_run("02d1-desk")
    save(out / "manifest.json", summary)
    (out / "data.js").write_text(
        "const D="
        + json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
        + ";\n",
        encoding="utf-8",
    )
    shutil.copyfile(Path(__file__).with_name("desk.html"), out / "index.html")
    seal(out)
    print("DESK", out.name, verify(out))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--proxy", required=True)
    ap.add_argument("--gaze", required=True)
    ap.add_argument("--paint")
    ap.add_argument("--previous")
    build(**vars(ap.parse_args()))
