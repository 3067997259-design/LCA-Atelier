"""Single-file, script-free scene review using redacted project documents only."""
import base64
from html import escape as esc

from .common import check, encode, fail, fields, sha
from .media import png_bytes
from .scenelab import compile_scene, render_scene
from .scenelab_exchange import export_project
from .scenelab_model import validate


def build(lab, params):
    fields(params, ("id","rev"),("id","rev"))
    doc = lab.export(params)
    check(len(doc["shots"])<=24, "离线逐镜对照一次最多 24 幕，请拆分场景后导出。", "limits")
    # Per-shot portable files omit previous. Validate history against the full
    # ordered project before dropping links or copying a prior frame's values.
    for issue in validate(doc)["issues"]:
        if issue["code"] in ("future_history", "future_reference"):
            fail(f"请先修正「{issue['shot']}」的时序。"+issue["message"],
                 issue["code"], path=issue["path"], shot=issue["shot"])
    encoded = encode(doc).encode()
    pkg = base64.b64encode(encoded).decode()
    header = f"""<!doctype html><html lang="zh-Hans"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';img-src data:;style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(doc['title'])} · 镜头表</title>
<style>
*{{box-sizing:border-box}} body{{background:#12151a;color:#f3f4f5;font:16px/1.65 system-ui,"Microsoft YaHei",sans-serif;
max-width:1500px;margin:3em auto;padding:0 4%}} section{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(460px,100%),1fr));gap:24px}}
article{{background:#1d222b;border-radius:12px;overflow:hidden}} img{{width:100%;display:block}} small{{color:#99bcb6}}
a,summary{{color:#ffd094}} header{{margin-bottom:2em}} summary{{cursor:pointer}} div{{padding:1.2em}} h1,h2,p{{margin:.4em 0}}
p,code{{overflow-wrap:anywhere}} h2{{font-size:1.2em}} li{{margin-bottom:.3em}}</style>
<header><small>ATELIER　 /　镜头表　·　场景 r{params['rev']}</small><h1>{esc(doc['title'])}</h1>
<p>{esc(doc['world'])}　/　{esc(doc['branch'])}　/　{esc(doc['event'])}　·　{len(doc['shots'])} 幕</p>
<p>本机合成示意图，用于核对空间和时间。与模型效果、作品采用及世界事实分开记录。</p>
<a download="scene-r{params['rev']}.json" href="data:application/json;base64,{pkg}">保存可在新库导入的场景 JSON</a>
<small>　内容摘要 {sha(encoded)[:16]}　仅本机，未附素材与授权</small></header><section>"""
    pages = []
    history = {}
    for i, s in enumerate(doc["shots"],1):
        subset = export_project(doc,s["id"])
        c = compile_scene(subset,s["id"])
        g = c["geometry"]
        raw = png_bytes(render_scene(subset, s["id"], width=900, height=600))
        content = base64.b64encode(raw).decode()
        attrs = {"视角":"第一人称" if s["view"]=="first_person" else "第三人称",
                 "所见日":s.get("asOfDay") or s.get("day"),
                 "机位":"反打" if s.get("camera",{}).get("reverse") else "正打",
                 "窗墙":(g.get("window") or {}).get("wall"),
                 "画面窗位":(g.get("window") or {}).get("screen")}
        names = {p["id"]:p["name"] for p in subset["people"]+subset["objects"]}
        for actor in s["cast"]:
            if actor["visible"]:
                k=actor["id"]
                for key,label in (("outfit","服装"),("pose","姿态"),("action","动作"),("emotion","情绪")):
                    if actor.get(key) is not None:
                        attrs[f"{names.get(k,k)} ({k}) · {label}"]=actor[key]
        for prop in s["props"]:
            if not prop["visible"]:
                continue
            k=prop["id"]
            for key,label in (("version","版本"),("holder","持有人"),("identity","实例关系"),
                              ("location","位置"),("cover","封面"),("crease","折痕")):
                if key in prop:
                    attrs[f"{names.get(k,k)} ({k}) · {label}"]=prop[key]
        prev = s.get("previous")
        old = history.get(prev, {})
        def value(v):
            return esc("无" if v is None else "是" if v is True else "否" if v is False else str(v))
        rows=[]
        for key in dict.fromkeys([*attrs,*old]):
            now, before = attrs.get(key),old.get(key)
            detail=value(now) if not old or now==before else f"{value(before)} → {value(now)}"
            rows.append(f"<li>{esc(key)}　{detail}</li>")
        history[s["id"]]=attrs
        pages.append(f"""<article><img alt="{esc(s['title'])}" src="data:image/png;base64,{content}"><div>
        <small>{i:02}　/　{esc(s['id'])}　·　第 {value(s.get('day'))} 天 · 依据日 {value(attrs['所见日'])}</small>
        <h2>{esc(s['title'])}</h2><p>{esc(c['request'])}</p>
        <details open><summary>{'与 '+esc(prev)+' 对照' if old else '本幕依据'}</summary><ul>{''.join(rows)}</ul></details>
        <small>PNG　{sha(raw)[:20]} · 编译 {esc(c['digest'][:20])}</small></div></article>""")
    return dict(html=header+"".join(pages)+"</section></html>",count=len(pages),digest=sha(encoded))
