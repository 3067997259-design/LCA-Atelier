"""HTTPS submission and dual-protocol model discovery with automatic system proxy."""
from __future__ import annotations

from contextlib import nullcontext
import http.client
import ipaddress
import math
from pathlib import Path
import queue
import re
import socket
import ssl
import threading
import time
from urllib.parse import urlencode, urlsplit

from . import capabilities, gemini, net_proxy
from .wire_formats import (
    MAX_DIRECTORY_BYTES, MAX_IMAGE_BODY, MAX_TEXT_BODY, ROUTES, TransportError,
    decode_body, decode_openai_models, encode_body, looks_like_key, prepare_fields, safe_id,
)

OPENAI = "openai-v1-inline/1"
GEMINI = gemini.PROTOCOL
_DNS_SLOTS = threading.BoundedSemaphore(8)
_MAX_TIMEOUT = 600
_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_PREFIX = re.compile(r"(?:/[A-Za-z0-9._~-]+)+")
_V6_GLOBAL = ipaddress.ip_network("2000::/3")
_REJECTED = {
    400: "请求参数被服务商拒绝 (400)",
    401: "API Key 无效或未授权 (401)",
    403: "无权访问该模型或地区受限 (403)",
    404: "找不到接口路径或模型 ID (404)",
    405: "接口不支持该请求方法 (405)",
    413: "请求体积超过服务商上限 (413)",
    415: "请求内容格式不被接受 (415)",
    422: "参数校验未通过 (422)",
    429: "触发速率限制或额度不足 (429)",
}


def _bad_target():
    raise TransportError("provider_target", "Base URL 需为有效的 HTTPS 地址（不含查询参数或接口后缀）。")


def _public(ip):
    if (not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_link_local
            or ip.is_loopback or ip.is_unspecified):
        return False
    if ip.version == 6:
        return ip in _V6_GLOBAL and not ip.ipv4_mapped and not ip.sixtofour and not ip.teredo
    return str(ip) != "168.63.129.16"


def _host(name):
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        labels = name.split(".")
        if (len(name) > 253 or len(labels) < 2 or not all(_HOST_LABEL.fullmatch(v) for v in labels)
                or re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)", labels[-1])
                or labels[-1] in ("localhost", "local", "localdomain", "internal", "onion", "lan")
                or name.endswith(".home.arpa")):
            _bad_target()
        return name
    if not _public(ip):
        _bad_target()
    return f"[{ip}]" if ip.version == 6 else str(ip)


def _check_protocol(protocol):
    if protocol not in (OPENAI, GEMINI):
        raise TransportError("provider_protocol", "不支持的服务商协议。")


def normalize_base(url, *, ca=None, protocol=OPENAI, local_endpoint=False):
    """Normalize HTTPS Base URL (or explicit `127.0.0.1:<port>` loopback when `local_endpoint=True`)."""
    _check_protocol(protocol)
    if (type(url) is not str or not 0 < len(url) <= 2048 or not url.isascii()
            or re.search(r"[\x00-\x20\x7f\\?#%@]", url) or looks_like_key(url)):
        _bad_target()
    try:
        parts = urlsplit(url.strip())
        host, port = parts.hostname, parts.port
    except ValueError:
        _bad_target()
    allowed_schemes = ("http", "https") if local_endpoint else ("https",)
    if parts.scheme not in allowed_schemes or not host or port == 0:
        _bad_target()
    authority = (f"[{host}]" if ":" in host else host) + (f":{port}" if port else "")
    if parts.netloc.lower() != authority:
        _bad_target()
    if local_endpoint:
        if host != "127.0.0.1" or port is None or not 1 <= port <= 65535:
            raise TransportError("provider_target", "本机推理服务仅允许显式 http(s)://127.0.0.1:端口号 地址。")
    elif ca is not None:
        if not isinstance(ca, Path) or host != "127.0.0.1" or port is None:
            _bad_target()
    else:
        name = _host(host)
        authority = name + (f":{port}" if port and port != 443 else "")
    path = parts.path.removesuffix("/") or ("/v1beta" if protocol == GEMINI else "/v1")
    if (not _PREFIX.fullmatch(path) or any(x in (".", "..") for x in path.split("/"))
            or path.lower().endswith(("/models", "/v1/v1beta", "/v1beta/v1"))
            or (protocol == GEMINI and path.lower().endswith("/v1beta/openai"))
            or path.lower().endswith(tuple("/" + suffix for k, suffix in ROUTES.items() if k != "catalog"))
            or path.lower().endswith("/v1/v1") or path.lower().endswith("/v1beta/v1beta")):
        _bad_target()
    return f"{parts.scheme}://" + authority + path


