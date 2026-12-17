"""R6. Build a linked SQLite database. Node and the browser use the same offline selector."""

import json
import sqlite3
import sys
import subprocess
from pathlib import Path
from ..common import new_run, digest, save
from ..c_measure import need
from .chain import trace, finish

SCRIPT = Path(__file__).with_name("lookup.js")
TASKS = [
    "正面，双手抬手拢发，手指轻夹两侧发束，袖口收褶",
    "脸从正面半转，注意远眼、下巴和发饰的位置",
    "身体侧面坐在椅子上前倾托腮，脚底有支撑，检查屈膝处褶皱",
]
CHALLENGE = [
    "侧面坐在桌边用掌心撑下巴",
    "单腿站立抓住脚踝",
    "穿着水手服把头发别到耳后，手肘弯曲",
    "她坐在咖啡馆窗边，一手整理发丝，另一手握着马克杯",
    "诊断五官像贴纸的错误",
    "双脚站立还要单脚支撑",
    "握杯",
    "一只猫潜水",
    "背向观众站立叉腰",
    "盘腿坐在地上",
    "举起双臂到脑后",
    "侧光照进来形成袖子阴影",
    "转头露出远眼",
    "弯肘时灯笼袖怎么收口",
    "桌上放了一部手机",
]


def query(cards, queries, script=SCRIPT):
    payload = json.dumps(dict(cards=cards, queries=queries)).encode()
    raw = subprocess.run(
        ["node", str(script)],
        input=payload,
        check=True,
        timeout=10,
        capture_output=True,
    )
    return json.loads(raw.stdout)


def assert_results(results, cards):
    lookup = {c["id"]: c for c in cards}

    def ids(n, title):
        return [
            h["id"]
            for g in results[n]["groups"]
            if g["title"] == title
            for h in g["hits"]
        ]

    for res in results:
        for g in res["groups"]:
            for h in g["hits"]:
                need(
                    bool(lookup[h["id"]].get("negative")) == (g["title"] == "反例诊断"),
                    "Polarity",
                )
    for n, g, expected in (
        (0, "手指夹持", "K29"),
        (0, "收袖图例", "C06"),
        (1, "转面构造", "K05"),
        (1, "造型观察", "D20"),
        (2, "身体姿态", "P065-3"),
        (2, "屈膝衣褶", "C10"),
        (3, "身体姿态", "P065-3"),
        (4, "身体姿态", "P032-3"),
        (5, "肘内压缩", "C02"),
        (7, "反例诊断", "K04"),
        (11, "身体姿态", "P040-2"),
        (13, "抬臂受力", "C16"),
        (15, "转面构造", "K05"),
        (16, "收袖图例", "C06"),
    ):
        need(expected in ids(n, g), f"No {expected} in {g} for {n}")
    need(
        "杯把与手指接触" in results[6]["missing"]
        and all(ids(6, t) for t in ("身体姿态", "手指夹持", "光照类比", "抬臂受力")),
        "Compound request",
    )
    need(
        all(results[n]["missing"] and not results[n]["groups"] for n in (8, 9, 10, 17)),
        "Abstain",
    )
    need(
        all("盘腿" in lookup[i]["action"] for i in ids(12, "身体姿态"))
        and ids(12, "身体姿态"),
        "Sitting",
    )
    need(
        "指定光位的实景标定" in results[14]["missing"] and ids(14, "光照类比"),
        "Lighting",
    )


def get_cards(dbfile):
    db = sqlite3.connect(dbfile.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        return [
            json.loads(s) for (s,) in db.execute("select body from card order by id")
        ]
    finally:
        db.close()


def build(parent):
    steps = trace(parent, 5)
    layout = steps[2][1]
    cards = sum((steps[i][1]["cards"] for i in (3, 4, 5)), [])
    out = new_run("02dr6")
    file = out / "pilot.sqlite"
    db = sqlite3.connect(file)
    try:
        db.executescript("""
        pragma foreign_keys=on;
        create table book(id text primary key, hash text, total integer, sampled integer);
        create table unit(id text primary key, book text references book, locator text);
        create table region(id text primary key, unit text references unit, role text, bounds text, file text);
        create table edge(src text references region, label text, dst text references region);
        create table card(id text primary key, kind text, diagnostic integer, body text);
        create table evidence(id text references card, region text references region, seq integer,primary key(id,region));
        create table flow(unit text references unit, seq int, kind text, payload text,primary key(unit,seq));
        create index by_role on card(kind,diagnostic);
        create index by_region on evidence(region);
        """)

        def js(row):
            return json.dumps(row, ensure_ascii=False)

        with db:
            for k, x in steps[1][1]["sources"].items():
                db.execute(
                    "insert into book values(?,?,?,?)",
                    (k, x["hash"], x["size"], x["selected"]),
                )
            for k, x in steps[1][1]["items"].items():
                db.execute(
                    "insert into unit values(?,?,?)",
                    (k, x["key"], js({j: v for j, v in x.items() if j != "order"})),
                )
                for seq, p in enumerate(x.get("order", [])):
                    db.execute(
                        "insert into flow values(?,?,?,?)", (k, seq, p["kind"], js(p))
                    )
            for k, x in layout["regions"].items():
                db.execute(
                    "insert into region values(?,?,?,?,?)",
                    (k, x["unit"], x["role"], js(x["box"]), x["file"]),
                )
            db.executemany("insert into edge values(?,?,?)", layout["links"])
            for c in cards:
                db.execute(
                    "insert into card values(?,?,?,?)",
                    (c["id"], c["kind"], int(c.get("negative", False)), js(c)),
                )
                db.executemany(
                    "insert into evidence values(?,?,?)",
                    [(c["id"], ref, i) for i, ref in enumerate(c["refs"])],
                )
        need(
            not list(db.execute("pragma foreign_key_check"))
            and db.execute("pragma integrity_check").fetchone() == ("ok",),
            "Database integrity",
        )
    finally:
        db.close()
    rows = get_cards(file)
    need(sorted(cards, key=lambda x: x["id"]) == rows, "Round trip")
    saved = out / "lookup.js"
    saved.write_bytes(SCRIPT.read_bytes())
    results = query(rows, TASKS + CHALLENGE, saved)
    assert_results(results, rows)
    save(out / "queries.json", results)
    return finish(
        6,
        steps[5][0],
        dict(counts=dict(cards=len(rows), cases=len(results)), engine=digest(saved)),
        [__file__, SCRIPT],
        out,
    )


if __name__ == "__main__":
    if len(sys.argv) == 2:
        build(sys.argv[1])
    else:
        folder = trace(sys.argv[1], 6)[6][0]
        print(
            json.dumps(
                query(
                    get_cards(folder / "pilot.sqlite"),
                    sys.argv[2:],
                    folder / "lookup.js",
                ),
                ensure_ascii=False,
                indent=2,
            )
        )
