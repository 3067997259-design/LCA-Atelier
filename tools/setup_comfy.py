"""Explicit local installation. Download only pinned public software and small MIT VAE files."""

import hashlib
import io
import json
import shutil
import urllib.request
import zipfile
from pathlib import Path

DIR = Path(__file__).resolve().parents[1] / ".local"
REV = "96489a738aa2b10cf8505d63348543d5d9e0595a"
TAE = "fdbae2df989db95761f482efb8977e1182fb68d2"
LOCK = Path(__file__).with_name("source-lock.json")


def fetch(url, limit, sha=None):
    with urllib.request.urlopen(url, timeout=60) as response:
        data = response.read(limit + 1)
    if len(data) > limit or (sha and hashlib.sha256(data).hexdigest() != sha):
        raise ValueError("Size or hash mismatch: " + url)
    return data


def setup():
    DIR.mkdir(exist_ok=True)
    lock = json.loads(LOCK.read_text()) if LOCK.is_file() else {}
    if shutil.disk_usage(DIR).free < 1200_000_000:
        raise RuntimeError("Insufficient disk headroom")
    repo = DIR / "comfy"
    if not repo.exists():
        data = fetch(
            f"https://codeload.github.com/Comfy-Org/ComfyUI/zip/{REV}",
            75_000_000,
            lock.get("archive"),
        )
        lock["archive"] = hashlib.sha256(data).hexdigest()
        prefix = "ComfyUI-" + REV
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > 250_000_000:
                raise ValueError("Large source archive")
            for i in z.infolist():
                if not (DIR / i.filename).resolve().is_relative_to((DIR / prefix).resolve()):
                    raise ValueError("Unexpected source member")
            z.extractall(DIR)
        (DIR / prefix).rename(repo)
        (repo / ".atelier-revision").write_text(REV)
        print("ComfyUI archive SHA256", lock["archive"], flush=True)
        (DIR / "archive.sha256").write_text(lock["archive"])
    if (repo / ".atelier-revision").read_text() != REV:
        raise ValueError("Existing server is not pinned")
    lock["archive"] = (DIR / "archive.sha256").read_text()
    dst = repo / "models/vae_approx"
    dst.mkdir(exist_ok=True, parents=True)
    for vae in ["taesd", "taesdxl"]:
        for component in ["encoder", "decoder"]:
            name = f"{vae}_{component}.pth"
            path = dst / name
            if not path.exists():
                data = fetch(
                    f"https://raw.githubusercontent.com/madebyollin/taesd/{TAE}/{name}",
                    14_000_000,
                    lock.get(name),
                )
                with path.open("xb") as out:
                    out.write(data)
            sha = hashlib.sha256(path.read_bytes()).hexdigest()
            if sha != lock.get(name, sha):
                raise ValueError("VAE hash mismatch")
            lock[name] = sha
            print(name, sha, flush=True)
    if not LOCK.exists():
        LOCK.write_text(json.dumps(lock, indent=2) + "\n")
    elif json.loads(LOCK.read_text()) != lock:
        raise ValueError("Unexpected software revision")


if __name__ == "__main__":
    setup()
