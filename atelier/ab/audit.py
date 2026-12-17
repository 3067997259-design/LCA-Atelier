"""Independent checks of requests and artifacts, no Comfy service imports."""

from collections import Counter, defaultdict
import hashlib
import json

from PIL import Image

from ..common import verify, scoped, read, save, digest
from ..canvas import read_ora, render
from .session import WORK, FROZEN, check, manifest, utc, T0, END, CUTOFF
from .graphs import lookup, validate_fixed, graph_data, encode
from .ledger import journal, finished
from .plates import pixel_sha
from .tensors import sample_audit, report


def snapshots():
    rows = journal()
    census = defaultdict(list)
    for r in rows:
        if r.get("attempt"):
            census[r["attempt"]].append(r)
    return census


def accepted_attempt(key):
    record = finished()[key]
    rows = snapshots()[record["attempt"]]
    check(
        [r["phase"] for r in rows] == ["prepared", "debit", "accepted", "success"],
        "Lifecycle mismatch: " + key,
    )
    prep, budget, ok, result = rows
    folder = scoped(WORK / "attempts", prep["folder"])
    check(budget["sha"] == prep["sha"] and result["folder"] == prep["folder"], "Request consistency")
    base = folder / f"{key}.api.json"
    graph = read(base)
    data = dict(graph=graph, files=prep["files"], cache=prep["cache"])
    check(
        hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest() == budget["sha"], "Debit SHA"
    )
    for n, h in prep["cache"].items():
        name = graph[n]["inputs"]["conditioning_name"]
        check(digest(scoped(WORK / "cache/output", name)) == h, "Conditioning drift")
    check(digest(base) == read(folder / f"{key}.intent.json")["sha256"], "Graph intent")
    check(ok["prompt_id"] == read(folder / f"{key}.accepted.json")["prompt_id"], "Server receipt")
    events = read(folder / f"{key}.events.json")
    check(
        any(e["event"] == "execution_success" for e in events)
        and not any(e["event"] in {"execution_error", "execution_interrupted"} for e in events),
        "Not complete",
    )
    for name, h in prep["files"].items():
        check(digest(scoped(folder / "input", name)) == h, "Wrong submitted image")
    out = scoped(folder / "output", record["filename"])
    meta = read(folder / f"{key}.result.json")
    check(
        record["sha256"] == meta["sha256"] == digest(out) and meta["job"] == ok["prompt_id"],
        "Artifact mismatch",
    )
    if record["kind"] == "sample":
        job = lookup(key)
        validate_fixed(graph, job)
        check(
            [e["value"] for e in events if e["event"] == "progress" and e["node"] == "8"]
            == list(range(1, 26)),
            "Steps",
        )
        check(Image.open(out).size == (1024, 1024), "Dimensions")
        audit = sample_audit(folder, graph, WORK / "cache", record["filename"])
        check(json.loads(json.dumps(audit)) == meta["audit"], "Latent check failed")
        options = read(WORK / "recipes/locked.json")
        expected = [d[key] for d in [options["primary"], options["fallback_text"]] if key in d]
        expected.extend(v for k, v in options["fallback_no_maps"].items() if k[:-1] == key)
        check(graph in expected, "Unplanned graph")
    else:
        check(graph == encode(key), "Wrong encoding recipe")
        check(
            meta["fresh_encoding"] and json.loads(json.dumps(report(out))) == meta["tensors"],
            "Tensor drift",
        )
    return dict(
        id=key,
        kind=record["kind"],
        sha256=record["sha256"],
        folder=folder.name,
        seconds=meta["elapsed_s"],
        admission=budget["stamp"],
        bytes=out.stat().st_size,
    )


