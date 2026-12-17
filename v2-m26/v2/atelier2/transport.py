"""One checked HTTPS submission or explicitly bounded read-only directory request.

No redirects, ambient proxy, fallback or retries. One endpoint and credential
per call. A page token can affect only one encoded query parameter.

The optional CA is a separate test-only capability: both the endpoint and
the credential must be from the loopback lab. No system trust is modified.
"""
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

from . import capabilities, gemini
from .wire_formats import (MAX_IMAGE_BODY, MAX_TEXT_BODY, ROUTES,
                           TransportError, decode_body, encode_body, looks_like_key, prepare_fields, safe_id)


OPENAI = "openai-v1-inline/1"
GEMINI = gemini.PROTOCOL
_GOOGLE_BASE = capabilities.LIMITS[GEMINI]["base"]
_GOOGLE_HOST = urlsplit(_GOOGLE_BASE).hostname
_DNS_SLOTS = threading.BoundedSemaphore(8)
_MAX_TIMEOUT = 600
_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_PREFIX = re.compile(r"(?:/[A-Za-z0-9._~-]+)+")
_V6_GLOBAL = ipaddress.ip_network("2000::/3")
_REJECTED = {
    400: "请求参数被拒绝，请核对协议、模型及选项。",
    401: "认证被拒绝，请核对连接和密钥。",
    403: "访问被拒绝，请核对模型权限和供应商限制。",
    404: "找不到接口或模型，请核对基址和模型 ID。",
    405: "接口不接受此请求方法，请核对基址。",
    413: "供应商拒绝过大的请求，请减少内容或参考图。",
    415: "供应商不接受该内容格式，请核对协议。",
    422: "请求内容被拒绝，请核对模型参数和素材。",
    429: "供应商拒绝调用，请核对速率、配额和余额。"
}


def _bad_target():
    raise TransportError("provider_target", "基址需为允许的 HTTPS 地址，可含路径前缀，不能含凭据、查询或完整接口名。")


def _public(ip):
    if (not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_link_local
            or ip.is_loopback or ip.is_unspecified):
        return False
    if ip.version == 6:
        return ip in _V6_GLOBAL and not ip.ipv4_mapped and not ip.sixtofour and not ip.teredo
    return str(ip) != "168.63.129.16"  # platform-local service on some hosts


def _host(name):
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        # A dotted DNS name, not a platform-specific short/hex/octal IP literal.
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
        raise TransportError("provider_protocol", "请选择画室支持的协议与版本。")


def normalize_base(url, *, ca=None, protocol=OPENAI):
    """Local parsing. Bare hosts get the selected version. Preserve an explicit prefix."""
    _check_protocol(protocol)
    if (type(url) is not str or not 0 < len(url) <= 2048 or not url.isascii()
            or re.search(r"[\x00-\x20\x7f\\?#%@]", url) or looks_like_key(url)):
        _bad_target()
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        _bad_target()
    if parts.scheme != "https" or not host or port == 0:
        _bad_target()
    authority = (f"[{host}]" if ":" in host else host) + (f":{port}" if port else "")
    if parts.netloc.lower() != authority:
        _bad_target()
    if ca is not None:
        if not isinstance(ca, Path) or host != "127.0.0.1" or port is None:
            _bad_target()
    else:
        name = _host(host)
        authority = name + (f":{port}" if port and port != 443 else "")
    path = parts.path.removesuffix("/") or ("/v1beta" if protocol == GEMINI else "/v1")
    if (not _PREFIX.fullmatch(path) or any(x in (".", "..") for x in path.split("/"))
            or path.lower().endswith(tuple("/" + suffix for suffix in ROUTES.values()))
            or path.lower().endswith("/v1/v1")):
        _bad_target()
    if protocol == GEMINI and (not path.endswith("/v1beta") or path.lower().endswith(("/v1beta/v1beta", "/v1/v1beta"))):
        raise TransportError("provider_target", "Google 原生基址请以 /v1beta 结尾，无需填写 /models 或模型 ID。")
    return "https://" + authority + path


def check_proxy(port, base, protocol, ca):
    """An owner-selected local CONNECT tunnel, never a new API origin."""
    if type(port) is not int or (port != 0 and not (
            1024 <= port <= 65535 and ca is None and protocol == GEMINI and base == _GOOGLE_BASE)):
        raise TransportError("provider_proxy_policy",
                             "本机代理仅支持 Google Gemini 官方基址。请填 1024 至 65535 的端口，或清空以直连。")


