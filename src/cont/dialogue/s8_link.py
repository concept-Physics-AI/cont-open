"""엔진(S8) 개발용 연결: 호출 클라이언트 · 요청 만들기 · 프로젝트 저장 · 실행 상태 관리.

경계(인텔리전스 창과의 약속)
- 이 모듈은 S8을 **HTTP로만** 부른다. do-intelligence 코드는 가져오거나 복사하지 않는다.
- S8 주소·토큰 이름은 환경 변수(`CONT_S8_URL`, `CONT_S8_TOKEN_ENV`)로 받는다. 토큰 값은 파일·기록·응답에 쓰지 않는다.
- `caller_ref`에는 ConT가 관리하는 불투명 참조(`project/<id>/rev/<n>`)를 넣는다. S8은 이것을 해석하지 않는다.
- 저장 레코드는 프로젝트 폴더의 `s8_runs/`에 둔다. 저장된 결과를 여는 경로는 S8을 **부르지 않는다**(호출은 `calls.jsonl`에 남아 호출 횟수를 확인할 수 있다).
- 새 실행은 항상 새 idempotency_key를 쓴다. 같은 요청 재전송(429 뒤 등)만 같은 키를 다시 쓴다.
- 이전 개정의 늦은 응답은 현재 결과를 덮어쓰지 않는다: 레코드에 `superseded`로 남기고 현재 결과로 쓰지 않는다.
- 이 연결은 **개발용**이다. 지원 범위는 DI-08 `bonding-interface-r1d`(두 층 + 계면 열저항, 정상 열전도) 하나다.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

from cont_models.engine.http_call import EngineUnreachable, http_call

SCHEMA = "cont.s8_run/1"
DIR = "s8_runs"
CALLS = "calls.jsonl"
RELEASE = "DI-08@0.2.0"
CASE_ID = "bonding-interface-r1d"
SCOPE_LABEL = "개발용 연결 · 지원 범위: 두 층 + 계면 열저항, 정상 열전도(DI-08 bonding-interface-r1d)"
MATERIALS = ("Al6061-T6", "SS304", "OFHC Cu")                      # S8이 nist_cryo_v1 표로 범위를 다시 검사한다
TERMINAL = ("succeeded", "failed", "cancelled")
RID = re.compile(r"^s8r-\d{3,}$")
_NUM = ("area_m2", "flux_w_m2", "t_bottom_k", "r_area")


class S8Error(Exception):
    def __init__(self, http: int, code: str, message: str = "", detail: Any = None):
        super().__init__(f"{code}: {message}" if message else code)
        self.http, self.code, self.message, self.detail = http, code, message, detail

    def to_dict(self) -> dict[str, Any]:
        return {"http": self.http, "code": self.code, "message": self.message, "detail": self.detail}


def _digest(o: Any) -> str:
    return hashlib.sha256(json.dumps(o, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + "Z"


# ---------------------------------------------------------------- 호출 클라이언트
class S8Client:
    """S8 HTTP 호출. 모든 호출을 `on_call(method, path, purpose, http)`로 알린다(호출 횟수 기록용)."""

    def __init__(self, base_url: str, *, token_env: str | None = None, timeout: float = 10.0, on_call: Callable[[str, str, str, int], None] | None = None):
        self.base = (base_url or "").rstrip("/")
        self.token_env, self.timeout, self.on_call = token_env, timeout, on_call

    @property
    def configured(self) -> bool:
        return bool(self.base)

    def _call(self, method: str, path: str, body: Any = None, purpose: str = "") -> tuple[int, Any]:
        if not self.base:
            raise S8Error(0, "not_configured", "S8 주소가 설정되지 않았습니다(CONT_S8_URL)")
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"}
        tok = os.environ.get(self.token_env or "") if self.token_env else None
        if tok:
            headers["Authorization"] = "Bearer " + tok                             # 토큰 값은 어디에도 기록하지 않는다
        try:
            status, raw = http_call(method, self.base + path, data, headers, self.timeout)
        except EngineUnreachable as e:
            self._note(method, path, purpose, 0)
            raise S8Error(0, "unreachable", "S8에 연결하지 못했습니다", {"reason": e.reason})
        self._note(method, path, purpose, status)
        try:
            out = json.loads(raw.decode("utf-8")) if raw else None
        except ValueError:
            raise S8Error(status, "bad_response", "S8 응답을 해석하지 못했습니다")
        if status >= 400:
            err = out if isinstance(out, dict) else {}
            raise S8Error(status, str(err.get("error") or "error"), str(err.get("message") or ""), err.get("detail"))
        return status, out

    def _note(self, method: str, path: str, purpose: str, http: int) -> None:
        if self.on_call:
            self.on_call(method, path, purpose, http)

    def releases(self) -> Any:
        return self._call("GET", "/releases", purpose="releases")[1]

    def check(self, body: Any) -> Any:
        return self._call("POST", "/check", body, "check")[1]

    def submit(self, body: Any) -> Any:
        return self._call("POST", "/runs", body, "submit")[1]

    def status(self, run_id: str) -> Any:
        return self._call("GET", f"/runs/{run_id}", purpose="status")[1]

    def result(self, run_id: str) -> Any:
        return self._call("GET", f"/runs/{run_id}/result", purpose="result")[1]

    def cancel(self, run_id: str) -> Any:
        return self._call("POST", f"/runs/{run_id}/cancel", {}, "cancel")[1]


def client_from_env(on_call: Callable[[str, str, str, int], None] | None = None) -> S8Client:
    return S8Client(os.environ.get("CONT_S8_URL", ""), token_env=os.environ.get("CONT_S8_TOKEN_ENV") or None, on_call=on_call)


# ---------------------------------------------------------------- 입력 → S8 요청
def validate_input(inp: Any) -> tuple[dict[str, Any] | None, list[str]]:
    """사용자가 입력한 구조화 조건을 검사한다. 값은 모두 SI 단위(m, W/m², K, m²·K/W, W/(m·K)). 단위를 바꿔 주지 않는다."""
    why: list[str] = []
    if not isinstance(inp, dict):
        return None, ["입력 형식이 올바르지 않습니다"]
    out: dict[str, Any] = {}
    for k in _NUM:
        v = inp.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or (v <= 0 and k != "r_area") or (k == "r_area" and v < 0):
            why.append(f"{k}: 유한한 양수가 필요합니다(SI 단위)")
        else:
            out[k] = float(v)
    layers = inp.get("layers")
    if not isinstance(layers, list) or len(layers) != 2:
        why.append("layers: 두 층이 필요합니다(지원 범위: 두 층 + 계면 열저항)")
    else:
        ls = []
        for i, la in enumerate(layers):
            ok = isinstance(la, dict) and isinstance(la.get("material_id"), str) and la["material_id"].strip()
            t, k = (la or {}).get("thickness_m") if isinstance(la, dict) else None, (la or {}).get("k") if isinstance(la, dict) else None
            good = ok and all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0 for x in (t, k))
            if not good:
                why.append(f"layers[{i}]: 재료 ID, 두께(m), 열전도율 k(W/(m·K))가 필요합니다")
            else:
                ls.append({"id": "AB"[i], "material_id": la["material_id"].strip(), "thickness_m": float(t), "k": float(k)})
        out["layers"] = ls
    if why:
        return None, why
    return out, []


def build_request(inp: dict[str, Any], *, caller_ref: str, idempotency_key: str, target_id: str, revision: int) -> dict[str, Any]:
    """S9 v0.1 명세를 만든다. 관측은 넣지 않는다. R_area는 S9 규칙대로 미지수로 선언하되 값은 호출자가 `r_area`로 준다(k도 값으로 준다). 지원 범위 밖이면 S8이 실행 전 거부한다."""
    A, B = inp["layers"]
    spec = {
        "schema_version": "s9/v0.1", "request_id": f"{target_id}-r{revision}", "case_id": CASE_ID, "problem_revision": revision,
        "target": {"target_id": target_id, "geometry_hash": _digest({"layers": inp["layers"], "area": inp["area_m2"]}), "part_id": "interface-AB",
                   "coordinate_frame": "stack_z", "geometry_length_unit": "m"},
        "physics": {"kind": "heat_conduction", "regime": "steady"},
        "area": {"value": inp["area_m2"], "unit": "m^2"},
        "layers": [{"id": x["id"], "thickness": {"value": x["thickness_m"], "unit": "m"}, "material": {"material_id": x["material_id"], "table_version": "nist_cryo_v1"}} for x in (A, B)],
        "interfaces": [{"between": ["A", "B"], "law": "thermal_contact_resistance", "params": {"R_area": {"unknown": True, "unit": "m^2*K/W"}}}],    # S9 v0.1: R_area는 미지수로 선언하고 값은 최상위 r_area로 준다(실제 S8 /check가 요구, 2026-12-04 확인)
        "boundary_conditions": [
            {"where": "A.top", "kind": "heat_flux", "value": {"value": inp["flux_w_m2"], "unit": "W/m^2"}, "source": "cont:user_input"},
            {"where": "B.bottom", "kind": "temperature", "value": {"value": inp["t_bottom_k"], "unit": "K"}, "source": "cont:user_input"}],
        "observations": [], "unknowns": [{"name": "R_area", "unit": "m^2*K/W", "range": [0.0, max(1e-3, 10 * inp["r_area"])], "prior": None, "scale": 1e-05}], "solver_options": {"mesh": {"n_per_layer": 16}, "tol": 1e-08, "time_limit_s": 30}}
    return {"release": RELEASE, "spec": spec,
            "conductivity": {x["id"]: {"value": x["k"], "unit": "W/(m·K)"} for x in (A, B)},
            "r_area": {"value": inp["r_area"], "unit": "m^2*K/W"}, "caller_ref": caller_ref, "idempotency_key": idempotency_key}


# ---------------------------------------------------------------- 저장 레코드


def parse_record(raw: bytes) -> tuple[str, dict[str, Any] | None, str]:
    """저장 파일 바이트 하나에서 (상태, 본문, 설명)을 만든다. 같은 바이트로 해시 대조와 본문 해석을 함께 하므로, 검증한 내용과 읽은 내용이 어긋날 수 없다."""
    try:
        doc = json.loads(raw.decode("utf-8"))
        body, sha = doc["body"], doc["sha256"]
        if doc.get("schema") != SCHEMA or not isinstance(body, dict):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return "unreadable", None, "저장 기록을 읽을 수 없습니다"
    if _digest(body) != sha:
        return "tampered", None, "저장 기록이 자기 해시와 맞지 않습니다(바뀐 파일). 정상 결과로 표시하지 않습니다"
    if body.get("status") == "succeeded" and _digest({"coords": body.get("coords"), "values": body.get("values")}) != body.get("display_sha256"):
        return "tampered", None, "저장된 결과 값이 기록된 해시와 맞지 않습니다. 정상 결과로 표시하지 않습니다"
    return "ok", body, ""


class S8Store:
    """프로젝트 폴더의 `s8_runs/s8r-NNN.json`. 한 레코드 = `{schema, body, sha256}`. tmp+replace로 쓰고, 읽을 때 해시를 다시 확인한다."""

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
        return "s8r-%03d" % ((int(ids[-1][4:]) + 1) if ids else 1)

    def write(self, body: dict[str, Any]) -> dict[str, Any]:
        d = self.dir
        if d is None:
            raise S8Error(0, "no_storage", "저장 폴더가 없는 임시 세션에서는 엔진 결과를 저장할 수 없습니다")
        with self._lock:
            body["updated_at"] = _now()
            doc = {"schema": SCHEMA, "body": body, "sha256": _digest(body)}
            d.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".s8.", suffix=".tmp", dir=str(d))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(doc, f, ensure_ascii=False)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, d / (body["record_id"] + ".json"))
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
        return body

    def read(self, rid: str) -> tuple[str, dict[str, Any] | None, str]:
        """(상태, 본문, 설명). 상태: ok · missing · tampered · unreadable. 정상이 아니면 값을 돌려주지 않는다."""
        d = self.dir
        if d is None or not isinstance(rid, str) or not RID.match(rid):
            return "missing", None, "그 엔진 결과가 이 프로젝트에 없습니다"
        p = d / (rid + ".json")
        if not p.is_file() or p.is_symlink():
            return "missing", None, "그 엔진 결과가 이 프로젝트에 없습니다"
        try:
            raw = p.read_bytes()
        except OSError:
            return "unreadable", None, "저장 기록을 읽을 수 없습니다"
        return parse_record(raw)

    def list(self) -> list[dict[str, Any]]:
        out = []
        for rid in self._ids():
            st, body, why = self.read(rid)
            if body is None:
                out.append({"record_id": rid, "state": st, "reason": why})
            else:
                out.append(summary(body))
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
    keys = ("record_id", "status", "reason", "revision", "caller_ref", "run_id", "release", "created_at", "finished_at", "rerun_of", "superseded", "origin")
    s = {k: b.get(k) for k in keys}
    s["state"] = "ok"
    s["unit"] = b.get("unit")
    s["t_range"] = [min(b["values"]), max(b["values"])] if b.get("values") else None
    return s


def effective_status(b: dict[str, Any], live: bool) -> str:
    """저장된 상태 + 이 서버가 지금 그 실행을 돌리고 있는가. 돌리지 않는 queued·running은 서버 재시작으로 중단된 것이다."""
    st = b.get("status")
    if st in ("queued", "running") and not live:
        return "interrupted"
    return st


# ---------------------------------------------------------------- 실행 관리
class S8Runner:
    """검사 → 실행 → 상태 확인 → 결과 읽기 → 검증 → 저장. 실행은 백그라운드 스레드에서 돌고, 상태는 저장 레코드에 남는다."""

    def __init__(self, client: S8Client, store: S8Store, *, poll_s: float = 0.4, max_wait_s: float = 60.0):
        self.client, self.store, self.poll_s, self.max_wait_s = client, store, poll_s, max_wait_s
        self._live: dict[str, threading.Thread] = {}
        self._lock = threading.RLock()
        client.on_call = lambda m, p, pu, h: self.store.log_call(m, p, pu, h, getattr(self._tl, "rid", None))
        self._tl = threading.local()

    def is_live(self, rid: str) -> bool:
        with self._lock:
            t = self._live.get(rid)
            return bool(t and t.is_alive())

    def check(self, inp: Any) -> dict[str, Any]:
        """입력 검사(실행하지 않는다). ConT 쪽 검사 → S8 /check."""
        clean, why = validate_input(inp)
        if clean is None:
            return {"ok": False, "stage": "cont_input", "reasons": why}
        n = len(self.store._ids()) + 1
        req = build_request(clean, caller_ref=f"project/{self.store.project_id}/rev/{n}", idempotency_key="check-" + secrets.token_hex(6), target_id="cont-" + self.store.project_id, revision=n)
        try:
            self._tl.rid = None
            self.client.check(req)
        except S8Error as e:
            return {"ok": False, "stage": "s8_check", "error": e.to_dict()}
        return {"ok": True, "stage": "s8_check", "release": RELEASE, "scope": SCOPE_LABEL}

    def start(self, inp: Any, *, rerun_of: str | None = None) -> dict[str, Any]:
        clean, why = validate_input(inp)
        if clean is None:
            raise S8Error(400, "cont_input", "입력을 확인해 주세요", {"reasons": why})
        if rerun_of is not None and self.store.read(rerun_of)[1] is None:
            raise S8Error(404, "unknown_record", "다시 계산할 기준 결과를 읽을 수 없습니다")
        with self._lock:
            rid = self.store.next_id()
            rev = int(rid[4:])
            body = {"schema": SCHEMA, "record_id": rid, "project_id": self.store.project_id, "revision": rev, "caller_ref": f"project/{self.store.project_id}/rev/{rev}",
                    "idempotency_key": "cont-" + secrets.token_hex(10), "release": RELEASE, "case_id": CASE_ID, "input": clean, "rerun_of": rerun_of,
                    "status": "queued", "reason": None, "run_id": None, "created_at": _now(), "finished_at": None, "origin": "s8_live",
                    "history": [{"event": "requested", "at": _now()}], "superseded": False,
                    "validation": {"manufacturing_validated": False, "trained_model": False, "human_approval_required": True}}
            self.store.write(body)
            for other in self.store.list():                                      # 이전 개정의 진행 중 실행은 현재 결과가 되지 못한다(끝나도 이력에만 남는다)
                if other.get("record_id") != rid and other.get("status") in ("queued", "running"):
                    ob = self.store.read(other["record_id"])[1]
                    if ob is not None and not ob.get("superseded"):
                        ob["superseded"] = True
                        ob["history"].append({"event": "superseded_by", "at": _now(), "record_id": rid})
                        self.store.write(ob)
            t = threading.Thread(target=self._run, args=(rid,), daemon=True)
            self._live[rid] = t
            t.start()
        return body

    def cancel(self, rid: str) -> dict[str, Any]:
        st, b, why = self.store.read(rid)
        if b is None:
            raise S8Error(404, "unknown_record", why)
        if not b.get("run_id") or b["status"] in TERMINAL:
            raise S8Error(409, "not_cancellable", "이미 끝났거나 아직 실행이 시작되지 않은 결과입니다")
        self._tl.rid = rid
        self.client.cancel(b["run_id"])
        return b

    # -- 내부: 한 실행의 전 과정
    def _run(self, rid: str) -> None:
        self._tl.rid = rid
        _, b, _ = self.store.read(rid)
        if b is None:
            return
        try:
            req = build_request(b["input"], caller_ref=b["caller_ref"], idempotency_key=b["idempotency_key"], target_id="cont-" + b["project_id"], revision=b["revision"])
            req_sha = _digest(req)
            b["request_sha256"] = req_sha
            sub = self._with_retry(lambda: self.client.submit(req))
            with self._lock:
                _, fresh, _ = self.store.read(rid)                                 # start()가 그 사이 superseded로 표시했을 수 있으니 최신 기록 위에 쓴다
                b = fresh or b
                b.update(run_id=sub.get("run_id"), code_sha256=sub.get("code_sha256"), input_sha256=sub.get("input_sha256"), status="running", request_sha256=req_sha, request=req)
                b["history"].append({"event": "submitted", "at": _now(), "run_id": b["run_id"]})
                self.store.write(b)
            deadline = time.time() + self.max_wait_s
            st = sub
            while st.get("status") in ("queued", "running"):
                if time.time() > deadline:
                    raise S8Error(0, "client_wait_timeout", "ConT가 기다리는 시간을 넘었습니다(S8 실행은 계속될 수 있습니다)")
                time.sleep(self.poll_s)
                st = self.client.status(b["run_id"])
            self._finish(rid, st)
        except S8Error as e:
            self._fail(rid, e.code, e.to_dict())
        except Exception as e:                                                   # 예기치 못한 오류도 실패로 기록한다(조용히 사라지지 않게)
            self._fail(rid, "cont_error", {"message": str(e)[:200]})
        finally:
            with self._lock:
                self._live.pop(rid, None)

    def _with_retry(self, fn):
        for i in range(3):
            try:
                return fn()
            except S8Error as e:
                if e.http == 429 and i < 2:                                       # 거부된 요청은 키를 쓰지 않았다: 같은 키로 잠시 뒤 재전송
                    time.sleep(0.5 * (i + 1))
                    continue
                raise

    def _finish(self, rid: str, st: dict[str, Any]) -> None:
        _, b, _ = self.store.read(rid)
        if b is None:
            return
        b["history"].append({"event": "s8_" + str(st.get("status")), "at": _now(), "s8_history": st.get("history")})
        if st.get("caller_ref") != b["caller_ref"]:                                # 화면의 현재 개정과 다른 응답은 버린다(이력에만 남김)
            b.update(status="failed", reason="caller_ref_mismatch", finished_at=_now(), superseded=True)
            return self._save(b)
        if st.get("status") != "succeeded":
            b.update(status=st.get("status") if st.get("status") in TERMINAL else "failed", reason=st.get("reason") or st.get("status"), finished_at=_now())
            return self._save(b)
        res = self.client.result(b["run_id"])
        why = verify_result(b, st, res)
        if why:
            b.update(status="failed", reason="result_verification_failed", finished_at=_now(), verification_error=why)    # 정상 결과로 표시하지 않는다
            return self._save(b)
        summ = res.get("summary") or {}
        b.update(status="succeeded", reason=None, finished_at=_now(), coords=res["coords"], values=res["values"], unit=summ.get("unit"), coord_unit=summ.get("coord_unit"),
                 field=summ.get("field"), artifact=res.get("artifact"), summary=summ, display_sha256=_digest({"coords": res["coords"], "values": res["values"]}),
                 code_sha256=st.get("code_sha256") or b.get("code_sha256"), input_sha256=st.get("input_sha256") or b.get("input_sha256"))
        self._save(b)

    def _fail(self, rid: str, code: str, detail: dict[str, Any]) -> None:
        _, b, _ = self.store.read(rid)
        if b is None:
            return
        b.update(status="failed", reason=code, finished_at=_now(), error=detail)
        b["history"].append({"event": "failed", "at": _now(), "reason": code})
        self._save(b)

    def _save(self, b: dict[str, Any]) -> None:
        """끝난 실행을 저장한다. 그 사이 이전 개정으로 밀려났다면(superseded) 늦은 결과로 이력에만 남기고 현재 결과로 쓰지 않는다."""
        if b.get("superseded") and not any(h.get("event") == "late_result_not_current" for h in b["history"]):
            b["history"].append({"event": "late_result_not_current", "at": _now()})
        self.store.write(b)


def verify_result(b: dict[str, Any], st: dict[str, Any], res: Any) -> str | None:
    """결과를 화면·저장에 쓰기 전 검사. 문제가 있으면 이유를 돌려준다(정상 결과로 표시하지 않는다)."""
    if not isinstance(res, dict) or not isinstance(res.get("coords"), list) or not isinstance(res.get("values"), list):
        return "결과 형식이 올바르지 않습니다"
    if res.get("run_id") != b.get("run_id") or res.get("caller_ref") != b.get("caller_ref"):
        return "결과의 run_id·caller_ref가 요청과 다릅니다"
    n = (res.get("summary") or {}).get("n_nodes")
    if len(res["coords"]) != len(res["values"]) or (isinstance(n, int) and n != len(res["values"])) or not res["values"]:
        return "좌표·값 개수가 맞지 않습니다"
    if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in res["coords"] + res["values"]):
        return "숫자가 아닌 값이 있습니다"
    art, arts = res.get("artifact") or {}, st.get("artifacts") or []
    if not art.get("sha256") or not any(a.get("sha256") == art.get("sha256") for a in arts):
        return "산출물 해시가 상태 응답과 맞지 않습니다"
    if (res.get("summary") or {}).get("unit") != "K":
        return "온도 단위가 K가 아닙니다"
    return None
