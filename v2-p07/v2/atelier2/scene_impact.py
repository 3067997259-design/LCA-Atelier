"""Compare author-side inputs for an estimated branch. Never treat a projection as a cache hit."""
from __future__ import annotations

from collections import defaultdict, deque

from . import graph
from .catalog import PREFIX, TYPES
from .common import digest


def _wiring(doc):
    inputs = defaultdict(dict)
    for edge in doc["edges"]:
        inputs[edge["target"]][edge["targetHandle"]] = (edge["source"], edge["sourceHandle"])
    return inputs


def _request(snapshot, doc):
    channel = "request" if any(n["type"] == PREFIX+"ShotBrief" for n in doc["nodes"]) else "draw"
    return snapshot["compiled"][channel]


def branch(old, current):
    """Summarize differences without returning earlier private data or any provider credentials.

    Direct covers static inputs, selected versions, and port-sensitive reads of the frozen
    snapshot. Propagation is conservative: runtime branches can still skip any of these nodes.
    Layout and edge IDs are never input dependencies.
    """
    former, now = old["lock"]["scene"], current["lock"]["scene"]
    a, b = former["snapshot"], now["snapshot"]
    before, after = old["graph"], current["graph"]
    diff = graph.difference(before, after)
    delta = [k for k in ("request", "draw", "director", "judge", "selection", "geometry", "checks")
             if digest(a["compiled"].get(k)) != digest(b["compiled"].get(k))]
    if former.get("assets") != now.get("assets"):
        delta.append("assets")
    if former["outcome"] != now["outcome"]:
        delta.append("outcome")
    if a["variant"] != b["variant"]:
        delta.append("variant")

    nodes = {n["id"]: n for n in after["nodes"]}
    former_ports, ports = _wiring(before), _wiring(after)
    reasons = defaultdict(list)
    downstream = defaultdict(list)
    for edge in after["edges"]:
        downstream[edge["source"]].append((edge["sourceHandle"], edge["target"]))

    brief = {"text": "draw", "direction": "director", "checks": "judge"}
    for key, node in nodes.items():
        kind = node["type"][len(PREFIX):]
        why = []
        if key in diff["added"]:
            why.append("新增节点")
        elif key in diff["changed"]:
            why.append("类型或参数")
        if key not in diff["added"] and former_ports[key] != ports[key]:
            why.append("输入连线")
        if any(old["lock"].get(k, {}).get(key) != current["lock"].get(k, {}).get(key)
               for k in ("providers", "frozen") if isinstance(old["lock"].get(k, {}), dict)
               and isinstance(current["lock"].get(k, {}), dict)):
            why.append("绑定版本")
        if kind == "Request" and _request(a, before) != _request(b, after):
            why.append("请求文字")
        if kind == "ShotBrief":
            for ch, name in (("draw", "绘制简报"), ("judge", "评审依据"), ("director", "导演依据"),
                             ("checks", "检查项"), ("selection", "选材"), ("assets", "素材版本")):
                if ch in delta:
                    why.append(name)
        if kind in ("ShotPaint", "ShotGuide") and "geometry" in delta:
            why.append("构图与尺度")
        if node["data"].get("stage") in ("main", "repair", "fallback") and "outcome" in delta:
            why.append("模拟条件")
        if why:
            reasons[key] = why

    affected = set(reasons)
    todo = deque(reasons)
    while todo:
        key = todo.popleft()
        for port, target in downstream[key]:
            if (nodes[key]["type"] == PREFIX+"ShotBrief" and key not in diff["added"] + diff["changed"]
                    and brief.get(port) not in delta and former_ports[key] == ports[key]):
                continue
            if target not in affected:
                affected.add(target)
                todo.append(target)

    def describe(key):
        return {"id": key, "label": TYPES[nodes[key]["type"]]["label"]}

    return dict(parent=now["fromRun"], changed=delta, graphChanged=diff,
                oldRevision=a["rev"], newRevision=b["rev"], sourceShot=a["shot"],
                direct=[dict(describe(k), reasons=reasons[k]) for k in nodes if k in reasons],
                downstream=[describe(k) for k in nodes if k in affected and k not in reasons],
                unchanged=[k for k in nodes if k not in affected], rerun=list(nodes))
