"""Owner-only provider configuration, preferences, and DPAPI key vault."""

from __future__ import annotations

import base64
import binascii
from io import BytesIO
import os
from pathlib import Path
import re

from PIL import Image

from . import capabilities, net_proxy, transport
from .common import (
    MAX_SIDE,
    ROOT,
    RUN_ID,
    Fault,
    atomic,
    check,
    digest,
    directory,
    encode,
    fail,
    fields,
    identifier,
    parse,
    plain,
    sha,
    text_value,
    uid,
    utc,
)
from .identity import _protect
from .media import MAX_IMAGE
from .wire_formats import looks_like_key

PURPOSES = (
    "actor", "body", "face", "expression", "detail",
    "wide", "close", "medium", "lighting",
    "object", "style",
)
PURPOSE_LABELS = {
    "actor": "人物",
    "body": "全身服设",
    "face": "面部特写",
    "expression": "表情特写",
    "detail": "局部细节",
    "wide": "场景全景",
    "close": "局部",
    "medium": "中景",
    "lighting": "光影时段",
    "object": "道具",
    "style": "画风",
    "draft": "构图底稿",
    "mask": "重绘蒙版",
    "candidate": "匿名候选图",
}
_CUSTOM_PURPOSE_RE = re.compile(r"^[a-z][a-z0-9_]{1,23}$")


def valid_purpose(value: object) -> bool:
    return type(value) is str and (value in PURPOSES or bool(_CUSTOM_PURPOSE_RE.fullmatch(value)))


def purpose_label(purpose: str) -> str:
    return PURPOSE_LABELS.get(purpose, purpose)


PROTOCOL = capabilities.OPENAI
COMMON = ("name", "enabled")
OPTIONS = {
    "connection": (*COMMON, "protocol", "base", "timeout", "proxyMode", "proxyHost", "proxyPort",
                   "key", "forget", "localEndpoint"),
    "model": (*COMMON, "connection", "modelId", "capability", "sizes", "qualities",
              "builtin", "aspect_ratios", "image_sizes", "max_refs", "skills",
              "connectionRev", "confirmReceiver", "context", "notes", "send_b64_format"),
    "preset": (*COMMON, "model", "size", "quality", "aspect_ratio", "image_size", "prefix", "purpose"),
    "skill": (*COMMON, "content", "source", "sourceRev"),
    "permission": ("connection", "connectionRev", "material", "version", "enabled"),
    "judge_permission": ("connection", "connectionRev", "enabled", "allowCandidates", "allowReferences"),
    "world_permission": ("connection", "connectionRev", "scopeType", "scopeTarget", "enabled", "allowJudge"),
    "custom_module": (*COMMON, "description", "subgraph", "inputs", "outputs", "params", "source", "sourceRev"),
}
DEFAULT_PREFS = {
    "confirmMode": "always",  # A single-action shortcut is an explicit author preference.
    "safetyValve": {
        "dailyLimit": 50,
        "maxParallel": 2,
        "paused": False,
        "maxRunImages": 6,
        "maxRunActions": 16,
        "maxModelNodes": 12,
    },
}


def bounded(value, low, high, label):
    check(type(value) is int and low <= value <= high, f"{label}需要 {low}–{high} 的整数。")
    return value


def verified(db, table, raw):
    row = dict(raw)
    db._verify(table, row, row.pop("proof"))
    return row


def store(db, tx, table, row):
    record = dict(row, proof=db.sign(table, row))
    tx.execute(
        f"INSERT INTO {table}({','.join(record)}) VALUES({','.join('?' for _ in record)})",
        tuple(record.values()),
    )


def update(db, tx, table, row, **changes):
    check(set(changes) <= set(row) and "id" not in changes, "记录字段无效")
    value = row | changes
    patch = dict(changes, proof=db.sign(table, value))
    query = f"UPDATE {table} SET " + ",".join(k + "=?" for k in patch) + " WHERE id=? AND proof=?"
    check(
        tx.execute(query, (*patch.values(), row["id"], db.sign(table, row))).rowcount == 1,
        "配置已发生变化，请重试。",
        "conflict",
        409,
    )
    return value


