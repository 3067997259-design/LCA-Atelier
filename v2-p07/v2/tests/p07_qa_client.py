"""Exercise the reviewed CLIENT.md snippets without referencing either normal Atelier home."""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_qa_lab import Lab, options, owned_paths, require, sha, write
from p07_qa_protocol import setup


# Bind execution to the five exact reviewed examples. Never execute changed documentation.
PIN = "78178f5f9fe7d9873e0def852bfc7bd07817ead5cf9a706bcb961e8eec74a779"


def checked_examples(lab):
    path = lab.prog / "CLIENT.md"
    owned_paths(path)
    blocks = re.findall(r"(?s)~~~powershell\n(.+?)\n~~~", path.read_text("utf8"))
    require(len(blocks) == 5 and sha("\n".join(blocks).encode("utf8")) == PIN, "Review CLIENT.md before execution")
    original = blocks[0].splitlines()
    # Run in this copy's cwd. Keep the private runtime resolution, substitute only cwd and home.
    original[1] = 'if ($PWD.Path -ne $env:P07_EXAMPLE_V) { throw "unexpected copy" }'
    original[3] = '$demo = (Resolve-Path -LiteralPath $env:ATELIER_V2_HOME).Path'
    blocks[0] = "\n".join(original)
    require(not any(r"..\data" in block or r"D:\LCA-Atelier" in block for block in blocks), "Unsafe paths")
    return blocks


def invoke(lab, pwsh, blocks, phase):
    parts = (0, 1, 2) if phase == "legacy" else (0, 3, 4)
    script = lab.root / (phase + ".ps1")
    source = "\n".join(blocks[i] for i in parts) + "\nif ($LASTEXITCODE -ne 0) { throw 'client exit' }\n"
    with script.open("xb") as f:
        f.write(source.encode("utf8"))
    temp = lab.root / "tmp"
    env = dict(lab.env, P07_EXAMPLE_V=str(lab.prog), PATHEXT=".COM;.EXE;.BAT;.CMD",
               HOME=str(temp), USERPROFILE=str(temp),
               LOCALAPPDATA=str(temp), APPDATA=str(temp), POWERSHELL_TELEMETRY_OPTOUT="1",
               POWERSHELL_UPDATECHECK="Off", PSModuleAnalysisCachePath=str(temp / "module.cache"))
    proc = subprocess.run([str(pwsh), "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(script)],
                          env=env, cwd=lab.prog, stdin=subprocess.DEVNULL, capture_output=True, timeout=180,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    transcript = proc.stdout + b"\n" + proc.stderr
    (lab.root / (phase + ".txt")).write_bytes(transcript)
    lab.log("snippet", phase=phase, indices=parts, scriptSha=sha(script.read_bytes()), transcriptSha=sha(transcript),
            exit=proc.returncode, stderr=bool(proc.stderr))
    require(proc.returncode == 0 and not proc.stderr, "See the isolated phase transcript")
    return proc.stdout


def run(lab, pwsh):
    blocks = checked_examples(lab)
    lab.preflight()
    lab.start_service()
    before = lab.owner("run", "list")["total"]
    raw = invoke(lab, pwsh, blocks, "legacy")
    [folder] = lab.root.glob("demo-*")
    accepted = json.loads((folder / "accepted.json").read_bytes())
    order = json.loads((folder / "order.json").read_bytes())
    lookup = json.loads(raw.splitlines()[-1])
    png = sha((folder / "result.png").read_bytes())
    require(lookup["ok"] and lookup["job"]["sha256"] == png and lookup["id"] == accepted["id"]
            and order["key"] == lookup["key"] and "target" not in accepted
            and lab.owner("run", "list")["total"] == before + 1, "Inconsistent legacy sample")
    caps, _ = setup(lab)
    bench = lab.owner("run", "list")["total"]
    invoke(lab, pwsh, blocks, "mock")
    [mock] = lab.root.glob("mock-play-*")
    lab.mock = mock
    snap = lab.mock_call("state", cli=True)
    [received] = snap["orders"]
    if received["state"] in ("running", "queued"):
        # Equivalent to the author's next, explicitly read-only poll.
        lab.mock_call("poll", "--key", received["idem_key"], cli=True)
        snap = lab.mock_call("state", cli=True)
        [received] = snap["orders"]
    require(received["state"] == "delivered" and received["disposition"] == "archived_late"
            and received["submit_count"] == 1 and not snap["world"]["current_image"]
            and snap["world"]["revision"] == 4 and received["revision"] == 3
            and lab.owner("run", "list")["total"] == bench + 1, "Inconsistent mock outcome")
    return dict(ok=True, pin=PIN, overrides=["isolatedCwd", "isolatedHome"], targetMode=caps["target"]["mode"],
                png=png, legacyOrders=1, sceneOrders=1, sceneDisposition=received["disposition"],
                counts=snap["transportCounts"], revision=snap["world"]["revision"])


def main():
    p = options()
    p.add_argument("--pwsh", required=True, type=Path)
    args = p.parse_args()
    require(args.pwsh.is_absolute() and args.pwsh.name.lower() == "pwsh.exe" and args.pwsh.is_file(),
            "Provide the installed PowerShell 7 executable")
    lab = Lab(args)
    try:
        record = run(lab, args.pwsh)
    finally:
        lab.finish()
    write(lab.proof / "client.json", record)
    print(json.dumps(record))


if __name__ == "__main__":
    main()
