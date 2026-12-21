"""Run the unchanged public API and CLI acceptance probes on a new free-only home."""
from __future__ import annotations

# P07 keeps this historical source for comparison only.
if __name__ == "__main__":
    raise SystemExit("此历史测试依赖旧程序和运行库。P07 已停用此入口，请按 TESTING.md 在新测试目录复核。")


import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from legacy_isolation import NEW, PRIVATE, Pair, save  # noqa: E402
from model_fixture import options  # noqa: E402


def main():
    args = options()
    assert args.port == 19100 and args.temp.parent.parent.name == "legacy"
    pair = Pair(args)
    home = pair.temp / "public"
    env = dict(pair.env, ATELIER_V2_HOME=str(home), ATELIER_V2_PORT=str(args.port))
    try:
        pair.start(NEW, home=home)
        for script, flags in (("public", ["--expect-release", "V1"]), ("cli", ["--publish"])):
            dst = pair.out / script
            cmd = [str(NEW.parent / PRIVATE), "-I", "-B", "-X", "utf8", str(NEW / f"tests/probe_{script}.py"),
                   "--out-dir", str(dst), *flags]
            child = subprocess.run(cmd, cwd=pair.temp, env=env, capture_output=True,
                                   timeout=330, creationflags=subprocess.CREATE_NO_WINDOW)
            pair.note("probe", script=script, rc=child.returncode)
            assert child.returncode == 0, (script, child.returncode, child.stderr[-500:])
        status = pair.current(NEW)
        assert status["active"] == "V1"
    finally:
        pair.stop(NEW)
    public = json.loads((pair.out / "public/probe.json").read_bytes())
    cli = json.loads((pair.out / "cli/cli.json").read_bytes())
    assert public["accepted"] == public["distinct_runs"] == 1
    assert cli["ok"] and cli["starting_release"] == cli["ending_release"] == "V1"
    save(pair.out / "summary.json", dict(ok=True, public=public["accepted"], cliCalls=len(cli["calls"]), release="V1"))
    print("PASS independent caller and CLI")


if __name__ == "__main__":
    main()
