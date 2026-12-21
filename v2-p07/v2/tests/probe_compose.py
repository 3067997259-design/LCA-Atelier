"""Exercise actual structured graph wiring and rechecking with loopback TLS."""
from __future__ import annotations
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gemini_fixture import HEX, MODEL, OLD_MODEL, OPENAI, options, rig  # noqa: E402
from model_fixture import encode  # noqa: E402


def run(s, *args, expect=None):
    reply = s.cmd("atelier.cmd", *map(str, args), check=expect is None)
    if expect is not None:
        assert reply.get("code") in expect, reply.get("code")
    return reply


def set_fields(s, flow, rev, key, *settings):
    return run(s, "node", "set", flow, key, *settings, "--expect", rev)


def save(s, flow, g):
    doc = s.api("flows/" + flow)
    return s.api("save", dict(flow=flow, rev=doc["rev"], graph=g, name=doc["name"]))


def layout(s):
    s.start().enroll(aspect_ratio="3:4", image_size="1K")
    s.model(kind="text", ref="pen", profile="author")
    s.model(ref="small", profile="old", model=OLD_MODEL, aspect_ratio="3:4")
    s.model(ref="narrow", profile="restricted", aspect_ratios=["", "1:1"], image_size="1K")
    s.connect("elsewhere", protocol=OPENAI)
    s.change("model", "square", connection="elsewhere", modelId="gpt-image-1.5",
             capability="image", builtin=True)
    s.change("preset", "square", model="square", size="1024x1024", quality="low")
    run(s, "flow", "new", "请求与双线", "--id", "layout", "--template", "layout")
    set_fields(s, "layout", 1, "rewrite", "preset=author", "instruction=同一个构图指令")
    set_fields(s, "layout", 2, "paint", "preset=normal")
    body = dict(flow="layout", rev=3, request="灯下的纸舟 " + HEX())
    preview = s.api("estimate", body)
    assert preview["count"] == 2 and s.n == 0
    text, image = preview["actions"]
    assert "下游绘图模型能力与参数约束" in text["system"] and "1K" in text["system"]
    assert all(x not in text["system"] for x in [MODEL, s.lab.base, "normal", "author", "atelier.local", "127.0.0.1"])
    sizes = text["downstream"]["fields"]["image_size"]
    assert {k: sizes[k] for k in ("locked","value","omitted")} == dict(locked=True, value="1K", omitted=False)
    assert "1K" in sizes["supported"]
    assert image["ratioBinding"]["pending"] and image["pending"] and not image["aspect_ratio"]
    s.write("estimate.json", {k:v for k,v in preview.items() if k!="approval"})
    for mode, want in [("ratio_portrait", "3:4"), ("ratio_landscape", "16:9")]:
        s.lab.set(mode)
        completed = s.preview(body)
        a,b = s.lab.rows()[-2:]
        assert a["system"] == text["system"] and a["marker"] in b["prompt"]
        assert b["aspect_ratio"] == want and b["image_size"] == "1K"
        assert completed["actions"][-1]["request"]["aspect_ratio"] == want
        s.claim(completed, mode)
        s.record("two real runner edges", mode=mode, ratio=want, run=completed["id"], marker=a["marker"])
    assert s.n == 4
    s.publish(completed, cap=2)
    assert s.n == 4
    s.lab.set("ratio_portrait")
    status, order = s.send(HEX(), "发布后不同的比例")
    assert status == 202
    public = s.wait(order)
    assert s.lab.rows()[-1]["aspect_ratio"] == "3:4" and s.n == 6
    s.claim(public, "published", public=True)
    s.activate("V1")
    s.record("publication reused receipt; new order re-evaluated a typed field", run=public["id"])
    for bad in ["ratio_extra", "ratio_type", "ratio_empty", "ratio_missing", "ratio_invalid"]:
        s.lab.set(bad)
        before = s.n
        failed = s.preview(body, expected="failed")
        assert failed["code"] == "schema_output", failed.get("code")
        assert s.n == before + 1 and s.lab.rows()[-1]["model"] == text["model"]
        states = [t["state"] for t in failed["actions"]]
        assert states == ["confirmed","released"], states
        s.record("out of contract; no image request", fixture=bad, states=states, run=failed["id"])
    s.lab.set("ratio_landscape")
    partial = s.preview(dict(body, stopAt="rewrite"), expected="partial")
    before = s.n
    assert before == 12
    assert partial["actions"][0]["output"]["values"]["ratio"] == "16:9"
    s.deny("plan",dict(flow="layout",rev=3,probeRun=partial["id"]),"probe")
    run(s, "node", "freeze", "layout", "rewrite", "--run", partial["id"], "--id", "cached", "--expect", 3)
    s.stop()
    s.start()
    assert before == s.n
    body["rev"] = 4
    fixed = s.api("estimate",body)
    assert fixed["count"] == 1 and fixed["actions"][0]["aspect_ratio"] == "16:9"
    assert not fixed["actions"][0]["ratioBinding"]["pending"]
    s.deny("estimate", dict(body,request="偷偷改输入"),"fixed_input")
    set_fields(s, "layout", 4, "paint", "preset=restricted")
    s.deny("estimate", dict(body,rev=5), "fixed_input")
    set_fields(s, "layout", 5, "paint", "preset=old")
    s.deny("estimate", dict(body,rev=6), "capability")
    set_fields(s, "layout", 6, "paint", "image_size=omit")
    frozen = s.preview(dict(body,rev=7))
    assert s.n == before + 1 and s.lab.rows()[-1]["model"] == OLD_MODEL
    assert s.lab.rows()[-1]["aspect_ratio"] == "16:9" and not s.lab.rows()[-1].get("image_size")
    s.claim(frozen, "frozen")
    s.record("fixed both output handles and reopened, changed model without rerunning text", parent=partial["id"],
             run=frozen["id"], imageOnly=1)
    run(s, "edge", "disconnect", "layout", "e3", "--expect", 7)
    s.deny("estimate", dict(body,rev=8), "unbound")
    set_fields(s, "layout", 8, "paint","aspect_ratio=3:4")
    pinned = s.preview(dict(body,rev=9))
    assert s.n == before + 2 and s.lab.rows()[-1]["aspect_ratio"] == "3:4"
    s.record("disconnected enum, changed to fixed setting", run=pinned["id"])
    return s.n


