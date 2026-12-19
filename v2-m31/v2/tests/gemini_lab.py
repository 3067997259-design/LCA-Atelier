"""Standalone loopback Gemini and OpenAI HTTPS peer. Synthetic requests only.

Uses the historical test lab's TLS bootstrap, pipe protocol and OpenAI oracle.
No application imports or shared production serialization, routing or validation.
The receipts contain synthetic input, hashes, response markers and auth status,
never values from authentication headers. The child process is stopped at exit.
"""
from __future__ import annotations

import base64
import hmac
import io
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import provider_lab as old  # noqa: E402

PREFIX = "/lab/v1beta"
MODEL = "gemini-3.1-flash-image"
OLD_MODEL = "gemini-2.5-flash-image"
TEXT_MODEL = "gemini-3.5-flash"
MODEL_PATH = re.compile(PREFIX + r"/models/([A-Za-z0-9][A-Za-z0-9._-]{0,255}):generateContent")
MODES = old.MODES | set("""
    mixed thought thought_only filtered no_candidates no_parts only_text
    multi_candidates mime_mismatch blocked bad_finish bad_role thought_text
    duplicate_field response_key bad_refusal thought_final wrong_area webp
    echo_blob echo_mixed compound_part invalid_thought json_error
    dir_empty dir_malformed dir_duplicate dir_one dir_many dir_loop dir_echo
    dir_bad_token dir_wrong_method dir_junk dir_host dir_duplicate_page dir_oversize
    ratio_landscape ratio_portrait ratio_missing ratio_type ratio_extra ratio_invalid ratio_empty
""".split())

# Representative output sizes transcribed independently from the Google image
# guide's 3.1 Flash Image and Gemini 2.5 Flash Image tables, checked 2026-12-17.
FLASH = {"1:1": (1024, 1024), "2:3": (848, 1264), "3:2": (1264, 848),
         "3:4": (896, 1200), "4:3": (1200, 896), "4:5": (928, 1152),
         "5:4": (1152, 928), "9:16": (768, 1376), "16:9": (1376, 768), "21:9": (1584, 672)}
LEGACY = {"1:1": (1024, 1024), "2:3": (832, 1248), "3:2": (1248, 832),
          "3:4": (864, 1184), "4:3": (1184, 864), "4:5": (896, 1152),
          "5:4": (1152, 896), "9:16": (768, 1344), "16:9": (1344, 768), "21:9": (1536, 672)}
HIDDEN = "HIDDEN-GEMINI-THOUGHT-TEST"


