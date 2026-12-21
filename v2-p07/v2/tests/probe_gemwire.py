"""Exercise the independent Gemini peer directly. No product code or account."""
from __future__ import annotations

import argparse
import base64
import hashlib
import http.client
from io import BytesIO
import json
from pathlib import Path
import secrets
import ssl
import sys

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gemini_lab import Lab, MODEL, OLD_MODEL, TEXT_MODEL, PREFIX  # noqa: E402


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def exercise(temp, out):
    temp, out = Path(temp).resolve(), Path(out).resolve()
    for path in (temp, out):
        path.mkdir(parents=True, exist_ok=False)
    with Lab(temp / "lab", out / "peer") as lab:
        tls = ssl.create_default_context(cafile=str(lab.ca))
        key = lab.key
        assert key.startswith("lab-")
        path = PREFIX + "/models/" + MODEL + ":generateContent"

        def send(body, expected=200, target=path, *, openai=False, ca=tls):
            conn = http.client.HTTPSConnection("127.0.0.1", lab.port, timeout=10, context=ca)
            headers = {"Authorization": "Bearer " + key} if openai else {"x-goog-api-key": key}
            data = None
            if body is not None:
                data = json.dumps(body).encode()
                headers["Content-Type"] = "application/json"
            try:
                conn.request("POST" if body is not None else "GET", target, data, headers)
                reply = conn.getresponse()
                raw = reply.read()
                assert reply.status == expected, (reply.status, expected, target)
                return json.loads(raw)
            finally:
                conn.close()

        user = dict(role="user", parts=[dict(text="合成画面 " + secrets.token_hex(6))])
        config = dict(responseModalities=["IMAGE"], imageConfig=dict(aspectRatio="16:9", imageSize="1K"))
        picture = dict(contents=[user], generationConfig=config)
        try:
            send(picture, ca=ssl.create_default_context(cafile=str(lab.bad_ca)))
        except ssl.SSLCertVerificationError:
            pass
        else:
            raise AssertionError("Wrong certificate accepted")
        assert not lab.rows()
        send(picture, 401, openai=True)
        send(dict(picture, quality="high"), 400)
        send(picture, 400, PREFIX + "/models/" + OLD_MODEL + ":generateContent")
        send(picture, 400, path + "?unwanted=on")
        send(None, 400, PREFIX + "/models?pageSize=100&pageToken=alien")
        pages = send(None, target=PREFIX + "/models?pageSize=100")
        assert pages["models"][0]["name"] == "models/" + MODEL
        page2 = send(None, target=PREFIX + "/models?pageSize=100&pageToken=" + pages["nextPageToken"])
        assert page2["models"][0]["name"] == "models/" + OLD_MODEL
        shot = send(picture)["candidates"][0]["content"]["parts"][0]["inlineData"]
        raw = base64.b64decode(shot["data"])
        assert Image.open(BytesIO(raw)).size == (1376, 768)
        assert digest(raw) == lab.rows()[-1]["image_sha256"]
        lab.set("thought")
        turns = send(picture)["candidates"][0]["content"]["parts"]
        assert len(turns) == 3 and turns[1]["thought"] is True and "thought" not in turns[2]
        assert digest(base64.b64decode(turns[2]["inlineData"]["data"])) == lab.rows()[-1]["image_sha256"]
        lab.set("mixed")
        edit = dict(contents=[dict(parts=user["parts"] + [dict(text="使用参考图"), dict(inlineData=shot)])],
                    generationConfig=config)
        send(edit)
        assert lab.rows()[-1]["refs"] == [digest(raw)]
        lab.set("ratio_portrait")
        reply = send(dict(contents=[user], systemInstruction=dict(parts=[dict(text="改写")])),
                     target=PREFIX + "/models/" + TEXT_MODEL + ":generateContent")
        msg = json.loads(reply["candidates"][0]["content"]["parts"][0]["text"])
        assert msg["aspect_ratio"] == "3:4" and lab.rows()[-1]["marker"] in msg["prompt"]
        lab.set()
        send(dict(model="sample", prompt="OpenAI synthetic", n=1), target="/lab/v1/images/generations", openai=True)
        assert lab.counts()["received"] == 12 and lab.counts()["accepted"] == 7
        assert len({x["marker"] for x in lab.rows()}) == len(lab.rows())
    assert not any(key.encode(codec) in f.read_bytes() for f in out.rglob("*") if f.is_file()
                   for codec in ["ascii", "utf-16-le", "utf-16-be"])
    result = dict(ok=True, component="independent peer self-test", production=False, badCertificateReceipts=0,
                  directControlRequests=lab.counts()["received"], keyLeaks=0, liveCalls=0)
    (out / "selftest.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    print(json.dumps(result))


if __name__ == "__main__":
    assert not sys.flags.optimize
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--temp", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    exercise(args.temp, args.out)
