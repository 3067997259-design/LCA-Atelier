from argparse import ArgumentParser
from pathlib import Path

from . import (
    accept,
    archive,
    baseline,
    catalog,
    comparison,
    demo,
    desk,
    doctor,
    evidence,
    native_layout,
    guides_c,
    c_tools,
    c_suite,
    c_report,
    c_surface,
    recipes,
    review,
    writer,
    stress,
    transfer,
    visibility,
)
from .common import verify


def main():
    parser = ArgumentParser(prog="python -m atelier")
    commands = parser.add_subparsers(required=True)
    for name, fn in [
        ("doctor", doctor.doctor),
        ("accept", accept.accept),
        ("catalog", catalog.catalog),
        ("demo", demo.demo),
        ("archive", archive.archive),
        ("baseline", baseline.baseline),
    ]:
        sub = commands.add_parser(name)
        doctor.options(sub)
        if name == "demo":
            sub.add_argument("--native", action="store_true")
        if name in ("catalog", "accept"):
            sub.add_argument("--gen", type=Path)
        sub.set_defaults(run=fn)
    commands.add_parser("recipes").set_defaults(run=recipes.prepare)
    desk.options(commands)
    writer.options(commands)
    comparison.options(commands)
    evidence.options(commands)
    stress.options(commands)
    native_layout.options(commands)
    guides_c.options(commands)
    c_tools.options(commands)
    c_suite.options(commands)
    c_report.options(commands)
    c_surface.options(commands)
    transfer.options(commands)
    visibility.options(commands)
    html = commands.add_parser("review")
    for key in ("catalog", "comfy", "archive", "demo", "recipes"):
        html.add_argument("--" + key, type=Path, required=True)
    html.set_defaults(run=review.review)
    compose = commands.add_parser("compose")
    for key in ("base", "candidate", "mask"):
        compose.add_argument("--" + key, type=Path, required=True)
    compose.set_defaults(run=demo.compose)
    check = commands.add_parser("verify")
    check.add_argument("folder", type=Path)
    check.set_defaults(run=lambda args: print("Verified files:", verify(args.folder)))
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
