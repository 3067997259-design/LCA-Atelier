"""R2. Source-linked rectangles and text flow. Reader annotations, never image masks."""

import sys
from PIL import Image
from collections import Counter
from . import regions
from .chain import previous, finish
from ..c_measure import need

SERIES = ((102, 103, 104), (115, 116), (140, 141, 142), (175, 176))
NEG = {"036", "037", "051"}


def box(row):
    x, y, u, v = row
    need(0 <= x < u <= 100 and 0 <= y < v <= 100, "Region outside page")
    return [x, y, u, v]


def build(parent):
    source, idx = previous(parent, 1)
    entries = {}
    flow = {}
    links = []
    for k, record in idx["items"].items():
        kind = record["key"]
        if kind == "K":
            seq = []
            for i, node in enumerate(record["order"]):
                if node["kind"] == "text":
                    seq.append(dict(cue=node["cue"], i=i))
                    continue
                ident = "I" + node["ref"]
                need(ident not in entries, "Nonunique asset")
                entries[ident] = dict(
                    unit=k,
                    role="反例" if node["ref"] in NEG else "插图",
                    i=i,
                    box=box([0, 0, 100, 100]),
                    file=node["file"],
                )
                seq.append(dict(id=ident, i=i))
            flow[k] = seq
            continue
        n = record["page"]
        if kind == "C":
            windows = regions.CLOTH[n]
        elif kind == "D":
            windows = [("设计", *b) for b in regions.DESIGNS[n]]
        else:
            windows = [("姿势", *b) for b in regions.POSES[n]]
            if n in regions.COMPANIONS:
                windows.append(("着装示例", *regions.COMPANIONS[n]))
        with Image.open(source / "preview" / record["file"]) as im:
            gray = im.convert("L")
            for j, (role, *rect) in enumerate(windows, 1):
                ident = k + "-" + str(j)
                bx = box(rect)
                pixels = [round(n0 * gray.size[i % 2] / 100) for i, n0 in enumerate(bx)]
                section = gray.crop(pixels)
                hist = section.histogram()
                ink = sum(hist[:211]) / (section.width * section.height)
                need(ink > 0.001, ident + " blank")
                entries[ident] = dict(
                    unit=k, role=role, box=bx, file=record["file"], ink=round(ink, 6)
                )
                if j > 1 and role in ("放大", "分解", "着装示例", "受力"):
                    links.append([ident, role, k + "-1"])
    for pages in SERIES:
        for a, b in zip(pages, pages[1:]):
            links.append([f"C{a:03d}-1", "同案后续", f"C{b:03d}-1"])
    need(all(x in entries and y in entries for x, _, y in links), "Dangling region")
    need(len([x for x in entries if x.startswith("P032-")]) == 3, "Pose split")
    need(
        [x["id"] for x in flow["K4-04"] if "id" in x]
        == ["I%03d" % j for j in range(33, 41)],
        "Flow order",
    )
    need(all(entries["I" + n]["role"] == "反例" for n in NEG), "Negatives")
    counts = dict(Counter(v["role"] for v in entries.values()))
    return finish(
        2,
        source,
        dict(regions=entries, flow=flow, links=links, counts=counts),
        [__file__, regions.__file__],
    )


if __name__ == "__main__":
    build(sys.argv[1])
