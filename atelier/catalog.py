"""Read-only, allow-listed art discovery. Nothing here promotes training data."""

import json
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from PIL import Image

from .common import TAOZI, digest, new_run, read, save, scoped, seal

ART = "src/renderer/src/assets"
SHEET = "9b66353021a6d872d2efc740011940fd1bceecbb07c5e43553a885a22a9f51b2"
IMAGE = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
PARTITIONS = {
    "desk-writing": "dev",
    "desk-computer": "validation",
    "facing-user": "test",
    "sleeping": "validation",
    "empty": "dev",
    "cafe": "test",
    "bookstore": "dev",
    "swing": "validation",
    "coast": "dev",
    "mini": "reference",
    "design": "reference",
}


def family(path):
    short = path.split(TAOZI + "/")[-1]
    if path.startswith("art/design-sheet/"):
        return "design"
    if not path.startswith(TAOZI + "/"):
        return "unresolved"
    if short.startswith("team/"):
        return "mini"
    return next(
        (k for k in PARTITIONS if Path(short).stem.startswith(k) or (".place." + k + ".") in short),
        "unresolved",
    )


def partition(rows):
    # All copies of a hash remain on one side. Quarantine ambiguous lineage.
    related = defaultdict(set)
    for row in rows:
        if row["family"] != "unresolved":
            related[row["sha256"]].add(row["family"])
    bad = {f for items in related.values() if len(items) > 1 for f in items}
    for row in rows:
        f = row["family"]
        row["split"] = PARTITIONS.get(f, "quarantine") if f not in bad else "quarantine"
        if row["state"] not in ("adopted", "manifest", "identity") or row["path"].endswith(".webm"):
            row["split"] = "quarantine"
    for key in ("sha256", "family"):
        splits = defaultdict(set)
        for r in rows:
            if r["split"] != "quarantine":
                splits[r[key]].add(r["split"])
        if any(len(groups) > 1 for groups in splits.values()):
            raise ValueError("Cross-split leakage")


def records(lca):
    t = lca / TAOZI
    claims = defaultdict(list)
    for name in ["retouch-adopted", "retouch-round2-adopted", "retouch-deltas-adopted"]:
        for d in read(lca / "art" / (name + ".json"))["assets"]:
            if d.get("previous", {}).get("sha256"):
                previous = d["previous"]
                claims[d["runtime"]].insert(
                    0, (name + "-previous", previous["sha256"].lower(), previous.get("source", ""))
                )
            claims[d["runtime"]].append(
                (name, d.get("runtimeSha256", d.get("sha256")).lower(), d["source"])
            )
    active = set()
    for mf in sorted(t.rglob("manifest.json")):
        doc = read(scoped(t, mf))
        if mf.parent.name == "team":
            active = set(doc["activeSprites"] + doc["activeProps"])
        for group in ("assets", "souvenirs", "layers"):
            for d in doc.get(group, []):
                key = scoped(lca / ART, mf.parent / d["runtime"]).relative_to(lca).as_posix()
                # Legacy moments manifest points one level short. Verify the actual icon by hash.
                if key == ART + "/character/ui/mail.png" and mf.parent.name == "moments":
                    key = ART + "/ui/mail.png"
                claims[key].append(
                    (mf.relative_to(lca).as_posix(), d["sha256"].lower(), d.get("from", ""))
                )
    return claims, active


def patches(lca):
    t = lca / TAOZI
    cases = []
    for spec in read(t / "deltas/manifest.json")["patches"]:
        base = scoped(t / "approved", spec["baseKey"] + ".png")
        patch = scoped(t, t / spec["runtime"])
        x, y, w, h = spec["rect"]
        with Image.open(base) as i, Image.open(patch) as j:
            if (
                list(i.size) != spec["canvas"]
                or (w, h) != j.size
                or min(x, y) < 0
                or x + w > i.width
                or y + h > i.height
            ):
                raise ValueError("Patch bounds")
            changed = int(
                (
                    np.asarray(i.crop((x, y, x + w, y + h)).convert("RGB"))
                    != np.asarray(j.convert("RGB"))
                )
                .any(axis=2)
                .sum()
            )
        if (
            digest(patch) != spec["runtimeSha256"].lower()
            or changed != spec["changedPixels"]
            or not changed
        ):
            raise ValueError("Patch provenance mismatch: " + spec["id"])
        cases.append(
            dict(
                id=spec["id"],
                base=base.relative_to(lca).as_posix(),
                patch=patch.relative_to(lca).as_posix(),
                base_sha256=digest(base),
                patch_sha256=digest(patch),
                rect=spec["rect"],
                pixels=changed,
                role="known-answer engineering replay",
            )
        )
    return cases


