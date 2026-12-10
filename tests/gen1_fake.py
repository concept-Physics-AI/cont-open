"""GEN-1(gen1_design) 소비자 계약 시험용 응답 서비스. 실제 엔진 계산이 아니다. ConT 쪽 동작(원값 보존·해시 확인·재열기)만 확인한다."""
from __future__ import annotations

import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class FakeGen1:
    def __init__(self, *, all_violating: bool = False, corrupt_artifact: str | None = None, hash_mismatch_500: bool = False, final_status: str = "succeeded", reason: str | None = None):
        self.all_violating, self.corrupt_artifact, self.hash_mismatch_500 = all_violating, corrupt_artifact, hash_mismatch_500
        self.final_status, self.reason = final_status, reason
        self.runs: dict[str, dict] = {}
        self.requests: list[tuple[str, str]] = []
        self.n = 0
        self.lock = threading.Lock()
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):  # noqa: D401
                pass

            def _send(self, code, obj=None, raw=None, headers=None):
                data = raw if raw is not None else json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json" if raw is None else "application/octet-stream")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                outer.requests.append(("GET", self.path))
                parts = self.path.strip("/").split("/")
                if parts == ["kinds"]:
                    return self._send(200, {"kinds": [{"kind": "gen1_design"}], "service": "S8@0.1.3"})
                run = outer.runs.get(parts[1]) if len(parts) >= 2 and parts[0] == "runs" else None
                if run is None:
                    return self._send(404, {"error": "unknown_run"})
                if len(parts) == 2:
                    return self._send(200, outer.status(run))
                if parts[2] == "result":
                    if outer.hash_mismatch_500:
                        return self._send(500, {"error": "artifact_hash_mismatch", "message": "저장 산출물 해시 불일치"})
                    return self._send(200, outer.result(run))
                if parts[2] == "artifacts":
                    raw = run["files"].get(parts[3])
                    if raw is None:
                        return self._send(404, {"error": "unknown_artifact"})
                    return self._send(200, raw=raw, headers={"X-Content-SHA256": run["sha"][parts[3]]})
                self._send(404, {"error": "not_found"})

            def do_POST(self):
                outer.requests.append(("POST", self.path))
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                if self.path == "/check":
                    return self._send(200, {"ok": True})
                if self.path != "/runs":
                    return self._send(404, {"error": "not_found"})
                parent = body.get("parent_run_id")
                if parent:
                    p = outer.runs.get(parent)
                    sel = p["selected"] if p else None
                    if body.get("base_candidate_id") != sel:
                        return self._send(400, {"error": "gen1_selection_mismatch", "message": "선택 후보와 다름", "detail": {"reason": "not_selected", "selected": sel}})
                return self._send(202, outer.make(body))

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()

    # ---- 응답 구성
    def make(self, body: dict) -> dict:
        with self.lock:
            self.n += 1
            rid = f"run-{self.n:04d}"
        mod = (body.get("input") or {}).get("modify")
        # 같은 입력의 다른 실행도 같은 candidate_id를 가진다(명세 §3).
        cands = [{"candidate_id": "cand-A", "violations": [] if not self.all_violating else ["max_temp"], "physically_invalid": False},
                 {"candidate_id": "cand-B", "violations": ["max_temp"], "physically_invalid": False},
                 {"candidate_id": "cand-X", "violations": ["negative_thickness"], "physically_invalid": True}]
        selected = None if self.all_violating else "cand-A"
        files: dict[str, bytes] = {"candidates.json": json.dumps({"rows": cands}).encode(), "candidates_summary.json": b'{"n":3}', "run_record.json": json.dumps({"run": rid}).encode()}
        if not self.all_violating:
            files["field.csv"] = b"x,t\n0,300\n1,310\n"
            files["temperature.svg"] = b"<svg/>"
            files["report.md"] = b"# report\n"
        sha = {k: _sha(v) for k, v in files.items()}
        if self.corrupt_artifact and self.corrupt_artifact in files:
            files[self.corrupt_artifact] = files[self.corrupt_artifact] + b"x"            # 서버가 알린 sha와 실제 바이트가 다르게
        self.runs[rid] = {"id": rid, "body": body, "files": files, "sha": sha, "selected": selected, "cands": cands, "mod": mod, "status": "queued"}
        return {"run_id": rid, "status": "queued", "kind": "gen1_design"}

    def status(self, run: dict) -> dict:
        run["status"] = self.final_status
        mod = run["mod"]
        return {"run_id": run["id"], "kind": "gen1_design", "status": run["status"], "reason": self.reason, "release": None, "code_sha256": None,
                "connection": {"mode": "development", "registered_release": False, "formal_acceptance": False, "label": "미등록·구조화 S9 입력 전용", "solver_release": "DI-08@0.2.0", "solver_code_sha256": None},
                "parent_run_id": run["body"].get("parent_run_id"), "base_candidate_id": run["body"].get("base_candidate_id"),
                "provenance": {"captured_at": "2026-12-10T00:00:00Z", "service": {"version": "S8@0.1.3", "git_commit": "deadbeef", "git_dirty": False, "git_reason": None}},
                "history": [{"state": run["status"]}]}

    def result(self, run: dict) -> dict:
        st = self.status(run)
        arts = [{"name": n, "sha256": run["sha"][n], "size": len(run["files"][n]) if n != self.corrupt_artifact else len(run["files"][n]) - 1} for n in sorted(run["files"])]
        mod = run["mod"]
        summ = {"kind": "gen1_design", "design_status": "invalid" if self.all_violating else "valid", "n_candidates": 3, "selection_candidate_id": run["selected"],
                "modification": ({"path": mod["path"], "old": 1.0, "new": mod["value"], "unit": mod.get("unit"), "unselected_inputs_changed": [], "field_recompute": "full"} if mod else None),
                "models": {"DI-15": None}}
        return {**st, "artifacts": arts, "summary": summ, "record": {"run": run["id"]}, "candidates": {"rows": [{**c, "selected": c["candidate_id"] == run["selected"]} for c in run["cands"]]}, "candidates_summary": {"n": 3}}