def setting(db, tx, kind, key, *, optional=False):
    raw = tx.execute(
        "SELECT * FROM provider_settings WHERE kind=? AND id=? ORDER BY rev DESC LIMIT 1", (kind, key)
    ).fetchone()
    if optional and raw is None:
        return None
    check(raw, "未找到对应的服务商、模型或预设，请重新选择。", "no_binding", 409)
    row = verified(db, "provider_settings", raw)
    return dict(parse(row.pop("payload")), **row)


def latest(db, tx, kind):
    return [
        setting(db, tx, kind, k)
        for (k,) in tx.execute("SELECT DISTINCT id FROM provider_settings WHERE kind=? ORDER BY id", (kind,))
    ]


def material(db, tx, key, version):
    identifier(key, "素材 ID")
    bounded(version, 1, 2_147_483_647, "素材版本")
    raw = tx.execute("SELECT * FROM materials WHERE id=? AND version=?", (key, version)).fetchone()
    check(raw, f"找不到参考图 {key} v{version}。", "material_missing", 409)
    row = verified(db, "materials", raw)
    row["image"] = parse(row["image"])
    return row


def _import_picture(data, *, keep_alpha=False):
    check(type(data) is str and len(data) <= (MAX_IMAGE + 2) // 3 * 4, "图片体积超过 24 MiB 上限。", "image_size")
    try:
        raw = base64.b64decode(data, validate=True)
        check(0 < len(raw) <= MAX_IMAGE, "图片原件限 24 MiB。", "image_size")
        with Image.open(BytesIO(raw), formats=["PNG", "JPEG", "WEBP"]) as im:
            check(
                getattr(im, "n_frames", 1) == 1 and max(im.size) <= MAX_SIDE,
                f"仅支持单帧图片，最长边不超过 {MAX_SIDE}px。",
                "image_size",
            )
            im.verify()
        with Image.open(BytesIO(raw), formats=["PNG", "JPEG", "WEBP"]) as im:
            im.load()
            layer = im.convert("RGBA")
            if keep_alpha:
                alpha_min, _ = layer.getchannel("A").getextrema()
                if alpha_min < 255:
                    return raw, layer, im.format
            rgb = Image.new("RGB", im.size, "white")
            rgb.paste(layer, mask=layer.getchannel("A"))
            return raw, rgb, im.format
    except (
        OSError,
        TypeError,
        ValueError,
        EOFError,
        SyntaxError,
        Image.DecompressionBombError,
        binascii.Error,
    ):
        fail("图片无法解码，请使用单帧 PNG、JPEG 或 WebP。", "bad_image")


class Registry:
    def __init__(self, home, db, archive):
        self.home = Path(home)
        self.db, self.archive = db, archive
        self.ca = None
        self.environment = "production"
        if "ATELIER_TEST_CA" in os.environ:
            from .common import is_demo
            path = Path(os.environ["ATELIER_TEST_CA"])
            check(
                not is_demo(self.home) and self.home.resolve() != (ROOT / "data" / "atelier-v2").resolve()
                and path.is_absolute()
                and not path.drive.startswith("\\")
                and plain(path).is_file()
                and 0 < path.stat().st_size < 65536,
                "测试证书仅限隔离工作区。",
                "test_only",
                409,
            )
            self.ca = path
            self.environment = "lab-" + sha(path.read_bytes())
        self.directory = directory(self.home / "provider-vault")
        self.marker = plain(self.directory / "generation.dpapi")
        self.origin = digest([db.space, str(self.home.resolve()).casefold()])
        with db.tx() as tx:
            try:
                current = parse(_protect(self.marker.read_bytes(), decrypt=True))
                self.vault = current["vault"]
                self.assert_current(tx)
            except (OSError, ValueError, TypeError, KeyError, Fault):
                self.vault = uid()
                self.advance(tx, first=True)
                self.audit(tx, "workspace", "new_vault", {"version": self.vault[:8]})

    def assert_current(self, tx):
        try:
            rec = tx.execute("SELECT value FROM meta WHERE k='provider_head'").fetchone()
            check(
                rec and plain(self.marker).is_file() and self.marker.stat().st_size < 16384,
                "本机凭据库需要重新初始化，请重启画室。",
                "vault",
                409,
            )
            current = parse(_protect(self.marker.read_bytes(), decrypt=True))
            check(
                current == {"vault": self.vault, "origin": self.origin, "head": rec[0]},
                "本机凭据库与工作区不匹配，请重启画室或重新填写 API Key。",
                "vault",
                409,
            )
        except OSError:
            fail("本机凭据文件读取失败。", "vault", 409)

    def advance(self, tx, *, first=False):
        if not first:
            self.assert_current(tx)
        head = uid()
        payload = encode(dict(vault=self.vault, origin=self.origin, head=head)).encode()
        atomic(self.marker, _protect(payload), replace=True)
        tx.execute("INSERT OR REPLACE INTO meta VALUES('provider_head',?)", (head,))

    def get_preferences(self, tx=None):
        if tx is not None:
            raw = tx.execute("SELECT value FROM meta WHERE k='preferences'").fetchone()
        else:
            with self.db.tx(False) as rtx:
                raw = rtx.execute("SELECT value FROM meta WHERE k='preferences'").fetchone()
        if not raw:
            return dict(confirmMode=DEFAULT_PREFS["confirmMode"],
                        safetyValve=dict(DEFAULT_PREFS["safetyValve"]))
        try:
            saved = parse(raw[0])
            valve = dict(DEFAULT_PREFS["safetyValve"], **(saved.get("safetyValve") or {}))
            mode = saved.get("confirmMode") if saved.get("confirmMode") in ("smart", "always") else "always"
            return {"confirmMode": mode, "safetyValve": valve}
        except Exception:
            return dict(confirmMode="always", safetyValve=dict(DEFAULT_PREFS["safetyValve"], paused=True))

    def set_preferences(self, params):
        fields(params, ["confirmMode", "safetyValve", "expected"])
        # A partial edit must read and merge against the same committed version.
        # A form that replaces all settings must also supply what it displayed.
        with self.db.tx() as tx:
            cur = self.get_preferences(tx)
            if "expected" in params:
                check(encode(params["expected"]) == encode(cur),
                      "安全阀设置已更新。请重新打开「用量与安全阀」核对后再保存。", "conflict", 409)
            self._apply_preferences(cur, params)
            tx.execute("INSERT OR REPLACE INTO meta VALUES('preferences',?)", (encode(cur),))
        return cur

    @staticmethod
    def _apply_preferences(cur, params):
        if "confirmMode" in params:
            check(params["confirmMode"] in ("smart", "always"), "确认模式仅支持 smart 或 always。")
            cur["confirmMode"] = params["confirmMode"]
        if "safetyValve" in params:
            sv = params["safetyValve"]
            check(isinstance(sv, dict), "安全阀配置格式无效。")
            fields(sv, ["dailyLimit", "maxParallel", "paused", "maxRunImages", "maxRunActions", "maxModelNodes"])
            if "dailyLimit" in sv:
                cur["safetyValve"]["dailyLimit"] = bounded(sv["dailyLimit"], 1, 5000, "每日限额")
            if "maxParallel" in sv:
                cur["safetyValve"]["maxParallel"] = bounded(sv["maxParallel"], 1, 4, "并发上限")
            if "paused" in sv:
                check(type(sv["paused"]) is bool, "暂停状态应为布尔值。")
                cur["safetyValve"]["paused"] = sv["paused"]
            if "maxRunImages" in sv:
                cur["safetyValve"]["maxRunImages"] = bounded(sv["maxRunImages"], 1, 16, "单次最大生图张数")
            if "maxRunActions" in sv:
                cur["safetyValve"]["maxRunActions"] = bounded(sv["maxRunActions"], 1, 48, "单次最大外部调用数")
            if "maxModelNodes" in sv:
                cur["safetyValve"]["maxModelNodes"] = bounded(sv["maxModelNodes"], 1, 24, "单图最大模型节点数")

    def audit(self, tx, target, event, details):
        seq = tx.execute("SELECT coalesce(max(seq),0)+1 FROM provider_events").fetchone()[0]
        store(
            self.db,
            tx,
            "provider_events",
            dict(seq=seq, created=utc(), target=target, event=event, details=encode(details)),
        )

    def secret_path(self, ref):
        check(isinstance(ref, str) and RUN_ID.fullmatch(ref), "尚未设置 API Key。", "no_key", 409)
        return plain(plain(self.directory) / (ref + ".dpapi"))

    def configured(self, cfg):
        if cfg.get("localEndpoint"):
            return bool(
                cfg["vault"] == self.vault
                and cfg["environment"] == self.environment
                and (not cfg.get("credential") or self.secret_path(cfg["credential"]).is_file())
            )
        return bool(
            cfg["credential"]
            and cfg["vault"] == self.vault
            and cfg["environment"] == self.environment
            and self.secret_path(cfg["credential"]).is_file()
        )

    def secret(self, tx, cfg):
        self.assert_current(tx)
        check(self.configured(cfg), "API Key 未配置或已失效，请在服务商设置中重新填写。", "no_key", 409)
        if cfg.get("localEndpoint") and not cfg.get("credential"):
            return ""
        try:
            path = self.secret_path(cfg["credential"])
            check(path.stat().st_size <= 32768, "凭据文件损坏。", "no_key", 409)
            data = parse(_protect(path.read_bytes(), decrypt=True))
            check(
                data.get("binding") == self.key_binding(cfg) and data.get("ref") == cfg["credential"],
                "凭据与当前服务商地址不匹配。",
                "no_key",
                409,
            )
            transport.check_key(data["key"], ca=self.ca, local_endpoint=bool(cfg.get("localEndpoint")))
            return data["key"]
        except (OSError, KeyError, AttributeError, transport.TransportError):
            fail("本机 API Key 无法解密，请重新保存。", "no_key", 409)

    def key_binding(self, cfg):
        return digest([self.origin, self.vault, self.environment, cfg["id"], cfg["base"], cfg["protocol"]])

    def _connection(self, tx, data, old):
        protocol = data.setdefault("protocol", PROTOCOL)
        check(type(protocol) is str and protocol in capabilities.LIMITS, "不支持的服务商协议。", "capability")
        local_ep = bool(data.get("localEndpoint", False))
        check(type(data.get("localEndpoint", False)) is bool, "本机服务标记须为布尔值。")
        data["localEndpoint"] = local_ep
        supplied = data.pop("key", None)
        forget = data.pop("forget", False)
        check(type(forget) is bool and not (forget and supplied is not None), "不能同时更新和清除密钥。")
        try:
            if supplied is not None and supplied != "":
                transport.check_key(supplied, ca=self.ca, local_endpoint=local_ep)
                check(
                    all(
                        supplied.casefold() not in str(data.get(field)).casefold()
                        for field in ("base", "name", "id")
                    ),
                    "请只在 API Key 输入框填写密钥。",
                    "key_in_config",
                )
            elif supplied == "":
                supplied = None
            data["base"] = transport.normalize_base(
                data.get("base"), protocol=protocol, ca=self.ca, local_endpoint=local_ep
            )
            if local_ep:
                proxy_mode = "direct"
                proxy_port = 0
                proxy_host = "127.0.0.1"
            else:
                proxy_port = data.get("proxyPort", 0) or 0
                proxy_mode = net_proxy.normalize_mode(data.get("proxyMode"), proxy_port)
                proxy_host = (data.get("proxyHost") or "127.0.0.1").strip()
                transport.check_proxy(proxy_mode, proxy_port, proxy_host, ca=self.ca)
            data["proxyMode"] = proxy_mode
            if proxy_mode == "manual":
                data["proxyHost"] = proxy_host
                data["proxyPort"] = proxy_port
            else:
                data.pop("proxyPort", None)
                data.pop("proxyHost", None)
        except transport.TransportError as e:
            fail(e.message, e.code)
        data["timeout"] = bounded(data.get("timeout", 180), 5, 600, "请求超时秒数")
        reuse = (
            old and old["protocol"] == protocol and old["base"] == data["base"]
            and bool(old.get("localEndpoint", False)) == local_ep and self.configured(old)
        )
        data.update(
            environment=self.environment,
            vault=self.vault,
            credential=old["credential"] if reuse and not forget else "",
        )
        if supplied is not None:
            ref = data["credential"] = uid()
            protected = _protect(encode(dict(key=supplied, binding=self.key_binding(data), ref=ref)).encode())
            atomic(self.secret_path(ref), protected)
        if forget and not local_ep:
            data["enabled"] = False
        check(
            local_ep or data["credential"] or not data["enabled"],
            "请填写 API Key 后再启用公网服务商（本机 127.0.0.1 服务可开启 localEndpoint 免密钥）。",
            "no_key",
            409,
        )

    def _model(self, tx, data, incoming, old):
        conn = setting(self.db, tx, "connection", identifier(data.get("connection"), "服务商 ID"))
        data.pop("confirmReceiver", None)
        data.pop("connectionRev", None)
        name = text_value(data.get("modelId"), 256, "模型 ID")
        check(name == name.strip() and name.isprintable() and "://" not in name, "请填写有效的模型 ID。")
        cap = data.get("capability")
        if cap not in ("text", "edit", "image"):
            cap = capabilities.infer_model(conn["protocol"], name, home=self.home)["capability"]
            data["capability"] = cap
        try:
            data["modelId"] = transport.normalize_model(name, conn["protocol"])
        except transport.TransportError as exc:
            fail(exc.message, exc.code)
        if old and (old["modelId"] != data["modelId"] or old["connection"] != data["connection"] or
                    old["capability"] != cap or incoming.get("builtin") is True):
            # An earlier model's manual choices cannot declare capabilities on
            # a different recipient. Keep only explicitly supplied fields.
            for k in ("sizes", "qualities", "aspect_ratios", "image_sizes", "max_refs",
                      "context", "notes", "send_b64_format"):
                if k not in incoming:
                    data.pop(k, None)
        recommended = data.setdefault("skills", [])
        check(type(recommended) is list and len(recommended) <= 6
              and all(type(k) is str for k in recommended) and len(set(recommended)) == len(recommended),
              "最多推荐 6 份 Skill。", "skill_source")
        for item in recommended:
            setting(self.db, tx, "skill", identifier(item, "Skill ID"))
        manual = (incoming.get("kind") == "model" and not old or "builtin" in incoming or
                  bool({"sizes", "qualities", "aspect_ratios", "image_sizes", "max_refs"} & incoming.keys()) or
                  bool(old and old.get("declared") == "manual"))
        capabilities.define(data, conn, home=self.home, manual=manual)

    def _preset(self, tx, data):
        model = setting(self.db, tx, "model", identifier(data.get("model"), "模型 ID"))
        for key in capabilities.OPTIONS:
            data.setdefault(key, "")
        capabilities.resolve(model, data, {})
        data["purpose"] = text_value(data.get("purpose", ""), 120, "备注", empty=True)
        data["prefix"] = text_value(data.get("prefix", ""), 4096, "固定前缀", lines=True, empty=True)

    def skill_history(self, params):
        fields(params, ("id", "before"), ("id",))
        key = identifier(params["id"], "Skill ID")
        before = bounded(params.get("before", 2_147_483_647), 1, 2_147_483_647, "历史边界")
        with self.db.tx(False) as tx:
            setting(self.db, tx, "skill", key)
            versions = []
            for raw in tx.execute("SELECT * FROM provider_settings WHERE kind='skill' AND id=? AND rev<? "
                                  "ORDER BY rev DESC LIMIT 41", (key, before)):
                row = verified(self.db, "provider_settings", raw)
                versions.append(dict(parse(row.pop("payload")), **row))
            return dict(id=key, versions=versions[:40], next=versions[39]["rev"] if len(versions) > 40 else None)

    def _skill(self, tx, incoming, data):
        from .bridge import safe_parameter_text
        source, rev = incoming.get("source"), incoming.get("sourceRev")
        data.pop("source", None)
        data.pop("sourceRev", None)
        if "source" in incoming or "sourceRev" in incoming:
            identifier(source, "Skill 来源")
            bounded(rev, 1, 2_147_483_646, "源版本")
            check("content" not in incoming and (not data["rev"] or source == data["id"]),
                  "复制需使用新名称，回滚需针对同一 Skill。", "skill_source")
            raw = tx.execute("SELECT * FROM provider_settings WHERE kind='skill' AND id=? AND rev=?",
                             (source, rev)).fetchone()
            check(raw, "找不到对应的 Skill 版本。", "skill_source", 409)
            src = parse(verified(self.db, "provider_settings", raw)["payload"])
            data.update(source=source, sourceRev=rev, content=src["content"])
            if "name" not in incoming:
                data["name"] = src["name"]
        value = text_value(data.get("content"), 4096, "Skill 内容", lines=True)
        check(safe_parameter_text(value) and not looks_like_key(value),
              "Skill 只接受纯文本，不能包含链接或密钥。", "unsafe_field")
        data["sha256"] = sha(value.encode())

    def _permission(self, tx, data):
        conn = setting(self.db, tx, "connection", identifier(data.get("connection"), "服务商 ID"))
        mat = material(self.db, tx, data.get("material"), data.get("version"))
        data.update(
            connectionRev=conn["rev"], sha256=mat["image"]["sha256"], vault=self.vault, purpose=mat["purpose"]
        )

    def _judge_permission(self, tx, data):
        conn = setting(self.db, tx, "connection", identifier(data.get("connection"), "服务商 ID"))
        allow_cand = data.get("allowCandidates", False)
        allow_refs = data.get("allowReferences", False)
        check(type(allow_cand) is bool and type(allow_refs) is bool, "视觉评审许可须使用布尔值。")
        data.update(connectionRev=conn["rev"], vault=self.vault,
                    allowCandidates=allow_cand, allowReferences=allow_refs)

    def _world_permission(self, tx, data):
        conn = setting(self.db, tx, "connection", identifier(data.get("connection"), "服务商 ID"))
        scope_type = data.get("scopeType", "world")
        check(scope_type in ("world", "entity"), "常驻外发委托范围类型须为 world 或 entity。")
        target_id = text_value(data.get("scopeTarget", ""), 96, "委托目标 ID").strip()
        check(
            (scope_type == "world" and target_id == "*")
            or bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,95}", target_id)),
            "委托目标 ID 格式无效。",
        )
        allow_judge = bool(data.get("allowJudge", True))
        check(type(data.get("allowJudge", True)) is bool, "评审对照开关须为布尔值。")
        data.update(
            connectionRev=conn["rev"],
            vault=self.vault,
            scopeType=scope_type,
            scopeTarget=target_id,
            allowJudge=allow_judge,
        )

    def _custom_module(self, tx, incoming, data):
        from . import modules
        modules.validate_module_definition(self.db, tx, incoming, data)

    @staticmethod
    def world_permission_id(connection: str, scope_type: str, scope_target: str) -> str:
        return "wperm_" + digest([connection, scope_type, scope_target])[:36]

    @staticmethod
    def judge_permission_id(connection):
        return "judge_" + digest([connection, "vision-judge"])[:36]

    @staticmethod
    def permission_id(connection, asset_id, version):
        return "allow_" + digest([connection, asset_id, version])[:36]

    def change(self, params):
        kind = params.get("kind")
        check(type(kind) is str and kind in OPTIONS, "未知的配置类型。")
        fields(params, ["id", "kind", "rev", *OPTIONS[kind]], ["kind"])
        check(
            not any(looks_like_key(v) for k, v in params.items() if k != "key"),
            "请只在 API Key 输入框填写密钥。",
            "key_in_config",
        )
        incoming = dict(params)
        if kind == "permission":
            fields(params, ["kind", "rev", *OPTIONS[kind]], ["kind", "connection", "material", "version", "enabled"])
            incoming["id"] = self.permission_id(params["connection"], params["material"], params["version"])
        elif kind == "judge_permission":
            fields(params, ["kind", "rev", *OPTIONS[kind]], ["kind", "connection", "enabled"])
            incoming["id"] = self.judge_permission_id(params["connection"])
        elif kind == "world_permission":
            fields(params, ["kind", "rev", *OPTIONS[kind]],
                   ["kind", "connection", "scopeType", "scopeTarget", "enabled"])
            incoming["id"] = self.world_permission_id(
                params["connection"], params["scopeType"], params["scopeTarget"]
            )
        elif not incoming.get("id"):
            incoming["id"] = f"{kind}_{uid()[:8]}"
        key = identifier(incoming["id"], "配置 ID")
        removed = None
        with self.db.tx() as tx:
            old = setting(self.db, tx, kind, key, optional=True)
            rev = old["rev"] if old else 0
            if "rev" in params and params["rev"] is not None:
                expected = bounded(params["rev"], 0, 2147483646, "修订号")
                check(expected == rev, "配置已在别处更新，请刷新后再试。", "conflict", 409)
            data = {**(old or {}), **incoming}
            data["rev"] = rev
            data.setdefault("enabled", True)
            check(type(data["enabled"]) is bool, "启用状态应为布尔值。")
            if kind in ("permission", "judge_permission", "world_permission") and "connectionRev" in incoming:
                current = setting(self.db, tx, "connection", identifier(data["connection"], "服务商 ID"))
                check(type(incoming["connectionRev"]) is int and incoming["connectionRev"] == current["rev"],
                      "接收方已更改，请重新核对地址与修订再授权。", "conflict", 409)
            if kind not in ("permission", "judge_permission", "world_permission"):
                data["name"] = text_value(data.get("name", key), 64, "名称").strip()
            if kind == "connection":
                self._connection(tx, data, old)
            elif kind == "skill":
                self._skill(tx, incoming, data)
            elif kind == "custom_module":
                self._custom_module(tx, incoming, data)
            elif kind == "model":
                self._model(tx, data, incoming, old)
            elif kind == "judge_permission":
                self._judge_permission(tx, data)
            elif kind == "world_permission":
                self._world_permission(tx, data)
            else:
                {"permission": self._permission, "preset": self._preset}[kind](tx, data)
            if old and kind == "connection" and old["credential"] and old["credential"] != data["credential"]:
                removed = old["credential"]
            created = utc()
            payload = {k: v for k, v in data.items() if k not in ("id", "kind", "rev", "created")}
            store(
                self.db,
                tx,
                "provider_settings",
                dict(kind=kind, id=key, rev=rev + 1, created=created, payload=encode(payload)),
            )
            if old and (kind != "preset" or not data["enabled"]):
                self.advance(tx)
            self.audit(
                tx,
                key,
                kind,
                dict(rev=rev + 1, enabled=data["enabled"], rotated="key" in incoming, revoked=bool(removed)),
            )
            result = self.public(setting(self.db, tx, kind, key))
        if removed:
            try:
                self.secret_path(removed).unlink(missing_ok=True)
            except OSError:
                pass
        return result

    def public(self, record):
        result = {k: v for k, v in record.items() if k not in ("credential", "vault")}
        if record["kind"] == "connection":
            mode = net_proxy.normalize_mode(result.get("proxyMode"), result.get("proxyPort", 0))
            result.update(
                proxyMode=mode,
                configured=self.configured(record),
                keyRef=record["credential"][:8],
                test=record["environment"] != "production",
            )
        return result

    def import_material(self, params):
        fields(params, ["id", "version", "label", "purpose", "data", "keepAlpha"], ["label", "data"])
        key = identifier(params.get("id") or f"art_{uid()[:8]}", "素材 ID")
        label = text_value(params["label"], 64, "素材名").strip()
        purpose = params.get("purpose", "actor")
        check(valid_purpose(purpose), "参考用途无效。")
        keep_alpha = bool(params.get("keepAlpha", False))
        raw, rgb, fmt = _import_picture(params["data"], keep_alpha=keep_alpha)
        image = dict(self.archive.put(rgb), original=self.archive.keep(raw), raw_size=len(raw), format=fmt)
        with self.db.tx() as tx:
            now = tx.execute("SELECT coalesce(max(version),0) FROM materials WHERE id=?", (key,)).fetchone()[0]
            if "version" in params and params["version"] is not None:
                previous = bounded(params["version"], 0, 2147483646, "版本号")
                check(previous == now, "素材版本已更新，请刷新后再试。", "conflict", 409)
            store(
                self.db,
                tx,
                "materials",
                dict(
                    id=key, version=now + 1, label=label, purpose=purpose, image=encode(image), created=utc()
                ),
            )
            return material(self.db, tx, key, now + 1)

    def check_material(self, mat):
        image = mat["image"]
        self.archive.original(image["original"], image["raw_size"])
        return self.archive.data(image)

    def fetch_material(self, key, version):
        with self.db.tx(False) as tx:
            mat = material(self.db, tx, key, version)
        return self.check_material(mat)
