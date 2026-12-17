"""Private SQLite reference library. Source data never enters the character renderer."""

import argparse
import csv
import io
import hashlib
import json
import sqlite3
import re
import math
from zipfile import ZipFile
import cv2
import numpy as np
from PIL import Image
from ..common import new_run, seal, verify, read, save, digest
from ..c_measure import need, evidence
from .fetch import LIB, RAW
from .fk import records

RULES = [
    ("hair", "hair"),
    ("chin", "chin"),
    ("seat", "sit on"),
    ("cup", "coffee|soda|drinking water|drink soda"),
    ("stride", "walk|stairs"),
    ("turn", "turn |turning"),
    ("wave", "wave"),
    ("reach", "reach|grab|hanging"),
    ("lift", "carry|pick up|box"),
    ("desk", "laptop|piano|sewing|phone|typing|chalkboard"),
    ("wear", "putting on"),
    ("kitchen", "eating|mixing|dough|sandwich|soup"),
    ("feeling", "laugh|very happy|sad|crying|scared|upset|cold"),
    ("clean", "wash|sweep|mop"),
    ("plant", "plant"),
    ("music", "violin|piano"),
    ("steps", "climb"),
]
GESTURES = ["open", "close", "pointer", "ok"]
C = {
    1: "long sleeves / side tilt",
    2: "wind / long hair / scarf",
    3: "raised arm / hood",
    4: "long tails / scarf / step",
    5: "cup / bent arm / vest",
}
SOURCE = "b062a2278b83652728dadaef5eda556871386d404554c7d2db85deac18cbf5f9"


def tags(label):
    return (
        " ".join(key for key, pattern in RULES if re.search(pattern, label.lower()))
        or "other"
    )


