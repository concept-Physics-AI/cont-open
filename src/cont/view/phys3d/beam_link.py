"""Studio 보 시드(`cont.link.seed/1`) → Physics 입력 변환·검증 (읽기 전용 순수 변환, 공유 상태 연결 U5의 서버 쪽 준비).

원칙
- 변환은 쓰지 않고 계산하지 않고 모형을 부르지 않는다. 시드의 `params`는 입력칸을 채우는 읽기 사본일 뿐이라, 저장된 Studio 결과 기록(`ref_reader.read_studio_structure`로 ID·개정·해시를 대조)과
  맞을 때만 값을 "Studio 기록에서 옴"으로 올린다. 기록을 읽지 못하거나 해시가 다르거나 결과가 사라졌으면 거절한다.
- 확정 입력이 되지 못하는 것: 단위(기록에 mm 명시가 없으면), 지지(Studio는 지지를 사용자가 확정했다는 기록을 두지 않는다), 재질(Studio 기록에 재질이 없다 → 탄성계수는 기본값으로 채우지 않는다),
  하중 크기가 없는 보, 설명용 기본값인 치수. 이들은 `needs_confirmation`(확인 필요)로 남고, 사용자가 Physics 쪽에서 명시적으로 확정·변경하기 전에는 계산이 허용되지 않는다(`compute_allowed`).
- Physics가 받을 수 없는 조건(양 끝 핀·롤러가 아닌 지지, 하중 둘 이상, mm가 아닌 단위, 범위 밖 값)은 값을 바꿔 맞추지 않고 거절한다.
- 구멍 판·관·컵은 대상이 아니다(D1: 보 먼저).
단위 규약은 mm·N·MPa. 이 모듈은 `session.save`를 부르지 않는다(세션을 만드는 것은 사용자가 시작하는 별도 동작이다).
"""
from __future__ import annotations

import copy
import math
from typing import Any, Callable, Mapping

from cont.dialogue.studio_link import SEED_SCHEMA
from cont.view.phys3d import ref_reader
from cont.view.phys3d.session import SessionError, validate_link

INPUT_SCHEMA = "cont.link.beam_inputs/1"
OK, NEEDS, REJECTED = "ok", "needs_confirmation", "rejected"
FROM_STUDIO, UNCONFIRMED, MISSING = "from_studio", "needs_confirmation", "missing"
UNITS = {"length": "mm", "width": "mm", "depth": "mm", "load_at": "mm", "load_n": "N", "e_mpa": "MPa"}
LIMITS = {"length": (50.0, 5000.0), "width": (2.0, 500.0), "depth": (2.0, 500.0), "load_n": (0.0, 1e7), "e_mpa": (1.0, 1e7)}   # data.beam_payload와 같은 범위
DIM_KEYS = ("length", "width", "depth", "load_at", "load_n")
CONFIRMABLE = DIM_KEYS + ("e_mpa", "unit", "support")
SUPPORT_LABEL = "양 끝 핀·롤러 단순 지지"
CONFIRMED_BY_STATUS = ("user_input", "measured", "from_data")          # structure.spec.DIMENSION_STATUS
SOURCE_KINDS = ("user_stated", "suggestion_accepted")


class BeamLinkError(ValueError):
    pass


def _rej(code: str, reason: str, **kw: Any) -> dict[str, Any]:
    return {"schema": INPUT_SCHEMA, "status": REJECTED, "code": code, "reason": reason, "inputs": {}, "confirmed_params": {}, "pending": [], "session_state": None, "read_only": True, **kw}


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _same(a: Any, b: Any) -> bool:
    x, y = _num(a), _num(b)
    return x is not None and y is not None and x == y


def _in_range(k: str, v: float, length: float) -> bool:
    if k == "load_at":
        return 0.0 <= v <= length
    lo, hi = LIMITS[k]
    return lo <= v <= hi and (k != "load_n" or v > 0)


