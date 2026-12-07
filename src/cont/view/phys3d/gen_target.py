"""범용 작업 공간의 대상(target): 열기·부위 선택·대화·재료 연결·메모·실행 이력·저장.

계산 엔진이 없는 대상도 열고 고르고 대화하고 저장할 수 있다. 계산은 엔진이 있는 대상(보·구멍 판)에만 하며,
없는 대상의 계산 요청은 '계산 미지원'으로 거절한다(보 모델로 바꿔 계산하지 않는다).
수치는 형상에서 잰 값(경계 상자·면적·부피)만 쓰고 물리 해석 값은 만들지 않는다(C1).
저장 위치는 CONT_PHYS3D_DATA/targets. 대상 파일은 개정 번호를 가지며 기준 개정이 다르면 덮어쓰지 않는다.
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


def _read(tid: str) -> dict[str, Any]:
    if not _ID.match(tid or ""):
        raise TargetError("대상 ID 형식이 올바르지 않습니다")
    f = root() / f"{tid}.json"
    if not f.exists():
        raise TargetError(f"대상 {tid}을(를) 찾을 수 없습니다")
    return json.loads(f.read_text(encoding="utf-8"))


def _write(rec: dict[str, Any]) -> None:
    rec["revision"] = int(rec.get("revision", 0)) + 1
    rec["updated_at"] = _now()
    _atomic(root() / f"{rec['target_id']}.json", json.dumps(rec, ensure_ascii=False).encode("utf-8"))


def _check_base(rec: dict[str, Any], base: Any) -> None:
    if base is not None and int(base) != int(rec["revision"]):
        raise TargetConflict(int(rec["revision"]))


def solver_for(kind: str) -> dict[str, Any]:
    return {"supported": False, "reason": "계산 미지원", "detail": "이 대상에는 연결된 계산 엔진이 없습니다. 열기·부위 선택·대화·재료 연결·저장은 가능합니다. 보 모델로 바꿔 계산하지 않습니다."}


def _public(rec: dict[str, Any], mesh: bool = False) -> dict[str, Any]:
    out = {k: v for k, v in rec.items() if k != "mesh_file"}
    out["parts"] = [{k: v for k, v in p.items() if k != "pos"} for p in rec.get("parts", [])]
    if mesh:
        out["mesh"] = json.loads((root() / rec["mesh_file"]).read_text(encoding="utf-8")) if rec.get("mesh_file") else {}
    return out


def create_blank(name: str) -> dict[str, Any]:
    name = (name or "").strip()[:80] or "새 작업"
    rec = {"schema": SCHEMA, "target_id": _new_id(name.encode()), "name": name, "kind": "blank", "source": None, "parts": [], "solver": solver_for("blank"),
           "notes": [], "chat": [], "materials": {}, "runs": [], "created_at": _now(), "revision": 0}
    _write(rec)
    return _public(rec)


def import_cad(filename: str, b64: str, name: str = "") -> dict[str, Any]:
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
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / ("in." + fmt)
        p.write_bytes(raw)
        try:
            r = subprocess.run([sys.executable, "-m", "cont.view.phys3d.gen_import", str(p), fmt], capture_output=True, text=True, timeout=120, cwd=td,
                               env={**os.environ, "PYTHONPATH": os.pathsep.join(x for x in [str(Path(__file__).resolve().parents[3])] + os.environ.get("PYTHONPATH", "").split(os.pathsep) if x)})
        except subprocess.TimeoutExpired:
            raise TargetError("CAD 읽기가 시간 안에 끝나지 않았습니다(120초)")
    try:
        out = json.loads(r.stdout or "{}")
    except ValueError:
        raise TargetError("CAD 읽기 결과를 해석하지 못했습니다: " + (r.stderr or "")[-160:])
    if out.get("error"):
        raise TargetError("CAD를 읽지 못했습니다: " + out["error"])
    parts = out["parts"]
    if not parts:
        raise TargetError("읽은 부위가 없습니다")
    sha = hashlib.sha256(raw).hexdigest()
    tid = _new_id(raw[:64])
    mesh_file = f"{tid}.mesh.json"
    _atomic(root() / mesh_file, json.dumps({str(p["id"]): p["pos"] for p in parts}).encode())
    bb = [min(p["bbox"][i] for p in parts) for i in range(3)] + [max(p["bbox"][i + 3] for p in parts) for i in range(3)]
    rec = {"schema": SCHEMA, "target_id": tid, "name": (name or fn).strip()[:80], "kind": "cad",
           "source": {"filename": fn, "format": fmt, "sha256": sha, "bytes": len(raw), "reader": out.get("engine"), "unit": "mm(파일 단위를 mm로 가정)"},
           "bbox": bb, "parts": [{k: v for k, v in p.items()} for p in parts], "mesh_file": mesh_file, "solver": solver_for("cad"),
           "notes": [], "chat": [], "materials": {}, "runs": [], "created_at": _now(), "revision": 0}
    _write(rec)
    return _public(rec)


def example_beam() -> dict[str, Any]:
    """예제: 기존 보 계산 화면으로 연결한다(새 대상 파일을 만들지 않는다)."""
    return {"example": "beam", "open": "?example=beam"}


def list_targets() -> list[dict[str, Any]]:
    out = []
    for f in sorted(root().glob("tgt-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:50]:
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
            out.append({"target_id": r["target_id"], "name": r["name"], "kind": r["kind"], "parts": len(r.get("parts", [])), "revision": r["revision"],
                        "updated_at": r.get("updated_at"), "runs": len(r.get("runs", [])), "calc": "미지원"})
        except (OSError, ValueError, KeyError):
            continue
    return out


def get(tid: str, mesh: bool = True) -> dict[str, Any]:
    return _public(_read(tid), mesh)


def _part(rec: dict[str, Any], pid: Any) -> dict[str, Any]:
    p = next((x for x in rec.get("parts", []) if str(x.get("id")) == str(pid)), None)
    if p is None:
        raise TargetError(f"부위 {pid}이(가) 이 대상에 없습니다")
    return p


def add_note(tid: str, part_id: Any, text: str, base: Any = None) -> dict[str, Any]:
    rec = _read(tid)
    _check_base(rec, base)
    _part(rec, part_id)
    text = (text or "").strip()[:500]
    if not text:
        raise TargetError("메모 내용이 비었습니다")
    rec["notes"].append({"part_id": part_id, "text": text, "at": _now()})
    _write(rec)
    return _public(rec)


def link_material(tid: str, part_id: Any, material: str, base: Any = None) -> dict[str, Any]:
    rec = _read(tid)
    _check_base(rec, base)
    _part(rec, part_id)
    if material not in MATERIAL_NAMES:
        raise TargetError("알 수 없는 재료입니다")
    rec["materials"][str(part_id)] = {"material": material, "at": _now(), "note": "재료 연결만 기록합니다. 이 대상은 계산하지 않아 재료가 결과에 쓰이지 않습니다."}
    _write(rec)
    return _public(rec)


def facts(rec: dict[str, Any], part_id: Any) -> dict[str, Any]:
    p = _part(rec, part_id)
    return {"part": p["name"], "kind": p["kind"], "bbox_mm": [round(v, 3) for v in p["bbox"]], "area_mm2": p["area_mm2"], "volume_mm3": p["volume_mm3"],
            "size_mm": [round(p["bbox"][i + 3] - p["bbox"][i], 3) for i in range(3)], "source": "형상에서 잰 값"}


def calc(tid: str, part_id: Any = None) -> dict[str, Any]:
    """계산 요청. 엔진이 없으면 실행하지 않고 이력에 '미지원'으로 남긴다(숫자를 만들지 않는다)."""
    rec = _read(tid)
    rec["runs"].append({"at": _now(), "part_id": part_id, "state": "unsupported", "reason": "계산 미지원"})
    _write(rec)
    return {"supported": False, "reason": "계산 미지원", "target_id": tid, "part_id": part_id, "detail": rec["solver"]["detail"]}


def chat(tid: str, part_id: Any, text: str, provider: Any, base: Any = None) -> dict[str, Any]:
    rec = _read(tid)
    _check_base(rec, base)
    text = (text or "").strip()[:500]
    if not text:
        raise TargetError("메시지가 비었습니다")
    f = facts(rec, part_id) if part_id not in (None, "") else None
    rec["chat"].append({"role": "user", "text": text, "part_id": part_id, "at": _now()})
    if provider is None:
        reply, mode = "AI 연결이 없어 답하지 못했습니다. 메모로 남기면 저장됩니다.", "no_provider"
    else:
        from cont_models.llm import Message
        sysmsg = ("당신은 CAD 검토 보조입니다. 아래 '형상 측정값'만 사실로 쓰세요. 응력·온도·변위·안전율 같은 물리 수치는 이 대상에 계산 엔진이 없으므로 만들지 마세요. "
                  "계산이 필요하면 '계산 미지원'이라고 답하세요. 대상: " + rec["name"] + ". 선택 부위 측정값: " + json.dumps(f, ensure_ascii=False))
        try:
            r = provider.complete([Message("system", sysmsg), Message("user", text)])
            reply, mode = (getattr(r, "text", None) or str(r))[:1200], "provider"
        except Exception as e:  # 공급자 오류는 숨기지 않는다
            reply, mode = f"AI 호출에 실패했습니다: {type(e).__name__}", "provider_error"
    rec["chat"].append({"role": "assistant", "text": reply, "part_id": part_id, "at": _now(), "mode": mode})
    _write(rec)
    return {"reply": reply, "mode": mode, "bound": {"target_id": tid, "part_id": part_id}, "revision": rec["revision"]}
