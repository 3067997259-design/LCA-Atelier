"""Offline transport checks and optional portable-Python HTTPS lab exercise.

Run without flags for offline checks. See ../PROTOCOL.md for the separate,
explicit lab run. Both use only synthetic material, never a real account.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch

from PIL import Image, __version__ as PIL_VERSION
from PIL.PngImagePlugin import PngInfo

HERE = Path(__file__).resolve()
PRODUCT = HERE.parents[1]
sys.path.insert(0, str(PRODUCT))
from atelier2 import transport as t, wire_formats as wire  # noqa: E402


BASE = "https://adapter.example/prefix/v1"
LAB = "https://127.0.0.1:18820/lab/v1"
MODEL = "fixture/provider-model"
PROMPT = ("合成测试。窗前两株蓝色的纸花，矮花瓶在右前方。视线对准花瓣，保留画面左侧空白。" * 5
          + '\n第二行包含 "引号"、斜杠 / 与反斜杠 \\ 。')
SYSTEM = "请只输出转换后的文字。"


def synthetic(color="#2787a9", fmt="PNG", mode="RGB", **opts):
    stream = BytesIO()
    Image.new(mode, (32, 24), color).save(stream, fmt, **opts)
    return stream.getvalue()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def picture(raw):
    return json_bytes({"data": [{"b64_json": base64.b64encode(raw).decode("ascii")}]})


class Offline(unittest.TestCase):
    def setUp(self):
        for name in ("socket", "getaddrinfo", "create_connection"):
            guard = patch.object(socket, name, side_effect=AssertionError("no network in offline tests"))
            guard.start()
            self.addCleanup(guard.stop)
        self.ca = Path("synthetic-ca.pem")
        self.labkey = "lab-" + secrets.token_hex(16)
        self.fake = "synthetic-" + secrets.token_hex(16)

    def test_preview(self):
        self.assertEqual(t.normalize_base("HTTPS://API.OPENAI.COM:443/"), "https://api.openai.com/v1")
        for path in ("/v1", "/nested/v1", "/partner/gateway", "/tenant-X/2026-10-05"):
            base = "https://adapter.example:9443" + path
            self.assertEqual(t.normalize_base(base + "/"), base)
        self.assertEqual(t.normalize_base(LAB, ca=self.ca), LAB)
        obj = t.prepare(BASE, "image", MODEL, PROMPT)
        self.assertEqual(obj["url"], BASE + "/images/generations")
        mime, body = wire.encode_body(obj)
        self.assertEqual(mime, "application/json")
        self.assertEqual(json.loads(body), {"model": MODEL, "prompt": PROMPT, "n": 1})
        self.assertEqual(obj, t.prepare(BASE + "/", "image", MODEL, PROMPT))
        self.assertNotEqual(obj["digest"], t.prepare(BASE, "image", MODEL, PROMPT, quality="low")["digest"])
        chat = t.prepare(BASE, "text", MODEL, PROMPT, system=SYSTEM)
        self.assertEqual(chat["url"], BASE + "/chat/completions")
        self.assertEqual(json.loads(wire.encode_body(chat)[1]), {
            "model": MODEL, "messages": [{"role": "system", "content": SYSTEM},
                                        {"role": "user", "content": PROMPT}]})
        self.assertEqual(t.prepare(BASE, "image", MODEL, "🖼" * 32000)["prompt"], "🖼" * 32000)

    def test_input_guards(self):
        for kind, model, prompt, kwargs in [
            ("unknown", MODEL, PROMPT, {}), ("image", " ", PROMPT, {}), ("image", "m\n", PROMPT, {}),
            ("image", self.labkey, PROMPT, {}), ("image", MODEL, "a" * 32001, {}),
            ("image", MODEL, " \n", {}), ("image", MODEL, "\x00", {}), ("text", MODEL, "\udfff", {}),
            ("text", MODEL, PROMPT, {"size": "1024x1024"}), ("image", MODEL, PROMPT, {"size": "3/2"}),
            ("image", MODEL, PROMPT, {"system": "a"}), ("image", MODEL, PROMPT, {"quality": "hd\n"}),
            ("image", MODEL, PROMPT, {"refs": [synthetic()]}), ("edit", MODEL, PROMPT, {}),
            ("edit", MODEL, PROMPT, {"refs": [synthetic()] * 9}),
            ("edit", MODEL, PROMPT, {"refs": [synthetic(fmt="JPEG")]}),
            ("edit", MODEL, PROMPT, {"refs": ["local.png"]}),
            ("edit", MODEL, PROMPT, {"refs": [b"invalid"]})
        ]:
            with self.assertRaises(t.TransportError) as raised:
                t.prepare(BASE, kind, model, prompt, **kwargs)
            self.assertEqual(raised.exception.state, "unsent")

    def test_target_policy(self):
        for invalid in (None, 10, "", "  " + BASE, BASE + "\n", "https://user@adapter.example",
                        "https://name:password@adapter.example", "http://adapter.example",
                        "https://adapter.example:000443", "https://adapter.example:0",
                        "https://adapter.example:99999", "https://adapter.example:",
                        BASE + "?", BASE + "?key=value", BASE + "#", BASE + "#fragment", BASE + "//",
                        BASE + "/v1", BASE + "/../x", BASE + "/./x", BASE + "/%2e%2e/x",
                        BASE + "/images/generations", BASE + "/chat/completions/", BASE + r"\path",
                        "https://127.1", "https://0x7f000001", "https://127.0.0.1",
                        "https://224.0.0.1", "https://0.0.0.0", "https://10.1.2.3",
                        "https://192.168.0.1", "https://100.64.0.1", "https://169.254.169.254",
                        "https://[::1]", "https://[::ffff:7f00:1]", "https://[fe80::1%25eth0]",
                        "https://[2001:db8::1]", "https://[::1", "https://[64:ff9b::7f00:1]",
                        "https://localhost", "https://a.localhost", "https://internal",
                        "https://a.local", "https://a..b", "https://a.b.", LAB):
            with self.subTest(target=invalid), self.assertRaises(t.TransportError):
                t.normalize_base(invalid)
        for invalid in (BASE, "https://127.0.0.1", "https://localhost:18820", "https://[::1]:18820"):
            with self.assertRaises(t.TransportError):
                t.normalize_base(invalid, ca=self.ca)

    def test_key_time_and_revalidation(self):
        t.check_key(self.fake)
        t.check_key(self.labkey, ca=self.ca)
        for key, ca in ((self.labkey, None), (self.fake, self.ca), ("", None), ("a" * 4097, None),
                        ("invalid!\n", None), ("Bearer example", None), ("密钥", None)):
            with self.assertRaises(t.TransportError):
                t.check_key(key, ca=ca)
        obj = t.prepare(BASE, "image", MODEL, PROMPT)
        for timeout in (True, "1", 0, 601, float("nan"), float("inf"), -1):
            with self.assertRaises(t.TransportError):
                t.submit(obj, self.fake, timeout=timeout)
        for changes in ({"url": LAB}, {"prompt": "changed"}, {"extra": True}, {"model": "new"}):
            with self.assertRaises(t.TransportError):
                t.submit(dict(obj, **changes), self.fake)
        with self.assertRaises(t.TransportError):
            t.submit(obj, self.labkey, ca=self.ca)
        with self.assertRaises(t.TransportError):
            t.submit(t.prepare(BASE, "text", MODEL, self.fake), self.fake)

    def test_dns_mixed_and_late_answers(self):
        good = (socket.AF_INET, 1, 6, "", ("8.8.8.8", 443))
        bad = (socket.AF_INET, 1, 6, "", ("127.0.0.1", 443))
        obj = t.prepare(BASE, "image", MODEL, PROMPT)
        for replies in ([], [good, bad], [bad, good], [good] * 65):
            with patch.object(socket, "getaddrinfo", return_value=replies) as resolver:
                with self.assertRaises(t.TransportError) as error:
                    t.submit(obj, self.fake)
                self.assertEqual(error.exception.state, "unsent")
                self.assertEqual(resolver.call_count, 1)
                self.assertEqual(resolver.call_args.args, ("adapter.example.", 443))
        signal = threading.Event()
        done = threading.Event()

        def late(*args, **kwargs):
            signal.wait(1)
            done.set()
            return [good]

        with patch.object(socket, "getaddrinfo", side_effect=late):
            with self.assertRaises(t.TransportError) as error:
                t.submit(obj, self.fake, timeout=0.04)
            self.assertEqual(error.exception.code, "provider_timeout")
            self.assertEqual(error.exception.state, "unsent")
            signal.set()
            self.assertTrue(done.wait(1))

    def test_pin_address_and_sni(self):
        with patch.object(socket, "getaddrinfo", return_value=[
                (socket.AF_INET, 1, 6, "", ("8.8.8.8", 443))]) as resolver, \
                patch.object(socket, "socket") as factory, \
                patch.object(ssl.SSLContext, "load_default_certs") as trust, \
                patch.object(ssl.SSLContext, "wrap_socket") as wrap:
            t._dial(t.urlsplit(BASE), None, time.monotonic() + 1)
            self.assertEqual(resolver.call_count, 1)
            sock = factory.return_value.__enter__.return_value
            sock.connect.assert_called_once_with(("8.8.8.8", 443))
            wrap.assert_called_once_with(sock, server_hostname="adapter.example")
            trust.assert_called_once()

    def test_dns_policy_and_dual_stack(self):
        good = (socket.AF_INET, 1, 6, "", ("8.8.8.8", 443))
        placeholder = (socket.AF_INET, 1, 6, "", ("198.18.0.1", 443))
        with patch.object(socket, "getaddrinfo", return_value=[good, placeholder]), \
                patch.object(socket, "socket") as factory:
            with self.assertRaises(t.TransportError) as error:
                t._dial(t.urlsplit(BASE), None, time.monotonic() + 1)
            self.assertEqual(error.exception.code, "provider_dns_policy")
            self.assertEqual(error.exception.state, "unsent")
            factory.assert_not_called()
        v6 = (socket.AF_INET6, 1, 6, "", ("2001:4860:4860::8888", 443, 0, 0))
        with patch.object(socket, "getaddrinfo", return_value=[v6, good]) as resolver, \
                patch.object(socket, "socket") as factory, \
                patch.object(ssl.SSLContext, "load_default_certs"), \
                patch.object(ssl.SSLContext, "wrap_socket") as wrap:
            sock = factory.return_value.__enter__.return_value
            sock.connect.side_effect = [OSError("no route"), None]
            t._dial(t.urlsplit(BASE), None, time.monotonic() + 3)
            self.assertEqual(resolver.call_count, 1)
            self.assertEqual(sock.connect.call_count, 2)
            wrap.assert_called_once_with(sock, server_hostname="adapter.example")
            sock.connect.reset_mock(side_effect=True)
            wrap.side_effect = ssl.SSLError("invalid")
            with self.assertRaises(t.TransportError) as error:
                t._dial(t.urlsplit(BASE), None, time.monotonic() + 1)
            self.assertEqual(error.exception.code, "provider_tls")
            self.assertEqual(sock.connect.call_count, 1)

    def test_ordered_multipart(self):
        a, b = synthetic(), synthetic("teal")
        obj = t.prepare(BASE, "edit", MODEL, PROMPT, refs=[a, b])
        self.assertEqual(obj["url"], BASE + "/images/edits")
        self.assertNotEqual(obj["digest"], t.prepare(BASE, "edit", MODEL, PROMPT, refs=[b, a])["digest"])
        same = t.prepare(BASE, "edit", MODEL, PROMPT, refs=(a, b))
        self.assertEqual(obj["digest"], same["digest"])
        mime, body = wire.encode_body(obj)
        self.assertTrue(mime.startswith("multipart/form-data; boundary="))
        self.assertNotEqual(body, wire.encode_body(same)[1])
        self.assertEqual(body.count(b'name="image[]"'), 2)
        self.assertLess(body.find(a), body.find(b))
        self.assertIn(PROMPT.encode("utf-8"), body)

    def test_images(self):
        for fmt, opts in (("PNG", {}), ("JPEG", {}), ("WEBP", {}), ("WEBP", {"lossless": True})):
            raw = synthetic(fmt=fmt, **opts)
            result = wire.decode_body(picture(raw), "image", "", self.fake)
            self.assertEqual(result["format"], fmt)
            self.assertEqual(result["raw"], raw)
            self.assertEqual(result["image"].mode, "RGB")
            self.assertEqual(result["image"].info, {})
        for fmt in ("PNG", "WEBP"):
            raw = synthetic((0, 0, 0, 0), fmt=fmt, mode="RGBA")
            result = wire.decode_body(picture(raw), "image", "auto", self.fake)
            self.assertEqual(result["image"].getpixel((1, 1)), (255, 255, 255))
        for raw in (synthetic()[:-1], synthetic() + b"extra", synthetic(fmt="JPEG")[:-1],
                    synthetic(fmt="WEBP")[:-1], synthetic(fmt="GIF"), self.fake.encode(), b""):
            with self.assertRaises(t.TransportError) as error:
                wire.decode_body(picture(raw), "image", "", self.fake)
            self.assertEqual(error.exception.state, "unknown")

    def test_json_boundaries(self):
        invalid = [b"{}", b"[]", b"\xff", b'{"a":1,"a":2}', b'{"number":NaN}', b'{"data":[null]}',
                   b'{"data":[{"url":"https://adapter.example/"}]}', b'{"data":[{},{}]}',
                   b'{"data":[{"b64_json":"AA!!"}]}', b'{"data":[{"b64_json":"\\ud811"}]}']
        for raw in invalid:
            with self.assertRaises(t.TransportError) as error:
                wire.decode_body(raw, "image", "", self.fake)
            self.assertEqual(error.exception.state, "unknown")

    def test_metadata_echo(self):
        info = PngInfo()
        info.add_text("description", self.labkey, zip=True)
        raw = synthetic(pnginfo=info)
        self.assertNotIn(self.labkey.encode(), raw)
        with self.assertRaises(t.TransportError) as error:
            wire.decode_body(picture(raw), "image", "", self.labkey)
        self.assertEqual(error.exception.code, "provider_echo")
        self.assertNotIn(self.labkey, repr(vars(error.exception)))

    def test_chat_and_usage(self):
        data = dict(choices=[dict(message=dict(role="assistant", content="输出"),
                                  finish_reason="stop")],
                    usage=dict(total_tokens=10, prompt_tokens=-1, completion_tokens=True,
                               input_tokens=2**53, extra=self.labkey,
                               output_tokens_details=dict(text_tokens=4, other=9)))
        result = wire.decode_body(json_bytes(data), "text", "", self.labkey)
        self.assertEqual(result, {"text": "输出", "usage": {"total_tokens": 10,
                                                        "output_tokens_details": {"text_tokens": 4}}})
        self.assertIsNone(wire.safe_id(self.labkey, self.labkey))
        self.assertIsNone(wire.safe_id("id_" + self.labkey.upper(), self.labkey))
        self.assertIsNone(wire.safe_id("bad\nid", self.labkey))
        for content in (self.labkey, "Bearer " + self.fake, None, [], "", "\x00", "x" * 32001):
            data["choices"][0]["message"]["content"] = content
            with self.assertRaises(t.TransportError) as error:
                wire.decode_body(json_bytes(data), "text", "", self.labkey)
            self.assertNotIn(self.labkey, repr(vars(error.exception)))


def _check(test, message):
    if not test:
        raise AssertionError(message)


def _portable():
    """One private pipes exchange with the lab controller. Never print body or key."""
    cfg = json.loads(sys.stdin.buffer.read())
    ca = Path(cfg["ca"])
    base = t.normalize_base(cfg["base"], ca=ca)
    t.check_key(cfg["key"], ca=ca)
    kind = cfg["kind"]
    scenario = cfg["scenario"]
    opts = {"size": "1536x1024", "quality": "medium"}
    if kind == "text":
        opts = {"system": SYSTEM}
    elif kind == "edit":
        refs = [synthetic(), synthetic("teal")]
        opts.update(size="1024x1536", refs=refs[::-1] if scenario == "reversed" else refs)
    elif scenario == "minimal":
        opts = {}
    elif scenario == "square":
        opts["size"] = "1024x1024"
    obj = t.prepare(base, kind, MODEL, PROMPT, ca=ca, **opts)
    gate = []
    final = []
    stop = PermissionError("withdrawn")

    def gate_check():
        gate.append(True)
        if scenario == "withdrawn":
            raise stop

    @contextmanager
    def final_gate():
        _check(gate == [True] and not final, "incorrect approval ordering")
        final.append("check")
        if scenario == "final_stop":
            raise t.TransportError("gate_stopped", "模拟发送前复核未通过。")
        yield
        final.append("written")

    out = dict(digest=obj["digest"], python=sys.version.split()[0], pillow=PIL_VERSION,
               ssl=ssl.OPENSSL_VERSION, portable=Path(sys.executable).resolve().is_relative_to(PRODUCT.parent))
    started = time.monotonic()
    try:
        result = t.submit(obj, cfg["key"], ca=ca, before_send=gate_check, final_gate=final_gate,
                          timeout=0.25 if scenario == "timeout" else 15)
        out.update(state="success", requestId=result["requestId"], usage=result["usage"])
        if kind == "text":
            out.update(text_sha256=sha(result["text"].encode("utf-8")))
        else:
            out.update(image_sha256=sha(result["raw"]), format=result["format"],
                       rgb=result["image"].mode, size=list(result["image"].size))
    except t.TransportError as exc:
        out.update(vars(exc))
    except PermissionError as exc:
        _check(exc is stop, "caller exception replaced")
        out.update(state="unsent", code="gate_blocked")
    out.update(elapsed_ms=round((time.monotonic() - started) * 1000), before_send=len(gate), final_gate=final)
    data = json_bytes(out)
    _check(cfg["key"].encode() not in data, "credential in sanitized receipt")
    sys.stdout.buffer.write(data)


def _lab():
    from provider_lab import Lab

    cli = argparse.ArgumentParser()
    cli.add_argument("--lab", action="store_true")
    cli.add_argument("--temp", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--port", type=int, default=0)
    args = cli.parse_args()
    temp, out = args.temp.resolve(), args.out.resolve()
    if out.exists() or temp.exists():
        cli.error("choose two new paths")
    if out in temp.parents or temp in out.parents or temp == out:
        cli.error("choose two separate directories")
    runtime = PRODUCT.parent / ".local" / "atelier-v2" / "runtime" / "python" / "python.exe"
    _check(runtime.is_file(), "portable Python missing")
    cases = [
        ("minimal", "image", "success"), ("bad_ca", "image", "unsent"), ("withdrawn", "image", "unsent"),
        ("final_stop", "image", "unsent"),
        ("square", "image", "success"), ("ok", "image", "success"),
        ("ok", "edit", "success"), ("reversed", "edit", "success"),
        ("text_json", "text", "success"), ("text_raw", "text", "success"),
        ("text_inject", "text", "success"), ("echo_header", "image", "success"),
        ("rgba", "image", "success"), ("jpeg", "image", "success"), ("chunked", "image", "success")
    ]
    cases += [(m, "text", "unknown") for m in ("text_empty", "text_long", "text_null", "text_cut", "echo_success")]
    cases += [(m, "image", "rejected") for m in ("400", "401", "403", "404", "413", "429", "echo")]
    cases += [(m, "image", "unknown") for m in (
        "408", "500", "502", "503", "drop", "truncate", "bad_json", "empty", "bad_b64", "bad_image",
        "oversize", "multiple", "url", "redirect", "wrong_size", "truncated_image", "animated", "huge_body",
        "html", "bad_mime", "echo_success", "no_length", "timeout")]
    env = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "WINDIR")}
    env.update(TMP=str(temp), TEMP=str(temp))
    receipts = []
    out.mkdir(parents=True)
    with Lab(temp, out / "peer", args.port) as lab:
        for name, kind, expected in cases:
            mode = "ok" if name in ("minimal", "bad_ca", "withdrawn", "final_stop", "square",
                                    "reversed", "timeout") else name
            lab.set(mode, 1 if name == "timeout" else 0)
            before = lab.counts()["received"]
            req = dict(key=lab.key, ca=str(lab.bad_ca if name == "bad_ca" else lab.ca),
                       base=lab.base, kind=kind, scenario=name)
            child = subprocess.run([str(runtime), "-I", "-B", "-X", "utf8", str(HERE), "--portable"],
                                   env=env, cwd=temp, input=json_bytes(req), capture_output=True, timeout=25,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            _check(child.returncode == 0, f"portable client failed in {name}")
            receipt = json.loads(child.stdout)
            _check(receipt["portable"], "not the product interpreter")
            added = lab.counts()["received"] - before
            receipt.update(scenario=name, kind=kind, expected=expected, received_delta=added,
                           peer_seq=before + 1 if added else None)
            receipts.append(receipt)
            print(name, kind, receipt["state"], receipt.get("code", ""), added, flush=True)
            _check(receipt["state"] == expected, f"unexpected result in {name}")
            _check(receipt["before_send"] == int(name != "bad_ca"), "wrong send callback count")
            phases = ["check"] if name == "final_stop" else [] if expected == "unsent" else ["check", "written"]
            _check(receipt["final_gate"] == phases, "unexpected final approval phases")
            _check(added == int(expected != "unsent"), "unexpected number of supplier submissions")
            if not added:
                continue
            row = lab.rows()[-1]
            _check(row["auth"] and row["model"] == MODEL and row["prompt"] == PROMPT, "changed wire content")
            if kind == "edit":
                hashes = [sha(synthetic()), sha(synthetic("teal"))]
                _check(row["refs"] == (hashes[::-1] if name == "reversed" else hashes), "wrong edit order")
            if kind == "text":
                _check(row["messages"][0] == {"role": "system", "content": SYSTEM}, "system prompt changed")
            if name == "minimal":
                _check(row["fields"] == ["model", "n", "prompt"], "extra wire fields")
            if expected == "success":
                request_id = None if name == "echo_header" else row["request_id"]
                _check(receipt["requestId"] == request_id, "wrong request ID or echo")
                if kind == "text":
                    _check(receipt["text_sha256"] == sha(row["text"].encode("utf-8")), "wrong text digest")
                else:
                    _check(receipt["image_sha256"] == row["image_sha256"], "wrong image digest")
                    _check(receipt["rgb"] == "RGB", "missing RGB conversion")
                    _check(receipt["format"] == ("JPEG" if name == "jpeg" else "PNG"), "wrong image format")
            if name == "timeout":
                _check(receipt["code"] == "provider_timeout" and receipt["elapsed_ms"] < 900,
                       "time budget not enforced")
        counts = lab.counts()
        _check(not counts["queries"] and not counts["downloads"] and not counts["unknown"],
               "unexpected destination")
        report = dict(protocol="loopback HTTPS synthetic", production_network_calls=0,
                      tests=len(receipts), counts=counts, results=receipts,
                      source_sha256={p.name: sha(p.read_bytes()) for p in
                                     (HERE, Path(t.__file__), Path(wire.__file__))})
        encoded = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
        _check(lab.key.encode() not in encoded, "credential in report")
        (out / "connection.json").write_bytes(encoded)
    print("PASS", len(receipts), counts)


if __name__ == "__main__":
    if sys.argv[1:] == ["--portable"]:
        _portable()
    elif "--lab" in sys.argv:
        sys.path.insert(0, str(HERE.parent))
        _lab()
    else:
        unittest.main()
