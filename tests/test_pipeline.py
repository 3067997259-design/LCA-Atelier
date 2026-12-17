"""Fabricated micro-fixture for the reporter. No GPU jobs or project data."""

import contextlib
import io
import csv
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image

from atelier import common, comparison
from atelier.common import LOCAL, ROOT, read, save, seal, verify, digest
from atelier.judging import IDS, targets
from atelier.prompting import plan, text_graph, image_graph
from atelier.demo import layer_change_counts
from atelier.canvas import Layer, read_ora, render
from test_evidence import tensors
import numpy as np


def receipt(folder, tag, graph, path, **extra):
    r = dict(
        tag=tag,
        filename=path.name,
        job="fixture-" + tag,
        sha256=digest(path),
        bytes=path.stat().st_size,
        elapsed_s=30,
        gpu_card_peak_mib=200,
        nvml_peak_mib=348,
        samples=31,
        rss_peak_mib=300,
        private_peak_mib=500,
        available_min_mib=2000,
        commit_free_min_mib=1500,
        **extra,
    )
    save(folder / (tag + ".api.json"), graph)
    save(folder / (tag + ".result.json"), r)
    save(folder / (tag + ".accepted.json"), dict(prompt_id=r["job"]))
    save(
        folder / (tag + ".intent.json"),
        dict(job=tag, retries=0, sha256=digest(folder / (tag + ".api.json"))),
    )
    return r


def end(folder, rows, cache=None):
    with (folder / "samples.csv").open("x", encoding="utf8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            "elapsed_s job nvml_used_mib nvml_free_mib gpu_pct rss_mib private_mib available_mib commit_free_mib".split()
        )
        for i, r in enumerate(rows):
            for j in range(31):
                writer.writerow(
                    [i * 31 + j, r["tag"], 348, 6100, 90, 300, 500, 2000, 1500]
                )
    save(
        folder / "summary.json",
        dict(
            status="complete",
            gpu="fixture",
            comfy="fixture",
            torch="fixture",
            total_s=30 * len(rows) + 5,
            settings=["--fast-disk", "--vram-headroom", "2.0"],
            jobs=[r["tag"] for r in rows],
            startup_s=5,
            results=rows,
            end={},
            cache=cache,
            remote_requests=0,
            cost_usd=0,
            automatic_retries=0,
        ),
    )
    save(folder / "plan.json", plan())
    data = read(ROOT / "tools/moss-lock.json")
    save(
        folder / "weights.json",
        dict(
            lock=data,
            verified=[
                x["file"]
                for x in data["files"]
                if x["file"].startswith("text_encoders/") == (cache is None)
            ],
        ),
    )
    seal(folder)


def mock_set(root):
    enc = common.new_run("02-encode")
    paint = common.new_run("02-paint")
    for p in (enc, paint):
        (p / "output").mkdir()
    jobs = []
    files = {}
    for i, tag in enumerate("NER"):
        path = enc / "output" / f"cond_{tag}_00001_.safetensors"
        path.write_bytes(tensors(np.full((1, 2, 4096), i + 1, dtype="<f4")))
        jobs.append(
            receipt(
                enc,
                tag,
                text_graph(tag),
                path,
                shape={"conditioning": [1, 2, 4096], "attention_mask": [1, 2]},
            )
        )
        files[tag] = path.name
        if tag in "ER":
            save(
                enc / (tag + ".native.json"),
                dict(text=[json.dumps(plan()["prompts"][tag])]),
            )
    end(enc, jobs)
    jobs = []
    notes = {}
    for arm, color, side in [("E", "blue", "right"), ("R", "yellow", "left")]:
        tag = arm + "_1729"
        path = paint / "output" / f"paper_{tag}_00001_.png"
        Image.new("RGB", (1024, 1024), color).save(path)
        r = receipt(
            paint,
            tag,
            image_graph(arm, 1729, files),
            path,
            sample_s=25,
            pre_s=1,
            vae_s=3,
        )
        events = [dict(event="executing", node="8", s=1)]
        events.extend(
            dict(event="progress", node="8", s=v + 1, value=v) for v in range(1, 26)
        )
        events.extend(
            [
                dict(event="executing", node="9", s=26),
                dict(event="executing", node="5", s=29),
                dict(event="execution_success", node=None, s=30),
            ]
        )
        save(paint / (tag + ".events.json"), events)
        jobs.append(r)
        notes[IDS[tag]] = dict(
            sha256=r["sha256"],
            codes="Y" * 13,
            boxes=targets(arm),
            side=side,
            note="</script><img src=x> numeric test only",
        )
    end(paint, jobs, enc.name)
    save(root / "ratings.json", notes)
    return SimpleNamespace(
        cache=enc.name,
        paint=[paint.name],
        notes=root / "ratings.json",
        archive=None,
        desk=None,
        mirror_desk=None,
        boards=True,
        trials=None,
        probe=None,
    )


class Pipeline(unittest.TestCase):
    def test_hidden_mismatch(self):
        size = (5, 5)
        old = Layer("hidden", Image.new("RGBA", size, "white"), visible=False)
        new = Layer("hidden", Image.new("RGBA", size, "green"), visible=False)
        self.assertEqual(render(size, [old]).tobytes(), render(size, [new]).tobytes())
        self.assertEqual(layer_change_counts(size, [old], [new]), [25])
        new.visible = True
        with self.assertRaises(ValueError):
            layer_change_counts(size, [old], [new])

    def test_hermetic_reviewer(self):
        with (
            TemporaryDirectory(dir=LOCAL) as work,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            base = Path(work)
            with (
                patch.object(common, "RUNS", base),
                patch.object(comparison, "RUNS", base),
            ):
                args = mock_set(base)
                review = comparison.evaluate(args)
                self.assertGreater(verify(review), 6)
                data = read(review / "metrics.json")
                self.assertEqual(data["scores"]["pairs"], {"1729": True})
                self.assertEqual(data["costs"]["average_seconds_per_basic_pass"], 80)
                self.assertEqual(data["costs"]["references_to_condition_files"], 4)
                self.assertEqual(data["pairs"]["mirror"]["1729"]["normalized"], [1, 1])
                self.assertNotIn(
                    "</script><img src=x>",
                    (review / "index.html").read_text(encoding="utf8"),
                )
                for tag, r in data["boards"].items():
                    size, stack = read_ora(review / r["path"])
                    self.assertEqual(
                        [x.visible for x in stack], [False, False, False, True]
                    )
                    with Image.open(review / "cards" / (IDS[tag] + ".png")) as raw:
                        self.assertEqual(
                            render(size, stack).tobytes(), raw.convert("RGBA").tobytes()
                        )
                for csvfile in ["quality.csv", "runtime.csv"]:
                    with (review / csvfile).open(
                        encoding="utf-8-sig", newline=""
                    ) as stream:
                        rows = list(csv.reader(stream))
                    self.assertEqual(len(rows), 3)
                    self.assertEqual(len(rows[0]), len(rows[-1]))
                with self.assertRaisesRegex(ValueError, "Duplicate"):
                    comparison.inventory([args.paint[0], args.paint[0]], args.cache)
                args.notes = None
                other = comparison.evaluate(args)
                self.assertIsNone(
                    read(other / "metrics.json")["costs"][
                        "average_seconds_per_basic_pass"
                    ]
                )
                with (base / args.paint[0] / "samples.csv").open(
                    "a", encoding="utf8"
                ) as f:
                    f.write("bad")
                with self.assertRaisesRegex(ValueError, "File changed"):
                    comparison.inventory(args.paint, args.cache)
