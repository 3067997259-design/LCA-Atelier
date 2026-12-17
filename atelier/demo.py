"""Replay pre-existing, adopted patches and enforce local compositing constraints."""

from dataclasses import replace
import os
import subprocess

from PIL import Image

from .baseline import difference
from .canvas import heatmap, protected_edit, read_ora, render, write_ora
from .catalog import patches
from .common import LOCAL, digest, new_run, save, scoped, seal


def save_candidate(folder, base, candidate, mask):
    layers, final, metrics = protected_edit(base, candidate, mask)
    mask.save(folder / "mask.png")
    base.save(folder / "original.png")
    final.save(folder / "final.png")
    heatmap(base, candidate).save(folder / "raw-difference.png")
    heatmap(base, final).save(folder / "final-difference.png")
    write_ora(folder / "project.ora", base.size, layers)
    size, loaded = read_ora(folder / "project.ora")
    if difference(render(size, loaded), final)["changed"]:
        raise ValueError("ORA round trip did not preserve composited result")
    save(folder / "metrics.json", metrics)
    return metrics


def compose(args):
    folder = new_run("compose")
    with Image.open(args.base) as b, Image.open(args.candidate) as c, Image.open(args.mask) as m:
        if m.mode != "L":
            raise ValueError("Provide an 8-bit grayscale mask. Black protects the original.")
        save_candidate(folder, b.convert("RGBA"), c.convert("RGBA"), m)
    save(
        folder / "source.json",
        {key: digest(getattr(args, key)) for key in ("base", "candidate", "mask")},
    )
    seal(folder)
    print(folder)


def export_krita(krita, folder, source, target):
    home = LOCAL / "krita" / folder.name
    home.mkdir(parents=True, exist_ok=True)
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in (
            "PATH",
            "SYSTEMROOT",
            "WINDIR",
            "PROGRAMFILES",
            "PROGRAMFILES(X86)",
            "PROGRAMDATA",
            "COMSPEC",
            "PATHEXT",
            "NUMBER_OF_PROCESSORS",
        )
    }
    profile = LOCAL / "krita" / "profile"
    for var in (
        "APPDATA",
        "LOCALAPPDATA",
        "USERPROFILE",
        "TMP",
        "TEMP",
        "HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
    ):
        place = (home if var in ("TMP", "TEMP") else profile) / var
        place.mkdir(parents=True, exist_ok=True)
        env[var] = str(place)
    env.update(QT_QPA_PLATFORM="windows", QT_OPENGL="software", OMP_NUM_THREADS="2")
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    if target.exists() or not source.is_file():
        raise ValueError("Expected a fresh export path")
    cmd = [
        str(krita.resolve()),
        str(source),
        "--nosplash",
        "--export",
        "--export-filename",
        str(target),
    ]
    with (home / (target.name + ".log")).open("xb") as log:
        proc = subprocess.run(
            cmd,
            cwd=home,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=150,
            startupinfo=startup,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    if proc.returncode or not target.is_file():
        raise RuntimeError("Krita export failed, exit " + str(proc.returncode) + ": " + str(home))


def layer_change_counts(size, expected, restored):
    """Compare each layer in isolation, exposing hidden layers for this check only."""
    if len(expected) != len(restored):
        raise ValueError("Layer count changed")
    mismatches = []
    for old, new in zip(expected, restored):
        if old.name != new.name or old.visible != new.visible or old.opacity != new.opacity:
            raise ValueError("Layer metadata lost")
        # Transparent padding may be cropped by Krita; compare in canvas coordinates.
        before=render(size,[replace(old,visible=True,opacity=1.0)])
        after=render(size,[replace(new,visible=True,opacity=1.0)])
        mismatches.append(difference(before,after)["changed"])
    return mismatches


def native(krita, folder):
    source = folder / "project.ora"
    restored = folder / "krita-return.ora"
    export_krita(krita, folder, source, restored)
    size, layers = read_ora(restored)
    expected_size, expected = read_ora(source)
    if size != expected_size or len(layers) != len(expected):
        raise ValueError("Layer loss inside Krita")
    mismatches = layer_change_counts(size,expected,layers)
    merged = render(size, layers)
    export_krita(krita, folder, restored, folder / "krita.png")
    with Image.open(folder / "krita.png") as png:
        png_drift = difference(render(size, expected), png.convert("RGBA"))
    delta = difference(merged, render(size, expected))
    result = dict(
        layers=[a.name for a in layers],
        exe_sha256=digest(krita),
        layer_drift=mismatches,
        flattened=delta,
        krita_png=png_drift,
    )
    save(folder / "krita.json", result)
    if any(mismatches) or png_drift["changed"] or delta["changed"]:
        raise ValueError("Native round trip drift")
    return result


def demo(args):
    folder = new_run("demo")
    cases = patches(args.lca)
    report = []
    for item in cases:
        with Image.open(scoped(args.lca, item["base"])) as i:
            base = i.convert("RGBA")
        with Image.open(scoped(args.lca, item["patch"])) as i:
            patch = i.convert("RGBA")
        candidate = base.copy()
        x, y, w, h = item["rect"]
        candidate.paste(patch, (x, y))
        mask = Image.new("L", base.size)
        mask.paste(255, (x, y, x + w, y + h))
        target = item["id"] == "desk-writing_calm__look-up"
        if target:
            metrics = save_candidate(folder, base, candidate, mask)
        else:
            metrics = protected_edit(base, candidate, mask)[2]
        if metrics["inside_final"]["changed"] != item["pixels"]:
            raise ValueError("Unexpected patch difference")
        report.append(dict(case=item, metrics=metrics))
    if len(report) != 12:
        raise ValueError("Rebaseline the replay suite")
    save(folder / "replays.json", report)
    if args.native:
        print(native(args.krita, folder))
    seal(folder)
    print(folder, len(report))
    return folder
