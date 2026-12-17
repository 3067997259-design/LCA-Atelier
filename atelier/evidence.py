"""Read-only provenance checks for the specific MOSS SFT workflow used in study 02.

No generation, third-party code execution, global service, Torch or network is needed.
"""

from hashlib import sha256
import json
from pathlib import Path
import numpy as np

from .common import read, digest, save, seal, new_run, verify
from .recipes import TEMPLATES
from .prompting import SEEDS, plan, image_graph, text_graph
from .writer import source_info


def summarize_graph(name):
    """Trace input sources in this UI graph, not bare defaults of disconnected nodes."""
    data = read(TEMPLATES / (name + ".json"))
    group = next(
        g
        for g in data["definitions"]["subgraphs"]
        if any(i.get("label") == "enable_prompt_enhancer" for i in g["inputs"])
    )
    instance = next(i for i in data["nodes"] if i["type"] == group["id"])
    nodes = {i["id"]: i for i in group["nodes"]}
    links = {i["id"]: i for i in group["links"]}

    def lookup(name):
        matches = [node for node in nodes.values() if node["type"] == name]
        if len(matches) != 1:
            raise ValueError("Expected a unique node " + name)
        return matches[0]

    def source(node, port):
        slot = next(i for i in node["inputs"] if i["name"] == port)
        edge = links[slot["link"]]
        if edge["target_id"] != node["id"]:
            raise ValueError("Template link mismatch")
        return nodes[edge["origin_id"]]

    def switch(node, key):
        if node["type"] != "ComfySwitchNode":
            raise ValueError("Unexpected template controller")
        edge = links[next(i for i in node["inputs"] if i["name"] == "switch")["link"]]
        if edge["origin_id"] != -10:
            raise ValueError("Controller no longer driven by the group's input")
        index = edge["origin_slot"]
        slot = group["inputs"][index]
        if slot.get("label", slot["name"]) != key or slot["type"] != "BOOLEAN":
            raise ValueError("Unexpected switch index")
        value = instance["widgets_values"][index]
        if type(value) is not bool:
            raise ValueError("Expected explicit control")
        return dict(
            key=key,
            enabled=value,
            switch=node["id"],
            on=source(node, "on_true")["type"],
            off=source(node, "on_false")["type"],
        )

    sampler = lookup("KSampler")
    text = source(sampler, "positive")
    preview = source(text, "text")
    if preview["type"] != "PreviewAny" or text["type"] != "CLIPTextEncode":
        raise ValueError("Positive route has changed")
    caption_switch = source(preview, "source")
    enhancer = switch(caption_switch, "enable_prompt_enhancer")
    slg = switch(source(sampler, "model"), "SLG")
    llm = source(caption_switch, "on_true")
    instructions = source(llm, "system_prompt")["widgets_values"][0]
    if llm["type"] != "TextGenerateV2" or source(llm, "prompt") != source(
        caption_switch, "on_false"
    ):
        raise ValueError("Enhancer wiring no longer matches this experiment")
    if source(llm, "clip") != source(text, "clip"):
        raise ValueError("Generator and encoder models differ")
    w = llm["widgets_values"]
    if len(w) != 13 or w[2] != "on":
        raise ValueError("Unexpected TextGenerateV2 parameters")
    # These are fields in the shipped template. Never execute its system prompt here.
    return dict(
        enhancer=enhancer,
        slg=slg,
        shared_loader=True,
        instruction_length=len(instructions),
        instruction_sha256=sha256(instructions.encode("utf8")).hexdigest(),
        preview=preview["type"],
        generation=dict(
            max_length=w[1],
            temperature=w[3],
            top_k=w[4],
            top_p=w[5],
            min_p=w[6],
            repetition_penalty=w[7],
            presence_penalty=w[8],
            seed=w[9],
            thinking=w[10],
            use_default_template=w[11],
            mtp=w[12],
        ),
        slg_widgets=lookup("SkipLayerGuidanceDiTSimple")["widgets_values"],
    )