def convert_seed(seed: Any, *, project_id: str | None = None,
                 read: Callable[..., dict[str, Any]] | None = ref_reader.read_studio_structure) -> dict[str, Any]:
    """시드를 Physics 보 입력으로 바꾼다. 결과 status: ok(모든 입력이 확정) · needs_confirmation(확인 필요 항목이 남음) · rejected(이유 포함).
    project_id: 지금 Physics 쪽 프로젝트 문맥(주어지면 시드의 프로젝트와 같아야 한다). read=None이면 Studio 기록을 읽지 않으므로 어떤 값도 확정하지 않는다."""
    if not isinstance(seed, Mapping) or seed.get("schema") != SEED_SCHEMA:
        return _rej("bad_seed", "시드 형식이 아닙니다")
    if seed.get("supported") is not True or seed.get("kind") != "beam":
        return _rej("unsupported_target", str(seed.get("reason") or "보 대상이 아닙니다(구멍 판·관·컵은 연결되지 않았습니다)"))
    if seed.get("holes") or seed.get("features"):
        return _rej("unsupported_target", "구멍·형상 변경이 있는 시드는 보 연결 대상이 아닙니다")
    try:
        link = validate_link(seed.get("link"))
    except SessionError as e:
        return _rej("bad_link", f"시드의 link가 올바르지 않습니다: {e}")
    sr = link.get("studio_result")
    pid = link.get("project_id")
    if not sr or not pid:
        return _rej("bad_link", "시드의 link에 프로젝트·Studio 결과 참조가 없습니다")
    if project_id is not None and project_id != pid:
        return _rej("other_project", f"다른 프로젝트의 결과입니다(시드 {pid}, 현재 {project_id}). 열지 않았습니다")
    params = seed.get("params")
    if not isinstance(params, Mapping):
        return _rej("bad_seed", "시드에 입력 값(params)이 없습니다")
    extra = sorted(set(params) - set(DIM_KEYS))
    if extra:
        return _rej("unknown_param", f"알 수 없는 입력 항목이 있어 받지 않았습니다: {', '.join(map(str, extra))}")

    spec: dict[str, Any] | None = None
    studio: dict[str, Any] = {"status": "not_read", "result": dict(sr)}
    if read is not None:
        got = read(pid, sr["id"], revision=sr["version"], sha256=sr["sha256"])
        st = got.get("status")
        studio = {"status": st, "result": dict(sr), "latest": got.get("latest"), "reason": got.get("reason")}
        if st in (ref_reader.MISSING, ref_reader.REJECTED, ref_reader.UNREADABLE, ref_reader.BAD_REF, ref_reader.UNSUPPORTED):
            return _rej("result_gone", f"Studio 결과를 읽을 수 없습니다({st}): {got.get('reason')}", studio=studio)
        if st == ref_reader.HASH_MISMATCH:
            return _rej("hash_mismatch", f"Studio 결과의 해시·개정이 시드와 다릅니다: {got.get('reason')}", studio=studio)
        if st == ref_reader.UNVERIFIED:
            return _rej("unverified", f"Studio 결과의 개정을 확인할 기록이 없어 받지 않았습니다: {got.get('reason')}", studio=studio)
        if st not in (ref_reader.OK, ref_reader.STALE):
            return _rej("result_gone", f"Studio 결과 상태를 알 수 없습니다({st})", studio=studio)
        spec = got.get("spec")
        tid = (link.get("world") or {}).get("target_id")
        if tid and got.get("target_id") and tid != got.get("target_id"):
            return _rej("target_mismatch", "시드의 대상 ID가 Studio 결과의 대상 ID와 다릅니다", studio=studio)
        wv = (link.get("world") or {}).get("version")
        if wv and got.get("world_version") and wv != got.get("world_version"):
            return _rej("target_mismatch", "시드의 world 버전이 Studio 결과 기록과 다릅니다", studio=studio)
        if not isinstance(spec, dict) or spec.get("kind") != "beam":
            return _rej("unsupported_target", "Studio 결과 기록이 보 정의가 아닙니다", studio=studio)
        for k in DIM_KEYS:
            sv = {"length": spec.get("length"), "width": spec.get("width"), "depth": spec.get("depth")}.get(k)
            if k in ("load_at", "load_n"):
                loads = spec.get("loads") if isinstance(spec.get("loads"), list) else []
                if len(loads) != 1 or not isinstance(loads[0], dict):
                    return _rej("unsupported_load", "Physics 보는 하중 하나만 받습니다(하중이 없거나 둘 이상입니다)", studio=studio)
                sv = loads[0].get("at" if k == "load_at" else "magnitude")
            if k in params and params[k] is not None and not _same(params[k], sv):
                return _rej("seed_mismatch", f"시드의 {k}={params[k]!r}가 저장된 Studio 결과의 값 {sv!r}과 다릅니다(시드가 바뀌었거나 오래됐습니다)", studio=studio)
        if spec.get("unit") not in (None, "mm"):
            return _rej("unit_not_supported", f"길이 단위 {spec.get('unit')!r}: Physics는 mm만 받습니다(자동 변환하지 않았습니다)", studio=studio)

    length = _num(params.get("length")) if "length" in params else None
    inputs: dict[str, dict[str, Any]] = {}
    ds = (spec or {}).get("dimension_status")
    src = (spec or {}).get("input_sources") if isinstance((spec or {}).get("input_sources"), dict) else {}

    def confirmed(k: str) -> bool:
        if spec is None:
            return False
        if ds in CONFIRMED_BY_STATUS:
            return True
        return ds == "partial_user_input" and src.get(k) in SOURCE_KINDS

    why_not = ("Studio 기록을 읽어 대조하지 않았습니다" if spec is None else "설명용 기본값입니다(사용자·측정으로 확정된 기록이 없습니다)")
    for k in DIM_KEYS:
        v = params.get(k)
        if v is None:
            inputs[k] = {"value": None, "unit": UNITS[k], "status": MISSING, "reason": "Studio 결과에 값이 없습니다(기본값으로 채우지 않았습니다)"}
            continue
        fv = _num(v)
        if fv is None or (k == "load_at" and length is not None and not _in_range(k, fv, length)) or (k not in ("load_at",) and not _in_range(k, fv, length or 0.0)):
            return _rej("out_of_range", f"{k}={v!r}: Physics가 받는 범위 밖이거나 유한한 수가 아닙니다", studio=studio)
        inputs[k] = {"value": fv, "unit": UNITS[k], "status": FROM_STUDIO if confirmed(k) else UNCONFIRMED}
        if not confirmed(k):
            inputs[k]["reason"] = why_not
        if k == "load_at" and length is None:
            inputs[k].update({"status": UNCONFIRMED, "reason": "보 길이가 없어 하중 위치가 보 안인지 확인할 수 없습니다"})
    # 단위: 기록에 mm이 명시돼 있을 때만 확정
    inputs["unit"] = {"value": "mm", "unit": None, "status": FROM_STUDIO if spec and spec.get("unit") == "mm" else UNCONFIRMED}
    if inputs["unit"]["status"] != FROM_STUDIO:
        inputs["unit"]["reason"] = "Studio 기록에 단위 명시가 없습니다"
        for k in DIM_KEYS:                                              # 단위가 확인되지 않은 숫자는 확정하지 않는다
            if inputs[k]["status"] == FROM_STUDIO:
                inputs[k].update({"status": UNCONFIRMED, "reason": "단위가 확인되지 않았습니다"})
    # 지지: Physics는 양 끝 핀(왼쪽)·롤러(오른쪽)만. 다른 지지는 거절, 같아도 Studio가 사용자 확정 기록을 두지 않으므로 확인 필요
    sup = (spec or {}).get("supports")
    if spec is not None:
        if not isinstance(sup, list) or not sup:
            inputs["support"] = {"value": None, "status": MISSING, "reason": "Studio 결과에 지지 정보가 없습니다"}
        else:
            pairs = sorted((_num(s.get("at")), s.get("kind")) for s in sup if isinstance(s, dict) and _num(s.get("at")) is not None)
            if length is None or pairs != [(0.0, "pin"), (length, "roller")]:
                return _rej("support_not_supported", f"Physics는 {SUPPORT_LABEL}만 받습니다(Studio 지지: {pairs}). 다른 지지로 바꿔 맞추지 않았습니다", studio=studio)
            inputs["support"] = {"value": SUPPORT_LABEL, "status": UNCONFIRMED, "reason": "Studio는 지지를 사용자가 확정했다는 기록을 두지 않습니다. Physics에서 확인해야 합니다"}
    else:
        inputs["support"] = {"value": None, "status": UNCONFIRMED, "reason": why_not}
    inputs["e_mpa"] = {"value": None, "unit": "MPa", "status": MISSING, "reason": "재질·탄성계수가 Studio 결과에 없습니다(기본값 200000을 채우지 않았습니다)"}

    pending = [k for k, v in inputs.items() if v["status"] != FROM_STUDIO]
    confirmed_params = {k: inputs[k]["value"] for k in DIM_KEYS if inputs[k]["status"] == FROM_STUDIO}
    status = OK if not pending else NEEDS
    out = {"schema": INPUT_SCHEMA, "status": status, "code": None, "reason": None if status == OK else "확인이 필요한 입력이 남아 있습니다: " + ", ".join(pending),
           "inputs": inputs, "confirmed_params": confirmed_params, "pending": pending, "studio": studio, "link": link, "read_only": True}
    out["session_state"] = session_state(out)
    if studio.get("status") == ref_reader.STALE:
        out["notice"] = "같은 계통에 더 새 Studio version이 있습니다. 이 시드는 지정한 version 그대로입니다(자동으로 바꾸지 않았습니다)"
    return out


