"""공통 구조 표현(컵·관·보): 매개변수로 정의한 형상·지지·하중·영역. 생성 이미지가 아니라 명세가 구조의 정본이다.

- 구조 명세의 해시가 version이다. 치수·지지·하중이 바뀌면 version이 바뀐다.
- 본딩 전용이 아니다: 종류(kind)마다 매개변수와 검증을 갖고, 장면 렌더러(`render.py`)가 같은 방식으로 그린다.
- 치수는 `dimension_status`로 출처를 밝힌다(illustrative·user_input·measured·from_data). 기본은 설명용 값이다.
- 계산 결과(예: 보의 처짐)는 이 명세에 들어 있지 않다. 지원 계산기가 있을 때 `calc.py`가 따로 만들고 결과 기록이 출처를 적는다.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass, field
from typing import Any

ID_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$")
DIMENSION_STATUS = ("illustrative", "partial_user_input", "user_input", "measured", "from_data")
SOURCE_KINDS = ("user_stated", "suggestion_accepted")          # 항목별 출처. 여기 없는 항목은 설명용 기본값이다
KINDS = ("cup", "pipe", "beam")
UNIT = "mm"                          # 길이 단위. 하중 N, 탄성계수 MPa(N/mm²)
SUPPORT_KINDS = ("pin", "roller", "fixed")


class StructureError(ValueError):
    pass


def _pos(name: str, v: Any) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not v > 0:
        raise StructureError(f"{name}={v!r}: 0보다 큰 유한한 수여야 합니다")
    return float(v)


def _name(v: Any) -> str:
    if not isinstance(v, str) or not v.strip() or len(v) > 80 or any(ord(c) < 32 for c in v):
        raise StructureError("이름은 1~80자의 문자열이어야 합니다(제어 문자 없음)")
    return v


def _canon(d: dict[str, Any]) -> str:
    return json.dumps(d, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


@dataclass(frozen=True)
class Region:
    """구조 안의 영역: 어떤 부품 ID를 묶는지. 현상(열 전달·유동·굽힘)이 이 영역을 가리킨다."""
    id: str
    name: str
    kind: str            # solid | fluid | ambient

    def __post_init__(self) -> None:
        if not ID_RE.match(self.id):
            raise StructureError(f"영역 ID '{self.id}'가 잘못됐습니다")
        if self.kind not in ("solid", "fluid", "ambient"):
            raise StructureError(f"영역 {self.id}: kind는 solid·fluid·ambient 중 하나여야 합니다")


class _Base:
    kind = ""
    name = ""
    dimension_status = "illustrative"

    def _check_status(self) -> None:
        _name(self.name)
        if self.dimension_status not in DIMENSION_STATUS:
            raise StructureError(f"dimension_status는 {DIMENSION_STATUS} 중 하나여야 합니다")
        src = getattr(self, "input_sources", {}) or {}
        if not isinstance(src, dict) or any(not isinstance(k, str) or v not in SOURCE_KINDS for k, v in src.items()):
            raise StructureError(f"input_sources는 항목 이름 → {SOURCE_KINDS} 중 하나여야 합니다")

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)           # type: ignore[call-overload]
        d["kind"] = self.kind
        d["unit"] = UNIT
        if not d.get("input_sources"):
            d.pop("input_sources", None)                     # 항목별 출처가 없으면 예전 저장 모양 그대로다
        return d

    @property
    def version(self) -> str:
        """형상·조건의 해시. 항목별 출처(input_sources)는 형상이 아니라 기록이라 version에 넣지 않는다(같은 형상이 출처만 달라 새 version이 되지 않게)."""
        d = {k: v for k, v in self.to_dict().items() if k != "input_sources"}
        return hashlib.sha256(_canon(d).encode("utf-8")).hexdigest()

    def regions(self) -> tuple[Region, ...]:
        raise NotImplementedError


@dataclass(frozen=True)
class CupSpec(_Base):
    """컵: 바깥지름·높이·벽·바닥, 물 높이 비율. 영역은 컵(벽·바닥)·물·주변 공기로 나눈다."""
    height: float = 90.0
    outer_d: float = 80.0
    wall: float = 3.0
    base: float = 5.0
    fill: float = 0.8                      # 물 높이 / 안쪽 높이
    name: str = "컵"
    dimension_status: str = "illustrative"
    input_sources: dict = field(default_factory=dict, compare=False)          # 항목 → 출처(user_stated·suggestion_accepted). 없는 항목은 설명용 기본값
    kind = "cup"

    def __post_init__(self) -> None:
        for n in ("height", "outer_d", "wall", "base"):
            _pos(n, getattr(self, n))
        if self.outer_d <= 2 * self.wall:
            raise StructureError("컵 벽 두께가 지름에 비해 너무 큽니다 (안쪽 지름이 0 이하)")
        if self.height <= self.base:
            raise StructureError("컵 높이가 바닥 두께보다 커야 합니다")
        if isinstance(self.fill, bool) or not isinstance(self.fill, (int, float)) or not 0 < self.fill <= 1:
            raise StructureError("물 높이 비율 fill은 0 초과 1 이하여야 합니다")
        self._check_status()

    def regions(self) -> tuple[Region, ...]:
        return (Region("cup.wall", "컵 벽", "solid"), Region("cup.base", "컵 바닥", "solid"),
                Region("cup.water", "물", "fluid"), Region("ambient.air", "주변 공기", "ambient"))


@dataclass(frozen=True)
class PipeSpec(_Base):
    """관: 길이·안쪽 반지름·벽 두께·수축부(목) 위치·길이·반지름. 유체 영역은 안쪽 윤곽 안에만 있다."""
    length: float = 200.0
    radius: float = 20.0                   # 안쪽 반지름(수축부 밖)
    wall: float = 3.0
    throat_radius: float = 10.0
    throat_center: float = 0.5             # 길이에 대한 위치 비율
    throat_length: float = 40.0            # 수축부 평평한 구간 길이
    taper_length: float = 30.0             # 수축·확대 경사 구간 길이
    name: str = "수축부가 있는 관"
    dimension_status: str = "illustrative"
    input_sources: dict = field(default_factory=dict, compare=False)          # 항목 → 출처(user_stated·suggestion_accepted). 없는 항목은 설명용 기본값
    kind = "pipe"

    def __post_init__(self) -> None:
        for n in ("length", "radius", "wall", "throat_radius", "throat_length", "taper_length"):
            _pos(n, getattr(self, n))
        if self.throat_radius >= self.radius:
            raise StructureError("수축부 반지름은 관 안쪽 반지름보다 작아야 합니다")
        if isinstance(self.throat_center, bool) or not isinstance(self.throat_center, (int, float)) or not 0 < self.throat_center < 1:
            raise StructureError("throat_center는 0과 1 사이여야 합니다")
        a, b = self.throat_span()
        if a < 0 or b > self.length:
            raise StructureError("수축부와 경사 구간이 관 길이 안에 들어가야 합니다")
        self._check_status()

    def throat_span(self) -> tuple[float, float]:
        """경사를 포함한 수축부 전체의 시작·끝 위치(mm)."""
        c = self.length * self.throat_center
        return c - self.throat_length / 2 - self.taper_length, c + self.throat_length / 2 + self.taper_length

    def inner_radius_at(self, x: float) -> float:
        """위치 x(0~length)에서 안쪽 반지름. 유체는 이 값 안에 있어야 한다."""
        if not 0 <= x <= self.length:
            raise StructureError(f"위치 {x}가 관 밖입니다 (0~{self.length})")
        c = self.length * self.throat_center
        half = self.throat_length / 2
        d = abs(x - c)
        if d <= half:
            return self.throat_radius
        if d >= half + self.taper_length:
            return self.radius
        return self.throat_radius + (self.radius - self.throat_radius) * (d - half) / self.taper_length

    def regions(self) -> tuple[Region, ...]:
        return (Region("pipe.wall", "관 벽", "solid"), Region("pipe.fluid", "유체", "fluid"),
                Region("ambient.air", "주변 공기", "ambient"))


@dataclass(frozen=True)
class Support:
    id: str
    at: float            # 보 왼쪽 끝에서 mm
    kind: str            # pin | roller | fixed


@dataclass(frozen=True)
class Load:
    id: str
    at: float            # 보 왼쪽 끝에서 mm
    magnitude: float | None = None     # N, 아래 방향. 없으면 설명용 하중(크기 미정)


@dataclass(frozen=True)
class BeamSpec(_Base):
    """보: 길이·직사각 단면·지지 위치·하중 위치. 지지·하중이 없으면 만들 수 없다."""
    length: float = 400.0
    width: float = 20.0
    depth: float = 30.0
    supports: tuple[Support, ...] = (Support("support.left", 0.0, "pin"), Support("support.right", 400.0, "roller"))
    loads: tuple[Load, ...] = (Load("load.center", 200.0),)
    name: str = "보"
    dimension_status: str = "illustrative"
    input_sources: dict = field(default_factory=dict, compare=False)          # 항목 → 출처(user_stated·suggestion_accepted). 없는 항목은 설명용 기본값
    kind = "beam"

    def __post_init__(self) -> None:
        for n in ("length", "width", "depth"):
            _pos(n, getattr(self, n))
        if not self.supports:
            raise StructureError("보에는 지지가 있어야 합니다")
        if not self.loads:
            raise StructureError("보에는 하중이 있어야 합니다")
        ids = [s.id for s in self.supports] + [l.id for l in self.loads]
        if len(set(ids)) != len(ids) or not all(ID_RE.match(i) for i in ids):
            raise StructureError("지지·하중 ID가 겹치거나 형식이 잘못됐습니다")
        for s in self.supports:
            if s.kind not in SUPPORT_KINDS:
                raise StructureError(f"지지 {s.id}: kind는 {SUPPORT_KINDS} 중 하나여야 합니다")
            if not isinstance(s.at, (int, float)) or isinstance(s.at, bool) or not math.isfinite(s.at) or not 0 <= s.at <= self.length:
                raise StructureError(f"지지 {s.id}의 위치 {s.at}가 보 밖이거나 유한한 수가 아닙니다 (0~{self.length})")
        for l in self.loads:
            if not isinstance(l.at, (int, float)) or isinstance(l.at, bool) or not math.isfinite(l.at) or not 0 <= l.at <= self.length:
                raise StructureError(f"하중 {l.id}의 위치 {l.at}가 보 밖이거나 유한한 수가 아닙니다 (0~{self.length})")
            if l.magnitude is not None:
                _pos(f"하중 {l.id} 크기", l.magnitude)
        if len({s.at for s in self.supports}) != len(self.supports):
            raise StructureError("두 지지가 같은 위치에 있습니다")
        fixed = [s for s in self.supports if s.kind == "fixed"]
        if not fixed and len(self.supports) < 2:
            raise StructureError("고정단이 없으면 지지가 두 곳 이상이어야 합니다 (움직이는 상태)")
        self._check_status()

    def regions(self) -> tuple[Region, ...]:
        return (Region("beam.body", "보 몸체", "solid"), Region("ambient.air", "주변 공기", "ambient"))

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        d["supports"] = [asdict(s) for s in self.supports]
        d["loads"] = [asdict(l) for l in self.loads]
        return d


def from_dict(d: dict[str, Any]) -> "CupSpec | PipeSpec | BeamSpec":
    try:
        k = d["kind"]
        body = {a: b for a, b in d.items() if a not in ("kind", "unit")}
        if d.get("unit", UNIT) != UNIT:
            raise StructureError(f"길이 단위 {d.get('unit')!r}: {UNIT}만 읽을 수 있습니다")
        if k == "cup":
            return CupSpec(**body)
        if k == "pipe":
            return PipeSpec(**body)
        if k == "beam":
            body["supports"] = tuple(Support(**s) for s in body["supports"])
            body["loads"] = tuple(Load(**l) for l in body["loads"])
            return BeamSpec(**body)
    except (KeyError, TypeError) as e:
        raise StructureError(f"구조 명세를 읽을 수 없습니다: {type(e).__name__}: {e}") from None
    raise StructureError(f"모르는 구조 종류 {d.get('kind')!r} (있는 것: {KINDS})")
