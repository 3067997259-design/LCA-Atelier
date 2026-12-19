"""Black-box public API acceptance. Requires a *separate* published test workspace.

The only credentials used belong to the regular caller. No connection to the
service database or execution internals. This script counts HTTP receipts.
The operator must correlate its one accepted ID with a separate execution count.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time

# Reuse only the independent client's Windows credential reader, loopback proof
# and byte validators. Send the negative cases directly, bypassing CLI checks.
SPEC = importlib.util.spec_from_file_location("caller", Path(__file__).resolve().parents[1] / "render.py")
caller = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(caller)
N = 20
URL = "/v1/renders"


def check(condition, description):
    if not condition:
        raise AssertionError(description)


def encoded(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


class Probe:
    def __init__(self, home, out, key, expectation):
        self.port, self._token = caller.render_identity(home)
        self.key = key
        self.expectation = expectation
        self.out = out
        self.start = time.perf_counter_ns()
        self.barrier = threading.Barrier(N, timeout=12)
        self.lock = threading.Lock()
        self.body = {
            "request": "天色将晚，坐在海岸的灯塔下读信 " + secrets.token_hex(4),
            "context": {"place": "coast", "encounter": 2},
            "workflow": "lca-scene",
        }
        self.report = {
            "ok": False, "scope": "HTTP black box; verify actual execution count independently",
            "port": self.port, "participants": N, "key": key, "body": self.body,
            "request_sha256": hashlib.sha256(encoded(self.body)).hexdigest(),
            "requests": [], "negative_checks": [],
        }

    def us(self):
        return (time.perf_counter_ns() - self.start) // 1000

    def request(self, label, path, *, data=None, key=None, caller_key="valid", cross_site=False, race=False):
        deadline = time.monotonic() + 30
        conn = caller.authenticated_connection(self.port, self._token, deadline)
        try:
            headers = {"Connection": "close"}
            if caller_key == "valid":
                headers["Authorization"] = b"Bearer " + self._token
            elif caller_key == "wrong":
                headers["Authorization"] = "Bearer " + secrets.token_hex(24)
            if key is not None:
                headers["Idempotency-Key"] = key
            if data is not None:
                headers["Content-Type"] = "application/json"
            if cross_site:
                headers["Origin"] = "https://untrusted.invalid"
            if race:
                self.barrier.wait()
            sent = self.us()
            method = "GET" if data is None else "POST"
            conn.request(method, path, data, headers)
            status, mime, payload = caller.read_response(conn, deadline, image=path.endswith("/image"))
            returned = self.us()
        finally:
            conn.close()
        row = {"case": label, "method": method, "path": path, "http": status,
               "sent_us": sent, "received_us": returned, "bytes": len(payload)}
        packet = None
        if mime == "application/json" and status in (200, 202):
            packet = caller.json_object(payload)
            for field, pattern in (("id", "[0-9a-f]{32}"), ("release", "V[0-9]+"),
                                   ("state", "queued|running|failed|delivered|unknown|rejected")):
                value = packet.get(field)
                if isinstance(value, str) and re.fullmatch(pattern, value):
                    row[field] = value
        with self.lock:
            self.report["requests"].append(row)
        return status, mime, packet, payload

    def raced_post(self, index):
        status, _, job, _ = self.request(f"race-{index:02d}", URL, data=encoded(self.body),
                                         key=self.key, race=True)
        check(status in (200, 202) and job, f"并发提交 {index} 返回 HTTP {status}")
        caller.check_job(job, {})
        return status, job

    def exercise(self):
        with ThreadPoolExecutor(max_workers=N) as workers:
            replies = list(workers.map(self.raced_post, range(N)))
        created = [job for status, job in replies if status == 202]
        self.report["accepted"] = len(created)
        self.report["distinct_runs"] = len({job["id"] for _, job in replies})
        cohort = self.report["requests"]
        first_reply = min(r["received_us"] for r in cohort)
        self.report["simultaneous_posts"] = sum(r["sent_us"] < first_reply for r in cohort)
        check(len(created) == 1, "并发提交必须只有一笔 202")
        check(self.report["simultaneous_posts"] > 1, "并发请求未实际重叠")
        job = created[0]
        job_id, release = job["id"], job["release"]
        self.report.update(id=job_id, release=release)
        expected = {"id": job_id, "release": release}
        for _, reply in replies:
            caller.check_job(reply, expected.copy())
        if self.expectation:
            check(release == self.expectation, "未命中预期发布版")
        path = f"{URL}/{job_id}"
        end = time.monotonic() + 90
        while True:
            status, _, job, _ = self.request("status", path)
            check(status == 200 and job, "查单失败")
            caller.check_job(job, expected.copy())
            if job["state"] not in ("queued", "running"):
                break
            check(time.monotonic() < end, "等待交付超时，不再提交")
            time.sleep(0.2)
        check(job["state"] == "delivered", "此验收需可直接交图的发布版")
        self.report["image"] = {}
        original = None
        for label in ("original", "reclaim"):
            if label == "reclaim":
                same = {"context": {"encounter": 2, "place": "coast"},
                        "workflow": "lca-scene", "request": self.body["request"]}
                status, _, old, _ = self.request("same-reordered", URL, key=self.key,
                                                  data=json.dumps(same, indent=2).encode("ascii"))
                check(status == 200 and old, "同键同义 JSON 复领应返回 200")
                caller.check_job(old, expected.copy())
                check(old["state"] == "delivered", "旧单意外进入待处理状态")
            status, mime, _, png = self.request(label, path + "/image")
            check(status == 200 and mime == "image/png", "未取到 PNG")
            self.report["image"][label] = caller.verify_png(job, png)
            (self.out / (label + ".png")).write_bytes(png)
            if original is not None:
                check(png == original, "两次领图字节不一致")
            original = png

        same = {"key": self.key, "data": encoded(self.body)}
        cases = [
            ("conflict-text", (409,), URL, {"key": self.key, "data": encoded({**self.body, "request": "另一单"})}),
            ("conflict-context", (409,), URL, {"key": self.key, "data": encoded({**self.body, "context": {}})}),
            ("post-no-auth", (401,), URL, {**same, "caller_key": "absent"}),
            ("post-wrong-auth", (401,), URL, {**same, "caller_key": "wrong"}),
            ("get-no-auth", (401,), path, {"caller_key": "absent"}),
            ("get-image-no-auth", (401,), path + "/image", {"caller_key": "absent"}),
            ("no-publish", (403,), "/api/publish", {"data": b"{}"}),
            ("cross-site", (403,), URL, {**same, "cross_site": True}),
            ("missing-key", (422,), URL, {"data": encoded(self.body)}),
            ("unknown-id", (404,), f"{URL}/{secrets.token_hex(16)}", {}),
        ]
        for label, bad_data, wanted in [
            ("blank", encoded({"request": "  "}), (422,)),
            ("too-long", encoded({"request": "一" * 8193}), (422,)),
            ("too-many-lines", encoded({"request": "一\n" * 128 + "尾"}), (422,)),
            ("duplicate-field", b'{"request":"1","request":"2"}', (422,)),
            ("internal-release", encoded({**self.body, "release": release}), (422,)),
            ("unknown-field", encoded({**self.body, "output": "other"}), (422,)),
            ("unbound-alias", encoded({**self.body, "workflow": "other"}), (403, 404, 422)),
        ]:
            cases.append((label, wanted, URL, {"key": secrets.token_hex(16), "data": bad_data}))
        for label, wanted, endpoint, options in cases:
            status, _, _, _ = self.request(label, endpoint, **options)
            self.report["negative_checks"].append({"case": label, "expected": list(wanted),
                                                   "actual": status, "ok": status in wanted})
        failures = [r["case"] for r in self.report["negative_checks"] if not r["ok"]]
        check(not failures, "以下拒绝条件与约定不符 " + ", ".join(failures))
        self.report["ok"] = True

    def save(self):
        self.report["requests"].sort(key=lambda r: r["sent_us"])
        self.report["elapsed_us"] = self.us()
        (self.out / "probe.json").write_text(json.dumps(self.report, ensure_ascii=False, indent=2) + "\n",
                                              encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="验收专用回环实例。严禁指向日常作者工作区。")
    parser.add_argument("--out-dir", required=True, help="绝对路径，必须是新目录")
    parser.add_argument("--expect-release", help="要求指定发布版，如 V1")
    args = parser.parse_args()
    if not os.getenv("ATELIER_V2_HOME"):
        parser.error("须显式指定测试用 ATELIER_V2_HOME。")
    try:
        home = caller.home_dir().resolve()
        out = caller.local_path(args.out_dir).resolve()
    except caller.Problem as exc:
        parser.error(str(exc))
    author = (caller.ROOT / "data" / "atelier-v2").resolve()
    if home.is_relative_to(author) or out.is_relative_to(author) or out.exists() or not home.is_dir():
        parser.error("拒绝日常作者空间、已有输出目录或不存在的测试目录。")
    if args.expect_release and not re.fullmatch("V[1-9][0-9]*", args.expect_release):
        parser.error("发布号格式错误。")
    key = "probe-" + secrets.token_hex(16)
    try:
        probe = Probe(home, out, key, args.expect_release)
    except caller.Problem as exc:
        parser.error(str(exc))
    out.mkdir(parents=True)
    try:
        probe.exercise()
    except Exception as err:
        # Never log headers, bodies from the server, or transport exception repr.
        reason = str(err) if isinstance(err, (AssertionError, caller.Problem)) else type(err).__name__
        probe.report["issue"] = reason
        print(f"失败　{reason}。请保留 {out} 并核对原单。", file=sys.stderr)
        return 1
    finally:
        probe.save()
    print(json.dumps({"ok": True, **{name: probe.report[name] for name in
                      ("key", "id", "release", "accepted", "distinct_runs", "simultaneous_posts")},
                      "report": str(out / "probe.json")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
