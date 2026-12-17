"""An explicit, bounded download list. No credentials, search crawls, or archive extraction."""

import json
import hashlib
import urllib.request
import concurrent.futures
import os
import time
from pathlib import Path
from ..common import ROOT, digest, read

LIB = ROOT / "data/02d1"
RAW = LIB / "source"
GH = "https://raw.githubusercontent.com/"
CMU = "09a07f54f3bbb58797325f009282d0b2048a2871"
MS = "7b3b118410acc57ce65d374361cf8d811d955e6a"
GEST = "0e737bb8c45ea03f6fafb1f5dbfe9246c34a8003"
RIG = "una-dinosauria/cmu-mocap"
KIT = "microsoft/MixedRealityToolkit-Unity"
CSV = "kinivi/hand-gesture-recognition-mediapipe"
OG = "https://opengameart.org/"
BOOK = "https://hj-gihousho.com/download/10633"
MOTION = {
    8: [1, 3, 6, 9],
    13: [1, 3, 4, 5, 6, 7, 8, 9, 10, 12, 14, 20, 23, 26, 27, 35],
    14: [4, 5, 10, 13, 15, 17, 21, 24, 27, 29, 30, 31, 37],
    26: [9],
    69: [68, 69, 70, 71, 72, 73, 74, 75],
    70: [1, 3, 7, 10],
    79: [
        5,
        6,
        12,
        13,
        14,
        15,
        16,
        17,
        19,
        20,
        21,
        23,
        24,
        25,
        27,
        28,
        31,
        36,
        37,
        38,
        40,
        41,
        42,
        43,
        44,
        55,
        68,
        69,
        70,
        71,
        72,
        73,
        74,
        75,
        79,
        80,
        81,
        84,
        85,
        90,
    ],
    81: [1, 2, 4, 18],
    82: [8, 9, 10, 11, 12, 14, 15],
    83: [27, 36, 37, 39],
}
PLATES = [
    (
        "kuudere.zip",
        "kuudere_lisadikaprio.zip",
        "kuudere-visual-novel-sprite",
        "LisadiKaprio",
        "CC-BY-4.0",
    ),
    (
        "codel.zip",
        "Codel%20sprite.zip",
        "codel-visual-novel-sprite",
        "LisadiKaprio",
        "CC-BY-4.0",
    ),
    (
        "novel.zip",
        "character_5.zip",
        "visual-novel-character-sprite",
        "FALLiNG_AiR",
        "CC0",
    ),
    (
        "school.png",
        "199_1.png",
        "girl-sprite-for-visual-novels",
        "Frances Calceta",
        "CC-BY-3.0",
    ),
    (
        "school2.png",
        "194.png",
        "girl-sprite-for-visual-novels",
        "Frances Calceta",
        "CC-BY-3.0",
    ),
    (
        "views.png",
        "Clothed-Proportionate-Female-Raster-Version.png",
        "proportionate-turn-around-clothed-female-raster-version",
        "Technopeasant",
        "CC0",
    ),
]
LIGHTS = [
    "kiara_1_dawn",
    "venice_sunset",
    "studio_small_08",
    "studio_small_09",
    "photo_studio_01",
    "sunflowers_puresky",
    "dikhololo_night",
    "lebombo",
    "royal_esplanade",
    "spruit_sunrise",
    "industrial_sunset_02",
    "forest_slope",
    "autumn_forest_04",
    "abandoned_greenhouse",
    "kloppenheim_06_puresky",
    "small_empty_room_1",
]


def cache(name, url, git=None, limit=50_000_000):
    path = RAW / name

    def valid(b):
        if not b or len(b) > limit or b.lstrip()[:5].lower() in [b"<html", b"<!doc"]:
            raise ValueError("unexpected body")
        if git and (
            hashlib.sha1(("blob %d" % len(b)).encode() + bytes([0]) + b).hexdigest()
            != git
        ):
            raise ValueError("unexpected git blob")
        if path.suffix == ".zip" and not b.startswith(b"PK"):
            raise ValueError("not zip")
        if path.suffix == ".hdr" and not b.startswith(b"#?"):
            raise ValueError("not HDR")
        if path.suffix == ".png" and b[1:4] != b"PNG":
            raise ValueError("not PNG")

    if path.is_file():
        valid(path.read_bytes())
        return path
    for i in range(3):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "Atelier-reference-pilot/1.0 (local illustration study)"
                },
            )
            with urllib.request.urlopen(req, timeout=48) as f:
                if not f.geturl().startswith("https://"):
                    raise ValueError("redirect")
                data = f.read(limit + 1)
            valid(data)
            with path.open("xb") as f:
                f.write(data)
            return path
        except (OSError, ValueError):
            if i == 2:
                raise
            time.sleep(2 + i * 2)