def session_state(conv: Mapping[str, Any]) -> dict[str, Any] | None:
    """변환 결과를 Physics 세션 입력 상태(`session.save`가 받는 모양)로 옮긴 사본. 값이 없는 항목은 키를 만들지 않고(기본값 금지), 확인 필요 항목은 `link_pending`에 남긴다.
    확인 필요 치수는 값을 보여 주되 출처에 '확인 필요'를 적는다. 이 함수는 저장하지 않는다."""
    if conv.get("status") not in (OK, NEEDS):
        return None
    inp = conv["inputs"]
    params = {k: inp[k]["value"] for k in DIM_KEYS if inp[k]["value"] is not None}
    sources = {k: ("Studio 결과에서(" + conv["link"]["studio_result"]["id"] + ")" if inp[k]["status"] == FROM_STUDIO else "Studio 값(확인 필요)") for k in params}
    return {"kind": "beam", "params": {"beam": params}, "sources": sources, "holes": [], "features": [], "messages": [],
            "link": copy.deepcopy(conv["link"]), "link_pending": list(conv["pending"])}


def compute_allowed(state: Mapping[str, Any]) -> tuple[bool, list[str]]:
    """보 계산을 시작해도 되는가. 연결로 만든 세션(`link_pending`이 있음)은 확인 필요 항목이 남아 있거나 필수 값이 없으면 계산하지 않는다.
    연결과 무관한 세션(link_pending 키 없음)은 영향이 없다(True)."""
    if "link_pending" not in state:
        return True, []
    reasons = [f"확인 필요: {k}" for k in (state.get("link_pending") or [])]
    p = ((state.get("params") or {}).get("beam") or {})
    reasons += [f"값 없음: {k}" for k in DIM_KEYS + ("e_mpa",) if p.get(k) is None and f"확인 필요: {k}" not in reasons]
    return not reasons, reasons


