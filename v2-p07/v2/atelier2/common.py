"""Shared limits, wire encoding, deterministic fingerprints and owned paths."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import stat
from typing import Any, NoReturn

PRODUCT = Path(__file__).resolve().parent.parent
ROOT = PRODUCT.parent
DEMO = ROOT / "data" / "demo"
RUNTIME = ROOT / ".local" / "atelier-v2" / "runtime"
ALIAS = "lca-scene"
PORT = 19240
MAX_REQUEST = 8192
MAX_PROMPT = 32000
CARD_WIDTH = 1200
MAX_SIDE = 4352
PUBLIC_MAX_SIDE = 3200
PUBLIC_MAX_PNG = 16 * 1024 * 1024
LEGACY_PORTS = (18740, 18840, 18940, 18950, 19040, 19140, 19149)
OTHER_SPACES = ("edition.m24", "edition.m25", "edition.m26", "edition.m31",
                "mock_lca.sqlite", "edition.mock07")
SPACE_MARKS = (*OTHER_SPACES, "atelier.sqlite", "edition.p07")
MAX_BRIEF = 120
IDENT = re.compile(r"[a-zA-Z][a-zA-Z0-9_-]{0,47}\Z")
HEX = re.compile(r"[0-9a-f]{64}\Z")
RUN_ID = re.compile(r"[0-9a-f]{32}\Z")
IDEM = re.compile(r"[A-Za-z0-9._:-]{1,96}\Z")
RESERVED = {"constructor", "prototype", "toString", "valueOf", "hasOwnProperty", "then",
            "isPrototypeOf", "propertyIsEnumerable", "toLocaleString"}


class Fault(Exception):
    def __init__(self, status: int, code: str, message: str, **info):
        super().__init__(message)
        self.status = status
        self.code = code
        self.body = {"code": code, "error": message, **info}


def fail(message, code="invalid", status=422, **info) -> NoReturn:
    raise Fault(status, code, message, **info)


def check(test, message, code="invalid", status=422, **info):
    if not test:
        fail(message, code, status, **info)


def fields(obj, allowed, required=(), *, label="数据"):
    check(type(obj) is dict, f"{label}应为对象")
    check(not (set(obj) - set(allowed)), f"{label}含未开放的字段", "extra_field")
    for key in required:
        check(key in obj, f"{label}缺少 {key}", "missing_field")


def identifier(value, label="标识"):
    check(type(value) is str and IDENT.fullmatch(value) and value not in RESERVED,
          f"{label}需要 1 至 48 位，以英文字母开头，只用字母、数字、短横线或下划线", "invalid_id")
    return value


def text_value(value, limit, label, *, empty=False, lines=False):
    check(type(value) is str and (empty or value.strip()) and len(value) <= limit,
          f"{label}应为{'不超过' if empty else '1 至'} {limit} 个字的文字", "bad_text")
    check(not re.search(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069]", value)
          and (lines or "\n" not in value), f"{label}中包含不支持的控制符", "bad_text")
    return value


def check_request(body: dict):
    fields(body, ["request", "workflow", "context"], ["request"], label="请求")
    check(body.get("workflow", ALIAS) == ALIAS, "没有该入口的调用权限", "forbidden", 403)
    text = text_value(body["request"], MAX_REQUEST, "请求", lines=True)
    check(text.count("\n") < 128 and len(text.encode()) <= 32768, "请求最多 128 行、32 KiB", "bad_text")
    context = body.get("context", {})
    check(type(context) is dict and len(context) <= 16, "context 应为最多 16 项的简单对象")
    for k, v in context.items():
        identifier(k, "上下文字段")
        if type(v) is str:
            text_value(v, 160, "上下文", empty=True)
        else:
            check(v is None or type(v) is bool or (type(v) in (int, float) and
                  abs(v) <= 1_000_000_000_000 and math.isfinite(v)), "上下文仅支持文本、数字、布尔值或空值")
    return body


def encode(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def parse(raw: bytes | str):
    def pairs(items):
        result = {}
        for k, v in items:
            check(k not in result, "JSON 字段重复", "bad_json")
            result[k] = v
        return result

    def invalid(_):
        fail("JSON 数值无效", "bad_json")

    try:
        obj = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw,
                         object_pairs_hook=pairs, parse_constant=invalid)
        encode(obj).encode("utf-8")  # also reject lone surrogates, numeric overflows and deep nesting
        return obj
    except (ValueError, TypeError, RecursionError, OverflowError):
        fail("只接受格式正确的 UTF-8 JSON", "bad_json")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest(data: Any) -> str:
    return sha(encode(data).encode("utf-8"))


def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def uid():
    return secrets.token_hex(16)


def plain(path: Path, *, system_font=False):
    """Reject redirects, including an existing junction or dangling symlink."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return path
    check(not (info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT),
          f"不使用链接或重解析点，请检查 {path.name}", "unsafe_path", 409)
    check(system_font or not stat.S_ISREG(info.st_mode) or info.st_nlink == 1,
          f"不使用硬链接，请检查 {path.name}", "unsafe_path", 409)
    return path


