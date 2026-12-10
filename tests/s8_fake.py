"""테스트용 S8 응답 서비스(테스트 모드). 실제 S8 전달 묶음(02_s8/exchange)의 요청·응답 모양을 따르는 가벼운 HTTP 서비스다.

값은 층 저항을 이은 직선 분포일 뿐 실제 엔진 계산이 아니다. ConT 쪽 연결(호출·검사·저장·재읽기·개정·오류 처리)을 시험하는 용도이며,
실제 S8 실행 증거로 쓰지 않는다. 보고에서는 '테스트용 응답'으로 적는다.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

CODE_SHA = "94a01c2d448864ce12535b59f39dc81cb327574dce1032ad07c777f2cb996339"


def _h(o: Any) -> str:
    return hashlib.sha256(json.dumps(o, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class FakeS8:
    def __init__(self):
        self.runs: dict[str, dict[str, Any]] = {}
        self.keys: dict[str, tuple[str, str]] = {}
        self.requests: list[tuple[str, str]] = []
        self.hold = False                       # True면 실행이 끝나지 않고 대기(release()로 끝낸다)
        self.mismatch_caller = False            # True면 상태·결과가 다른 caller_ref를 돌려준다
        self.bad_hash = False
        self.reject_next_429 = 0
        self.fail_reason: str | None = None
        self._lock = threading.RLock()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.port = self.srv.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def stop(self):
        self.srv.shutdown()

    def run_file_count(self) -> int:
        return len(self.runs)

    def call_count(self, method=None, path_prefix=None) -> int:
        return sum(1 for m, p in self.requests if (method is None or m == method) and (path_prefix is None or p.startswith(path_prefix)))

    def release(self, run_id: str | None = None):
        with self._lock:
            for rid, r in self.runs.items():
                if (run_id is None or rid == run_id) and r["status"] == "running":
                    self._complete(r)

    # -- 계산(직선 분포) -------------------------------------------------
    def _field(self, body: dict[str, Any]):
        spec = body["spec"]
        tA, tB = (L["thickness"]["value"] for L in spec["layers"])
        kA, kB = body["conductivity"]["A"]["value"], body["conductivity"]["B"]["value"]
        q = next(b["value"]["value"] for b in spec["boundary_conditions"] if b["kind"] == "heat_flux")
        tb = next(b["value"]["value"] for b in spec["boundary_conditions"] if b["kind"] == "temperature")
        R = body["r_area"]["value"]
        n = 16
        coords, vals = [], []
        for i in range(n + 1):
            x = tA * i / n
            coords.append(x)
            vals.append(tb + q * ((tB / kB) + R + (tA - x) / kA))
        for i in range(n + 1):
            x = tA + tB * i / n
            coords.append(x)
            vals.append(tb + q * ((tB - (x - tA)) / kB))
        return coords, vals

    def _complete(self, r: dict[str, Any]):
        if self.fail_reason:
            r.update(status="failed", reason=self.fail_reason, artifacts=[], summary=None)
            r["history"].append({"event": "failed"})
            return
        coords, vals = self._field(r["body"])
        csv = "x,T\n" + "\n".join(f"{c!r},{v!r}" for c, v in zip(coords, vals))
        sha = hashlib.sha256(csv.encode()).hexdigest()
        r.update(status="succeeded", reason=None, coords=coords, values=vals, artifacts=[{"name": "field.csv", "path": f"run_{r['run_id']}/field.csv", "sha256": sha, "bytes": len(csv)}],
                 summary={"field": "T", "unit": "K", "coord": "x", "coord_unit": "m", "n_nodes": len(vals), "provenance": {"model": "DI-08@0.2.0", "method": "테스트용 응답(직선 분포)", "input_hash": _h(r["body"]["spec"])}, "uncertainty": "not_estimated"})
        r["history"].append({"event": "succeeded"})

    def _status(self, r: dict[str, Any]) -> dict[str, Any]:
        cr = "other/ref" if self.mismatch_caller else r["body"]["caller_ref"]
        return {"run_id": r["run_id"], "release": r["body"]["release"], "code_sha256": CODE_SHA, "caller_ref": cr, "idempotency_key": r["body"]["idempotency_key"], "input_sha256": r["input_sha256"],
                "status": r["status"], "reason": r.get("reason"), "artifacts": r.get("artifacts", []), "summary": r.get("summary"), "history": r["history"], "service": "S8@test"}

    # -- HTTP ------------------------------------------------------------
    def _handler(self):
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                raw = json.dumps(obj, ensure_ascii=False).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _err(self, code, name, msg, detail=None):
                self._send(code, {"error": name, "message": msg, "detail": detail or {}})

            def _body(self):
                n = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(n).decode()) if n else {}

            def do_GET(self):
                with fake._lock:
                    fake.requests.append(("GET", self.path))
                    if self.path == "/releases":
                        return self._send(200, {"releases": [{"release": "DI-08@0.2.0", "code_sha256": CODE_SHA, "eval_status": "done"}], "service": "S8@test"})
                    parts = self.path.strip("/").split("/")
                    r = fake.runs.get(parts[1]) if len(parts) >= 2 and parts[0] == "runs" else None
                    if r is None:
                        return self._err(404, "unknown_run", "없는 run_id")
                    if len(parts) == 2:
                        return self._send(200, fake._status(r))
                    if parts[2] == "result":
                        if r["status"] != "succeeded":
                            return self._err(409, "no_result", "결과 없는 상태")
                        st = fake._status(r)
                        return self._send(200, {"run_id": r["run_id"], "release": "DI-08@0.2.0", "caller_ref": st["caller_ref"], "status": "succeeded", "artifact": {**r["artifacts"][0], **({"sha256": "0" * 64} if fake.bad_hash else {})}, "summary": r["summary"], "coords": r["coords"], "values": r["values"]})
                    return self._err(404, "unknown_path", "없는 경로")

            def do_POST(self):
                body = self._body()
                with fake._lock:
                    fake.requests.append(("POST", self.path))
                    if self.path == "/check":
                        return self._check(body)
                    if self.path == "/runs":
                        if fake.reject_next_429 > 0:
                            fake.reject_next_429 -= 1
                            return self._err(429, "too_many_runs", "동시 실행 제한")
                        c = self._check(body, respond=False)
                        if c:
                            return self._err(*c)
                        key, inp = body["idempotency_key"], _h(body["spec"]) + _h(body.get("conductivity")) + _h(body.get("r_area"))
                        if key in fake.keys:
                            rid, h = fake.keys[key]
                            if h != inp:
                                return self._err(409, "idempotency_conflict", "같은 키에 다른 입력", {"run_id": rid})
                            return self._send(200, fake._status(fake.runs[rid]))
                        rid = "r" + hashlib.sha256(f"{key}{len(fake.runs)}".encode()).hexdigest()[:16]
                        r = {"run_id": rid, "body": body, "status": "running", "history": [{"event": "queued"}, {"event": "running"}], "input_sha256": _h(body["spec"])}
                        fake.runs[rid] = r
                        fake.keys[key] = (rid, inp)
                        if not fake.hold:
                            fake._complete(r)
                        return self._send(202, {**fake._status(r), "status": "running"})
                    parts = self.path.strip("/").split("/")
                    if len(parts) == 3 and parts[0] == "runs" and parts[2] == "cancel":
                        r = fake.runs.get(parts[1])
                        if r is None:
                            return self._err(404, "unknown_run", "없는 run_id")
                        if r["status"] != "running":
                            return self._err(409, "not_cancellable", "끝난 실행")
                        r.update(status="cancelled", reason="cancelled_by_caller", artifacts=[], summary=None)
                        return self._send(200, fake._status(r))
                    return self._err(404, "unknown_path", "없는 경로")

            def _check(self, body, respond=True):
                err = None
                spec = body.get("spec") or {}
                if body.get("release") != "DI-08@0.2.0":
                    err = (400, "unknown_release", "등록부에 없는 모형@버전")
                elif spec.get("case_id") != "bonding-interface-r1d" or len(spec.get("layers") or []) != 2:
                    err = (400, "S9-E001", "지원 범위 밖")
                elif any(i["params"]["R_area"].get("unknown") is not True for i in spec.get("interfaces", [])) or not any(u.get("name") == "R_area" for u in spec.get("unknowns", [])):
                    err = (400, "S9-E001", "S9 명세 검사 실패(실제 S8 규칙: R_area는 unknown=True이고 unknowns에 있어야 한다)")
                else:
                    for i, la in enumerate(spec["layers"]):
                        if la["thickness"]["unit"] != "m":
                            err = (400, "S9-E002", "S9 단위 검사 실패", {"issues": [{"code": "S9-E002", "path": f"layers[{i}].thickness.unit"}]})
                if respond:
                    return self._err(*err) if err else self._send(200, {"ok": True, "release": "DI-08@0.2.0"})
                return err

        return H