def template_audit():
    variants = source_info()
    for n, entry in variants.items():
        detail = summarize_graph(n)
        if any(detail[k]["enabled"] != entry[k] for k in ("enhancer", "slg")):
            raise ValueError("Template defaults disagree with live wiring")
        entry["connected"] = detail
    return variants


def study_graphs():
    catalog = plan()
    e, r = catalog["prompts"]["E"], catalog["prompts"]["R"]
    full = " ".join([e["summary"]["caption"], *[i["caption"] for i in e["items"]]])
    width = catalog["layouts"]["E"]["canvas"][0]
    if full != catalog["prompts"]["C"] or r["summary"] != e["summary"]:
        raise ValueError("Nonmatching prose across C/E/R")
    if len(e["items"]) != 2 or len(r["items"]) != 2:
        raise ValueError("Expected book and bookmark")
    for p, q in zip(e["items"], r["items"]):
        y, x, b, t = p["bbox"]
        if p["label"] != "object" or {**p, "bbox": [y, -t, b, -x]} != q:
            raise ValueError("R must only reflect horizontal placement")
    files = {a: f"cond_{a}_00001_.safetensors" for a in catalog["prompts"]}
    graph = image_graph("C", SEEDS[0], files)
    nodes = {n["class_type"] for n in graph.values()}
    if (
        "TextGenerateV2" in nodes
        or "SkipLayerGuidanceDiTSimple" in nodes
        or "CLIPLoader" in nodes
    ):
        raise ValueError("Unexpected extra inference in paint stage")
    return dict(
        study=catalog["schema"],
        agent_caption=True,
        c_e_r_same_sentences=True,
        mirror_only=True,
        image_width=width,
        tag_count=sum(len(row) for row in catalog["tags"].values()),
        english_words={
            k: len(v.split())
            for k, v in catalog["prompts"].items()
            if isinstance(v, str)
        },
        automatic_enhancer=False,
        slg=False,
        model_route="UNETLoader directly to KSampler",
        paint_nodes=sorted(nodes),
    )


def check_original(graph, seed):
    """Compare archive with a reconstructed unsplit graph; exclude only the save prefix."""
    g = image_graph(
        "A", seed, {"A": "cond_A_00001_.safetensors", "N": "cond_N_00001_.safetensors"}
    )
    g["2"] = text_graph("A")["2"]
    g["6"] = text_graph("A")["6"]
    g["7"] = text_graph("N")["6"]
    g["5"]["inputs"]["filename_prefix"] = f"atelier_moss_{seed}"
    if graph != g:
        raise ValueError(
            "Archive and trial changed more than text loading or save prefix"
        )


def weight_keys(d):
    return sorted((f["file"], f["sha256"], f["bytes"]) for f in d["files"])


