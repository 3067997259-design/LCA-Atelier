"""Independent, loopback-only dual-protocol receiver. No product imports or production wire helpers."""
from __future__ import annotations

import base64
from email import policy
from email.parser import BytesParser
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import subprocess
import sys
import threading

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_review_server import check_ports, restrict  # noqa: E402

ROLES = {"draft": (77, 111, 143), "main": (179, 94, 68), "repair": (94, 144, 117),
         "rebuild": (165, 124, 77), "fallback": (98, 105, 155)}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def certificate(temp):
    helper = Path(os.environ["P07_PWSH"])
    assert helper.is_absolute() and helper.name.casefold() == "pwsh.exe"
    process = subprocess.run(
        [str(helper), "-NoProfile", "-NonInteractive", "-File", str(Path(__file__).with_name("p07_review_tls.ps1"))],
        env={**os.environ, "P07_LAB_CHILD": "ephemeral-tls"}, capture_output=True, timeout=25,
        creationflags=subprocess.CREATE_NO_WINDOW)
    assert not process.returncode
    data = json.loads(process.stdout)
    with (temp / "peer.pem").open("x", encoding="ascii") as output:
        output.write(data["ca"])
    path = temp / "one-use.pem"
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    with path.open("x", encoding="ascii") as output:
        output.write(data["cert"] + "\n" + data["key"])
    try:
        context.load_cert_chain(str(path))
    finally:
        path.unlink()
    return context


def decode_image(data):
    with Image.open(BytesIO(data), formats=["PNG"]) as image:
        image.load()
        assert image.mode in ("RGB", "RGBA") and image.n_frames == 1
        assert not image.info.get("comment") and not image.info.get("source")
        rgb = image.convert("RGB")
        stamp = rgb.getpixel((1, 1))
        label = min(ROLES, key=lambda k: sum(abs(a-b) for a, b in zip(ROLES[k], stamp)))
        refs = {(68, 136, 102): "actor", (197, 100, 154): "face", (217, 177, 110): "wide",
                (112, 136, 201): "actor2", (145, 67, 40): "face2",
                (70, 17, 69): "hidden-observer"}
        return {"sha256": digest(data), "size": list(image.size), "bytes": len(data),
                "role": label if ROLES[label] == stamp else refs.get(stamp, "other")}


def parse_request(path, media_type, raw):
    blobs, model = [], ""
    if path == "/v1/images/edits":
        assert media_type.startswith("multipart/form-data;")
        mail = BytesParser(policy=policy.default).parsebytes(
            b"Content-Type: " + media_type.encode("ascii") + b"\r\n\r\n" + raw)
        assert mail.is_multipart() and not mail.defects
        fields = {}
        for part in mail.iter_parts():
            name = part.get_param("name", header="content-disposition")
            data = part.get_payload(decode=True)
            assert part.get_content_disposition() == "form-data" and not part.defects
            if name in ("image[]", "image"):
                assert part.get_filename() and part.get_content_type() == "image/png"
                blobs.append(data)
            else:
                assert name not in fields and not part.get_filename()
                fields[name] = data.decode("utf-8")
        assert blobs and fields.get("n", "1") == "1"
        protocol, kind, prompt, model = "openai", "edit", fields["prompt"], fields["model"]
    else:
        assert media_type.startswith("application/json")
        body = json.loads(raw)
        if path == "/v1/chat/completions":
            protocol, model = "openai", body["model"]
            content = body["messages"][-1]["content"]
            if isinstance(content, str):
                prompt, kind = content, "text"
            else:
                assert content[0]["type"] == "text"
                prompt, kind = content[0]["text"], "judge"
                for part in content[1:]:
                    prefix, data = part["image_url"]["url"].split(",", 1)
                    assert prefix == "data:image/png;base64"
                    blobs.append(base64.b64decode(data, validate=True))
        else:
            route = re.fullmatch(r"/v1beta/models/([a-zA-Z0-9._-]+):generateContent", path)
            assert route
            protocol, model = "google", route[1]
            parts = body["contents"][0]["parts"]
            prompt = parts[0]["text"]
            for part in parts[1:]:
                if "inlineData" in part:
                    assert part["inlineData"]["mimeType"] == "image/png"
                    blobs.append(base64.b64decode(part["inlineData"]["data"], validate=True))
            generate = body.get("generationConfig", {}).get("responseModalities") == ["IMAGE"]
            kind = "edit" if generate and blobs else "image" if generate else "judge" if blobs else "text"
    assert model and prompt and len(blobs) <= 14
    return protocol, kind, prompt, [decode_image(data) for data in blobs]


