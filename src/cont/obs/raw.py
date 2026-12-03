"""CSV 원자료 읽기: 값을 바꾸지 않고 해시·채널·센서·원단위·시각·품질·교정을 그대로 보존한다.

규칙: 빈칸·읽을 수 없는 칸은 NaN으로 두고 이유를 남긴다(0으로 채우지 않는다). 단위·시각이 없으면 추측하지 않고 멈춘다.
같은 파일 이름이라도 바이트가 다르면 source_id가 다르다.
"""
from __future__ import annotations

import csv
import hashlib
import io
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from cont.signal.units import UnitError, convert, split_header

MAX_ROWS = 1_000_000
ORIGIN_LABELS = {"test_synthetic": "테스트용 합성 관측", "field": "현장 관측", "unspecified": "출처 미정"}
CLOCKS = ("relative", "absolute")


class RawError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Channel:
    name: str
    unit: str | None                      # 원단위. 없으면 None (비교 단계에서 거절)
    sensor_id: str | None = None
    values: np.ndarray = field(default_factory=lambda: np.zeros(0))   # 읽은 그대로. 결측은 NaN
    missing_reason: tuple[str, ...] = ()  # 행마다 "" | "missing" | "nonnumeric"
    quality: tuple[str, ...] | None = None
    calibration: dict | None = None       # {"scale":.., "offset":.., "id":..} 기록만. 적용은 비교 설정이 명시할 때 한 번
    saturation: tuple[float, float] | None = None
    cad_revision: str | None = None
    position: tuple | None = None


@dataclass(frozen=True)
class RawObservation:
    source_name: str
    sha256: str
    origin: str
    time_raw: np.ndarray
    time_unit: str
    time_s: np.ndarray
    clock: str
    clock_ref: str | None
    channels: dict
    issues: dict

    @property
    def source_id(self) -> str:
        return f"{self.source_name}@{self.sha256[:12]}"

    @property
    def origin_label(self) -> str:
        return ORIGIN_LABELS.get(self.origin, ORIGIN_LABELS["unspecified"])

    @property
    def rows(self) -> int:
        return int(self.time_raw.size)


def _split_rows(text: str) -> list[list[str]]:
    first = text.splitlines()[0] if text.strip() else ""
    delim = max((",", ";", "\t"), key=first.count)
    return [r for r in csv.reader(io.StringIO(text), delimiter=delim) if any(c.strip() for c in r)]


def load_raw(data, *, source_name: str | None = None, time_col: str | None = None, time_unit: str | None = None,
             clock: str = "relative", clock_ref: str | None = None, origin: str = "unspecified",
             sensors: dict | None = None, channel_units: dict | None = None, quality_suffix: str = "_quality",
             calibration: dict | None = None, saturation: dict | None = None, cad_revision: dict | None = None,
             positions: dict | None = None) -> RawObservation:
    """bytes·str·Path로 받은 CSV를 읽는다. 열 이름 규칙: 시각 열 하나, 나머지는 채널, '<채널>_quality'는 그 채널의 품질."""
    if isinstance(data, Path):
        source_name = source_name or data.name
        raw = data.read_bytes()
    elif isinstance(data, str):
        raw = data.encode("utf-8")
    else:
        raw = bytes(data)
    if clock not in CLOCKS:
        raise RawError("clock_unknown", f"시계 종류는 {CLOCKS} 중 하나여야 합니다")
    if clock == "absolute" and not clock_ref:
        raise RawError("clock_ref_missing", "절대 시각은 기준(시간대·기준 시계 이름)을 적어야 합니다")
    sha = hashlib.sha256(raw).hexdigest()
    rows = _split_rows(raw.decode("utf-8-sig"))
    if len(rows) < 2:
        raise RawError("no_rows", "열 이름 줄과 데이터가 한 줄 이상 필요합니다")
    if len(rows) - 1 > MAX_ROWS:
        raise RawError("too_many_rows", f"{MAX_ROWS}줄을 넘습니다")
    heads = [split_header(c) for c in rows[0]]
    names = [h[0] for h in heads]
    if len(set(names)) != len(names):
        raise RawError("duplicate_column", "열 이름이 겹칩니다")
    tname = time_col or names[0]
    if tname not in names:
        raise RawError("time_column_missing", f"시각 열 '{tname}'이 없습니다")
    ti = names.index(tname)
    tunit = time_unit or heads[ti][1]
    if not tunit:
        raise RawError("unit_missing", "시각 열의 단위가 없습니다. 단위를 추측하지 않습니다")
    body = rows[1:]
    if any(len(r) != len(names) for r in body):
        raise RawError("ragged_row", "열 개수가 다른 줄이 있습니다")
    try:
        t_raw = np.array([float(r[ti]) for r in body], dtype=float)
    except ValueError as e:
        raise RawError("time_unparseable", "시각 칸에 읽을 수 없는 값이 있습니다") from e
    if not np.all(np.isfinite(t_raw)):
        raise RawError("time_unparseable", "시각에 NaN 또는 무한대가 있습니다")
    try:
        t_s = np.asarray(convert(t_raw, tunit, "s"), dtype=float)
    except UnitError as e:
        raise RawError("unit_mismatch", str(e)) from e
    qcols = {n[:-len(quality_suffix)] for n in names if n.endswith(quality_suffix) and n[:-len(quality_suffix)] in names}
    sensors, channel_units = sensors or {}, channel_units or {}
    channels = {}
    for i, n in enumerate(names):
        if i == ti or (n.endswith(quality_suffix) and n[:-len(quality_suffix)] in qcols):
            continue
        vals, why = [], []
        for r in body:
            cell = r[i].strip()
            if not cell:
                vals.append(math.nan); why.append("missing"); continue
            try:
                v = float(cell)
            except ValueError:
                vals.append(math.nan); why.append("nonnumeric"); continue
            if not math.isfinite(v):
                vals.append(math.nan); why.append("nonnumeric"); continue
            vals.append(v); why.append("")
        q = None
        if n in qcols:
            qi = names.index(n + quality_suffix)
            q = tuple(r[qi].strip().lower() for r in body)
        channels[n] = Channel(n, channel_units.get(n) or heads[i][1], sensors.get(n), np.array(vals, dtype=float), tuple(why), q,
                              (calibration or {}).get(n), (saturation or {}).get(n), (cad_revision or {}).get(n),
                              (positions or {}).get(n))
    d = np.diff(t_s)
    issues = {"reversed": int(np.sum(d < 0)), "duplicates": int(np.sum(d == 0)),
              "max_gap_s": float(d.max()) if d.size and d.max() > 0 else None}
    return RawObservation(source_name or "unnamed.csv", sha, origin, t_raw, tunit, t_s, clock, clock_ref, channels, issues)
