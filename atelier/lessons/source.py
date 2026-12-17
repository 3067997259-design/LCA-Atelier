"""R1. Index a bounded list of physical PDF pages, EPUB spine items and flow blocks."""

import os
import re
import posixpath
import subprocess
import zipfile
import io
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from PIL import Image
from ..common import ROOT, new_run, digest, save, seal, verify
from ..c_measure import need

PAGES = {
    "P": [
        12,
        14,
        18,
        23,
        30,
        32,
        34,
        40,
        46,
        53,
        56,
        60,
        63,
        65,
        67,
        68,
        74,
        78,
        93,
        143,
    ],
    "C": [
        17,
        18,
        27,
        29,
        33,
        40,
        46,
        57,
        62,
        70,
        77,
        82,
        85,
        95,
        102,
        103,
        104,
        115,
        116,
        140,
        141,
        142,
        175,
        176,
        212,
        251,
        292,
    ],
    "D": [4, 22, 23, 53, 65, 81, 94, 106, 119, 134, 144],
}
BLOCKS = {
    "4": [4, 8, 10, 16, 18, 32],
    "5": [10, 12, 26, 32, 58, 60, 62],
    "6": [6, 10, 14],
}
SOURCES = {
    "P": "川口イッサ*400*.pdf",
    "C": "How to Draw Clothing*.pdf",
    "D": "ROUGH ARCHIVE*.epub",
    "K": "漫画创作必修课*.epub",
}


def locate(key):
    hits = list(ROOT.glob(SOURCES[key]))
    need(
        len(hits) == 1 and hits[0].resolve().parent == ROOT,
        "Missing or ambiguous " + key,
    )
    return hits[0]


def member(z, name, limit=8000000):
    name = posixpath.normpath(name)
    need(
        not name.startswith(("/", "..")) and "\\" not in name and ":" not in name,
        "Unsafe epub member",
    )
    item = z.getinfo(name)
    need(item.file_size <= limit, "Oversize resource")
    return z.read(item)


def xml(z, name):
    buf = member(z, name, 2500000)
    need(b"<!ENTITY" not in buf.upper(), "Unsafe XML")
    return ET.fromstring(buf)


def ep(z):
    base = xml(z, "META-INF/container.xml").find(".//{*}rootfile").get("full-path")
    root = xml(z, base)
    manifest = {
        q.get("id"): posixpath.normpath(
            posixpath.join(posixpath.dirname(base), q.get("href"))
        )
        for q in root.find("{*}manifest")
    }
    spine = [manifest[q.get("idref")] for q in root.find("{*}spine")]
    return spine, root.findtext(".//{*}title"), root.get("version")


def picture(z, section, src):
    path = posixpath.normpath(posixpath.join(posixpath.dirname(section), src))
    need(path.endswith((".jpg", ".png")), "Unsupported resource")
    return path, member(z, path)


def render(key, path, num):
    need(num in PAGES[key] and key in ("P", "C"), "Outside pilot")
    return subprocess.run(
        [
            "pdftoppm",
            "-singlefile",
            "-f",
            str(num),
            "-l",
            str(num),
            "-scale-to",
            "1150",
            "-png",
            str(path),
        ],
        check=True,
        capture_output=True,
        timeout=25,
    ).stdout


def pack(dest, raw, ident):
    with Image.open(io.BytesIO(raw)) as im:
        need(
            im.format in ("JPEG", "PNG") and im.width * im.height < 18000000,
            "Invalid preview",
        )
        im.verify()
    f = dest / (ident + (".png" if raw[:1] == b"\x89" else ".jpg"))
    f.write_bytes(raw)
    return dict(file=f.name, sha=digest(f), width=im.width, height=im.height)