def apply_condition_change(state: Mapping[str, Any], request: Mapping[str, Any]) -> dict[str, Any]:
    """사용자가 Physics 쪽에서 명시적으로 낸 조건 변경·확정 요청을 상태 사본에 적용한다(계산·저장하지 않는다).
    request: {"set": {"e_mpa": 210000, "length": 500, ...}, "confirm": ["support", "unit", "length", ...]}.
    - set: 값을 바꾸고 출처를 '사용자 확정(Physics 요청)'으로 적는다. 단위는 mm·N·MPa 고정(값에 단위를 붙이지 않는다).
    - confirm: 지금 값을 확인했다는 뜻이다. 값이 없는 항목(e_mpa 등)은 먼저 set으로 값을 줘야 한다. 지지는 'support'로만 확정한다.
    알 수 없는 항목·범위 밖·불리언·무한수는 BeamLinkError(상태는 바뀌지 않는다)."""
    if not isinstance(request, Mapping) or set(request) - {"set", "confirm"}:
        raise BeamLinkError("요청은 set·confirm만 받습니다")
    st = copy.deepcopy(dict(state))
    beam = dict(((st.get("params") or {}).get("beam")) or {})
    src = dict(st.get("sources") or {})
    pend = list(st.get("link_pending") or [])
    sets = request.get("set") or {}
    if not isinstance(sets, Mapping):
        raise BeamLinkError("set은 객체여야 합니다")
    new = dict(beam)
    for k, v in sets.items():
        if k not in DIM_KEYS + ("e_mpa",):
            raise BeamLinkError(f"바꿀 수 없는 항목입니다: {k}")
        fv = _num(v)
        if fv is None:
            raise BeamLinkError(f"{k}: 유한한 숫자여야 합니다")
        new[k] = fv
    length = _num(new.get("length"))
    for k in sets:
        if length is None or not _in_range(k, new[k], length):
            raise BeamLinkError(f"{k}={new[k]}: 범위 밖입니다")
    if length is not None and _num(new.get("load_at")) is not None and not _in_range("load_at", new["load_at"], length):
        raise BeamLinkError("하중 위치가 보 길이 밖입니다")
    for k in sets:
        src[k] = "사용자 확정(Physics 요청)"
        if k in pend:
            pend.remove(k)
    conf = request.get("confirm") or []
    if not isinstance(conf, (list, tuple)) or any(k not in CONFIRMABLE for k in conf):
        raise BeamLinkError("confirm에는 " + ", ".join(CONFIRMABLE) + " 중 항목만 쓸 수 있습니다")
    for k in conf:
        if k in DIM_KEYS + ("e_mpa",) and new.get(k) is None:
            raise BeamLinkError(f"{k}: 값이 없어 확정할 수 없습니다. 먼저 값을 주세요")
        if k in pend:
            pend.remove(k)
        if k in new:
            src[k] = "사용자 확정(Physics 요청)"
    st.setdefault("params", {})["beam"] = new
    st["sources"] = src
    st["link_pending"] = pend
    return st


def compute_confirmed(state: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """사용자가 계산을 시작한 경우의 서버 계산(확인 필요 항목이 남았으면 BeamLinkError). 해석해 계산 한 번과 결과 산출물 기록 한 번을 한다. (payload, 결과 참조)."""
    ok, why = compute_allowed(state)
    if not ok:
        raise BeamLinkError("계산하지 않았습니다. " + "; ".join(why))
    from cont.view.phys3d import data, session
    params = dict(((state.get("params") or {}).get("beam")) or {})
    payload = data.beam_payload(params)
    return payload, session.record_result("beam", params, payload)
