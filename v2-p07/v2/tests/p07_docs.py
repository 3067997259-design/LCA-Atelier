"""Run the reviewed PowerShell examples against an empty standalone demo only.

Requires no data folder. Leaves the synthetic demo stopped for inspection.
Doc digests pin exactly what will be run. No external examples.
"""
from pathlib import Path
from hashlib import sha256
import json
import os
import re
import subprocess
import sys

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V/"tests"))
from p07_day import Launch, DATA, space
from p07_support import version, work, write_json, evidence_arg

APPROVED = {
    "CARDS": (1, "56907e226fabdaec9539c6b34ca25c8042404cd917cc0c9c0d9e6b2e0a34d5bb"),
    "SCENES": (8, "eb0558115a5b257ab862a63dd7b2c1f56ffa08197c4c5881ac33a39126efd620"),
    "REVIEW": (2, "7d76dde05dabf74e629c629a8701207a5baa474117742158dedd989a27950a8f"),
    "BACKUP": (2, "f1450c92dbd90e3c81c0cb614343a143f1abd348e4b6873ec9121c243b60d59d"),
}


def script(name):
    doc = (V / (name+".md")).read_text(encoding="utf8")
    n, expected = APPROVED[name]
    sections = re.findall(r"(?ms)^```powershell\n(.*?)^```$", doc)[:n]
    if len(sections) != n or sha256("\n".join(sections).encode()).hexdigest()!=expected:
        raise ValueError("Review changed command blocks first: "+name)
    return "\n".join(f"[Console]::Error.WriteLine('STEP {name} {i+1}')\n"+b for i,b in enumerate(sections))


def check(folder, out):
    if not __debug__ or DATA.exists() or DATA.resolve()!=DATA or V.parent.name!="v2-p07":
        raise RuntimeError("Requires an empty P07 delivery with no data directory. No action taken.")
    ps = Path(os.environ["P07_PWSH"])
    assert ps.name.casefold()=="pwsh.exe" and ps.is_file()
    docs = {name:script(name) for name in APPROVED}
    results = dict(version=version(), calls=[],processes=[],starts=[], checks=[], realModels=0, passed=False,
                   scripts=APPROVED, scope="PowerShell commands as printed; backup supplied paths, no browser")
    demo=Launch(folder,results,True)
    restore=folder/"新 空间"
    env={**demo.env,"TMP":str(folder),"TEMP":str(folder),"P07_RESTORE":str(restore),
         "POWERSHELL_TELEMETRY_OPTOUT":"1","POWERSHELL_UPDATECHECK":"Off"}

    def execute(name,text):
        path=folder/(name+".ps1")
        path.write_text("$ErrorActionPreference='Stop'\n"+text+"\n",encoding="utf-8-sig")
        cp=subprocess.run([str(ps),"-NoLogo","-NonInteractive","-NoProfile","-File",str(path)],
                          env=env,cwd=V,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW,timeout=240)
        err=cp.stderr.decode("utf8","replace")
        for tag,part in re.findall(r"STEP ([A-Z]+) (\d+)",err):
            results["checks"].append(f"{tag} {part}")
        if cp.returncode:
            print(err[-1300:].replace(str(folder),"<scratch>"),flush=True)
            raise AssertionError((name,cp.returncode))
        print(name,len(results["checks"]),flush=True)
        write_json(out/"day.json",results)

    try:
        with demo:
            execute("cards",docs["CARDS"])
            assert demo.cli("scene","show","terrace")["rev"]==2
            execute("workbench",docs["SCENES"]+r"""
if ($Base.geometry.heightDifferenceCm -ne 6 -or $Camera.geometry.rail.topCm -ne 90) { throw 'geometry' }
if ($Done.state -ne 'completed' -or $Done.items[0].shot -ne 'offer' -or $Result.state -ne 'delivered') { throw 'film' }
if ($Back.rev -ne 4 -or $Tint.changedPixels -le 0 -or $Back.source.sha256 -ne $Back.result.sha256) { throw 'patch' }
if ($Open.aliases.Count -ne 3 -or $Red.rev -ne 2 -or $Copy.doc.people[1].height -ne 165) { throw 'selection' }
""")
            files=next(folder.glob("Atelier-P07-*"))
            proposal=json.loads((files/"未提交提案.json").read_text(encoding="utf8"))
            assert proposal["state"]=="unsubmitted"
            assert len(list(files.glob("匿名-*.png")))==3
            assert json.loads((files/"揭示报告.json").read_bytes())["vote"]["choice"]=="abstain"
            assert len(list(files.glob("*.png")))==7
            results["exports"]={f.name:sha256(f.read_bytes()).hexdigest() for f in files.iterdir() if f.is_file()}
            execute("review",docs["REVIEW"]+r"""
if ($strict.state -ne 'rejected' -or $sum.counts.draws -ne 0 -or $again.counts.draws -ne 0) {throw 'review'}
""")
        backup=demo.cli("backup")
        env.update(P07_BACKUP=backup["path"],P07_SHA=backup["manifestSha256"])
        commands=docs["BACKUP"].split(r".\atelier.cmd start")[0]
        commands=re.sub(r"(?m)^Set-Location -LiteralPath [^\n]+","",commands)
        for key,value in [("Snapshot","P07_BACKUP"),("Recorded","P07_SHA"),("Restored","P07_RESTORE")]:
            commands=re.sub("(?m)^\\$"+key+r" = [^\n]+","$"+key+" = $env:"+value,commands)
        execute("restore",commands)
        assert restore.joinpath("atelier.sqlite").is_file()
        probe=Launch(folder,results,False)
        probe.env.update(ATELIER_V2_HOME=str(restore))
        probe.home=restore
        with probe:
            assert probe.identity!=demo.identity and probe.cli("scene","show","terrace")["rev"]==2
            assert probe.cli("run","list")["total"]>=12
            assert probe.cli("compare","summary")["rounds"]["simulated"]["abstained"]==1
        results.update(passed=True,bytes=space(DATA),reopened=True)
    finally:
        results["netBeforeTestCleanup"]=space(DATA)
        write_json(out/"day.json",results)


if __name__=="__main__":
    out=evidence_arg(sys.argv)
    if not out:raise RuntimeError("Specify a separate evidence directory")
    with work() as folder:check(folder,out)
