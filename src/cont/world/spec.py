"""WorldSpec 최소 계약: 대상·영역·현상·구조 참조·조건·시간 종류·결과 버전을 한 장으로 연결한다 (첫 사례: 컵·관·보).

- 구조 정본은 `cont.structure`(또는 `cont.objspec.ObjectSpec`)이다. WorldSpec은 구조를 복사하지 않고 `version`으로 참조한다.
- 결과 참조는 자료 장부의 산출물 ID(U4 저장)와 version(sha)을 가리킨다. 이 모듈은 파일을 직접 저장하지 않는다.
- 생성 이미지가 대상 ID를 '주장'하는 것과 실제 형상과 '맞는지 확인'한 것은 다르다: `binding`으로 구분한다.
- 전 분야 계약이 아니다. 필요한 항목만 두고, 필요가 생기면 version을 올려 늘린다. 순환을 피하려고 WorldSpec이 결과를, 결과가 WorldSpec을 서로 품지 않는다:
  결과 참조는 world.id만 가진다(일방향).
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

SCHEMA = "worldspec@1"
ID_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$")
PHENOMENA = ("heat_transfer", "fluid_flow", "bending")
TIME_KINDS = ("none", "process_stage", "explanatory_playback", "physical")
STRUCTURE_KINDS = ("structure", "objectspec")
RESULT_KINDS = ("generated_image", "structure_render", "computed", "observation")
BINDINGS = ("declared", "id_checked", "shape_checked", "shape_mismatch")      # declared = 대상 ID를 주장만 함
CONDITION_STATUS = ("illustrative", "user_input", "measured", "from_data")


class WorldSpecError(ValueError):
    pass


def _id(kind: str, v: Any) -> str:
    if not isinstance(v, str) or not ID_RE.match(v):
        raise WorldSpecError(f"{kind} ID {v!r}: 영문 소문자로 시작하고 소문자·숫자·밑줄, 점으로 나눈 이름이어야 합니다")
    return v


@dataclass(frozen=True)
class StructureRef:
    kind: str            # structure(cont.structure) | objectspec(cont.objspec)
    spec_kind: str       # cup | pipe | beam | 본딩 층 구조 이름 등
    version: str         # 구조 명세 해시

    def __post_init__(self) -> None:
        if self.kind not in STRUCTURE_KINDS:
            raise WorldSpecError(f"구조 참조 kind는 {STRUCTURE_KINDS} 중 하나여야 합니다")
        if not re.fullmatch(r"[0-9a-f]{64}", self.version):
            raise WorldSpecError("구조 참조 version은 64자리 해시여야 합니다")


@dataclass(frozen=True)
class Target:
    id: str
    name: str
    structure: StructureRef
    regions: tuple[str, ...]            # 구조의 영역 ID (예: pipe.fluid)

    def __post_init__(self) -> None:
        _id("대상", self.id)
        if not self.regions:
            raise WorldSpecError(f"대상 {self.id}: 영역이 하나도 없습니다")
        for r in self.regions:
            _id("영역", r)
        if len(set(self.regions)) != len(self.regions):
            raise WorldSpecError(f"대상 {self.id}: 영역 ID가 겹칩니다")


@dataclass(frozen=True)
class Condition:
    id: str
    value: Any
    unit: str = ""
    status: str = "illustrative"

    def __post_init__(self) -> None:
        _id("조건", self.id)
        if self.status not in CONDITION_STATUS:
            raise WorldSpecError(f"조건 {self.id}: status는 {CONDITION_STATUS} 중 하나여야 합니다")


@dataclass(frozen=True)
class Phenomenon:
    id: str
    kind: str
    target: str
    regions: tuple[str, ...]
    conditions: tuple[str, ...] = ()
    time_kind: str = "none"
    time_axis: tuple[tuple[str, Any], ...] = ()      # 물리 시간축 선언(예: (("unit","s"),("start",0),("end",60))). 계산 전에 정할 수 있다
    initial: tuple[str, ...] = ()                    # 초기 조건 ID
    boundary: tuple[str, ...] = ()                   # 경계 조건 ID

    def __post_init__(self) -> None:
        _id("현상", self.id)
        if self.kind not in PHENOMENA:
            raise WorldSpecError(f"현상 {self.id}: kind는 {PHENOMENA} 중 하나여야 합니다")
        if self.time_kind not in TIME_KINDS:
            raise WorldSpecError(f"현상 {self.id}: time_kind는 {TIME_KINDS} 중 하나여야 합니다")
        if not self.regions:
            raise WorldSpecError(f"현상 {self.id}: 영역이 없습니다")
        ax = dict(self.time_axis)
        if self.time_kind == "physical":
            if ax.get("unit") not in ("s", "ms", "min", "h") or not all(isinstance(ax.get(k), (int, float)) and not isinstance(ax.get(k), bool) and ax[k] == ax[k] and abs(ax[k]) != float("inf") for k in ("start", "end")) or not ax["end"] > ax["start"]:
                raise WorldSpecError(f"현상 {self.id}: 물리 시간은 단위(s·ms·min·h)와 start<end가 있는 시간축을 계산 전에 선언해야 합니다")
        elif ax:
            raise WorldSpecError(f"현상 {self.id}: 시간축은 time_kind가 physical일 때만 둡니다(정적·설명용 재생에는 강제하지 않습니다)")
        if (self.initial or self.boundary) and self.time_kind == "none" and self.kind == "bending":
            pass


@dataclass(frozen=True)
class ResultRef:
    """결과 한 건: 장부의 산출물 ID와 version(sha). 결과는 world.id만 알고 WorldSpec을 품지 않는다."""
    id: str                  # 자료 장부 산출물 ID
    version: str             # 결과 파일·기록의 sha256
    kind: str                # generated_image | structure_render | computed
    target: str
    phenomenon: str = ""
    binding: str = "declared"
    generator: str = ""      # 예: sdxl, structure.render@1, analytic:...
    world_version: str = ""  # 이 결과를 만들 때의 WorldSpec version (일방향 기록)

    def __post_init__(self) -> None:
        if self.kind not in RESULT_KINDS:
            raise WorldSpecError(f"결과 {self.id}: kind는 {RESULT_KINDS} 중 하나여야 합니다")
        if self.binding not in BINDINGS:
            raise WorldSpecError(f"결과 {self.id}: binding은 {BINDINGS} 중 하나여야 합니다")
        if self.kind == "generated_image" and self.binding in ("id_checked", "shape_checked"):
            if self.binding == "shape_checked":
                raise WorldSpecError(f"결과 {self.id}: 생성 이미지는 형상 일치를 검사하는 도구가 아직 없어 shape_checked로 올릴 수 없습니다")
        if self.kind in ("structure_render", "computed") and self.binding == "declared":
            raise WorldSpecError(f"결과 {self.id}: 명세에서 그린 결과는 declared가 아니라 id_checked 이상이어야 합니다")
        if not re.fullmatch(r"[0-9a-f]{64}", self.version):
            raise WorldSpecError(f"결과 {self.id}: version은 sha256(64자리)이어야 합니다")


@dataclass(frozen=True)
class WorldSpec:
    id: str
    name: str
    targets: tuple[Target, ...]
    phenomena: tuple[Phenomenon, ...] = ()
    conditions: tuple[Condition, ...] = ()
    results: tuple[ResultRef, ...] = ()
    parent_version: str = ""

    def __post_init__(self) -> None:
        _id("세계", self.id)
        if not self.targets:
            raise WorldSpecError("대상이 하나도 없습니다")
        tids = [t.id for t in self.targets]
        if len(set(tids)) != len(tids):
            raise WorldSpecError("대상 ID가 겹칩니다")
        cids = {c.id for c in self.conditions}
        if len(cids) != len(self.conditions):
            raise WorldSpecError("조건 ID가 겹칩니다")
        tmap = {t.id: t for t in self.targets}
        pids: set[str] = set()
        for p in self.phenomena:
            if p.id in pids:
                raise WorldSpecError(f"현상 ID {p.id}가 겹칩니다")
            pids.add(p.id)
            if p.target not in tmap:
                raise WorldSpecError(f"현상 {p.id}: 없는 대상 '{p.target}'")
            missing = [r for r in p.regions if r not in tmap[p.target].regions]
            if missing:
                raise WorldSpecError(f"현상 {p.id}: 대상 {p.target}에 없는 영역 {missing}")
            bad = [c for c in p.conditions if c not in cids]
            if bad:
                raise WorldSpecError(f"현상 {p.id}: 없는 조건 {bad}")
            bad = [c for c in p.initial + p.boundary if c not in cids]
            if bad:
                raise WorldSpecError(f"현상 {p.id}: 없는 초기·경계 조건 {bad}")
        rids: set[str] = set()
        for r in self.results:
            if r.id in rids:
                raise WorldSpecError(f"결과 ID {r.id}가 겹칩니다")
            rids.add(r.id)
            if r.target not in tmap:
                raise WorldSpecError(f"결과 {r.id}: 없는 대상 '{r.target}'")
            if r.phenomenon and r.phenomenon not in pids:
                raise WorldSpecError(f"결과 {r.id}: 없는 현상 '{r.phenomenon}'")
            if r.kind == "computed":
                ph = next((p for p in self.phenomena if p.id == r.phenomenon), None)
                if ph is None:
                    raise WorldSpecError(f"결과 {r.id}: 계산 결과는 현상을 가리켜야 합니다")
                if ph.time_kind == "explanatory_playback":
                    raise WorldSpecError(f"결과 {r.id}: 설명용 재생 시간 현상에 계산 결과를 붙일 수 없습니다(시간 종류가 다릅니다)")

    def to_dict(self, with_results: bool = True, with_parent: bool = True) -> dict[str, Any]:
        d: dict[str, Any] = {
            "schema": SCHEMA, "id": self.id, "name": self.name,
            "targets": [{"id": t.id, "name": t.name, "regions": list(t.regions),
                         "structure": {"kind": t.structure.kind, "spec_kind": t.structure.spec_kind, "version": t.structure.version}} for t in self.targets],
            "conditions": [{"id": c.id, "value": c.value, "unit": c.unit, "status": c.status} for c in self.conditions],
            "phenomena": [{"id": p.id, "kind": p.kind, "target": p.target, "regions": list(p.regions),
                           "conditions": list(p.conditions), "time_kind": p.time_kind,
                           "time_axis": {k: v for k, v in p.time_axis}, "initial": list(p.initial), "boundary": list(p.boundary)} for p in self.phenomena]}
        if with_parent and self.parent_version:
            d["parent_version"] = self.parent_version                 # 저장·재열기 후에도 유지된다. version 계산(해시)에는 넣지 않는다
        if with_results:
            d["results"] = [{"id": r.id, "version": r.version, "kind": r.kind, "target": r.target, "phenomenon": r.phenomenon,
                             "binding": r.binding, "generator": r.generator, "world_version": r.world_version} for r in self.results]
        return d

    @property
    def version(self) -> str:
        """구조·조건·현상의 해시. 결과를 붙여도 바뀌지 않는다(결과가 version을 바꾸면 결과가 세계를 다시 정의하는 순환이 된다)."""
        body = json.dumps(self.to_dict(with_results=False, with_parent=False), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(body.encode("utf-8")).hexdigest()

    def with_result(self, result: ResultRef) -> "WorldSpec":
        """결과를 붙인 새 WorldSpec. version은 그대로이고 result.world_version이 현재 version이 아니면 거절한다."""
        if result.world_version and result.world_version != self.version:
            raise WorldSpecError(f"결과 {result.id}는 다른 세계 version({result.world_version[:8]})에서 만들어졌습니다 (현재 {self.version[:8]})")
        from dataclasses import replace
        return replace(self, results=self.results + (result,))

    def calc_state(self, phenomenon_id: str) -> str:
        """계산 상태: not_run | completed. 시간축·조건을 선언했다고 completed가 되지 않는다(계산 결과가 붙어야 한다)."""
        return "completed" if any(r.kind == "computed" and r.phenomenon == phenomenon_id for r in self.results) else "not_run"

    def observation_state(self, phenomenon_id: str) -> str:
        """관측 상태: none | available. 계산 상태와 별개다."""
        return "available" if any(r.kind == "observation" and r.phenomenon == phenomenon_id for r in self.results) else "none"

    def revise(self, **changes: Any) -> "WorldSpec":
        """구조·조건·현상을 바꾼 새 WorldSpec. 이전 version을 parent_version으로 적고 결과는 그대로 보존한다(옛 결과는 stale_results로 드러난다)."""
        from dataclasses import replace
        return replace(self, parent_version=self.version, **changes)

    def stale_results(self) -> tuple[str, ...]:
        """현재 version과 다른 세계에서 만들어진 결과 ID. 구조·조건이 바뀌면 옛 결과가 여기에 나온다."""
        return tuple(r.id for r in self.results if r.world_version and r.world_version != self.version)

    @classmethod
    def from_dict(cls, d: dict[str, Any], parent_version: str = "") -> "WorldSpec":
        try:
            if d.get("schema") != SCHEMA:
                raise WorldSpecError(f"schema {d.get('schema')!r}: {SCHEMA}만 읽을 수 있습니다")
            targets = tuple(Target(t["id"], t["name"], StructureRef(**t["structure"]), tuple(t["regions"])) for t in d["targets"])
            conds = tuple(Condition(**c) for c in d.get("conditions", []))
            phen = tuple(Phenomenon(p["id"], p["kind"], p["target"], tuple(p["regions"]), tuple(p.get("conditions", [])), p.get("time_kind", "none"),
                                    tuple(sorted((p.get("time_axis") or {}).items())), tuple(p.get("initial", [])), tuple(p.get("boundary", [])))
                         for p in d.get("phenomena", []))
            res = tuple(ResultRef(**r) for r in d.get("results", []))
            return cls(d["id"], d["name"], targets, phen, conds, res, parent_version or d.get("parent_version", ""))
        except (KeyError, TypeError) as e:
            raise WorldSpecError(f"WorldSpec을 읽을 수 없습니다: {type(e).__name__}: {e}") from None


def next_target_id(kind: str, existing: "tuple[str, ...] | list[str]" = ()) -> str:
    """같은 프로젝트에서 종류별 다음 대상 ID: target.pipe.001, target.pipe.002 … (관 두 개는 서로 다른 대상이다)."""
    n = 1 + max((int(m.group(1)) for t in existing if (m := re.fullmatch(rf"target\.{kind}\.(\d+)", t))), default=0)
    return f"target.{kind}.{n:03d}"


def world_from_structure(world_id: str, structure: Any, phenomenon_kind: str, condition_list: tuple[Condition, ...] = (),
                         time_kind: str = "none", target_id: str | None = None, time_axis: tuple[tuple[str, Any], ...] = ()) -> WorldSpec:
    """구조 명세 하나로 최소 WorldSpec을 만든다. 현상은 구조가 가진 영역 중 해당 현상의 영역에 붙인다."""
    region_ids = tuple(r.id for r in structure.regions())
    focus = {"heat_transfer": tuple(r for r in region_ids if r != "ambient.air"), "fluid_flow": tuple(r for r in region_ids if r.endswith("fluid")),
             "bending": tuple(r for r in region_ids if r.endswith("body"))}.get(phenomenon_kind)
    if not focus:
        raise WorldSpecError(f"구조 {structure.kind}에는 현상 '{phenomenon_kind}'를 붙일 영역이 없습니다")
    tid = target_id or next_target_id(structure.kind)
    t = Target(tid, structure.name, StructureRef("structure", structure.kind, structure.version), region_ids)
    return WorldSpec(world_id, structure.name, (t,), (Phenomenon(f"phenomenon.{phenomenon_kind}", phenomenon_kind, tid, focus,
                                                                  tuple(c.id for c in condition_list), time_kind, time_axis),), condition_list)