def sources():
    if not (RAW / "tree.json").exists():
        tree = read(
            cache(
                "cmu-tree-raw.json",
                f"https://api.github.com/repos/{RIG}/git/trees/{CMU}?recursive=1",
            )
        )
        (RAW / "tree.json").write_text(
            json.dumps(
                [
                    dict(path=i["path"], size=i["size"], sha=i["sha"])
                    for i in tree["tree"]
                    if i["path"].endswith(".bvh")
                ]
            )
        )
    if not (RAW / "mrtk.json").exists():
        tree = read(
            cache(
                "hand-tree-raw.json",
                f"https://api.github.com/repos/{KIT}/git/trees/{MS}?recursive=1",
            )
        )
        (RAW / "mrtk.json").write_text(
            json.dumps(
                dict(
                    sha=MS,
                    files=[
                        i
                        for i in tree["tree"]
                        if "/ArticulatedHandPoses/" in i["path"]
                        and i["path"].endswith(".json")
                    ],
                )
            )
        )

    def asset(file, url, domain, owner, terms, page, git=None):
        return dict(
            file=file,
            url=url,
            domain=domain,
            credit=owner,
            terms=terms,
            page=page,
            git=git,
        )

    for name, remote, slug, who, terms in PLATES:
        yield asset(
            name,
            OG + "sites/default/files/" + remote,
            "illustration",
            who,
            terms,
            OG + "content/" + slug,
        )
    for fn in ["keypoint.csv", "keypoint_classifier_label.csv", "LICENSE"]:
        yield asset(
            "gesture-" + fn,
            GH
            + CSV
            + "/"
            + GEST
            + "/"
            + ("model/keypoint_classifier/" if fn != "LICENSE" else "")
            + fn,
            "gesture",
            "Kazuhito Takahashi / Nikita Kiselov",
            "Apache-2.0",
            "https://github.com/" + CSV,
        )
    yield asset(
        "mrtk-license.md",
        GH + KIT + "/" + MS + "/LICENSE.md",
        "hand",
        "Microsoft",
        "MIT",
        "https://github.com/" + KIT,
    )
    for row in read(RAW / "mrtk.json")["files"]:
        yield asset(
            Path(row["path"]).name,
            GH + KIT + "/" + MS + "/" + row["path"],
            "hand",
            "Microsoft",
            "MIT",
            "https://github.com/" + KIT,
            row["sha"],
        )
    for key in LIGHTS:
        yield asset(
            key + ".hdr",
            "https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/1k/" + key + "_1k.hdr",
            "light",
            "Poly Haven / " + key,
            "CC0",
            "https://polyhaven.com/a/" + key,
        )
    for name in ("cmu-mocap-index-text.txt", "READMEFIRST.txt"):
        yield asset(
            name,
            GH + RIG + "/" + CMU + "/" + name,
            "info",
            "CMU Graphics Lab, B. Hahne / cgspeed",
            "index; retain locally",
            "https://github.com/" + RIG,
        )
    wanted = {f"{s:02}_{t:02}.bvh" for s, items in MOTION.items() for t in items}
    for row in read(RAW / "tree.json"):
        name = Path(row["path"]).name
        if name in wanted:
            yield asset(
                name,
                GH + RIG + "/" + CMU + "/" + row["path"],
                "body",
                "CMU Graphics Lab, NSF 0196217 / B. Hahne (BVH)",
                "CMU free motions; local use, do not resell",
                "https://mocap.cs.cmu.edu/",
                row["sha"],
            )


def download():
    RAW.mkdir(exist_ok=True, parents=True)
    items = list(sources())
    assert len({t["file"] for t in items}) == len(items)

    def acquire(a):
        try:
            path = cache(a["file"], a["url"], a["git"])
            return dict(a, sha256=digest(path), bytes=path.stat().st_size)
        except Exception as e:
            print("Unavailable", a["file"], str(e)[:93], flush=True)
            return dict(a, error=type(e).__name__)

    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        rows = list(pool.map(acquire, items))
    good = [x for x in rows if "bytes" in x]
    tmp = LIB / "sources.new"
    tmp.write_text(json.dumps(rows, indent=2), encoding="utf8")
    os.replace(tmp, LIB / "sources.json")
    print("Sources", len(good), len(rows), sum(x["bytes"] for x in good))


if __name__ == "__main__":
    download()
