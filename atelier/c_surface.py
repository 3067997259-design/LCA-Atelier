"""Explicit, one-picture front end for the opt-in liquid occlusion study."""

from pathlib import Path

from .common import digest, new_run, save, seal, verify
from .c_measure import evidence
from .c_tools import load_png, native_stack
from .teaware import target_data
from .c_opaque import export


def correct(args):
    folder = evidence(args.guides, "02c-guides")
    _, masks, _ = target_data(folder, args.pose)
    source = load_png(args.base, "RGB")
    guard = load_png(args.protect, "L") if args.protect else None
    if args.opaque is not True:
        raise ValueError("Explicit opaque liquid required")
    dest = new_run("02c-surface")
    if guard is not None:
        guard.save(dest / "protect.png")
    row = export(dest / "surface", source, masks, protect=guard)
    if args.native:
        native_stack(args.krita, dest, "surface/project.ora", "surface")
    save(
        dest / "reference.json",
        dict(
            guide=folder.name,
            pose=args.pose,
            opaque=True,
            approved=False,
            source=digest(dest / "surface/before.png"),
            check_source=digest(Path(__file__).with_name("c_opaque.py")),
            limits="Known camera. Opaque liquid. At most two candidates from the original.",
        ),
    )
    seal(dest)
    print(dest.name, verify(dest), row["decision"], row["reason"])
    if row["decision"] == "review":
        raise SystemExit(2)


def options(commands):
    p = commands.add_parser("fix-surface", allow_abbrev=False)
    p.add_argument("--guides", required=True)
    p.add_argument("--pose", required=True, choices=["H", "L"])
    p.add_argument("--base", required=True, type=Path)
    p.add_argument("--protect", type=Path)
    p.add_argument("--opaque", action="store_true", required=True)
    p.add_argument("--native", action="store_true")
    p.add_argument("--krita", type=Path, default=Path("D:/Krita (x64)/bin/krita.exe"))
    p.set_defaults(run=correct)
