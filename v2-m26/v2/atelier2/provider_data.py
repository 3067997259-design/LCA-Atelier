"""Owner-only provider configuration. No discovery, provider HTTP or model execution here."""

from __future__ import annotations

import base64
import binascii
from io import BytesIO
import os
from pathlib import Path

from PIL import Image

from . import capabilities, transport
from .common import (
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

PURPOSES = ("actor", "wide", "close", "object", "style")
PROTOCOL = capabilities.OPENAI
COMMON = ("name", "enabled")
OPTIONS = {
    "connection": (*COMMON, "protocol", "base", "timeout", "proxyPort", "key", "forget"),
    "model": (*COMMON, "connection", "modelId", "capability", "sizes", "qualities",
              "builtin", "aspect_ratios", "image_sizes", "max_refs", "skills",
              "connectionRev", "confirmReceiver"),
    "preset": (*COMMON, "model", "size", "quality", "aspect_ratio", "image_size", "prefix", "purpose"),
    "skill": (*COMMON, "content", "source", "sourceRev"),
    "permission": ("connection", "connectionRev", "material", "version", "enabled"),
}


def bounded(value, low, high, label):
    check(type(value) is int and low <= value <= high, f"{label}需要 {low} 至 {high} 的整数。")
    return value


def verified(db, table, raw):
    row = dict(raw)
    db._verify(table, row, row.pop("proof"))
    return row


def store(db, tx, table, row):
    # All identifiers are static module constants or column names from a verified database row.
    record = dict(row, proof=db.sign(table, row))
    tx.execute(
        f"INSERT INTO {table}({','.join(record)}) VALUES({','.join('?' for _ in record)})",
        tuple(record.values()),
    )


def update(db, tx, table, row, **changes):
    check(set(changes) <= set(row) and "id" not in changes, "外部记录字段不合法")
    value = row | changes
    patch = dict(changes, proof=db.sign(table, value))
    query = f"UPDATE {table} SET " + ",".join(k + "=?" for k in patch) + " WHERE id=? AND proof=?"
    check(
        tx.execute(query, (*patch.values(), row["id"], db.sign(table, row))).rowcount == 1,
        "这项操作已发生变化。",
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
    check(raw, "未找到绑定的连接、模型或预设，请打开模型管理并重新选择。", "no_binding", 409)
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
    check(raw, f"缺少指定素材 {key} 的第 {version} 版。不会用其他版本代替。", "material_missing", 409)
    row = verified(db, "materials", raw)
    row["image"] = parse(row["image"])
    return row


def _import_picture(data):
    check(type(data) is str and len(data) <= (MAX_IMAGE + 2) // 3 * 4, "图片过大", "image_size")
    try:
        raw = base64.b64decode(data, validate=True)
        check(0 < len(raw) <= MAX_IMAGE, "图片原件限 16 MiB。", "image_size")
        with Image.open(BytesIO(raw), formats=["PNG", "JPEG", "WEBP"]) as im:
            check(
                getattr(im, "n_frames", 1) == 1 and max(im.size) <= 3200,
                "仅接受单帧图片，最长边 3200 像素。",
                "image_size",
            )
            im.verify()
        with Image.open(BytesIO(raw), formats=["PNG", "JPEG", "WEBP"]) as im:
            im.load()
            layer = im.convert("RGBA")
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
        fail("图片无法完整解码。请选择单帧 PNG、JPEG 或 WebP。", "bad_image")


class Registry:
    def __init__(self, home, db, archive):
        self.db, self.archive = db, archive
        self.ca = None
        self.environment = "production"
        if "ATELIER_TEST_CA" in os.environ:
            path = Path(os.environ["ATELIER_TEST_CA"])
            check(
                home.resolve() != (ROOT / "data" / "atelier-v2").resolve()
                and path.is_absolute()
                and not path.drive.startswith("\\")
                and plain(path).is_file()
                and 0 < path.stat().st_size < 65536,
                "测试模式仅限隔离工作区和显式测试证书。",
                "test_only",
                409,
            )
            self.ca = path
            self.environment = "lab-" + sha(path.read_bytes())
        self.directory = directory(home / "provider-vault")
        self.marker = plain(self.directory / "generation.dpapi")
        self.origin = digest([db.space, str(home.resolve()).casefold()])
        with db.tx() as tx:
            try:
                current = parse(_protect(self.marker.read_bytes(), decrypt=True))
                self.vault = current["vault"]
                self.assert_current(tx)
            except (OSError, ValueError, TypeError, KeyError, Fault):
                # A backup never carries this private generation. A new generation has no
                # existing grants, even when the owner re-enters the exact same secret.
                self.vault = uid()
                self.advance(tx, first=True)
                self.audit(tx, "workspace", "new_vault", {"version": self.vault[:8]})

    def assert_current(self, tx):
        try:
            rec = tx.execute("SELECT value FROM meta WHERE k='provider_head'").fetchone()
            check(
                rec and plain(self.marker).is_file() and self.marker.stat().st_size < 16384,
                "缺少本机外发记录，请停机重开并重新绑定。",
                "vault",
                409,
            )
            current = parse(_protect(self.marker.read_bytes(), decrypt=True))
            check(
                current == {"vault": self.vault, "origin": self.origin, "head": rec[0]},
                "本机外发记录与账本不匹配。已冻结外发，请停机后复核。",
                "vault",
                409,
            )
        except OSError:
            fail("本机凭据不可用，请检查存储。", "vault", 409)

    def advance(self, tx, *, first=False):
        """Fail closed if a DB snapshot is restored without this matching private head.

        Advance the local anchor BEFORE committing an irreversible send/revocation.
        Loss of either write can require rebinding, but can never replenish a grant.
        """
        if not first:
            self.assert_current(tx)
        head = uid()
        payload = encode(dict(vault=self.vault, origin=self.origin, head=head)).encode()
        atomic(self.marker, _protect(payload), replace=True)
        tx.execute("INSERT OR REPLACE INTO meta VALUES('provider_head',?)", (head,))

    def audit(self, tx, target, event, details):
        seq = tx.execute("SELECT coalesce(max(seq),0)+1 FROM provider_events").fetchone()[0]
        store(
            self.db,
            tx,
            "provider_events",
            dict(seq=seq, created=utc(), target=target, event=event, details=encode(details)),
        )

    def secret_path(self, ref):
        check(isinstance(ref, str) and RUN_ID.fullmatch(ref), "未设置凭据，请重新绑定。", "no_key", 409)
        return plain(plain(self.directory) / (ref + ".dpapi"))

    def configured(self, cfg):
        return bool(
            cfg["credential"]
            and cfg["vault"] == self.vault
            and cfg["environment"] == self.environment
            and self.secret_path(cfg["credential"]).is_file()
        )

    def secret(self, tx, cfg):
        self.assert_current(tx)
        check(self.configured(cfg), "凭据缺失或工作区已经恢复，请重新设置密钥并授权。", "no_key", 409)
        try:
            path = self.secret_path(cfg["credential"])
            check(path.stat().st_size <= 32768, "凭据损坏", "no_key", 409)
            data = parse(_protect(path.read_bytes(), decrypt=True))
            check(
                data.get("binding") == self.key_binding(cfg) and data.get("ref") == cfg["credential"],
                "凭据与当前连接目标不符。",
                "no_key",
                409,
            )
            transport.check_key(data["key"], ca=self.ca)
            return data["key"]
        except (OSError, KeyError, AttributeError, transport.TransportError):
            fail("本机供应商凭据无效。请重新设置。", "no_key", 409)

    def key_binding(self, cfg):
        return digest([self.origin, self.vault, self.environment, cfg["id"], cfg["base"], cfg["protocol"]])

    def _connection(self, tx, data, old):
        protocol = data.setdefault("protocol", PROTOCOL)
        check(type(protocol) is str and protocol in capabilities.LIMITS, "连接协议无效。", "capability")
        supplied = data.pop("key", None)
        forget = data.pop("forget", False)
        check(type(forget) is bool and not (forget and supplied is not None), "撤销与轮换不可同时操作。")
        try:
            if supplied is not None:
                transport.check_key(supplied, ca=self.ca)
                check(
                    all(
                        supplied.casefold() not in str(data.get(field)).casefold()
                        for field in ("base", "name", "id")
                    ),
                    "密钥只能填写在 API Key 栏，请检查基址、名称和 ID。",
                    "key_in_config",
                )
            data["base"] = transport.normalize_base(data.get("base"), protocol=protocol, ca=self.ca)
            transport.check_proxy(data.get("proxyPort", 0), data["base"], protocol, self.ca)
            if not data.get("proxyPort"):
                data.pop("proxyPort", None)
        except transport.TransportError as e:
            fail(e.message, e.code)
        data["timeout"] = bounded(data.get("timeout", 180), 5, 600, "单次请求秒数")
        reuse = old and old["protocol"] == protocol and old["base"] == data["base"] and self.configured(old)
        data.update(
            environment=self.environment,
            vault=self.vault,
            credential=old["credential"] if reuse and not forget else "",
        )
        if supplied is not None:
            ref = data["credential"] = uid()
            protected = _protect(encode(dict(key=supplied, binding=self.key_binding(data), ref=ref)).encode())
            atomic(self.secret_path(ref), protected)
        if forget:
            data["enabled"] = False
        check(
            data["credential"] or not data["enabled"],
            "新目标、已恢复的连接或已撤销的密钥须重新录入 Key。也可先停用并保存。",
            "no_key",
            409,
        )

    def _model(self, tx, data, incoming, old):
        conn = setting(self.db, tx, "connection", identifier(data.get("connection"), "连接 ID"))
        confirm = data.pop("confirmReceiver", False)
        rev = data.pop("connectionRev", None)
        check(type(confirm) is bool, "请明确核对新的模型收件方。", "receiver_confirm")
        if "connectionRev" in incoming:
            check(type(rev) is int and rev == conn["rev"], "连接修订已变，请刷新并核对模型收件方。", "conflict", 409)
        moved = old and old.get("endpointHash") != capabilities.receiver(conn)
        if moved and set(incoming) == {"kind", "id", "rev", "enabled"} and data["enabled"] is False:
            return  # retain the prior definition, including the stale receiver binding
        if moved:
            check(confirm and rev == conn["rev"] and
                  {"connection", "modelId", "capability", "builtin"} <= incoming.keys(),
                  "模型收件方已变或缺少原绑定。请核对并重新声明模型、连接及操作。"
                  "命令行请使用 --confirm-receiver、--connection-rev 和 --manual 或 --builtin。",
                  "receiver_confirm", 409)
        if old and (moved or any(data.get(k) != old.get(k) for k in
                                 ("capability", "connection", "modelId", "builtin"))):
            # Controls are scoped to this receiver + model + operation. Start
            # from a blank declaration or from the chosen built-in profile.
            for field in ("sizes", "qualities", "aspect_ratios", "image_sizes", "max_refs", "skills"):
                if field not in incoming:
                    data.pop(field, None)
        name = text_value(data.get("modelId"), 256, "供应商模型 ID")
        check(name == name.strip() and name.isprintable() and "://" not in name, "请填写精确模型 ID。")
        check(data.get("capability") in ("text", "edit", "image"), "请手动选择一种协议能力。")
        try:
            data["modelId"] = transport.normalize_model(name, conn["protocol"])
        except transport.TransportError as exc:
            fail(exc.message, exc.code)
        recommended = data.setdefault("skills", [])
        check(type(recommended) is list and len(recommended) <= 6
              and all(type(k) is str for k in recommended) and len(set(recommended)) == len(recommended),
              "仅可推荐 0 到 6 份不同的本机 Skill。", "skill_source")
        for item in recommended:
            setting(self.db, tx, "skill", identifier(item, "推荐 Skill ID"))
        capabilities.define(data, conn)

    def _preset(self, tx, data):
        model = setting(self.db, tx, "model", identifier(data.get("model"), "模型 ID"))
        for key in capabilities.OPTIONS:
            data.setdefault(key, "")
        capabilities.resolve(model, data, {})
        data["purpose"] = text_value(data.get("purpose", ""), 120, "预设用途", empty=True)
        data["prefix"] = text_value(data.get("prefix", ""), 4096, "固定提示词", lines=True, empty=True)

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
                  "复制请使用新 ID，回滚请使用同一份资料，不可同时提交正文。", "skill_source")
            raw = tx.execute("SELECT * FROM provider_settings WHERE kind='skill' AND id=? AND rev=?",
                             (source, rev)).fetchone()
            check(raw, "未找到选中的 Skill 修订。", "skill_source", 409)
            src = parse(verified(self.db, "provider_settings", raw)["payload"])
            data.update(source=source, sourceRev=rev, content=src["content"])
            if "name" not in incoming:
                data["name"] = src["name"]
        value = text_value(data.get("content"), 4096, "Skill 正文", lines=True)
        check(safe_parameter_text(value) and not looks_like_key(value),
              "写作资料只可填写纯文字，不接受链接、文件路径或凭据。", "unsafe_field")
        data["sha256"] = sha(value.encode())

    def _permission(self, tx, data):
        conn = setting(self.db, tx, "connection", identifier(data.get("connection"), "连接 ID"))
        check(
            type(data["connectionRev"]) is int and data["connectionRev"] == conn["rev"],
            "许可页中的连接已经改变，请刷新并核对接收地址和修订。",
            "conflict",
            409,
        )
        mat = material(self.db, tx, data.get("material"), data.get("version"))
        check(
            not data["enabled"] or (self.configured(conn) and conn["enabled"]),
            "请先启用并绑定目标连接。",
            "no_key",
            409,
        )
        data.update(
            connectionRev=conn["rev"], sha256=mat["image"]["sha256"], vault=self.vault, purpose=mat["purpose"]
        )

    @staticmethod
    def permission_id(connection, asset_id, version):
        return "allow_" + digest([connection, asset_id, version])[:36]

    def change(self, params):
        kind = params.get("kind")
        check(type(kind) is str and kind in OPTIONS, "未知的配置类型。")
        fields(params, ["id", "kind", "rev", *OPTIONS[kind]], ["kind", "rev"])
        check(
            not any(looks_like_key(v) for k, v in params.items() if k != "key"),
            "公开字段中疑似含密钥。请清空后重填，密钥仅可放入连接的 API Key 栏。",
            "key_in_config",
        )
        incoming = dict(params)
        if kind == "permission":
            fields(params, ["kind", "rev", *OPTIONS[kind]], OPTIONS[kind])
            incoming["id"] = self.permission_id(params["connection"], params["material"], params["version"])
        key = identifier(incoming.get("id"), "配置 ID")
        rev = bounded(params["rev"], 0, 2147483646, "配置修订号")
        removed = None
        with self.db.tx() as tx:
            old = setting(self.db, tx, kind, key, optional=True)
            check(rev == (old["rev"] if old else 0), "配置已更改，请刷新后再提交。", "conflict", 409)
            data = {**(old or {}), **incoming}
            data.setdefault("enabled", True)
            check(type(data["enabled"]) is bool, "请明确启用状态。")
            if kind != "permission":
                data["name"] = text_value(data.get("name", key), 64, "名称").strip()
            if kind == "connection":
                self._connection(tx, data, old)
            elif kind == "skill":
                self._skill(tx, incoming, data)
            elif kind == "model":
                self._model(tx, data, incoming, old)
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
                result["cleanupWarning"] = "旧密钥已失效，无法清理其加密文件。"
        return result

    def public(self, record):
        result = {k: v for k, v in record.items() if k not in ("credential", "vault")}
        if record["kind"] == "connection":
            result.update(
                configured=self.configured(record),
                keyRef=record["credential"][:8],
                test=record["environment"] != "production",
            )
        return result

    def import_material(self, params):
        keys = ["id", "version", "label", "purpose", "data"]
        fields(params, keys, keys)
        key = identifier(params["id"], "素材 ID")
        previous = bounded(params["version"], 0, 2147483646, "上一版本号")
        label = text_value(params["label"], 64, "素材名")
        purpose = params["purpose"]
        check(purpose in PURPOSES, "请选择参考用途。")
        raw, rgb, fmt = _import_picture(params["data"])
        image = dict(self.archive.put(rgb), original=self.archive.keep(raw), raw_size=len(raw), format=fmt)
        with self.db.tx() as tx:
            now = tx.execute("SELECT coalesce(max(version),0) FROM materials WHERE id=?", (key,)).fetchone()[
                0
            ]
            check(previous == now, "素材版本已变化，请刷新后再导入。", "conflict", 409)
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
