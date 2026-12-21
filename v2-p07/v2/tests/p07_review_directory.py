"""Confirm two author CLI protocol choices against the dedicated fake in-process lab peer."""
from __future__ import annotations

import argparse
from pathlib import Path
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_review_lab import Lab  # noqa: E402


def exercise(lab):
    lab.setup()
    before = lab.cli("atelier.py","model","list")
    assert before["test"]
    received = []
    for conn,protocol,pages,want in (("blue","openai",1,["room-editor","room-critic"]),
                                     ("green","google",2,["lab-sample-1","lab-sample-2"])):
        lab.case(conn,"directory")
        args=["connection","directory",conn,"--pages","2"]
        preview = lab.cli("atelier.py",*args,"--expect","1")
        assert preview["method"]=="GET" and preview["pages"]==pages and not preview["sent"]
        path = "/v1/models" if pages==1 else "/v1beta/models"
        assert preview["target"]==f"https://127.0.0.1:{lab.port+1}"+path
        stale = lab.cli("atelier.py",*args,"--expect","2","--confirm",check=False)
        assert stale["code"]=="conflict" and not lab.rows()
        ticket = secrets.token_hex(16)
        request = [*args,"--expect","1","--confirm","--ticket",ticket]
        result = lab.cli("atelier.py",*request)
        assert result["pages"]==pages and not result["truncated"]
        assert [m["modelId"] for m in result["models"]]==want
        repeated = lab.cli("atelier.py",*request,check=False)
        assert repeated["code"]=="directory_used"
        rows = lab.rows()
        assert [r["page"] for r in rows]==list(range(1,pages+1))
        assert all(r["protocol"]==protocol and r["method"]=="GET" and r["authOk"] and not r["bodyBytes"] for r in rows)
        received.extend(rows)
        lab.event(protocol, preview=0, stale=0, repeated=0, expected=pages, confirmed=len(rows))
    assert lab.cli("atelier.py","model","list")==before
    lab.save("directory-receipts.json",received)
    lab.event("pass", modelsUnchanged=True, confirmedDirectoryGets=len(received), modelRequests=0)


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--temp",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--port",required=True,type=int)
    with Lab(p.parse_args()) as session:
        exercise(session)
