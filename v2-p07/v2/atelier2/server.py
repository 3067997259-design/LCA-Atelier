"""Loopback-only HTTP adapter. No directory server, proxies, remote tools or arbitrary file reads."""
from __future__ import annotations

import contextlib
import http.server
import os
import re
import socket
import sys
import threading
import time

from . import media, scene_contract
from .common import (LEGACY_PORTS, PRODUCT, Fault, atomic, check, encode, fail, fields, parse,
                     plain, utc)
from .identity import Exclusive, Identity
from .studio import Studio

STATIC = {
    "/contract.js": "text/javascript; charset=utf-8",
    "/models.js": "text/javascript; charset=utf-8",
    "/models.css": "text/css; charset=utf-8",
    "/app.css": "text/css; charset=utf-8",
    "/app.js": "text/javascript; charset=utf-8",
    "/canvas.js": "text/javascript; charset=utf-8",
    "/wires.js": "text/javascript; charset=utf-8",
    "/icons.js": "text/javascript; charset=utf-8",
    "/views.js": "text/javascript; charset=utf-8",
    "/semantic.js": "text/javascript; charset=utf-8",
    "/scene.js": "text/javascript; charset=utf-8",
    "/scene_fields.js": "text/javascript; charset=utf-8",
    "/scene_view.js": "text/javascript; charset=utf-8",
    "/scene.css": "text/css; charset=utf-8",
    "/proof_view.js": "text/javascript; charset=utf-8",
    "/proof.css": "text/css; charset=utf-8",
    "/patch.js": "text/javascript; charset=utf-8",
    "/comparison.js": "text/javascript; charset=utf-8",
    "/mark.svg": "image/svg+xml",
}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' blob: data:; font-src 'self'; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'")

# Public callers keep a stable status and machine code. Author exceptions can
# also contain the label of a private reference, node ids and local filenames.
PUBLIC_ERRORS = {
    "key_conflict": "同键异文。",
    "invalid_key": "请提供合法的 Idempotency-Key。",
    "not_found": "没有该公共记录或入口。",
    "order_not_found": "未找到原单。",
    "not_ready": "该单尚无可交付成品。",
    "no_release": "当前尚无已发布的入口。",
    "target_changed": "入口已改变。",
    "schema_unavailable": "当前发布版本不支持该请求格式。",
    "asset_unavailable": "本单必需的场景资产未登记、已停用或不在发布允许范围内。",
    "material_denied": "本单所需参考图缺少有效外发许可。",
    "unsupported_schema": "不支持的请求格式版本。",
    "bad_scene": "场景请求结构、字段或视角不变量无效。",
    "bad_text": "请核对文字、长度和行数。",
    "extra_field": "请求包含未开放字段。",
    "bad_json": "只接受无 BOM、无重复键的有效 UTF-8 JSON。",
    "bad_length": "请求长度无效或超过上限。",
    "bad_content": "请求内容类型无效。",
    "concurrency": "当前并发已满，本次未接单。",
    "budget": "画室授权额度不足。",
    "unauthorized": "请核对本机调用身份。",
    "forbidden": "该身份没有访问权限。",
    "file_missing": "原件缺失，请查阅记录与备份。",
    "file_mismatch": "原件摘要不符，请查阅备份。",
    "intake": "受理状态待确认。",
    "not_adopted": "候选图未由用户确认采纳，拒绝固化为定妆参考卡。",
    "candidate_mismatch": "候选图摘要或运行号与交付原件不一致。",
    "scene_scope": "世界、分支或出场角色与原交付运行不匹配。",
}


