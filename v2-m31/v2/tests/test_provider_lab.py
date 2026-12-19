"""Independent self-test of provider_lab, never uses Atelier or remote services."""

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import socket
import ssl
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from provider_lab import Lab


def require(condition, test):
    if not condition:
        raise AssertionError(test)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def tls_for(ca):
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.verify_flags |= ssl.VERIFY_X509_STRICT
    tls.load_verify_locations(cafile=str(ca))
    return tls


def post(lab, body, *, key=None, endpoint="/lab/v1/images/generations", mime="application/json"):
    tls = tls_for(lab.ca)
    connection = http.client.HTTPSConnection("127.0.0.1", lab.port, context=tls, timeout=5)
    try:
        connection.request("POST", endpoint, body, {
            "Content-Type": mime,
            "Authorization": "Bearer " + (lab.key if key is None else key),
        })
        response = connection.getresponse()
        return response.status, response.read(), response.getheader("x-request-id")
    finally:
        connection.close()


def decode(data):
    return base64.b64decode(json.loads(data)["data"][0]["b64_json"], validate=True)


def check_denial(lab, ca, name):
    tls = tls_for(ca)
    with socket.create_connection(("127.0.0.1", lab.port), timeout=5) as s:
        try:
            with tls.wrap_socket(s, server_hostname=name):
                raise AssertionError("TLS verification accepted an unexpected certificate")
        except ssl.SSLCertVerificationError as error:
            return error.verify_code


