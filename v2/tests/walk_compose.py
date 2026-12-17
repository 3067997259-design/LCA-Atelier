"""Novel, non-template composition via the author CLI, public Render.cmd and official history UI.

Run inside browser_accept.py. Never import a production module or read private storage.
"""

from __future__ import annotations

import hashlib
import json
import statistics
from PIL import Image, ImageChops, ImageStat
from playwright.sync_api import expect


def fingerprint(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def one(run, kind):
    return next(s for s in run["trace"] if s["type"] == "atelier.local." + kind)


def votes(run):
    item = one(run, "Select")
    return item["inputs"]["ballots"], item["detail"]["decision"]


def counts(run, draws=2, judges=3, summary=1):
    expected = {"draws": draws, "judges": judges, "aggregations": summary}
    assert run["counts"] == run["receipt"]["counts"] == run["trace"][-1]["counts"] == expected
    actual = [s["type"].split(".")[-1] for s in run["trace"] if s["status"] == "completed"]
    assert actual.count("Card") == draws
    assert actual.count("Judge") * 3 == judges and actual.count("Select") == summary
    assert not set(actual) & {"Paint", "Agent"}


def audit_votes(run, metrics):
    """Recompute the anonymous order, score mapping and winner from the two downloaded originals."""
    ballots, decision = votes(run)
    batch = ballots["batch"]
    assert len(batch["items"]) == 2 and len(ballots["panel"]) == 3
    assert [v["node"] for v in batch["items"]] == ["night", "dawn"]
    assert ballots["batchHash"] == fingerprint(batch)
    assert decision["ticketsHash"] == fingerprint(ballots)
    aliases, orders, rows = set(), [], [[], []]
    for seat in ballots["panel"]:
        index = seat["assignments"]
        assert len(seat["rows"]) == 2 and set(index.values()) == {0, 1}
        order = []
        for row in seat["rows"]:
            alias = row["alias"]
            assert alias not in aliases and len(alias) == 12
            aliases.add(alias)
            place = index[alias]
            order.append(place)
            assert row["reason"] and row["concern"]
            assert row["metrics"] == metrics[place]
            rows[place].append(row["score"])
        orders.append(order)
    assert orders[0] == orders[1][::-1] == orders[2]
    reduce = {"mean": statistics.mean, "median": statistics.median, "floor": min}[decision["rule"]]
    calculated = [round(reduce(scores), 2) for scores in rows]
    assert [v["score"] for v in decision["results"]] == calculated
    winner = calculated.index(max(calculated)) + 1 if max(calculated) >= decision["threshold"] else None
    assert winner == decision["winner"]
    for i, result in enumerate(decision["results"], 1):
        assert result["reason"] and result["concern"] and result["index"] == i
        assert result["decision"] and result["decision"].startswith("入选") == (winner == i)
    assert run["ready"] == bool(winner)
    return {
        "profile": ballots["profile"],
        "threshold": decision["threshold"],
        "order": orders,
        "scores": calculated,
        "winner": winner,
        "unique_aliases": len(aliases),
    }


def metrics(path):
    with Image.open(path) as original:
        image = original.resize((128, 80), Image.Resampling.BOX)
        intensity = ImageStat.Stat(image.convert("L"))
        color = ImageStat.Stat(image.convert("HSV").getchannel("S"))
        return [round(intensity.mean[0]), round(intensity.stddev[0]), round(color.mean[0])]


def compare(path, selected, *, signed=True):
    """Check all frame pixels, then prove that only the specified area inside changed."""
    margin = 17
    border = (41, 89, 82)
    with Image.open(path) as result, Image.open(selected) as candidate:
        width, height = candidate.size
        assert candidate.mode == result.mode == "RGB"
        assert (width, height) == (1200, 768) and result.size == (width + 2 * margin, height + 2 * margin)
        for region in [
            (0, 0, result.width, margin),
            (0, margin, margin, result.height),
            (0, result.height - margin, result.width, result.height),
            (result.width - margin, margin, result.width, result.height),
        ]:
            assert result.crop(region).getextrema() == tuple((c, c) for c in border)
        inside = result.crop((margin, margin, margin + width, margin + height))
        diff = ImageChops.difference(inside, candidate)
        bounds = diff.getbbox()
        changed = sum(diff.convert("L", (1.0, 1.0, 1.0, 0.0)).histogram()[1:])
        if signed:
            assert bounds and bounds[:2] == (30, 29) and 90 < bounds[2] < 265 and bounds[3] == 82
            assert changed > 2400
            area = inside.crop(bounds)
            colors = dict((color, num) for num, color in area.getcolors(maxcolors=area.width * area.height))
            assert colors[(164, 59, 48)] > 1300 and colors[(255, 247, 222)] > 25
        else:
            assert bounds is None and changed == 0
        return {
            "selected": selected.name,
            "filename": path.name,
            "diff_pixels_inside": changed,
            "bounds_inside": bounds,
            "uniform_frame_pixels": result.width * result.height - width * height,
            "frame_rgb": border,
            "size": result.size,
        }


def open_job(w, run):
    key = run["id"]
    w.loc(f'.run-item[data-job="{key}"]').click()
    w.loc(f'#detail [data-act=retry][data-job="{key}"]').wait_for()


def export_result(w, run, label):
    open_job(w, run)
    w.loc("#detail .history-art img[src]").wait_for()
    path = w.out / (label + ".png")
    with w.p.expect_download() as download:
        w.loc("#detail [data-act=download]").click()
    download.value.save_as(path)
    w.check_png(run, path, label)
    return path


def export_batch(w, run):
    open_job(w, run)
    originals = []
    for i, candidate in enumerate(votes(run)[0]["batch"]["items"], 1):
        label = "compose-candidate-" + str(i)
        path = w.out / (label + ".png")
        button = w.loc("#detail .decisions .thumbnail").nth(i - 1)
        button.locator("img[src]").wait_for()
        assert button.get_attribute("data-sha") == candidate["sha256"]
        button.click()
        w.loc("#modal.viewer img").wait_for()
        with w.p.expect_download() as download:
            w.loc("#modal [data-act=download]").click()
        download.value.save_as(path)
        w.click("dismiss")
        w.check_png(dict(candidate, id=run["id"]), path, label)
        originals.append(path)
    w.screen("compose-candidates")
    return originals


def run_compose(w):
    w.start()
    initial = w.cli("release", "list")
    text = "远山和星光，海上最后一班船 " + w.tag
    title = "两种构图 · " + w.tag
    flow = "twocolor" + w.tag.lower()
    doc = w.cli("flow", "new", title, "--id", flow, "--template", "blank")
    assert doc["rev"] == 1 and doc["graph"] == {"nodes": [], "edges": []}
    summary = {"title": title, "flow": flow, "text": text, "initial": initial["active"]}

    def edit(group, verb, *args):
        nonlocal doc
        old = doc["rev"]
        doc = w.cli(group, verb, flow, *args, "--expect", old)
        assert doc["id"] == flow and doc["rev"] == old + 1
        return doc["graph"]

    def publish(label):
        plan = w.cli("flow", "plan", flow, "--expect", doc["rev"])
        assert plan["hash"] == fingerprint(doc["graph"]) and plan["draws"] == 2
        release = w.cli(
            "release",
            "publish",
            flow,
            "--expect",
            doc["rev"],
            "--epoch",
            plan["epoch"],
            "--approval",
            plan["approval"],
        )
        assert release["epoch"] == plan["epoch"] + 1 and release["previous"] == plan["active"]
        w.write(label + "-graph", doc)
        path = w.external(text, label, release["active"])
        run = w.history[label]
        assert run["graph"] == doc["graph"] and run["request"] == text
        summary[label] = {
            "release": release["active"],
            "run": run["id"],
            "job": run["job"],
            "hash": run["hash"],
            "sha256": run["sha256"],
            "counts": run["counts"],
        }
        return run, path

    def fork(parent, label, mode, *args, expect_reject=False):
        old = w.cli("run", "list")["total"]
        row = w.cli("run", mode, parent["id"], *args, "--wait", ok=not expect_reject)
        if expect_reject:
            assert row["code"] == "run_rejected" and row["status"] == 409
        run = w.detail(row["id"], label)
        assert w.cli("run", "list")["total"] == old + 1
        assert run["parent"] == parent["id"] and run["request"] == text
        assert run["job"] != parent["job"] and run["id"] != parent["id"]
        assert run["state"] == ("rejected" if expect_reject else "delivered")
        counts(run, 0, 3 if mode == "rereview" else 0)
        assert run["finishing"] == ["署名", "装裱"]
        finishing = run["trace"][-3:]
        assert [i["type"].split(".")[-1] for i in finishing] == ["Signature", "Frame", "Output"]
        assert all(i["status"] == ("skipped" if expect_reject else "completed") for i in finishing)
        assert finishing[0]["data"] == {"corner": "left", "name": "晴雨双景"}
        assert finishing[1]["data"] == {"color": "jade", "width": 17}
        if expect_reject:
            assert "sha256" not in run and finishing[-1]["outputs"]["png"]["kind"] == "rejected"
        else:
            assert finishing[-1]["outputs"]["png"]["sha256"] == run["sha256"]
        old_votes, new_votes = votes(parent)[0], votes(run)[0]
        assert new_votes["batch"] == old_votes["batch"]
        if mode == "aggregate":
            assert new_votes == old_votes
        else:
            assert new_votes["id"] != old_votes["id"] and new_votes["profile"] == "color"
        summary[label] = {
            "run": run["id"],
            "parent": parent["id"],
            "job": run["job"],
            "state": run["state"],
            "sha256": run.get("sha256"),
            "counts": run["counts"],
            "unchanged_batch": fingerprint(new_votes["batch"]),
            "same_tickets": new_votes == old_votes,
        }
        return run

    for name, kind, x, y, options in [
        ("brief", "Request", 0, 0, []),
        ("dawn", "Card", 516, -127, ["scene=coast", "palette=dawn", "variant=1"]),
        ("subtitle", "Template", 258, 127, ["pattern=观星 / {text}"]),
        ("night", "Card", 516, 127, ["scene=sky", "palette=twilight", "variant=3"]),
        ("together", "Pair", 774, 0, []),
        ("panel", "Judge", 1032, 0, []),
        ("choose", "Select", 1290, 0, ["threshold=0"]),
        ("border", "Frame", 1548, 0, ["color=jade", "width=17"]),
        ("final", "Output", 1806, 0, []),
    ]:
        extra = [part for value in options for part in ("--param", value)]
        edit("node", "add", kind, "--id", name, "--x", x, "--y", y, *extra)
    for wire, src, dst in [
        ("sea", "brief.text", "dawn.text"),
        ("sky", "brief.text", "subtitle.text"),
        ("copy", "subtitle.text", "night.text"),
        ("right", "dawn.image", "together.second"),
        ("left", "night.image", "together.first"),
        ("batch", "together.batch", "panel.batch"),
        ("scores", "panel.ballots", "choose.ballots"),
        ("post", "choose.image", "border.image"),
        ("finish", "border.image", "final.image"),
    ]:
        edit("edge", "connect", src, dst, "--id", wire)
    before = w.graph(flow, "compose-pre-insert")
    old = w.cli("run", "list")["total"]
    bad = w.cli(
        "edge", "insert", flow, "scores", "Signature", "--id", "wrong", "--expect", doc["rev"], ok=False
    )
    assert bad["code"] == "port_type" and bad["status"] == 422 and bad["edge"] == "scores"
    assert before == w.graph(flow) and old == w.cli("run", "list")["total"]
    summary["rejected_edit"] = bad
    inserted = edit(
        "edge",
        "insert",
        "post",
        "Signature",
        "--id",
        "sign",
        "--param",
        "name=晴雨双景",
        "--param",
        "corner=left",
    )
    edges = {e["id"]: e for e in inserted["edges"]}
    assert len(inserted["nodes"]) == 10 and len(inserted["edges"]) == 10
    assert edges["post"]["source"] == "sign" and edges["post"]["target"] == "border"
    assert any(e["source"] == "choose" and e["target"] == "sign" for e in inserted["edges"])
    assert all(edges[e["id"]] == e for e in before["graph"]["edges"] if e["id"] != "post")
    assert w.cli("flow", "validate", flow, "--expect", doc["rev"])["hash"] == fingerprint(inserted)
    assert w.cli("run", "list")["total"] == old
    w.event("compose-graph", name=title, rev=doc["rev"], rejected_code=bad["code"])
    signed, path = publish("compose-signed")
    counts(signed)
    order = [step["id"] for step in signed["trace"]]
    assert order.index("dawn") < order.index("night")
    by_id = {i["id"]: i for i in signed["trace"]}
    assert by_id["dawn"]["detail"]["text"] == text and by_id["night"]["detail"]["text"] == "观星 / " + text
    batch = by_id["together"]["outputs"]["batch"]
    assert batch["items"] == [by_id[k]["outputs"]["image"] for k in ("night", "dawn")]
    assert len({i["sha256"] for i in batch["items"]}) == 2
    summary["draw_order"] = [s for s in order if s in {"dawn", "night"}]
    summary["batch_order"] = [i["node"] for i in batch["items"]]
    assert votes(signed)[0]["batch"] == batch
    w.event("compose-order", draw=summary["draw_order"], batch=summary["batch_order"])

    # Remove the signature and publish the unmarked version before all history forks.
    edit("flow", "replace", "sign", "--with", "bypass")
    plain, plain_path = publish("compose-plain")
    counts(plain)
    assert plain["sha256"] != signed["sha256"] and plain["finishing"] == ["装裱"]
    assert votes(plain)[1]["winner"] == votes(signed)[1]["winner"]
    assert all(a["sha256"] == b["sha256"] for a, b in zip(votes(plain)[0]["batch"]["items"], batch["items"]))

    # Reuse a Card output twice. The extra choice after the jury must not be silently
    # dropped by a historical fork. The current implementation can only replay linear tails.
    hand = 3 - votes(plain)[1]["winner"]
    other = batch["items"][hand - 1]
    edit("edge", "disconnect", "post")
    edit("node", "add", "Pair", "--id", "mix")
    edit("node", "add", "Pick", "--id", "force", "--param", "index=2")
    edit("edge", "connect", "choose.image", "mix.first")
    edit("edge", "connect", other["node"] + ".image", "mix.second")
    edit("edge", "connect", "mix.batch", "force.batch")
    edit("edge", "connect", "force.image", "border.image")
    probe = w.cli("run", "preview", flow, "--from", plain["id"], "--expect", doc["rev"], "--wait")
    fanout = w.detail(probe["id"], "compose-after-choice")
    counts(fanout)
    assert not fanout["canReview"] and fanout["reviewUnavailable"]
    assert one(fanout, "Pick")["outputs"]["image"]["sha256"] == other["sha256"]
    old = w.cli("run", "list")["total"]
    error = w.cli("run", "rereview", fanout["id"], "--profile", "color", "--wait", ok=False)
    assert error["status"] == 409 and error["code"] == "reuse" and old == w.cli("run", "list")["total"]
    summary["rejected_nonlinear_fork"] = error
    assert edit("flow", "restore", "--rev", plain["rev"]) == plain["graph"]

    # Explicitly select the candidate that lost the original vote.
    edit("flow", "replace", "panel", "choose", "--with", "Pick", "--id", "manual", "--param", f"index={hand}")
    manual, manual_path = publish("compose-manual")
    counts(manual, 2, 0, 0)
    assert not manual["canReview"]
    assert one(manual, "Pick")["outputs"]["image"]["sha256"] == other["sha256"]
    assert manual["sha256"] == fanout["sha256"] != plain["sha256"]
    summary["compose-manual"]["pick"] = hand
    summary["compose-manual"]["same_as_second_choice"] = fanout["id"]
    old = w.cli("run", "list")["total"]
    denied = w.cli("run", "aggregate", manual["id"], "--threshold", 0, "--wait", ok=False)
    assert denied["status"] == 409 and denied["code"] == "reuse" and old == w.cli("run", "list")["total"]
    summary["rejected_manual_fork"] = denied
    # Flipping Pair swaps the diagram's meaning without touching the Pick node.
    edit("node", "set", "together", "reverse=true")
    preview = w.cli("run", "preview", flow, "--from", manual["id"], "--expect", doc["rev"], "--wait")
    reversed_pair = w.detail(preview["id"], "compose-reverse")
    counts(reversed_pair, 2, 0, 0)
    assert reversed_pair["sha256"] == plain["sha256"] != manual["sha256"]
    assert [x["node"] for x in one(reversed_pair, "Pair")["outputs"]["batch"]["items"]] == ["dawn", "night"]
    assert one(reversed_pair, "Pick")["data"] == one(manual, "Pick")["data"]
    summary["reversed_without_changing_pick"] = reversed_pair["sha256"]
    assert edit("flow", "restore", "--rev", manual["rev"]) == manual["graph"]
    w.stop()
    w.start()
    assert w.graph(flow)["graph"] == doc["graph"] and w.cli("release", "list")["active"] == manual["release"]
    w.event("compose-restart", name=title, active=manual["release"])

    reviewed = fork(signed, "compose-reviewed", "rereview", "--profile", "color", "--threshold", 0)
    recomputed = fork(reviewed, "compose-floor", "aggregate", "--rule", "floor", "--threshold", 0)
    rejected = fork(recomputed, "compose-rejected", "aggregate", "--threshold", 100, expect_reject=True)
    revived = fork(rejected, "compose-revived", "aggregate", "--rule", "floor", "--threshold", 0)
    assert revived["sha256"] == recomputed["sha256"]
    assert w.cli("release", "list")["active"] == manual["release"]
    w.event("compose-frozen", name=title, persisted_approval=manual["release"], old_source=signed["release"])

    with w.browser_page():
        w.tab("history")
        originals = export_batch(w, signed)
        evidence = {
            name: export_result(w, run, name)
            for name, run in [
                ("compose-reviewed", reviewed),
                ("compose-floor", recomputed),
                ("compose-revived", revived),
            ]
        }
        open_job(w, rejected)
        expect(w.loc("#detail [data-act=download]")).to_have_count(0)
        expect(w.loc("#detail .history-art")).to_have_count(0)
        expect(w.loc("#detail .decisions .thumbnail")).to_have_count(2)
        w.screen("compose-no-delivery")
        open_job(w, recomputed)
        w.loc("#detail .history-art img[src]").wait_for()
        w.screen("compose-fork")
        open_job(w, fanout)
        expect(w.loc("#detail .decisions[data-step=choose]")).to_contain_text("本组入选")
        choice = w.loc("#detail .picked[data-step=force]")
        expect(choice).to_contain_text("从 mix 取第 2 稿")
        expect(choice).to_contain_text(other["node"])
        expect(choice).to_contain_text(other["sha256"][:8])
        choice.scroll_into_view_if_needed()
        w.screen("compose-second-choice")
        w.tab("canvas")
        w.load(flow, title)
        w.loc(".node.Pick").wait_for()
        expect(w.loc(".node.Card")).to_have_count(2)
        expect(w.loc(".node.Judge")).to_have_count(0)
        w.screen("compose-manual-canvas")
    values = [metrics(p) for p in originals]
    summary["metrics"] = values
    for label, run in [
        ("compose-signed", signed),
        ("compose-plain", plain),
        ("compose-reviewed", reviewed),
        ("compose-floor", recomputed),
        ("compose-rejected", rejected),
        ("compose-revived", revived),
    ]:
        summary[label]["votes"] = audit_votes(run, values)
    for label, output in [
        ("compose-signed", path),
        ("compose-plain", plain_path),
        ("compose-manual", manual_path),
        *evidence.items(),
    ]:
        picked = hand if label == "compose-manual" else summary[label]["votes"]["winner"]
        summary[label]["pixels"] = compare(
            output, originals[picked - 1], signed=label not in {"compose-plain", "compose-manual"}
        )
    before_restore = w.cli("release", "list")
    restored = w.cli("release", "rollback", initial["active"], "--epoch", before_restore["epoch"])
    assert restored["active"] == initial["active"] and w.graph(flow)["graph"] == doc["graph"]
    summary["restored"] = restored
    summary["ok"] = True
    w.write("compose-summary", summary)
    w.event(
        "M1-compose",
        name=title,
        draw_order=summary["draw_order"],
        candidate_order=summary["batch_order"],
        no_extra_drawing=[s["counts"]["draws"] for s in [reviewed, recomputed, rejected, revived]],
        recovered_image=revived["sha256"],
        restored=restored["active"],
    )