def check_proxy(proxy_mode="direct", proxy_port=0, proxy_host="127.0.0.1", ca=None):
    """Validate proxy mode & optional manual endpoint. Option A: default direct."""
    if proxy_mode not in net_proxy.MODES:
        raise TransportError("provider_proxy_policy", "代理模式仅支持 direct、manual 或 auto。")
    if proxy_mode == "manual":
        if type(proxy_port) is not int or not 1 <= proxy_port <= 65535:
            raise TransportError("provider_proxy_policy", "手动代理需要有效的端口号（1–65535）。")
        cleaned = net_proxy._clean_host(proxy_host or "127.0.0.1")
        if not cleaned:
            raise TransportError("provider_proxy_policy", "手动代理主机地址无效。")
        if ca is not None and cleaned != "127.0.0.1":
            raise TransportError("provider_proxy_policy", "隔离测试仅允许本机 127.0.0.1 模拟代理。")


def check_key(key, *, ca=None, local_endpoint=False):
    if local_endpoint and (key == "" or key is None):
        return
    if ca is not None:
        if not (isinstance(ca, Path) and type(key) is str and re.fullmatch(r"lab-[0-9a-f]{32}", key)):
            raise TransportError("provider_test_key", "隔离测试仅接受测试密钥。")
    elif (type(key) is not str or not 8 <= len(key) <= 4096 or key[:4].lower() == "lab-"
          or not re.fullmatch(r"[A-Za-z0-9._~+/=-]{8,4096}", key)):
        raise TransportError("provider_key", "API Key 格式无效（不能包含空格或换行）。")


def normalize_model(model, protocol=OPENAI):
    _check_protocol(protocol)
    if protocol == GEMINI:
        return gemini.normalize_model(model)
    if (type(model) is not str or not 0 < len(model) <= 256 or model != model.strip()
            or not model.isprintable() or looks_like_key(model)):
        raise TransportError("provider_model", "模型 ID 格式无效。")
    return model


def target(base, kind, model="", protocol=OPENAI):
    if protocol == GEMINI:
        return gemini.target(base, kind, model)
    if type(kind) is not str or kind not in ROUTES:
        raise TransportError("provider_kind", "不支持的操作类型。")
    return base + "/" + ROUTES[kind]


def prepare(base, kind, model, prompt, *, size="", quality="", system="", refs=(), ca=None,
            protocol=OPENAI, aspect_ratio="", image_size="", purposes=(),
            max_refs=8, inline_labels=(), mask=None, seed=None, temperature=None,
            send_b64_format=False, local_endpoint=False):
    base = normalize_base(base, ca=ca, protocol=protocol, local_endpoint=local_endpoint)
    if protocol == GEMINI:
        if size != "" or quality != "" or mask is not None or send_b64_format:
            raise TransportError("provider_parameters", "Gemini 原生协议使用画幅与分辨率，不使用尺寸/质量或 OpenAI 专用参数。")
        return gemini.prepare(
            base, kind, model, prompt, system, refs, aspect_ratio, image_size, purposes,
            max_refs=max_refs, inline_labels=inline_labels, seed=seed,
            temperature=temperature, local_endpoint=local_endpoint,
        )
    if aspect_ratio != "" or image_size != "":
        raise TransportError("provider_parameters", "OpenAI 协议使用尺寸与质量，不使用 Gemini 画幅/分辨率。")
    return prepare_fields(
        base, kind, model, prompt, size, quality, system, refs,
        max_refs=max_refs, mask=mask, seed=seed, temperature=temperature,
        send_b64_format=send_b64_format, local_endpoint=local_endpoint,
    )