def check_key(key, *, ca=None):
    """Validate a credential without resolving the endpoint or contacting a server."""
    if ca is not None:
        if not (isinstance(ca, Path) and type(key) is str and re.fullmatch(r"lab-[0-9a-f]{32}", key)):
            raise TransportError("provider_test_key", "隔离连接仅接受本轮专用测试密钥。")
    elif (type(key) is not str or not 8 <= len(key) <= 4096 or key[:4].lower() == "lab-"
          or not re.fullmatch(r"[A-Za-z0-9._~+/=-]{8,4096}", key)):
        raise TransportError("provider_key", "密钥格式无效，不能含空白、认证前缀或测试密钥。")


def normalize_model(model, protocol=OPENAI):
    _check_protocol(protocol)
    if protocol == GEMINI:
        return gemini.normalize_model(model)
    if (type(model) is not str or not 0 < len(model) <= 256 or model != model.strip()
            or not model.isprintable() or looks_like_key(model)):
        raise TransportError("provider_model", "请填写有效的供应商模型 ID，最多 256 个可打印字符。")
    return model


def target(base, kind, model="", protocol=OPENAI):
    """Preview an operation against the already normalized base."""
    _check_protocol(protocol)
    if protocol == GEMINI:
        return gemini.target(base, kind, model)
    if type(kind) is not str or kind not in ROUTES:
        raise TransportError("provider_kind", "请检查连接和模型用途。")
    return base + "/" + ROUTES[kind]


def prepare(base, kind, model, prompt, *, size="", quality="", system="", refs=(), ca=None,
            protocol=OPENAI, aspect_ratio="", image_size="", purposes=()):
    base = normalize_base(base, ca=ca, protocol=protocol)
    if protocol == GEMINI:
        if size != "" or quality != "":
            raise TransportError("provider_parameters", "Google 原生连接使用画幅和分辨率，请清除尺寸和质量选项。")
        return gemini.prepare(base, kind, model, prompt, system, refs, aspect_ratio, image_size, purposes)
    if aspect_ratio != "" or image_size != "":
        raise TransportError("provider_parameters", "此连接不支持 Google 画幅或分辨率。")
    return prepare_fields(base, kind, model, prompt, size, quality, system, refs)


def _recheck(obj, ca):
    if type(obj) is not dict:
        raise TransportError("provider_changed", "请求不存在，请重新预演。")
    expected = prepare(obj.get("base"), obj.get("kind"), obj.get("model"), obj.get("prompt"),
                       size=obj.get("size"), quality=obj.get("quality"), system=obj.get("system"),
                       refs=obj.get("refs"), ca=ca, protocol=obj.get("protocol", OPENAI),
                       aspect_ratio=obj.get("aspect_ratio", ""), image_size=obj.get("image_size", ""),
                       purposes=obj.get("purposes", ()))
    if obj != expected:
        raise TransportError("provider_changed", "请求与预演不符，请重新确认。")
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

    # getaddrinfo may block beyond a socket's timeout. Only the name is
    # captured. A late answer can never connect or send anything on its own.
    answer = queue.Queue(1)

    def resolve():
        try:
            answer.put(socket.getaddrinfo(host + ".", port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP))
        except (OSError, UnicodeError):
            answer.put([])
        finally:
            _DNS_SLOTS.release()

    if not _DNS_SLOTS.acquire(blocking=False):
        raise TransportError("provider_dns", "当前地址解析繁忙，尚未发送。")
    try:
        threading.Thread(target=resolve, name="atelier-dns", daemon=True).start()
    except RuntimeError:
        _DNS_SLOTS.release()
        raise TransportError("provider_dns", "无法启动地址解析，尚未发送。") from None
    try:
        rows = answer.get(timeout=min(10, _remaining(deadline)))
    except queue.Empty:
        raise TimeoutError from None
    if not rows or len(rows) > 64:
        raise TransportError("provider_dns", "未取得可用的供应商地址，尚未发送。")
    candidates = []
    for family, _, _, _, addr in rows:
        ip = ipaddress.ip_address(addr[0])
        if (family not in (socket.AF_INET, socket.AF_INET6) or not _public(ip)
                or addr[1] != port or (family == socket.AF_INET6 and addr[3])):
            hint = ("若使用 Clash，请在「模型管理 → 连接 → 编辑」填写本机 HTTP 代理端口。"
                    if host == _GOOGLE_HOST else "请核对公网解析和代理环境。")
            raise TransportError("provider_dns_policy", "直连 DNS 返回非公网或无效地址。" + hint + "未发送认证或正文。")
        candidates.append((family, (str(ip), port)))
    # One DNS resolution. Try the other family if the preferred one has no
    # route. No further dial after a successful TCP connection, even on bad TLS.
    first = candidates[0]
    return [first] + [c for c in candidates if c[0] != first[0]][:1]


