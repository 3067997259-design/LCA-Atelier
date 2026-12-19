"""Rebuild the private interpreter from two hash-pinned archives. Never called by Start."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import urllib.request
import zipfile


def obtain(entry, cache):
    url = entry["url"]
    name = url.rsplit("/", 1)[-1]
    if cache:
        data = (cache / name).read_bytes()
    else:
        if not url.startswith(("https://www.python.org/ftp/", "https://files.pythonhosted.org/packages/")):
            raise ValueError("不允许的依赖地址")
        with urllib.request.urlopen(url, timeout=80) as resp:
            if resp.geturl() != url:
                raise ValueError("依赖地址发生跳转")
            data = resp.read(entry["bytes"] + 1)
    if len(data) != entry["bytes"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError("来源校验失败 " + name)
    return data


def unpack(entry, data, temp, paths):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if sum(a.file_size for a in archive.infolist()) != entry["unpacked"]:
            raise ValueError("解包大小异常")
        for item in archive.infolist():
            path = Path(item.filename)
            if (path.anchor or ".." in path.parts or ":" in item.filename or
                    path.suffix == ".pth" or (item.external_attr >> 28) == 10):
                raise ValueError("包内路径异常")
            if item.is_dir():
                continue
            target = temp / path
            if target in paths or not target.resolve().is_relative_to(temp):
                raise ValueError("依赖包内容冲突")
            paths.add(target)
            target.parent.mkdir(exist_ok=True, parents=True)
            with target.open("xb") as f:
                f.write(archive.read(item))
    print(entry["name"], "OK", flush=True)


def main():
    parser = argparse.ArgumentParser(description="仅在恢复私有运行环境时手动使用")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--cache", type=Path, help="已有压缩包所在目录")
    source.add_argument("--download", action="store_true", help="从公开源取得锁定版本")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("本版本面向 Windows x64")
    here = Path(__file__).resolve().parent
    config = json.loads((here / "python.lock.json").read_text(encoding="utf-8"))
    base = here.parents[1]
    for name in (".local", "atelier-v2", "runtime"):
        base = base / name
        if base.is_symlink() or (hasattr(base, "is_junction") and base.is_junction()):
            parser.error("运行目录不能是重解析点")
        base.mkdir(exist_ok=True)
    dest = base / "python"
    if dest.exists() or dest.is_symlink():
        parser.error("目标已存在，不覆盖。请先停机并将原 python 目录单独备份。")
    bundles = [(entry, obtain(entry, args.cache)) for entry in config]
    temp = base / ("python.restore-" + secrets.token_hex(5))
    temp.mkdir()
    paths = set()
    for entry, data in bundles:
        unpack(entry, data, temp, paths)
    temp.rename(dest)
    print(dest)


if __name__ == "__main__":
    main()
