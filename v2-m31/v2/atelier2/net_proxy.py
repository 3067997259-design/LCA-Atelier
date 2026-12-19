"""Windows system proxy detection and proxy policy resolution."""
from __future__ import annotations

import ipaddress
import os
import re
from urllib.parse import urlsplit

_HOST = re.compile(r"^[A-Za-z0-9.-]{1,253}$")
MODES = ("direct", "manual", "auto")


def _clean_host(host: str) -> str | None:
    if not isinstance(host, str):
        return None
    h = host.strip().strip("[]").lower()
    if not h:
        return None
    if h == "localhost":
        return "127.0.0.1"
    try:
        ip = ipaddress.ip_address(h)
        return str(ip)
    except ValueError:
        return h if _HOST.fullmatch(h) else None


def parse_proxy(spec: str) -> dict | None:
    """Parse an HTTP proxy endpoint from env or Windows Internet Settings."""
    if not isinstance(spec, str):
        return None
    text = spec.strip()
    if not text:
        return None
    # Windows registry may store semicolon-separated per-scheme entries:
    # e.g. "http=127.0.0.1:7890;https=127.0.0.1:7890;socks=127.0.0.1:7891"
    if ";" in text or "=" in text:
        mapping = {}
        for part in text.split(";"):
            part = part.strip()
            if "=" in part:
                k, v = part.split("=", 1)
                mapping[k.strip().lower()] = v.strip()
        picked = mapping.get("https") or mapping.get("http") or ""
        if not picked:
            return None
        text = picked
    if "://" not in text:
        text = "http://" + text
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https"):
        return None
    host = _clean_host(parts.hostname or "")
    port = parts.port
    if not host or not isinstance(port, int) or not 1 <= port <= 65535:
        return None
    return {"host": host, "port": port, "label": f"{host}:{port}"}


def detect_system_proxy() -> dict:
    """Read proxy from environment variables or Windows Internet Settings."""
    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        raw = os.environ.get(key, "").strip()
        if raw:
            parsed = parse_proxy(raw)
            if parsed:
                return {"detected": True, "source": "env", **parsed}
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
            ) as reg:
                enabled, _ = winreg.QueryValueEx(reg, "ProxyEnable")
                if int(enabled) == 1:
                    server, _ = winreg.QueryValueEx(reg, "ProxyServer")
                    parsed = parse_proxy(str(server))
                    if parsed:
                        return {"detected": True, "source": "windows", **parsed}
        except OSError:
            pass
    return {"detected": False, "source": "none", "host": "", "port": 0, "label": "直连（未检测到系统代理）"}


def normalize_mode(mode: str | None, port: int = 0) -> str:
    if mode in MODES:
        return mode
    if isinstance(port, int) and port > 0:
        return "manual"
    return "direct"


def resolve_proxy(mode: str | None = "direct", port: int = 0, host: str = "127.0.0.1", *, ca=None) -> tuple[str, int] | None:
    """Resolve effective (host, port) HTTP CONNECT proxy or None for direct.

    Option A policy: new connections default to 'direct' (no silent system proxy inheritance).
    In isolated lab mode (ca is not None), only explicit local 127.0.0.1 manual proxy is permitted.
    """
    actual = normalize_mode(mode, port)
    if actual == "direct":
        return None
    if actual == "manual":
        cleaned = _clean_host(host or "127.0.0.1")
        if not cleaned or type(port) is not int or not 1 <= port <= 65535:
            return None
        if ca is not None and cleaned != "127.0.0.1":
            return None
        return (cleaned, port)
    if ca is not None:
        return None
    info = detect_system_proxy()
    if info["detected"]:
        return (info["host"], info["port"])
    return None