def _tunnel(sock, port, deadline):
    # No path, key, proxy auth or HTTP body. The only possible CONNECT
    # authority is the official Gemini endpoint. Never follow proxy redirects.
    authority = _GOOGLE_HOST + ":443"
    try:
        sock.settimeout(_remaining(deadline))
        sock.connect(("127.0.0.1", port))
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
        raise TransportError("provider_proxy_timeout", "本机代理建连超时。未发送认证或正文。") from None
    except OSError:
        pass
    raise TransportError("provider_proxy", "本机 HTTP 代理未能建立隧道。请核对代理是否运行、端口及线路。未发送认证或正文。")


def _dial(parts, ca, deadline, proxy_port=0):
    # Do not use create_default_context: the SSLKEYLOGFILE environment variable
    # must not activate session-key logging for a credential-bearing connection.
    try:
        host = parts.hostname
        if proxy_port:
            if ca is not None or parts.scheme != "https" or parts.netloc != _GOOGLE_HOST:
                _bad_target()
        else:
            candidates = _resolve(host, parts.port or 443, deadline, ca is not None)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.set_alpn_protocols(["http/1.1"])
        if ca is None:
            context.load_default_certs()
        else:
            context.load_verify_locations(cafile=str(ca))
        limit = min(deadline, time.monotonic() + 15)
        if proxy_port:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP) as sock:
                _tunnel(sock, proxy_port, limit)
                sock.settimeout(_remaining(limit))
                return context.wrap_socket(sock, server_hostname=host)
        # Never resolve the name again. Authenticate the original host via TLS.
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
    except ssl.SSLError:
        raise TransportError("provider_tls", "TLS 连接或证书校验失败，未发送认证或正文。") from None
    except TimeoutError:
        raise TransportError("provider_timeout", "连接供应商超时，尚未发送。") from None
    except (OSError, ValueError, OverflowError):
        raise TransportError("provider_connect", "无法连接供应商，尚未发送。") from None


def _read(reply, limit, request_id):
    status = reply.status
    if status in _REJECTED:
        raise TransportError(f"provider_{status}", _REJECTED[status], "rejected", status, request_id)
    if 300 <= status < 400:
        raise TransportError("provider_redirect", "已拒绝跳转，未访问新地址。请核对原单。",
                             "unknown", status, request_id)
    if status != 200:
        raise TransportError("provider_status", "供应商状态异常，请核对原单。", "unknown", status, request_id)

    def invalid():
        raise TransportError("provider_payload", "响应格式、体积或长度异常，请核对原单。",
                             "unknown", status, request_id)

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
    # Bound both bytes and temporary allocations if a peer sends many tiny chunks.
    raw = bytearray()
    while len(raw) <= limit:
        part = reply.read(min(65536, limit + 1 - len(raw)))
        if not part:
            break
        raw.extend(part)
    if not 0 < len(raw) <= limit or (length is not None and len(raw) != int(length)):
        invalid()
    return bytes(raw)


def _stop(sock):
    try:
        socket.socket.shutdown(sock, socket.SHUT_RDWR)
    except OSError:
        pass


def _exchange(sock, parts, key, content_type, body, obj, deadline, final_gate):
    # Hand HTTPConnection the already verified TLS socket. No implicit second
    # connection, no ambient proxy, no redirect or automatic retry.
    conn = http.client.HTTPConnection(parts.hostname, parts.port or 443)
    conn.auto_open = 0
    conn.set_debuglevel(0)
    conn.sock = sock
    request_id = status = None
    is_native = obj.get("protocol", OPENAI) == GEMINI
    kind = obj["kind"]
    is_directory = is_native and kind == "catalog"
    limit = (gemini.MAX_DIRECTORY_BYTES if is_directory else
             MAX_TEXT_BODY if kind == "text" else MAX_IMAGE_BODY)
    timer = threading.Timer(max(0, deadline - time.monotonic()), _stop, (sock,))
    timer.daemon = True
    try:
        sock.settimeout(_remaining(deadline))
        timer.start()  # a slow trickle of bytes must not keep resetting the deadline
        route = parts.path + ("?" + parts.query if is_directory else "")
        conn.putrequest("GET" if is_directory else "POST", route, skip_host=True, skip_accept_encoding=True)
        conn.putheader("Host", parts.netloc)
        conn.putheader("Connection", "close")
        conn.putheader("Accept", "application/json")
        conn.putheader("Accept-Encoding", "identity")
        if not is_directory:
            conn.putheader("Content-Type", content_type)
            conn.putheader("Content-Length", str(len(body)))
        if is_native:
            conn.putheader("x-goog-api-key", key)
        else:
            conn.putheader("Authorization", "Bearer " + key)
        # Serialize revocation with the *first* HTTP write, not with the upload
        # or response. The caller releases its SQLite transaction before yielding.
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
            raw = _read(reply, limit, request_id)
            _remaining(deadline)
    except TransportError:
        raise
    except (OSError, http.client.HTTPException, ValueError, OverflowError, RuntimeError) as exc:
        if isinstance(exc, TimeoutError) or time.monotonic() >= deadline:
            raise TransportError("provider_timeout", "等待供应商超时，请核对原单。",
                                 "unknown", status, request_id) from None
        raise TransportError("provider_interrupted", "与供应商的通信中断，请核对原单。",
                             "unknown", status, request_id) from None
    finally:
        timer.cancel()
        conn.close()
    try:
        if is_directory:
            return gemini.decode_page(raw, key)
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


