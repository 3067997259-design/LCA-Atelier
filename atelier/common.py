import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
RUNS = ROOT / "runs"
TAOZI = "src/renderer/src/assets/character/taozi"


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, data):
    with Path(path).open("x", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


def new_run(kind):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = RUNS / (stamp + "-" + kind + "-" + uuid.uuid4().hex[:10])
    dest.mkdir(parents=True, exist_ok=False)
    return dest


def scoped(parent, path):
    parent = Path(parent).resolve()
    result = (parent / path).resolve()
    if not result.is_relative_to(parent):
        raise ValueError("Input path leaves its declared root")
    return result


def seal(folder):
    save(
        folder / "SHA256.json",
        {
            p.relative_to(folder).as_posix(): digest(p)
            for p in sorted(folder.rglob("*"))
            if p.is_file()
        },
    )


def verify(folder):
    manifest = read(folder / "SHA256.json")
    paths = {x.relative_to(folder).as_posix() for x in folder.rglob("*") if x.is_file()}
    if paths != set(manifest) | {"SHA256.json"}:
        raise ValueError("File list changed since run was sealed")
    for path, expected in manifest.items():
        if digest(scoped(folder, path)) != expected:
            raise ValueError("File changed: " + path)
    return len(manifest)
