import platform
import shutil
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

from .common import LOCAL, ROOT, TAOZI, digest, new_run, save, seal


def doctor(args):
    report = {
        "os": platform.system(),
        "arch": platform.machine(),
        "python": sys.version.split()[0],
        "packages": {name: version(name) for name in ("Pillow", "numpy", "defusedxml")},
        "disk_free_bytes": shutil.disk_usage(ROOT).free,
        "lca_sheet": digest(args.lca / "art/design-sheet/design-sheet-v2.webp"),
        "lca_runtime": (args.lca / TAOZI).is_dir(),
        "krita_exe": args.krita.is_file(),
        "comfy": (LOCAL / "comfy/main.py").is_file(),
        "network_model_calls": 0,
        "training": False,
    }
    if shutil.which("nvidia-smi"):
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
            text=True,
            capture_output=True,
            timeout=10,
        )
        report["gpu"] = r.stdout.strip() if r.returncode == 0 else None
    folder = new_run("environment")
    save(folder / "environment.json", report)
    seal(folder)
    print(folder, report)
    return folder


def options(parser):
    parser.add_argument("--lca", type=Path, required=True)
    parser.add_argument("--krita", type=Path, default=Path("D:/Krita (x64)/bin/krita.exe"))
