"""Same-user restore from a closed snapshot. Never upgrade an author's live database."""
from __future__ import annotations

import argparse
from contextlib import closing
from functools import lru_cache
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys

if __name__ == "__main__":
    # The documented command uses the bundled isolated interpreter (-I -B -X utf8).
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "atelier2"

from .common import HEX, Fault, atomic, check, encode, fail, mark_edition, parse, plain, sha, uid
from .external_schema import TABLES_V2, TABLES_V3

VERSION = 3
FORMATS = {"atelier-workspace-1": 1, "atelier-workspace-2": 2, "atelier-workspace-3": 3}


def _structure(db):
    rows = db.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema "
                      "WHERE sql IS NOT NULL AND substr(name,1,7)<>'sqlite_' ORDER BY type,name")
    return tuple((kind, name, table, " ".join(sql.split())) for kind, name, table, sql in rows)


@lru_cache(maxsize=4)
def _expected(version):
    from .journal import SCHEMA

    # Use SQLite's own canonical spelling of the CREATE statements, including
    # UNIQUE and FK constraints. No statements from an incoming backup are run.
    with closing(sqlite3.connect(":memory:")) as reference:
        reference.executescript(SCHEMA)
        if version >= 2:
            for ddl in TABLES_V2:
                reference.execute(ddl)
        if version >= 3:
            for ddl in TABLES_V3:
                reference.execute(ddl)
        return _structure(reference)


def check_schema(db, version):
    check(version in (1, 2, VERSION) and db.execute("PRAGMA user_version").fetchone()[0] == version
          and _structure(db) == _expected(version),
          "数据库结构与配套程序不一致。请保留原件并核对备份版本。", "schema", 409)


def upgrade(db):
    """Caller owns BEGIN IMMEDIATE / COMMIT. No old record or signature is rewritten."""
    check(db.in_transaction, "数据库升级需要独立写入事务。", "migration_transaction", 409)
    version = db.execute("PRAGMA user_version").fetchone()[0]
    check_schema(db, version)
    if version == VERSION:
        return
    if version < 2:
        for ddl in TABLES_V2:
            db.execute(ddl)
    if version < 3:
        for ddl in TABLES_V3:
            db.execute(ddl)
    db.execute(f"PRAGMA user_version={VERSION}")
    check_schema(db, VERSION)


def _local(path):
    check(os.name == "nt" and path.is_absolute() and len(path.parts) >= 3
          and not path.drive.startswith("\\") and ".." not in path.parts and not os.path.isreserved(path),
          "仅支持本机绝对路径。", "unsafe_path", 409)
    for p in (*reversed(path.parents), path):
        plain(p)
        check(not p.name.casefold().startswith(".partial-"), "不可从未完成的目录恢复。", "unsafe_path", 409)
    return path


def _paths(snapshot, target):
    check(_local(snapshot).is_dir() and _local(target).parent.is_dir(),
          "请选择完整备份和已存在的目标父目录。", "restore_path", 409)
    check(not target.exists(), "目标必须是尚未使用的新文件夹。原有目录不能合并或覆盖。", "restore_exists", 409)
    from .common import legacy_home
    check(not legacy_home(target.resolve()), "请在旧版工作区之外选择新目录。", "restore_path", 409)
    # A restored copy must never become part of its own backup or an active workspace.
    for p in target.parents:
        check(not p.samefile(snapshot) and not (p / "atelier.sqlite").exists()
              and not ((p / "manifest.json").is_file() and (p / "atelier-v2").is_dir())
              and p.name.casefold() != "provider-vault",
              "请选在备份和工作区之外的新位置。", "restore_path", 409)


def _manifest(snapshot, fingerprint):
    from .backup import _inventory, _owned

    file = snapshot / "manifest.json"
    check(0 < _owned(file) <= 64 * 1024 * 1024, "备份清单大小异常。", "restore_manifest", 409)
    raw = file.read_bytes()
    actual = sha(raw)
    check(fingerprint is None or (HEX.fullmatch(fingerprint.lower()) and actual == fingerprint.lower()),
          "清单与预演时的摘要不同，请先核对原备份。", "restore_changed", 409)
    data = parse(raw)
    check(type(data) is dict and data.get("format") in FORMATS, "清单版本无效。", "restore_manifest", 409)
    version = FORMATS[data["format"]]
    source = plain(snapshot / "atelier-v2")
    check(source.is_dir(), "备份中缺少 atelier-v2 目录。", "backup_missing", 409)
    counts, locks, files = _inventory(source, schema=version)
    check(encode(data.get("files")) == encode(files) and encode(data.get("summary")) == encode(counts)
          and encode(data.get("releaseLocks")) == encode(locks),
          "清单与原件、身份或发布记录不符。请使用完整备份。", "restore_manifest", 409)
    return version, actual, (counts, locks, files)


