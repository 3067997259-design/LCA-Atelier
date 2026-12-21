"""Local approved swatches, immutable PNG storage and build locks."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
import sys
import threading

from PIL import Image

from . import bridge, drawing
from .catalog import PREFIX, TYPES, bindings
from .common import PRODUCT, RUNTIME, HEX, MAX_SIDE, atomic, check, digest, directory, fail, parse, plain, sha
from .graph import describe_graph, normalize

EXAMPLES = PRODUCT / "examples"
DECLARATION = "292700d5cc2beaebf02a8461f2d702bfd8b82ae292409a76da06fa25865f859f"
PYTHON_LOCK = "c9a33cc00182a8483c5f041890aef0992b8976afe59370acf3d2e2edfff58b70"
MAX_IMAGE = 24 * 1024 * 1024


def png_bytes(im):
    check(im.mode in ("RGB", "RGBA") and 0 < max(im.size) <= MAX_SIDE, "图像尺寸超出本机范围", "image_size")
    stream = BytesIO()
    im.save(stream, "PNG", compress_level=5)
    data = stream.getvalue()
    check(len(data) <= MAX_IMAGE, "原图过大，请减少处理步骤", "image_size")
    return data


def read_png(data):
    try:
        with Image.open(BytesIO(data), formats=["PNG"]) as im:
            check(im.format == "PNG" and im.mode in ("RGB", "RGBA") and max(im.size) <= MAX_SIDE and im.n_frames == 1,
                  "需要单张 RGB/RGBA PNG 原件", "bad_image", 409)
            im.load()
            return im.copy()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        fail("PNG 原件无法解码，请恢复原件。", "bad_image", 409)


def _read(path, expected, *, limit=MAX_IMAGE):
    try:
        plain(path)
        check(path.is_file() and 0 < path.stat().st_size <= limit,
              f"缺少或无法读取原件 {path.name[:18]}，请按备份恢复。", "file_missing", 409)
        data = path.read_bytes()
        check(sha(data) == expected, f"文件 {path.name[:18]} 与登记的摘要不符，已停用。", "file_mismatch", 409)
        return data
    except OSError:
        fail("原件读取失败，请检查当前工作区和备份。", "file_missing", 409)


def catalogue():
    plain(EXAMPLES)
    return parse(_read(EXAMPLES / "assets.json", DECLARATION))


def material(key):
    assets = catalogue()
    check(type(key) is str and key in assets, "该素材不在本地许可清单中", "unapproved", 403)
    entry = assets[key]
    data = _read(EXAMPLES / (key + ".png"), entry["sha256"])
    image = read_png(data)
    color = "#%02X%02X%02X" % image.getpixel((4, 4))
    check(image.size == (192, 120) and color == entry["swatch"], "色卡内容与登记不符", "asset_mismatch", 409)
    return data, dict(entry, swatch=color)


def dependencies(graph):
    ids = set()
    for n in graph["nodes"]:
        if n["type"] in (PREFIX + "References", PREFIX + "Agent"):
            mode = n["data"]["use"]
            if mode in ("both", "auto", "actor"):
                ids.add("qingxi-q2")
            if mode in ("both", "auto", "place"):
                ids.add("library-wide")
    return {k: material(k)[1] for k in sorted(ids)}


def file_sha(path):
    try:
        return sha(plain(path).read_bytes())
    except OSError:
        fail(f"缺少依赖 {path.name}，请检查运行环境。", "dependency", 409)


def verify_python():
    manifest = parse(_read(PRODUCT / "runtime" / "python.files.json", PYTHON_LOCK))
    base = plain(RUNTIME / "python")
    check(Path(sys.executable).resolve() in (base / "python.exe", base / "pythonw.exe"),
          "请使用画室自带的 Python 运行环境", "dependency", 409)
    actual = {}
    for p in base.rglob("*"):
        plain(p)
        if p.is_file():
            actual[p.relative_to(base).as_posix()] = file_sha(p)
    check(actual == manifest, "Python 或 Pillow 文件缺失或与锁定版本不符，请诊断并恢复依赖。", "dependency", 409)
    return digest(actual)


def code_lock():
    source = PRODUCT / "atelier2"
    files = [source / (name + ".py") for name in
             ("__init__", "common", "graph", "catalog", "bridge", "media", "drawing", "operations",
              "review", "engine", "studio", "journal", "identity", "provider_data", "providers",
              "outbound", "capabilities", "contracts", "structure", "gemini", "external_schema",
              "net_proxy", "transport", "wire_formats", "migration", "server",
              "scene_contract", "semantics", "experiments", "modules")]
    # Include scene compilers, approval rules and plug-in operations as well.
    files = sorted(set(files).union(source.glob("*.py"), (source / "illustrations").rglob("*.py")))
    return {p.relative_to(PRODUCT).as_posix(): file_sha(p) for p in files}


def implementation():
    """Rehash actual files. Run_graph also verifies its own process before launch."""
    try:
        compiled = bridge.verify_runtime()
        # Windows services its installed fonts via hard links. These exact paths
        # are read-only dependencies, never accepted as workspace or media files.
        fonts = {p.name: sha(plain(p, system_font=True).read_bytes()) for p in drawing.font_paths()}
    except (bridge.BridgeError, OSError, RuntimeError):
        fail("绘制依赖缺失或已变化，请检查 NodeTool 私有运行时和微软雅黑字体。", "dependency", 409)
    return dict(python=verify_python(), node=compiled, fonts=fonts, source=code_lock(), catalogue=digest(TYPES))


def prepare(graph, *, startup=None, snapshot=None):
    g = normalize(graph, complete=True, providers=(snapshot or {}).get("providers"))
    info = describe_graph(g)
    lock = implementation()
    if startup:
        check(lock == startup, "绘制实现已更新，请重启后重新检查版本。", "runtime_changed", 409)
    assets = dependencies(g)
    checks = {"format": 2, "entry": info["entry"], "exit": info["exit"], "hash": info["hash"],
              "executionHash": info["executionHash"], "implementation": lock, "assets": assets}
    if snapshot:
        checks.update(snapshot)
    return {"graph": g, "lock": checks, "seal": digest(checks)}


def check_bundle(bundle, *, startup=None, readback=False):
    lock = bundle["lock"]
    check(lock.get("format") == 2, "此版本由旧程序发布，请在配套程序执行或从旧图重新校验发布。",
          "legacy_release", 409)
    snapshot = {
        k: lock[k]
        for k in ("providers", "frozen", "materials", "stage", "releaseScope", "modules", "limits", "sourceGraphHash", "scene")
        if k in lock
    }
    built = prepare(bundle["graph"], startup=startup, snapshot=snapshot)
    check(built == bundle, "运行图、依赖或素材与批准清单不符，未启动。", "changed", 409)
    if readback:
        graph = bundle["graph"]
        try:
            result = bridge.verify_graph(graph, bindings((n["type"] for n in graph["nodes"]), nodes=graph["nodes"]))
        except bridge.BridgeError as exc:
            fail(f"执行端拒绝载入图。{exc}", "readback", 409)
        check(result["status"] == "verified" and result["graph"] == graph and
              result["digest"] == bundle["lock"]["hash"], "载入后的图与发布快照不符", "readback", 409)
    return built


class Archive:
    def __init__(self, home: Path):
        self.folder = directory(home / "objects")
        self.raw = directory(home / "originals")
        self.lock = threading.Lock()

    def path(self, fingerprint):
        check(type(fingerprint) is str and HEX.fullmatch(fingerprint), "图片标识无效", "bad_image")
        return plain(plain(self.folder) / fingerprint[:2]) / (fingerprint + ".png")

    def put(self, image):
        data = png_bytes(image)
        key = sha(data)
        loc = self.path(key)
        with self.lock:
            directory(loc.parent)
            if not plain(loc).exists():
                atomic(loc, data)
            _read(loc, key)
        return {"kind": "image", "sha256": key, "width": image.width, "height": image.height, "bytes": len(data)}

    def data(self, record):
        key = record["sha256"]
        raw = _read(self.path(key), key)
        check(len(raw) == record["bytes"], "图片长度与登记不符", "file_mismatch", 409)
        if record.get("deliveryOrigin"):
            source = record["deliveryOrigin"]
            original = _read(self.path(source["sha256"]), source["sha256"])
            check(len(original) == source["bytes"], "交付前原件长度不符", "file_mismatch", 409)
        return raw

    def original(self, key, length):
        check(type(key) is str and HEX.fullmatch(key), "图片标识无效", "bad_image")
        loc = plain(plain(self.raw) / key[:2]) / (key + ".bin")
        raw = _read(loc, key)
        check(len(raw) == length, "原件长度与登记不符", "file_mismatch", 409)
        return raw

    def keep(self, raw):
        check(0 < len(raw) <= MAX_IMAGE, "原件过大", "image_size")
        key = sha(raw)
        loc = plain(plain(self.raw) / key[:2]) / (key + ".bin")
        with self.lock:
            directory(loc.parent)
            if not plain(loc).exists():
                atomic(loc, raw)
            self.original(key, len(raw))
        return key

    def get(self, record):
        im = read_png(self.data(record))
        check(list(im.size) == [record["width"], record["height"]], "原件尺寸不符", "file_mismatch", 409)
        return im

    def _conversion(self, record):
        """Deterministic RC1 conversion, always sampling the reviewed original."""
        from .common import PUBLIC_MAX_PNG, PUBLIC_MAX_SIDE
        if max(record["width"], record["height"]) <= PUBLIC_MAX_SIDE and record["bytes"] <= PUBLIC_MAX_PNG:
            return record, None
        im = self.get(record)
        w, h = im.size
        scale = min(1.0, PUBLIC_MAX_SIDE / max(w, h))
        while True:
            nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
            resized = im.resize((nw, nh), Image.Resampling.LANCZOS) if (nw, nh) != (w, h) else im
            stream = BytesIO()
            resized.save(stream, "PNG", compress_level=6)
            data = stream.getvalue()
            if max(nw, nh) <= PUBLIC_MAX_SIDE and len(data) <= PUBLIC_MAX_PNG:
                origin = {k: record[k] for k in ("width", "height", "sha256", "bytes")}
                return {**record, "sha256": sha(data), "width": nw, "height": nh, "bytes": len(data),
                        "publicScaled": True, "deliveryOrigin": origin, "conversion": "rc1-lanczos-png6/1"}, data
            scale *= 0.85
            check(scale >= 0.1, "无法将交付图压缩至公开尺寸限制内", "image_size", 409)

    def put_public_delivery(self, record):
        converted, data = self._conversion(record)
        if data is not None:
            loc = self.path(converted["sha256"])
            with self.lock:
                directory(loc.parent)
                if not plain(loc).exists():
                    atomic(loc, data)
                _read(loc, converted["sha256"])
        return converted

    def verify_delivery(self, source, candidate, *, public):
        """Independently derive the expected bytes. A scaled flag alone is not proof of origin."""
        expected = self._conversion(source)[0] if public else source
        check(candidate == expected, "交付图与通过末审的原件或允许的规格转换不符。", "review_mismatch", 409)
        self.get(candidate)
        return {"sha256": candidate["sha256"], "width": candidate["width"], "height": candidate["height"],
                "bytes": candidate["bytes"], "conversion": candidate.get("conversion", "identity")}
