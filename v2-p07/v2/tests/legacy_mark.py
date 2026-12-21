"""Reproduce the first-launch race before the edition marker rename in a fresh synthetic home."""
from __future__ import annotations

# P07 keeps this historical source for comparison only.
if __name__ == "__main__":
    raise SystemExit("此历史测试依赖旧程序和运行库。P07 已停用此入口，请按 TESTING.md 在新测试目录复核。")


import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import atelier  # noqa: E402
from atelier2 import common  # noqa: E402


def exercise(temp: Path, out: Path):
    temp.mkdir()
    out.mkdir()
    filename = out / "checks.json"
    events = []

    def save(kind, **detail):
        events.append(dict(case=kind, **detail))
        filename.write_text(json.dumps(events, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def prepare():
        try:
            return "ok" if atelier._prepare_home() == home else "other_home"
        except common.Fault as exc:
            return exc.code

    home = temp / "new"
    marker = home / "edition.m24"
    ready = threading.Event()
    resume = threading.Event()
    actual = os.rename

    def rename(src, dest, *a, **kw):
        if Path(dest) == marker and not ready.is_set():
            assert Path(src).is_relative_to(home) and Path(src).is_file() and not marker.exists()
            save("paused", pending=str(Path(src).relative_to(home)), markerPresent=marker.exists())
            ready.set()
            assert resume.wait(8)
        return actual(src, dest, *a, **kw)

    with patch.dict(os.environ, {"ATELIER_V2_HOME": str(home)}), patch.object(os, "rename", rename):
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(prepare)
            try:
                assert ready.wait(5), "marker rename hook missing"
                second = pool.submit(prepare)
                # A version serializing initialization may hold a mutex.
                try:
                    second.result(.7)
                except TimeoutError:
                    pass
                unavailable = not second.done()
            finally:
                resume.set()
            statuses = [first.result(5), second.result(5)]
    assert marker.read_bytes() == common.EDITION_MARK
    save("concurrent", results=statuses, waited=unavailable, sha256=hashlib.sha256(marker.read_bytes()).hexdigest(),
         partials=len(list(home.rglob("*.part"))))
    for index, (name, expected) in enumerate((("unrelated.txt", "occupied"),
                                               (".edition.m24.short.part", "occupied"),
                                               ("edition.m24", "legacy_home"),
                                               ("atelier.sqlite", "legacy_home"))):
        home = temp / f"negative{index}"
        home.mkdir()
        sentinel = home / name
        sentinel.write_bytes(b"synthetic-other-application")
        with patch.dict(os.environ, {"ATELIER_V2_HOME": str(home)}):
            answer = prepare()
        assert sentinel.read_bytes() == b"synthetic-other-application"
        save("negative", name=name, code=answer, unchanged=True)
        assert answer == expected
    assert statuses == ["ok", "ok"] and not events[1]["partials"], statuses


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--temp", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    assert args.port == 19100 and args.temp.is_absolute() and args.out.is_absolute()
    exercise(args.temp, args.out)
