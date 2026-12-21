"""Offline, same-Windows-user workspace backup. No in-place restore, no runner."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime
import hashlib
import hmac
import os
from pathlib import Path
import shutil
import sqlite3

from . import VERSION
from .common import HEX, Fault, atomic, check, digest, directory, encode, fail, parse, plain, sha, uid, utc
from .external_schema import verify_external
from .identity import Exclusive, _load
from .journal import Journal
from .media import MAX_IMAGE, read_png
from .migration import VERSION as SCHEMA_VERSION, check_schema
from .studio import _images

BASE = ("workspace.json", "atelier.sqlite", "credentials/archive.dpapi")
SIDECARS = ("atelier.sqlite-wal", "atelier.sqlite-shm", "atelier.sqlite-journal", "instance.json")
STOP = "请先双击 Stop-Atelier.cmd 正常停机。上次异常退出时，请先重开画室再正常停止。"


def _owned(file: Path):
    plain(file)
    check(file.is_file(), f"备份缺件 {file.name}，请核对工作区。", "backup_missing", 409)
    info = file.stat()
    check(info.st_nlink == 1, f"拒绝使用硬链接 {file.name}。", "unsafe_path", 409)
    return info.st_size


def _clean(home):
    for name in SIDECARS:
        check(not plain(home / name).exists(), "工作区尚未完整关闭。" + STOP, "backup_unclean", 409)


def _sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _png(images, ref):
    key = ref["sha256"]
    dimensions = (ref["bytes"], ref["width"], ref["height"])
    check(ref.get("kind") == "image" and type(key) is str and HEX.fullmatch(key)
          and all(type(size) is int and size > 0 for size in dimensions)
          and images.setdefault(key, dimensions) == dimensions,
          "图片摘要、尺寸或登记信息不一致。", "archive_mismatch", 409)


def _original(originals, key, size):
    check(type(key) is str and HEX.fullmatch(key) and type(size) is int and 0 < size <= MAX_IMAGE
          and originals.setdefault(key, size) == size,
          "上游原件的摘要或长度无效。", "archive_mismatch", 409)


def _external(db, reader, images, originals, schema=SCHEMA_VERSION):
    """Persist historical charges and every registered source, including unused asset versions."""
    verify_external(db, reader, schema)
    check(db.execute("SELECT 1 FROM external_actions WHERE state IN ('reserved','sending') LIMIT 1").fetchone() is None,
          "检测到未结清的外部操作。" + STOP, "backup_unclean", 409)
    for key, size, record in db.execute("SELECT original,raw_size,image FROM external_actions"):
        if key is not None or size is not None:
            _original(originals, key, size)
        if record is not None:
            _png(images, parse(record))
    for (record,) in db.execute("SELECT image FROM materials"):
        ref = parse(record)
        _png(images, ref)
        _original(originals, ref["original"], ref["raw_size"])
    if schema >= 3:
        # A signed binding owns its normalized crop, even if still a candidate,
        # superseded or never selected in a run. Keep every historical version.
        for (payload_raw,) in db.execute("SELECT payload FROM asset_bindings"):
            crop = parse(payload_raw).get("croppedImage")
            if crop is not None:
                _png(images, crop)
        for (payload_raw,) in db.execute("SELECT payload FROM blind_reviews"):
            payload = parse(payload_raw)
            for item in payload.get("items") or ():
                if isinstance(item, dict) and item.get("blindImage"):
                    _png(images, item["blindImage"])


class _Reader(Journal):
    """Only Journal's signed row readers are used; never initialize, recover or migrate the source."""

    def __init__(self, token):
        self.signing = hmac.digest(token.encode(), b"atelier-archive-v1", "sha256")
        self.unconfirmed = {}

    def inspect(self, db, home, schema):
        check_schema(db, schema)
        check(
            db.execute("PRAGMA integrity_check").fetchall()[0][0] == "ok"
            and db.execute("PRAGMA foreign_key_check").fetchone() is None,
            "数据库没有通过完整性检查，请保留原目录并检查备份。",
            "database",
            409,
        )
        meta = dict(db.execute("SELECT k,value FROM meta"))
        expected = {"application": "atelier-v2", "space": meta["space"]}
        if schema >= 3:
            check("workspace_id" in meta, "缺少工作区公开标识。", "identity", 409)
            expected["workspace_id"] = meta["workspace_id"]
        check(parse((home / "workspace.json").read_bytes()) == expected, "工作区标记不符。", "identity", 409)
        self._verify("workspace", [meta["space"],meta["workspace_id"],meta["identity"]], meta["workspace_seal"])
        # Live workspaces have both callers. Portable snapshots contain neither.
        if (home/"edition.p07").exists() or any((home/"credentials"/name).exists()
                                                 for name in ("owner.dpapi","render.dpapi")):
            for kind in ("owner","render"):
                _owned(home / "credentials" / (kind+".dpapi"))
            check(meta["identity"] == digest({k: _load(home, k) for k in ("owner", "render")}),
                  "本机身份与工作区不匹配。", "identity", 409)
        check(
            not db.execute("SELECT 1 FROM runs WHERE state IN ('queued','running') LIMIT 1").fetchone(),
            "尚有未核对的运行。" + STOP,
            "backup_unclean",
            409,
        )

        gaps = db.execute("SELECT 1 FROM revisions GROUP BY flow HAVING min(rev)<>1 OR max(rev)<>count(*)")
        check(gaps.fetchone() is None, "草稿修订不连续，请核对工作区。", "archive_mismatch", 409)
        for row in db.execute("SELECT flow, rev FROM revisions"):
            self._flow(db, row["flow"], row["rev"])
        for row in db.execute("SELECT id, rev FROM drafts"):
            self._flow(db, row["id"], row["rev"])
        for key, mark in meta.items():
            if key.startswith("archive:"):
                flow = key.removeprefix("archive:")
                check(any(mark == self.sign("shelf", [flow, rev[0]]) for rev in
                          db.execute("SELECT rev FROM revisions WHERE flow=?", (flow,))),
                      "收起工作流的签名无效。", "archive_mismatch", 409)
        last, published = None, []
        for epoch, row in enumerate(db.execute("SELECT * FROM routes ORDER BY epoch"), 1):
            route = dict(row)
            proof = route.pop("proof")
            self._verify("route", route, proof)
            check(
                (route["epoch"], route["previous"]) == (epoch, last),
                "切换记录不连续，请核对工作区。",
                "archive_mismatch",
                409,
            )
            last = route["release"]
            if route["action"] == "publish":
                published.append(last)
        current = self._route(db)
        check(current["active"], "尚无可用发布，请先完成启动。", "backup_missing", 409)

        locks = {}
        for row in db.execute("SELECT id FROM releases ORDER BY seq"):
            version = self._version(db, row["id"])
            bundle = version["bundle"]
            probe = self._item(db, version["probe"], trace=True)
            old_exec = probe["bundle"]["lock"].get("executionHash", probe["bundle"]["lock"]["hash"])
            new_exec = bundle["lock"].get("executionHash", bundle["lock"]["hash"])
            check(
                probe["state"] == "delivered"
                and probe["mode"] == ("preview" if bundle["lock"].get("providers") else "check")
                and (probe["bundle"] == bundle or (
                    old_exec == new_exec
                    and probe["bundle"]["lock"]["implementation"] == bundle["lock"]["implementation"]
                ))
                and (probe["flow"], probe["rev"]) == (version["flow"], version["rev"])
                and digest(bundle["graph"]) == bundle["lock"]["hash"]
                and digest(bundle["lock"]) == bundle["seal"],
                "发布与原始校验记录不匹配。",
                "archive_mismatch",
                409,
            )
            locks[version["id"]] = {
                "seal": bundle["seal"],
                "graph": bundle["lock"]["hash"],
                "implementation": digest(bundle["lock"]["implementation"]),
            }
        check(published == list(locks), "发布与切换记录不一致。", "archive_mismatch", 409)
        images, originals = {}, {}
        if schema >= 2:
            _external(db, self, images, originals, schema=schema)
        for row in db.execute("SELECT id FROM runs"):
            item = self._item(db, row["id"], trace=True)
            for ref in _images([item["trace"], item["result"]]):
                _png(images, ref)
        for row in db.execute("SELECT run,event,time,payload,proof FROM events WHERE event!='step'"):
            event = dict(row)
            event["payload"] = parse(event["payload"])
            proof = event.pop("proof")
            self._verify("event", event, proof)
        counts = {
            name: db.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
            for name in ("drafts", "revisions", "releases", "runs")
        }
        if schema >= 2:
            counts["originals"] = len(originals)
            for table in ("external_actions", "provider_grants", "materials"):
                counts[table] = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        if schema >= 3:
            for table in ("semantic_entities", "asset_bindings", "order_snapshots", "blind_reviews", "blind_ballots", "experiments"):
                counts[table] = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        if schema >= 4:
            from .scenelab import verify_scenes
            counts.update(verify_scenes(db, self))
            from .scene_records import inspect_records
            def visit(payload):
                for ref in _images(payload):
                    _png(images, ref)
            counts.update(inspect_records(db, self, visit))
        return dict(current, **counts, objects=len(images)), locks, images, originals


