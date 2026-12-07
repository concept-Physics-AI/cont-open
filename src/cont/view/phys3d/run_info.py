"""실행정보(어떤 실행이 무엇을 했고, 실제로 어떤 모델·규칙·계산이 쓰였는지)를 구조화해 세션과 함께 저장한다.

원칙(지시 2026-12-01 §3):
- 실행 레코드는 서버가 만든다. 화면(클라이언트)은 run_id 목록만 보내고, 세션 저장 때 서버가 서버 쪽 레코드로 채운다(화면이 내용을 쓰지 못한다).
- 모든 결과를 '실제 AI 결과'로 묶지 않는다. 한 요청의 모델/규칙 해석 → CAD 수정 → 계산 → STEP 내보내기는 각각 레코드이고 parent_run_id로 이어진다.
- 확인하지 못한 배포 식별값·해시는 null + 미확인 사유로 적는다(태그 이름만으로 고정 버전을 증명하지 않는다). 임의 값으로 채우지 않는다.
- 제공자가 반환하는 digest(provider_digest)와 개별 가중치 파일 sha256(weights_sha256)은 다른 필드다.
- 규칙으로 한 일(FEM 포함)에는 모델 사용 기록을 붙이지 않는다(provider=None).
- 저장된 세션을 여는 경로는 이 모듈로 모델 호출·CAD 재생성·재계산을 하지 않는다(읽기만). 없는 정보를 현재 설치 모델로 소급해 채우지 않는다.

레코드 계약(SCHEMA='cont.run/1')
  run_id, parent_run_id, kind(model_interpretation|rule_interpretation|compute|export), subkind(해석: llm|rules|confirm, compute: cad_edit|physics_solve),
  status(success|rejected|failed), reason(거절·실패 사유 코드), at, request{session,client,seq,text},
  provider{name,model_id,version,version_state}|None, deployment{...}|None,
  scene{geom_version_in, geom_version_out, kind},  scope{scope,applies_to,target_label,kept,target,selection},
  outputs{result_ids:[...], result_run_ids:[...], step_artifact_ids:[...]}, solver{source,method}|None

배포 등록부(모형ID@버전 · sha256 · 가중치 위치 환경 변수) 연계는 이 레코드 계약의 상태값만 정의한다(구현 아님):
  - deployment.registry.state == 'not_registered' : 등록부를 거치지 않은 기존 로컬 실행. 출처 해시는 '미확인'(unverified)이며 실행은 허용된다.
  - deployment.registry.state == 'verified'       : 등록부가 sha256 일치를 확인했다.
  - deployment.registry.state == 'verification_failed' : 해시가 필수인 배포본의 검증 실패. 실행하지 않는다(status=rejected). 미확인으로 낮춰 실행하거나
    다른 모델·테스트 모드로 바꾸지 않는다. 이 상태는 레코드 정의일 뿐이며 등록부 구현은 이번 범위가 아니다.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Mapping

SCHEMA = "cont.run/1"
KINDS = ("model_interpretation", "rule_interpretation", "compute", "export")
STATUSES = ("success", "rejected", "failed")
MAX_RUNS = 500
_RID = re.compile(r"^ex-[0-9a-f]{20}$")
_UNVERIFIED_PROVIDER = "제공자(공급자 어댑터)가 배포 식별값(digest)을 반환하지 않아 확인하지 못함"
_UNVERIFIED_WEIGHTS = "가중치 파일 sha256은 확인하지 않음(로컬 설치본이며 등록부 해시 없음)"
_UNVERIFIED_VERSION = "모형 태그만 있고 고정 버전 식별자는 확인하지 못함(태그는 같은 이름의 다른 배포본을 가리킬 수 있음)"


class RunInfoError(Exception):
    pass


def new_run_id() -> str:
    return "ex-" + uuid.uuid4().hex[:20]


def _dir() -> Path:
    from cont.view.phys3d import session
    d = session.data_dir().parent / "runs" / "ex"
    d.mkdir(parents=True, exist_ok=True)
    return d


def deployment_of(provider: Any) -> dict[str, Any] | None:
    """제공자가 알려 주는 배포 정보만 옮긴다. 알려 주지 않는 값은 null + 미확인 사유(추정하지 않는다)."""
    if provider is None:
        return None
    dep = getattr(provider, "deployment", None)
    dep = dep if isinstance(dep, Mapping) else {}
    pd, ws = dep.get("provider_digest"), dep.get("weights_sha256")
    reg = dep.get("registry") if isinstance(dep.get("registry"), Mapping) else {}
    return {
        "provider_digest": pd if isinstance(pd, str) and pd else None,
        "provider_digest_state": "verified" if (isinstance(pd, str) and pd and dep.get("provider_digest_verified") is True) else ("reported" if (isinstance(pd, str) and pd) else "unverified"),
        "provider_digest_reason": None if (isinstance(pd, str) and pd) else _UNVERIFIED_PROVIDER,
        "weights_sha256": ws if isinstance(ws, str) and re.fullmatch(r"[0-9a-f]{64}", ws or "") else None,
        "weights_sha256_state": "verified" if (isinstance(ws, str) and re.fullmatch(r"[0-9a-f]{64}", ws or "") and dep.get("weights_sha256_verified") is True) else "unverified",
        "weights_sha256_reason": None if (isinstance(ws, str) and re.fullmatch(r"[0-9a-f]{64}", ws or "")) else _UNVERIFIED_WEIGHTS,
        "registry": {"state": str(reg.get("state") or "not_registered"), "id_version": reg.get("id_version")},
    }


def provider_of(provider: Any) -> dict[str, Any] | None:
    if provider is None:
        return None
    ver = getattr(provider, "version", None)
    return {"name": getattr(provider, "name", None), "model_id": getattr(provider, "model", None) or None,
            "version": ver if isinstance(ver, str) and ver else None,
            "version_state": "reported" if (isinstance(ver, str) and ver) else "unverified",
            "version_reason": None if (isinstance(ver, str) and ver) else _UNVERIFIED_VERSION}


def _base(kind: str, subkind: str, status: str, *, parent: str | None, req: Mapping[str, Any] | None, text: str, scene: Mapping[str, Any],
          scope: Mapping[str, Any] | None, reason: str | None = None, outputs: Mapping[str, Any] | None = None, solver: Mapping[str, Any] | None = None,
          provider: Any = None, with_model: bool = False) -> dict[str, Any]:
    if kind not in KINDS or status not in STATUSES:
        raise RunInfoError(f"알 수 없는 실행 종류/상태: {kind}/{status}")
    r = req or {}
    out = {"result_ids": [], "result_run_ids": [], "step_artifact_ids": []}
    for k, v in (outputs or {}).items():
        out[k] = [x for x in v if x]
    return {"schema": SCHEMA, "run_id": new_run_id(), "parent_run_id": parent, "kind": kind, "subkind": subkind, "status": status, "reason": reason,
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "request": {"session": str(r.get("session") or "") or None, "client": str(r.get("client") or "") or None, "seq": r.get("seq"), "text": str(text)[:500]},
            "provider": provider_of(provider) if with_model else None, "deployment": deployment_of(provider) if with_model else None,
            "scene": dict(scene), "scope": dict(scope) if scope else None, "outputs": out, "solver": dict(solver) if solver else None}


def build_for_request(*, text: str, state: Mapping[str, Any], res: Mapping[str, Any], req: Mapping[str, Any] | None, provider: Any,
                      ver_in: str, ver_out: str | None, rejected: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """한 번의 대화 요청에서 일어난 실행들을 레코드로 만든다(해석 → CAD 수정 → 계산 → 내보내기). rejected: 서버 검사(check_base)가 거절한 경우의 사유."""
    eng = res.get("engine") or {}
    mode = eng.get("mode")
    si = res.get("scope_info") or {}
    tgt = (req or {}).get("target")
    scope = {"scope": si.get("scope"), "applies_to": si.get("applies_to"), "target_label": si.get("target_label"), "kept": si.get("kept"),
             "target": tgt, "selection": (state.get("selection") or {}).get("ref") if isinstance(state.get("selection"), Mapping) else state.get("selection")}
    scene = {"kind": res.get("kind") or state.get("kind"), "geom_version_in": ver_in, "geom_version_out": ver_out}
    llm = mode == "llm"
    if rejected:
        i_status, reason = "rejected", str(rejected.get("reason") or rejected.get("error") or "request_rejected")
    elif eng.get("failed") or res.get("ok") is False:
        i_status, reason = "failed", str(res.get("unsupported") or eng.get("blocked") or "interpretation_failed")
    elif eng.get("blocked") or res.get("unsupported"):
        i_status, reason = "rejected", str(eng.get("blocked") or res.get("unsupported"))
    else:
        i_status, reason = "success", None
    kind = "model_interpretation" if llm else "rule_interpretation"
    sub = "llm" if llm else ("confirm" if mode == "confirm" else "rules")
    root = _base(kind, sub, i_status, parent=None, req=req, text=text, scene=scene, scope=scope, reason=reason, provider=provider if llm else None, with_model=llm)
    runs = [root]
    if i_status != "success":
        return runs
    pay = res.get("payload") if isinstance(res.get("payload"), Mapping) else {}
    if (res.get("ui") or {}).get("geometry_changed"):
        runs.append(_base("compute", "cad_edit", "success", parent=root["run_id"], req=req, text=text, scene=scene, scope=scope))
    ref = pay.get("result_ref") if isinstance(pay.get("result_ref"), Mapping) else None
    if ref:
        pv = pay.get("provenance") or {}
        runs.append(_base("compute", "physics_solve", "success", parent=root["run_id"], req=req, text=text, scene=scene, scope=scope,
                          outputs={"result_ids": [ref.get("result_id")], "result_run_ids": [ref.get("run_id")]},
                          solver={"source": pv.get("source"), "method": pv.get("method")}))
    step = res.get("step") if isinstance(res.get("step"), Mapping) else None
    if step and step.get("artifact_id"):
        runs.append(_base("export", "step", "success" if step.get("ok", True) else "failed", parent=root["run_id"], req=req, text=text, scene=scene, scope=scope,
                          outputs={"step_artifact_ids": [step.get("artifact_id")]}, reason=None if step.get("ok", True) else "step_check_mismatch"))
    return runs


def put_pending(runs: list[dict[str, Any]]) -> None:
    """서버가 만든 레코드를 서버 쪽에 보관한다(세션 저장 때 run_id로 찾아 넣는다)."""
    d = _dir()
    for r in runs:
        fd, tmp = tempfile.mkstemp(prefix=".ex.", suffix=".tmp", dir=str(d))
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False)
        os.replace(tmp, d / f"{r['run_id']}.json")


def get_pending(run_id: str) -> dict[str, Any] | None:
    if not isinstance(run_id, str) or not _RID.match(run_id):
        return None
    try:
        r = json.loads((_dir() / f"{run_id}.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return r if isinstance(r, dict) and r.get("run_id") == run_id and r.get("schema") == SCHEMA else None


def merge_for_save(state: dict[str, Any], stored: list[dict[str, Any]] | None) -> dict[str, Any]:
    """세션 저장 직전: 화면이 보낸 run_ids를 서버 쪽 레코드로 풀어 state['runs']에 넣는다. 화면이 보낸 'runs' 내용은 쓰지 않는다.
    이미 저장된 레코드는 그대로 두고(불변), 서버가 모르는 run_id는 넣지 않고 run_info_missing에 센다."""
    have = [r for r in (stored or []) if isinstance(r, dict) and r.get("run_id")]
    ids = {r["run_id"] for r in have}
    want = [x for x in (state.get("run_ids") or []) if isinstance(x, str)]
    missing = 0
    for rid in want:
        if rid in ids:
            continue
        rec = get_pending(rid)
        if rec is None:
            missing += 1
            continue
        have.append(rec)
        ids.add(rid)
    state.pop("run_ids", None)
    state.pop("runs", None)
    if len(have) > MAX_RUNS:
        raise RunInfoError(f"실행정보가 {MAX_RUNS}건을 넘었습니다")
    if have:
        state["runs"] = have
    if missing:
        state["run_info_missing"] = missing
    else:
        state.pop("run_info_missing", None)
    return state


def restore_view(state: Mapping[str, Any]) -> dict[str, Any]:
    """저장된 세션의 실행정보 상태(읽기만). 없으면 '기록 없음' — 현재 설치 모델로 소급하지 않는다."""
    runs = [r for r in (state.get("runs") or []) if isinstance(r, dict)]
    last = runs[-1] if runs else None
    return {"state": "recorded" if runs else "none", "count": len(runs), "last_run_id": last.get("run_id") if last else None,
            "message": None if runs else "이 저장본에는 실행정보 기록이 없습니다(이전 버전에서 저장됨). 현재 설치된 모델로 채우지 않았습니다."}


def summary_line(runs: list[dict[str, Any]]) -> str:
    """대화창에 보여 줄 한 줄 요약."""
    if not runs:
        return ""
    r = runs[0]
    if r["kind"] == "model_interpretation":
        p, d = r.get("provider") or {}, r.get("deployment") or {}
        who = f"모델 해석 · {p.get('name')} · {p.get('model_id')} (배포 해시 {'확인됨' if d.get('weights_sha256_state') == 'verified' else '미확인'})"
    else:
        who = "규칙 해석(AI 모델 미사용)"
    st = {"success": "성공", "rejected": "거절", "failed": "실패"}[r["status"]]
    return f"실행정보: {who} · {st} · 실행 ID {r['run_id']}" + (f" · 후속 {len(runs) - 1}건" if len(runs) > 1 else "")
