"""Bundle a local-only index. Do not duplicate previews or distribute the bundle."""

from .chain import trace
from .catalog import get_cards
from ..common import save, read, new_run, seal, verify, digest, ROOT
from ..c_measure import need
from pathlib import Path
import json
import sys


def build(parent):
    chain = trace(parent, 7)
    pages, source = chain[1]
    lib = chain[6][0]
    r, proof = chain[7]
    panel = chain[2][1]
    need(
        digest(ROOT / "data/02d1/source/color.jpg") == proof["identity"]
        and digest(pages / "quality.png") == proof["quality"],
        "Anchor drift",
    )
    out = new_run("02dr-view")
    for k, region in panel["regions"].items():
        unit = source["items"][region["unit"]]
        region["heading"] = unit.get("heading", "")
        region["locator"] = unit.get("section") or str(unit["page"])
        need((pages / "preview" / region["file"]).is_file(), "Missing preview")
    keys = dict(source=pages.name, trial=r.name, lib=lib.name)
    data = dict(
        **keys,
        regions=panel["regions"],
        links=panel["links"],
        exercises=proof["tasks"],
        rows=get_cards(lib / "pilot.sqlite"),
        questions=[x["input"] for x in read(lib / "queries.json")],
    )
    (out / "info.js").write_text(
        "const db=" + json.dumps(data, ensure_ascii=True, separators=(",", ":")) + ";",
        encoding="utf8",
    )
    (out / "lookup.js").write_bytes((lib / "lookup.js").read_bytes())
    (out / "index.html").write_bytes(
        Path(__file__).with_name("reader.html").read_bytes()
    )
    save(
        out / "stages.json",
        {
            i: dict(
                run=f.name,
                hash=digest(f / "SHA256.json"),
                counts=meta.get("counts", {}),
            )
            for i, (f, meta) in chain.items()
        },
    )
    seal(out)
    print("VIEW", out.name, verify(out))


if __name__ == "__main__":
    build(sys.argv[1])
