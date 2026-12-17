"""Explicit, lock-only Windows recovery for the local NodeTool runtime.

This command never executes npm, setup programs or lifecycle scripts.
It has no role in starting the application or its ordinary requests.
"""

import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import shutil
import sys
import tarfile
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from atelier2 import bridge  # noqa: E402


class _DirectOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _get(url, limit, *, exact=True):
    # Use only the exact HTTPS destinations in the hash-pinned lock.
    if not url.startswith(("https://registry.npmjs.org/", "https://nodejs.org/dist/",
                           "https://raw.githubusercontent.com/nodejs/node/")):
        raise ValueError("未知的依赖来源")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _DirectOnly)
    for retry in range(3):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "Atelier-2-restore"})
            with opener.open(request, timeout=45) as reply:
                data = reply.read(limit + 1)
                if reply.status != 200 or not 0 < len(data) <= limit:
                    raise ValueError("上游响应大小或状态异常")
                if exact and len(data) != limit:
                    raise OSError(f"下载未完成，仅收到 {len(data)} / {limit} 字节")
                return data
        except OSError:
            if retry == 2:
                raise
            time.sleep(retry + 1)


def _write(path, data, digest):
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("文件 SHA-256 不符")
    with path.open("xb") as stream:
        stream.write(data)


def _fetch_package(spec):
    name = spec["name"]
    print(f"  {name} {spec['version']}  ·  {spec['license']}", flush=True)
    payload = _get(spec["source"], spec["tgz"])
    fingerprint = "sha512-" + base64.b64encode(hashlib.sha512(payload).digest()).decode()
    if fingerprint != spec["integrity"] or len(payload) != spec["tgz"]:
        raise ValueError(f"{name} 压缩包 SHA-512 不符")
    return payload


def _package(dest, spec, payload):
    name = spec["name"]
    with tarfile.open(mode="r:gz", fileobj=io.BytesIO(payload)) as archive:
        manifest = json.load(archive.extractfile("package/package.json"))
        if any(manifest[k] != spec[k] for k in ("name", "version", "license")):
            raise ValueError("软件包元数据不符")
        if {"preinstall", "install", "postinstall"}.intersection(manifest.get("scripts", {})):
            raise ValueError("锁定包中出现安装脚本")
        root = dest / "node_modules" / name
        root.mkdir(parents=True)
        for item in archive:
            if item.isdir():
                continue
            parts = item.name.split("/")
            if (not item.isfile() or parts[0] != "package" or len(parts) < 2
                    or {"", ".", "..", "node_modules"}.intersection(parts)
                    or ":" in item.name or "\\" in item.name):
                raise ValueError("压缩包内出现异常路径")
            target = root.joinpath(*parts[1:])
            if target.suffix.lower() not in {".js", ".cjs", ".mjs", ".json"} and not (
                target.name.lower().startswith(("license", "notice", "copyright", "readme"))
            ):
                continue
            if not target.resolve().is_relative_to(root):
                raise ValueError("文件不在预期目录内")
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as output:
                shutil.copyfileobj(archive.extractfile(item), output)


def recover():
    lock = bridge.read_lock()
    dest = bridge.RUNTIME
    for folder in [dest, *dest.parents[:3]]:
        if folder.is_symlink() or folder.is_junction():
            raise ValueError("执行环境不允许链接或目录联接")
    if dest.exists():
        # Do not merge, delete or overwrite a previous installation.
        return bridge.verify_runtime()
    if shutil.disk_usage(dest.anchor).free < lock["size_bytes"] * 2:
        raise ValueError("目标磁盘可用空间不足 2 倍安装体积")
    spec = lock["node"]
    local = Path(r"C:\Program Files\nodejs\node.exe")
    data = local.read_bytes() if local.is_file() and local.stat().st_size == spec["bytes"] else b""
    if hashlib.sha256(data).hexdigest() != spec["sha256"]:
        print("获取锁定的 Node.js 官方 win-x64 单文件。", flush=True)
        data = _get(spec["source"], spec["bytes"])
    license_text = _get(spec["license_source"], 1024 * 1024, exact=False)
    if (hashlib.sha256(data).hexdigest() != spec["sha256"]
            or hashlib.sha256(license_text).hexdigest() != spec["license_sha256"]):
        raise ValueError("Node.js 或许可文件摘要不符")
    print(f"就绪 Node.js {spec['version']}，正在验证运行依赖。", flush=True)
    # Complete downloads and verify the archive bytes before creating any files.
    archives = [(package, _fetch_package(package)) for package in lock["packages"]]
    dest.mkdir(parents=True)
    _write(dest / "node.exe", data, spec["sha256"])
    del data
    _write(dest / "LICENSE.node.txt", license_text, spec["license_sha256"])
    for package, archive in archives:
        _package(dest, package, archive)
    return bridge.verify_runtime()


def main():
    parser = argparse.ArgumentParser(description="检查 NodeTool 私有运行环境，默认全程离线。")
    parser.add_argument("--install", action="store_true", help="仅在环境不存在时从锁定的公开来源恢复。")
    args = parser.parse_args()
    try:
        digest = recover() if args.install else bridge.verify_runtime()
        print("NodeTool 本机执行环境校验通过。", digest)
        return 0
    except (OSError, ValueError, tarfile.TarError, bridge.BridgeError) as exc:
        reason = str(exc).rstrip("。")
        suffix = "" if "NODETOOL.md" in reason else "请按 v2/NODETOOL.md 排查。"
        print(f"未完成。{reason}。{suffix}已有文件不会被自动替换。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