class Lab(old.Lab):
    """Same control surface as provider_lab.Lab. Default endpoint is Google."""

    def __enter__(self):
        if self._child is not None:
            raise RuntimeError("lab already started")
        if self.temp == self.out or self.temp in self.out.parents or self.out in self.temp.parents:
            raise ValueError("separate temporary and receipt directories required")
        for folder in (self.temp, self.out):
            folder.mkdir(parents=True, exist_ok=True)
            if any(folder.iterdir()):
                raise ValueError("lab requires fresh empty directories")
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "LOCALAPPDATA", "APPDATA", "USERPROFILE")
               if k in os.environ}
        env.update(TEMP=str(self.temp), TMP=str(self.temp))
        self._child = subprocess.Popen(
            [sys.executable, "-B", "-P", "-X", "utf8", str(Path(__file__).resolve()), "--serve"],
            cwd=self.temp, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.pid = self._child.pid
        try:
            self.port = self._send("init", port=self.port, temp=str(self.temp), out=str(self.out), key=self.key)
            self.base = f"https://127.0.0.1:{self.port}{PREFIX}"
            self.openai_base = f"https://127.0.0.1:{self.port}{old.PREFIX}"
            return self
        except BaseException:
            self._close()
            raise

    def set(self, mode="ok", delay=0):
        mode = str(mode)
        if mode not in MODES or not 0 <= delay <= 3600:
            raise ValueError("unknown mode or delay")
        self._send("set", mode=mode, delay=delay)


def _expect(ok):
    if not ok:
        raise ValueError("bad request")


def _parts(fields):
    _expect(type(fields) is dict and not set(fields) - {"parts", "role"})
    _expect(type(fields["parts"]) is list and len(fields["parts"]) > 0)
    return fields["parts"]


def _text(part):
    _expect(type(part) is dict and set(part) == {"text"})
    _expect(type(part["text"]) is str and part["text"].strip())
    return part["text"]


def _native(model, content_type, body):
    from PIL import Image

    def distinct(items):
        _expect(len(dict(items)) == len(items))
        return dict(items)

    _expect(content_type.partition(";")[0].strip().lower() == "application/json")
    obj = json.loads(body.decode("utf-8"), object_pairs_hook=distinct)
    _expect(type(obj) is dict and not set(obj) - {"contents", "generationConfig", "systemInstruction"})
    _expect(type(obj["contents"]) is list and len(obj["contents"]) == 1)
    user = obj["contents"][0]
    parts = _parts(user)
    _expect(user.get("role", "user") == "user")
    prompt = _text(parts[0])
    config = obj.get("generationConfig", {})
    _expect(type(config) is dict and not set(config) - {"responseModalities", "imageConfig"})
    modes = config.get("responseModalities", ["TEXT"])
    _expect(modes in (["IMAGE"], ["TEXT", "IMAGE"], ["TEXT"]))
    image = "IMAGE" in modes
    _expect(not (model in (MODEL, OLD_MODEL) and not image))
    _expect(not (model == TEXT_MODEL and image))
    aspect, level, dims, system = None, None, None, None
    refs, purposes = [], []
    if image:
        _expect("systemInstruction" not in obj)
        opts = config.get("imageConfig", {})
        _expect(type(opts) is dict and not set(opts) - {"imageSize", "aspectRatio"})
        if "aspectRatio" in opts:
            aspect = opts["aspectRatio"]
            _expect(aspect in FLASH)
        if "imageSize" in opts:
            level = opts["imageSize"]
            _expect(level in ("1K", "2K") and model != OLD_MODEL)
        w, h = (LEGACY if model == OLD_MODEL else FLASH)[aspect or "1:1"]
        scale = 2 if level == "2K" else 1
        dims = f"{w * scale}x{h * scale}"
        _expect(len(parts) <= 9 and len(parts) % 2)
        for i in range(1, len(parts), 2):
            purposes.append(_text(parts[i]))
            _expect(set(parts[i + 1]) == {"inlineData"})
            data = parts[i + 1]["inlineData"]
            _expect(set(data) == {"mimeType", "data"} and data["mimeType"] == "image/png")
            raw = base64.b64decode(data["data"], validate=True)
            _expect(len(raw) <= 16 * 1024**2)
            with Image.open(io.BytesIO(raw), formats=("PNG",)) as im:
                _expect(max(im.size) <= 3200 and im.n_frames == 1)
                im.load()
            refs.append(old._digest(raw))
    else:
        _expect(len(parts) == 1 and "imageConfig" not in config)
        if "systemInstruction" in obj:
            system = "\n".join(map(_text, _parts(obj["systemInstruction"])))
    return dict(action=("edits" if refs else "generations") if image else "chat",
                model=model, prompt=prompt, system=system, size=dims, image_size=level, aspect_ratio=aspect,
                refs=refs, purposes=purposes, config=config, fields=sorted(obj), part_count=len(parts))


def _catalog(query):
    args = parse_qs(query, strict_parsing=True, keep_blank_values=True)
    _expect(not set(args) - {"pageSize", "pageToken"})
    _expect(args["pageSize"] == ["100"])
    token = args.get("pageToken", [""])
    _expect(len(token) == 1 and token[0] in ("", "cursor-2", "cursor-3", "cursor-4"))
    return dict(page=int(token[0][-1:]) if token[0] else 1, page_size=100)


def _directory(row, key):
    page, mode = row["page"], row["mode"]

    def record(model):
        return dict(name="models/" + model, version="001", displayName="Local catalog " + model,
                    inputTokenLimit=17001, outputTokenLimit=4159,
                    supportedGenerationMethods=["generateContent", "countTokens"])

    item = record(MODEL if page == 1 else OLD_MODEL if page == 2 else TEXT_MODEL)
    result = {"models": [item]}
    if (page < 2 and mode != "dir_one") or mode == "dir_many":
        result["nextPageToken"] = f"cursor-{page+1}"
    if mode == "dir_loop":
        result["nextPageToken"] = "cursor-2"
    if mode == "dir_empty":
        return {"models": []}
    if mode == "dir_malformed":
        return {"models": "invalid"}
    if mode == "dir_junk":
        return {"models": [record("../abnormal")]}
    if mode == "dir_duplicate":
        return {"models": [item, dict(item, inputTokenLimit=1)]}
    if mode == "dir_duplicate_page" and page == 2:
        return {"models": [record(MODEL)]}
    if mode == "dir_oversize":
        return {"models": [record(f"m-{i}") for i in range(101)]}
    if mode == "dir_echo":
        item["displayName"] = key
    if mode == "dir_wrong_method":
        item["supportedGenerationMethods"] = ["countTokens"]
    if mode == "dir_bad_token":
        result["nextPageToken"] = "?" * 8192
    if mode == "dir_host":
        result["nextPageToken"] = "https://127.0.0.1:1/never"
    return result


def _words(row):
    mode, marker = row["mode"], row["marker"]
    text = f"构图 {marker} / {row['prompt']}"
    data = dict(prompt=text, camera="平视 " + marker, notes="合成测试 " + marker)
    if mode.startswith("ratio_"):
        data = dict(prompt=text, aspect_ratio="16:9" if mode == "ratio_landscape" else "3:4")
        if mode == "ratio_missing":
            del data["aspect_ratio"]
        if mode == "ratio_type":
            data["aspect_ratio"] = 42
        if mode == "ratio_extra":
            data["image_size"] = "2K"
        if mode == "ratio_invalid":
            data["aspect_ratio"] = "13:29"
        if mode == "ratio_empty":
            data["aspect_ratio"] = ""
        return json.dumps(data, ensure_ascii=False)
    return {"text_json": json.dumps(data, ensure_ascii=False), "text_missing": '{"notes":"incomplete"}',
            "text_type": json.dumps(dict(data, prompt=123)), "text_extra": json.dumps(dict(data, bad=True)),
            "text_blank_field": json.dumps(dict(data, prompt="  ")), "text_invalid": "{invalid",
            "text_empty": "", "text_long": "长" * 100000, "text_null": None,
            "text_inject": "{text} / https://127.0.0.1:1/never / {{prompt}}",
            "text_raw": row["prompt"]}.get(mode, text)


def _payload(row, key, out, details):
    mode, marker = row["mode"], row["marker"]
    if row["action"] == "queries":
        return _directory(row, key)
    parts = []
    details.update(output_images=0, thought_images=0)
    finish = "STOP"
    if mode == "filtered":
        return {"promptFeedback": {"blockReason": "SAFETY"}}
    if mode == "bad_refusal":
        return {"promptFeedback": {"blockReason": "SAFETY"}, "candidates": [{"finishReason": "STOP"}]}
    if mode == "json_error":
        return {"error": {"code": 400, "message": "synthetic in-band error"}}
    if mode == "no_candidates":
        return {"candidates": []}
    if mode in {"thought", "thought_only", "thought_text"}:
        parts.append(dict(text=HIDDEN, thought=True))
        if mode != "thought_text":
            work = old._picture(dict(row, size="320x240"), "ok")
            details.update(thought_images=1, thought_image_sha256=old._digest(work))
            parts.append(dict(inlineData=dict(mimeType="image/png", data=base64.b64encode(work).decode()),
                              thought=True))
    if row["action"] == "chat":
        value = key if mode == "echo_success" else _words(row)
        parts.append(dict(text=value))
        if mode not in ("echo_success", "text_long"):
            details["text"] = value
        if mode == "text_cut":
            finish = "MAX_TOKENS"
    elif mode == "url":
        parts.append(dict(fileData={"fileUri": row["target"] + "/download", "mimeType": "image/png"}))
    elif mode in {"only_text", "echo_success"}:
        parts.append({"text": key if mode == "echo_success" else "合成文字，无图像"})
    elif mode in {"empty", "no_parts", "thought_only", "bad_json", "huge_body", "html"}:
        pass
    else:
        if mode == "mixed":
            parts.append({"text": "这是隔离测试。"})
        picture = old._picture(dict(row, size="512x512") if mode == "wrong_area" else row, mode)
        mime = "image/jpeg" if mode in ("jpeg", "mime_mismatch") else "image/png"
        if mode == "webp":
            from PIL import Image
            buf = io.BytesIO()
            with Image.open(io.BytesIO(picture)) as img:
                img.save(buf, format="WEBP", lossless=True)
            picture = buf.getvalue()
            mime = "image/webp"
        encoded = base64.b64encode(picture).decode("ascii")
        if mode == "bad_b64":
            encoded = "*not-base64*"
        elif mode == "bad_image":
            encoded = base64.b64encode(b"not an image").decode()
        elif mode == "echo_blob":
            # Deliberate synthetic reflection, never persisted as an artifact.
            encoded = base64.b64encode(picture + key.encode()).decode()
        else:
            name = f"{row['seq']:04}-{marker}." + {"jpeg": "jpg", "webp": "webp"}.get(mode, "png")
            (out / name).write_bytes(picture)
            details.update(image=name, image_sha256=old._digest(picture), image_bytes=len(picture))
        parts.append(dict(inlineData=dict(mimeType=mime, data=encoded), thoughtSignature="U1lOVEhFVElD"))
        if mode == "thought_final":
            parts.append(dict(text=HIDDEN, thought=True))
        if mode == "echo_mixed":
            parts.append(dict(text=key))
        if mode == "compound_part":
            parts[-1]["text"] = "invalid union"
        if mode == "invalid_thought":
            parts[-1]["thought"] = "true"
        if mode == "multiple":
            parts.append(dict(parts[-1]))
        if mode == "mixed":
            parts.append({"text": "本机回执。"})
        if mode == "blocked":
            finish = "IMAGE_SAFETY"
        elif mode == "bad_finish":
            finish = "MAX_TOKENS"
        details["output_images"] = 2 if mode in ("multiple", "multi_candidates") else 1
    candidate = dict(content=dict(role="user" if mode == "bad_role" else "model", parts=parts),
                     finishReason=finish, index=0)
    candidates = [candidate]
    if mode == "multi_candidates":
        candidates.append(dict(candidate, index=1))
    return dict(candidates=candidates, modelVersion=row["model"],
                responseId=key if mode == "response_key" else "gem_" + marker,
                usageMetadata=dict(promptTokenCount=19, candidatesTokenCount=20, totalTokenCount=39))


class _GemHandler(old._Handler):
    def do_POST(self):
        if self.path in old.ENDPOINTS:
            if self.headers.get_all("x-goog-api-key"):
                # A protocol leak is an authentication error even with a valid Bearer.
                del self.headers["Authorization"]
            super().do_POST()
            return
        peer = self.server
        start = time.monotonic()
        result = 200
        try:
            length = int(self.headers.get("Content-Length", "0"))
            _expect(0 <= length <= 32 * 1024**2 and not self.headers.get("Transfer-Encoding"))
            body = self.rfile.read(length)
            _expect(len(body) == length)
        except (OSError, ValueError):
            body, result = b"", 413
        headers = self.headers.get_all("x-goog-api-key", [])
        auth_value = headers[0] if len(headers) == 1 else ""
        url = urlsplit(self.path)
        match = MODEL_PATH.fullmatch(url.path)
        path = url.path if match or url.path == PREFIX + "/models" else "[unknown]"
        action = "queries" if path == PREFIX + "/models" else "unknown"
        fields = {}
        if result == 200:
            try:
                _expect(not url.scheme and not url.netloc and not url.fragment)
                if action == "queries":
                    _expect(self.command == "GET" and not body)
                    fields = _catalog(url.query)
                elif match:
                    _expect(self.command == "POST" and not url.query)
                    fields = _native(match[1], self.headers.get("Content-Type", ""), body)
                else:
                    result = 404
            except (ValueError, KeyError, TypeError, OSError, AttributeError, RecursionError):
                result = 400
        with peer.lock:
            mode, delay = peer.mode, peer.delay
            auth = (not self.headers.get_all("Authorization")
                    and hmac.compare_digest(auth_value.encode(), peer.key.encode()))
            if not auth:
                result = 401
            secret = (re.search(r"lab-[a-fA-F0-9]{32}", self.path + json.dumps(fields))
                      or peer.key.encode() in body)
            if secret:
                path, fields, result = "[credential]", {}, 400
            if result == 200 and (mode.isdigit() or mode == "echo"):
                result = int(mode) if mode.isdigit() else 401
            marker = secrets.token_hex(6).upper()
            row = dict(seq=len(peer.rows) + 1, received_utc=old._utc(), method=self.command,
                       target=peer.native, path=path, auth=auth, auth_type="x-goog-api-key",
                       action=action, mode=mode, delay=delay, model=None, prompt=None,
                       size=None, refs=[], quality=None, image_sha256=None, marker=marker,
                       body_sha256=old._digest(body) if body and not secret else None, body_bytes=len(body),
                       request_id="req_" + marker, accepted=result == 200, status="received")
            row.update(fields)
            peer.rows.append(row)
            peer.append("received", row)
        details = {}
        try:
            if peer.stopping.wait(delay):
                details["status"] = "stopped"
            elif mode == "drop" and result == 200:
                details["status"] = "dropped"
                self.close_connection = True
            else:
                self._gem_response(row, result, auth_value if auth else "", details)
        except OSError:
            details["status"] = "disconnected"
        except Exception:
            details["status"] = "lab_error"
        finally:
            with peer.lock:
                row.update(details, completed_utc=old._utc(), elapsed_ms=round((time.monotonic() - start) * 1000))
                peer.append("completed", row)

    do_GET = do_POST

    def _gem_response(self, row, result, key, details):
        mode = row["mode"]
        if result != 200:
            payload = dict(error=dict(code=result, message=key if mode == "echo" else "synthetic rejection",
                                      status="INVALID_ARGUMENT"))
        elif mode == "redirect":
            result, payload = 307, {}
        else:
            payload = _payload(row, key, self.server.out, details)
        data = old._wire(payload)
        if result == 200:
            data = {"bad_json": b'{"candidates":', "html": b"<html>error</html>"}.get(mode, data)
            if mode == "duplicate_field":
                data = b'{"candidates":[],' + data[1:]
        length = len(data) + int(mode == "truncate")
        if mode == "huge_body":
            length = 256 * 1024 * 1024
        details.update(status=result, response_bytes=len(data), response_type=mode)
        if "usageMetadata" in payload:
            details["synthetic_usage"] = payload["usageMetadata"]
        if key.encode() not in data and mode != "echo_blob":
            details["response_sha256"] = old._digest(data)
        with self.server.lock:
            row.update(details)
        self.send_response(result)
        self.send_header("Content-Type", "text/html" if mode in {"html", "bad_mime"} else "application/json")
        if mode == "chunked":
            self.send_header("Transfer-Encoding", "chunked")
        elif mode != "no_length":
            self.send_header("Content-Length", str(length))
        self.send_header("x-request-id", key if mode == "echo_header" else row["request_id"])
        self.send_header("Connection", "close")
        if result == 307:
            self.send_header("Location", self.server.native + "/download")
        if result == 429:
            self.send_header("Retry-After", "1")
        self.end_headers()
        if mode == "chunked":
            self.wfile.write(("%x\r\n" % len(data)).encode() + data + b"\r\n0\r\n\r\n")
        else:
            self.wfile.write(data)
        self.close_connection = True


class _GemPeer(old._Peer):
    def __init__(self, cfg):
        super().__init__(cfg)
        self.RequestHandlerClass = _GemHandler
        self.native = f"https://127.0.0.1:{self.server_port}{PREFIX}"

    def append(self, phase, row):
        if row["target"] == self.base:
            row.setdefault("auth_type", "Bearer")
            if phase == "completed":
                row["response_type"] = row["mode"]
                row["output_images"] = (2 if row["mode"] == "multiple" else 1) if row.get("image") else 0
        super().append(phase, row)

    def server_close(self):
        super().server_close()
        # A stop can race a controlled slow response. Let active handlers log
        # their terminal state after the pipe thread has set the stop event.
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            with self.lock:
                if all("completed_utc" in r for r in self.rows):
                    return
            time.sleep(.01)

    def finish_report(self):
        super().finish_report()
        file = self.out / "peer.json"
        info = json.loads(file.read_bytes())
        info.update(protocol="local-gemini-openai-https", base=self.native, other_base=self.base,
                    source_sha256=old._digest(Path(__file__).read_bytes()), shared_sha256=info["source_sha256"])
        file.write_bytes(old._wire(info))


if __name__ == "__main__" and sys.argv[1:] == ["--serve"]:
    old._Peer = _GemPeer
    old._serve()
