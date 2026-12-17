"""Exercise real CONNECT + TLS over loopback only. Uses ephemeral test trust in this process."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import http.client
import json
from pathlib import Path
import socket
import ssl
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from provider_lab import _server_tls  # noqa: E402
from test_gemini import MODEL, image, inline, output, t, BASE  # noqa: E402

HOST = "proxy-target.test"
ORIGIN = "https://" + HOST + "/v1beta"
KEY = "proxy-fixture-only-123456"
OK = b"HTTP/1.1 200 Connection established\r\n\r\n"
PNG = image(896, 1200)


class Tunnel(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(socket, "getaddrinfo", side_effect=AssertionError("unexpected DNS")))
        self.events = []

    def test_limits(self):
        with patch.object(socket, "socket", side_effect=AssertionError("no dial allowed")):
            t.check_proxy(7897, BASE, t.GEMINI, None)
            for port in (True, False, "7897", 7897.0, -1, 80, 65536, None):
                with self.assertRaises(t.TransportError):
                    t.list_models(BASE, KEY, proxy_port=port)
            with self.assertRaises(t.TransportError):
                t.check_proxy(7897, BASE, t.GEMINI, Path("lab.pem"))
            for base, protocol in ((BASE, t.OPENAI), ("https://custom.test/v1beta", t.GEMINI),
                                   (BASE.replace("/v1beta", ":8080/v1beta"), t.GEMINI),
                                   (BASE.replace("/v1beta", "/tenant/v1beta"), t.GEMINI)):
                with self.assertRaises(t.TransportError) as error:
                    t.submit(t.prepare(base, "image", MODEL, "paper", protocol=protocol), KEY, proxy_port=7897)
                self.assertEqual(error.exception.code, "provider_proxy_policy")

    @contextmanager
    def peer(self, reply=OK, *, bad_cert=False, delay=0):
        def serve():
            conn, _ = listener.accept()
            with conn:
                conn.settimeout(3)
                raw = b""
                while b"\r\n\r\n" not in raw and len(raw) < 2048:
                    part = conn.recv(2048)
                    if not part:
                        break
                    raw += part
                self.assertEqual(raw, b"CONNECT proxy-target.test:443 HTTP/1.1\r\nHost: proxy-target.test:443\r\n\r\n")
                self.events.append("connect")
                if delay:
                    time.sleep(delay)
                    return
                conn.sendall(reply)
                if reply != OK:
                    return
                if bad_cert:
                    with self.assertRaises(ssl.SSLError):
                        server.wrap_socket(conn, server_side=True)
                    return
                with server.wrap_socket(conn, server_side=True) as tls, tls.makefile("rb") as f:
                    line = f.readline()
                    headers = http.client.parse_headers(f)
                    self.assertEqual(headers["Host"], HOST)
                    self.assertTrue(headers["x-goog-api-key"] == KEY)
                    if line.startswith(b"POST "):
                        self.assertEqual(line, f"POST /v1beta/models/{MODEL}:generateContent HTTP/1.1\r\n".encode())
                        body = json.loads(f.read(int(headers["Content-Length"])))
                        self.assertEqual(body["contents"][0]["parts"], [{"text": "paper"}])
                        self.assertEqual(body["generationConfig"]["imageConfig"], {"aspectRatio":"3:4","imageSize":"1K"})
                        payload = output(inline(PNG))
                    else:
                        self.assertTrue(line.startswith(b"GET /v1beta/models?pageSize="))
                        payload = b"{}"
                    self.events.append("provider")
                    tls.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: " +
                                str(len(payload)).encode() + b"\r\n\r\n" + payload)

        with (tempfile.TemporaryDirectory() as root, socket.socket() as listener,
              patch.object(t, "_GOOGLE_HOST", HOST), patch.object(t, "_GOOGLE_BASE", ORIGIN),
              patch.object(ssl.SSLContext, "load_default_certs",
                           lambda ctx: ctx.load_verify_locations(cafile=str(Path(root) / "test-ca.pem"))),
              ThreadPoolExecutor(1) as pool):
            server = _server_tls(Path(root), proxy_fixture=not bad_cert)
            server.set_servername_callback(lambda sock, name, ctx: self.events.append(name))
            listener.bind(("127.0.0.1", 0))
            listener.settimeout(4)
            listener.listen(1)
            job = pool.submit(serve)
            yield listener.getsockname()[1]
            job.result(timeout=5)

    def draw(self, port, timeout=3):
        obj = t.prepare(ORIGIN, "image", MODEL, "paper", protocol=t.GEMINI, aspect_ratio="3:4", image_size="1K")
        return t.submit(obj, KEY, proxy_port=port, timeout=timeout,
                        before_send=lambda: self.events.append("approved"))

    def test_image(self):
        with self.peer() as port:
            self.assertEqual(self.draw(port)["raw"], PNG)
        self.assertEqual(self.events, ["connect", HOST, "approved", "provider"])

    def test_catalog(self):
        with self.peer() as port:
            self.assertEqual(t.list_models(ORIGIN, KEY, proxy_port=port)["models"], [])
        self.assertEqual(self.events, ["connect", HOST, "provider"])

    def test_wrong_certificate(self):
        with self.peer(bad_cert=True) as port, self.assertRaises(t.TransportError) as err:
            self.draw(port)
        self.assertEqual((err.exception.code, err.exception.state), ("provider_tls", "unsent"))
        self.assertEqual(self.events, ["connect", HOST])

    def test_timeout(self):
        with self.peer(delay=.45) as port, self.assertRaises(t.TransportError) as err:
            self.draw(port, .2)
        self.assertEqual((err.exception.code, err.exception.state), ("provider_proxy_timeout", "unsent"))
        self.assertEqual(self.events, ["connect"])

    def test_refusals(self):
        for reply in (b"HTTP/1.1 407 Auth\r\n\r\n", b"HTTP/1.1 302 Found\r\nLocation: https://other.test\r\n\r\n",
                      b"HTTP/1.1 2000 Bad\r\n\r\n", b"X"*16384):
            self.events.clear()
            with self.peer(reply) as port, self.assertRaises(t.TransportError) as err:
                self.draw(port)
            self.assertEqual((err.exception.code, err.exception.state), ("provider_proxy", "unsent"))
            self.assertEqual(self.events, ["connect"])


if __name__ == "__main__":
    unittest.main()
