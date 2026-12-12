"""범용 작업 공간의 대상(target): 열기·부위 선택·대화·재료 연결·메모·실행 이력·저장.

계산 엔진이 없는 대상도 열고 고르고 대화하고 저장할 수 있다. 계산은 엔진이 있는 대상(보·구멍 판)에만 하며,
없는 대상의 계산 요청은 '계산 미지원'으로 거절한다(보 모델로 바꿔 계산하지 않는다).
수치는 형상에서 잰 값(경계 상자·면적·부피)만 쓰고 물리 해석 값은 만들지 않는다(C1).
저장 위치는 CONT_PHYS3D_DATA/targets. 대상 파일은 개정 번호를 가진다.

저장은 '읽고-고치고-쓰기'를 대상마다 잠금 안에서 최신 기록에 대해 한다(`_mutate`). AI 응답을 기다리는 동안이나 다른 탭에서 바뀐 재료·메모·이력은
응답을 저장할 때 사라지지 않는다. 메모·대화·실행 이력은 덧붙이기라 충돌하지 않고, 재료·조건처럼 덮어쓰는 항목만 '내가 본 개정 이후에 같은 항목이
바뀌었는지'를 저장 시점에 확인해 충돌이면 409로 거절한다(다른 항목의 변경은 막지 않는다).
CAD 원본은 `cad_original`에 그대로 보관하고 파일 지문·대상 ID·부위·개정을 이 기록에 연결한다. 단위가 확정되지 않은 값은 치수로 내보내지 않고 계산에 쓰지 않는다.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = "cont.phys3d.target/0.1"
MAX_BYTES = 8_000_000
_ID = re.compile(r"^tgt-[0-9a-f]{12}$")
MATERIAL_NAMES = ("steel", "aluminum", "copper", "silicon", "unset")


class TargetError(Exception):
    pass


class TargetConflict(TargetError):
    def __init__(self, current: int) -> None:
        super().__init__(f"다른 곳에서 먼저 저장했습니다(현재 개정 {current}). 새로고침한 뒤 다시 시도하세요.")
        self.current = current


def root() -> Path:
    from cont.view.phys3d import session
    d = session.data_dir().parent / "targets"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _atomic(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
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


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _new_id(seed: bytes) -> str:
    return "tgt-" + hashlib.sha256(seed + str(time.time_ns()).encode()).hexdigest()[:12]


_CTX = threading.local()


class project_scope:
    """요청 하나 동안 '요청한 프로젝트'를 정한다(대상 읽기·쓰기·목록이 이 값으로 경계를 확인한다)."""
    def __init__(self, project: Any) -> None:
        self.project = str(project or "")[:80]

    def __enter__(self) -> "project_scope":
        self.prev = getattr(_CTX, "project", "")
        _CTX.project = self.project
        return self

    def __exit__(self, *a: Any) -> None:
        _CTX.project = self.prev


def current_project() -> str:
    return getattr(_CTX, "project", "")


class ProjectMismatch(TargetError):
    """프로젝트 경계: 대상이 속한 프로젝트와 요청 프로젝트가 다르다(이 계층에는 사용자 신원이 없고, reviews와 같은 프로젝트 범위 규칙을 쓴다)."""


def _read(tid: str, project: Any = None) -> dict[str, Any]:
    if not _ID.match(tid or ""):
        raise TargetError("대상 ID 형식이 올바르지 않습니다")
    f = root() / f"{tid}.json"
    if not f.exists():
        raise TargetError(f"대상 {tid}을(를) 찾을 수 없습니다")
    rec = json.loads(f.read_text(encoding="utf-8"))
    pj = rec.get("project_id") or ""
    if pj and str(current_project() if project is None else project) != pj:
        raise ProjectMismatch("이 대상은 다른 프로젝트에 속해 있어 이 프로젝트에서 열거나 바꿀 수 없습니다")
    return rec


_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock(tid: str) -> threading.RLock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(tid, threading.RLock())


def _mutate(tid: str, fn: Any, project: Any = None) -> tuple[dict[str, Any], Any]:
    """대상 잠금 안에서 최신 기록을 읽어 fn(rec)을 적용하고 저장한다. fn이 예외를 내면 아무것도 쓰지 않는다."""
    with _lock(tid):
        rec = _read(tid, project)
        out = fn(rec)
        _write(rec)
        return rec, out


def _write(rec: dict[str, Any]) -> None:
    rec["revision"] = int(rec.get("revision", 0)) + 1
    rec["updated_at"] = _now()
    _atomic(root() / f"{rec['target_id']}.json", json.dumps(rec, ensure_ascii=False).encode("utf-8"))


def _check_base(rec: dict[str, Any], base: Any) -> None:
    if base is not None and int(base) != int(rec["revision"]):
        raise TargetConflict(int(rec["revision"]))




def _check_field(entry: dict[str, Any] | None, base: Any, current_rev: int) -> None:
    """덮어쓰는 항목의 충돌 검사: 내가 본 개정(base) 이후에 이 항목이 바뀌었으면 거절한다. 항목이 없거나 base가 없으면 통과."""
    if base is not None and entry and int(entry.get("rev", 0)) > int(base):
        raise TargetConflict(current_rev)


# 계산기가 지원하는 형상·조건 범위(화면과 AI 답변에 그대로 보인다). 이 밖은 계산하지 않고 이유를 알린다.
SUPPORT_RANGE = ("지원 범위: STEP으로 가져온 솔리드 하나, 두께 방향이 Z축인 직사각형 판 + 두께를 관통하는 원형 구멍(0개 이상), 선형 탄성·정적·작은 변형·등방 재료(강재·알루미늄·구리 또는 E·ν 직접 입력), "
                 "한 끝면 균일 인장 + 반대 끝면 길이 방향 구속. 포켓·단차·필렛·막힌 구멍·곡면·여러 부품·STL은 계산하지 않습니다. 임의 CAD를 다른 형상으로 바꿔 계산하지 않습니다.")
MATERIAL_PROPS = {"steel": ("강재", 200000.0, 0.30), "aluminum": ("알루미늄", 69000.0, 0.33), "copper": ("구리", 117000.0, 0.34)}
LOAD_FACES = ("edge.x0", "edge.x1", "edge.y0", "edge.y1")
FACE_LABEL = {"top": "윗면", "bottom": "아랫면", "edge.x0": "끝면 x0", "edge.x1": "끝면 x1", "edge.y0": "끝면 y0", "edge.y1": "끝면 y1"}
UNIT_TO_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "inch": 25.4}
SOLVER_TAG = "gen_calc/1"


def solver_for(kind: str, plate: dict[str, Any] | None = None, reason: str = "") -> dict[str, Any]:
    if plate and plate.get("supported"):
        return {"supported": True, "kind": "plate_with_holes", "range": SUPPORT_RANGE,
                "plate": {k: plate[k] for k in ("lx", "ly", "thickness", "holes", "bbox_origin")}, "refs": plate["refs"]}
    why = reason or (plate or {}).get("reason") or "연결된 계산 엔진이 없습니다"
    return {"supported": False, "reason": "계산 미지원", "detail": f"{why}. 열기·부위 선택·대화·재료 연결·저장은 가능합니다. {SUPPORT_RANGE}"}


def _unit_state(out: dict[str, Any], fmt: str) -> dict[str, Any]:
    u = out.get("unit") or {}
    if fmt == "step" and u.get("declared"):
        # gmsh는 STEP에 선언된 길이 단위를 mm로 바꿔 읽는다(시험으로 확인: 미터 선언 파일의 치수가 ×1000으로 읽힘)
        return {"status": "declared", "value": "mm", "declared": u["declared"], "scale_to_mm": 1.0,
                "basis": f"STEP 파일에 길이 단위 {u['declared']}가 선언되어 있고, 읽을 때 mm로 환산했습니다"}
    why = "STL 파일에는 단위 정보가 없습니다" if fmt == "stl" else "STEP 파일에서 길이 단위 선언을 찾지 못했습니다"
    return {"status": "unconfirmed", "value": None, "declared": None, "scale_to_mm": None, "basis": why + ". 사용자가 단위를 확인하기 전에는 치수를 실제 길이로 쓰지 않습니다"}


def _unit_rec(rec: dict[str, Any]) -> dict[str, Any]:
    """저장된 단위 상태. 옛 기록은 문자열(예: 'mm(...)')이라 단위 확정 근거가 없다: 빈 상태로 보고 치수를 실제 길이로 쓰지 않는다."""
    u = (rec.get("source") or {}).get("unit")
    return u if isinstance(u, dict) else {}


def _scale(rec: dict[str, Any]) -> float | None:
    s = _unit_rec(rec).get("scale_to_mm")
    return float(s) if s else None


def _part_key(p: dict[str, Any]) -> str:
    return hashlib.sha1(json.dumps([p["kind"], [round(v, 4) for v in p["bbox"]], round(p.get("area_mm2") or 0, 3)]).encode()).hexdigest()[:10]


def _public(rec: dict[str, Any], mesh: bool = False) -> dict[str, Any]:
    out = {k: v for k, v in rec.items() if k not in ("mesh_file",)}
    s = _scale(rec)
    parts = []
    for p in rec.get("parts", []):
        q = {k: v for k, v in p.items() if k != "pos"}
        if rec.get("kind") == "cad":
            q["raw"] = {"bbox": p["bbox"], "area": p["area_mm2"], "volume": p["volume_mm3"], "note": "파일 단위 그대로의 값(단위 확정 전에는 mm가 아님)"}
            if s is None:
                q.update(bbox=None, area_mm2=None, volume_mm3=None, dims_confirmed=False)
            else:
                q.update(bbox=[v * s for v in p["bbox"]], area_mm2=p["area_mm2"] * s * s, volume_mm3=None if p["volume_mm3"] is None else p["volume_mm3"] * s ** 3, dims_confirmed=True)
        parts.append(q)
    out["parts"] = parts
    out["runs"] = [({**x, "file_state": _file_state(x)} if x.get("state") == "done" else x) for x in rec.get("runs", [])]     # 화면이 열 수 없는 결과의 수치를 카드·이력·비교표에 정상 값처럼 쓰지 않도록 실행마다 파일 상태를 붙인다
    out["material_props"] = {k: list(v) for k, v in MATERIAL_PROPS.items()}
    out["current_fingerprint"] = current_fingerprint(rec) if rec.get("kind") == "cad" else None
    if rec.get("kind") == "cad":
        out["bbox_raw"] = rec.get("bbox")
        out["bbox"] = None if s is None else [v * s for v in rec["bbox"]]
    if mesh:
        out["mesh"] = json.loads((root() / rec["mesh_file"]).read_text(encoding="utf-8")) if rec.get("mesh_file") else {}
    return out


def create_blank(name: str) -> dict[str, Any]:
    name = (name or "").strip()[:80] or "새 작업"
    rec = {"schema": SCHEMA, "target_id": _new_id(name.encode()), "name": name, "kind": "blank", "source": None, "parts": [], "solver": solver_for("blank", reason="아직 CAD가 연결되지 않았습니다"),
           "notes": [], "chat": [], "materials": {}, "conditions": None, "runs": [], "reviews": [], "layout": {"rev": 0, "panels": {}, "active": None},
           "project_id": current_project(), "created_at": _now(), "revision": 0}
    _write(rec)
    return _public(rec)


def _read_cad(filename: str, b64: str) -> tuple[str, bytes, dict[str, Any]]:
    fn = os.path.basename(filename or "")
    ext = fn.rsplit(".", 1)[-1].lower() if "." in fn else ""
    fmt = {"step": "step", "stp": "step", "stl": "stl"}.get(ext)
    if not fmt:
        raise TargetError("지원하는 형식은 STEP(.step·.stp)과 STL(.stl)입니다")
    try:
        raw = base64.b64decode(b64 or "", validate=True)
    except ValueError:
        raise TargetError("파일 내용을 읽을 수 없습니다(base64)")
    if not raw or len(raw) > MAX_BYTES:
        raise TargetError(f"파일이 비었거나 {MAX_BYTES // 1_000_000} MB를 넘습니다")
    out = _worker("cont.view.phys3d.gen_import", [fmt], raw, fmt)
    if out.get("error"):
        raise TargetError("CAD를 읽지 못했습니다: " + out["error"])
    if not out.get("parts"):
        raise TargetError("읽은 부위가 없습니다")
    return fmt, raw, out


def _env() -> dict[str, str]:
    return {**os.environ, "PYTHONPATH": os.pathsep.join(x for x in [str(Path(__file__).resolve().parents[3])] + os.environ.get("PYTHONPATH", "").split(os.pathsep) if x)}


def _worker(module: str, args: list[str], payload: Any, fmt: str = "", timeout: int = 120) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as td:
        argv = [sys.executable, "-m", module]
        stdin = None
        if module.endswith("gen_import"):
            p = Path(td) / ("in." + fmt)
            p.write_bytes(payload)
            argv += [str(p), fmt]
        else:
            stdin = json.dumps(payload)
        try:
            r = subprocess.run(argv, input=stdin, capture_output=True, text=True, timeout=timeout, cwd=td, env=_env())
        except subprocess.TimeoutExpired:
            raise TargetError(f"작업이 시간 안에 끝나지 않았습니다({timeout}초)")
    try:
        return json.loads(r.stdout or "{}")
    except ValueError:
        raise TargetError("작업 결과를 해석하지 못했습니다: " + (r.stderr or "")[-160:])


def _fill_cad(rec: dict[str, Any], fn: str, fmt: str, raw: bytes, out: dict[str, Any]) -> None:
    """읽은 CAD를 대상 기록에 채운다(새로 가져오기·빈 작업에 붙이기 공통). 원본 보관·연결도 여기서 한다."""
    parts = out["parts"]
    tid = rec["target_id"]
    mesh_file = f"{tid}.mesh.json"
    _atomic(root() / mesh_file, json.dumps({str(p["id"]): p["pos"] for p in parts}).encode())
    from cont.view.phys3d import cad_original
    orig = cad_original.put(raw, fmt)
    bb = [min(p["bbox"][i] for p in parts) for i in range(3)] + [max(p["bbox"][i + 3] for p in parts) for i in range(3)]
    for p in parts:
        p["key"] = _part_key({**p, "kind": p["kind"]})
    plate = out.get("plate") if fmt == "step" else {"supported": False, "reason": "STL은 평면·원통 같은 면 정보가 없어 구멍 판으로 인식할 수 없습니다(STEP이 필요합니다)"}
    if plate and plate.get("supported") and plate["frame"]["thin_axis"] != 2:
        plate = {"supported": False, "reason": "두께 방향이 Z축(위)인 판만 연결되어 있습니다(결과 색 표시가 위에서 본 판 기준입니다)"}
    rec.update(kind="cad", parts=[{k: v for k, v in p.items()} for p in parts], bbox=bb, mesh_file=mesh_file)
    rec["source"] = {"filename": fn, "format": fmt, "sha256": orig["sha256"], "bytes": len(raw), "reader": out.get("engine"), "unit": _unit_state(out, fmt),
                     "original": {**orig, "linked": {"target_id": tid, "revision_at_import": int(rec.get("revision", 0)) + 1, "part_ids": [p["id"] for p in parts],
                                                       "part_keys": {str(p["id"]): p["key"] for p in parts}}}}
    rec["solver"] = solver_for("cad", plate)
    if plate and plate.get("supported"):
        rec["solver"]["plate_scale_note"] = "형상 인식 값은 파일 단위 그대로이며, 단위가 확정되면 mm로 환산해 계산합니다"


def import_cad(filename: str, b64: str, name: str = "") -> dict[str, Any]:
    fn = os.path.basename(filename or "")
    fmt, raw, out = _read_cad(filename, b64)
    rec = {"schema": SCHEMA, "target_id": _new_id(raw[:64]), "name": (name or fn).strip()[:80], "kind": "blank", "source": None, "parts": [],
           "notes": [], "chat": [], "materials": {}, "conditions": None, "runs": [], "reviews": [], "layout": {"rev": 0, "panels": {}, "active": None},
           "project_id": current_project(), "created_at": _now(), "revision": 0}
    _fill_cad(rec, fn, fmt, raw, out)
    _write(rec)
    return _public(rec)


def attach_cad(tid: str, filename: str, b64: str) -> dict[str, Any]:
    """'새 작업'으로 만든 빈 공간에 CAD를 붙인다. 이미 CAD가 있으면 거절하고 덮어쓰지 않는다. 그동안 쌓인 메모·대화는 그대로 둔다."""
    fn = os.path.basename(filename or "")
    fmt, raw, out = _read_cad(filename, b64)

    def f(rec: dict[str, Any]) -> None:
        if rec.get("kind") != "blank" or rec.get("parts"):
            raise TargetError("이 작업에는 이미 CAD가 연결되어 있습니다. 다른 CAD는 새 작업으로 가져오세요")
        _fill_cad(rec, fn, fmt, raw, out)
        rec["source"]["original"]["linked"]["revision_at_import"] = int(rec["revision"]) + 1
    rec, _ = _mutate(tid, f)
    return _public(rec)


def set_unit(tid: str, unit: str, base: Any = None) -> dict[str, Any]:
    """단위가 확정되지 않은 CAD(STL, 단위 선언 없는 STEP)의 길이 단위를 사용자가 확인한다. 선언된 단위는 바꾸지 않는다."""
    if unit not in UNIT_TO_MM:
        raise TargetError("단위는 mm·cm·m·inch 중에서 고르세요")

    def f(rec: dict[str, Any]) -> None:
        u = (rec.get("source") or {}).get("unit")
        if rec.get("kind") != "cad" or not u:
            raise TargetError("CAD가 연결된 작업에서만 단위를 정합니다")
        if not isinstance(u, dict):
            u = {}                                          # 옛 형식(문자열) 기록: 확정된 단위가 아니므로 사용자가 새로 정할 수 있다
        if u.get("status") == "declared":
            raise TargetError(f"이 파일에는 단위({u['declared']})가 선언되어 있어 바꾸지 않습니다")
        _check_field(u, base, int(rec["revision"]))
        rec["source"]["unit"] = {"status": "confirmed", "value": unit, "declared": None, "scale_to_mm": UNIT_TO_MM[unit], "rev": int(rec["revision"]) + 1, "at": _now(),
                                 "basis": f"사용자가 파일 길이 단위를 {unit}로 확인했습니다(파일에는 단위 정보가 없습니다)"}
        rec["runs"] = [r for r in rec.get("runs", [])]    # 이미 있는 이력은 그대로(단위 확정 전에는 계산하지 않았으므로 숫자 결과가 없다)
    rec, _ = _mutate(tid, f)
    return _public(rec)


def example_beam() -> dict[str, Any]:
    """예제: 기존 보 계산 화면으로 연결한다(새 대상 파일을 만들지 않는다)."""
    return {"example": "beam", "open": "?example=beam"}


def list_targets() -> list[dict[str, Any]]:
    out = []
    for f in sorted(root().glob("tgt-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:50]:
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
            if (r.get("project_id") or "") != current_project():
                continue                                                           # 다른 프로젝트(또는 프로젝트 없음)의 대상은 목록에 없다
            sup = bool((r.get("solver") or {}).get("supported"))
            out.append({"target_id": r["target_id"], "name": r["name"], "kind": r["kind"], "parts": len(r.get("parts", [])), "revision": r["revision"],
                        "updated_at": r.get("updated_at"), "runs": len(r.get("runs", [])), "calc": "지원(구멍 판)" if sup else "미지원"})
        except (OSError, ValueError, KeyError):
            continue
    return out


def get(tid: str, mesh: bool = True) -> dict[str, Any]:
    rec = _read(tid)
    out = _public(rec, mesh)
    from cont.view.phys3d import gen_review                                     # 검토 목록은 현재 원본과 맞는지(valid)·현재 입력 지문을 붙여 내보낸다
    out["reviews"] = [gen_review._view(rec, r) for r in rec.get("reviews", [])]
    return out


def _part(rec: dict[str, Any], pid: Any) -> dict[str, Any]:
    p = next((x for x in rec.get("parts", []) if str(x.get("id")) == str(pid)), None)
    if p is None:
        raise TargetError(f"부위 {pid}이(가) 이 대상에 없습니다")
    return p


def add_note(tid: str, part_id: Any, text: str, base: Any = None) -> dict[str, Any]:
    text = (text or "").strip()[:500]
    if not text:
        raise TargetError("메모 내용이 비었습니다")

    def f(rec: dict[str, Any]) -> None:
        _part(rec, part_id)
        rec["notes"].append({"part_id": part_id, "text": text, "at": _now()})     # 덧붙이기: 다른 변경과 충돌하지 않는다
    rec, _ = _mutate(tid, f)
    return _public(rec)


def link_material(tid: str, part_id: Any, material: str, base: Any = None) -> dict[str, Any]:
    if material not in MATERIAL_NAMES:
        raise TargetError("알 수 없는 재료입니다")

    def f(rec: dict[str, Any]) -> None:
        _part(rec, part_id)
        cur = rec["materials"].get(str(part_id))
        _check_field(cur, base, int(rec["revision"]))                                # 같은 부위의 재료가 내가 본 뒤에 바뀌었으면 거절
        note = ("이 재료는 구멍 판 계산 조건으로 쓸 수 있습니다." if (rec.get("solver") or {}).get("supported") and material in MATERIAL_PROPS
                else "재료 연결만 기록합니다. 이 재료는 계산에 쓰이지 않습니다.")
        rec["materials"][str(part_id)] = {"material": material, "at": _now(), "rev": int(rec["revision"]) + 1, "note": note}
    rec, _ = _mutate(tid, f)
    return _public(rec)


def facts(rec: dict[str, Any], part_id: Any) -> dict[str, Any]:
    p = _part(rec, part_id)
    s = _scale(rec)
    if rec.get("kind") == "cad" and s is None:
        return {"part": p["name"], "kind": p["kind"], "unit": "미확정", "note": "길이 단위가 확정되지 않아 치수·면적·부피를 실제 값으로 말할 수 없습니다", "source": "형상에서 잰 값(단위 없음)"}
    k = s or 1.0
    return {"part": p["name"], "kind": p["kind"], "bbox_mm": [round(v * k, 3) for v in p["bbox"]], "area_mm2": round(p["area_mm2"] * k * k, 3),
            "volume_mm3": None if p["volume_mm3"] is None else round(p["volume_mm3"] * k ** 3, 3),
            "size_mm": [round((p["bbox"][i + 3] - p["bbox"][i]) * k, 3) for i in range(3)], "source": "형상에서 잰 값"}


# ------------------------------------------------------------------ 계산(구멍 판 계산기 연결)
def _fp(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _inputs(rec: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
    """계산 입력(지문 대상): 원본 지문·단위·인식한 판 형상·재료·하중·면·격자 크기·계산기 버전."""
    sv = rec["solver"]
    return {"source_sha256": rec["source"]["sha256"], "unit_scale_to_mm": _scale(rec), "plate": sv["plate"], "material": c["material"], "load_n": c["load_n"],
            "load_face": c["load_face"], "fixed_face": _opposite(c["load_face"]), "mesh": c["mesh"], "solver": SOLVER_TAG}


def _opposite(face: str) -> str:
    return {"edge.x0": "edge.x1", "edge.x1": "edge.x0", "edge.y0": "edge.y1", "edge.y1": "edge.y0"}[face]


def _norm_conditions(rec: dict[str, Any], params: dict[str, Any], part_id: Any) -> dict[str, Any]:
    mat = str(params.get("material") or "")
    if not mat and part_id not in (None, ""):
        mat = (rec["materials"].get(str(part_id)) or {}).get("material", "")
    if not mat or mat == "unset":
        raise TargetError("재료를 먼저 고르세요(강재·알루미늄·구리 또는 E·ν 직접 입력). 재료 없이 계산하지 않습니다")
    custom = params.get("E_MPa") not in (None, "") or params.get("nu") not in (None, "")
    if custom:
        try:
            E, nu = float(params.get("E_MPa")), float(params.get("nu"))
        except (TypeError, ValueError):
            raise TargetError("탄성계수 E(MPa)와 푸아송비 ν를 숫자로 입력하세요")
        if not (1.0 <= E <= 2e6) or not (0.0 <= nu < 0.5):
            raise TargetError("E는 1~2,000,000 MPa, ν는 0 이상 0.5 미만이어야 합니다")
        material = {"name": "사용자 입력", "E_MPa": E, "nu": nu, "source": "사용자 입력"}
    elif mat in MATERIAL_PROPS:
        nm, E, nu = MATERIAL_PROPS[mat]
        material = {"name": nm, "E_MPa": E, "nu": nu, "source": "대표값(문헌 근사, 인증서 아님)"}
    else:
        raise TargetError(f"재료 '{MAT_LABEL.get(mat, mat)}'은(는) 이 계산기가 지원하지 않습니다(등방 재료만 지원). E·ν를 직접 입력할 수 있습니다")
    try:
        load = float(params.get("load_n"))
    except (TypeError, ValueError):
        raise TargetError("하중(N)을 숫자로 입력하세요")
    if not (1.0 <= load <= 1e7):
        raise TargetError("하중은 1 N 이상 10,000,000 N 이하여야 합니다")
    face = str(params.get("load_face") or "edge.x1")
    if face not in LOAD_FACES:
        raise TargetError("하중 면은 판의 네 끝면 중 하나여야 합니다(윗면·아랫면·구멍 벽은 이 계산기의 하중 면이 아닙니다)")
    return {"material": material, "load_n": load, "load_face": face, "mesh": None}


MAT_LABEL = {"silicon": "실리콘(이방성)", "unset": "미지정"}


def _geometry(rec: dict[str, Any], face: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """파일 형상(CAD x·y)에서 계산기 좌표(x=하중 방향)로의 좌표 대응. 형상은 그대로이고 축 이름만 바꾼다(회전·반사)."""
    s = _scale(rec)
    pl = rec["solver"]["plate"]
    lx, ly, t = pl["lx"] * s, pl["ly"] * s, pl["thickness"] * s
    swap, mirror = face in ("edge.y0", "edge.y1"), face in ("edge.x0", "edge.y0")
    LX, LY = (ly, lx) if swap else (lx, ly)
    holes = []
    for h in pl["holes"]:
        a, b = (h["y"], h["x"]) if swap else (h["x"], h["y"])
        a, b = a * s, b * s
        holes.append({"x": round(LX - a if mirror else a, 4), "y": round(b, 4), "d": round(h["d"] * s, 4)})
    plate = {"lx": round(LX, 4), "ly": round(LY, 4), "thickness": round(t, 4), "holes": holes}
    tp = {"swap": swap, "mirror_x": mirror, "min": [0.0, 0.0], "max": [lx, ly]}
    return plate, tp, {"swap": swap, "mirror": mirror}


def _mesh_params(plate: dict[str, Any]) -> dict[str, float]:
    big = max(plate["lx"], plate["ly"])
    far = min(20.0, max(1.5, big / 14))
    hole = far if not plate["holes"] else max(0.5, min(far, min(h["d"] for h in plate["holes"]) / 6))
    return {"far": round(far, 3), "hole": round(hole, 3), "transition": round(0.25 * big, 3)}


def current_conditions(rec: dict[str, Any]) -> dict[str, Any] | None:
    return rec.get("conditions")


def prepare(rec: dict[str, Any], part_id: Any, params: dict[str, Any]) -> dict[str, Any]:
    """계산 입력을 만든다(풀지 않는다): 조건 검사·판 좌표 대응·격자 크기·입력 지문. 단위가 확정되지 않았거나 범위 밖이면 예외."""
    sv = rec.get("solver") or {}
    if not sv.get("supported"):
        raise TargetError("계산 미지원: " + str(sv.get("detail", "")))
    if _scale(rec) is None:
        raise UnitUnconfirmed("길이 단위가 확정되지 않아 계산하지 않습니다. 파일의 길이 단위(mm·cm·m·inch)를 먼저 확인하세요")
    c = _norm_conditions(rec, params, part_id)
    plate, tp, tf = _geometry(rec, c["load_face"])
    c["mesh"] = _mesh_params(plate)
    inp = _inputs(rec, c)
    fp = _fp(inp)
    cx, cy = sv["plate"]["lx"] * _scale(rec), sv["plate"]["ly"] * _scale(rec)
    job = {"plate": plate, "material": c["material"], "load_n": c["load_n"], "mesh": c["mesh"],
           "grid": {"nx": 96, "ny": max(24, min(192, int(96 * cy / cx))), "to_plate": tp}}
    return {"c": c, "inputs": inp, "fp": fp, "rid": "res-" + fp[:16], "job": job, "frame": tf}


def run_record(r: dict[str, Any], prep: dict[str, Any], out: dict[str, Any], tid: str, secs: float, **extra: Any) -> dict[str, Any]:
    run = {"run_id": _run_id(r), "result_id": prep["rid"], "at": _now(), "state": "done", "fingerprint": prep["fp"], "inputs": prep["inputs"], "summary": out["summary"],
           "equilibrium": out["equilibrium"], "mesh": out["mesh"], "reference": out["reference"], "engine": out["engine"], "seconds": secs,
           "saved_at_revision": int(r["revision"]) + 1, "result_file": f"{tid}.{prep['rid']}.result.json", "result_sha256": out.get("_result_sha256"),
           "scope_note": "선형 탄성·정적·작은 변형·등방 재료의 계산 기반 결과입니다. 응력은 복원 응력이며 구멍 가장자리 피크는 격자에 민감합니다. 실측으로 검증된 값이 아닙니다."}
    run.update(extra)
    return run


_BOUND = ("summary", "equilibrium", "mesh", "reference", "engine")


def save_result_file(tid: str, prep: dict[str, Any], out: dict[str, Any]) -> str:
    """결과 파일을 저장하고 파일 바이트의 SHA-256을 돌려준다. 파일에는 실행 기록의 요약·평형·격자·참조·엔진도 함께 넣어 기록과 파일이 어긋나면 알아볼 수 있게 한다(grid/2)."""
    bound = {k: out.get(k) for k in _BOUND}
    data = json.dumps(out["grid"] | {"frame": prep["frame"], "inputs": prep["inputs"], "bound": bound}, ensure_ascii=False).encode()
    _atomic(root() / f"{tid}.{prep['rid']}.result.json", data)
    out["_result_sha256"] = hashlib.sha256(data).hexdigest()
    return out["_result_sha256"]


def calc(tid: str, part_id: Any = None, params: dict[str, Any] | None = None, base: Any = None, project: Any = None) -> dict[str, Any]:
    """계산 요청(대상 단위, 동기). 구멍 판 범위이면 기존 계산기로 풀고 결과를 같은 대상·개정에 저장한다. 아니면 실행하지 않고 이유와 함께 '미지원'으로 남긴다(숫자를 만들지 않는다)."""
    params = params or {}
    rec = _read(tid, project)
    sv = rec.get("solver") or {}
    if not sv.get("supported"):
        def f(r: dict[str, Any]) -> None:
            r["runs"].append({"run_id": _run_id(r), "at": _now(), "part_id": part_id, "state": "unsupported", "reason": "계산 미지원"})
        _mutate(tid, f)
        return {"supported": False, "reason": "계산 미지원", "target_id": tid, "part_id": part_id, "detail": sv.get("detail", "")}
    prep = prepare(rec, part_id, params)
    c, fp, rid, inp = prep["c"], prep["fp"], prep["rid"], prep["inputs"]
    _check_field(rec.get("conditions"), base, int(rec["revision"]))            # 접수 때: 내가 본 개정 뒤에 조건 항목이 바뀌었으면 계산을 시작하지 않고 거절한다
    seen = _cond_seen(rec.get("conditions"))                                    # 접수 때 본 조건 항목(개정·값). 완료 때 이것과 같을 때만 조건을 덮어쓴다
    done = reusable_run(rec, fp)
    if done:                                                                   # 같은 입력의 결과가 이미 있고 파일이 온전하면 다시 풀지 않고 그 결과를 돌려준다
        kept = _commit_conditions(tid, c, seen)
        return {"supported": True, "reused": True, "run": done, "target_id": tid, "result_id": rid, "fingerprint": fp, "conditions_committed": kept}
    t0 = time.time()
    out = _worker("cont.view.phys3d.gen_calc", [], prep["job"])
    secs = round(time.time() - t0, 2)
    if not out.get("ok"):
        def g(r: dict[str, Any]) -> None:
            r["runs"].append({"run_id": _run_id(r), "at": _now(), "part_id": part_id, "state": "failed", "reason": out.get("error", "알 수 없는 오류"), "inputs": inp, "fingerprint": fp})
        _mutate(tid, g)
        raise TargetError("계산하지 못했습니다: " + str(out.get("error", ""))[:200])
    save_result_file(tid, prep, out)
    holder: dict[str, Any] = {}

    def h(r: dict[str, Any]) -> None:
        run = run_record(r, prep, out, tid, secs, part_id=part_id)
        r["runs"].append(run)                                                   # 결과는 항상 자기 입력(inputs)과 함께 붙인다
        holder["kept"] = _apply_conditions(r, c, seen)                          # 조건은 접수 때 본 항목이 그대로일 때만 쓴다(그동안 새 조건이 저장됐으면 덮어쓰지 않는다)
        holder["run"] = run
    _mutate(tid, h)
    return {"supported": True, "reused": False, "run": holder["run"], "target_id": tid, "result_id": rid, "fingerprint": fp, "conditions_committed": holder["kept"]}


class UnitUnconfirmed(TargetError):
    pass


def _run_id(rec: dict[str, Any]) -> str:
    return "run-%03d" % (len(rec.get("runs", [])) + 1)


def _cond_seen(entry: dict[str, Any] | None) -> tuple[Any, ...] | None:
    """조건 항목의 관찰값(개정·재료·하중·면). 대상 전체 개정은 대화·배치 저장으로도 바뀌므로 쓰지 않는다."""
    if not entry:
        return None
    return (entry.get("rev"), entry.get("material"), entry.get("load_n"), entry.get("load_face"))


def _apply_conditions(r: dict[str, Any], c: dict[str, Any], seen: tuple[Any, ...] | None) -> bool:
    """대상 잠금 안에서 호출한다. 조건 항목이 접수 때 본 것과 같으면 c로 바꾸고 True, 그사이 바뀌었으면 건드리지 않고 False."""
    if _cond_seen(r.get("conditions")) != seen:
        return False
    r["conditions"] = {"material": c["material"], "load_n": c["load_n"], "load_face": c["load_face"], "rev": int(r["revision"]) + 1, "at": _now()}
    return True


def _commit_conditions(tid: str, c: dict[str, Any], seen: tuple[Any, ...] | None) -> bool:
    out: dict[str, bool] = {}

    def f(r: dict[str, Any]) -> None:
        out["kept"] = _apply_conditions(r, c, seen)
    _mutate(tid, f)
    return out["kept"]


def set_conditions(tid: str, params: dict[str, Any], part_id: Any = None, base: Any = None) -> dict[str, Any]:
    """조건만 저장한다(계산하지 않음). 같은 조건 항목이 내가 본 개정 뒤에 바뀌었으면 거절한다. 저장한 조건과 다른 입력의 결과는 '이전 조건 결과'다."""
    def f(r: dict[str, Any]) -> None:
        if not (r.get("solver") or {}).get("supported"):
            raise TargetError("이 대상에는 계산 조건이 없습니다(계산 미지원)")
        _check_field(r.get("conditions"), base, int(r["revision"]))
        c = _norm_conditions(r, params, part_id)
        r["conditions"] = {"material": c["material"], "load_n": c["load_n"], "load_face": c["load_face"], "rev": int(r["revision"]) + 1, "at": _now()}
    rec, _ = _mutate(tid, f)
    return _public(rec)


class ResultUnavailable(TargetError):
    """저장된 결과 파일을 믿고 열 수 없다. code: missing(파일 없음) · unreadable(읽거나 해석할 수 없음) · changed(저장 당시와 다름) · ledger(실행 기록의 요약과 다름)."""

    def __init__(self, code: str, msg: str) -> None:
        super().__init__(msg)
        self.code = code


def _open_run_file(run: dict[str, Any]) -> tuple[Any, str]:
    """실행 기록 하나의 결과 파일을 열어 (본문, 확인 상태)를 돌려준다. 열 수 없으면 ResultUnavailable."""
    try:
        raw = (root() / run["result_file"]).read_bytes()
    except OSError:
        raise ResultUnavailable("missing", "결과 파일이 없습니다. 이 결과를 열지 않습니다")
    integrity = "unverified_legacy"                                             # 해시가 없던 때의 결과: 열람은 되지만 검증됐다고 표시하지 않는다
    if run.get("result_sha256") and hashlib.sha256(raw).hexdigest() != run["result_sha256"]:
        raise ResultUnavailable("changed", "결과 파일이 저장 당시와 다릅니다(변조 또는 손상). 이 결과를 열지 않습니다")
    try:
        body = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ResultUnavailable("unreadable", "결과 파일을 읽을 수 없습니다. 이 결과를 열지 않습니다")
    if run.get("result_sha256"):
        if not isinstance(body, dict) or any((body.get("bound") or {}).get(k) != run.get(k) for k in _BOUND):
            raise ResultUnavailable("ledger", "실행 기록의 요약과 결과 파일이 서로 다릅니다. 이 결과를 열지 않습니다")
        integrity = "verified"
    return body, integrity


_FS_CACHE: dict[tuple[str, int, int, str], str] = {}


def _file_state(run: dict[str, Any]) -> str:
    """'ok'(해시·묶음 확인됨) · 'legacy'(해시 없던 예전 결과, 열림) · 열 수 없으면 분류(missing·changed·unreadable·ledger)."""
    try:
        path = root() / run["result_file"]
        st = path.stat()
        key = (str(path), st.st_mtime_ns, st.st_size, json.dumps([run.get("result_sha256")] + [run.get(k) for k in _BOUND], sort_keys=True, default=str))
    except (OSError, KeyError):
        return "missing"
    if key in _FS_CACHE:
        return _FS_CACHE[key]
    try:
        _, integ = _open_run_file(run)
        v = "ok" if integ == "verified" else "legacy"
    except ResultUnavailable as e:
        v = e.code
    if len(_FS_CACHE) > 2000:
        _FS_CACHE.clear()
    _FS_CACHE[key] = v
    return v


def reusable_run(rec: dict[str, Any], fp: str) -> dict[str, Any] | None:
    """같은 입력 지문의 완료 실행 중 결과 파일이 지금도 열리는 것(최신 우선). 없으면 None: 이때는 저장된 결과를 재사용하지 않고 새로 계산한다."""
    for x in reversed(rec["runs"]):
        if x.get("state") == "done" and x.get("fingerprint") == fp:
            try:
                _open_run_file(x)
            except ResultUnavailable:
                continue
            return x
    return None


def result(tid: str, result_id: str) -> dict[str, Any]:
    rec = _read(tid)
    runs = [r for r in rec["runs"] if r.get("result_id") == result_id and r.get("state") == "done"]
    if not runs:
        raise TargetError("이 대상에 그 결과가 없습니다")
    first_err: ResultUnavailable | None = None
    for run in reversed(runs):                                                  # 같은 결과를 다시 계산해 새로 저장한 경우, 지금 열리는 최신 기록을 쓴다
        try:
            body, integrity = _open_run_file(run)
        except ResultUnavailable as e:
            first_err = first_err or e
            continue
        return {"run": run, "field": body, "target_id": tid, "revision": rec["revision"], "integrity": integrity}
    assert first_err is not None
    raise first_err


def current_fingerprint(rec: dict[str, Any]) -> str | None:
    """저장된 조건 + 현재 원본·단위로 계산한 입력 지문. 조건이 없거나 계산 불가면 None."""
    c, sv = rec.get("conditions"), rec.get("solver") or {}
    if not c or not sv.get("supported") or _scale(rec) is None:
        return None
    plate, _, _ = _geometry(rec, c["load_face"])
    cc = {"material": c["material"], "load_n": c["load_n"], "load_face": c["load_face"], "mesh": _mesh_params(plate)}
    return _fp(_inputs(rec, cc))


def verify(tid: str, result_id: str = "", fp: str = "", rev: Any = None) -> dict[str, Any]:
    """Studio·FAB에서 돌아온 결과 확인: 결과가 이 대상에 있고, 입력 지문이 같고, 지금 저장된 조건과도 같은지."""
    rec = _read(tid)
    out: dict[str, Any] = {"target_id": tid, "result_id": result_id, "revision_now": rec["revision"], "revision_at_handoff": None if rev in (None, "") else int(rev), "reasons": []}
    run = next((r for r in rec["runs"] if r.get("result_id") == result_id and r.get("state") == "done"), None) if result_id else None
    out["found"] = run is not None
    if not run:
        out["reasons"].append("이 대상에 해당 결과가 없습니다" if result_id else "결과 ID가 없습니다")
        out["same"] = False
        out["current"] = False
        return out
    out["fingerprint"] = run["fingerprint"]
    out["fingerprint_matches_handoff"] = (not fp) or fp == run["fingerprint"]
    if fp and fp != run["fingerprint"]:
        out["reasons"].append("넘긴 입력 지문과 저장된 결과의 입력 지문이 다릅니다")
    out["recomputed_ok"] = _fp(run["inputs"]) == run["fingerprint"]
    if not out["recomputed_ok"]:
        out["reasons"].append("저장된 입력으로 다시 계산한 지문이 결과의 지문과 다릅니다(기록이 바뀐 것으로 봅니다)")
    cur = current_fingerprint(rec)
    out["current"] = cur == run["fingerprint"]
    if not out["current"]:
        out["reasons"].append("지금 저장된 조건·원본·단위와 이 결과의 입력이 다릅니다(오래된 결과: 새 조건에 적용하지 않습니다)")
    out["same"] = out["found"] and out["fingerprint_matches_handoff"] and out["recomputed_ok"]
    return out


# ------------------------------------------------------------------ 대화
def _context(rec: dict[str, Any], part_id: Any) -> str:
    """AI에 넘기는 사실 묶음: 선택 부위의 측정값(단위 확정일 때만), 연결 재료, 저장된 조건, 마지막 계산 결과, 계산 범위."""
    ctx: dict[str, Any] = {"대상": rec["name"], "종류": "CAD" if rec["kind"] == "cad" else "빈 작업"}
    if rec["kind"] == "cad":
        ctx["길이 단위"] = _unit_rec(rec).get("basis")
    if part_id not in (None, ""):
        try:
            ctx["선택 부위 측정값"] = facts(rec, part_id)
            m = rec["materials"].get(str(part_id))
            if m:
                ctx["선택 부위 연결 재료"] = m["material"]
            ref = (rec.get("solver") or {}).get("refs", {}).get(str(part_id))
            if ref:
                ctx["선택 부위 면 이름"] = FACE_LABEL.get(ref, ref)
        except TargetError:
            pass
    sv = rec.get("solver") or {}
    ctx["계산"] = {"지원": bool(sv.get("supported")), "범위": SUPPORT_RANGE}
    if rec.get("conditions"):
        c = rec["conditions"]
        ctx["저장된 계산 조건"] = {"재료": c["material"]["name"], "E_MPa": c["material"]["E_MPa"], "nu": c["material"]["nu"], "하중_N": c["load_n"], "하중 면": c["load_face"]}
    last = next((r for r in reversed(rec.get("runs", [])) if r.get("state") == "done"), None)
    if last:
        ctx["마지막 계산 결과(계산기 출력)"] = {"result_id": last["result_id"], "현재 조건과 같은 입력": last["fingerprint"] == current_fingerprint(rec), **last["summary"]}
    return json.dumps(ctx, ensure_ascii=False)


def chat(tid: str, part_id: Any, text: str, provider: Any, base: Any = None) -> dict[str, Any]:
    text = (text or "").strip()[:500]
    if not text:
        raise TargetError("메시지가 비었습니다")
    snap: dict[str, Any] = {}

    def add_user(rec: dict[str, Any]) -> None:
        if part_id not in (None, ""):
            _part(rec, part_id)
        snap["history"] = [(m["role"], m["text"], m.get("part_id")) for m in rec["chat"]][-12:]       # 이번 질문 전의 대화
        snap["ctx"] = _context(rec, part_id)
        rec["chat"].append({"role": "user", "text": text, "part_id": part_id, "at": _now()})        # 질문은 AI를 기다리기 전에 먼저 저장한다
    _mutate(tid, add_user)
    if provider is None:
        reply, mode = "AI 연결이 없어 답하지 못했습니다. 메모로 남기면 저장됩니다.", "no_provider"
    else:
        from cont_models.llm import Message
        sysmsg = ("당신은 CAD 검토 보조입니다. 아래 '사실 묶음'만 사실로 쓰세요. 단위가 '미확정'이면 치수를 실제 길이로 말하지 마세요. 응력·온도·변위·안전율 같은 물리 수치는 "
                  "'마지막 계산 결과(계산기 출력)'에 있는 값만 인용하고, 없으면 지어내지 말고 계산이 필요하다고 답하세요. 계산이 지원되지 않는 대상은 '계산 미지원'이라고 답하세요. "
                  "'현재 조건과 같은 입력'이 false인 결과는 이전 조건의 결과라고 밝히세요. 사실 묶음: " + snap["ctx"])
        msgs = [Message("system", sysmsg)]
        for role, t, pid in snap["history"]:
            msgs.append(Message("assistant" if role == "assistant" else "user", (f"[부위 {pid}] " if pid not in (None, "") and role == "user" else "") + t))
        msgs.append(Message("user", text))
        try:
            r = provider.complete(msgs)
            reply, mode = (getattr(r, "text", None) or str(r))[:1200], "provider"
        except Exception as e:  # 공급자 오류는 숨기지 않는다
            reply, mode = f"AI 호출에 실패했습니다: {type(e).__name__}", "provider_error"

    def add_reply(rec: dict[str, Any]) -> None:
        rec["chat"].append({"role": "assistant", "text": reply, "part_id": part_id, "at": _now(), "mode": mode})   # 응답은 '그 사이 바뀐 최신 기록'에 덧붙인다
    rec, _ = _mutate(tid, add_reply)
    return {"reply": reply, "mode": mode, "bound": {"target_id": tid, "part_id": part_id}, "revision": rec["revision"]}