def details(s):
    """Build a multi-port workflow through the product CLI. No direct graph mutations."""
    before = s.n
    name = "types"
    run(s, "flow","new","多口示例","--id", name, "--template","blank")
    index = 1

    def edit(*command, expect=None):
        nonlocal index
        layer, verb, *args = command
        ret = run(s, layer, verb, name, *args, "--expect", index, expect=expect)
        if expect is None:
            index += 1
        return ret

    edit("node","add","Request","--id","source")
    edit("node","add","LLM","--id","make","--param","preset=author","--param","readDownstream=true")
    base = ["--field", "window=aspect_ratio:enum:16:9,3:4", "--field", "desc=viewpoint:string",
            "--field", "flag=indoor:bool", "--field", "step=floor:number?", "--field", "season=season:enum:春,夏,秋,冬?"]
    edit("node","schema","make",*base)
    query = run(s,"node","list",name)
    assert [p["key"] for p in query["ports"]["make"]["outputs"]] == [
        "text","f_window","f_desc","f_flag","f_step","f_season"]
    edit("edge","connect","source.text","make.text","--id","start")
    prev = "make"
    for field, kind, label in [("desc","string","视角"),("flag","bool","室内"),("step","number","楼层"),
                               ("season","enum","季节")]:
        edit("node","add","Detail","--id",field,"--param","caption="+label,"--param","valueType="+kind)
        edit("edge","connect",prev+".text",field+".text","--id",field+"Line")
        edit("edge","connect","make.f_"+field,field+".value","--id",field+"Value")
        prev = field
    edit("node","add","Generate","--id","produce","--param","preset=normal","--param","aspect_ratio=upstream")
    edit("node","add","Output","--id","exit")
    edit("edge","connect",prev+".text","produce.text","--id","toPaint")
    edit("edge","connect","make.f_flag","produce.ratio","--id","bad",expect=["port_type"])
    edit("edge","connect","make.f_window","produce.ratio","--id","shape")
    edit("edge","connect","produce.image","exit.image","--id","toEnd")
    edit("node","schema","make",*base[:-2],expect=["unknown_port"])
    edit("node","schema","make",*base,"--field","path=file:string",expect=["structure"])
    edit("node","schema","make",*base,"--field","desc=dup:string",expect=["structure"])
    edit("node","schema","make",*base,"--field","more=floor:bool",expect=["structure"])
    base[3] = "desc=camera:string"
    edit("node","schema","make",*base)
    assert any(e["sourceHandle"]=="f_desc" and e["target"]=="desc" for e in run(s,"edge","list",name)["edges"])
    path = s.temp / "graph.json"
    run(s,"flow","show",name,"--out",path)
    exported = json.loads(path.read_bytes())
    assert "https://" not in json.dumps(exported) and len(exported["graph"]["edges"]) == 12
    s.export("typed-graph.json",path.read_bytes())
    s.lab.set("text_raw")
    raw = dict(prompt="图幅测试 "+HEX(),aspect_ratio="3:4",camera="北面",indoor=False,floor=0)
    body = dict(flow=name,rev=index,request=encode(raw))
    assert s.api("estimate",body)["actions"][1]["ratioBinding"]["allowed"] == ["3:4","16:9"]
    assert s.n == before
    trial = s.preview(body)
    assert s.n == before + 2
    desired = raw["prompt"] + "\n视角 北面\n室内 false\n楼层 0"
    assert s.lab.rows()[-1]["prompt"] == desired
    s.claim(trial,"typed")
    s.record("typed ports via CLI, optional missing, stable rename, falsy values preserved",
             rev=index, run=trial["id"], text=desired)
    for label, value in [("extra", dict(raw, hidden=1)), ("wrong type",dict(raw,indoor=0)),
                         ("missing required",{k:v for k,v in raw.items() if k!="camera"}),
                         ("null optional",dict(raw,season=None)),("enum",dict(raw,season="回暖")),
                         ("empty prompt",dict(raw,prompt=" ")),("number outside range",dict(raw,floor=1_000_001)),
                         ("nested", dict(raw,camera={"text":"北"}))]:
        pre = s.n
        denied = s.preview(dict(body,request=encode(value)),expected="failed")
        assert denied["code"] == "schema_output" and s.n == pre+1
        s.record("typed rejection at response", reason=label, run=denied["id"], images=0)
    edit("node","freeze","make","--run",trial["id"],"--id","fixed")
    s.stop()
    s.start()
    pre=s.n
    pinned = s.preview(dict(body,rev=index))
    assert s.lab.rows()[-1]["prompt"] == desired and s.n == pre+1
    s.record("rechecked frozen values after restart", run=pinned["id"], text=desired)
    return s.n