class Server(http.server.ThreadingHTTPServer):
    allow_reuse_address = False
    request_queue_size = 128
    daemon_threads = False
    block_on_close = True
    next_check = 0

    def service_actions(self):
        # While we still own the workspace lock, repair a lost discovery file.
        # Never overwrite a replacement or a link. Ownership is still proved to
        # each client on the connection before any credentials are sent.
        now = time.monotonic()
        if now < self.next_check or self.app.stopping.is_set():
            return
        self.next_check = now + 1
        with contextlib.suppress(OSError, Fault):
            if not plain(self.descriptor_file).exists():
                atomic(self.descriptor_file, self.discovery)

    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        socket.socket.bind(self.socket, self.server_address)
        self.server_address = self.socket.getsockname()
        self.server_name, self.server_port = self.server_address
        self.origin = "http://127.0.0.1:" + str(self.server_port)
        self.host = "127.0.0.1:" + str(self.server_port)

    def handle_error(self, request, client_address):
        # Do not log request bodies, credentials, user paths or raw headers.
        pass


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "AtelierLocal"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def log_message(self, *args):
        pass

    def send_error(self, code, message=None, explain=None):
        self.reply(422 if code == 501 else code, {"code": "http", "error": "不支持此 HTTP 请求。"})

    def reply(self, status, obj, mime=None, *, keep=False):
        if mime is None:
            obj = encode(obj).encode("utf-8")
            mime = "application/json; charset=utf-8"
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(obj)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Cache-Control", "no-store, private")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        if not keep or self.close_connection:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        if getattr(self, "command", "") != "HEAD":
            self.wfile.write(obj)

    def _header(self, name, default=None):
        items = self.headers.get_all(name, [])
        check(len(items) <= 1, "不接受重复请求头", "bad_header")
        return items[0] if items else default

    def _body(self, *, form=False, upload=False, scene=False):
        content = self._header("Content-Type", "").partition(";")[0].strip().lower()
        check(content == ("application/x-www-form-urlencoded" if form else "application/json"),
              "请求需要正确的内容类型", "bad_content")
        length = self._header("Content-Length", "")
        # Local scene documents have their own 512 KiB canonical limit. Allow
        # the author-only wrapper, including escaping when importing a file.
        limit = 256 if form else 34*1024*1024 if upload else 2*1024*1024 if scene else 524288
        check(re.fullmatch("[0-9]{1,8}", length) and 0 < int(length) <= limit,
              "请求长度无效或超过限制", "bad_length")
        raw = self.rfile.read(int(length))
        check(len(raw) == int(length), "请求不完整", "bad_length")
        if form:
            check(re.fullmatch(rb"ticket=[A-Za-z0-9_-]{43}", raw), "启动页无效，请重新双击启动。", "expired", 401)
            return raw[7:].decode("ascii")
        check(not raw.startswith(b"\xef\xbb\xbf"), "不接受 UTF-8 BOM", "bad_json")
        body = parse(raw)
        check(type(body) is dict, "请求正文必须为 JSON 对象", "bad_json")
        return body

    def _index(self, grant=""):
        html = (PRODUCT / "web" / "index.html").read_text(encoding="utf-8")
        check(html.count("{{SESSION}}") == 1, "工作台入口文件异常", "missing_app", 503)
        return self.reply(200, html.replace("{{SESSION}}", grant).encode("utf-8"), "text/html; charset=utf-8")

    def dispatch(self):
        s = self.server
        check(self._header("Host") == s.host, "仅允许访问画室自身的回环地址", "origin", 403)
        check(self._header("Transfer-Encoding") is None and self._header("Content-Encoding") is None,
              "不接收压缩或分块请求", "bad_content")
        post = self.command == "POST"
        if not post:
            check(self._header("Content-Length", "0") == "0", "GET 不接收正文")
        path, _, query = self.path.partition("?")
        origin = self._header("Origin")
        if path == "/open" and post:
            check(origin in ("null", None), "请从本机启动器打开画室", "origin", 403)
            try:
                return self._index(s.auth.consume(self._body(form=True)))
            except Fault as error:
                if error.code == "expired":
                    return self.reply(401, ("<!doctype html><meta charset=utf-8><title>重开画室</title>"
                                             "<h2>请再次双击 Start-Atelier.cmd 打开画室。</h2>"
                                             "<p>为保护工作区，每张启动页只能使用一次，且只保留两分钟。</p>").encode(),
                                      "text/html; charset=utf-8")
                raise
        check(origin in (None, s.origin) and self._header("Sec-Fetch-Site", "") in
              ("", "same-origin", "none"), "不允许跨站访问本机画室", "origin", 403)
        if path == "/health" and not post:
            check(not query or re.fullmatch("challenge=[0-9a-f]{48}", query), "请检查服务验证参数")
            return self.reply(200, s.auth.info(query[10:] if query else None), keep=True)
        allow_query = (not post and path == "/api/semantic/overview")
        check(not query or allow_query, "此接口不接受查询参数")
        if not post and path == "/":
            return self._index()
        if not post and path in STATIC:
            resource = plain(PRODUCT / "web" / path[1:])
            check(resource.is_file(), "找不到前端文件", "not_found", 404)
            return self.reply(200, resource.read_bytes(), STATIC[path])

        actor = s.auth.actor(self._header("Authorization"))
        check(actor, "凭据无效或已过期，请从启动器重新打开。", "unauthorized", 401)
        if actor == "browser":
            check(self._header("X-Atelier") == "workbench" and (not post or origin == s.origin),
                  "浏览器未通过来源核验", "origin", 403)

        app = s.app
        if path.startswith("/v1/"):
            check(actor == "render", "请使用本机调用身份", "forbidden", 403)
            if not post and path == "/v1/capabilities":
                return self.reply(200, app.capabilities())
            if post and path == "/v1/renders":
                code, result = app.render(self._header("Idempotency-Key"), self._body())
                return self.reply(code, result)
            if post and path == "/v1/renders/lookup":
                return self.reply(200, app.lookup(self._header("Idempotency-Key"), self._body()))
            if post and (m := re.fullmatch(r"/v1/renders/([0-9a-f]{32})/adopt-debut", path)):
                return self.reply(200, app.adopt_debut(self._body(), run_id=m[1]))
            if not post and (m := re.fullmatch(r"/v1/renders/([0-9a-f]{32})(/image)?", path)):
                if m[2]:
                    return self.reply(200, app.image(m[1], public=True), "image/png")
                return self.reply(200, app.status(m[1], public=True))
            fail("没有该调用接口", "not_found", 404)

        check(actor in ("owner", "browser"), "调用身份没有管理权限", "forbidden", 403)
        if post:
            if path in ("/api/launch", "/api/stop"):
                check(actor == "owner", "仅启动器可操作本地进程", "forbidden", 403)
                fields(self._body(), [])
                if path == "/api/launch":
                    return self.reply(200, {"entry": s.auth.launch(s.origin)})
                app.providers.stop()
                threading.Thread(target=s.shutdown, name="Shutdown", daemon=True).start()
                return self.reply(200, {"stopping": True})
            result = app.author_post(path, self._body(upload=path == "/api/material/import",
                                                       scene=path.startswith("/api/scene/")))
            return self.reply(202 if path in ("/api/preview", "/api/fork") else 200, result)
        if m := re.fullmatch(r"/api/runs/([a-f0-9]{32})/(?:image|artifacts/([0-9a-f]{64}))", path):
            return self.reply(200, app.image(m[1], fingerprint=m[2]), "image/png")
        if m := re.fullmatch(r"/api/blind/([0-9a-f]{32})/image/([ABC])", path):
            return self.reply(200, app.experiments.blind_image(m[1], m[2]), "image/png")
        if m := re.fullmatch(r"/api/assets/([a-z0-9-]+)", path):
            return self.reply(200, media.material(m[1])[0], "image/png")
        if m := re.fullmatch(r"/api/materials/([a-zA-Z][a-zA-Z0-9_-]{0,47})/([1-9][0-9]{0,8})", path):
            return self.reply(200, app.providers.fetch_material(m[1], int(m[2])), "image/png")
        if m := re.fullmatch(r"/api/binding-crop/([a-zA-Z][a-zA-Z0-9_-]{0,47})/([1-9][0-9]{0,9})/([a-f0-9]{64})", path):
            return self.reply(200, app.providers.binding_crop(m[1], int(m[2]), m[3]), "image/png")
        if m := re.fullmatch(r"/api/originals/([a-f0-9]{32})", path):
            return self.reply(200, *app.providers.original(m[1]))
        return self.reply(200, app.author_get(path, query))

    def do_GET(self):
        try:
            self.dispatch()
        except Fault as error:
            if self.path.startswith("/v1/"):
                self.reply(error.status, {
                    "code": error.code,
                    "error": PUBLIC_ERRORS.get(error.code, "画室无法完成此请求，请联系作者核对原单。"),
                })
            else:
                self.reply(error.status, error.body)
        except (BrokenPipeError, ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception:
            self.reply(500, {"code": "internal", "error": "本地操作未完成，请诊断后核对记录。"})
    do_POST = do_GET


def retire_descriptor(path, discovery):
    """While still holding the workspace lock, retire only our own instance.

    A concurrent Windows reader can allow reads but briefly prevent unlink.
    Compare again after every such conflict. Never delete a replacement.
    """
    deadline = time.monotonic() + 2.5
    while True:
        try:
            if plain(path).read_bytes() == discovery:
                path.unlink()
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                return
            time.sleep(.035)
        except (OSError, Fault):
            return


def serve(home, preferred):
    check(preferred not in LEGACY_PORTS, "请勿使用旧画室端口。", "legacy_port", 409)
    with Exclusive(home):
        auth = Identity(home)
        auth.clear_pages()
        try:
            server = Server(("127.0.0.1", preferred), Handler)
        except OSError as exc:
            if exc.winerror not in (10013, 10048):
                raise
            server = Server(("127.0.0.1", 0), Handler)
        path = home / "instance.json"
        with server:
            check(server.server_port not in LEGACY_PORTS, "系统分配了旧画室保留端口，请重新启动。", "legacy_port", 409)
            server.auth = auth
            app = server.app = Studio(home, auth.stamp)
            if app.demo:
                def no_outgoing(event, args):
                    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
                        raise PermissionError("离线演示不允许主动联网。")
                sys.addaudithook(no_outgoing)
            try:
                public = {"instance": auth.instance, "pid": os.getpid(), "port": server.server_port,
                          "preferred": preferred, "started": utc()}
                server.descriptor_file = path
                server.discovery = encode(public).encode()
                atomic(path, server.discovery, replace=True)
                server.serve_forever(poll_interval=.15)
            finally:
                app.providers.stop()
                server.server_close()  # join active HTTP workers, then drain accepted jobs
                app.close()
                try:
                    auth.clear_pages()
                finally:
                    retire_descriptor(path, server.discovery)
