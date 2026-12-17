import json
import os

from .common import ROOT, new_run, read, save, seal, verify


def review(args):
    for run in [args.demo, args.comfy, args.catalog, args.archive, args.recipes]:
        verify(run)
    folder = new_run("review")

    def url(path):
        return os.path.relpath(path, folder).replace("\\", "/")

    demo = args.demo
    patch = next(
        r for r in read(demo / "replays.json") if r["case"]["id"] == "desk-writing_calm__look-up"
    )
    inputs = {key: getattr(args, key) for key in ("catalog", "demo", "comfy", "archive", "recipes")}
    native = read(demo / "krita.json")
    info = read(args.comfy / "report.json")
    stats = read(args.catalog / "summary.json")
    a = read(args.archive / "archive.json")
    rows = [case for case in a["cases"] if "outside_d1_mask" in case]
    models = info["models"]
    data = dict(
        demo=url(demo),
        comfy=url(args.comfy),
        models=models,
        patch=patch,
        native=native,
        catalog=stats,
        archive=rows,
        recipes=len(read(args.recipes / "plan.json")),
    )
    html = (ROOT / "atelier/review.html").read_text(encoding="utf8")
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False).replace("<", r"\u003c")
    (folder / "index.html").write_text(html.replace("/*PAYLOAD*/", payload), encoding="utf8")
    save(folder / "inputs.json", {name: url(path) for name, path in inputs.items()})
    seal(folder)
    print(folder / "index.html")
    return folder
