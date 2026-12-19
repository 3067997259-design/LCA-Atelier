"""Unsent, unconfigured production-mode screens on a brand-new throwaway workspace."""
from __future__ import annotations

from pathlib import Path
import sys
from urllib.parse import urlsplit

from playwright.sync_api import expect

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gemini_fixture import PROTOCOL, options, rig  # noqa: E402
from probe_model_canvas import Desk  # noqa: E402


def no_config(s):
    registry = s.api("providers")
    assert not registry["test"]
    assert all(not registry[name] for name in
               ("connections", "models", "presets", "skills", "grants", "permissions", "materials"))
    assert s.api("state")["active"] == "V1"
    assert s.n == 0


def examine(s):
    # The separate TLS peer is only a counter here. The application never gets
    # its address, trust roots, account details or any input in the key field.
    del s.env["ATELIER_TEST_CA"]
    s.args.width, s.args.height = 1400, 910
    writes = []
    with Desk(s).open() as d:
        no_config(s)
        d.p.on("request", lambda req: writes.append(urlsplit(req.url).path)
               if req.method == "POST" else None)
        assert "M2.4" in d.p.title()
        d.screen("01-start")
        d.present()
        expect(d.loc("#modal")).to_contain_text("生产配置 · 无自动连接")
        d.screen("02-manager")
        d.within("model-google")
        expect(d.field("protocol")).to_have_value(PROTOCOL)
        expect(d.field("base")).to_have_value("https://generativelanguage.googleapis.com/v1beta")
        box = d.field("vaultKey")
        expect(box).to_have_value("")
        expect(box).to_have_attribute("type", "password")
        expect(box).to_have_attribute("autocomplete", "new-password")
        assert d.loc("[data-act=model-directory]").count() == 0
        d.p.screenshot(path=d.out / "03-empty.png", animations="disabled")
        d.within("dismiss")
        assert not [path for path in writes if path.startswith(("/api/provider/", "/api/publish", "/api/preview"))]
        no_config(s)
        s.record("official base and blank private input; dismissed before saving",
                 production=True, endpoint="https://generativelanguage.googleapis.com/v1beta",
                 providerFormsSubmitted=0, credentialFieldsWritten=0, remoteApiCalls=0)
    assert s.n == 0


if __name__ == "__main__":
    with rig(options()) as studio:
        examine(studio)