def review_ora(path):
    recipe = read(path.with_suffix(".ora.json"))
    check(digest(path) == recipe["file_sha256"], "Changed ORA")
    size, layers = read_ora(path)
    check(list(size) == recipe["size"], "Image size")
    for expected, item in zip(recipe["layers"], layers[::-1], strict=True):
        check(
            [item.x, item.y, item.x + item.image.width, item.y + item.image.height] == expected["box"],
            "Layer position",
        )
        check(
            expected["name"] == item.name
            and expected["visible"] == item.visible
            and expected["sha256"] == pixel_sha(item.image),
            "Changed layer",
        )
    check(
        pixel_sha(Image.open(path.with_suffix(".png")))
        == recipe["rgba_sha256"]
        == pixel_sha(render(size, layers)),
        "Render drift",
    )
    return dict(
        path=path.relative_to(WORK).as_posix(),
        layers=len(layers),
        image=recipe["rgba_sha256"],
        diff_pixels=0,
    )


def validate(stop=False):
    events = journal()
    check([r["stamp"] for r in events] == sorted(r["stamp"] for r in events), "Non-monotone clock")
    debits = [r for r in events if r["phase"] == "debit"]
    check(all(T0 <= r["stamp"] < CUTOFF for r in debits), "Late submission")
    check(len(debits) == len({r["attempt"] for r in debits}), "Duplicate attempt")
    workers = [r for r in events if r["phase"] == "worker"]
    closed = {r["folder"]: r for r in events if r["phase"] == "closed"}
    check(
        all(
            digest(scoped(WORK / "attempts", name) / "SHA256.json") == r["sha256"]
            for name, r in closed.items()
        ),
        "Changed attempt seals",
    )
    claims = [r for r in events if r["phase"] == "success"]
    check(len({r["key"] for r in claims}) == len(claims), "Duplicated receipt")
    done = [accepted_attempt(r["key"]) for r in claims]
    planned = {x["id"] for x in manifest()["jobs"]}
    sampled = Counter(r["key"] for r in debits if r["kind"] == "sample")
    enc = Counter(r["key"] for r in debits if r["kind"] == "encode")
    check(
        sum(sampled.values()) <= 32
        and sum(sampled.values()) - len(sampled) <= 2
        and set(sampled) <= planned,
        "Excess sampling",
    )
    check(all(i <= 2 for i in [*sampled.values(), *enc.values()]), "Repeated retry")
    skipped = [r for r in events if r["phase"] == "skip"]
    check(not (set(r["key"] for r in skipped) & set(finished())), "Skipped and completed same key")
    remaining = sorted(planned - set(sampled) - {r["key"] for r in skipped})
    check(read(WORK / "recipes/locked.json") == json.loads(json.dumps(graph_data())), "Graph drift")
    condition = read(FROZEN / "open.json")
    check(condition["original_start"] == T0 and condition["deadline"] == END, "Trial clock")
    seals = {folder.relative_to(WORK).as_posix(): verify(folder) for folder in [FROZEN, WORK / "recipes"]}
    oras = []
    if stop:
        check(not remaining and (WORK / "END").is_file(), "Open trial")
        check({w["folder"] for w in workers} == set(closed), "Service without closure")
        for w in workers:
            check(
                read(scoped(WORK / "attempts", w["folder"]) / "summary.json")["exitcode"] is not None,
                "Process did not exit",
            )
        for group in snapshots().values():
            if any(r["phase"] == "debit" for r in group):
                check(group[-1]["phase"] in {"success", "failure"}, "Unknown admission")
        for path in sorted(WORK.rglob("SHA256.json")):
            if path.parent == WORK:
                continue
            seals[path.parent.relative_to(WORK).as_posix()] = verify(path.parent)
        for path in sorted(WORK.rglob("*.ora")):
            oras.append(review_ora(path))
    return dict(
        at=utc(),
        comprehensive=stop,
        accepted=done,
        skipped=skipped,
        remaining=remaining,
        verified=seals,
        oras=oras,
        sampling=sum(sampled.values()),
        encoding=sum(enc.values()),
        workers=len(workers),
        closed=len(closed),
    )


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--final", action="store_true")
    opts = p.parse_args()
    info = validate(opts.final)
    print({k: (len(v) if isinstance(v, (dict, list)) else v) for k, v in info.items()})
    if opts.final:
        save(WORK / "audit.json", info)
