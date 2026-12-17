"""Single-file inspection card: renders annotations in memory only, no edited rasters."""

import argparse
import base64
import json
import shutil
from pathlib import Path
from ..common import verify
from .session import WORK, read, check, scoped, digest, save, utc, seal

WEB = Path(__file__).parent / "web"


def run(name):
    root = WORK / "revision-test/strokes-01"
    verify(root)
    report = read(root / "report.json")
    data = report["views"]
    d = scoped(WORK / "revision-test", name)
    d.mkdir(exist_ok=False)
    for v in data.values():
        p = scoped(WORK, v["src"])
        check(digest(p) == v["sha"], "Wrong source")
        v["data"] = "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode("ascii")
    check([data[k]["proposed"] for k in ("desk", "front")] == [19, 27], "Different test")
    html = (WEB / "strokes.html").read_text(encoding="utf8")
    code = (WEB / "strokes.js").read_text(encoding="utf8")
    out = html.replace("@@DATA@@", json.dumps(data, separators=(",", ":")).replace("<", r"\u003c")).replace(
        "@@CODE@@", code
    )
    with (d / "inspect.html").open("x", encoding="utf8", newline="\n") as f:
        f.write(out)
    save(
        d / "manifest.json",
        dict(at=utc(), report=digest(root / "report.json"), page=digest(d / "inspect.html")),
    )
    shutil.copyfile(__file__, d / "source.py")
    seal(d)
    print(d, digest(d / "inspect.html"))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("tag")
    run(p.parse_args().tag)