def multipart(images, prompt):
    boundary = "test-reference-atelier"
    fields = {"model": "image-test", "prompt": prompt, "n": "1", "size": "1024x1536"}
    parts = []
    for name, text in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{text}\r\n'.encode())
    for i, image in enumerate(images):
        parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="image[]"; '
                      f'filename="ref{i}.png"\r\nContent-Type: image/png\r\n\r\n').encode() + image + b"\r\n")
    return b"".join(parts) + f"--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def exercise(temp, out, port):
    from PIL import Image
    import PIL
    import cryptography

    report = {"scope": "Peer, independent host client; no product and no real provider",
              "python": sys.version.split()[0], "pillow": PIL.__version__,
              "cryptography": cryptography.__version__, "ssl": ssl.OPENSSL_VERSION}
    prompt = "测试色样“合成图”\n" + "青色与浅黄色矩形在画面下方排列，符号各异。" * 8
    body = json.dumps(dict(model="lab-painter", prompt=prompt, quality="medium", size="1536x1024", n=1),
                      ensure_ascii=False).encode()
    with Lab(temp=temp / "cert", out=out / "peer", port=port) as lab:
        require(os.getpid() != lab.pid, "requires a separate process")
        require(not (lab.temp / "once.pem").exists(), "ephemeral signing material must be absent")
        keys = [lab.key]
        status, data, rid = post(lab, body)
        image = decode(data)
        row = lab.rows()[-1]
        require(status == 200 and rid == row["request_id"], "response id")
        require(row["auth"] and row["accepted"] and row["body_sha256"] == sha(body), "request")
        require(row["prompt"] == prompt and row["quality"] == "medium", "unicode prompt")
        require(row["image_sha256"] == sha(image) and (lab.out / row["image"]).read_bytes() == image, "original bytes")
        with Image.open(io.BytesIO(image)) as picture:
            picture.load()
            require(picture.size == (1536, 1024) and picture.format == "PNG", "landscape")
        before = lab.counts()
        require(before["received"] == before["generations"] == before["accepted"] == 1, "positive control")
        report["tls_untrusted_verify_code"] = check_denial(lab, lab.bad_ca, "127.0.0.1")
        report["tls_hostname_mismatch_verify_code"] = check_denial(lab, lab.ca, "localhost")
        require(lab.counts() == before, "rejected TLS must not deliver HTTP")
        report["tls_denials_received"] = lab.counts()["received"] - before["received"]
        keys.append(lab.rotate())
        require(post(lab, body, key=keys[0])[0] == 401 and not lab.rows()[-1]["auth"], "revoked key")
        require(post(lab, body, endpoint="/wrong/route")[0] == 404, "wrong prefix")
        incompatible = json.dumps(dict(model="lab-painter", prompt=prompt, response_format="url")).encode()
        require(post(lab, incompatible)[0] == 400, "legacy field")
        require(lab.counts()["accepted"] == 1, "counter must distinguish acceptance")
        lab.set(mode="echo")
        status, data, _ = post(lab, body)
        require(status == 401 and lab.key.encode() in data, "credential-reflecting error fixture")
        lab.set(mode="echo_header")
        _, _, rid = post(lab, body)
        require(lab.key in rid, "credential-reflecting header fixture")
        for mode in ("401", "429", "500", "redirect"):
            lab.set(mode)
            require(post(lab, body)[0] == (307 if mode == "redirect" else int(mode)), mode)
        for mode, exception in (("drop", http.client.RemoteDisconnected), ("truncate", http.client.IncompleteRead)):
            lab.set(mode)
            try:
                post(lab, body)
            except exception:
                continue
            raise AssertionError(mode)
        for mode in ("chunked", "no_length"):
            lab.set(mode)
            status, data, _ = post(lab, body)
            require(status == 200 and sha(decode(data)) == lab.rows()[-1]["image_sha256"], mode)
        lab.set(mode="text_json")
        message = dict(model="lab-writer", messages=[dict(role="system", content="只输出构图草稿"),
                                                   dict(role="user", content="测试色样")])
        _, data, _ = post(lab, json.dumps(message).encode(), endpoint="/lab/v1/chat/completions")
        rewrite = json.loads(json.loads(data)["choices"][0]["message"]["content"])["prompt"]
        require(lab.rows()[-1]["marker"] in rewrite, "fresh text marker")
        lab.set()
        second = decode(post(lab, body)[1])
        require(second != image, "fresh image on identical input")
        order = [image, second]
        for images in (order, order[::-1]):
            multipart_body, mime = multipart(images, rewrite)
            status, data, _ = post(lab, multipart_body, mime=mime, endpoint="/lab/v1/images/edits")
            latest = lab.rows()[-1]
            require(status == 200 and latest["prompt"] == rewrite and
                    latest["refs"] == [sha(d) for d in images], "ordered reference bytes and rewrite")
            with Image.open(io.BytesIO(decode(data))) as picture:
                picture.load()
                require(picture.size == (1024, 1536), "portrait")
        received = lab.counts()["received"]
        lab.set(delay=.45)
        with ThreadPoolExecutor(max_workers=1) as executor:
            work = executor.submit(post, lab, body)
            earlier = lab.wait(received + 1)[-1]
            require(earlier["accepted"] and not work.done(), "accepted before delayed response")
            lab.set(mode="429")
            require(post(lab, body)[0] == 429 and work.result()[0] == 200, "pinned response during reconfigure")
        deadline = time.monotonic() + 5
        while any("elapsed_ms" not in r for r in lab.rows()) and time.monotonic() < deadline:
            time.sleep(.01)
        require(lab.rows()[-2]["elapsed_ms"] >= 450, "measured delay")
        report["counts"] = lab.counts()
    disk = json.loads((lab.out / "requests.json").read_text(encoding="utf-8"))
    require(lab.rows() == disk and lab.counts() == json.loads((lab.out / "counts.json").read_text()), "disk ledger")
    events = [json.loads(line) for line in (lab.out / "events.jsonl").read_bytes().splitlines()]
    require(len(events) == 2 * len(disk) and len({r["marker"] for r in disk}) == len(disk), "durable receipts")
    require(lab._child.poll() == 0, "peer cleanup")
    for root in (lab.temp, lab.out):
        for file in root.rglob("*"):
            if file.is_file():
                content = file.read_bytes()
                require(all(k.encode() not in content for k in keys), "synthetic auth in receipt")
                require(b"PRIVATE KEY" not in content, "unexpected private key")
    report.update(status="passed", auth_and_key_scan="passed", child_exit=0)
    (out / "self-check.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--temp", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    exercise(args.temp, args.out, args.port)