def connect(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def illustrations(name):
    def tag(n):
        if name == "kuudere.zip":
            bits = n.split("/")
            if len(bits) != 4 or bits[2] == "swimsuit" or "pervert" in bits[-1]:
                return
            return "book / " + bits[2] + " / " + bits[1].lower(), "book-" + bits[2]
        if name == "novel.zip":
            match = re.match(r"cha ([1-5])/image/", n)
            if not match:
                return
            i = int(match.group(1))
            return C[i], "novel-" + str(i)
        if name == "codel.zip":
            return "sleeve / crossed forearm / weight shift", "codel"
        if name == "views.png":
            return "rotation / silhouette", "turn"
        return "hand at waist / weight shift / sleeve", "standing"

    def opened(n, buf):
        data = tag(n)
        if data is None:
            return
        with Image.open(io.BytesIO(buf)) as im:
            need(im.format == "PNG" and im.width * im.height < 12_000_001, "PNG only")
            w, h = im.size
            im.verify()
        return (*data, n, w, h, hashlib.sha256(buf).hexdigest())

    if name.endswith(".zip"):
        with ZipFile(RAW / name) as z:
            for info in z.infolist():
                if not info.filename.lower().endswith(".png") or not tag(info.filename):
                    continue
                need(info.file_size < 24_000_000, "Member too large")
                yield opened(info.filename, z.read(info))
    else:
        yield opened(name, (RAW / name).read_bytes())


def light(path):
    # Solid-angle weighting. Direction of the highest-energy 30-degree sector.
    hdr = cv2.imdecode(
        np.frombuffer(path.read_bytes(), dtype=np.uint8), cv2.IMREAD_UNCHANGED
    )[:, :, ::-1].astype(np.float64)
    h, w = hdr.shape[:2]
    need(h * 2 == w and np.isfinite(hdr).all(), "Equirectangular HDR only")
    y = (np.arange(h) + 0.5) * math.pi / h
    lum = hdr @ np.array([0.2126, 0.7152, 0.0722])
    energy = lum * np.sin(y)[:, None]
    sectors = np.add.reduceat(
        energy.sum(0), np.floor(np.arange(12) * w / 12).astype(int)
    )
    k = int(np.argmax(sectors))
    start, end = int(k * w / 12), int((k + 1) * w / 12)
    area = energy[:, start:end]
    el = 90 - (y * area.sum(1)).sum() / max(area.sum(), 1.0e-10) * 180 / math.pi
    rgb = np.average(
        hdr[:, start:end].reshape(-1, 3), axis=0, weights=np.sqrt(area.flatten())
    )
    rgb = rgb / rgb.max()
    return (
        k * 30 + 15 - 180,
        round(el, 2),
        round(float(sectors.max() / sectors.sum()), 4),
        *(round(float(t), 4) for t in rgb),
    )


def hand3(path):
    data = read(path)
    points = {
        r["joint"]: [r["pose"]["position"][key] for key in "xyz"]
        for r in data["items"]
        if r["joint"] != "None"
    }
    need(len(points) == 26, "Hand count")
    p = np.array(list(points.values()), float)
    q = (p - p[0]) * 1000
    need(np.isfinite(q).all(), "Nonfinite hand")
    return (
        path.stem[len("ArticulatedHandPose") + 1 :],
        round(float(np.linalg.norm(q[5] - q[10])), 3),
        json.dumps(dict(zip(points, q.round(4).tolist(), strict=True))),
    )


def insert(db, entry):
    name = entry["file"]
    path = RAW / name
    kind = entry["domain"]
    need(
        path.parent == RAW and path.is_file() and digest(path) == entry["sha256"],
        "Changed " + name,
    )
    db.execute(
        "insert into source values(?,?,?,?,?,?,?,?)",
        (
            name,
            kind,
            entry["credit"],
            entry["terms"],
            entry["url"],
            entry["page"],
            entry["sha256"],
            entry["bytes"],
        ),
    )
    if kind == "illustration":
        db.executemany(
            "insert or ignore into drawing values(?,?,?,?,?,?,?)",
            [(name, *row) for row in illustrations(name)],
        )
    elif kind == "hand" and name.endswith(".json"):
        db.execute("insert into hand values(?,?,?,?)", (name, *hand3(path)))
    elif kind == "light":
        db.execute("insert into light values(?,?,?,?,?,?,?)", (name, *light(path)))
    elif name == "gesture-keypoint.csv":
        with path.open(encoding="utf-8-sig", newline="") as f:
            for i, row in enumerate(csv.reader(f)):
                xy = np.array(row[1:], float).reshape((21, 2))
                need(
                    np.isfinite(xy).all() and np.max(np.abs(xy)) < 1.01,
                    "Invalid gesture",
                )
                db.execute(
                    "insert or ignore into gesture values(?,?,?,?,?)",
                    (
                        i,
                        GESTURES[int(row[0])],
                        round(float(np.linalg.norm(xy[4] - xy[8])), 6),
                        xy.astype("<f4").tobytes(),
                        name,
                    ),
                )


def build(drape):
    d = evidence(drape, "02d1-drape")
    need(digest(RAW / "color.jpg") == SOURCE, "Unrecognized anchor")
    out = new_run("02d1-library")
    print("Indexing", out.name, flush=True)
    source = read(LIB / "sources.json")
    db = sqlite3.connect(out / "references.sqlite")
    db.executescript("""
    pragma foreign_keys=on;
    create table source(file text primary key, kind, credit, terms, url, page, hash, bytes);
    create table clip(id text primary key, action, tags, n, file references source);
    create table pose(id text primary key, clip references clip, frame, seconds, kneeL, kneeR, elbowL, elbowR, distL, distR, supportDiff, twist, wristL, wristR, xyz, raw);
    create table hand(file references source, kind text primary key, gap_mm, joints);
    create table gesture(i integer primary key, class, gap, xy blob unique, file references source);
    create table light(file text primary key references source, az, el, share, r,g,b);
    create table drawing(file references source, tags, family, member, w, h, hash text primary key);
    create table cloth(id text primary key, span, drop_m, bend, sag_mm, strain, model);
    create index pose_clip on pose(clip);
    create index gesture_shape on gesture(class,gap);
    """)
    entries = {row["file"]: row for row in source if "sha256" in row}
    with db:
        for row in entries.values():
            insert(db, row)
        descriptions = {
            x.split()[0]: " ".join(x.split()[1:])
            for x in (RAW / "cmu-mocap-index-text.txt")
            .read_text(encoding="cp1252", errors="replace")
            .splitlines()
            if re.match(r"^\d+_\d+\s+", x)
        }
        for name in sorted(entries):
            if not name.endswith(".bvh"):
                continue
            key = name[:-4]
            desc = descriptions[key]
            samples = list(records(RAW / name))
            db.execute(
                "insert into clip values(?,?,?,?,?)",
                (key, desc, tags(desc), samples[0][2], name),
            )
            for frame, secs, n, metrics, x, raw in samples:
                db.execute(
                    "insert into pose values(" + ",".join("?" * 16) + ")",
                    (
                        f"{key}/{frame}",
                        key,
                        frame,
                        secs,
                        *metrics,
                        json.dumps(x),
                        json.dumps(raw),
                    ),
                )
        for x in read(d / "drape.json")["rows"]:
            need(
                abs(x["arc_mm"] - 500) < 18
                and x["max_strain"] < 0.05
                and x["pin_error_mm"] < 0.2
                and x["last_change_mm"] < 0.1,
                "Unstable panel",
            )
            db.execute(
                "insert into cloth values(?,?,?,?,?,?,?)",
                (
                    x["id"],
                    x["span"],
                    x["drop"],
                    x["bend"],
                    x["sag_mm"],
                    x["max_strain"],
                    json.dumps(x["positions"]),
                ),
            )
    count = {
        k: db.execute("select count(*) from " + k).fetchone()[0]
        for k in (
            "source",
            "pose",
            "clip",
            "hand",
            "gesture",
            "light",
            "drawing",
            "cloth",
        )
    }
    count.update(
        capture_frames=db.execute("select sum(n) from clip").fetchone()[0],
        families=db.execute("select count(distinct family) from drawing").fetchone()[0],
        gesture_labels=dict(
            db.execute("select class,count(*) from gesture group by class")
        ),
        source_bytes=db.execute("select sum(bytes) from source").fetchone()[0],
    )
    need(
        db.execute("pragma integrity_check").fetchone() == ("ok",)
        and not list(db.execute("pragma foreign_key_check")),
        "SQLite integrity",
    )
    db.close()
    save(
        out / "catalog.json",
        dict(
            counts=count,
            drape=d.name,
            identity=SOURCE,
            scope="Study features only; no training or character pixels accepted from the library.",
            input=digest(LIB / "sources.json"),
            code=digest(__file__),
        ),
    )
    save(out / "inventory.json", source)
    seal(out)
    print("LIBRARY", out.name, verify(out), count)
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--drape", required=True)
    build(**vars(parser.parse_args()))
