"""잔차 계약(R-계약). 잔차를 한 점수로 합치지 않고 종류별로 따로 기록한다.

- 종류: 관측 차이 / 물리식 잔차 / 경계·초기조건 잔차 / 보존량 오차 / 수치 오차·수렴 지표.
- 관측이 없으면 0이나 임의 숫자를 채우지 않고 빈 상태만 돌려준다.
- 출처가 synthetic_test·analytic_reference면 '실제 계측과 비교했다'(validated_against_real)는 표시가 켜질 수 없다.
- 보의 표시용 점(화면 곡선)을 미분해 만든 값은 물리식 잔차로 내지 않는다(요청 거절).
- 이 모듈은 실제 관측 정확도를 검증하지 않는다. 계약·상태·정렬 규칙만 정한다.
- 단위 변환과 시간 정렬은 cont.signal의 함수를 그대로 쓴다.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

import numpy as np

from cont.signal.align import AlignError, regularize
from cont.signal.units import UnitError, canonical, convert, dimension

SCHEMA = 1
KINDS = {
    "observation_difference": "관측 차이",
    "physics_equation": "물리식 잔차",
    "boundary_initial": "경계·초기조건 잔차",
    "conservation": "보존량 오차",
    "numerical": "수치 오차·수렴 지표",
}
ORIGINS = ("real_measurement", "synthetic_test", "analytic_reference")
ALIGN_STATUSES = ("no_observation", "alignment_failed", "partial", "ready")
# 화면 표시용으로 뽑은 점·곡선에서 만든 요청은 거절한다 (보 표시 곡선의 단순 미분 포함)
DISPLAY_SOURCES = ("beam_display_curve", "display_samples", "display_curve")
SIGN_DEFAULT = "y_obs - H(y_pred)"


class ResidualError(ValueError):
    pass


class ResidualRefused(ResidualError):
    """계약상 만들 수 없는 잔차 요청."""


@dataclass(frozen=True)
class ObservationOperator:
    """관측 연산자 H의 약속: 센서 방향·좌표 대응·단위·시간 정렬."""
    sensor_direction: str                      # 예: "z", "normal"
    coordinate_map: Mapping[str, Any]          # 예: {"sensor_x_m": 0.5, "model_node": "x=0.5"}
    unit: str                                  # 비교에 쓰는 단위(config/units.yaml)
    time_offset_s: float = 0.0
    dt_s: float | None = None                  # 정렬 격자 간격
    max_gap_s: float | None = None             # 허용 보간 간격
    version: str = "H-1"

    def validate(self) -> None:
        if not self.sensor_direction or not self.coordinate_map:
            raise ResidualError("관측 연산자에는 센서 방향과 좌표 대응이 필요합니다")
        try:
            canonical(self.unit)
        except UnitError as e:
            raise ResidualError(str(e)) from e
        if self.dt_s is not None and not (self.dt_s > 0) or self.max_gap_s is not None and not (self.max_gap_s > 0):
            raise ResidualError("dt와 허용 보간 간격은 0보다 커야 합니다")
        if not math.isfinite(self.time_offset_s):
            raise ResidualError("시간 어긋남은 유한한 숫자여야 합니다")

    def to_dict(self) -> dict[str, Any]:
        return {"sensor_direction": self.sensor_direction, "coordinate_map": dict(self.coordinate_map), "unit": self.unit,
                "time_offset_s": self.time_offset_s, "dt_s": self.dt_s, "max_gap_s": self.max_gap_s, "version": self.version}

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "ObservationOperator":
        return cls(d["sensor_direction"], dict(d["coordinate_map"]), d["unit"], float(d.get("time_offset_s", 0.0)),
                   d.get("dt_s"), d.get("max_gap_s"), d.get("version", "H-1"))


def _hash(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def _clean(arr: Sequence[float | None] | None) -> list[float | None] | None:
    if arr is None:
        return None
    return [None if v is None or not math.isfinite(float(v)) else float(v) for v in arr]


@dataclass(frozen=True)
class ResidualRecord:
    kind: str
    origin: str
    definition: str                            # 식·정의 문장
    sign_convention: str                       # 부호 규약 (예: "y_obs - H(y_pred)")
    unit: str
    equation_version: str                      # 식/연산자 버전
    positions: list[Any]                       # 평가 위치 (점마다)
    times_s: list[float]                       # 평가 시각 (점마다)
    raw: list[float | None]                    # 원시 잔차, 결측은 None
    valid_mask: list[bool]
    normalized: list[float | None] | None = None
    normalization_basis: str | None = None     # 정규화 기준 문장
    normalization_scale: float | None = None
    max_interp_gap_s: float | None = None
    uncertainty: float | None = None           # None = 미상
    operator: ObservationOperator | None = None
    status: str = "ready"
    reason: str = ""
    synthetic_only_marker: bool = field(default=False)   # 자동시험 전용 표시

    # ---- 파생 ----
    @property
    def validated_against_real(self) -> bool:
        """실제 계측과 비교된 값이 들어 있다는 표시일 뿐, 정확도 검증이 끝났다는 뜻이 아니다."""
        return self.origin == "real_measurement" and self.status in ("ready", "partial")

    @property
    def data_hash(self) -> str:
        return _hash({"kind": self.kind, "origin": self.origin, "unit": self.unit, "sign": self.sign_convention, "version": self.equation_version,
                      "positions": self.positions, "times_s": self.times_s, "raw": self.raw, "mask": self.valid_mask,
                      "normalized": self.normalized, "scale": self.normalization_scale,
                      "operator": self.operator.to_dict() if self.operator else None})

    def validate(self) -> None:
        if self.kind not in KINDS:
            raise ResidualError(f"모르는 잔차 종류입니다: {self.kind[:30]}")
        if self.origin not in ORIGINS:
            raise ResidualError(f"출처는 {', '.join(ORIGINS)} 중 하나여야 합니다")
        if self.status not in ALIGN_STATUSES:
            raise ResidualError("모르는 상태입니다")
        for name in ("definition", "sign_convention", "equation_version", "unit"):
            if not str(getattr(self, name)).strip():
                raise ResidualError(f"'{name}'을(를) 적어야 합니다")
        if self.kind == "observation_difference" and self.operator is None:
            raise ResidualError("관측 차이에는 관측 연산자 H가 필요합니다")
        if self.operator is not None:
            self.operator.validate()
        if self.status == "no_observation":
            if self.raw or self.normalized:
                raise ResidualError("관측이 없는 상태에는 값을 채울 수 없습니다")
            return
        n = len(self.raw)
        if not (len(self.positions) == len(self.times_s) == len(self.valid_mask) == n):
            raise ResidualError("위치·시각·마스크·값의 개수가 같아야 합니다")
        if self.status == "alignment_failed":
            if n or not self.reason:
                raise ResidualError("정렬 실패에는 이유가 필요하고 값은 없어야 합니다")
            return
        if n == 0:
            raise ResidualError("값이 없는데 상태가 ready/partial입니다")
        for v, ok in zip(self.raw, self.valid_mask):
            if ok and (v is None or not math.isfinite(v)):
                raise ResidualError("유효 표시된 칸에 유한한 값이 없습니다")
            if not ok and v is not None:
                raise ResidualError("결측 칸에는 값을 두지 않습니다")
        missing = not all(self.valid_mask)
        if self.status == "ready" and missing:
            raise ResidualError("결측이 있으면 상태는 partial이어야 합니다")
        if self.status == "partial" and not missing:
            raise ResidualError("결측이 없는데 partial입니다")
        if not any(self.valid_mask):
            raise ResidualError("유효한 값이 하나도 없습니다")
        if self.normalized is not None:
            if len(self.normalized) != n or not self.normalization_basis or not (self.normalization_scale and self.normalization_scale > 0):
                raise ResidualError("정규화 잔차에는 같은 길이와 정규화 기준·양수 배율이 필요합니다")
        if self.uncertainty is not None and not (math.isfinite(self.uncertainty) and self.uncertainty >= 0):
            raise ResidualError("불확도는 0 이상의 유한한 값이거나 미상(None)이어야 합니다")
        if self.origin != "real_measurement" and not self.synthetic_only_marker:
            raise ResidualError("실제 계측이 아닌 출처에는 자동시험 전용 표식이 필요합니다")

    def to_dict(self) -> dict[str, Any]:
        return {"schema": SCHEMA, "kind": self.kind, "kind_label": KINDS.get(self.kind, ""), "origin": self.origin, "definition": self.definition,
                "sign_convention": self.sign_convention, "unit": self.unit, "equation_version": self.equation_version,
                "positions": self.positions, "times_s": self.times_s, "raw": self.raw, "valid_mask": self.valid_mask,
                "normalized": self.normalized, "normalization_basis": self.normalization_basis, "normalization_scale": self.normalization_scale,
                "max_interp_gap_s": self.max_interp_gap_s, "uncertainty": self.uncertainty if self.uncertainty is not None else "unknown",
                "operator": self.operator.to_dict() if self.operator else None, "status": self.status, "reason": self.reason,
                "synthetic_only_marker": self.synthetic_only_marker, "validated_against_real": self.validated_against_real,
                "data_hash": self.data_hash}

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "ResidualRecord":
        if d.get("schema") != SCHEMA:
            raise ResidualError("잔차 기록의 형식 번호가 맞지 않습니다")
        unc = d.get("uncertainty")
        rec = cls(d["kind"], d["origin"], d["definition"], d["sign_convention"], d["unit"], d["equation_version"], list(d["positions"]),
                  [float(x) for x in d["times_s"]], _clean(d["raw"]) or [], [bool(x) for x in d["valid_mask"]], _clean(d.get("normalized")),
                  d.get("normalization_basis"), d.get("normalization_scale"), d.get("max_interp_gap_s"),
                  None if unc in (None, "unknown") else float(unc),
                  ObservationOperator.from_dict(d["operator"]) if d.get("operator") else None, d["status"], d.get("reason", ""),
                  bool(d.get("synthetic_only_marker", False)))
        rec.validate()
        if d.get("data_hash") != rec.data_hash:
            raise ResidualError("데이터 해시가 맞지 않습니다 (값이 바뀌었거나 손상되었습니다)")
        if d.get("validated_against_real") != rec.validated_against_real:
            raise ResidualError("'실제 계측과 비교' 표시가 출처와 맞지 않습니다")
        return rec


def to_json(rec: ResidualRecord) -> str:
    rec.validate()
    return json.dumps(rec.to_dict(), ensure_ascii=False, allow_nan=False)


def from_json(text: str) -> ResidualRecord:
    try:
        return ResidualRecord.from_dict(json.loads(text))
    except (KeyError, TypeError) as e:
        raise ResidualError(f"잔차 기록의 항목이 빠졌거나 모양이 맞지 않습니다: {type(e).__name__}") from e


def request_residual(kind: str, derived_from: str) -> None:
    """잔차를 만들기 전 요청 검사. 화면 표시용 점에서 만든 요청은 어떤 종류든 거절한다."""
    if kind not in KINDS:
        raise ResidualRefused(f"모르는 잔차 종류입니다: {kind[:30]}")
    if derived_from in DISPLAY_SOURCES:
        raise ResidualRefused("보 표시 곡선(화면용 점)을 단순 미분한 값은 물리식 잔차로 낼 수 없습니다. "
                              "해석해·솔버의 지배식, 또는 저장된 해석 격자에서 계산해 주세요" if kind == "physics_equation" else
                              "화면 표시용 점에서는 잔차를 만들지 않습니다. 해석해·솔버·관측 자료를 기준으로 요청해 주세요")


def empty_state(kind: str, reason: str | None = None, next_action: str | None = None) -> dict[str, Any]:
    """관측이 없을 때 화면용 빈 상태. 값(0 포함)을 넣지 않는다."""
    label = KINDS.get(kind, kind)
    return {"status": "no_observation", "kind": kind, "kind_label": label, "values": None, "validated_against_real": False,
            "reason": reason or f"{label}을(를) 계산할 관측 자료가 아직 없습니다",
            "next_action": next_action or "관측 파일(시간·값·단위 열)을 올리면 같은 조건의 계산과 비교합니다"}


def _failed(kind: str, origin: str, reason: str, op: ObservationOperator | None) -> ResidualRecord:
    return ResidualRecord(kind, origin, "관측 차이", SIGN_DEFAULT, op.unit if op else "-", op.version if op else "-", [], [], [], [], status="alignment_failed",
                          reason=reason, operator=op, synthetic_only_marker=origin != "real_measurement")


def build_observation_residual(*, origin: str, t_obs, y_obs, obs_unit: str, t_pred, y_pred, pred_unit: str, positions: Sequence[Any],
                               op: ObservationOperator, definition: str = "관측값에서 예측값의 관측 연산자 적용 결과를 뺀 차이",
                               normalization_scale: float | None = None, normalization_basis: str | None = None,
                               uncertainty: float | None = None) -> ResidualRecord | dict[str, Any]:
    """관측 차이 y_obs - H(y_pred). 관측이 비었으면 빈 상태 dict, 정렬이 안 되면 alignment_failed 기록을 돌려준다."""
    if origin not in ORIGINS:
        raise ResidualError("출처가 맞지 않습니다")
    op.validate()
    if t_obs is None or y_obs is None or len(t_obs) == 0:
        return empty_state("observation_difference")
    try:
        if dimension(obs_unit) != dimension(op.unit) or dimension(pred_unit) != dimension(op.unit):
            raise UnitError(f"차원이 다릅니다: 관측 {obs_unit}, 예측 {pred_unit}, 비교 단위 {op.unit}")
        yo = np.asarray(convert(np.asarray(y_obs, float), obs_unit, op.unit))
        yp = np.asarray(convert(np.asarray(y_pred, float), pred_unit, op.unit))
        tp = np.asarray(t_pred, float)
        to = np.asarray(t_obs, float) + op.time_offset_s
        if not (tp.shape == yp.shape == np.asarray(positions, dtype=object).shape[:1]):
            raise AlignError("예측 시각·값·위치의 개수가 다릅니다")
        if op.dt_s is None or op.max_gap_s is None:
            raise AlignError("시간 정렬에 쓸 dt와 허용 보간 간격이 정해지지 않았습니다")
        al = regularize(to, yo, op.dt_s, op.max_gap_s)
        if tp.min() < al.t[0] - 1e-9 or tp.max() > al.t[-1] + 1e-9:
            raise AlignError("예측 시각이 관측 시간 범위 밖에 있습니다 (외삽하지 않습니다)")
        k = np.clip(np.floor((tp - al.t[0]) / op.dt_s + 1e-9).astype(int), 0, al.t.size - 1)
        k2 = np.clip(k + 1, 0, al.t.size - 1)
        frac = np.clip((tp - al.t[k]) / op.dt_s, 0, 1)
        o = al.values[k] * (1 - frac) + al.values[k2] * frac
        o = np.where(frac == 0, al.values[k], o)
    except (UnitError, AlignError, ValueError) as e:
        return _failed("observation_difference", origin, str(e), op)
    ok = np.isfinite(o)
    if not ok.any():
        return _failed("observation_difference", origin, "허용 보간 간격 안에 관측값이 있는 평가 점이 없습니다", op)
    raw = np.where(ok, o - yp, np.nan)
    rl = [float(v) if m else None for v, m in zip(raw, ok)]
    norm = None
    if normalization_scale is not None:
        norm = [None if v is None else v / normalization_scale for v in rl]
    rec = ResidualRecord("observation_difference", origin, definition, SIGN_DEFAULT, canonical(op.unit), op.version, list(positions), [float(x) for x in tp], rl,
                         [bool(x) for x in ok], norm, normalization_basis, normalization_scale, op.max_gap_s, uncertainty, op,
                         "ready" if ok.all() else "partial", "" if ok.all() else f"결측 {int((~ok).sum())}칸 (허용 보간 간격 초과)",
                         origin != "real_measurement")
    rec.validate()
    return rec