def scan(lca, gen=None):
    lca = lca.resolve()
    claims, active = records(lca)
    rows = []
    roots = [
        ("runtime", ART),
        ("design", "art/design-sheet"),
        ("candidate", "art/retouch"),
        ("film", "art/film-frozen"),
    ]
    for kind, sub in roots + ([("generation", "external-gen")] if gen else []):
        root = gen.resolve() if kind == "generation" else scoped(lca, sub)
        for p in sorted(root.rglob("*")):
            if p.suffix.lower() not in IMAGE | {".webm"} or not p.is_file() or p.is_symlink():
                continue
            scoped(root, p)
            rel = sub + "/" + p.relative_to(root).as_posix()
            expected = claims.get(rel, [])
            sha = digest(p)
            state = "unverified" if kind == "runtime" else kind
            if expected:
                if sha != expected[-1][1]:
                    raise ValueError("Latest manifest conflicts: " + rel)
                state = "adopted" if expected[-1][0].startswith("retouch-") else "manifest"
                if "/team/" in rel and p.name not in active and p.stem != "room-day":
                    state = "legacy-sprite"
            if rel == "art/design-sheet/design-sheet-v2.webp":
                if sha != SHEET:
                    raise ValueError("Review identity baseline before changing hash")
                state = "identity"
            elif rel.startswith("art/design-sheet/"):
                state = "historical"
            w = h = 0
            if p.suffix.lower() in IMAGE:
                with Image.open(p) as img:
                    w, h = img.size
            rows.append(
                dict(
                    path=rel,
                    sha256=sha,
                    kind=kind,
                    state=state,
                    width=w,
                    height=h,
                    family=family(rel),
                    size=p.stat().st_size,
                )
            )
    index = {r["path"]: r for r in rows}
    missing = set(claims) - set(index)
    if missing:
        raise ValueError("Missing manifest targets: " + str(sorted(missing)))
    partition(rows)
    return rows, claims


def catalog(args):
    lca = args.lca.resolve()
    folder = new_run("catalog")
    rows, claims = scan(lca, args.gen)
    cases = patches(lca)
    bypath = {r["path"]: r for r in rows}
    for case in cases:
        if bypath[case["base"]]["split"] != bypath[case["patch"]]["split"]:
            raise ValueError("Unpaired delta")
    log = (lca / "art/gen-log.jsonl").read_text(encoding="utf-8-sig").splitlines()
    known = {r["sha256"] for r in rows}
    logs = []
    for no, line in enumerate(log, 1):
        data = json.loads(line)
        sha = (data.get("sha256") or "").lower()
        logs.append((no, sha, data.get("model"), sha in known, bool(data.get("prompt"))))
    history = []
    for path, items in claims.items():
        for i, (record, sha, src) in enumerate(items):
            history.append(
                (
                    path,
                    record,
                    sha,
                    sha == bypath[path]["sha256"],
                    i == len(items) - 1,
                    Path(src).name if src else None,
                )
            )
    db = sqlite3.connect(folder / "assets.sqlite")
    with db:
        db.executescript("""
        CREATE TABLE assets (path TEXT PRIMARY KEY,sha256 TEXT,kind TEXT,state TEXT,
            width INT,height INT,family TEXT,size INT,split TEXT);
        CREATE INDEX by_hash ON assets(sha256);
        CREATE VIEW duplicates AS SELECT sha256,count(*) copies FROM assets GROUP BY sha256 HAVING count(*)>1;
        CREATE TABLE provenance (path TEXT,record TEXT,expected_hash TEXT,matches_now INT,latest INT,source_name TEXT);
        CREATE TABLE generation (line INT PRIMARY KEY,sha256 TEXT,model TEXT,matched INT,has_prompt INT);
        """)
        db.executemany(
            "INSERT INTO assets VALUES (:path,:sha256,:kind,:state,:width,:height,:family,:size,:split)",
            rows,
        )
        db.executemany("INSERT INTO provenance VALUES (?,?,?,?,?,?)", history)
        db.executemany("INSERT INTO generation VALUES (?,?,?,?,?)", logs)
    db.close()
    summary = dict(
        rows=len(rows),
        hashes=len(known),
        by_kind=Counter(r["kind"] for r in rows),
        states=Counter(r["state"] for r in rows),
        splits=Counter(r["split"] for r in rows),
        manifest_targets=len(claims),
        claims=len(history),
        superseded=sum(not c[3] for c in history),
        logs=len(logs),
        matched_logs=sum(c[3] for c in logs),
        patches=len(cases),
        log_sha256=digest(lca / "art/gen-log.jsonl"),
        training_allowed=False,
    )
    save(folder / "cases.json", cases)
    save(folder / "summary.json", summary)
    seal(folder)
    print(folder, summary)
    return folder