def _inventory(home, *, schema=SCHEMA_VERSION):
    """Read the closed SQLite file without creating a WAL, SHM file or an author identity."""
    _clean(home)
    plain(home / "credentials")
    plain(home / "objects")
    if schema >= 2:
        plain(home / "originals")
    for name in BASE:
        _owned(home / name)
    reader = _Reader(_load(home, "archive"))
    uri = (home / "atelier.sqlite").as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA temp_store=MEMORY")
        counts, locks, images, originals = reader.inspect(db, home, schema)
    files = {name: _sha(home / name) for name in BASE}
    for key, (size, width, height) in sorted(images.items()):
        name = f"objects/{key[:2]}/{key}.png"
        file = home / name
        plain(file.parent)
        check(
            _owned(file) == size and 0 < size <= MAX_IMAGE,
            f"原件 {key[:12]} 大小不符。",
            "file_mismatch",
            409,
        )
        raw = file.read_bytes()
        check(sha(raw) == key, f"原件 {key[:12]} 摘要不符。", "file_mismatch", 409)
        with read_png(raw) as im:
            check(im.size == (width, height), "原件尺寸不符。", "file_mismatch", 409)
        files[name] = key
    for key, size in sorted(originals.items()):
        name = f"originals/{key[:2]}/{key}.bin"
        file = home / name
        plain(file.parent)
        check(_owned(file) == size and _sha(file) == key,
              f"上游原件 {key[:12]} 大小或摘要不符。", "file_mismatch", 409)
        files[name] = key
    _clean(home)
    return counts, locks, files


