"""구멍 판 FEM 결과의 저장 묶음·산출물·복원 분류.

세션 JSON에는 가벼운 '결과 포인터'(형상 버전·조건 묶음·확정/탐색 구분·결과 식별자·계산기·단위·검증 상태·산출물 해시)만 두고,
무거운 근거 카드는 산출물 파일(results/<run_id>.json)에 해시와 함께 둔다. 복원할 때는 저장된 산출물을 먼저 읽어 보여 주고
(재계산하지 않는다), 파일이 없거나 해시가 다르면 그 상태를 알린다. 재계산은 따로 호출하며 항상 새 run_id의 '재계산 결과'가 된다.
탐색 계산은 저장·복원·재계산을 거쳐도 확정 계산이 되지 않는다(계산 방식은 조건 묶음의 status에서만 정한다).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Mapping

from cont.view.phys3d import cad
from cont.view.phys3d import fem_conditions as fc

SCHEMA = "cont.phys3d.fem_result/0.1"
GENERIC_SCHEMA = "cont.phys3d.result/0.1"      # 보·열 결과(같은 포인터·해시·복원 계약, 본문만 종류별)
KNOWN_SCHEMAS = (SCHEMA, GENERIC_SCHEMA)
MAX_ARTIFACT_BYTES = 12_000_000
MAX_POINTERS = 5
UNITS = {"length": "mm", "force": "N", "stress": "MPa", "displacement": "mm"}
POINTER_KEYS = ("run_id", "result_id", "schema", "sha256", "bytes", "cad_version", "calc_mode", "calc_mode_label", "produced", "recomputed_from",
                "condition_set", "cond_sha", "confirmed_record", "solver", "units", "validation", "calculated_at", "headline", "kind", "role", "payload_sha256")
REL_LABEL = {"current": "현재 조건의 결과", "prev_conditions": "이전 조건의 결과", "prev_geometry": "이전 형상의 결과", "previous": "이전 계산 결과"}


def _canon(o: Any) -> str:
    return json.dumps(canon(o), sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=float)   # 화면을 오가며 8000.0이 8000이 돼도 같은 해시


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _raw(o: Any) -> str:
    """산출물 본문 직렬화(숫자를 바꾸지 않는다: 물리값은 정규화·반올림하지 않는다)."""
    return json.dumps(o, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _write_atomic(p: Path, raw: bytes) -> None:
    """고유 임시 파일에 쓰고 fsync한 뒤 교체한다. 중간에 끊겨도 기존 파일이나 반쪽 파일이 정상 결과로 읽히지 않는다. 같은 내용이 이미 있으면 다시 쓰지 않는다."""
    if p.exists() and _sha(p.read_bytes()) == _sha(raw):
        return
    fd, tmp = tempfile.mkstemp(prefix=f".{p.stem}.", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def results_dir() -> Path:
    from cont.view.phys3d import session
    d = session.data_dir().parent / "results"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _artifact_path(run_id: str) -> Path:
    if not (isinstance(run_id, str) and run_id.isalnum() and 8 <= len(run_id) <= 40):
        raise ValueError("run_id 형식이 올바르지 않습니다")
    return results_dir() / f"{run_id}.json"


FIELD_DISPLAY_NOTE = "3D 화면에 입히는 코드가 아직 연결되지 않아 표시하지 않습니다(저장·무결성 검사·불러오기까지만 연결)"
FIELD_NAMES = {"displacement_mm": "변위(절점 x,y,z)", "von_mises_MPa": "폰 미제스 응력(절점)", "principal_MPa": "주응력(절점, 오름차순)"}


def _pack(a: Any, dtype: str) -> dict[str, Any]:
    """배열을 값 그대로(반올림 없이) 저장한다: 리틀엔디언 바이트의 base64 + 모양 + 배열별 sha256."""
    import numpy as np
    arr = np.ascontiguousarray(np.asarray(a), dtype=dtype)
    raw = arr.tobytes()
    return {"dtype": arr.dtype.str, "shape": list(arr.shape), "b64": base64.b64encode(raw).decode("ascii"), "sha256": _sha(raw)}


def _unpack(spec: Mapping[str, Any]) -> Any:
    import numpy as np
    raw = base64.b64decode(str(spec["b64"]).encode("ascii"), validate=True)
    if _sha(raw) != spec.get("sha256"):
        raise ValueError("배열 해시가 저장 때와 다름")
    arr = np.frombuffer(raw, dtype=np.dtype(spec["dtype"]))
    shape = tuple(int(x) for x in spec["shape"])
    if int(np.prod(shape, dtype=np.int64)) != arr.size:
        raise ValueError("배열 모양이 바이트 수와 맞지 않음")
    return arr.reshape(shape).copy()


def pack_mesh_fields(res: Mapping[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """solve_plate 결과의 격자(절점·사면체·경계 삼각형 참조)와 결과 필드(변위·응력)를 산출물용으로 묶는다. 내부 배열이 없으면 (None, None)."""
    if res.get("_p") is None or res.get("_tet") is None or res.get("_uvert") is None:
        return None, None
    tri = res.get("_tri_ref") or {}
    refs = sorted({str(v) for v in tri.values()})
    idx = {r: i for i, r in enumerate(refs)}
    keys = sorted(tri)
    mesh = {"nodes_mm": _pack(res["_p"], "<f8"), "tets": _pack(res["_tet"], "<i4"),
            "boundary_tris": _pack([list(k) for k in keys], "<i4"),
            "boundary_tri_ref_index": _pack([idx[str(tri[k])] for k in keys], "<i4"), "boundary_refs": refs,
            "frame": "해석 좌표(CAD) mm", "order_note": "꼭짓점 절점(2차 요소의 중간 절점은 저장하지 않음)"}
    fields = {"displacement_mm": _pack(res["_uvert"], "<f8"), "von_mises_MPa": _pack(res["_vm"], "<f8"), "principal_MPa": _pack(res["_pr"], "<f8"),
              "units": {"displacement_mm": "mm", "von_mises_MPa": "MPa", "principal_MPa": "MPa"},
              "recovery": str(res.get("stress_recovery") or ""), "note": "계산기 출력 배열을 그대로 저장한 값(반올림·보정 없음)"}
    return mesh, fields


def load_fields(b: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """읽은 산출물(read가 해시를 확인한 것)에서 격자·필드 배열을 꺼낸다. 상태: ok | not_stored | integrity_failed. 배열별 해시·모양·색인 범위를 모두 검사한다."""
    m, f = b.get("mesh"), b.get("fields")
    if not isinstance(m, Mapping) or not isinstance(f, Mapping):
        return "not_stored", {"reason": "이 결과에는 격자·결과 필드가 저장돼 있지 않음(이전 형식)"}
    try:
        import numpy as np
        p, t = _unpack(m["nodes_mm"]), _unpack(m["tets"])
        tris, tri_ref = _unpack(m["boundary_tris"]), _unpack(m["boundary_tri_ref_index"])
        arrays = {k: _unpack(f[k]) for k in FIELD_NAMES}
        nv = p.shape[0]
        if p.ndim != 2 or p.shape[1] != 3 or t.ndim != 2 or t.shape[1] != 4 or not (t.size and 0 <= t.min() and t.max() < nv):
            raise ValueError("절점·사면체 모양 또는 색인이 맞지 않음")
        if arrays["displacement_mm"].shape != (nv, 3) or arrays["principal_MPa"].shape != (nv, 3) or arrays["von_mises_MPa"].shape != (nv,):
            raise ValueError("결과 필드 모양이 절점 수와 맞지 않음")
        if len(tris) != len(tri_ref) or (tris.size and not (0 <= tris.min() and tris.max() < nv)):
            raise ValueError("경계 삼각형이 맞지 않음")
        if not all(np.isfinite(a).all() for a in arrays.values()) or not np.isfinite(p).all():
            raise ValueError("유한하지 않은 값이 있음")
    except Exception as e:                                       # 형식·해시·범위 어느 하나라도 틀리면 쓰지 않는다
        return "integrity_failed", {"reason": f"{type(e).__name__}: {str(e)[:160]}"}
    return "ok", {"nodes_mm": p, "tets": t, "boundary_tris": tris, "boundary_tri_ref_index": tri_ref, "boundary_refs": list(m.get("boundary_refs") or []), **arrays}


def fields_status(b: Mapping[str, Any]) -> dict[str, Any]:
    """분류 결과에 붙일 요약(배열 값은 싣지 않는다). display는 화면 연결 여부를 그대로 알린다."""
    st, d = load_fields(b)
    if st != "ok":
        return {"status": st, "reason": d.get("reason"), "display": FIELD_DISPLAY_NOTE}
    return {"status": "ok", "nodes": int(d["nodes_mm"].shape[0]), "tets": int(d["tets"].shape[0]), "boundary_tris": int(d["boundary_tris"].shape[0]),
            "fields": list(FIELD_NAMES), "units": {"displacement_mm": "mm", "von_mises_MPa": "MPa", "principal_MPa": "MPa"},
            "vm_max_MPa": float(d["von_mises_MPa"].max()), "ux_max_mm": float(abs(d["displacement_mm"][:, 0]).max()), "display": FIELD_DISPLAY_NOTE}



def store(out: Mapping[str, Any], *, produced: str = "calculated", recomputed_from: str | None = None) -> dict[str, Any]:
    """fem_conditions.run_conditions의 결과를 산출물 파일로 쓰고 세션에 둘 포인터를 돌려준다."""
    res, card = out["result"], out["card"]
    cset = fc._json_safe(card["condition_set"])
    calc_mode = "exploratory" if cset.get("status") == "ready_exploratory" else "confirmed"
    run_id = hashlib.sha256(f"{time.time_ns()}{os.getpid()}{_canon(cset)}".encode()).hexdigest()[:20]
    tools = fc._json_safe(res.get("tools") or {})
    mesh = res.get("mesh") or {}
    solver = {"method": "3D 사면체 2차 요소 선형 탄성 정적", "tools": tools, "model": res.get("model"),
              "mesh": {k: mesh.get(k) for k in ("tets", "hole_size_mm", "far_size_mm", "transition_mm")}}
    validation = {"status": "미검증: 격자 수렴·기준 비교가 이 결과에 연결되지 않음", "manufacturing_validated": False, "trained_model": False,
                  "note": "저장·복원·재계산은 검증 상태를 바꾸지 않는다"}
    bundle = {"schema": SCHEMA, "run_id": run_id, "result_id": _sha(_canon([res["cad_version"], cset, calc_mode, tools]).encode())[:16],
              "produced": produced, "recomputed_from": recomputed_from, "calc_mode": calc_mode, "calc_mode_label": fc.MODE_LABEL[calc_mode],
              "cad_version": res["cad_version"], "condition_set": cset, "cond_sha": _sha(_canon(cset).encode()), "confirmed_record": fc.confirmed_record(cset) if "conditions" in cset else None,
              "assumptions": fc._json_safe(card.get("assumptions") or []), "solver": solver, "units": UNITS, "validation": validation,
              "calculated_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "card": fc._json_safe(card)}
    mesh_pack, field_pack = pack_mesh_fields(res)
    if mesh_pack is not None:
        bundle["mesh"], bundle["fields"] = mesh_pack, field_pack
    raw = _canon(bundle).encode()
    p = _artifact_path(run_id)
    _write_atomic(p, raw)
    ptr = {k: bundle[k] for k in POINTER_KEYS if k in bundle}
    ptr.update({"sha256": _sha(raw), "bytes": len(raw), "headline": card["result"][:300]})
    return ptr


def put_result(kind: str, payload: Mapping[str, Any], *, conditions: Mapping[str, Any], version: str | None, solver: Mapping[str, Any], units: Mapping[str, Any],
               calculated_at: str | None, role: str = "current", produced: str = "calculated", recomputed_from: str | None = None, headline: str = "",
               calc_mode: str = "confirmed") -> dict[str, Any]:
    """보·열 계산 결과를 산출물 파일로 쓰고 세션에 둘 포인터를 돌려준다(FEM과 같은 포인터·해시 계약).

    result_id는 같은 입력·계산기 조합이면 같은 값(결과의 정체), run_id는 결과 ID와 본문 해시·계산 시각으로 정해 같은 저장을 다시 해도 같은 파일이다.
    그래서 복원 뒤 다시 저장해도 결과 ID·원래 계산 시각·산출물 해시가 유지되고, 재계산은 계산 시각이 달라 새 run_id·'recomputed' 기록이 된다."""
    if kind not in ("beam", "heat"):
        raise ValueError("보·열 결과만 이 경로로 저장합니다")
    payload = canon(payload)                                   # 정수값 실수만 정수로 쓴다(8000.0→8000: 값은 그대로, 화면을 오가도 같은 해시). 그 밖의 값은 반올림하지 않는다
    conditions = canon(dict(conditions))
    psha = _sha(_raw(payload).encode())
    result_id = _sha(_canon([kind, version, conditions, calc_mode, solver]).encode())[:16]
    run_id = _sha(_canon([result_id, psha, calculated_at, produced, recomputed_from, role]).encode())[:20]
    bundle = {"schema": GENERIC_SCHEMA, "kind": kind, "role": role, "run_id": run_id, "result_id": result_id, "produced": produced, "recomputed_from": recomputed_from,
              "calc_mode": calc_mode, "cad_version": version, "condition_set": None, "conditions": dict(conditions), "cond_sha": _sha(_canon(conditions).encode()),
              "solver": dict(solver), "units": dict(units), "calculated_at": calculated_at, "headline": headline[:300],
              "validation": {"status": "미검증: 계산기 출력을 그대로 저장함(저장·복원·재계산은 검증 상태를 바꾸지 않음)", "manufacturing_validated": False, "trained_model": False},
              "payload_sha256": psha, "payload": payload}
    raw = _raw(bundle).encode()
    if len(raw) > MAX_ARTIFACT_BYTES:
        raise ValueError("결과가 너무 커서 저장하지 않았습니다")
    _write_atomic(_artifact_path(run_id), raw)
    ptr = {k: bundle[k] for k in POINTER_KEYS if k in bundle and bundle[k] is not None}
    ptr.update({"sha256": _sha(raw), "bytes": len(raw), "calculated_at": calculated_at})
    return ptr


def read(ptr: Mapping[str, Any]) -> tuple[str, dict[str, Any] | None]:
    """산출물 파일 상태: ok | missing | hash_mismatch | unreadable. 해시가 다르면 내용을 쓰지 않는다."""
    try:
        p = _artifact_path(str(ptr.get("run_id")))
    except ValueError:
        return "unreadable", None
    if not p.exists():
        return "missing", None
    raw = p.read_bytes()
    if _sha(raw) != ptr.get("sha256"):
        return "hash_mismatch", None
    try:
        b = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return "unreadable", None
    if not isinstance(b, dict) or b.get("schema") not in KNOWN_SCHEMAS:
        return "unsupported_schema", None              # 읽을 수 없는 형식: 파일은 그대로 두고 이유만 알린다
    if b["schema"] == GENERIC_SCHEMA and _sha(_raw(b.get("payload")).encode()) != b.get("payload_sha256"):
        return "hash_mismatch", None
    return "ok", b


def sanitize(pointers: Any) -> list[dict[str, Any]]:
    """세션에 저장하기 전 포인터 정리. 허용 키만 남기고, 산출물이 읽히면 계산 방식·버전·해시를 산출물 값으로 덮어 쓴다(화면이 탐색 결과를 확정으로 바꿀 수 없다)."""
    out: list[dict[str, Any]] = []
    for p in (pointers or [])[:MAX_POINTERS]:
        if not isinstance(p, Mapping):
            continue
        q = {k: p[k] for k in POINTER_KEYS if k in p}
        st, b = read(q)
        if b is not None:
            for k in ("calc_mode", "calc_mode_label", "cad_version", "result_id", "produced", "recomputed_from", "cond_sha", "calculated_at"):
                q[k] = b.get(k)
        out.append(q)
    return out


def _conds_equal(a: Mapping[str, Any] | None, b: Mapping[str, Any] | None) -> bool:
    return _canon((a or {}).get("conditions") or {}) == _canon((b or {}).get("conditions") or {})


def classify(pointers: list[Mapping[str, Any]], current_version: str | None, current_saved: Mapping[str, Any] | None, include_cards: bool = False, aliases: tuple[str | None, ...] = ()) -> list[dict[str, Any]]:
    """각 포인터를 현재 상태와 대조한다. 파일 상태(ok/missing/hash_mismatch)와 관계(현재 조건·이전 조건·이전 형상·이전 계산)를 알려 준다."""
    out = []
    first_current_seen = False
    same = {v for v in (current_version, *aliases) if v}
    for p in pointers or []:
        st, b = read(p)
        if current_version is None or p.get("cad_version") not in same:
            rel = "prev_geometry"
        elif not _conds_equal(p.get("confirmed_record"), current_saved):
            rel = "prev_conditions"
        elif first_current_seen:
            rel = "previous"
        else:
            rel, first_current_seen = "current", True
        item = {k: p.get(k) for k in POINTER_KEYS if k not in ("condition_set",)}
        item.update({"assumptions": ((p.get("condition_set") or {}).get("assumptions") or []), "file_status": st, "relation": rel, "relation_label": REL_LABEL[rel], "restored_from_file": st == "ok",
                     "kind_label": p.get("calc_mode_label") or ("탐색 계산" if p.get("calc_mode") == "exploratory" else "확정 계산"),
                     "can_recompute": bool(p.get("condition_set")) and p.get("cad_version") in same})
        if b is not None and b.get("schema") == SCHEMA:
            item["fields"] = fields_status(b)
        if include_cards and b is not None:
            item["card"] = b["card"]
        out.append(item)
    return out


def canon(o: Any) -> Any:
    """조건 묶음 해시용 숫자 정규화: 화면(JSON)을 오가며 8000.0이 8000이 돼도 같은 해시가 되게 정수값 실수는 정수로. 형상 버전 계산에는 쓰지 않는다."""
    if isinstance(o, float) and o.is_integer():
        return int(o)
    if isinstance(o, dict):
        return {k: canon(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [canon(v) for v in o]
    return o


def plate_model(params: Mapping[str, Any], holes: list[Mapping[str, Any]], feats: list[Mapping[str, Any]]) -> cad.CadModel:
    """FEM·복원이 같은 형상 버전을 얻도록 한곳에서 모델을 만든다(치수·구멍·연산을 받은 그대로 쓴다: 버전은 CAD와 같은 해시)."""
    dims = {"lx": float(params["lx"]), "ly": float(params["ly"]), "thickness": float(params["thickness"])}
    hs = [{"d": float(h["d"]), "x": float(h["x"]), "y": float(h["y"])} for h in holes or []]   # cad.build와 같은 표기(구멍 숫자를 실수로) — FEM 결과의 형상 버전이 화면 CAD 버전과 같아야 한다
    return cad.CadModel("plate", dims, hs, [], None, [dict(f) for f in feats or []])


def legacy_version(kind: str, params: Mapping[str, Any], holes: list[Mapping[str, Any]], feats: list[Mapping[str, Any]]) -> str | None:
    """구멍 숫자를 받은 그대로(정수 표기) 해시하던 이전 표기의 버전. 이 표기로 저장된 결과를 '이전 형상'으로 잘못 분류하지 않기 위한 별칭."""
    if kind != "heat":
        return None
    try:
        dims = {"lx": float(params["lx"]), "ly": float(params["ly"]), "thickness": float(params["thickness"])}
        return cad.CadModel("plate", dims, [dict(h) for h in holes or []], [], None, [dict(f) for f in feats or []]).version
    except (KeyError, TypeError, ValueError):
        return None


def current_version(kind: str, params: Mapping[str, Any], holes: list[Mapping[str, Any]], feats: list[Mapping[str, Any]]) -> str | None:
    """화면 상태에서 현재 형상 버전(치수·구멍·형상 연산 해시, CAD 엔진 없이). 판이 아니면 None."""
    if kind != "heat":
        return None
    try:
        return plate_model(params, holes, feats).version
    except (KeyError, TypeError, ValueError):
        return None


def recompute(ptr: Mapping[str, Any], kind: str, params: Mapping[str, Any], holes: list[Mapping[str, Any]], feats: list[Mapping[str, Any]]) -> dict[str, Any]:
    """저장된 조건 묶음으로 다시 계산한다. 같은 형상 버전일 때만, 계산 방식(확정/탐색)은 그대로 두고 새 run_id의 '재계산 결과'로 기록한다."""
    cur = current_version(kind, params, holes, feats)
    if cur is None or ptr.get("cad_version") not in (cur, legacy_version(kind, params, holes, feats)):
        raise ValueError(f"저장된 결과의 형상 버전({ptr.get('cad_version')})이 현재 형상({cur})과 달라 다시 계산하지 않았습니다. 현재 형상에서 조건을 새로 정해 주세요.")
    cset = ptr.get("condition_set")
    if not cset or _sha(_canon(cset).encode()) != ptr.get("cond_sha"):
        raise ValueError("저장된 조건 묶음이 없거나 저장 때와 달라 다시 계산하지 않았습니다")
    model = plate_model(params, holes, feats)
    out = fc.run_conditions(cset, model)
    return store(out, produced="recomputed", recomputed_from=ptr.get("run_id"))
