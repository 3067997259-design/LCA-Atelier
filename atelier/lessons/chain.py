from pathlib import Path
from ..c_measure import need, evidence
from ..common import save, seal, verify, digest, read, new_run


def previous(name, stage):
    folder = evidence(name, "02dr" + str(stage))
    data = read(folder / ("index.json" if stage == 1 else "cards.json"))
    return folder, data


def finish(stage, src, payload, files=(), out=None):
    out = out or new_run("02dr" + str(stage))
    need("parent" not in payload, "Reserved key")
    save(
        out / "cards.json",
        dict(
            parent=src.name,
            upstream=digest(src / "SHA256.json"),
            code={Path(p).name: digest(p) for p in [__file__, *files]},
            **payload,
        ),
    )
    seal(out)
    n = verify(out)
    print("R" + str(stage), out.name, "verified", n, payload.get("counts"))
    return out


def trace(name, stage):
    steps = {}
    while stage:
        folder, item = previous(name, stage)
        if steps:
            need(
                steps[stage + 1][1]["upstream"] == digest(folder / "SHA256.json"),
                "Broken parent",
            )
        steps[stage] = (folder, item)
        name = item.get("parent")
        stage -= 1
    return steps
