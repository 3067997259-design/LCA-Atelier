"""Sequential acceptance for this checkout. No remote calls or model training."""

import io
import unittest
from argparse import Namespace

from . import archive, baseline, catalog, demo, doctor, recipes, review
from .common import ROOT, digest, new_run, read, save, seal, verify


def accept(args):
    report = new_run("phase1")
    stream = io.StringIO()
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    (report / "tests.txt").write_text(stream.getvalue(), encoding="utf8")
    if not result.wasSuccessful() or result.skipped or result.testsRun < 24:
        raise RuntimeError("Incomplete regression suite")
    runs = Namespace()
    runs.environment = doctor.doctor(args)
    runs.catalog = catalog.catalog(args)
    runs.archive = archive.archive(args)
    runs.recipes = recipes.prepare(args)
    runs.comfy = baseline.baseline(args)
    args.native = True
    runs.demo = demo.demo(args)
    runs.review = review.review(runs)
    cases = read(runs.archive / "archive.json")
    plan = read(runs.recipes / "plan.json")
    if cases["records"] != 15 or cases["candidates"] != 13 or len(plan) != 9:
        raise RuntimeError("Unexpected historical or recipe coverage")
    files = {
        name: {
            "folder": p.name,
            "verified_files": verify(p),
            "manifest_sha256": digest(p / "SHA256.json"),
        }
        for name, p in vars(runs).items()
    }
    sources = [
        *sorted((ROOT / "atelier").glob("*.py")),
        ROOT / "atelier/review.html",
        *sorted((ROOT / "tests").glob("*.py")),
        ROOT / "tools/source-lock.json",
        ROOT / "tools/comfy-extra.txt",
        ROOT / "requirements.txt",
    ]
    save(
        report / "result.json",
        dict(
            engineering="pass",
            tests=result.testsRun,
            full_generator_comparison="not run",
            model_training=False,
            remote_model_calls=0,
            receipts=files,
            sources={p.relative_to(ROOT).as_posix(): digest(p) for p in sources},
        ),
    )
    seal(report)
    print("PASS", report, "verified", verify(report))
    return report
