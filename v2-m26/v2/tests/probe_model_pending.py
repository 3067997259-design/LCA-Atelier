"""Author actions while a real HTTP exchange is outstanding. Isolated lab only."""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import sys
import time

from playwright.sync_api import expect

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model_fixture import HEX, options, rig  # noqa: E402
from probe_model_steps import Steps  # noqa: E402


def prepare(w):
    w.present()
    w.connection()
    w.setup("text", "script", "writer")
    flow = w.new("rewrite")
    w.apply("LLM", "script")
    text = "窗台上放着一张绿色车票 " + HEX()
    w.loc("#request").fill(text)
    w.click("plan")
    expect(w.loc("#toast")).to_contain_text("预设")
    assert w.a.n == 0
    w.edit("LLM")
    w.a.lab.set(mode="text_raw")
    job = w.try_model("01-text-only", step=True, expected="partial")
    assert len(job["actions"]) == w.a.n == 1
    assert text in job["actions"][0]["output"]["text"]
    w.a.record("only a writer configured, ran to text through the UI", flow=flow, run=job["id"])
    return job


def draw(w, job, delay):
    a = w.a
    w.history(job["id"])
    w.loc("#detail [data-act=restore-trial]").click()
    expect(w.loc("#request")).to_have_value(job["request"])
    w.edit("LLM")
    w.loc("#modelInspector [data-act=model-freeze]").click()
    w.submit()
    w.loc(".node.FixedText").wait_for()
    w.close_inspector()
    w.present()
    w.setup()
    w.apply("Generate", "poster")
    a.lab.set(delay=delay)
    w.loc("#try").click()
    w.field("confirmed").check()
    w.screen("02-single-image")
    with w.p.expect_response(lambda r: r.url == w.origin + "/api/preview") as event:
        w.submit()
    assert event.value.status == 202
    trial = event.value.json()
    a.lab.wait(2)
    started = time.monotonic()
    assert a.n == 2
    expect(w.loc("#try")).to_be_disabled()
    expect(w.loc("#publish")).to_be_disabled()
    w.edit("Generate")
    w.loc("#p-quality").select_option("high")
    w.loc("#nodeForm button[type=submit]").click()
    expect(w.loc("#inspector")).to_be_hidden()
    w.loc("#save").click()
    expect(w.loc("#save")).to_be_disabled()
    expect(w.loc("#draft")).to_contain_text("r" + str(trial["rev"] + 1))
    w.screen("03-edit-during-send")
    saved = a.api("flows/" + job["flow"])
    assert any(n["data"].get("quality") == "high" for n in saved["graph"]["nodes"])
    assert a.api("runs/" + trial["id"])["pending"]
    w.present()
    w.within("manage", "grant")
    w.screen("04-reserved")
    w.within("return-canvas")
    elapsed = time.monotonic() - started
    assert elapsed < delay and a.n == 2
    a.record(
        "canvas edited and saved, grant reviewed during provider wait",
        seconds=elapsed,
        trial=trial["id"],
        trial_rev=trial["rev"],
        saved_rev=saved["rev"],
    )
    job2 = a.wait(trial, timeout=delay + 45)
    expect(w.loc("#try")).to_be_enabled(timeout=14000)
    expect(w.loc("#last")).to_contain_text("改动前")
    expect(w.loc(".Output.stale")).to_have_count(1)
    expect(w.loc("#draft")).to_contain_text("r" + str(trial["rev"] + 1))
    w.screen("05-original-revision")
    w.loc("#publish").click()
    expect(w.loc("#toast")).to_contain_text("完整成功试跑")
    w.history(trial["id"])
    w.download("history.png", "download", job2["sha256"])
    assert a.n == 2 and a.api("state")["active"] == "V1"
    a.claim(job2, "slow")
    row = a.lab.rows()[-1]
    seconds = (
        datetime.fromisoformat(row["completed_utc"]) - datetime.fromisoformat(row["received_utc"])
    ).total_seconds()
    assert seconds >= delay and row["quality"] == "medium" and job2["rev"] + 1 == saved["rev"]
    assert row["prompt"] == "薄荷色与木纹\n" + job["actions"][0]["output"]["text"]
    a.record(
        "PASS isolated old revision delivered, never overwrote new draft",
        provider_seconds=seconds,
        delivered=job2["sha256"],
        actual_quality=row["quality"],
        now_selected="high",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=800)
    parser.add_argument("--seconds", type=int, default=93)
    args = options(parser)
    assert 12 <= args.seconds <= 130
    with rig(args) as studio:
        w = Steps(studio)
        with w.open():
            job = prepare(w)
        with w.open():
            draw(w, job, args.seconds)
