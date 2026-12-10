"""엔진(S8) 작업 종류 `gen1_design` — GEN-1 구조화 입력 개발용 연결(ConT 쪽 어댑터).

경계
- 기존 `s8_link`(S8@0.1.2 열전도 연결)와 분리된 어댑터다. 저장 폴더·레코드 ID·호출 기록이 따로 있고 기존 화면·기록을 바꾸지 않는다.
- do-intelligence 코드는 가져오지 않는다. HTTP로만 부른다(명세 `S8_GEN1_DESIGN_DEV_LINK_v0`).
- 응답은 cont_link_v1 1.4.0 준수가 아니다(개발용 v0). 1.4.0에 맞는 것은 요청 input과 산출물 run_record.json·candidates.json뿐이다.
- 등록 배포본이 아니다. `release`·`code_sha256`의 null은 "등록 지문 없음"이며 그대로 보존한다(0·빈 값·검증됨으로 바꾸지 않는다).
- 계보 키는 (엔진 run_id, parent_run_id, candidate_id, 산출물 sha256)이다. candidate_id 하나로 캐시·계보·파일 이름을 정하지 않는다.
- 저장된 결과를 여는 경로는 엔진을 부르지 않는다. 산출물은 받을 때 전체 바이트 sha256·크기를 확인하고, 다르면 정상 수치로 쓰지 않는다.
- 취소·시간 초과는 계산 중단이 아니라 결과 폐기다(`취소됨(결과 폐기)`). 늦게 끝난 결과는 정상 결과에 붙이지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from cont.dialogue.s8_link import S8Client, S8Error, _digest, _now

SCHEMA = "cont.s8_gen1_run/1"
DIR = "s8_gen1_runs"
CALLS = "calls.jsonl"
KIND = "gen1_design"
CONTRACT = "cont_link_v1 1.4.0 (요청 input·run_record.json·candidates.json만) / 응답은 S8_GEN1_DESIGN_DEV_LINK_v0"
CONNECTION_LABEL = "개발용 연결 · 미등록 · 구조화 입력 전용"
CANCEL_LABEL = "취소됨(결과 폐기)"
CANCEL_NOTE = "계산을 멈춘 것이 아니라 결과를 버린 것입니다. 이미 시작한 계산은 끝까지 돌고, 늦게 끝난 결과는 붙이지 않습니다."
QUEUE_NOTE = "한 프로세스에서 이 종류의 계산은 하나씩 돕니다. 앞선 계산이 끝나기를 기다리는 시간도 timeout_s에 들어갑니다."
RID = re.compile(r"^g1r-\d{3,}$")
TERMINAL = ("succeeded", "failed", "cancelled")
ALLOWED_MODIFY_NOTE = "선택된 후보의 조건 하나만 수정합니다. 연쇄·다중 수정은 지원하지 않습니다."


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class Gen1Client(S8Client):
    """S8Client에 gen1 전용 호출(/kinds, 산출물 원본 바이트)을 더한다."""

    def kinds(self) -> Any:
        return self._call("GET", "/kinds", purpose="kinds")[1]

    def check_gen1(self, body: Any) -> Any:
        return self._call("POST", "/check", body, "check")[1]

    def artifact(self, run_id: str, name: str) -> tuple[bytes, str | None]:
        """산출물 원본 바이트와 서버가 알린 X-Content-SHA256. 상태가 400 이상이면 S8Error."""
        if not self.base:
            raise S8Error(0, "not_configured", "엔진 주소가 설정되지 않았습니다")
        path = f"/runs/{run_id}/artifacts/{name}"
        headers: dict[str, str] = {}
        tok = os.environ.get(self.token_env or "") if self.token_env else None
        if tok:
            headers["Authorization"] = "Bearer " + tok
        req = urllib.request.Request(self.base + path, method="GET", headers=headers)
        hdr = None
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                status, raw, hdr = r.status, r.read(), r.headers.get("X-Content-SHA256")
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            self._note("GET", path, "artifact", 0)
            raise S8Error(0, "unreachable", "엔진에 연결하지 못했습니다", {"reason": str(getattr(e, "reason", e))[:200]})
        self._note("GET", path, "artifact", status)
        if status >= 400:
            try:
                err = json.loads(raw.decode("utf-8"))
            except Exception:
                err = {}
            err = err if isinstance(err, dict) else {}
            raise S8Error(status, str(err.get("error") or "error"), str(err.get("message") or ""), err.get("detail"))
        return raw, hdr


def parse_record(raw: bytes) -> tuple[str, dict[str, Any] | None, str]:
    try:
        doc = json.loads(raw.decode("utf-8"))
    except Exception:
        return "unreadable", None, "저장 기록을 읽을 수 없습니다"
    body = doc.get("body") if isinstance(doc, dict) else None
    if not isinstance(body, dict) or doc.get("schema") != SCHEMA:
        return "unreadable", None, "저장 기록 형식이 맞지 않습니다"
    if _digest(body) != doc.get("sha256"):
        return "tampered", None, "저장 기록의 해시가 맞지 않아 결과로 표시하지 않습니다"
    return "ok", body, ""


class Gen1Store:
    """프로젝트 폴더 `s8_gen1_runs/g1r-NNN.json`(본문+sha256)과 `g1r-NNN.artifacts/<이름>`(받은 바이트 그대로)."""

    def __init__(self, root: Path | None, project_id: str):
        self.root, self.project_id = (Path(root) if root is not None else None), project_id
        self._lock = threading.RLock()

    @property
    def dir(self) -> Path | None:
        return self.root / DIR if self.root is not None else None

    def _ids(self) -> list[str]:
        d = self.dir
        if d is None or not d.is_dir():
            return []
        return sorted(f[:-5] for f in os.listdir(d) if f.endswith(".json") and RID.match(f[:-5]))

    def next_id(self) -> str:
        ids = self._ids()
        return "g1r-%03d" % ((int(ids[-1][4:]) + 1) if ids else 1)

    def _atomic(self, path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".g1.", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def write_artifact(self, rid: str, name: str, data: bytes) -> None:
        d = self.dir
        if d is None:
            raise S8Error(0, "no_storage", "저장 폴더가 없는 임시 세션에서는 저장할 수 없습니다")
        self._atomic(d / f"{rid}.artifacts" / name, data)

    def write(self, body: dict[str, Any]) -> dict[str, Any]:
        d = self.dir
        if d is None:
            raise S8Error(0, "no_storage", "저장 폴더가 없는 임시 세션에서는 저장할 수 없습니다")
        with self._lock:
            body["updated_at"] = _now()
            doc = {"schema": SCHEMA, "body": body, "sha256": _digest(body)}
            self._atomic(d / (body["record_id"] + ".json"), json.dumps(doc, ensure_ascii=False).encode("utf-8"))
        return body

    def read(self, rid: str) -> tuple[str, dict[str, Any] | None, str]:
        d = self.dir
        if d is None or not isinstance(rid, str) or not RID.match(rid):
            return "missing", None, "그 설계 실행이 이 프로젝트에 없습니다"
        p = d / (rid + ".json")
        if not p.is_file() or p.is_symlink():
            return "missing", None, "그 설계 실행이 이 프로젝트에 없습니다"
        try:
            raw = p.read_bytes()
        except OSError:
            return "unreadable", None, "저장 기록을 읽을 수 없습니다"
        return parse_record(raw)

    def verify_artifacts(self, body: dict[str, Any]) -> list[dict[str, Any]]:
        """저장된 산출물 바이트의 크기·sha256을 매니페스트와 대조한다. 결과: [{name, ok, reason}]"""
        out = []
        d = self.dir
        for a in body.get("artifact_manifest") or []:
            p = (d / f"{body['record_id']}.artifacts" / a["name"]) if d is not None else None
            if p is None or not p.is_file():
                out.append({"name": a["name"], "ok": False, "reason": "missing"})
                continue
            b = p.read_bytes()
            ok = len(b) == a["size"] and sha256_bytes(b) == a["sha256"]
            out.append({"name": a["name"], "ok": ok, "reason": None if ok else "hash_or_size_mismatch"})
        return out

    def list(self) -> list[dict[str, Any]]:
        out = []
        for rid in self._ids():
            st, body, why = self.read(rid)
            out.append(summary(body) if body is not None else {"record_id": rid, "state": st, "reason": why})
        return out

    def log_call(self, method: str, path: str, purpose: str, http: int, record_id: str | None = None) -> None:
        d = self.dir
        if d is None:
            return
        with self._lock:
            d.mkdir(parents=True, exist_ok=True)
            with open(d / CALLS, "a", encoding="utf-8") as f:
                f.write(json.dumps({"at": _now(), "method": method, "path": path, "purpose": purpose, "http": http, "record_id": record_id}, ensure_ascii=False) + "\n")

    def calls(self) -> list[dict[str, Any]]:
        d = self.dir
        p = d / CALLS if d is not None else None
        if p is None or not p.is_file():
            return []
        out = []
        for ln in p.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(ln))
            except ValueError:
                pass
        return out


def summary(b: dict[str, Any]) -> dict[str, Any]:
    keys = ("record_id", "status", "reason", "engine_run_id", "parent_engine_run_id", "parent_record_id", "base_candidate_id", "created_at", "finished_at", "integrity")
    s = {k: b.get(k) for k in keys}
    s["state"] = "ok"
    sm = b.get("summary") or {}
    s["selection_candidate_id"] = sm.get("selection_candidate_id")
    s["design_status"] = sm.get("design_status")
    return s


def display_status(b: dict[str, Any]) -> dict[str, Any]:
    """저장된 상태를 화면 문구로. 취소는 '취소됨(결과 폐기)', 시간 초과는 failed/timeout로 따로 보인다."""
    st, reason = b.get("status"), b.get("reason")
    if st == "cancelled":
        return {"label": CANCEL_LABEL, "note": CANCEL_NOTE, "kind": "cancelled"}
    if st == "failed" and reason == "timeout":
        return {"label": "시간 초과(실패)", "note": "제한 시간 안에 끝나지 않았습니다. " + QUEUE_NOTE, "kind": "timeout"}
    if st == "failed":
        return {"label": "계산 실패", "note": str(reason or ""), "kind": "failed"}
    if st == "succeeded":
        sm = b.get("summary") or {}
        if sm.get("selection_candidate_id") is None:                                  # 엔진 상태는 succeeded여도 선택 후보가 없으면 성공한 설계가 아니다
            return {"label": "선택 후보 없음(모든 후보가 제약 위반)", "note": "온도장·도식과 수정 대상이 없습니다. 후보 표의 위반 내용은 진단으로만 보입니다.", "kind": "no_selection"}
        return {"label": "완료", "note": "", "kind": "succeeded"}
    return {"label": {"queued": "대기", "running": "계산 중"}.get(st, str(st)), "note": "", "kind": st}


def can_modify(b: dict[str, Any]) -> bool:
    """수정 액션을 줄 수 있는가: 무결성이 확인된 성공 실행이고 자동 선택 후보가 있으며 이미 수정 실행이 아닐 때만."""
    sm = b.get("summary") or {}
    return b.get("status") == "succeeded" and b.get("integrity") == "ok" and sm.get("selection_candidate_id") is not None and sm.get("modification") is None


def candidate_table(result: dict[str, Any]) -> list[dict[str, Any]]:
    """후보 표. candidate_id·selected·violations 원값을 그대로 두고 표시용 가공은 하지 않는다."""
    cands = result.get("candidates")
    rows = (cands.get("rows") if isinstance(cands, dict) and "rows" in cands else (cands.get("candidates") if isinstance(cands, dict) else cands))   # 실제 응답은 rows
    sel = (result.get("summary") or {}).get("selection_candidate_id")
    out = []
    for c in rows or []:
        if not isinstance(c, dict):
            continue
        cid = c.get("candidate_id")
        out.append({"raw": c, "candidate_id": cid, "selected": (cid == sel) or bool(c.get("selected")), "violations": c.get("violations"),
                    "diagnostic_only": bool(c.get("physically_invalid")) or c.get("status") == "physically_invalid"})
    return out


class Gen1Runner:
    """검사 → 실행 → 상태 확인 → 결과 읽기 → 산출물 받기·검증 → 저장."""

    def __init__(self, client: Gen1Client, store: Gen1Store, *, poll_s: float = 0.4, max_wait_s: float = 120.0, identity: dict[str, Any] | None = None):
        self.client, self.store, self.poll_s, self.max_wait_s = client, store, poll_s, max_wait_s
        self.identity = identity or {}
        client.on_call = lambda m, p, pu, h: store.log_call(m, p, pu, h)

    def _body(self, inp: dict[str, Any], *, parent: dict[str, Any] | None, base_candidate_id: str | None, rid: str, timeout_s: int) -> dict[str, Any]:
        b: dict[str, Any] = {"kind": KIND, "input": inp, "caller_ref": f"project/{self.store.project_id}/gen1/{rid}", "idempotency_key": "g1-" + _digest([rid, time.time_ns(), inp])[:32], "timeout_s": timeout_s}
        if parent is not None:
            b["parent_run_id"] = parent["engine_run_id"]
            b["base_candidate_id"] = base_candidate_id
        return b

    def check(self, inp: dict[str, Any]) -> dict[str, Any]:
        return self.client.check_gen1({"kind": KIND, "input": inp, "caller_ref": f"project/{self.store.project_id}/gen1/check", "timeout_s": 30})

    def start(self, inp: dict[str, Any], *, parent_record_id: str | None = None, base_candidate_id: str | None = None, timeout_s: int = 30) -> dict[str, Any]:
        """동기 실행(테스트·스크립트용). 거절(400)은 run_id 없는 오류로 S8Error를 그대로 올린다(레코드를 만들지 않는다)."""
        parent = None
        if parent_record_id:
            st, parent, why = self.store.read(parent_record_id)
            if parent is None:
                raise S8Error(0, "parent_unavailable", why)
            if parent.get("integrity") != "ok":
                raise S8Error(0, "parent_integrity", "부모 실행의 무결성이 확인되지 않아 수정 대상으로 쓰지 않습니다")
        rid = self.store.next_id()
        req = self._body(inp, parent=parent, base_candidate_id=base_candidate_id, rid=rid, timeout_s=timeout_s)
        sub = self.client.submit(req)                                              # 400은 여기서 S8Error(레코드 없음)
        b: dict[str, Any] = {"record_id": rid, "kind": KIND, "contract": CONTRACT, "request": req, "request_sha256": _digest(req),
                             "engine_run_id": sub.get("run_id"), "parent_record_id": parent_record_id, "parent_engine_run_id": req.get("parent_run_id"),
                             "base_candidate_id": req.get("base_candidate_id"), "status": sub.get("status") or "queued", "created_at": _now(),
                             "identity": {**self.identity, "engine_url": self.client.base}}
        self.store.write(b)
        t0 = time.time()
        st = sub
        while st.get("status") not in TERMINAL and time.time() - t0 < self.max_wait_s:
            time.sleep(self.poll_s)
            st = self.client.status(b["engine_run_id"])
        return self._finish(b, st)

    def _finish(self, b: dict[str, Any], st: dict[str, Any]) -> dict[str, Any]:
        b["status"], b["reason"] = st.get("status"), st.get("reason") or st.get("error")
        b["connection"], b["provenance_status"] = st.get("connection"), st.get("provenance")
        b["history"] = st.get("history")
        b["finished_at"] = _now()
        if st.get("status") != "succeeded":
            b["integrity"] = "not_applicable"
            return self.store.write(b)
        try:
            res = self.client.result(b["engine_run_id"])
        except S8Error as e:
            b["integrity"] = "error:" + e.code                                       # 예: artifact_hash_mismatch(500)는 무결성 오류
            b["integrity_error"] = e.to_dict()
            return self.store.write(b)
        manifest, bad = [], []
        for a in res.get("artifacts") or []:
            try:
                raw, hdr = self.client.artifact(b["engine_run_id"], a["name"])
            except S8Error as e:
                bad.append({"name": a["name"], "reason": e.code})
                continue
            ok = sha256_bytes(raw) == a.get("sha256") and (hdr is None or hdr == a.get("sha256")) and (a.get("size") is None or a.get("size") == len(raw))
            if not ok:
                bad.append({"name": a["name"], "reason": "sha256_or_size_mismatch"})
                continue
            self.store.write_artifact(b["record_id"], a["name"], raw)
            manifest.append({"name": a["name"], "sha256": a["sha256"], "size": len(raw)})
        b["artifact_manifest"], b["artifact_problems"] = manifest, bad
        b["integrity"] = "ok" if not bad else "artifact_mismatch"
        if not bad:                                                                 # 무결성이 확인된 결과만 수치로 보존한다
            for k in ("summary", "connection", "provenance", "artifacts", "record", "candidates", "candidates_summary", "caller_ref"):
                if k in res:
                    b[("result_" + k) if k in ("artifacts",) else k] = res[k]
            b["summary"] = res.get("summary")
        return self.store.write(b)

    def reopen(self, rid: str) -> dict[str, Any]:
        """저장본만 읽는다. 엔진을 부르지 않는다. 기록·산출물 해시가 맞지 않으면 정상 결과로 돌려주지 않는다."""
        st, body, why = self.store.read(rid)
        if body is None:
            return {"state": st, "reason": why}
        probs = [x for x in self.store.verify_artifacts(body) if not x["ok"]]
        if probs:
            return {"state": "artifact_tampered", "reason": "저장된 산출물이 기록과 다릅니다", "problems": probs, "record_id": rid}
        return {"state": "ok", "body": body, "display": display_status(body), "connection_label": CONNECTION_LABEL}