def _recheck(obj, ca):
    if type(obj) is not dict:
        raise TransportError("provider_changed", "请求参数缺失。")
    expected = prepare(
        obj.get("base"), obj.get("kind"), obj.get("model"), obj.get("prompt"),
        size=obj.get("size"), quality=obj.get("quality"), system=obj.get("system"),
        refs=obj.get("refs"), ca=ca, protocol=obj.get("protocol", OPENAI),
        aspect_ratio=obj.get("aspect_ratio", ""), image_size=obj.get("image_size", ""),
        purposes=obj.get("purposes", ()),
        max_refs=obj.get("max_refs", 8),
        inline_labels=obj.get("inline_labels", ()),
        mask=obj.get("mask"),
        seed=obj.get("seed"),
        temperature=obj.get("temperature"),
        send_b64_format=bool(obj.get("send_b64_format", False)),
        local_endpoint=bool(obj.get("local_endpoint", False)),
    )
    if obj != expected:
        raise TransportError("provider_changed", "请求内容已变化，请重试。")
    return expected


def _remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError
    return left


def _resolve(host, port, deadline, lab):
    if lab:
        return [(socket.AF_INET, ("127.0.0.1", port))]
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        if not _public(ip):
            _bad_target()
        return [((socket.AF_INET if ip.version == 4 else socket.AF_INET6), (str(ip), port))]

    answer = queue.Queue(1)

    def resolve():
        try:
            answer.put(socket.getaddrinfo(host + ".", port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP))
        except (OSError, UnicodeError):
            answer.put([])
        finally:
            _DNS_SLOTS.release()

    if not _DNS_SLOTS.acquire(blocking=False):
        raise TransportError("provider_dns", "DNS 解析繁忙，请稍后重试。")
    try:
        threading.Thread(target=resolve, name="atelier-dns", daemon=True).start()
    except RuntimeError:
        _DNS_SLOTS.release()
        raise TransportError("provider_dns", "无法发起 DNS 解析。") from None
    try:
        rows = answer.get(timeout=min(10, _remaining(deadline)))
    except queue.Empty:
        raise TimeoutError from None
    if not rows or len(rows) > 64:
        raise TransportError("provider_dns", "无法解析服务商域名，请检查网络或系统代理。")
    candidates = []
    for family, _, _, _, addr in rows:
        ip = ipaddress.ip_address(addr[0])
        if (family not in (socket.AF_INET, socket.AF_INET6) or not _public(ip)
                or addr[1] != port or (family == socket.AF_INET6 and addr[3])):
            raise TransportError(
                "provider_dns_policy",
                "直连 DNS 解析到非公网地址，请确认系统代理已开启。",
                detail={"host": host, "resolved": str(ip)},
            )
        candidates.append((family, (str(ip), port)))
    first = candidates[0]
    return [first] + [c for c in candidates if c[0] != first[0]][:1]


def _tunnel(sock, proxy_addr, target_host, target_port, deadline):
    """Establish HTTP CONNECT tunnel to any approved HTTPS target."""
    authority = f"[{target_host}]:{target_port}" if ":" in target_host else f"{target_host}:{target_port}"
    try:
        sock.settimeout(_remaining(deadline))
        sock.connect(proxy_addr)
        sock.settimeout(_remaining(deadline))
        sock.sendall(f"CONNECT {authority} HTTP/1.1\r\nHost: {authority}\r\n\r\n".encode("ascii"))
        header = bytearray()
        while len(header) < 16384:
            sock.settimeout(_remaining(deadline))
            chunk = sock.recv(min(4096, 16384 - len(header)))
            if not chunk:
                break
            header.extend(chunk)
            if b"\r\n\r\n" in header:
                if (header.find(b"\r\n\r\n") == len(header) - 4 and
                        re.fullmatch(rb"HTTP/1\.[01] 200(?: [\x20-\x7e]*)?", header.split(b"\r\n", 1)[0])):
                    return
                break
    except TimeoutError:
        raise TransportError(
            "provider_proxy_timeout",
            f"代理连接超时（{proxy_addr[0]}:{proxy_addr[1]}）。",
            detail={"proxy": f"{proxy_addr[0]}:{proxy_addr[1]}", "target": authority},
        ) from None
    except OSError:
        pass
    raise TransportError(
        "provider_proxy",
        f"无法通过代理 {proxy_addr[0]}:{proxy_addr[1]} 建立连接，请检查代理软件是否运行。",
        detail={"proxy": f"{proxy_addr[0]}:{proxy_addr[1]}", "target": authority},
    )


