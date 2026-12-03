"""관측-예측 차이: 차이 = 관측 − (센서와 같은 위치·시간으로 변환한 예측). 새 물리 값을 만들지 않는다.

예측은 이미 계산된 결과의 참조로만 받는다. 이 모듈은 단위·시계·센서·CAD 개정이 맞는지 확인하고, 맞지 않으면 차이를 내지 않는다.
관측은 보간하지 않는다(예측만 명시한 설정으로 관측 시각에 맞춘다). 유효 표본이 0이면 '비교 불가'이며 평균 오차를 0으로 내지 않는다.
불확도는 계산하지 않고 '미산정'으로 둔다(0이 아니다).
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field

import numpy as np

from cont.obs.raw import CLOCKS, RawObservation
from cont.signal.units import UnitError, canonical, convert, dimension

CONTRACT_VERSION = "obs_compare/1"
SIGN = "obs - pred"
DIFF_UNIT = {"K": "dK", "degC": "ddegC", "degF": "ddegF"}      # 절대 온도의 차이는 온도 차 단위로 낸다
BAD_QUALITY = frozenset({"bad", "invalid", "fault"})
STATUS_COMPARED, STATUS_NOT_COMPARABLE = "compared", "not_comparable"
STATUS_OBS_ONLY, STATUS_PRED_ONLY, STATUS_ERROR = "observation_only", "prediction_only", "error"
UNCERTAINTY_NOT_ESTIMATED = {"state": "not_estimated", "value": None}


class ObsError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class OverwriteRefused(ObsError):
    pass


@dataclass(frozen=True)
class Prediction:
    """이미 계산된 결과의 참조와, 센서 조건으로 변환한 값. result_ref에 run_id·result_id·sha256을 적는다."""
    result_ref: dict
    sensor_id: str | None
    t: np.ndarray
    values: np.ndarray
    unit: str | None
    t_unit: str | None
    clock: str = "relative"
    clock_ref: str | None = None
    delay_applied_s: float = 0.0          # 변환 때 이미 반영한 센서 지연
    transform_version: str | None = None
    cad_revision: str | None = None

    @property
    def t_s(self) -> np.ndarray:
        return np.asarray(convert(np.asarray(self.t, dtype=float), self.t_unit, "s"), dtype=float)


@dataclass(frozen=True)
class CompareConfig:
    channel: str
    sensor_delay_s: float = 0.0           # 센서의 전체 지연. 예측이 이미 반영한 만큼은 뺀 나머지만 적용한다
    time_shift_s: float = 0.0             # 사람이 명시한 시계 어긋남 보정(같은 종류의 시계 사이에서만)
    on_reverse: str = "reject"            # reject | sort
    on_duplicate: str = "reject"          # reject | exclude_later
    max_gap_s: float | None = None        # 관측 사이 큰 공백 표시 기준(관측은 보간하지 않는다)
    pred_interp: str = "linear"           # linear | none(예측 시각과 정확히 같을 때만)
    pred_max_gap_s: float | None = None   # 이보다 벌어진 예측 구간은 보간하지 않고 제외
    time_tol_s: float = 1e-9
    apply_calibration: bool = False       # 켜면 채널 교정(scale·offset)을 한 번 적용하고 기록한다


@dataclass(frozen=True)
class Comparison:
    status: str
    code: str | None
    message: str
    n_total: int = 0
    n_valid: int = 0
    t_s: np.ndarray | None = None         # 비교에 쓴 관측 시각(초, 보정 후)
    obs: np.ndarray | None = None
    pred: np.ndarray | None = None
    diff: np.ndarray | None = None        # 유효하지 않은 행은 NaN
    mask: np.ndarray | None = None
    reasons: tuple = ()
    exclusion_counts: dict = field(default_factory=dict)
    unit: str | None = None
    diff_unit: str | None = None
    sign: str = SIGN
    summary: dict | None = None           # n_valid > 0일 때만
    uncertainty: dict = field(default_factory=lambda: dict(UNCERTAINTY_NOT_ESTIMATED))
    provenance: dict = field(default_factory=dict)
    flags: tuple = ()

    @property
    def provenance_hash(self) -> str:
        return hashlib.sha256(json.dumps(self.provenance, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def to_record(self) -> dict:
        def arr(a):
            return None if a is None else [None if not math.isfinite(x) else float(x) for x in a]
        return {"status": self.status, "code": self.code, "message": self.message, "n_total": self.n_total,
                "n_valid": self.n_valid, "t_s": arr(self.t_s), "obs": arr(self.obs), "pred": arr(self.pred),
                "diff": arr(self.diff), "mask": None if self.mask is None else [bool(x) for x in self.mask],
                "reasons": list(self.reasons), "exclusion_counts": dict(self.exclusion_counts), "unit": self.unit,
                "diff_unit": self.diff_unit, "sign": self.sign, "summary": self.summary, "uncertainty": self.uncertainty,
                "provenance": self.provenance, "provenance_hash": self.provenance_hash, "flags": list(self.flags)}


def _err(code: str, msg: str, prov: dict) -> Comparison:
    return Comparison(STATUS_ERROR, code, msg, provenance=prov)


def _prov(obs, pred, cfg) -> dict:
    p = {"contract": CONTRACT_VERSION, "config": asdict(cfg) if cfg else None}
    if obs is not None:
        ch = obs.channels.get(cfg.channel) if cfg else None
        p["observation"] = {"source_id": obs.source_id, "source_name": obs.source_name, "sha256": obs.sha256,
                            "origin": obs.origin, "origin_label": obs.origin_label, "clock": obs.clock,
                            "clock_ref": obs.clock_ref, "time_unit": obs.time_unit,
                            "channel": cfg.channel if cfg else None, "unit": ch.unit if ch else None,
                            "sensor_id": ch.sensor_id if ch else None,
                            "calibration": ch.calibration if ch else None}
    if pred is not None:
        p["prediction"] = {"result_ref": pred.result_ref, "sensor_id": pred.sensor_id, "unit": pred.unit,
                           "clock": pred.clock, "clock_ref": pred.clock_ref, "delay_applied_s": pred.delay_applied_s,
                           "transform_version": pred.transform_version, "cad_revision": pred.cad_revision}
    return p


def compare(obs: RawObservation | None, pred: Prediction | None, cfg: CompareConfig) -> Comparison:
    prov = _prov(obs, pred, cfg)
    if obs is None and pred is None:
        return _err("no_input", "관측도 예측도 없습니다", prov)
    if pred is None:
        return Comparison(STATUS_OBS_ONLY, "no_prediction", "예측 결과가 없어 관측만 열람합니다. 비교가 아닙니다", provenance=prov)
    if obs is None:
        return Comparison(STATUS_PRED_ONLY, "no_observation", "유효한 관측이 없어 예측만 열람합니다. 비교가 아닙니다", provenance=prov)
    ch = obs.channels.get(cfg.channel)
    if ch is None:
        return _err("channel_missing", f"채널 '{cfg.channel}'이 원자료에 없습니다", prov)
    if cfg.on_reverse not in ("reject", "sort") or cfg.on_duplicate not in ("reject", "exclude_later") or cfg.pred_interp not in ("linear", "none"):
        return _err("config_invalid", "설정 값이 허용 범위 밖입니다", prov)
    if ch.sensor_id is None or pred.sensor_id is None:
        return _err("sensor_unspecified", "관측 또는 예측의 센서가 적혀 있지 않습니다. 센서를 추측하지 않습니다", prov)
    if ch.sensor_id != pred.sensor_id:
        return _err("sensor_mismatch", f"센서가 다릅니다: {ch.sensor_id} ≠ {pred.sensor_id}", prov)
    if ch.cad_revision is not None and pred.cad_revision is not None and ch.cad_revision != pred.cad_revision:
        return _err("cad_revision_mismatch", f"CAD 개정이 다릅니다: {ch.cad_revision} ≠ {pred.cad_revision}", prov)
    if not ch.unit or not pred.unit or not pred.t_unit:
        return _err("unit_missing", "관측·예측의 값 단위 또는 예측 시각 단위가 없습니다. 단위를 추측하지 않습니다", prov)
    if obs.clock not in CLOCKS or pred.clock not in CLOCKS or obs.clock != pred.clock or obs.clock_ref != pred.clock_ref:
        return _err("clock_mismatch", "관측과 예측의 시계 종류·기준이 다릅니다. 서로 다른 시간을 직접 빼지 않습니다", prov)
    try:
        pv = np.asarray(convert(np.asarray(pred.values, dtype=float), pred.unit, ch.unit), dtype=float)
        pt = pred.t_s
    except UnitError as e:
        return _err("unit_mismatch", str(e), prov)
    if pv.shape != pt.shape or pt.size < 1 or np.any(np.diff(pt) <= 0):
        return _err("prediction_invalid", "예측 시각은 한 개 이상이고 값과 개수가 같으며 증가해야 합니다", prov)

    t = obs.time_s + cfg.time_shift_s
    x = ch.values.copy()
    reasons = [r for r in ch.missing_reason]
    n = t.size
    flags = []
    order = np.arange(n)
    if np.any(np.diff(t) < 0):
        if cfg.on_reverse != "sort":
            return _err("reversed_time", "관측 시각이 거꾸로 가는 곳이 있습니다(정렬하려면 on_reverse='sort')", prov)
        order = np.argsort(t, kind="stable")
        flags.append("sorted_by_time")
    t, x = t[order], x[order]
    reasons = [reasons[i] for i in order]
    q = None if ch.quality is None else [ch.quality[i] for i in order]
    dup = np.zeros(n, dtype=bool)
    dup[1:] = np.diff(t) == 0
    if dup.any() and cfg.on_duplicate != "exclude_later":
        return _err("duplicate_time", f"같은 시각이 {int(dup.sum())}번 반복됩니다(제외하려면 on_duplicate='exclude_later')", prov)
    if cfg.apply_calibration and ch.calibration:
        x = x * float(ch.calibration.get("scale", 1.0)) + float(ch.calibration.get("offset", 0.0))
        flags.append("calibration_applied")
    elif ch.calibration:
        flags.append("calibration_not_applied")
    gaps = np.diff(t)
    if cfg.max_gap_s is not None and np.any(gaps > cfg.max_gap_s):
        flags.append(f"observation_gap>{cfg.max_gap_s}s:{int(np.sum(gaps > cfg.max_gap_s))}")   # 보간하지 않는다

    residual = cfg.sensor_delay_s - pred.delay_applied_s       # 예측이 이미 반영한 지연은 다시 적용하지 않는다
    te = t - residual
    pe = np.full(n, math.nan)
    for i in range(n):
        if reasons[i] or te[i] < pt[0] - cfg.time_tol_s or te[i] > pt[-1] + cfg.time_tol_s:
            continue
        j = int(np.searchsorted(pt, te[i]))
        if j < pt.size and abs(pt[j] - te[i]) <= cfg.time_tol_s:
            pe[i] = pv[j]; continue
        if j > 0 and abs(pt[j - 1] - te[i]) <= cfg.time_tol_s:
            pe[i] = pv[j - 1]; continue
        if cfg.pred_interp == "none":
            continue
        if cfg.pred_max_gap_s is not None and pt[j] - pt[j - 1] > cfg.pred_max_gap_s:
            continue
        w = (te[i] - pt[j - 1]) / (pt[j] - pt[j - 1])
        pe[i] = pv[j - 1] * (1 - w) + pv[j] * w
    out_reason = []
    for i in range(n):
        r = reasons[i]
        if not r and ch.saturation is not None and (x[i] <= ch.saturation[0] or x[i] >= ch.saturation[1]):
            r = "saturated"
        if not r and q is not None and q[i] in BAD_QUALITY:
            r = "quality_bad"
        if not r and dup[i]:
            r = "duplicate_time"
        if not r and not math.isfinite(pe[i]):
            r = "outside_prediction_range" if (te[i] < pt[0] - cfg.time_tol_s or te[i] > pt[-1] + cfg.time_tol_s) else "no_prediction_at_time"
        out_reason.append(r)
    mask = np.array([r == "" for r in out_reason], dtype=bool)
    diff = np.where(mask, x - pe, math.nan)
    counts: dict = {}
    for r in out_reason:
        if r:
            counts[r] = counts.get(r, 0) + 1
    prov["alignment"] = {"time_shift_s": cfg.time_shift_s, "sensor_delay_s": cfg.sensor_delay_s,
                         "delay_applied_by_prediction_s": pred.delay_applied_s, "delay_applied_here_s": residual,
                         "observation_interpolated": False, "prediction_interp": cfg.pred_interp,
                         "raw_time_s": [float(v) for v in obs.time_s], "order": [int(i) for i in order]}
    base = dict(n_total=n, n_valid=int(mask.sum()), t_s=t, obs=x, pred=pe, diff=diff, mask=mask, reasons=tuple(out_reason),
                exclusion_counts=counts, unit=ch.unit, diff_unit=DIFF_UNIT.get(canonical(ch.unit), ch.unit) if dimension(ch.unit) == "temperature" else ch.unit,
                provenance=prov, flags=tuple(flags))
    if not mask.any():
        return Comparison(STATUS_NOT_COMPARABLE, "no_valid_samples", "유효한 표본이 0개라 비교할 수 없습니다. 평균 오차를 내지 않습니다", **base)
    d = diff[mask]
    base["summary"] = {"mean": float(d.mean()), "rms": float(np.sqrt(np.mean(d ** 2))), "max_abs": float(np.abs(d).max()),
                       "n_valid": int(mask.sum())}
    return Comparison(STATUS_COMPARED, None, "비교했습니다. 불확도는 산정하지 않았습니다", **base)


class ComparisonLedger:
    """저장한 비교 기록. 같은 비교 ID에 원자료 해시·설정·예측 참조가 바뀐 결과를 덮어쓰지 않는다."""

    def __init__(self, records: dict | None = None):
        self._r: dict = dict(records or {})

    def record(self, comparison_id: str, c: Comparison) -> str:
        if c.status not in (STATUS_COMPARED, STATUS_NOT_COMPARABLE):
            raise ObsError("not_recordable", f"상태 '{c.status}'는 비교 기록으로 저장하지 않습니다")
        old = self._r.get(comparison_id)
        if old is not None:
            if old["provenance_hash"] == c.provenance_hash:
                return "unchanged"
            raise OverwriteRefused("source_or_config_changed", "원자료·설정·예측 참조가 바뀐 결과로 과거 비교를 덮어쓰지 않습니다. 새 비교 ID로 저장하세요")
        self._r[comparison_id] = c.to_record()
        return "recorded"

    def get(self, comparison_id: str) -> dict:
        return self._r[comparison_id]

    def to_dict(self) -> dict:
        return json.loads(json.dumps(self._r))


def reopen_state(record: dict, current_raw_sha256: str | None) -> dict:
    """저장한 비교를 다시 열 때의 상태. 읽기만 하며 다시 계산하지 않는다. 원자료가 바뀌었으면 알리고 기록은 그대로 둔다."""
    saved = record["provenance"].get("observation", {}).get("sha256")
    if current_raw_sha256 is None:
        return {"state": "source_missing", "record": record}
    if saved != current_raw_sha256:
        return {"state": "source_changed", "record": record}
    return {"state": "ok", "record": record}