def flow(z, section, idx, dirname):
    body = xml(z, section).find("{*}body")
    heading = ""
    previous = ""
    rows = {}
    for j, block in enumerate(body):
        if j not in idx:
            if any(x.tag.endswith(("}h2", "}h3")) for x in block.iter()):
                previous = "".join("".join(block.itertext()).split())
            continue
        heading = previous
        group = f"K{section[-1]}-{j:02d}"
        sequence = []
        for node in block.iter():
            tag = node.tag.split("}")[-1]
            if tag == "p":
                t = "".join("".join(node.itertext()).split())
                if t:
                    sequence.append(dict(kind="text", n=len(t), cue=t[:18]))
            if tag == "img":
                path, raw = picture(z, section, node.get("src"))
                ident = Path(path).stem
                if not re.fullmatch(r"image_\d+", ident):
                    continue
                sequence.append(
                    dict(
                        kind="fig",
                        source=path,
                        ref=ident[6:],
                        **pack(dirname, raw, ident),
                    )
                )
        need(any(x["kind"] == "fig" for x in sequence), "Empty block")
        rows[group] = dict(
            key="K", section=section, block=j, heading=heading, order=sequence
        )
    need(len(rows) == len(idx), "Out-of-range block")
    return rows


def extract(key, path, out):
    rows = {}
    info = dict(hash=digest(path), bytes=path.stat().st_size)
    if key in ("P", "C"):
        env = dict(os.environ, LC_ALL="C")
        raw = subprocess.run(
            ["pdfinfo", str(path)], capture_output=True, env=env, check=True, timeout=20
        ).stdout
        size = int(re.search(rb"Pages:\s+(\d+)", raw)[1])
        info.update(format="pdf", size=size)
        for num in PAGES[key]:
            need(num <= size, "PDF range")
            ident = f"{key}{num:03d}"
            rows[ident] = dict(
                key=key, page=num, **pack(out, render(key, path, num), ident)
            )
    else:
        with zipfile.ZipFile(path) as z:
            order, title, ver = ep(z)
            info.update(format="epub" + ver, size=len(order), title=title)
            if key == "D":
                for n in PAGES[key]:
                    sec = order[n - 1]
                    pic = xml(z, sec).find(".//{*}image")
                    ref = pic.get("{http://www.w3.org/1999/xlink}href")
                    name, data = picture(z, sec, ref)
                    ident = f"D{n:03d}"
                    rows[ident] = dict(
                        key=key,
                        page=n,
                        section=sec,
                        source=name,
                        **pack(out, data, ident),
                    )
            else:
                for chapter, idx in BLOCKS.items():
                    sec = next(x for x in order if x.endswith("/chapter" + chapter))
                    rows.update(flow(z, sec, idx, out))
    info["selected"] = len(rows)
    need(digest(path) == info["hash"], "Source changed")
    return rows, info


def build(benchmark):
    out = new_run("02dr1")
    preview = out / "preview"
    preview.mkdir()
    sources = {}
    items = {}
    for k in SOURCES:
        data, sources[k] = extract(k, locate(k), preview)
        items.update(data)
    src = Path(benchmark)
    with Image.open(src) as im:
        need(
            im.format == "PNG" and im.size == (1888, 2150),
            "Use the supplied front reference",
        )
    shutil.copyfile(src, out / "quality.png")
    need(digest(src) == digest(out / "quality.png"), "Reference changed")
    need(
        [sources[k]["selected"] for k in "PCDK"]
        == [len(v) for v in PAGES.values()] + [sum(map(len, BLOCKS.values()))],
        "scope",
    )
    save(
        out / "index.json",
        dict(
            sources=sources,
            items=items,
            quality=digest(src),
            protocol=digest(ROOT / "docs/02d-r-protocol.md"),
            code=digest(__file__),
        ),
    )
    seal(out)
    verify(out)
    print(
        "R1",
        out.name,
        {k: (v["size"], v["selected"]) for k, v in sources.items()},
        len(list(preview.iterdir())),
    )
    return out


if __name__ == "__main__":
    import sys

    build(sys.argv[1])
