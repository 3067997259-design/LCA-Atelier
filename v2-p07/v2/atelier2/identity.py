"""Windows user-bound credentials and launch-only browser grants."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import hashlib
import hmac
import msvcrt
import os
from pathlib import Path
import re
import secrets
import threading
import time

from .common import atomic, check, digest, directory, fail, plain, uid


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def _protect(raw: bytes, *, decrypt=False) -> bytes:
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    source = ctypes.create_string_buffer(raw)
    ib = _Blob(len(raw), ctypes.addressof(source))
    ob = _Blob()
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    fn.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if not fn(ctypes.byref(ib), None, None, None, None, 1, ctypes.byref(ob)):
        fail("本机凭据不可用。请使用创建画室时的 Windows 用户，并检查备份。", "identity_error", 503)
    try:
        return ctypes.string_at(ob.data, ob.size)
    finally:
        ctypes.memset(ob.data, 0, ob.size)
        kernel.LocalFree(ob.data)


def _token_file(home, principal):
    return plain(plain(home / "credentials") / (principal + ".dpapi"))


def _load(home, principal):
    path = _token_file(home, principal)
    check(path.is_file() and 0 < path.stat().st_size < 16384,
          "本机凭据缺失，请停机检查 credentials 备份。", "identity_missing", 503)
    raw = _protect(path.read_bytes(), decrypt=True)
    check(re.fullmatch(rb"[A-Za-z0-9_-]{43}", raw), "本机凭据格式不正确", "identity_error", 503)
    return raw.decode("ascii")


def owner_token(home):
    return _load(home, "owner")


def archive_token(home):
    """An independent DPAPI secret for reading signed records. Never a bearer credential."""
    return _load(home, "archive")


def issue_callers(home):
    """Issue *new* local capabilities in a private, not-yet-live restore target."""
    callers = {}
    for kind in ("owner", "render"):
        path = _token_file(home, kind)
        check(not path.exists(), "恢复目录已有调用凭据。", "identity", 409)
        atomic(path, _protect(secrets.token_urlsafe(32).encode("ascii")))
        callers[kind] = _load(home,kind)
    check(len(set(callers.values()) | {archive_token(home)}) == 3, "本机凭据冲突。", "identity", 409)
    return digest(callers)


def proof(token: str, nonce: str, *, owner=False):
    prefix = "atelier-owner:" if owner else "atelier-v2:"
    return hmac.new(token.encode("ascii"), (prefix + nonce).encode("ascii"), hashlib.sha256).hexdigest()


class Exclusive:
    """Hold one non-inheritable Windows byte lock for this exact author space."""
    def __init__(self, home: Path):
        self.home = home

    def __enter__(self):
        folder = self.home
        if not folder.exists():
            directory(folder)
        plain(folder)
        self.file = plain(folder / "instance.lock").open("a+b")
        try:
            self.file.seek(0)
            msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            self.file.close()
            fail("该工作区已有启动或停止操作，请稍候重试。", "busy", 409)
        return self

    def __exit__(self, *exc):
        self.file.close()


def retire_page(path: Path, deadline=0):
    # A ticket has already expired, been consumed or been invalidated by
    # shutdown. A browser may still hold a reader. Its file is inert and will
    # be swept at the next clean start/stop if still busy after our time limit.
    while True:
        try:
            plain(path).unlink(missing_ok=True)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                return
            time.sleep(.035)


class Identity:
    def __init__(self, home: Path):
        self.home = home
        directory(home / "credentials")
        self.lock = threading.Lock()
        self.instance = uid()
        self._grants = {}
        self._sessions = {}
        self._tokens = {}
        for kind in ("owner", "render", "archive"):
            path = _token_file(home, kind)
            if not path.exists() and not (home / "atelier.sqlite").exists():
                atomic(path, _protect(secrets.token_urlsafe(32).encode("ascii")))
            if kind != "archive":
                self._tokens[kind] = _load(home, kind)
        check(len(set(self._tokens.values()) | {archive_token(home)}) == 3, "本机凭据冲突", "identity_error", 503)
        self.stamp = digest(self._tokens)

    def info(self, nonce=None):
        info = {"service": "atelier-v2", "instance": self.instance, "pid": os.getpid(), "ready": True}
        if nonce is not None:
            check(re.fullmatch("[a-f0-9]{48}", nonce), "无效的验证请求")
            info.update(proof=proof(self._tokens["render"], nonce),
                        owner_proof=proof(self._tokens["owner"], nonce, owner=True))
        return info

    def actor(self, auth):
        if not auth or len(auth) > 128 or not auth.isascii():
            return None
        for kind, token in self._tokens.items():
            if secrets.compare_digest(auth, "Bearer " + token):
                return kind
        if auth.startswith("Session "):
            value = digest(auth[8:])
            with self.lock:
                self._expire()
                if value in self._sessions:
                    return "browser"
        return None

    def _expire(self):
        now = time.monotonic()
        for k in [k for k, until in self._sessions.items() if until < now]:
            del self._sessions[k]
        for k in [k for k, (until, _) in self._grants.items() if until < now]:
            retire_page(self._grants.pop(k)[1])

    def launch(self, origin):
        """Do not put a bearer in query/hash, argv, web bundles, navigation logs or cookies."""
        with self.lock:
            self._expire()
            check(len(self._grants) < 32, "待打开的窗口过多，请稍后重试", "busy", 429)
            ticket = secrets.token_urlsafe(32)
            path = directory(self.home / "launch") / ("entry-" + uid() + ".html")
            html = f"""<!doctype html><html lang="zh-Hans"><meta charset="utf-8">
<meta name="referrer" content="no-referrer"><meta name="robots" content="noindex">
<title>打开画室</title><body style="background:#16171b;color:#eee;font:16px Microsoft YaHei;text-align:center;margin:18vh">
<form method="post" action="{origin}/open"><input type="hidden" name="ticket" value="{ticket}">
<p>正在打开本机画室…</p><button type="submit" style="font:inherit;padding:.6em 1.3em">继续进入</button></form>
<script>document.forms[0].submit()</script></body></html>"""
            atomic(path, html.encode("utf-8"))
            self._grants[digest(ticket)] = (time.monotonic() + 120, path)
            return path.name

    def consume(self, ticket):
        with self.lock:
            self._expire()
            grant = self._grants.pop(digest(ticket), None)
            check(grant is not None, "启动页已用过或超过两分钟，请再次双击 Start-Atelier.cmd。",
                  "expired", 401)
            retire_page(grant[1])
            session = secrets.token_urlsafe(32)
            self._sessions[digest(session)] = time.monotonic() + 24 * 3600
            return session

    def clear_pages(self):
        folder = directory(self.home / "launch")
        deadline = time.monotonic() + 2.5
        for f in folder.glob("entry-*.html"):
            if re.fullmatch(r"entry-[0-9a-f]{32}\.html", f.name):
                retire_page(f, deadline)