def _dial(parts, ca, deadline, proxy_addr=None, *, local_endpoint=False):
    try:
        host = parts.hostname
        target_port = parts.port or (80 if parts.scheme == "http" else 443)
        limit = min(deadline, time.monotonic() + 15)
        if local_endpoint:
            if host != "127.0.0.1" or proxy_addr is not None or parts.port is None:
                _bad_target()
            if parts.scheme == "http":
                raw_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP)
                try:
                    raw_sock.settimeout(_remaining(limit))
                    raw_sock.connect(("127.0.0.1", target_port))
                    raw_sock.settimeout(_remaining(limit))
                    return raw_sock
                except BaseException:
                    raw_sock.close()
                    raise
            candidates = [(socket.AF_INET, ("127.0.0.1", target_port))]
        elif proxy_addr:
            if parts.scheme != "https":
                _bad_target()
            if ca is not None and (proxy_addr[0] != "127.0.0.1" or host != "127.0.0.1"):
                _bad_target()
        else:
            candidates = _resolve(host, target_port, deadline, ca is not None)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.set_alpn_protocols(["http/1.1"])
        if ca is None:
            context.load_default_certs()
        else:
            context.load_verify_locations(cafile=str(ca))
        if proxy_addr:
            family = socket.AF_INET6 if ":" in proxy_addr[0] else socket.AF_INET
            with socket.socket(family, socket.SOCK_STREAM, socket.IPPROTO_TCP) as sock:
                _tunnel(sock, proxy_addr, host, target_port, limit)
                sock.settimeout(_remaining(limit))
                return context.wrap_socket(sock, server_hostname=host)
        for index, (family, addr) in enumerate(candidates):
            alternate = index + 1 < len(candidates)
            with socket.socket(family, socket.SOCK_STREAM, socket.IPPROTO_TCP) as sock:
                remaining = _remaining(limit)
                sock.settimeout(min(remaining / 2, 4) if alternate else remaining)
                try:
                    sock.connect(addr)
                except OSError:
                    if alternate:
                        continue
                    raise
                sock.settimeout(_remaining(limit))
                return context.wrap_socket(sock, server_hostname=host)
    except TransportError:
        raise
    except ssl.SSLError as exc:
        raise TransportError("provider_tls", "TLS 证书校验失败。", detail={"reason": str(exc)[:160]}) from None
    except TimeoutError:
        raise TransportError("provider_timeout", "连接服务商超时。") from None
    except (OSError, ValueError, OverflowError):
        raise TransportError("provider_connect", "无法连接到服务商，请检查网络或代理设置。") from None


def _read(reply, limit, request_id, key=None):
    status = reply.status
    if status in _REJECTED:
        snippet = ""
        try:
            err_raw = reply.read(4096)
            err_obj = parse_error_message(err_raw, key)
            if err_obj:
                snippet = err_obj
        except Exception:
            pass
        raise TransportError(
            f"provider_{status}",
            _REJECTED[status],
            "rejected",
            status,
            request_id,
            detail={"http": status, "requestId": request_id, **({"upstream": snippet} if snippet else {})},
        )
    if 300 <= status < 400:
        raise TransportError("provider_redirect", f"接口返回重定向 ({status})，请检查 Base URL。",
                             "unknown", status, request_id, detail={"http": status})
    if status != 200:
        raise TransportError("provider_status", f"服务商返回异常状态 ({status})。",
                             "unknown", status, request_id, detail={"http": status, "requestId": request_id})

    def invalid():
        raise TransportError("provider_payload", "服务商返回内容格式或体积异常。",
                             "unknown", status, request_id, detail={"http": status, "requestId": request_id})

    mime = reply.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
    encoding = reply.getheader("Content-Encoding", "identity").strip().lower()
    length = reply.getheader("Content-Length")
    transfer = reply.getheader("Transfer-Encoding")
    if mime != "application/json" or encoding != "identity" or len(reply.headers.get_all("Content-Type", [])) != 1:
        invalid()
    if transfer is not None:
        if not reply.chunked or transfer.strip().lower() != "chunked" or length is not None:
            invalid()
    elif length is None or not re.fullmatch(r"[0-9]{1,9}", length) or not 0 < int(length) <= limit:
        invalid()
    raw = bytearray()
    while len(raw) <= limit:
        part = reply.read(min(65536, limit + 1 - len(raw)))
        if not part:
            break
        raw.extend(part)
    if not 0 < len(raw) <= limit or (length is not None and len(raw) != int(length)):
        invalid()
    return bytes(raw)


