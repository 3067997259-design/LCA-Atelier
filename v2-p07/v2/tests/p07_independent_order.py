"""Offline A1-A3 reference-order regression. No workspace, model, service or outbound submission.

From the product directory, run the bundled Python with -I -B -X utf8 tests/p07_independent_order.py.
Optionally pass --a03 PATH to compare the single-subject fixture with a sanitized A03-receipts.json.
The receipt contains image roles only. Prompt evidence here comes from local projection, not wire capture.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys


V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V))
from atelier2 import graph, outbound, semantics  # noqa: E402
from atelier2.capabilities import GOOGLE, OPENAI  # noqa: E402


# Expected roles and names are specified independently of the product's sort and label helpers.
WORDS = {"人物": "actor", "面部特写": "face", "场景全景": "wide", "底稿": "draft", "候选": "candidate"}
NUMBERED = re.compile(r"(?:参考图|附图)\s*(\d+)\s*[（(]([^）)\n]*)[）)](?:\s*=\s*([^；;\n]*))?")
MARK = re.compile(r"样本[甲乙丙丁戊]")
REQUEST = "测试镜头，手与所取的书必须同框。"
SOURCE_STAMPS = {3: "draft", 4: "main", 5: "main", 6: "main", 7: "main", 8: "repair",
                 10: "rebuild", 11: "fallback"}


def inspect_labels(text, roles, names=None):
    """Check every emitted number against actual attachment order, counting drafts and candidates."""
    failures, matched = [], 0
    for number, description, detail in NUMBERED.findall(text):
        slot = int(number) - 1
        role = next((v for k, v in WORDS.items() if k in description), None)
        if role is None:
            continue
        matched += 1
        if not 0 <= slot < len(roles):
            failures.append(f"#{number}={role}, only {len(roles)} attachment(s)")
        elif roles[slot] != role:
            failures.append(f"#{number}={role}, actual={roles[slot]}")
        elif names:
            for name in MARK.findall(description + detail):
                if name != names[slot]:
                    failures.append(f"#{number}={name}, actual={names[slot]}")
    return matched, failures


def fixture(two):
    # Deliberately give each view a separate synthetic label, even when two portraits have the same purpose.
    rows = [("actor", "样本甲"), ("face", "样本乙"), ("wide", "样本丙")]
    if two:
        rows = [rows[0], ("actor", "样本丁"), ("face", "样本戊"), rows[1], rows[2]]
    refs = [dict(id=f"r{i}", version=1, purpose=role, entity_name=name, orderIndex=i,
                 image=dict(bytes=128, sha256=hashlib.sha256(name.encode()).hexdigest()))
            for i, (role, name) in enumerate(rows)]
    # Independent ground truth for these input rows: actor-first, face-first, and the judge subset.
    order = ((0, 1, 4), (2, 3, 0, 1, 4), (0, 1, 2, 3, 4)) if two else ((0, 2), (1, 0, 2), (0, 1, 2))
    drawing, finishing, checking = [[rows[i] for i in group] for group in order]
    candidate, draft = [("candidate", "")], [("draft", "")]
    expected = [[], drawing, draft + finishing, candidate, candidate + checking, candidate + checking,
                draft + checking, candidate + checking, drawing, draft + finishing, candidate + checking]
    return refs, expected


def bindings(document):
    """Simulate model capabilities only. Use the real template and preflight text traversal."""
    registry = {}
    for node in document["nodes"]:
        key, data, kind = node["id"], node["data"], node["type"].split(".")[-1]

        def spec(protocol=OPENAI):
            return dict(node=key, protocol=protocol, connection="fixture", connectionName="fixture",
                        model="synthetic", target="fixture", controls={"max_refs": 10}, refs=[],
                        pattern="{text}", prefix=data.get("promptPrefix", ""), field="text",
                        contextKeys=[], aspect_ratio="", image_size="", system="")

        if kind == "LLM":
            registry[key] = dict(spec(GOOGLE), kind="text")
        elif kind == "Generate":
            registry[key] = dict(spec(GOOGLE if data["useDraft"] else OPENAI), kind="edit",
                                 dynamicRefs=True, **{p: data[p] for p in
                                                      ("useDraft", "draftOrder", "requireRefs", "inlineRoleLabels")})
        elif kind == "BoundedRepair":
            registry[key] = dict(spec(), kind="repair", useRefs=data["useRefs"], repairSpec=spec(GOOGLE),
                                 rejudgeSpec=dict(spec(), rubric=data["rejudgeRubric"]))
        elif kind == "VisionJudge":
            seats = [dict(spec(), seat=f"seat{i+1}", sendRefs=data["refsSeats"] == "all" or i > 0)
                     for i in range(data["minimumSeats"])]
            registry[key] = dict(spec(), kind="judge", seats=seats, useRefs=data["useRefs"],
                                 usePrompt=data["usePrompt"], refsSeats=data["refsSeats"])
    return registry


def verify(two, receipts):
    document = graph.template("scene-reviewed-studio")
    refs, expected = fixture(two)
    compose = next(n["data"] for n in document["nodes"] if n["id"] == "compose")
    text = REQUEST
    if compose["projectRefOrder"]:
        text += "\n" + semantics.format_ref_order_line(refs)
    projected = outbound.project(document, {"providers": bindings(document)}, {"request": REQUEST},
                                 resolution={"selectedRefs": refs, "shotText": text})
    checks = []

    def record(key, kind, prompt, actual, inline=()):
        index = len(checks) + 1
        roles, names = [role for role, _ in actual], [name for _, name in actual]
        errors = []
        if actual != expected[index - 1]:
            errors.append("attachment identities differ from fixture")
        if receipts is not None:
            row = receipts[index - 1]
            received = [m["role"] for m in row["images"]]
            stamps = [SOURCE_STAMPS[index] if role in {"draft", "candidate"} else role for role in roles]
            if row["kind"] != kind or row["index"] != index or received != stamps:
                errors.append("receipt roles differ from projection")
        # A text-only director may describe the reference order for a subsequent painter.
        count = 0
        if kind != "text":
            count, issues = inspect_labels("\n".join([prompt, *inline]), roles, names)
            errors.extend(issues)
            if index != 2 and REQUEST not in prompt:
                errors.append("missing author request")
        checks.append(dict(index=index, node=key, attachments=roles, labels=count, errors=errors))

    for action in projected["actions"]:
        key, kind = action["node"], action["kind"]
        material = [(r["purpose"], r["entity_name"]) for r in action["refs"]]
        if kind == "judge":
            for seat in action["seats"]:
                record(key + "/" + seat["seat"], kind, action.get("judgePromptText") or "",
                       [("candidate", "")] + (material if seat["sendRefs"] else []))
        elif kind == "repair":
            record(key + "/repair", "edit", action["previewText"], [("draft", "")] + material,
                   action["repairSpec"].get("referenceLabels", []))
            record(key + "/rejudge", "judge", action["previewText"], [("candidate", "")] + material)
        else:
            if action.get("useDraft"):
                material.insert(0 if action["draftOrder"] == "draft-first" else len(material), ("draft", ""))
            record(key, kind, action["previewText"], material, action.get("referenceLabels", []))
    valid = (len(checks) == projected["count"] == 11 and projected["images"] == 5
             and (receipts is None or len(receipts) == len(checks)) and not any(c["errors"] for c in checks))
    return dict(subjects=2 if two else 1, comparedReceiptRoles=receipts is not None, passed=valid, checks=checks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--a03", type=Path, help="Sanitized receiver output for the single-subject test")
    args = parser.parse_args()
    receipts = json.loads(args.a03.read_bytes()) if args.a03 else None
    # Positive and negative controls prevent a parser that silently ignores all slot labels.
    control = "参考图 1（构图底稿）；参考图 2（面部特写）= 样本乙"
    assert inspect_labels(control, ["draft", "face"], ["", "样本乙"]) == (2, [])
    assert inspect_labels(control, ["face", "draft"])[1]
    assert inspect_labels(control, ["draft"])[1]
    assert inspect_labels(control, ["draft", "face"], ["", "样本戊"])[1]
    cases = [verify(False, receipts), verify(True, None)]
    passed = all(case["passed"] for case in cases)
    print(json.dumps(dict(scope="offline_template_projection", passed=passed, cases=cases), ensure_ascii=False))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
