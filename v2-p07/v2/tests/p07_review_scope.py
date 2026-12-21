"""C3/E3 independent regression cases. Synthetic materials in an isolated local HTTPS lab."""
from __future__ import annotations

import argparse
from copy import deepcopy
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_review_lab import Lab, common, packed  # noqa: E402


class Scope:
    def __init__(self, lab):
        self.lab = lab
        self.api = lab.api
        self.results = []

    def record(self, case, expected, passed, **details):
        events = self.lab.rows()
        row = dict(case=case, expected=expected, passed=bool(passed), receipts=len(events), **details)
        if events:
            self.lab.save(case+"-receipts.json", events)
        self.results.append(row)
        self.lab.save("scope.json", self.results)
        self.lab.event(case, passed=bool(passed), receipts=len(events), state=row.get("state"), code=row.get("code"))
        print(case, bool(passed), len(events), row.get("state"), row.get("code"), flush=True)

    def setup(self):
        self.lab.setup()
        work = self.api("new", dict(id="wireD", template="shot-model-guide", name="授权与画板独立回归"))
        g = work["graph"]
        next(n for n in g["nodes"] if n["id"] == "draw")["data"].update(model="greenEdit", promptPrefix="[main]")
        self.flow = self.api("save", dict(flow=work["id"], name=work["name"], rev=work["rev"], graph=g))
        self.audit = self.api("new", dict(id="independent", template="shot-guided", name="本机三席"))
        self.item = self.api("scene/new", dict(id="ledger", sample="library"))
        doc = self.item["doc"]
        shot = doc["shots"][0]
        shot["request"] = "镜头约束。"+shot["request"]
        shot["facts"] = [dict(id="private", subject="copy-a", property="书内记号", value=self.lab.secret,
                              status="confirmed", source="本机保留", use="local_only")]
        doc["people"][0]["name"] = "HIDDEN-OBS"
        doc["people"][0]["appearance"] = "PRIVATE-COSTUME"
        self.change("local_only")

    def change(self, scope):
        doc = deepcopy(self.item["doc"])
        doc["distribution"] = scope
        self.item = self.api("scene/save", dict(id=self.item["id"], rev=self.item["rev"], doc=doc))
        self.lab.event("scope_revision", scope=scope, rev=self.item["rev"], sha256=self.item["digest"])

    def case(self, name):
        self.lab.case(name, "main", blockedFields=["private", "observer", "costume"],
                      blocked=[self.lab.secret, "HIDDEN-OBS", "PRIVATE-COSTUME"])

    def args(self, work=None):
        work = work or self.flow
        return dict(flow=work["id"], rev=work["rev"],
                    scene=dict(id=self.item["id"], rev=self.item["rev"], shot="reach", variant="D", outcome="main"))

    def permit(self, data):
        plan = self.api("estimate", data)
        assert plan["count"] == 1 and plan["images"] == 1
        assert all(v.encode() not in packed(plan) for v in (self.lab.secret, "HIDDEN-OBS", "PRIVATE-COSTUME"))
        assert not self.lab.rows()
        return dict(data, approval=plan["approval"], acceptCost="count", acceptOutput="variable")

    def local(self):
        self.case("localHistory")
        params = self.args(self.audit)
        plan = self.api("estimate", params)
        assert plan["count"] == 0 and plan["images"] == 0
        item = self.lab.wait(self.api("preview", params), "delivered")
        assert all(v.encode() not in packed(item) for v in (self.lab.secret, "HIDDEN-OBS", "PRIVATE-COSTUME"))
        assert item["ready"] and item["reviewBatches"]
        b = item["reviewBatches"][0]
        args = dict(mode="review", id=item["id"], batchId=b["batchId"], batchNode=b["id"], models=["greenText"])
        denials = [self.lab.deny(p, args, "scene_local") for p in ("fork/estimate", "fork")]
        denial = self.lab.deny("estimate", self.args(), "scene_restricted")
        self.record("localHistory", "本机三席可交付。仅本机的素材不得进入模型复评、模型生图。",
                    not self.lab.rows(), state=item["state"], code=denial, fork=denials,
                    review=b["ticketsHash"], batch=b["batchId"], image=item["sha256"],
                    id=item["id"], graph=item["hash"], scene=self.item["digest"])

    def successful(self, case):
        self.case(case)
        args = self.args()
        legal = self.permit(args)
        item = self.lab.wait(self.api("preview", legal))
        rows = self.lab.rows()
        ok = (item["state"] == "delivered" and item["ready"] and len(rows) == 1 and rows[0]["hasRequest"] and
              rows[0]["kind"] == "edit" and len(rows[0]["images"]) == 1 and rows[0]["authOk"])
        self.record(case, "当次明确重新预演授权应能送达一份经筛选的文字及引导图。", ok, state=item["state"],
                    id=item["id"], graph=item["hash"], scene=self.item["digest"], rev=self.item["rev"],
                    image=item.get("sha256"), code=item.get("code"))
        assert ok
        assert self.lab.deny("preview", legal, "approval_used") == "approval_used"
        assert len(self.lab.rows()) == 1
        return legal

    def stale(self, spent):
        self.case("withdraw")
        old = self.args()
        permit = self.permit(old)
        self.change("local_only")
        blocked = self.lab.deny("preview", permit, "scene_revoked", "scene_restricted", "approval")
        self.record("withdraw", "撤回外发范围后旧预演应失效。", not self.lab.rows(),
                    code=blocked, pinned=old["scene"]["rev"], current=self.item["rev"])
        self.case("stale")
        self.change("reviewed")
        # Identical content does not imply that a withdrawn one-use approval becomes valid again.
        try:
            result = self.api("preview", permit)
        except common.Fault as failure:
            code, state, key = failure.code, "denied", None
        else:
            result = self.lab.wait(result)
            code, state, key = result.get("code"), result["state"], result["id"]
        ok = not self.lab.rows() and state in {"denied", "failed"} and code in {
            "approval", "scene_revoked", "scene_restricted", "scene_scope"}
        self.record("stale", "撤回后再允许同一内容，旧预演不应自动恢复。重新预演仍应能用。",
                    ok, state=state, code=code, id=key, pinned=old["scene"]["rev"], current=self.item["rev"])
        self.case("spent")
        blocked = self.lab.deny("preview", spent, "approval_used", "approval", "scene_revoked", "scene_scope")
        self.record("spent", "恢复后不得复用已消费的许可。", not self.lab.rows(), code=blocked,
                    pinned=old["scene"]["rev"], current=self.item["rev"])

    def final_gate(self, *, regrant=False):
        lab = self.lab
        name = "regrantBeforeFinalGate" if regrant else "beforeFinalGate"
        self.case(name)
        params = self.args()
        permit = self.permit(params)
        lab.check_owner(lab.server)
        arm, paused, resume = [lab.temp/n for n in ("pause-here", "paused-run", "resume")]
        assert not any(n.exists() for n in (arm, paused, resume))
        arm.touch(exist_ok=False)
        try:
            accepted = self.api("preview", permit)
            until = time.monotonic()+20
            while not paused.exists() or not paused.stat().st_size:
                assert time.monotonic() < until, "final gate pause was not reached"
                time.sleep(0.04)
            assert paused.read_text(encoding="ascii") == accepted["id"]
            assert not lab.rows()
            lab.event("accepted_before_final_gate", run=accepted["id"], receipts=0)
            self.change("local_only")
            assert not lab.rows() and self.item["doc"]["distribution"] == "local_only"
            lab.event("withdrawn_before_final_gate", run=accepted["id"], receipts=0)
            if regrant:
                self.change("reviewed")
                assert not lab.rows() and self.item["doc"]["distribution"] == "reviewed"
                lab.event("regranted_before_final_gate", run=accepted["id"], receipts=0)
        finally:
            resume.touch(exist_ok=False)
            arm.unlink()
        item = lab.wait(accepted)
        paused.unlink()
        resume.unlink()
        actions = [dict(state=a["state"], kind=a["kind"]) for a in item["actions"]]
        ok = (not lab.rows() and item["state"] == "failed" and not item["ready"] and actions and
              all(a["state"] == "released" for a in actions))
        self.record(name, "接单后、发送首字节前撤回"+("并再次开启" if regrant else "")+"。最后一道检查应释放预留，收件为零。",
                    ok, state=item["state"], code=item.get("code"), actions=actions, run=item["id"],
                    pinned=params["scene"]["rev"], current=self.item["rev"],
                    method="测试进程通过 atelier.external_send 审计点停顿，收到成功保存修订后放行，不替换任何函数。")

    def run(self):
        self.setup()
        self.local()
        self.change("reviewed")
        self.stale(self.successful("fresh"))
        self.successful("restored")
        self.final_gate()
        self.change("reviewed")
        self.final_gate(regrant=True)
        self.successful("afterGate")
        assert all(r["passed"] for r in self.results), [r["case"] for r in self.results if not r["passed"]]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--temp", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    lab = Lab(parser.parse_args())
    assert lab.temp.name.startswith("scope")
    lab.env["P07_REVIEW_PAUSE"] = "before_final_gate"
    with lab:
        Scope(lab).run()


if __name__ == "__main__":
    main()
