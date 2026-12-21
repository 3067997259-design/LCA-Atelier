"""Planar posture invariants, using only the geometry exposed by the scene API."""
from copy import deepcopy
from math import dist
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_support import V, version, evidence_arg, write_json
sys.path.insert(0, str(V))
from atelier2.scenelab import sample, geometry


def test(target):
    parts = [('shoulder', 'elbow'), ('elbow','hand'), ('hip','knee'), ('knee','ankle')]
    errors = []
    checks = []
    for h in (155,161,129.5,191.4):
        for f in (-1,1):
            base = sample("roof")
            base["people"][1]["height"]=h
            base["shots"][0]["cast"][1].update(x=-f*68.5, support=2.3, shoe=3.4)
            baseline = geometry(base,"stand")["people"][1]
            assert baseline["heightCm"] == h and baseline["facing"] == f
            for t in (0,24,16.5,-29.5,80,-80):
                pose = deepcopy(base)
                pose["shots"][0]["cast"][1].update(pose="lean", lean=t)
                leaned = geometry(pose,"stand")["people"][1]
                assert leaned["heightCm"] == h and leaned["leanDeg"] == t*f
                assert t == 0 or leaned["headCm"] < baseline["headCm"]
                for l in ('L','R'):
                    for u,v in parts:
                        a,b = (dist(p["jointsCm"][u+l],p["jointsCm"][v+l]) for p in [baseline,leaned])
                        errors.append(abs(a-b))
                        checks.append(dict(height=h,facing=f,angle=t,side=l,start=u,end=v,
                                           standingCm=a,leanCm=b,errorCm=abs(a-b)))
    report = dict(version=version(),pairs=len(errors),maxErrorCm=max(errors),tolerance=1e-9,
                  check=checks,passed=max(errors)<1e-9,scope="planar stand vs lean only")
    if target:
        write_json(target/"segments.json",report)
    print("joint lengths",len(errors),max(errors))
    assert report["passed"] and len(errors)==384


if __name__ == "__main__":
    test(evidence_arg(sys.argv))