def parse_error_message(raw: bytes, key: str | None) -> str:
    """Extract a short sanitized upstream message for expandable diagnostics."""
    from .common import parse as json_parse
    try:
        obj = json_parse(raw)
    except Exception:
        return ""
    if not isinstance(obj, dict):
        return ""
    err = obj.get("error")
    msg = err.get("message") if isinstance(err, dict) else (err if isinstance(err, str) else obj.get("message"))
    if not isinstance(msg, str):
        return ""
    msg = " ".join(msg.split())[:240]
    if key and key.lower() in msg.lower():
        return ""
    if looks_like_key(msg):
        return ""
    return msg


def _stop(sock):
    try:
        socket.socket.shutdown(sock, socket.SHUT_RDWR)
    except OSError:
        pass


def _exchange(sock, parts, key, content_type, body, obj, deadline, final_gate):
    conn = http.client.HTTPConnection(parts.hostname, parts.port or 443)
    conn.auto_open = 0
    conn.set_debuglevel(0)
    conn.sock = sock
    request_id = status = None
    is_native = obj.get("protocol", OPENAI) == GEMINI
    kind = obj["kind"]
    is_directory = kind == "catalog"
    limit = (gemini.MAX_DIRECTORY_BYTES if (is_directory and is_native) else
             MAX_DIRECTORY_BYTES if is_directory else
             MAX_TEXT_BODY if kind in ("text", "vision_text", "judge") else MAX_IMAGE_BODY)
    timer = threading.Timer(max(0, deadline - time.monotonic()), _stop, (sock,))
    timer.daemon = True
    try:
        sock.settimeout(_remaining(deadline))
        timer.start()
        route = parts.path + ("?" + parts.query if (is_directory and parts.query) else "")
        conn.putrequest("GET" if is_directory else "POST", route, skip_host=True, skip_accept_encoding=True)
        conn.putheader("Host", parts.netloc)
        conn.putheader("Connection", "close")
        conn.putheader("Accept", "application/json")
        conn.putheader("Accept-Encoding", "identity")
        if not is_directory:
            conn.putheader("Content-Type", content_type)
            conn.putheader("Content-Length", str(len(body)))
        if key:
            if is_native:
                conn.putheader("x-goog-api-key", key)
            else:
                conn.putheader("Authorization", "Bearer " + key)
        elif not obj.get("local_endpoint"):
            raise TransportError("provider_key", "公网服务商请求必须携带 API Key。")
        with (final_gate() if final_gate else nullcontext()):
            sock.settimeout(min(2.0, _remaining(deadline)))
            conn.endheaders()
        sock.settimeout(_remaining(deadline))
        if not is_directory:
            conn.send(body)
        with conn.getresponse() as reply:
            status = reply.status
            request_id = safe_id(reply.getheader("x-request-id"), key)
            if is_native and not request_id:
                request_id = safe_id(reply.getheader("x-goog-request-id"), key)
            raw = _read(reply, limit, request_id, key=key)
            _remaining(deadline)
    except TransportError:
        raise
    except (OSError, http.client.HTTPException, ValueError, OverflowError, RuntimeError) as exc:
        if isinstance(exc, TimeoutError) or time.monotonic() >= deadline:
            raise TransportError("provider_timeout", "等待服务商响应超时。",
                                 "unknown", status, request_id) from None
        raise TransportError("provider_interrupted", "与服务商的连接中断。",
                             "unknown", status, request_id) from None
    finally:
        timer.cancel()
        conn.close()
    try:
        if is_directory:
            if is_native:
                return gemini.decode_page(raw, key, received=True)
            return decode_openai_models(raw, key), ""
        if is_native:
            result = gemini.decode_body(raw, kind, key, aspect_ratio=obj["aspect_ratio"],
                                        image_size=gemini.output_level(obj))
        else:
            result = decode_body(raw, kind, obj["size"], key)
    except TransportError as exc:
        exc.requestId = exc.requestId or request_id
        raise
    result["requestId"] = result.get("requestId") or request_id
    return result