def skills(s):
    s.start().enroll(aspect_ratio="1:1",image_size="1K")
    s.model(kind="text", ref="pen", profile="author")
    instruction = "薄雾与晨光 " + HEX()
    paint = "冷色水彩，纸张纹理 " + HEX()
    revised = "橘色夜景 " + HEX()
    path = s.temp/"style.txt"
    path.write_text(instruction, encoding="utf8")
    a = run(s,"skill","add","film","--name","分镜","--file",path)
    b = run(s,"skill","copy","film","--from-rev",1,"--id","light","--name","用色")
    assert a["sha256"] == b["sha256"] and b["source"]=="film"
    c = run(s,"skill","set","light","--expect",1,"--content",paint)
    assert c["rev"]==2 and c["sha256"]!=a["sha256"]
    run(s,"skill","set","light","--expect",1,"--content","并发编辑",expect=["conflict"])
    run(s,"skill","add","unsafe","--content","https://example.invalid/",expect=["unsafe_field"])
    assert len(run(s,"skill","list")["skills"])==2
    s.create("shading","rewrite",rewrite=dict(preset="author",readDownstream=True,skill="film"),
             paint=dict(preset="normal",skill="light"))
    data = dict(flow="shading",rev=1,request="一张纸条 "+HEX())
    est = s.api("estimate",data)
    t,g = est["actions"]
    assert instruction in t["system"] and paint not in t["system"]
    assert paint in g["previewText"] and instruction not in g["previewText"]
    assert s.n == 0 and t["skill"]["sha256"]==a["sha256"]
    trial = s.preview(data)
    first,second = s.lab.rows()
    assert instruction in first["system"] and paint not in first["system"] and instruction not in second["prompt"]
    assert paint in second["prompt"] and first["marker"] in second["prompt"]
    s.claim(trial, "skill-v2")
    s.publish(trial,cap=2)
    oldPlan = s.plan(trial)
    stale = s.approved(data)
    run(s,"skill","set","light","--expect",2,"--content",revised)
    s.deny("preview",stale,"approval")
    s.deny("publish",dict(oldPlan,grant=dict(acceptCost="count",acceptOutput="variable",cap=2,parallel=1,hours=1)),
           "probe","skill_changed")
    status,error = s.send("no-replay","换资料后")
    assert status==409 and s.n==2, (status,error.get("code"))
    assert s.wait(trial)["actions"][-1]["spec"]["skill"]["content"]==paint
    s.activate("V1")
    s.record("editing a Skill invalidates old preflight and new orders; history still v2", run=trial["id"])
    trial3 = s.preview(data)
    assert revised in s.lab.rows()[-1]["prompt"] and paint not in s.lab.rows()[-1]["prompt"]
    s.claim(trial3,"skill-v3")
    assert s.n==4
    r=run(s,"skill","rollback","light","--from-rev",2,"--expect",3)
    assert r["rev"]==4 and r["sha256"]==c["sha256"]
    run(s,"skill","set","light","--expect",4,"--disable")
    s.deny("estimate",data,"skill_disabled")
    s.stop()
    s.start()
    history = run(s,"skill","history","light")
    s.write("history.json",history)
    assert len(history["versions"])==5 and history["versions"][0]["enabled"] is False
    s.record("rollback adds revision, disable blocks, read history after restart", rev=5)
    set_fields(s,"shading",1,"paint","skill=")
    set_fields(s,"shading",2,"rewrite","skill=")
    old = s.preview(dict(data,rev=3))
    payload = encode(s.lab.rows()[-2:])
    assert all(k not in payload for k in [revised,paint,instruction]) and s.n==6
    s.record("both skills removed, no residual content",run=old["id"])
    return s.n


if __name__=="__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--case",choices=["structure","skills","layout"],default="structure")
    args = options(p)
    with rig(args) as studio:
        if args.case=="skills":
            skills(studio)
        else:
            layout(studio)
            if args.case=="structure":
                details(studio)
