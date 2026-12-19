"""Fresh Chrome workspace, disabled dummy connection, no external calls or approvals."""
from pathlib import Path
import sys

from playwright.sync_api import expect

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gemini_fixture import options, rig, PROTOCOL  # noqa: E402
from probe_model_canvas import Desk  # noqa: E402


def examine(s):
    del s.env["ATELIER_TEST_CA"]
    s.args.width, s.args.height = 1360, 900
    with Desk(s).open() as d:
        d.present()
        d.within("model-google")
        expect(d.field("proxyPort")).to_be_visible()
        expect(d.field("proxyPort")).to_have_value("")
        d.field("base").fill("https://custom.example/v1beta")
        expect(d.field("proxyPort")).to_be_hidden()
        d.field("base").fill("https://generativelanguage.googleapis.com/v1beta")
        d.field("id").fill("localTest")
        d.field("enabled").uncheck()
        d.field("proxyPort").fill("7897")
        d.submit(close=False)
        expect(d.loc(".cfg-panel")).to_contain_text("127.0.0.1:7897")
        row = s.api("providers")["connections"][0]
        assert row["proxyPort"] == 7897 and not row["configured"] and not row["enabled"]
        assert row["protocol"] == PROTOCOL
        s.record("official proxy option saved, custom hidden, no credential", port=row["proxyPort"])
    s.start()

    def cmd(*args):
        return s.cmd("atelier.cmd", *args)

    assert cmd("connection", "list")["connections"][0]["proxyPort"] == 7897
    direct = cmd("connection", "set", "localTest", "--direct", "--expect", "1")
    assert not direct.get("proxyPort")
    # Only use a synthetic value for local estimate. No run/approval/directory request.
    key = "fixture-local-transport-12345"
    s.keys.append(key)
    connected = s.change("connection", "localTest", rev=2, key=key, enabled=True)
    s.model(connection="localTest", builtin=True, aspect_ratio="3:4", image_size="1K")
    s.create(paint={"preset": "normal"})
    args = ("run", "estimate", "demo", "合成纸舟", "--expect", "1")
    first = cmd(*args)
    assert "proxyPort" not in first["actions"][0]
    patched = cmd("connection", "set", "localTest", "--proxy-port", "7897", "--expect", "3")
    assert patched["configured"] and patched["keyRef"] == connected["keyRef"]
    after = cmd(*args)
    assert after["count"] == 1 and after["actions"][0]["proxyPort"] == 7897
    assert first["actions"][0]["target"] == after["actions"][0]["target"]
    assert "127.0.0.1:7897" in cmd("connection", "directory", "localTest", "--expect", "4")["route"]
    assert s.n == 0 and not s.api("providers")["grants"]
    s.record("reopen, direct, proxy preserving key binding, single-action preview", sent=0)


if __name__ == "__main__":
    with rig(options()) as studio:
        examine(studio)
