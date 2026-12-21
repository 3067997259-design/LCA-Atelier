"""Produce real M2 history in a wholly synthetic copy, exercise migration and rollback."""
from __future__ import annotations

# P07 keeps this historical source for comparison only.
if __name__ == "__main__":
    raise SystemExit("此历史测试依赖旧程序和运行库。P07 已停用此入口，请按 TESTING.md 在新测试目录复核。")


import json
from pathlib import Path
import secrets
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from legacy_isolation import NEW, OLD, Pair, fresh, save, sha, tree  # noqa: E402
from provider_lab import Lab  # noqa: E402

# Use the earlier authenticated control client with synthetic workspaces only.
sys.path[:0] = [str(OLD)]
from atelier2 import control  # noqa: E402


class Trial(Pair):
    def api(self, product, path, body=None):
        home = self.running[product][0]
        assert home.is_relative_to(self.temp)
        answer = control.visit(home, "/api/" + path, body)
        if isinstance(answer, dict):
            assert self.lab.key not in json.dumps(answer)
        return answer

    def cmd(self, prod, *args, **options):
        return self.command(prod, "atelier", *args, home=self.running[prod][0], ca=self.lab.ca, **options)

    def trial(self):
        data = dict(flow="sea", rev=2, request="请画一片没有字的蓝色云朵")
        plan = self.api(OLD, "estimate", data)
        item = self.api(OLD, "preview", dict(data, approval=plan["approval"], acceptCost="count"))
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            detail = self.api(OLD, "runs/" + item["id"])
            if not detail["pending"]:
                break
            time.sleep(.12)
        assert detail["state"] == "delivered"
        target = dict(flow=data["flow"], rev=data["rev"], probeRun=item["id"])
        release = self.api(OLD, "plan", target)
        assert release["canPublish"]
        grant = dict(cap=4, parallel=1, hours=1, acceptCost="count")
        result = self.api(OLD, "publish", dict(target, approval=release["approval"], epoch=release["epoch"], grant=grant))
        assert result["active"] == "V2" and self.lab.counts()["received"] == 1
        self.note("old-preview", id=item["id"], release="V2")
        return item["id"]

    def issue(self):
        self.source = self.temp / "旧版自定义目录"
        self.start(OLD, home=self.source, ca=self.lab.ca)
        assert not (self.source / "edition.m24").exists()
        self.wrong_home(self.source)
        self.command(NEW, "Start-Atelier", "--no-browser", home=self.source / "nested", errors=("legacy_home",))
        self.current(OLD)
        self.cmd(OLD, "flow", "new", "风铃 · 免费工作流", "--template", "sample", "--id", "free")
        self.cmd(OLD, "flow", "new", "云 · 旧版工作流", "--template", "model", "--id", "sea")
        self.api(OLD, "provider/change", dict(kind="connection", id="desk", rev=0, base=self.lab.base,
                                               name="仅回环", key=self.lab.key))
        self.api(OLD, "provider/change", dict(kind="model", id="ink", rev=0, connection="desk",
                                               modelId="synthetic-only", capability="image",
                                               sizes=["", "1024x1024"], qualities=["", "low"]))
        self.api(OLD, "provider/change", dict(kind="preset", id="painted", rev=0, model="ink",
                                               size="1024x1024", quality="low"))
        self.cmd(OLD, "node", "set", "sea", "paint", "preset=painted", "--expect", 1)
        for flow in ("sea", "free"):
            path = self.out / (flow + ".json")
            self.cmd(OLD, "flow", "show", flow, "--out", path)
            raw = path.read_bytes()
            assert self.lab.key.encode() not in raw and self.lab.base.encode() not in raw
            assert set(json.loads(raw)) == {"id", "name", "graph", "rev"}
        self.preview = self.trial()
        self.request = "蓝色的小船靠在芦苇旁边"
        self.key = secrets.token_hex(12)
        self.first = self.render(OLD, self.key, self.request)
        self.lab.set("drop")
        self.lost_key = secrets.token_hex(12)
        lost = self.command(OLD, "Render", self.request, "--key", self.lost_key,
                            home=self.source, ca=self.lab.ca, errors=("unknown",))
        assert lost["state"] == "unknown" and lost["http"] == 202
        self.lost = lost["id"]
        self.grant_id = self.grant(OLD)["id"]
        self.api(OLD, "provider/control", dict(op="revoke", id=self.grant_id))
        self.verify(OLD, "revoked")
        self.stop(OLD)
        self.command(NEW, "Diagnose", home=self.source, errors=("legacy_home",))
        self.snapshot = self.command(OLD, "Backup-Atelier", home=self.source, ca=self.lab.ca)
        self.archive = Path(self.snapshot["path"])
        assert self.archive.is_relative_to(self.source)
        self.original = tree(self.archive)
        assert not (self.archive / "atelier-v2/provider-vault").exists()
        self.note("old-backup", oldCustomPathBlocked=True, originalManifest=self.snapshot["manifestSha256"],
                  first=self.first, lost=self.lost, received=self.lab.counts()["received"])

    def grant(self, prod):
        return next(g for g in self.api(prod, "providers")["grants"] if g["scope"] == "api" and g["target"] == "V2")

    def verify(self, prod, expected):
        grant = self.grant(prod)
        assert grant["id"] == self.grant_id and grant["status"] == expected, grant["status"]
        assert grant["unknown"] == grant["confirmed"] == 1 and grant["remaining"] == 0
        for index, key in enumerate((self.preview, self.first[0])):
            run = self.api(prod, "runs/" + key)
            action, = run["actions"]
            assert run["state"] == "delivered" and action["original"] == self.lab.rows()[index]["image_sha256"]
            original, mime = self.api(prod, "originals/" + action["id"])
            assert sha(original) == action["original"] and mime == "image/png"
        self.render(prod, self.key, self.request, again=self.first)
        home = self.running[prod][0]
        lost = self.command(prod, "Render", self.request, "--key", self.lost_key,
                            home=home, ca=self.lab.ca, errors=("unknown",))
        assert lost["id"] == self.lost and lost["state"] == "unknown" and lost["http"] == 200
        fresh_order = self.command(prod, "Render", "已撤销时不要外发", "--key", secrets.token_hex(12),
                                   home=home, ca=self.lab.ca, errors=("http_409",))
        assert fresh_order["http"] == 409 and self.lab.counts()["received"] == 3
        self.note("ledger-and-history", product=prod.parent.name, rawOriginals=2, oldKeyHttp=200,
                  grant=expected, remaining=0, confirmed=1, unknown=1, denied=409, received=3)

    def imports(self):
        clean = self.temp / "新版空库"
        self.start(NEW, home=clean, ca=self.lab.ca)
        for flow in ("sea", "free"):
            path = self.out / (flow + ".json")
            fresh_id = "copy" + flow
            self.cmd(NEW, "flow", "new", "新库单稿导入", "--id", fresh_id)
            inspected = self.cmd(NEW, "flow", "inspect", fresh_id, "--file", path)
            assert inspected["file_sha256"] == sha(path.read_bytes())
            saved = self.cmd(NEW, "flow", "save", fresh_id, "--file", path, "--expect", 1,
                             "--sha256", inspected["file_sha256"])
            copy = self.cmd(NEW, "flow", "show", fresh_id)
            assert copy["rev"] == 2 and copy["graph"] == inspected["graph"]
            if flow == "sea":
                assert any("painted" in text for text in inspected["bindingWarnings"])
                assert saved["bindingWarnings"] == inspected["bindingWarnings"]
                self.cmd(NEW, "run", "estimate", fresh_id, self.request, errors=("no_binding",))
            else:
                free = self.cmd(NEW, "run", "preview", fresh_id, self.request, "--wait")
                assert free["state"] == "delivered"
            self.note("import", source=flow, imported=fresh_id, digest=inspected["file_sha256"],
                      warnings=inspected.get("bindingWarnings", []), received=self.lab.counts()["received"])
        cfg = self.api(NEW, "providers")
        assert all(not cfg[k] for k in ("connections", "models", "presets", "grants"))
        assert self.lab.counts()["received"] == 3
        self.stop(NEW)

    def restore(self):
        restored = self.temp / "正式迁移副本"
        preview = self.command(NEW, "migrate", "--backup", self.archive, "--to", restored)
        assert not restored.exists() and preview["sourceSchema"] == 2
        assert preview["manifestSha256"] == self.snapshot["manifestSha256"]
        result = self.command(NEW, "migrate", "--backup", self.archive, "--to", restored,
                              "--sha256", preview["manifestSha256"], "--apply")
        assert result["applied"] and not result["providerCredentialsCopied"]
        marker = restored / "edition.m24"
        assert tree(restored) == tree(self.archive / "atelier-v2") | {"edition.m24": sha(marker.read_bytes())}
        self.start(NEW, home=restored, ca=self.lab.ca)
        assert not self.api(NEW, "providers")["connections"][0]["configured"]
        self.verify(NEW, "unbound")
        self.api(NEW, "provider/change", dict(kind="connection", id="desk", rev=1, key=self.lab.key))
        assert self.api(NEW, "providers")["connections"][0]["configured"]
        self.verify(NEW, "unbound")
        self.stop(NEW)
        assert self.command(NEW, "Backup-Atelier", home=restored)["active"] == "V2"
        self.start(OLD, home=self.source, ca=self.lab.ca)
        self.verify(OLD, "revoked")
        self.stop(OLD)
        assert tree(self.archive) == self.original and self.lab.counts()["received"] == 3
        self.note("rollback-original", oldBackupUnchanged=True, retiredGrantStillBlocked=True, totalReceived=3)


def main():
    pair = Trial(fresh())
    with Lab(pair.temp / "lab", pair.out / "peer", port=19101) as pair.lab:
        pair.keys.append(pair.lab.key)
        try:
            pair.issue()
            pair.imports()
            pair.restore()
        finally:
            try:
                pair.stop(NEW)
            finally:
                pair.stop(OLD)
        counts = pair.lab.counts()
        assert counts["received"] == counts["generations"] == 3
        assert all(pair.lab.key.encode(encoding) not in file.read_bytes()
                   for folder in (pair.source, pair.out) for file in folder.rglob("*")
                   if file.is_file() for encoding in ("utf-8", "utf-16-le"))
        save(pair.out / "summary.json", dict(ok=True, counts=counts, oldSchema=2, markerAdded=True,
                                             imports=2, replayAdded=0, vaultCopied=False, rollback="revoked"))
        print("PASS", counts)


if __name__ == "__main__":
    main()