def load_condition(path):
    """Validate only our own single F32/I64 tensor pair, never deserialize arbitrary Python."""
    if not 16 < path.stat().st_size <= 32 * 1024 * 1024:
        raise ValueError("Conditioning file outside experiment limits")
    raw = path.read_bytes()
    size = int.from_bytes(raw[:8], "little")
    if not 2 <= size <= 10240:
        raise ValueError("Invalid header")
    header = json.loads(raw[8 : 8 + size])
    if set(header) != {"__metadata__", "attention_mask", "conditioning"}:
        raise ValueError("Unexpected conditioning keys")
    if json.loads(header["__metadata__"]["conditioning_options"]) != {}:
        raise ValueError("Unexpected metadata")
    tensors = {}
    offset = 0
    for k in sorted(
        ["conditioning", "attention_mask"], key=lambda k: header[k]["data_offsets"][0]
    ):
        d = header[k]
        expected, fmt = ("I64", "<i8") if k == "attention_mask" else ("F32", "<f4")
        start, end = d["data_offsets"]
        if (
            d["dtype"] != expected
            or start != offset
            or type(end) is not int
            or end <= start
            or end > len(raw) - 8 - size
        ):
            raise ValueError("Invalid condition tensor range")
        if not all(type(n) is int and n >= 1 for n in d["shape"]):
            raise ValueError("Invalid condition shape")
        tensor = np.frombuffer(
            raw[8 + size + start : 8 + size + end], dtype=fmt
        ).reshape(d["shape"])
        if not np.isfinite(tensor).all():
            raise ValueError("Nonfinite text encoding")
        tensors[k] = tensor
        offset = end
    v = tensors["conditioning"]
    m = tensors["attention_mask"]
    if (
        offset + 8 + size != len(raw)
        or v.ndim != 3
        or v.shape[0] != 1
        or v.shape[2] != 4096
        or v.shape[:2] != m.shape
        or not np.all((m == 0) | (m == 1))
        or not np.any(m)
        or not np.any(v)
    ):
        raise ValueError("Encoding pair mismatch or empty")
    return v[0], m[0]


def conditioning_audit(folder):
    signatures = {}
    pairs = {}
    for arm in ["N", *plan()["arms"]]:
        result = folder / f"{arm}.result.json"
        if not result.is_file():
            continue
        rec = read(result)
        if rec["filename"] != f"cond_{arm}_00001_.safetensors" or read(
            folder / f"{arm}.api.json"
        ) != text_graph(arm):
            raise ValueError("Unexpected input graph")
        path = folder / "output" / rec["filename"]
        if digest(path) != rec["sha256"] or path.stat().st_size != rec["bytes"]:
            raise ValueError("Changed text encoding")
        v, m = load_condition(path)
        if rec["shape"] != {
            "conditioning": [1, *v.shape],
            "attention_mask": [1, *m.shape],
        }:
            raise ValueError("Tensor shape disagrees with receipt")
        signatures[arm] = dict(
            bytes=rec["bytes"],
            sha256=rec["sha256"],
            dims=list(v.shape),
            nonpadding=int(m.sum()),
            finite=True,
            elapsed_s=rec["elapsed_s"],
        )
        if arm in ("E", "R"):
            pairs[arm] = (v, m)
    if len({r["sha256"] for r in signatures.values()}) != len(signatures):
        raise ValueError("Duplicate embeddings across distinct inputs")
    evidence = dict(
        files=signatures, bytes=sum(r["bytes"] for r in signatures.values())
    )
    if len(pairs) == 2:
        (a, b), (x, y) = pairs["E"], pairs["R"]
        evidence["mirror"] = dict(
            equal_shape=bool(a.shape == x.shape), equal_mask=bool(np.array_equal(b, y))
        )
        if a.shape == x.shape:
            delta = (a != x).any(axis=1)
            evidence["mirror"].update(
                first_different_row_zero_based=int(np.argmax(delta))
                if delta.any()
                else None,
                changed_rows=int(delta.sum()),
                same_vector=bool(not delta.any()),
            )
            if not delta.any():
                raise ValueError("Mirror layouts were encoded identically")
    return evidence


def inspect_local(args):
    from .comparison import confirmed

    report = dict(
        templates=template_audit(),
        experiment=study_graphs(),
        implementation_sha256=digest(Path(__file__)),
        scope="offline metadata and numerical checks",
    )
    if args.cache:
        source = confirmed(args.cache, "02-encode")
        if read(source / "plan.json") != plan():
            raise ValueError("Wrong experiment")
        report.update(cache=source.name, conditioning=conditioning_audit(source))
    folder = new_run("02-inspect")
    save(folder / "inspection.json", report)
    seal(folder)
    verify(folder)
    print(folder / "inspection.json")


def options(commands):
    parser = commands.add_parser("inspect-moss")
    parser.add_argument("--cache")
    parser.set_defaults(run=inspect_local)