def submit(prepared, key, *, timeout=180, ca=None, before_send=None, final_gate=None,
           proxy_mode="direct", proxy_port=0, proxy_host="127.0.0.1", local_endpoint=None):
    if type(timeout) not in (int, float) or not 0 < timeout <= _MAX_TIMEOUT or not math.isfinite(timeout):
        raise TransportError("provider_timeout", "超时设置需在 1–600 秒之间。")
    local_ep = (
        bool(isinstance(prepared, dict) and prepared.get("local_endpoint"))
        if local_endpoint is None else bool(local_endpoint)
    )
    check_key(key, ca=ca, local_endpoint=local_ep)
    obj = _recheck(prepared, ca)
    mode = "direct" if local_ep else net_proxy.normalize_mode(proxy_mode, proxy_port)
    check_proxy(mode, 0 if local_ep else proxy_port, proxy_host, ca=ca)
    proxy_addr = None if local_ep else net_proxy.resolve_proxy(mode, proxy_port, proxy_host, ca=ca)
    content_type, body = encode_body(obj)
    if key and (key in obj["url"] or key.encode("ascii") in body):
        raise TransportError("provider_secret", "请求内容疑似包含密钥，已拦截。")
    return _send(obj, key, content_type, body, ca, time.monotonic() + timeout, before_send, final_gate, proxy_addr)


def _send(obj, key, content_type, body, ca, deadline, before_send, final_gate, proxy_addr):
    parts = urlsplit(obj["url"])
    local_ep = bool(obj.get("local_endpoint"))
    with _dial(parts, ca, deadline, proxy_addr, local_endpoint=local_ep) as sock:
        if time.monotonic() >= deadline:
            raise TransportError("provider_timeout", "连接已超时。")
        if before_send is not None:
            before_send()
        if time.monotonic() >= deadline:
            raise TransportError("provider_timeout", "连接已超时。")
        return _exchange(sock, parts, key, content_type, body, obj, deadline, final_gate)


def list_models(base, key, *, protocol=GEMINI, pages=2, timeout=20, ca=None, before_send=None, final_gate=None,
                proxy_mode="direct", proxy_port=0, proxy_host="127.0.0.1", local_endpoint=False):
    """Fetch available model list for either Gemini or OpenAI-compatible endpoints."""
    _check_protocol(protocol)
    if type(pages) is not int or not 1 <= pages <= gemini.MAX_PAGES:
        raise TransportError("provider_catalog", "目录页数需在 1–3 之间。")
    if type(timeout) not in (float, int) or not 0 < timeout <= _MAX_TIMEOUT or not math.isfinite(timeout):
        raise TransportError("provider_timeout", "超时设置无效。")
    check_key(key, ca=ca, local_endpoint=local_endpoint)
    base = normalize_base(base, ca=ca, protocol=protocol, local_endpoint=local_endpoint)
    mode = "direct" if local_endpoint else net_proxy.normalize_mode(proxy_mode, proxy_port)
    check_proxy(mode, 0 if local_endpoint else proxy_port, proxy_host, ca=ca)
    proxy_addr = None if local_endpoint else net_proxy.resolve_proxy(mode, proxy_port, proxy_host, ca=ca)
    route = target(base, "catalog", protocol=protocol)
    deadline = time.monotonic() + timeout
    rows, seen, tokens = [], set(), set()
    params = {"pageSize": gemini.PAGE_SIZE} if protocol == GEMINI else {}
    max_pages = pages if protocol == GEMINI else 1
    for page in range(1, max_pages + 1):
        url = route + ("?" + urlencode(params) if params else "")
        if key and key in url:
            raise TransportError("provider_secret", "目录请求疑似包含密钥，已拦截。")
        if time.monotonic() >= deadline:
            raise TransportError("provider_timeout", "拉取模型列表超时。")
        obj = dict(url=url, kind="catalog", protocol=protocol,
                   **({"local_endpoint": True} if local_endpoint else {}))
        models, token = _send(obj, key, None, None, ca, deadline, before_send, final_gate, proxy_addr)
        for model in models:
            if model["modelId"] in seen:
                if protocol == GEMINI:
                    raise TransportError("provider_catalog", "模型目录出现重复条目，已停止后续读取。", "unknown")
                continue
            seen.add(model["modelId"])
            rows.append(model)
        if not token:
            break
        if token in tokens:
            raise TransportError("provider_catalog", "模型目录分页标识重复，已停止后续读取。", "unknown")
        tokens.add(token)
        params["pageToken"] = token
    return dict(models=rows, pages=page, truncated=bool(token),
                proxy=f"{proxy_addr[0]}:{proxy_addr[1]}" if proxy_addr else "direct")
