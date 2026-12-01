"""이미지 이해 관측 등록부(U1). 공급자가 돌려준 관측 후보를 검증하고, 원본·개정·분석 범위별로 최신 관측 한 세트만 보관한다.

확정 설계(docs/execution_ledger.yaml image_understanding_confirmed_design)
- 상태: SUCCESS(정상 실행·후보 없음이면 observations=[]) / UNAVAILABLE / UNSUPPORTED / FAILED·INVALID_RESPONSE(사유 기록).
  늦게 도착한 이전 요청은 STALE로 기록만 하고 등록·정리를 하지 않는다.
- 후보 전체를 먼저 검증하고 하나라도 잘못되면 등록하지 않는다(all-or-nothing). 등록 중 실패하면 이번 호출이 쓴 기록만 되돌린다.
- 이전 관측은 '빈 성공이 해당 범위의 최신 결과로 확정됐을 때'만 정리한다. 사용 불가·미지원·실패·늦은 응답은 현재 근거를 지우지 않는다.
- 늦은 응답 차단: begin_request()가 요청 세대·원본 개정을 기록하고, 응답이 도착했을 때 현재 값과 비교한다.
- 재실행해도 중복 누적 없음: 성공하면 그 범위의 세트가 통째로 교체된다.
- 관측에는 원본 위치·원본 sha256·개정·공급자 모형ID@버전(모르면 null+사유)·run 참조(cont.run/1 형식과 맞춘 실행 기록)를 남긴다.
- 이미지에 절대 척도가 없으면 실제 치수를 확정하지 않는다(scale_state, real_dimension_confirmed).

이 등록부는 파일 하나씩 쓰는 최소 저장소다(기존 산출물 원장 service/ledger.py는 항목을 쓰고 나면 지우거나 바꾸지 않아 교체·정리에 맞지 않는다).
원장과의 연결은 source_verifier(원본 ID와 바이트 대조, 예: Ledger.check_content)로만 한다. cont_models는 cont를 가져오지 않으므로 호출 가능 객체로 받는다.
이 모듈은 실제 공급자를 호출하지 않는다(공급자는 observe.py의 인터페이스로만 받는다). 한 프로세스 안의 동시 호출만 잠근다.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .base import ImageInput
from .observe import CAPABILITY, PROVIDER_STATUSES, ObservationRequest, ObservationResponse, ProviderUnavailable, ProviderUnsupported

RUN_SCHEMA = "cont.run/1"
OBS_SCHEMA = "cont.observation/1"
STATES = ("SUCCESS", "UNAVAILABLE", "UNSUPPORTED", "FAILED", "INVALID_RESPONSE", "STALE")
_RUN_STATUS = {"SUCCESS": "success", "UNAVAILABLE": "rejected", "UNSUPPORTED": "rejected", "STALE": "rejected",
               "FAILED": "failed", "INVALID_RESPONSE": "failed"}
SCALE_STATES = ("absolute_reference", "relative_only", "unknown")
REAL_LENGTH_UNITS = ("um", "μm", "mm", "cm", "m", "in", "inch", "ft")
_UNVERIFIED_VERSION = "공급자 응답이 고정 버전 식별자를 알려 주지 않음(추정하지 않음)"
_UNVERIFIED_MODEL = "공급자 응답이 모형 ID를 알려 주지 않음(추정하지 않음)"
_UNVERIFIED_DIGEST = "공급자 어댑터가 배포 식별값(digest)을 반환하지 않아 확인하지 못함"
_SHA = re.compile(r"^[0-9a-f]{64}$")
_EPS = 1e-9


class RegistryError(Exception):
    pass


@dataclass(frozen=True)
class SourceRef:
    """관측 대상 원본. source_id는 호출하는 쪽의 원본 ID(예: 산출물 원장 항목 ID), revision은 0 이상의 정수."""
    source_id: str
    sha256: str
    revision: int = 0
    name: str = ""


@dataclass(frozen=True)
class Ticket:
    """요청을 보낼 때 받은 요청 세대 표. 응답이 돌아올 때 현재 세대·개정과 비교한다."""
    scope_key: str
    source_id: str
    analysis_scope: str
    generation: int
    revision: int


@dataclass
class Outcome:
    status: str
    reason: str | None = None
    applied: bool = False              # 이 호출이 등록부의 현재 세트를 바꿨는가
    cleared_previous: bool = False     # 빈 성공으로 이전 관측을 정리했는가
    observation_ids: list[str] = field(default_factory=list)
    run_id: str | None = None
    run: dict[str, Any] | None = None
    rolled_back: bool = False


def _canon(o: Any) -> str:
    return json.dumps(o, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def validate_candidates(obs: Any) -> list[dict[str, Any]]:
    """후보 전체를 먼저 검증한다. 하나라도 잘못되면 ValueError(어느 후보의 무엇이 잘못인지 포함)."""
    if not isinstance(obs, list):
        raise ValueError("observations가 목록이 아님")
    out = []
    for i, c in enumerate(obs):
        p = f"후보 {i}"
        if not isinstance(c, dict):
            raise ValueError(f"{p}: 객체가 아님")
        kind, label = c.get("kind"), c.get("label")
        if not isinstance(kind, str) or not kind.strip() or len(kind) > 40:
            raise ValueError(f"{p}: kind가 비었거나 잘못됨")
        if not isinstance(label, str) or not label.strip() or len(label) > 200:
            raise ValueError(f"{p}: label이 비었거나 잘못됨")
        loc = c.get("location")
        region = tsec = None
        if loc is not None:
            if not isinstance(loc, dict):
                raise ValueError(f"{p}: location이 객체가 아님")
            region, tsec = loc.get("region"), loc.get("time_s")
            if region is not None:
                if not isinstance(region, dict) or not all(_num(region.get(k)) for k in "xywh"):
                    raise ValueError(f"{p}: region은 x,y,w,h 숫자여야 함")
                x, y, w, h = (float(region[k]) for k in "xywh")
                if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > 1 + _EPS or y + h > 1 + _EPS:
                    raise ValueError(f"{p}: region이 0~1 정규화 범위를 벗어남")
                region = {"x": x, "y": y, "w": w, "h": h}
            if tsec is not None and (not _num(tsec) or tsec < 0):
                raise ValueError(f"{p}: time_s가 0 이상의 유한한 수가 아님")
        meas = c.get("measurement")
        if meas is not None:
            if not isinstance(meas, dict) or not _num(meas.get("value")) or not isinstance(meas.get("unit"), str) or not meas["unit"].strip():
                raise ValueError(f"{p}: measurement는 유한한 value와 unit이 필요함")
            meas = {"value": float(meas["value"]), "unit": meas["unit"].strip()}
        scale = c.get("scale_state", "unknown")
        if scale not in SCALE_STATES:
            raise ValueError(f"{p}: scale_state는 {', '.join(SCALE_STATES)} 중 하나여야 함")
        sref = c.get("scale_reference")
        if sref is not None and not isinstance(sref, str):
            raise ValueError(f"{p}: scale_reference가 문자열이 아님")
        if scale == "absolute_reference" and not (isinstance(sref, str) and sref.strip()):
            raise ValueError(f"{p}: absolute_reference는 척도 근거(scale_reference)가 필요함")
        conf = c.get("confidence")
        if conf is not None and (not _num(conf) or not 0 <= conf <= 1):
            raise ValueError(f"{p}: confidence가 0~1이 아님")
        real = bool(meas and meas["unit"].lower() in REAL_LENGTH_UNITS and scale == "absolute_reference")
        rec: dict[str, Any] = {"kind": kind.strip(), "label": label.strip(), "region": region, "time_s": float(tsec) if tsec is not None else None,
                               "measurement": meas, "scale_state": scale, "scale_reference": sref.strip() if isinstance(sref, str) and sref.strip() else None,
                               "real_dimension_confirmed": real, "confidence": float(conf) if conf is not None else None}
        if meas and meas["unit"].lower() in REAL_LENGTH_UNITS and not real:
            rec["scale_note"] = "이미지에 절대 척도 근거가 없어 실제 치수로 확정하지 않음(공급자가 말한 값일 뿐)"
        out.append(rec)
    return out


class ObservationRegistry:
    def __init__(self, root: str | Path, source_verifier: Callable[[str, bytes], None] | None = None):
        self.root = Path(root)
        for d in ("obs", "scopes", "runs"):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        self._verify = source_verifier
        self._lock = threading.RLock()

    # --- 저장 ---
    def _write(self, path: Path, obj: Any) -> None:
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(obj, f, ensure_ascii=False, sort_keys=True); f.flush(); os.fsync(f.fileno())
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    @staticmethod
    def scope_key(source_id: str, analysis_scope: str) -> str:
        return hashlib.sha256(_canon([source_id, analysis_scope]).encode("utf-8")).hexdigest()[:16]

    def _state(self, key: str) -> dict[str, Any] | None:
        p = self.root / "scopes" / f"{key}.json"
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (ValueError, UnicodeError):
            raise RegistryError(f"범위 기록이 깨졌습니다: {key}") from None

    # --- 요청 세대 ---
    def begin_request(self, source: SourceRef, analysis_scope: str = "full") -> Ticket:
        if not isinstance(source.source_id, str) or not source.source_id:
            raise ValueError("원본 ID가 필요합니다")
        if not isinstance(source.sha256, str) or not _SHA.fullmatch(source.sha256):
            raise ValueError("원본 sha256이 올바르지 않습니다")
        if isinstance(source.revision, bool) or not isinstance(source.revision, int) or source.revision < 0:
            raise ValueError("원본 개정은 0 이상의 정수여야 합니다")
        key = self.scope_key(source.source_id, analysis_scope)
        with self._lock:
            st = self._state(key) or {"scope_key": key, "source_id": source.source_id, "analysis_scope": analysis_scope, "generation": 0,
                                      "revision": source.revision, "observation_ids": [], "applied_run_id": None, "applied_revision": None}
            if source.revision < st["revision"]:
                raise ValueError(f"이미 더 새로운 개정({st['revision']})이 요청되어 이전 개정({source.revision})은 요청할 수 없습니다")
            st["generation"] += 1
            st["revision"] = source.revision
            self._write(self.root / "scopes" / f"{key}.json", st)
            return Ticket(key, source.source_id, analysis_scope, st["generation"], source.revision)

    def cancel_request(self, ticket: Ticket) -> bool:
        """요청을 취소한다. 이 세대의 응답이 나중에 도착해도 등록·정리를 하지 않는다(STALE, 사유 cancelled_request). 이미 끝난 요청이면 의미가 없다."""
        with self._lock:
            st = self._state(ticket.scope_key)
            if st is None or st["generation"] < ticket.generation:
                return False
            c = list(st.get("cancelled") or [])
            if ticket.generation not in c:
                c = (c + [ticket.generation])[-100:]
            st["cancelled"] = c
            self._write(self.root / "scopes" / f"{ticket.scope_key}.json", st)
            return True

    # --- 조회 ---
    def current(self, source_id: str, analysis_scope: str = "full") -> list[dict[str, Any]]:
        st = self._state(self.scope_key(source_id, analysis_scope))
        if not st:
            return []
        out = []
        for oid in st["observation_ids"]:
            try:
                out.append(json.loads((self.root / "obs" / f"{oid}.json").read_text(encoding="utf-8")))
            except (OSError, ValueError):
                raise RegistryError(f"관측 기록이 없거나 깨졌습니다: {oid}") from None
        return out

    def run(self, run_id: str) -> dict[str, Any]:
        if not re.fullmatch(r"ex-[0-9a-f]{20}", str(run_id)):
            raise RegistryError("올바르지 않은 run ID")
        return json.loads((self.root / "runs" / f"{run_id}.json").read_text(encoding="utf-8"))

    # --- 기록 만들기 ---
    @staticmethod
    def _provider_info(provider: Any, resp: ObservationResponse | None) -> dict[str, Any]:
        mid = (resp.model_id if resp and resp.model_id else None) or (getattr(provider, "model", None) or None)
        ver = (resp.model_version if resp and resp.model_version else None) or (getattr(provider, "version", None) or None)
        mid = mid if isinstance(mid, str) and mid else None
        ver = ver if isinstance(ver, str) and ver else None
        ref = f"{mid}@{ver}" if mid and ver else None
        reason = None if ref else (_UNVERIFIED_MODEL if not mid else _UNVERIFIED_VERSION)
        return {"name": getattr(provider, "name", None), "model_id": mid, "version": ver,
                "version_state": "reported" if ver else "unverified", "version_reason": None if ver else _UNVERIFIED_VERSION,
                "model_ref": ref, "model_ref_reason": reason}

    def _run_record(self, status: str, reason: str | None, ticket: Ticket, source: SourceRef, provider: Any, resp: ObservationResponse | None,
                    obs_ids: list[str], run_id: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        rec = {"schema": RUN_SCHEMA, "run_id": run_id, "parent_run_id": None, "kind": "model_interpretation", "subkind": "vision_observation",
               "status": _RUN_STATUS[status], "reason": reason, "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
               "request": {"session": None, "client": None, "seq": ticket.generation, "text": "image_observation"},
               "provider": self._provider_info(provider, resp),
               "deployment": {"provider_digest": None, "provider_digest_state": "unverified", "provider_digest_reason": _UNVERIFIED_DIGEST,
                              "weights_sha256": None, "weights_sha256_state": "unverified", "weights_sha256_reason": "가중치 sha256은 확인하지 않음",
                              "registry": {"state": "not_registered", "id_version": None}},
               "scene": {"kind": "image", "geom_version_in": None, "geom_version_out": None},
               "scope": {"scope": ticket.analysis_scope, "applies_to": source.source_id, "target_label": source.name or None, "kept": None, "target": None, "selection": None},
               "outputs": {"result_ids": [], "result_run_ids": [], "step_artifact_ids": [], "observation_ids": list(obs_ids)},
               "solver": None,
               "observation": {"state": status, "generation": ticket.generation, "revision": ticket.revision, "source_id": source.source_id,
                               "source_sha256": source.sha256, "analysis_scope": ticket.analysis_scope, **(extra or {})}}
        return rec

    # --- 실행·등록 ---
    def observe(self, provider: Any, image: ImageInput, source: SourceRef, ticket: Ticket | None = None, capability: str = CAPABILITY) -> Outcome:
        """공급자를 한 번 부르고 결과를 등록한다. ticket은 요청을 보낼 때 begin_request로 받은 것(없으면 지금 받는다)."""
        ticket = ticket or self.begin_request(source, "full")
        base = {"ticket": ticket, "source": source}
        # 1. 원본 확인(호출 전). 바이트가 원본 sha256과 다르면 근거로 쓸 수 없다.
        if hashlib.sha256(image.data).hexdigest() != source.sha256:
            return self._finish("FAILED", "source_checksum_mismatch", provider, None, [], **base)
        if self._verify is not None:
            try:
                self._verify(source.source_id, image.data)
            except Exception as e:
                return self._finish("FAILED", f"source_verification_failed: {str(e)[:160]}", provider, None, [], **base)
        caps = getattr(provider, "capabilities", None)
        if caps is not None and capability not in caps:
            return self._finish("UNSUPPORTED", f"capability_not_supported: {capability}", provider, None, [], **base)
        # 2. 호출
        try:
            resp = provider.observe(ObservationRequest(image, source.source_id, source.sha256, source.revision, ticket.analysis_scope, capability))
        except ProviderUnavailable as e:
            return self._finish("UNAVAILABLE", str(e)[:200] or "provider_unavailable", provider, None, [], **base)
        except ProviderUnsupported as e:
            return self._finish("UNSUPPORTED", str(e)[:200] or "capability_not_supported", provider, None, [], **base)
        except Exception as e:
            return self._finish("FAILED", f"{type(e).__name__}: {str(e)[:160]}", provider, None, [], **base)
        # 3. 응답 검증(전체)
        if not isinstance(resp, ObservationResponse):
            return self._finish("INVALID_RESPONSE", "response_type_invalid", provider, None, [], **base)
        if resp.status not in PROVIDER_STATUSES:
            return self._finish("INVALID_RESPONSE", f"unknown_status: {str(resp.status)[:40]}", provider, resp, [], **base)
        if resp.status != "SUCCESS":
            return self._finish(resp.status, (resp.reason or resp.status.lower())[:200], provider, resp, [], **base)
        if resp.source_id is not None and resp.source_id != source.source_id:
            return self._finish("INVALID_RESPONSE", "source_id_mismatch", provider, resp, [], **base)
        if resp.source_sha256 is not None and resp.source_sha256 != source.sha256:
            return self._finish("INVALID_RESPONSE", "source_sha256_mismatch", provider, resp, [], **base)
        try:
            cands = validate_candidates(resp.observations)
        except ValueError as e:
            return self._finish("INVALID_RESPONSE", str(e)[:200], provider, resp, [], **base)
        return self._finish("SUCCESS", None, provider, resp, cands, **base)

    def _finish(self, status: str, reason: str | None, provider: Any, resp: ObservationResponse | None, cands: list[dict[str, Any]],
                *, ticket: Ticket, source: SourceRef) -> Outcome:
        with self._lock:
            key = ticket.scope_key
            try:
                st = self._state(key)
            except RegistryError:
                st = None
            cancelled = st is not None and ticket.generation in (st.get("cancelled") or [])
            stale = cancelled or st is None or st["generation"] != ticket.generation or st["revision"] != ticket.revision
            run_id = "ex-" + uuid.uuid4().hex[:20]
            if stale:
                why = "cancelled_request" if cancelled else "stale_request"
                rec = self._run_record("STALE", why, ticket, source, provider, resp, [], run_id,
                                       {"provider_state": status, "current_generation": st["generation"] if st else None,
                                        "current_revision": st["revision"] if st else None})
                return self._record_only(Outcome("STALE", why, run_id=run_id, run=rec), rec)
            if status != "SUCCESS":
                rec = self._run_record(status, reason, ticket, source, provider, resp, [], run_id, {"previous_kept": True})
                return self._record_only(Outcome(status, reason, run_id=run_id, run=rec), rec)
            return self._commit(st, ticket, source, provider, resp, cands, run_id)

    def _record_only(self, out: Outcome, rec: dict[str, Any]) -> Outcome:
        try:
            self._write(self.root / "runs" / f"{rec['run_id']}.json", rec)
        except Exception:
            out.run_id = None   # 실행 기록을 못 남겼음을 숨기지 않는다
            out.reason = f"{out.reason}; run_record_write_failed" if out.reason else "run_record_write_failed"
        return out

    def _commit(self, st: dict[str, Any], ticket: Ticket, source: SourceRef, provider: Any, resp: ObservationResponse, cands: list[dict[str, Any]], run_id: str) -> Outcome:
        pinfo = self._provider_info(provider, resp)
        obs: list[dict[str, Any]] = []
        for i, c in enumerate(cands):
            oid = "obs-" + hashlib.sha256(_canon([run_id, i, c]).encode("utf-8")).hexdigest()[:16]
            obs.append({"schema": OBS_SCHEMA, "observation_id": oid, **c, "location": {"file": source.name or None, "region": c["region"], "time_s": c["time_s"]},
                        "source": {"source_id": source.source_id, "sha256": source.sha256, "revision": source.revision, "name": source.name or None},
                        "analysis_scope": ticket.analysis_scope, "provider": pinfo, "run_ref": run_id, "generation": ticket.generation})
            del obs[-1]["region"], obs[-1]["time_s"]
        ids = [o["observation_id"] for o in obs]
        rec = self._run_record("SUCCESS", None, ticket, source, provider, resp, ids, run_id)
        created: list[Path] = []
        old_ids = list(st["observation_ids"])
        try:
            p = self.root / "runs" / f"{run_id}.json"; self._write(p, rec); created.append(p)
            for o in obs:
                p = self.root / "obs" / f"{o['observation_id']}.json"; self._write(p, o); created.append(p)
            new_st = {**st, "observation_ids": ids, "applied_run_id": run_id, "applied_revision": source.revision}
            self._write(self.root / "scopes" / f"{ticket.scope_key}.json", new_st)   # 여기서 세트가 바뀐다(마지막 단계)
        except Exception as e:
            for p in created:                                   # 이번 호출이 쓴 기록만 되돌린다
                try:
                    p.unlink()
                except FileNotFoundError:
                    pass
            fail_id = "ex-" + uuid.uuid4().hex[:20]
            frec = self._run_record("FAILED", f"register_failed: {type(e).__name__}", ticket, source, provider, resp, [], fail_id, {"previous_kept": True, "rolled_back": True})
            out = self._record_only(Outcome("FAILED", f"register_failed: {type(e).__name__}", run_id=fail_id, run=frec, rolled_back=True), frec)
            return out
        for oid in old_ids:                                     # 새 세트가 확정된 뒤에만 이전 관측을 정리
            if oid not in ids:
                try:
                    (self.root / "obs" / f"{oid}.json").unlink()
                except OSError:
                    pass
        return Outcome("SUCCESS", None, applied=True, cleared_previous=(not ids and bool(old_ids)), observation_ids=ids, run_id=run_id, run=rec)
