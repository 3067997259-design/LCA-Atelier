"""Finite structured outputs. The only external parameter sink is an approved ratio.

The JSON keys are user-editable; the port suffix is a distinct stable identifier.
Only decoded scalars travel along typed graph edges. The runner sees handles.
"""
from __future__ import annotations

import math
import re

from . import capabilities
from .bridge import safe_parameter_text
from .common import MAX_PROMPT, Fault, RESERVED, check, digest, encode, fail, fields, parse, text_value
from .wire_formats import looks_like_key

SCALARS = ("text", "string", "enum", "bool", "number")
SPECIAL = {"layout", "custom"}
RESERVED_FIELDS = {v.lower() for v in RESERVED} | {
    "prompt", "url", "base", "uri", "file", "path", "script", "command", "endpoint", "api_key",
    "apikey", "secret", "password", "authorization", "credential", "model", "connection", "headers",
    "n", "count", "price", "cost", "image_size", "imagesize", "size", "quality", "preset", "grant",
    "skill", "tools", "key", "token", "role", "system", "systeminstruction", "config", "instructions",
}
_NAME = re.compile(r"[A-Za-z][A-Za-z_0-9]{0,23}")


def schema(data):
    field = data["field"]
    raw = data.get("structure", "")
    if field != "custom":
        check(not raw, "切换输出格式前请清空自定义字段。", "structure")
        if field == "layout":
            return [dict(id="ratio", name="aspect_ratio", type="enum", required=True,
                         options=list(capabilities.RATIOS[1:]))]
        return []
    try:
        rows = parse(text_value(raw, 4096, "自定义字段", lines=True))
    except Fault:
        fail("请声明 1 至 6 个附加字段。不要重复填写固定的 prompt。", "structure")
    check(type(rows) is list and 1 <= len(rows) <= 6, "请设置 1 至 6 个附加字段。", "structure")
    names, identifiers = set(), set()
    for i, row in enumerate(rows):
        label = f"第 {i+1} 个附加字段"
        mandatory = ("id", "name", "type", "required")
        fields(row, (*mandatory, "options"), mandatory, label=label)
        for key, used in (("id", identifiers), ("name", names)):
            value = row[key]
            check(type(value) is str and _NAME.fullmatch(value) and value.lower() not in RESERVED_FIELDS
                  and value.lower() not in used and not looks_like_key(value),
                  f"{label}的 {key} 重复、保留或无效。请用英文开头，限 24 位字母、数字、下划线。", "structure")
            used.add(value.lower())
        check(row["type"] in SCALARS and type(row["required"]) is bool, f"{label}缺少合法类型或必填标记。", "structure")
        if row["type"] == "enum":
            values = row.get("options")
            check(type(values) is list and 1 <= len(values) <= 12
                  and all(type(o) is str and o == o.strip() and text_value(o, 40, "枚举值")
                          and safe_parameter_text(o) and not looks_like_key(o) for o in values)
                  and len(values) == len(set(values)),
                  f"{label}须有 1 至 12 个不重复的选项，每项 1 至 40 字。", "structure")
        else:
            check("options" not in row, "仅枚举类型可以有选项。", "structure")
    return rows


def typed(row, value):
    kind = row["type"]
    if kind == "text":
        return text_value(value, MAX_PROMPT, row["name"], lines=True)
    if kind == "string":
        return text_value(value, 2048, row["name"], lines=True)
    if kind == "number":
        valid = type(value) in (int, float) and abs(value) <= 1_000_000 and math.isfinite(value)
    elif kind == "bool":
        valid = type(value) is bool
    else:
        valid = type(value) is str and value in row["options"]
    check(valid, "字段类型或取值超出范围。", "schema_output")
    return value


def parse_output(raw, spec, origin):
    rows = spec["schema"]
    try:
        obj = parse(raw)
        check(type(obj) is dict and "prompt" in obj and set(obj) <= {"prompt", *(r["name"] for r in rows)},
              "输出缺少 prompt 或包含未知字段。", "schema_output")
        prompt = text_value(obj["prompt"], MAX_PROMPT, "prompt", lines=True)
        values = {}
        for row in rows:
            name = row["name"]
            check(not row["required"] or name in obj, "缺少必填字段。", "schema_output")
            if name in obj:
                if row["type"] == "enum" and row["id"] in spec.get("restricted", {}):
                    value = obj[name]
                    check(type(value) is str and value in spec["restricted"][row["id"]],
                          "取值超出下游模型允许范围。", "schema_output")
                else:
                    value = typed(row, obj[name])
                values[row["id"]] = value
    except Fault:
        fail("已收到文字。JSON 结构、字段类型、必填项或选项超出允许范围，后续绘图已停止。", "schema_output", 409)
    fingerprint = digest([origin, spec["field"], prompt, rows, values])
    return dict(response=raw, field=spec["field"], text=prompt, inputHash=origin,
                hash=fingerprint, schema=rows, values=values)


def output_hash(record):
    parts = [record["inputHash"], record["field"], record["text"]]
    if record["field"] in SPECIAL:
        parts.extend([record.get("schema"), record.get("values")])
    return digest(parts)


def values(record, node):
    data = {"text": dict(kind="text", text=record["text"], refs=[], notes=[])}
    for row in record.get("schema", []):
        value = record["values"].get(row["id"])
        key = "f_" + row["id"]
        if row["type"] == "text":
            data[key] = dict(kind="text", text=value or "", refs=[], notes=[])
        else:
            data[key] = dict(kind=row["type"], node=node, port=key, value=value)
    return data


def detail(text, field, params):
    check(field["kind"] == params["valueType"], "结构字段端口类型不匹配。", "port_type")
    value = field["text"] if field["kind"] == "text" else field["value"]
    if value is None:
        return text
    token = value if type(value) is str else encode(value)
    return text_value(text + "\n" + params["caption"] + " " + token, MAX_PROMPT, "细节描述", lines=True)


def output_instruction(spec):
    if not spec.get("schema"):
        return ""
    types = {"prompt": {"type": "string", "required": True}}
    for row in spec["schema"]:
        desc = dict(type={"bool": "boolean", "enum": "string", "text": "string"}.get(row["type"], row["type"]),
                    required=row["required"])
        if row["type"] == "number":
            desc.update(minimum=-1_000_000, maximum=1_000_000)
        elif row["type"] == "text":
            desc.update(maxLength=MAX_PROMPT)
        elif row["type"] == "string":
            desc.update(maxLength=2048)
        elif row["type"] == "enum":
            if spec["field"] == "custom":
                desc.update(enum=row["options"])
            else:
                desc.update(format="宽:高，使用半角冒号")
            if spec.get("readDownstream") and row["id"] in spec.get("restricted", {}):
                desc.update(enum=spec["restricted"][row["id"]])
        types[row["name"]] = desc
    return ("仅返回一个 JSON 对象。prompt 为非空绘图描述。只用下列字段，文字非空，缺省可选项直接省略。"
            "不要 Markdown、解释或附加字段。\n" + encode(types))
