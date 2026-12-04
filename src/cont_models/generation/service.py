"""이미지 생성 서비스(생성 모델이 있는 컴퓨터에서 실행) + 대화 모델과 GPU를 번갈아 쓰기 위한 게이트.

구성: 공개 서버의 작업 공간 → (보안 터널) → 이 서비스(/generate) → 생성 모델.
GPU 공유 규칙(대화 모델과 이미지 모델이 한 GPU를 쓸 때):
  * 대화 모델(Ollama) 요청은 이 서비스의 게이트 프록시를 지난다. 진행 중인 대화 요청 수를 센다.
  * 이미지 요청이 오면 새 대화 요청은 잠시 줄을 세우고, 이미 진행 중인 대화는 끝날 때까지 기다린다. 진행 중인 대화를 끊지 않는다.
  * 대화가 모두 끝나면 대화 모델을 GPU에서 내리고(keep_alive 0) 이미지를 만든 뒤, 이미지 모델을 내리고 줄 선 대화를 다시 연다.
  * 기다리는 시간이 제한(기본 10분)을 넘으면 이미지 요청이 실패로 끝난다(대화를 죽이지 않고, 가짜 그림으로 대신하지도 않는다).
상태: queued → waiting_dialogue → swapping → generating → done | failed | cancelled.
실행: python -m cont_models.generation.service serve --model sdxl --port 18090 --gate-port 11436
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

from .base import GenerationCancelled, GenerationError, ImageRequest

JOB_KEEP = 20
HOLD_PATHS = ("/chat", "/generate", "/completions", "/embeddings")        # GPU를 쓰는 대화 모델 요청(POST)


class GateBusy(Exception):
    pass


class Gate:
    """진행 중인 대화 요청 수와 이미지 요청의 우선 대기를 관리한다."""

    def __init__(self, wait_s: float = 600.0):
        self.cond, self.wait_s = threading.Condition(), wait_s
        self.in_flight, self.image_pending = 0, False

    def enter_chat(self) -> None:
        end = time.time() + self.wait_s
        with self.cond:
            while self.image_pending:
                left = end - time.time()
                if left <= 0:
                    raise GateBusy("이미지 생성이 끝나기를 기다리다 시간이 지났습니다")
                self.cond.wait(left)
            self.in_flight += 1

    def leave_chat(self) -> None:
        with self.cond:
            self.in_flight -= 1
            self.cond.notify_all()

    def begin_image(self) -> None:
        end = time.time() + self.wait_s
        with self.cond:
            self.image_pending = True
            while self.in_flight > 0:
                left = end - time.time()
                if left <= 0:
                    self.image_pending = False
                    self.cond.notify_all()
                    raise GateBusy(f"진행 중인 대화 {self.in_flight}건이 끝나지 않아 이미지를 만들지 못했습니다(대화는 끊지 않았습니다)")
                self.cond.wait(left)

    def end_image(self) -> None:
        with self.cond:
            self.image_pending = False
            self.cond.notify_all()

    def snapshot(self) -> dict[str, Any]:
        with self.cond:
            return {"chat_in_flight": self.in_flight, "image_pending": self.image_pending}


def _http(url: str, method: str = "GET", body: bytes | None = None, headers: dict[str, str] | None = None, timeout: float = 300):
    u = urlsplit(url)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
    try:
        c.request(method, (u.path or "/") + (("?" + u.query) if u.query else ""), body, headers or {})
        r = c.getresponse()
        return r.status, r.getheaders(), r.read()
    finally:
        c.close()


def make_proxy(port: int, upstream: str, gate: Gate) -> ThreadingHTTPServer:
    """대화 모델 앞의 통과형 프록시: 읽기·상태 조회는 그대로 통과, GPU를 쓰는 POST는 게이트를 지난다(본문은 읽지 않고 그대로 전달)."""
    HOP = {"connection", "keep-alive", "transfer-encoding", "te", "trailers", "upgrade", "proxy-authorization", "proxy-authenticate", "host", "content-length"}

    class P(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a: Any) -> None:
            pass

        def go(self) -> None:
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n) if n else None
            hold = self.command == "POST" and any(self.path.split("?")[0].endswith(s) or s in self.path for s in HOLD_PATHS)
            if hold:
                try:
                    gate.enter_chat()
                except GateBusy as e:
                    raw = json.dumps({"error": {"message": str(e), "code": "gpu_busy"}}).encode()
                    self.send_response(503); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
                    return
            try:
                h = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
                st, hd, data = _http(upstream + self.path, self.command, body, h)
                self.send_response(st)
                for k, v in hd:
                    if k.lower() not in HOP | {"server", "date"}:
                        self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers(); self.wfile.write(data)
            except OSError:
                raw = b'{"error":"model backend unavailable"}'
                self.send_response(502); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
            finally:
                if hold:
                    gate.leave_chat()

        do_GET = do_POST = go

    class S(ThreadingHTTPServer):
        daemon_threads = True
        request_queue_size = 64
    return S(("127.0.0.1", port), P)


def unload_dialogue_models(upstream: str) -> list[str]:
    """Ollama가 GPU에 올린 모델을 모두 내린다(keep_alive 0). 내린 모델 이름을 돌려준다. 대화 중에는 부르지 않는다(게이트가 보장)."""
    st, _, data = _http(upstream + "/api/ps", timeout=5)
    names = [m.get("name") or m.get("model") for m in (json.loads(data).get("models") or []) if st == 200]
    for nm in names:
        _http(upstream + "/api/generate", "POST", json.dumps({"model": nm, "keep_alive": 0}).encode(), {"Content-Type": "application/json"}, timeout=30)
    return [n for n in names if n]


class ImageService:
    def __init__(self, generator: Any, gate: Gate, upstream: str = "", *, swap: bool = True):
        self.gen, self.gate, self.upstream, self.swap = generator, gate, upstream, swap
        self.jobs: dict[str, dict[str, Any]] = {}
        self.order: list[str] = []
        self.q: list[str] = []
        self.cond = threading.Condition()
        self.current: str | None = None
        self.last_ok: dict[str, Any] | None = None
        self.last_failed: dict[str, Any] | None = None
        threading.Thread(target=self._worker, daemon=True).start()

    # ---- 요청 접수·조회 ----
    def submit(self, body: dict[str, Any]) -> dict[str, Any]:
        rid = str(body.get("request_id") or "")
        try:
            req = ImageRequest(prompt=body.get("prompt", ""), width=int(body.get("width", 1024)), height=int(body.get("height", 1024)), seed=int(body.get("seed", 0)),
                               steps=body.get("steps"), negative_prompt=str(body.get("negative_prompt", "")))
        except (GenerationError, TypeError, ValueError) as e:
            return {"error": str(e)[:200], "status": 400}
        with self.cond:
            for jid in self.order:                                   # 같은 요청 ID는 다시 만들지 않는다
                if rid and self.jobs[jid]["request_id"] == rid:
                    return {"job": jid, "duplicate": True, "status": 200}
            if len(self.q) >= 3:
                return {"error": "대기 중인 이미지 요청이 너무 많습니다(최대 3건). 잠시 뒤 다시 요청하세요", "status": 429, "queue_max": 3}
            jid = uuid.uuid4().hex[:12]
            self.jobs[jid] = {"id": jid, "request_id": rid, "status": "queued", "req": req, "cancel": False, "t_submit": time.time(), "png": None}
            self.order.append(jid); self.q.append(jid)
            while len(self.order) > JOB_KEEP:
                old = self.order.pop(0)
                if self.jobs[old]["status"] in ("done", "failed", "cancelled"):
                    self.jobs.pop(old, None)
                else:
                    self.order.insert(0, old); break
            self.cond.notify_all()
        return {"job": jid, "status": 202, "queue_position": len(self.q)}

    def info(self, jid: str) -> dict[str, Any] | None:
        j = self.jobs.get(jid)
        if not j:
            return None
        out = {k: v for k, v in j.items() if k not in ("png", "req", "cancel")}
        if j["status"] == "queued" and jid in self.q:
            out["queue_position"] = self.q.index(jid) + 1
        return out

    def cancel(self, jid: str) -> dict[str, Any]:
        with self.cond:
            j = self.jobs.get(jid)
            if not j:
                return {"error": "unknown job", "status": 404}
            if j["status"] in ("done", "failed", "cancelled"):
                return {"status": 200, "job_status": j["status"]}
            j["cancel"] = True
            if jid in self.q:
                self.q.remove(jid); j["status"] = "cancelled"
            return {"status": 200, "job_status": j["status"]}

    def health(self) -> dict[str, Any]:
        with self.cond:
            return {"ok": True, "model": getattr(self.gen, "name", "?"), "weights": getattr(self.gen, "model", "?"), "real": bool(getattr(self.gen, "real", False)),
                    "state": "generating" if self.current else "idle", "queue": len(self.q), "queue_max": 3, "gate": self.gate.snapshot(),
                    "last_ok": self.last_ok, "last_failed": self.last_failed}

    # ---- 실행 ----
    def _worker(self) -> None:
        while True:
            with self.cond:
                while not self.q:
                    self.cond.wait()
                jid = self.q.pop(0); self.current = jid
            try:
                self._run(self.jobs[jid])
            finally:
                with self.cond:
                    self.current = None

    def _run(self, j: dict[str, Any]) -> None:
        t = {}
        gated = False
        try:
            if j["cancel"]:
                j["status"] = "cancelled"; return
            j["status"] = "waiting_dialogue"; t0 = time.time()
            self.gate.begin_image(); gated = True
            t["waited_dialogue_s"] = round(time.time() - t0, 2)
            if j["cancel"]:
                j["status"] = "cancelled"; return
            if self.swap and self.upstream:
                j["status"] = "swapping"; t0 = time.time()
                t["unloaded"] = unload_dialogue_models(self.upstream)
                t["swap_s"] = round(time.time() - t0, 2)
            j["status"] = "generating"; t0 = time.time()
            res = self.gen.generate(j["req"], should_cancel=lambda: j["cancel"]) if getattr(self.gen, "supports_cancel", False) else self.gen.generate(j["req"])
            t["generate_s"] = round(time.time() - t0, 2)
            if not (isinstance(res.png, bytes) and res.png.startswith(b"\x89PNG")):
                raise GenerationError("생성 모델이 올바른 PNG를 주지 않았습니다")
            j["png"] = res.png
            j.update(status="done", sha256=res.sha256, size=len(res.png), width=res.width, height=res.height, model=res.model, weights=res.weights, seed=res.seed,
                     real=bool(res.real), params=res.params, timings=t, t_done=time.time())
            self.last_ok = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "job": j["id"], "s": t["generate_s"]}
        except GenerationCancelled:
            j["status"] = "cancelled"
        except GateBusy as e:
            j.update(status="failed", error=str(e), code="dialogue_busy"); self.last_failed = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "code": "dialogue_busy"}
        except Exception as e:                                             # 실패는 실패로 남긴다(대체 이미지 없음)
            msg = f"{type(e).__name__}: {str(e)[:160]}"
            j.update(status="failed", error=msg, code="oom" if "out of memory" in msg.lower() else "generate_failed")
            self.last_failed = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "code": j["code"]}
        finally:
            if gated:
                try:
                    if hasattr(self.gen, "release"):
                        self.gen.release()                                 # 이미지 모델을 GPU에서 내린다(대화 모델이 다시 올라올 자리)
                finally:
                    self.gate.end_image()


def make_server(port: int, svc: ImageService) -> ThreadingHTTPServer:
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a: Any) -> None:
            pass

        def out(self, st: int, obj: Any, ctype: str = "application/json") -> None:
            raw = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(st); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)

        def do_GET(self) -> None:
            p = self.path.split("?")[0].strip("/").split("/")
            if p == ["health"]:
                return self.out(200, svc.health())
            if len(p) >= 2 and p[0] == "job":
                i = svc.info(p[1])
                if i is None:
                    return self.out(404, {"error": "unknown job"})
                if len(p) == 3 and p[2] == "png":
                    j = svc.jobs.get(p[1])
                    return self.out(200, j["png"], "image/png") if j and j.get("png") else self.out(409, {"error": "no image", "status": i["status"]})
                return self.out(200, i)
            self.out(404, {"error": "not found"})

        def do_POST(self) -> None:
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                return self.out(400, {"error": "bad json"})
            p = self.path.split("?")[0].strip("/").split("/")
            if p == ["generate"]:
                r = svc.submit(body); st = r.pop("status")
                return self.out(st, r)
            if len(p) == 3 and p[0] == "job" and p[2] == "cancel":
                r = svc.cancel(p[1]); st = r.pop("status")
                return self.out(st, r)
            self.out(404, {"error": "not found"})

    class S(ThreadingHTTPServer):
        daemon_threads = True
    return S(("127.0.0.1", port), H)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sv = sub.add_parser("serve")
    sv.add_argument("--model", required=True, help="config/models/generation의 모델 이름(예: sdxl)")
    sv.add_argument("--port", type=int, default=18090)
    sv.add_argument("--gate-port", type=int, default=11436, help="대화 모델 앞 게이트 프록시 포트")
    sv.add_argument("--ollama", default="http://127.0.0.1:11434")
    sv.add_argument("--wait-s", type=float, default=600.0)
    sv.add_argument("--no-swap", action="store_true", help="대화 모델을 내리지 않는다(GPU가 충분할 때)")
    a = ap.parse_args(argv)
    from .registry import get_generator
    gen = get_generator(a.model)
    if not getattr(gen, "real", False):
        raise SystemExit(f"{a.model}은(는) 실제 생성 모델이 아닙니다. 테스트용 응답을 실제 서비스로 내보내지 않습니다")
    if hasattr(gen, "preload"):
        gen.preload()                       # 실패하면 여기서 멈춘다(시작 때 환경 문제를 드러냄)
    gate = Gate(a.wait_s)
    proxy = make_proxy(a.gate_port, a.ollama.rstrip("/"), gate)
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    svc = ImageService(gen, gate, a.ollama.rstrip("/"), swap=not a.no_swap)
    srv = make_server(a.port, svc)
    print(json.dumps({"image_service": a.port, "gate_proxy": a.gate_port, "model": a.model, "weights": gen.model}), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
