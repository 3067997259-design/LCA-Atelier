"""Offline Gemini wire checks plus opt-in loopback HTTPS verification.

Run without flags using the product's Python. For --lab the controller needs
host Python with Pillow + cryptography. The wire client still runs in the
portable interpreter and receives temporary credentials only over a pipe.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
import hashlib
from io import BytesIO
import json
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

from PIL import Image
from PIL.PngImagePlugin import PngInfo

HERE = Path(__file__).resolve()
PRODUCT = HERE.parents[1]
sys.path.insert(0, str(PRODUCT))
from atelier2 import gemini as g, transport as t, wire_formats as wire  # noqa: E402

HOST = "https://generativelanguage.googleapis.com"
BASE = HOST + "/v1beta"
MODEL = "gemini-3.1-flash-image"
TEXT_MODEL = "gemini-3.5-flash"
INPUT = '窗台上两只“纸鹤”，右边是深蓝色。\n看见书脊上的 "图 2" 与反斜杠 \\ 。' * 5
SYSTEM = "请把要求改写成一段中文。"
USAGE = {"promptTokenCount": 1, "totalTokenCount": 19, "candidatesTokenCount": 18}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def image(width=36, height=24, fmt="PNG", color="gold", **options):
    out = BytesIO()
    Image.new("RGB", (width, height), color).save(out, format=fmt, **options)
    return out.getvalue()


def inline(raw, mime="image/png"):
    return dict(inlineData=dict(mimeType=mime, data=base64.b64encode(raw).decode("ascii")))


def candidate(*parts, finish="STOP", role="model"):
    return dict(content=dict(parts=parts, role=role), finishReason=finish)


def output(*parts, **options):
    return dump(dict(candidates=[candidate(*parts, **options)], responseId="abc_5678", usageMetadata=USAGE))


class Offline(unittest.TestCase):
    def setUp(self):
        for name in ("socket", "getaddrinfo", "create_connection"):
            guard = patch.object(socket, name, side_effect=AssertionError("network forbidden in offline tests"))
            guard.start()
            self.addCleanup(guard.stop)
        self.fake = "synthetic-" + secrets.token_hex(20)
        self.labkey = "lab-" + secrets.token_hex(16)

    def test_endpoints(self):
        for base in (HOST, HOST + "/", BASE + "/", BASE):
            self.assertEqual(t.normalize_base(base, protocol=g.PROTOCOL), BASE)
        gateway = "https://proxy.example/team/v1beta"
        self.assertEqual(t.normalize_base(gateway, protocol=g.PROTOCOL), gateway)
        for name in (MODEL, "models/" + MODEL):
            self.assertEqual(t.normalize_model(name, g.PROTOCOL), MODEL)
            for kind in ("text", "image", "edit"):
                self.assertEqual(t.target(BASE, kind, name, g.PROTOCOL), BASE + "/models/" + MODEL + ":generateContent")
        self.assertEqual(t.target(BASE, "catalog", protocol=g.PROTOCOL), BASE + "/models")
        self.assertEqual(t.target(gateway, "image", MODEL, g.PROTOCOL),
                         gateway + "/models/" + MODEL + ":generateContent")
        self.assertEqual(t.target(HOST + "/v1", "image", "models/a/b"), HOST + "/v1/images/generations")

    def test_invalid_base_or_model(self):
        self.assertEqual(t.normalize_base(HOST + "/v1", protocol=g.PROTOCOL), HOST + "/v1")
        for weird in (BASE + "/models", HOST + "/v1/v1beta", BASE + "/v1beta", BASE + "/openai",
                      BASE + "/models/x:generateContent", "https://127.0.0.1:9876/v1beta", BASE + "#", BASE + "?key=123",
                      "https://a.example/" + self.labkey + "/v1beta", "https://a.example/%2e/v1beta", "http://a.example"):
            with self.assertRaises(t.TransportError):
                t.normalize_base(weird, protocol=g.PROTOCOL)
        for name in ("", "...", "..", "models/", "models/models/a", "a/b", "/a", "models/a%2f", "a#x", "a:b", "a..",
                     "a?b", "x:generateContent", "http://other.example", self.labkey, "AIza" + "Q" * 35, "AQ." + "b" * 36,
                     "a%20", "a\n", " a", "a "*5, "中文", "a" * 257, "a\\b", "a.", None, 24, [], {}):
            with self.assertRaises(t.TransportError):
                t.prepare(BASE, "image", name, INPUT, protocol=g.PROTOCOL)
        with self.assertRaises(t.TransportError):
            t.prepare(BASE, "image", MODEL, INPUT, protocol="invalid")
        with self.assertRaises(t.TransportError):
            t.normalize_base(BASE, protocol=g.PROTOCOL, ca=Path("lab.pem"))

    def test_minimal(self):
        obj = t.prepare(HOST, "image", MODEL, INPUT, protocol=g.PROTOCOL)
        equivalent = t.prepare(BASE, "image", "models/" + MODEL, INPUT, protocol=g.PROTOCOL)
        self.assertEqual(obj, equivalent)
        mime, raw = wire.encode_body(obj)
        self.assertEqual(mime, "application/json")
        self.assertEqual(len(raw), obj["bodyBytes"])
        self.assertEqual(len(raw), g.request_bytes(INPUT))
        self.assertEqual(json.loads(raw), {"contents": [{"role": "user", "parts": [{"text": INPUT}]}],
                                           "generationConfig": {"responseModalities": ["IMAGE"]}})
        self.assertEqual(obj["url"], BASE + "/models/" + MODEL + ":generateContent")
        text = t.prepare(HOST, "text", TEXT_MODEL, INPUT, protocol=g.PROTOCOL, system=SYSTEM)
        msg = wire.encode_body(text)[1]
        self.assertEqual(json.loads(msg), {"contents": [{"role": "user", "parts": [{"text": INPUT}]}],
                                           "systemInstruction": {"parts": [{"text": SYSTEM}]}})
        self.assertEqual(len(msg), g.request_bytes(INPUT, kind="text", system=SYSTEM))
        minimal = t.prepare(HOST, "text", TEXT_MODEL, "abc", protocol=g.PROTOCOL)
        self.assertEqual(set(json.loads(wire.encode_body(minimal)[1])), {"contents"})

    def test_references(self):
        a, b = image(), image(fmt="PNG", color="teal")

        def prepared(images=(a, b), purposes=("actor", "wide"), ratio="9:16"):
            return t.prepare(BASE, "edit", MODEL, INPUT, protocol=g.PROTOCOL, refs=images,
                             purposes=purposes, aspect_ratio=ratio, image_size="2K")
        obj = prepared()
        for alternative in (prepared((b, a)), prepared(purposes=("style", "close")), prepared(ratio="1:1")):
            self.assertNotEqual(obj["digest"], alternative["digest"])
        body = wire.encode_body(obj)[1]
        self.assertEqual(len(body), obj["bodyBytes"])
        fields = json.loads(body)
        self.assertEqual(fields["generationConfig"]["imageConfig"], {"aspectRatio": "9:16", "imageSize": "2K"})
        self.assertEqual(fields["contents"][0]["parts"], [{"text": INPUT}, {"text": "参考图 1（人物）"}, inline(a),
                                                          {"text": "参考图 2（场景全景）"}, inline(b)])
        for images, purposes in (((b,), ()), ((a, b), ("actor",)), ((a,), ("private/path",)),
                                 ((a,) * 9, ("actor",) * 9), ((a,), ([],)), (("a.png",), ("actor",)),
                                 ((image(fmt="JPEG"),), ("actor",)), ((a[:-2],), ("actor",))):
            with self.assertRaises(t.TransportError):
                prepared(images, purposes)

    def test_body_bounds(self):
        for size in (0, -1, True, 24_000_000, wire.MAX_IMAGE + 1, 10**12):
            with self.assertRaises(t.TransportError):
                g.request_bytes(INPUT, kind="edit", lengths=(size,), purposes=("actor",))
        with self.assertRaises(t.TransportError):
            g.request_bytes(INPUT, kind="edit", lengths=(15_000_000, 9_000_000), purposes=("actor", "style"))
        self.assertLess(g.request_bytes(INPUT, kind="edit", lengths=(23_999_000,), purposes=("actor",)),
                        g.MAX_REQUEST_BYTES)
        self.assertEqual(g.request_bytes("🟦" * 32000) - g.request_bytes("a" * 32000), 3 * 32000)
        for bad in (dict(size="auto"), dict(quality="high"), dict(system=SYSTEM), dict(aspect_ratio="0:1"),
                    dict(image_size="4/K"), dict(image_size="2K", aspect_ratio="21/9"), dict(refs=[image()])):
            with self.assertRaises(t.TransportError):
                t.prepare(HOST, "image", MODEL, INPUT, protocol=g.PROTOCOL, **bad)
        with self.assertRaises(t.TransportError):
            t.prepare(HOST, "text", TEXT_MODEL, INPUT, protocol=g.PROTOCOL, image_size="1K")
        with self.assertRaises(t.TransportError):
            t.prepare("https://a.example", "image", "image", INPUT, aspect_ratio="1:1")

    def test_revalidation_and_key_taint(self):
        valid = t.prepare(BASE, "image", MODEL, INPUT, protocol=g.PROTOCOL, aspect_ratio="3:4")
        for change in (dict(protocol=t.OPENAI), dict(model="x"), dict(aspect_ratio="1:1"), dict(purposes=["actor"]),
                       dict(bodyBytes=99), dict(digest="0"*64), dict(url=BASE + "/models/x"), dict(new=True)):
            with self.assertRaises(t.TransportError):
                t.submit(dict(valid, **change), self.fake)
        for key in (self.labkey, self.fake):
            with self.assertRaises(t.TransportError):
                t.submit(t.prepare(BASE, "image", MODEL, key, protocol=g.PROTOCOL), key)
        with self.assertRaises(t.TransportError):
            t.list_models(BASE, self.labkey)
        with self.assertRaises(t.TransportError):
            t.list_models(BASE, self.fake, ca=Path("demo.pem"))
        for options in (dict(pages=0), dict(pages=4), dict(pages=True), dict(timeout=601), dict(timeout=0),
                        dict(protocol="invalid"), dict(timeout=float("nan"))):
            with self.assertRaises(t.TransportError):
                t.list_models(BASE, self.fake, **options)

    def test_single_final_image_only(self):
        work = [dict(text=self.fake, thought=True), dict(inline(image()), thought=True)]
        for fmt in ("PNG", "JPEG", "WEBP"):
            raw = image(fmt=fmt)
            reply = output(*work, {"text": "说明"}, dict(inline(raw, "image/" + fmt.lower()),
                           thoughtSignature="hidden"), {"text": "检查结束"})
            result = g.decode_body(reply, "image", self.fake, aspect_ratio="3:2")
            self.assertEqual(result["raw"], raw)
            self.assertEqual(result["images"], 1)
            self.assertEqual(result["usage"], USAGE)
            self.assertEqual(result["requestId"], "abc_5678")
            self.assertNotIn("text", result)
            self.assertNotIn(self.fake, repr(result))
            self.assertNotIn("hidden", repr(result))
        answer = g.decode_body(output(*work, dict(text="第一"), dict(text="句")), "text", self.fake)
        self.assertEqual(answer["text"], "第一句")
        self.assertEqual(answer["images"], 0)
        self.assertNotIn(self.fake, repr(answer))

    def test_project_dimensions(self):
        for w, h, ratio in ((864, 1184, "3:4"), (1184, 864, "4:3"), (1344, 768, "16:9"),
                            (896, 1152, "4:5"), (1536, 672, "21:9")):
            g.decode_body(output(inline(image(w, h))), "image", self.fake, aspect_ratio=ratio, image_size="1K")
        raw = output(inline(image()))
        # M25 returns the real dimensions and annotates ratio drift. Delivery has a separate 3200px cap.
        self.assertIn("dimensionNote", g.decode_body(raw, "image", self.fake, aspect_ratio="1:1"))
        for ratio, size in (("3:2", "2K"), ("", "1K")):
            self.assertEqual(g.decode_body(raw, "image", self.fake, aspect_ratio=ratio, image_size=size)["image"].size,
                             (36, 24))

    def test_protocol_refusals(self):
        p = inline(image())
        bad = (output(p, p), output(dict(text="纯文字")), output(dict(p, thought=True)), output(),
               output(dict(p, thought="false")), output(dict(p, text="歧义")), output(p, role="user"),
               output(dict(fileData=dict(fileUri="https://example.invalid/picture"))), output(p, finish="SAFETY"),
               output(p, finish="MAX_TOKENS"), output(p, finish=None), output(dict(functionCall={})),
               output(inline(image()[:-1])), output(inline(b"html")), output(inline(image(), "image/jpeg")),
               output(dict(inlineData=dict(data="A==="))), output(dict(inlineData=[])),
               output(dict(inlineData=dict(data="!!!!", mimeType="image/png"))), output(inline(image(4353, 1))),
               dump(dict(candidates=[candidate(p), candidate(p)])), dump(dict(promptFeedback=dict(blockReason="SAFETY"))),
               dump(dict(candidates=[])), dump(dict(error=dict(message=self.fake))), b'{"x":1,"x":2}',
               b'{"x":NaN}', b"\xff", b"[" + b"1," * 65537 + b"0]")
        for data in bad:
            with self.assertRaises(t.TransportError) as err:
                g.decode_body(data, "image", self.fake)
            self.assertEqual(err.exception.state, "unknown")
            self.assertNotIn(self.fake, repr(vars(err.exception)))
        with self.assertRaises(t.TransportError) as multiple:
            g.decode_body(output(p, p), "image", self.fake)
        self.assertEqual(multiple.exception.images, 2)
        self.assertEqual(multiple.exception.usage, USAGE)

    def test_sensitive_body_and_metadata(self):
        info = PngInfo()
        info.add_text("Comment", self.fake, zip=True)
        for data, kind in ((output(inline(image(pnginfo=info))), "image"),
                           (output(dict(text=self.fake[:4]), dict(text=self.fake[4:])), "text"),
                           (output(dict(text=self.fake), inline(image())), "image")):
            with self.assertRaises(t.TransportError) as err:
                g.decode_body(data, kind, self.fake)
            self.assertEqual(err.exception.code, "provider_echo")
            self.assertNotIn(self.fake, repr(vars(err.exception)))
        safe = g.decode_body(dump(dict(candidates=[candidate(dict(text="好"))], responseId=self.fake,
                                       usageMetadata=dict(totalTokenCount=1, promptTokenCount=True,
                                                          candidatesTokenCount=-9, extra=self.fake))),
                             "text", self.fake)
        self.assertIsNone(safe["requestId"])
        self.assertEqual(safe["usage"], {"totalTokenCount": 1})
        self.assertNotIn(self.fake, repr(safe))

    def test_model_directory(self):
        item = dict(name="models/" + MODEL, version="001", displayName="图像", inputTokenLimit=200,
                    outputTokenLimit=80, supportedGenerationMethods=["generateContent"])
        rows, token = g.decode_page(dump(dict(models=[dict(item, description="ignored")], nextPageToken="A/+=")),
                                    self.fake)
        self.assertEqual(rows, [dict(item, modelId=MODEL)])
        self.assertEqual(token, "A/+=")
        self.assertEqual(g.decode_page(b"{}", self.fake), ([], ""))
        bad = [dict(models=malformed) for malformed in (True, {}, [item]*101)]
        bad += [dict(data=[]), dict(content="not a models response")]
        bad += [dict(nextPageToken=v) for v in ("https://bad.example", "?x=1", self.fake, "q"*2049, [])]
        # A mixed gateway directory may contain unrelated entries. Skip bad rows and strip bad fields.
        self.assertEqual(g.decode_page(dump(dict(models=[None, {}, item])), self.fake)[0], [dict(item, modelId=MODEL)])
        for changes in (
            dict(name="models/x/y"), dict(name=MODEL), dict(displayName=self.fake), dict(version=2),
            dict(inputTokenLimit=-1), dict(outputTokenLimit=True), dict(supportedGenerationMethods="generateContent"),
            dict(supportedGenerationMethods=["<a>"]), dict(supportedGenerationMethods=[self.fake])):
            rows, _ = g.decode_page(dump(dict(models=[dict(item, **changes)])), self.fake)
            self.assertNotIn(self.fake, repr(rows))
            for field, invalid in changes.items():
                self.assertTrue(all(row.get(field) != invalid for row in rows))
        for payload in bad:
            with self.assertRaises(t.TransportError) as err:
                g.decode_page(dump(payload), self.fake)
            self.assertNotIn(self.fake, repr(vars(err.exception)))


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def portable():
    """Read synthetic test credentials via a local pipe and send one command."""
    cfg = json.loads(sys.stdin.buffer.read())
    key = cfg["key"]
    ca = Path(cfg["ca"])
    t.check_key(key, ca=ca)
    base = t.normalize_base(cfg["base"], protocol=g.PROTOCOL, ca=ca)
    result = dict(checks=0, gates=0, writes=0,
                  portable=Path(sys.executable).resolve().is_relative_to(PRODUCT.parent))
    name, kind = cfg["name"], cfg["kind"]

    def before():
        result["checks"] += 1
        if name == "withdrawn":
            raise t.TransportError("withdrawn", "本地撤销")

    @contextmanager
    def gate():
        result["gates"] += 1
        if name == "stopped" or (name == "dir_cancel" and result["gates"] == 2):
            raise t.TransportError("stopped", "本地取消")
        yield
        result["writes"] += 1

    args = dict(ca=ca, timeout=.25 if name in ("timeout", "dir_timeout") else 15,
                before_send=before, final_gate=gate)
    started = time.monotonic()
    try:
        if kind == "catalog":
            pages = 1 if name == "dir_cap" else 3
            values = t.list_models(base, key, pages=pages, **args)
            result.update(state="success", **values)
        else:
            params = dict(protocol=g.PROTOCOL, ca=ca)
            model = MODEL
            if kind == "text":
                model = TEXT_MODEL
                params.update(system=SYSTEM)
            elif name == "legacy":
                model = "gemini-2.5-flash-image"
                params.update(aspect_ratio="3:4")
            elif name != "minimal":
                params.update(aspect_ratio="16:9", image_size="1K")
            if kind == "edit":
                refs = (image(), image(color="blue"))
                params.update(refs=refs if name != "reversed" else refs[::-1], purposes=("actor", "wide"))
            if name == "portrait":
                params.update(aspect_ratio="3:4", image_size="2K")
            if name == "square":
                params.update(aspect_ratio="1:1", image_size="1K")
            obj = t.prepare(base, kind, model, INPUT, **params)
            result.update(bodyBytes=obj["bodyBytes"], bodyHash=sha(wire.encode_body(obj)[1]))
            response = t.submit(obj, key, **args)
            result.update(state="success", requestId=response["requestId"], usage=response["usage"],
                          images=response["images"])
            if kind == "text":
                result["textHash"] = sha(response["text"].encode("utf8"))
            else:
                result.update(pixels=list(response["image"].size), imageHash=sha(response["raw"]))
    except t.TransportError as error:
        result.update(vars(error))
    result["elapsedMs"] = round((time.monotonic() - started) * 1000)
    encoded = dump(result)
    require(key.encode() not in encoded, "unsafe sanitized receipt")
    sys.stdout.buffer.write(encoded)


def scenarios():
    yield "bad_ca", "image", "unsent", 0
    yield "withdrawn", "image", "unsent", 0
    yield "stopped", "image", "unsent", 0
    for name in ("minimal", "square", "portrait", "legacy", "mixed", "thought", "rgba", "jpeg", "echo_header",
                 "response_key"):
        yield name, "image", "success", 1
    for name in ("first", "reversed"):
        yield name, "edit", "success", 1
    for name in ("text_json", "thought_text", "ratio_portrait"):
        yield name, "text", "success", 1
    for name in ("text_empty", "text_cut", "text_long", "text_null", "echo_success"):
        yield name, "text", "unknown", 1
    for name in ("400", "401", "403", "404", "413", "429", "echo"):
        yield name, "image", "rejected", 1
    for name in ("thought_only", "filtered", "no_candidates", "no_parts", "only_text", "multi_candidates",
                 "mime_mismatch", "blocked", "bad_finish", "bad_role", "duplicate_field", "empty", "bad_b64",
                 "bad_image", "oversize", "multiple", "url", "redirect", "wrong_size", "truncated_image",
                 "animated", "huge_body", "html", "bad_mime", "echo_success", "timeout", "drop", "truncate",
                 "bad_json", "408", "500", "502", "503"):
        yield name, "image", "unknown", 1
    for name, delta in (("dir_cap", 1), ("dir_one", 1), ("dir_many", 3), ("dir_empty", 1), ("dir_wrong_method", 2)):
        yield name, "catalog", "success", delta
    yield "dir_cancel", "catalog", "unsent", 1
    yield "dir_loop", "catalog", "unknown", 2
    for name in ("dir_malformed", "dir_duplicate", "dir_junk", "dir_echo", "dir_bad_token", "dir_host",
                 "dir_timeout", "redirect"):
        yield name, "catalog", "unknown", 1
    yield "403", "catalog", "rejected", 1


def lab_run():
    sys.path.insert(0, str(HERE.parent))
    from gemini_lab import Lab, MODES

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--lab", action="store_true", required=True)
    ap.add_argument("--temp", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--port", type=int, default=0)
    args = ap.parse_args()
    temp, out = args.temp.resolve(), args.out.resolve()
    if temp.exists() or out.exists() or temp == out or temp in out.parents or out in temp.parents:
        ap.error("choose two separate fresh paths")
    runtime = PRODUCT.parent / ".local" / "atelier-v2" / "runtime" / "python" / "python.exe"
    require(runtime.is_file(), "missing portable Python")
    report = dict(result="synthetic HTTPS", liveCalls=0, source={q.name: sha(q.read_bytes()) for q in
                  (HERE, Path(t.__file__), Path(g.__file__), Path(wire.__file__))}, cases=[])
    with Lab(temp, out / "peer", args.port) as lab:
        key = lab.key
        for name, kind, expected, delta in scenarios():
            label = kind + "/" + name
            lab.set(name if name in MODES else "ok", 1 if name in ("timeout", "dir_timeout") else 0)
            before = lab.counts()["received"]
            request = dict(kind=kind, name=name, key=key, base=lab.base,
                           ca=str(lab.bad_ca if name == "bad_ca" else lab.ca))
            proc = subprocess.run([str(runtime), "-I", "-B", "-X", "utf8", str(HERE), "--portable"],
                                  cwd=temp, input=dump(request), capture_output=True, timeout=30,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            require(proc.returncode == 0, label + " child failed")
            result = json.loads(proc.stdout)
            rows = lab.rows()[before:]
            print(label, result["state"], result.get("code", ""), len(rows), flush=True)
            require(result["portable"], "client must use product Python")
            require(result["state"] == expected, label + " outcome")
            require(result["writes"] == len(rows) == delta, label + " write count")
            require(result["checks"] == result["gates"] + (name == "withdrawn"), label + " preflight")
            require(result["gates"] == delta + (name in ("stopped", "dir_cancel")), label + " gate count")
            require(all(row["auth"] and row["auth_type"] == "x-goog-api-key" for row in rows), label + " auth")
            if kind == "catalog":
                require(all(q["method"] == "GET" and q["action"] == "queries" and q["body_bytes"] == 0
                            for q in rows), label + " metadata only")
                if expected == "success":
                    require(result["pages"] == delta, label + " pagination")
                    require(result["truncated"] == (name in ("dir_many", "dir_cap")), label + " page cap")
                    require(len(result["models"]) == (0 if name == "dir_empty" else delta), label + " catalog")
            elif rows:
                row = rows[0]
                require(row["method"] == "POST" and row["prompt"] == INPUT, label + " format")
                require(result["bodyHash"] == row["body_sha256"] and result["bodyBytes"] == row["body_bytes"],
                        label + " body mismatch")
                if kind == "edit":
                    refs = [sha(image()), sha(image(color="blue"))]
                    require(row["refs"] == (refs if name == "first" else refs[::-1]), label + " reference order")
                    require(row["purposes"] == ["参考图 1（人物）", "参考图 2（场景全景）"], label + " labels")
                if name in ("multi_candidates", "multiple"):
                    require(result["images"] == 2 and result["usage"]["totalTokenCount"] == 39,
                            label + " nonconforming output accounting")
                if expected == "success":
                    require(result["usage"]["totalTokenCount"] == 39, label + " usage")
                    require(result["requestId"] == ("gem_" + row["marker"] if name != "response_key"
                                                    else row["request_id"]), label + " request id")
                    if kind == "text":
                        require(result["textHash"] == sha(row["text"].encode("utf8")) and row["system"] == SYSTEM,
                                label + " text")
                    else:
                        require(result["imageHash"] == row["image_sha256"] and result["images"] == 1,
                                label + " delivered image")
            result.update(scenario=name, kind=kind, expected=expected, received_delta=delta,
                          receipts=[q["seq"] for q in rows])
            report["cases"].append(result)
        report["counts"] = lab.counts()
        require(not report["counts"]["unknown"] and not report["counts"]["downloads"], "unexpected request")
    (out / "transport.json").write_bytes(dump(report))
    require(not any(key.encode(enc) in f.read_bytes() for f in out.rglob("*") if f.is_file()
                    for enc in ("ascii", "utf-16-le", "utf-16-be")), "credential in evidence")
    print("PASS", len(report["cases"]), report["counts"])


if __name__ == "__main__":
    if sys.argv[1:] == ["--portable"]:
        portable()
    elif "--lab" in sys.argv:
        lab_run()
    else:
        unittest.main()