def _finalize_restored(stage: Path, source_version: int) -> str:
    """Upgrade schema if needed and assign a fresh public workspace_id for independent restore."""
    db_file = stage / "atelier.sqlite"
    new_wid = uid()
    with closing(sqlite3.connect(db_file.as_uri() + "?mode=rw", uri=True, isolation_level=None)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        try:
            if source_version < VERSION:
                upgrade(db)
            space = db.execute("SELECT value FROM meta WHERE k='space'").fetchone()[0]
            old_wid_row = db.execute("SELECT value FROM meta WHERE k='workspace_id'").fetchone()
            while old_wid_row and old_wid_row[0] == new_wid:
                new_wid = uid()
            db.execute("INSERT OR REPLACE INTO meta(k,value) VALUES('workspace_id',?)", (new_wid,))
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    for suffix in ("-wal", "-shm", "-journal"):
        (stage / ("atelier.sqlite" + suffix)).unlink(missing_ok=True)
    ws_data = {"application": "atelier-v2", "space": space, "workspace_id": new_wid}
    atomic(stage / "workspace.json", encode(ws_data).encode("utf-8"), replace=True)
    return new_wid


def _restore(snapshot, target, apply, fingerprint):
    from .backup import _copy_files, _inventory, _owned, _sha

    _paths(snapshot, target)
    source = snapshot / "atelier-v2"
    version, actual, inventory = _manifest(snapshot, fingerprint)
    counts, locks, files = inventory
    total = sum(_owned(source / name) for name in files)
    required = total + (_owned(source / "atelier.sqlite") + 2**20)
    check(shutil.disk_usage(target.parent).free >= required, "还原目标磁盘空间不足。", "backup_space", 409)
    result = dict(ok=True, sourceSchema=version, schema=VERSION, applied=apply, manifestSha256=actual,
                  files=len(files), bytes=total, **counts, providerCredentialsCopied=False,
                  destination=str(target))
    if not apply:
        return result
    stage = target.parent / (".partial-restore-" + uid())
    stage.mkdir()
    _copy_files(source, stage, files)
    check(_inventory(stage, schema=version) == inventory,
          "写入的副本与备份不一致，已停止。", "restore_changed", 409)
    new_wid = _finalize_restored(stage, version)
    after, checked, _ = _inventory(stage, schema=VERSION)
    check(checked == locks and all(after[k] == v for k, v in counts.items() if k in after),
          "恢复后复核与备份不一致，已停止。", "restore_changed", 409)
    check(_sha(snapshot / "manifest.json") == actual and not plain(stage / "provider-vault").exists(),
          "清单或恢复副本发生改变，已停止。", "restore_changed", 409)
    _paths(snapshot, target)
    mark_edition(stage)
    os.rename(stage, target)
    result["restoredWorkspaceId"] = new_wid
    return result


def restore(snapshot: Path, target: Path, *, apply=False, fingerprint=None):
    try:
        return _restore(snapshot, target, apply, fingerprint)
    except Fault:
        raise
    except (sqlite3.Error, KeyError, ValueError, IndexError, TypeError, RecursionError, OverflowError):
        fail("无法校验或升级备份。请保留原件，检查备份和软件版本。", "restore_database", 409)
    except OSError:
        fail("恢复未完成，请检查空间与文件权限。不要使用 .partial- 开头的目录。", "restore_io", 503)


def main():
    parser = argparse.ArgumentParser(description="校验并恢复完整画室备份到新目录。默认仅预演。", allow_abbrev=False)
    parser.add_argument("--backup", type=Path, required=True, help="含 manifest.json 的备份目录")
    parser.add_argument("--to", type=Path, required=True, help="新的作者空间路径，父目录必须已存在")
    parser.add_argument("--sha256", help="校对清单的 SHA-256")
    parser.add_argument("--apply", action="store_true", help="在全部校验通过后建立新副本")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        result = restore(args.backup, args.to, apply=args.apply, fingerprint=args.sha256)
    except Fault as error:
        print(json.dumps(dict(error.body, ok=False), ensure_ascii=True, allow_nan=False) if args.json else str(error))
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":")))
    else:
        print("已恢复到新目录" if args.apply else "预演通过，尚未写入")
        print(result["destination"])
        print("清单 SHA-256", result["manifestSha256"])
        print(f"数据库 v{result['sourceSchema']} → v{VERSION}，发布 {result['active']}，"
              f"{result['drafts']} 份草稿，{result['runs']} 笔运行。")
        if args.apply:
            print("新公开工作区 ID", result.get("restoredWorkspaceId", ""))
        print("如需外发，请先核对旧记录，再重新配置供应商密钥和外发权限。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