def inspect_order(prompt, protocol, raw, case):
    """Record only ordinal, known fixture identity, purpose and digest. Never retain body text."""
    pattern = re.compile(r"(?:附图|参考图)\s*([0-9]+)\s*[（(]([^）)\n]*)[）)](?:\s*=\s*([^；;\n]*))?")
    purposes = {"候选": "candidate", "底稿": "draft", "面部": "face", "全景": "wide", "人物": "actor"}
    subjects = {"晴汐": "one", "榛果": "two", "图书馆": "room"}

    def inspect(text):
        out = []
        for m in pattern.finditer(text):
            caption = m[2] + (m[3] or "")
            role = next((code for token, code in purposes.items() if token in m[2]), "unknown")
            identities = sorted(val for name, val in subjects.items() if name in caption)
            alias = re.search(r"(?<![a-zA-Z])([A-D])(?![a-zA-Z])", caption)
            out.append(dict(number=int(m[1]), role=role, identities=identities,
                            alias=alias[1] if alias else "", digest=digest(m[0].strip().encode())))
        return out

    inlines = []
    if protocol == "google":
        parts = json.loads(raw)["contents"][0]["parts"]
        assert len(parts) % 2 == 1
        for i in range(1, len(parts), 2):
            assert set(parts[i]) == {"text"} and set(parts[i+1]) == {"inlineData"}
            inlines.extend(inspect(parts[i]["text"]))
    return dict(labels=inspect(prompt), inlines=inlines,
                preserved=[marker in prompt for marker in case["attachmentAudit"]])


def raster(role, seed, size):
    ink = ROLES[role]
    im = Image.new("RGB", (640, 420), (248, 242, 225))
    d = ImageDraw.Draw(im)
    d.rectangle((23, 24, 339, 374), fill=(202, 183, 155))
    for i in range(5):
        y = 31 + 65*i
        for j in range(18):
            height = 36 + seed[(i+j) % len(seed)] % 19
            x = 32 + j*16 + (11 if role == "main" else 0)
            d.rectangle((x, y+55-height, x+11, y+55), fill=(ink if (i+j)%3 else (239, 221, 179)))
        d.rectangle((23, y+56, 339, y+63), fill=(136, 111, 89))
    d.ellipse((409, 81, 485, 157), fill=ink)
    d.polygon(((420, 149), (466, 153), (492, 282), (389, 285)), fill=ink)
    d.line(((422, 157), (369, 125), (323, 86)), fill=ink, width=17)
    d.line(((423, 276), (417, 364)), fill=ink, width=20)
    d.line(((454, 276), (479, 360)), fill=ink, width=20)
    d.rectangle((0, 0, 15, 15), fill=ink)
    d.rectangle((605, 388, 635, 415), fill=tuple(seed[:3]))
    if size != im.size:
        im = im.resize(size, Image.Resampling.NEAREST)
    data = BytesIO()
    im.save(data, format="PNG")
    return data.getvalue()


def verdict(case, stage, prompt):
    aliases = re.search(r"代号：([A-D](?:, [A-D])*)", prompt)
    assert aliases
    aliases = aliases[1].split(", ")
    outcome = case["outcome"]
    if stage == "fallback" and outcome == "malformed":
        return '{"scores":{"Z":99}}'
    passed = (outcome in ("main", "optional", "three", "aggregate") or outcome == stage
              or (outcome == "shelf" and "必须够第六层" not in prompt))
    unknown = outcome == "unknown"
    required = "unknown" if unknown else "pass" if passed else "fail"
    codes = {"pass": "明示动作和物件关系相符", "unknown": "手指被遮挡，无法确认",
             "fail": "动作未保持，须重排人物轮廓"}
    score = 99 if unknown or outcome == "shelf" else 92 if passed else 43
    return json.dumps({
        "scores": {al: score - i * 9 for i, al in enumerate(aliases)},
        "checks": {al: {"required": required, "optional": "unknown" if outcome == "optional" else "pass"}
                   for al in aliases},
        "reasons": {al: codes[required] + " " + case["critique"] + "-" + stage + "-" + al for al in aliases},
        "rejectAll": outcome == "reject",
    }, ensure_ascii=False)