def submit(prepared, key, *, timeout=180, ca=None, before_send=None, final_gate=None, proxy_port=0):
    """Submit at most once. The caller owns authorization, durable intent and accounting.

    before_send runs after successful TLS and before any provider HTTP bytes. If it
    raises, its original exception propagates unchanged and the socket closes.
    """
    if type(timeout) not in (int, float) or not 0 < timeout <= _MAX_TIMEOUT or not math.isfinite(timeout):
        raise TransportError("provider_timeout", "连接总时限应为大于 0 且不超过 600 的秒数。")
    check_key(key, ca=ca)
    obj = _recheck(prepared, ca)
    check_proxy(proxy_port, obj["base"], obj.get("protocol", OPENAI), ca)
    content_type, body = encode_body(obj)
    if key in obj["url"] or key.encode("ascii") in body:
        raise TransportError("provider_secret", "请求内容疑似包含密钥，已拦截。")
    return _send(obj, key, content_type, body, ca, time.monotonic() + timeout, before_send, final_gate, proxy_port)


def _send(obj, key, content_type, body, ca, deadline, before_send, final_gate, proxy_port):
    parts = urlsplit(obj["url"])
    with _dial(parts, ca, deadline, proxy_port) as sock:
        if time.monotonic() >= deadline:
            raise TransportError("provider_timeout", "开始提交前已超时，尚未发送。")
        if before_send is not None:
            before_send()
        if time.monotonic() >= deadline:
            raise TransportError("provider_timeout", "提交前的确认已超时，尚未发送。")
        return _exchange(sock, parts, key, content_type, body, obj, deadline, final_gate)


def list_models(base, key, *, protocol=GEMINI, pages=1, timeout=15, ca=None, before_send=None, final_gate=None,
                proxy_port=0):
    """Explicitly authorized directory read, with one total time and page budget.

    The caller checks cancellation and the active connection at each gate.
    No page tokens or arbitrary metadata leave the adapter.
    """
    if protocol != GEMINI or type(pages) is not int or not 1 <= pages <= gemini.MAX_PAGES:
        raise TransportError("provider_catalog", "目录仅支持 Google 原生连接，每次读取 1 至 3 页。")
    if type(timeout) not in (float, int) or not 0 < timeout <= _MAX_TIMEOUT or not math.isfinite(timeout):
        raise TransportError("provider_timeout", "读取目录的总时限应大于 0 且不超过 600 秒。")
    check_key(key, ca=ca)
    base = normalize_base(base, ca=ca, protocol=protocol)
    check_proxy(proxy_port, base, protocol, ca)
    route = target(base, "catalog", protocol=protocol)
    deadline = time.monotonic() + timeout
    rows, seen, tokens = [], set(), set()
    params = {"pageSize": gemini.PAGE_SIZE}
    for page in range(1, pages + 1):
        url = route + "?" + urlencode(params)
        if key in url:
            raise TransportError("provider_secret", "目录路径疑似包含密钥，已拦截。")
        if time.monotonic() >= deadline:
            raise TransportError("provider_timeout", "读取目录超时，未发送下一页请求。")
        obj = dict(url=url, kind="catalog", protocol=protocol)
        models, token = _send(obj, key, None, None, ca, deadline, before_send, final_gate, proxy_port)
        for model in models:
            if model["modelId"] in seen:
                raise TransportError("provider_catalog", "目录含重复的模型 ID，请手填或核对服务。",
                                     "unknown", 200)
            seen.add(model["modelId"])
            rows.append(model)
        if not token:
            break
        if token in tokens:
            raise TransportError("provider_catalog", "服务返回重复的翻页标识，已停止读取。", "unknown", 200)
        tokens.add(token)
        params["pageToken"] = token
    return dict(models=rows, pages=page, truncated=bool(token))