def directory(path):
    plain(path)
    path.mkdir(exist_ok=True)
    check(path.is_dir(), "专用目录被文件占用", "storage_error", 500)
    return path


def nested_space(path):
    return any(any((parent / name).exists() for name in SPACE_MARKS)
               or ((parent / "manifest.json").is_file() and (parent / "atelier-v2").is_dir())
               or parent.name.casefold().startswith(".partial-") for parent in path.parents)


def is_demo(home):
    home = home.resolve()
    return home.parent == DEMO.parent.resolve() and (home.name.casefold() == "demo" or
                                                     home.name.casefold().startswith("demo-saved-"))


def home_path():
    override = os.environ.get("ATELIER_V2_HOME")
    if override is not None:
        path = Path(override)
        check(path.is_absolute() and not path.drive.startswith("\\") and ".." not in path.parts and not os.path.isreserved(path)
              and len(path.parts) >= 3, "独立工作区必须是本机绝对路径")
    else:
        path = ROOT / "data" / "atelier-v2"
    check(not legacy_home(path), "旧画室工作区受保护，请改用新版的独立目录。", "legacy_home", 409)
    for parent in list(path.parents)[::-1]:
        plain(parent)
    check(not legacy_home(path.resolve()), "旧画室工作区受保护。请导入工作流或恢复到新目录。",
          "legacy_home", 409)
    plain(path)
    # Both predecessors used the same environment variable and SQLite schema.
    # Refuse inherited workspaces before credentials, WAL or discovery are read.
    check(not nested_space(path) and not path.name.casefold().startswith(".partial-"),
          "请勿将新工作区放在其他工作区或备份内。", "legacy_home", 409)
    check(not any((path / name).exists() for name in OTHER_SPACES),
          "这里已有其他版本的工作区。请选择 P07 独立目录。", "legacy_home", 409)
    marker = plain(path / "edition.p07")
    if marker.exists() or any((path / k).exists() for k in ("atelier.sqlite", "credentials", "workspace.json",
                                                            "instance.json", "provider-vault", "edition.m25", "edition.m26", "edition.m31")):
        check(marker.is_file() and marker.stat().st_size == len(EDITION_MARK)
              and marker.read_bytes() == EDITION_MARK, "工作区版本不匹配，请使用对应版本的目录。",
              "legacy_home", 409)
        for name in ("atelier.sqlite", "workspace.json", "instance.lock", "credentials", "launch", "tmp",
                     "objects", "originals", "provider-vault", "backups"):
            plain(path / name)
    return path


EDITION_MARK = b"atelier-p07-v1\n"


def mark_edition(home, *, scratch=None):
    p = plain(home / "edition.p07")
    try:
        if not p.exists():
            atomic(p, EDITION_MARK, scratch=scratch)
    except FileExistsError:
        pass  # two launchers preparing the same empty home
    check(p.is_file() and p.stat().st_size == len(EDITION_MARK) and p.read_bytes() == EDITION_MARK,
          "工作区版本标记不符。", "legacy_home", 409)


def legacy_home(path):
    return (path.is_relative_to(PRODUCT) or path.is_relative_to(ROOT / ".local")
            or path.is_relative_to(ROOT.parent / "data") or any(
                path.is_relative_to(ROOT.parent / name)
                for name in ("v2", "v2-m2", "v2-m24", "v2-m25", "v2-m26", "v2-m31")))


def atomic(path: Path, data: bytes, *, replace=False, scratch=None):
    plain(path.parent)
    plain(path)
    temporary = plain(scratch or path.parent) / ("." + path.name + "." + uid() + ".part")
    try:
        with temporary.open("xb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        if replace:
            os.replace(temporary, path)
        else:
            os.rename(temporary, path)  # Windows rename never overwrites an existing file
    finally:
        temporary.unlink(missing_ok=True)