class Receiver(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        """Only serve the dedicated directory exercise on this process's synthetic TLS endpoint."""
        lab = self.server
        try:
            assert lab.case["outcome"] == "directory" and self.client_address[0] == "127.0.0.1"
            assert lab.key not in self.path and not int(self.headers.get("Content-Length","0"))
            if self.path == "/v1/models":
                assert self.headers.get("Authorization")=="Bearer "+lab.key and not self.headers.get("x-goog-api-key")
                protocol, page = "openai", 1
                answer = {"data":[{"id":"room-editor"},{"id":"room-critic"}]}
            else:
                assert self.path in ("/v1beta/models?pageSize=100", "/v1beta/models?pageSize=100&pageToken=second")
                assert self.headers.get("x-goog-api-key")==lab.key and not self.headers.get("Authorization")
                protocol, page = "google", (2 if "pageToken" in self.path else 1)
                answer = {"models":[{"name":"models/lab-sample-"+str(page)}]}
                if page==1:
                    answer["nextPageToken"]="second"
            lab.rows.append(dict(method="GET", protocol=protocol, page=page, authOk=True, bodyBytes=0,
                                 privacyLeak=False, leakedFields=[]))
            response = json.dumps(answer).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(response)
        except Exception as error:
            lab.errors.append({"type": type(error).__name__, "line": error.__traceback__.tb_lineno})
            self.send_error(400)

    def do_POST(self):
        lab = self.server
        try:
            size = int(self.headers["Content-Length"])
            assert 0 < size <= 48 * 1024 * 1024
            raw = self.rfile.read(size)
            assert len(raw) == size and lab.key.encode() not in raw
            protocol, kind, prompt, images = parse_request(self.path, self.headers["Content-Type"], raw)
            if protocol == "google":
                assert self.headers.get("x-goog-api-key") == lab.key and not self.headers.get("Authorization")
            else:
                assert self.headers.get("Authorization") == "Bearer " + lab.key and not self.headers.get("x-goog-api-key")
            case = lab.case
            assert case and self.client_address[0] == "127.0.0.1"
            leaked = [name for name, value in zip(case["blockedFields"], case["blocked"])
                      if (value in prompt or value.encode() in raw and name != "filename")]
            if kind == "judge" and any(text in prompt for text in case.get("denyBlind", [])):
                leaked.append("forbiddenBlindContext")
            if any(image["role"] == "hidden-observer" for image in images):
                leaked.append("observerImage")
            record = dict(kind=kind, protocol=protocol, authOk=True, bodyBytes=size, bodyHash=digest(raw), images=images,
                          promptHash=digest(prompt.encode()), hasCritique=case["critique"] in prompt,
                          hasRequest=case.get("requestMark", "UNSET-MARK") in prompt,
                          hasDirector=case["director"] in prompt, case=case["id"],
                          privacyLeak=bool(leaked), leakedFields=leaked)
            if case.get("attachmentAudit"):
                record.update(order=inspect_order(prompt, protocol, raw, case))
            if kind in ("edit", "image"):
                role = next(k for k in ROLES if f"[{k}]" in prompt)
                size = (3360, 2205) if case.get("scale") and role == "fallback" else (640, 420)
                picture = raster(role, bytes.fromhex(case["seed"]), size)
                record.update(role=role, responseImage=digest(picture), outputSize=list(size))
                result = base64.b64encode(picture).decode()
                part = {"inlineData": {"mimeType": "image/png", "data": result}}
                answer = {"data": [{"b64_json": result}]}
            else:
                if kind == "judge":
                    role = images[0]["role"]
                    result = verdict(case, role, prompt)
                    if case.get("invalidProtocol") == protocol:
                        result = '{"scores":{"Z":99}}'
                        record.update(injected="invalid_alias")
                    record.update(role=role)
                    if case["id"]=="B2-two":
                        rule = prompt.split("【本席评审准则】\n",1)[1].split("\n\n",1)[0]
                        record.update(rubricHash=digest(rule.encode()))
                else:
                    result = "合成导演布局 " + case["director"] + "。建议第六层，地点和人物关系不变。"
                part = {"text": result}
                answer = {"choices": [{"message": {"role": "assistant", "content": result}, "finish_reason": "stop"}]}
            if protocol == "google":
                answer = {"candidates": [{"finishReason": "STOP", "content": {"role": "model", "parts": [part]}}]}
            index = len(lab.rows) + 1
            record.update(index=index, drop=case.get("dropAt") == index, held=case.get("holdAt") == index)
            lab.rows.append(record)
            if record["held"]:
                assert lab.gate.wait(75)
            if record["drop"]:
                self.connection.shutdown(socket.SHUT_RDWR)
                self.connection.close()
                return
            response = json.dumps(answer, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("x-request-id", "p07-" + secrets.token_hex(8))
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(response)
        except Exception as error:
            lab.errors.append({"type": type(error).__name__, "line": error.__traceback__.tb_lineno})
            self.send_error(400)


def main():
    assert os.environ.get("P07_LAB_CHILD") == "review-peer"
    tmp, port = Path(os.environ["TEMP"]).resolve(), int(os.environ["ATELIER_V2_PORT"])
    assert tmp.drive.lower() == "d:" and "review" in tmp.parts
    check_ports(port)
    guard = restrict(bind=(port+1,))
    context = certificate(tmp)
    with ThreadingHTTPServer(("127.0.0.1", port+1), Receiver) as lab:
        lab.socket = context.wrap_socket(lab.socket, server_side=True)
        lab.key = json.loads(sys.stdin.readline())["key"]
        assert re.fullmatch(r"lab-[a-f0-9]{32}", lab.key)
        lab.case = None
        lab.rows, lab.errors, lab.gate = [], [], threading.Event()
        worker = threading.Thread(target=lab.serve_forever, daemon=True)
        worker.start()
        print(json.dumps({"ready": True, "port": lab.server_port, "pid": os.getpid()}), flush=True)
        try:
            for line in sys.stdin:
                msg = json.loads(line)
                if msg["op"] == "start":
                    lab.case, lab.rows = msg["case"], []
                    lab.gate.clear()
                if msg["op"] in ("release", "stop"):
                    lab.gate.set()
                print(json.dumps(dict(rows=lab.rows, errors=lab.errors, audit=guard)), flush=True)
                if msg["op"] == "stop":
                    break
        finally:
            lab.gate.set()
            lab.shutdown()
            worker.join(5)


if __name__ == "__main__":
    main()