def _name():
    return "Atelier-" + datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uid()[:10]


def _copy_files(home, dest, files):
    """Copy only paths enumerated by _inventory. Never walk the home or the provider vault."""
    directory(dest / "credentials")
    directory(dest / "objects")
    directory(dest / "originals")
    for name, expected in files.items():
        source, target = home / name, dest / name
        plain(source.parent)
        _owned(source)
        directory(target.parent)
        with source.open("rb") as old, target.open("xb") as new:
            shutil.copyfileobj(old, new)
            new.flush()
            os.fsync(new.fileno())
        check(_sha(target) == expected, "写入后复核失败，未标为可用备份。", "backup_changed", 409)


def _copy_closed(home):
    counts, locks, files = _inventory(home)
    total = sum(_owned(home / name) for name in files)
    check(shutil.disk_usage(home).free >= total, "剩余空间不足，无法备份此工作区。", "backup_space", 409)
    folder = directory(home / "backups")
    final = plain(folder / _name())
    check(not final.exists(), "备份名称冲突，未覆盖。请重试。", "backup_conflict", 409)
    stage = folder / (".partial-" + uid())
    stage.mkdir()
    dest = directory(stage / "atelier-v2")
    _copy_files(home, dest, files)
    check(_inventory(dest) == (counts, locks, files), "未通过备份读回检查。", "backup_changed", 409)
    _clean(home)
    metadata = {
        "format": "atelier-workspace-4",
        "product": VERSION,
        "created": utc(),
        "summary": counts,
        "releaseLocks": locks,
        "files": files,
    }
    raw = encode(metadata).encode("utf-8")
    atomic(stage / "manifest.json", raw)
    check((stage / "manifest.json").read_bytes() == raw, "清单复核失败。", "backup_changed", 409)
    # Same-volume Windows rename can never overwrite an existing directory.
    os.rename(stage, final)
    return dict(ok=True, path=str(final), files=len(files), bytes=total, manifestSha256=sha(raw), **counts)


def backup(home: Path):
    try:
        check(
            os.name == "nt"
            and home.is_absolute()
            and not home.drive.startswith("\\")
            and ".." not in home.parts
            and len(home.parts) >= 3,
            "仅支持本机工作区。",
            "unsafe_path",
        )
        for path in (*reversed(home.parents), home):
            plain(path)
        check(
            home.is_dir()
            and plain(home / "workspace.json").is_file()
            and plain(home / "atelier.sqlite").is_file(),
            "未找到完整工作区。首次使用请先启动画室并正常停止。",
            "backup_missing",
            409,
        )
        from .common import EDITION_MARK, OTHER_SPACES, legacy_home, nested_space
        check(not legacy_home(home.resolve()) and not nested_space(home)
              and not any((home / k).exists() for k in OTHER_SPACES),
              "旧版或嵌套工作区受保护，请使用配套版本备份。", "legacy_home", 409)
        marker = plain(home / "edition.p07")
        check(marker.is_file() and marker.read_bytes() == EDITION_MARK,
              "工作区版本标记与当前程序不符，拒绝备份。", "legacy_home", 409)
        lock = plain(home / "instance.lock")
        if lock.exists():
            _owned(lock)
        with Exclusive(home):
            return _copy_closed(home)
    except Fault as issue:
        if issue.code == "busy":
            fail("工作区正在使用。" + STOP, "backup_busy", 409)
        raise
    except (sqlite3.Error, KeyError, TypeError, ValueError, IndexError):
        fail("备份未完成，数据库或登记信息异常。请保留原工作区并检查备份。", "database", 409)
    except OSError:
        fail("备份未完成，请检查本机目录权限与可用空间。不要使用 .partial- 开头的目录。", "backup_io", 503)
