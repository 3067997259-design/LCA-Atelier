"""Private Gemini test rig for the M2.4+ product. Synthetic data only."""
from __future__ import annotations

from contextlib import contextmanager
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gemini_lab import Lab, MODEL, OLD_MODEL, TEXT_MODEL, FLASH, HIDDEN  # noqa: E402
from model_fixture import TestStudio, options, HEX, V, draw, sha  # noqa: E402

__all__ = ("rig", "options", "GeminiStudio", "Lab", "MODEL", "OLD_MODEL", "TEXT_MODEL",
           "PROTOCOL", "OPENAI", "HEX", "V", "draw", "sha")
PROTOCOL = "gemini-v1beta/1"
OPENAI = "openai-v1-inline/1"


@contextmanager
def rig(args, *, invalid=False):
    with Lab(args.temp / "lab", args.out / "peer") as lab:
        studio = GeminiStudio(args, lab, invalid=invalid)
        try:
            yield studio
        finally:
            try:
                studio.stop()
            finally:
                studio.write("counts.json", lab.counts())
                studio.scan()


class GeminiStudio(TestStudio):
    def scan(self):
        super().scan()
        thoughts = {row["thought_image_sha256"] for row in self.lab.rows() if "thought_image_sha256" in row}
        scanned = 0
        for path in self.home.rglob("*"):
            if path.is_file():
                raw = path.read_bytes()
                assert HIDDEN.encode() not in raw and b"U1lOVEhFVElD" not in raw, "Hidden part in archive"
                assert sha(raw) not in thoughts, "Thought image persisted"
                scanned += 1
        self.write("thoughts.json", dict(files=scanned, distinctThoughtImages=len(thoughts),
                                         thoughtTextFound=0, signaturesFound=0, thoughtImagesFound=0))

    def connect(self, name="light", **options):
        scheme = options.setdefault("protocol", PROTOCOL)
        options.setdefault("base", self.lab.base if scheme == PROTOCOL else self.lab.openai_base)
        options.setdefault("key", self.lab.key)
        return self.change("connection", name, **options)

    def model(self, kind="image", ref="ink", profile="normal", model=None, connection="light",
              *, builtin=False, aspect_ratios=None, image_sizes=None, max_refs=None, **preset):
        model = model or (TEXT_MODEL if kind == "text" else MODEL)
        fields = dict(connection=connection, modelId=model, capability=kind, builtin=builtin)
        if not builtin and kind != "text":
            fields["aspect_ratios"] = ["", *FLASH] if aspect_ratios is None else aspect_ratios
            if image_sizes is None:
                image_sizes = [""] if model == OLD_MODEL else ["", "1K", "2K"]
            fields["image_sizes"] = image_sizes
            if kind == "edit":
                fields["max_refs"] = max_refs if max_refs is not None else 2
        self.change("model", ref, **fields)
        return self.change("preset", profile, model=ref, **preset)

    def enroll(self, **preset):
        self.connect()
        self.model(**preset)

    def approved(self, data):
        return dict(super().approved(data), acceptOutput="variable")

    def publish(self, trial, cap=6, parallel=2):
        grant = dict(cap=cap, parallel=parallel, acceptCost="count", hours=1, acceptOutput="variable")
        return self.api("publish", dict(self.plan(trial), grant=grant))
