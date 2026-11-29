"""WorldSpec 최소 계약: 대상·영역·현상·구조 참조·조건·시간 종류·결과 버전."""
from .spec import (BINDINGS, Condition, Phenomenon, ResultRef, StructureRef, Target, WorldSpec, WorldSpecError, next_target_id, world_from_structure)

__all__ = ["BINDINGS", "Condition", "Phenomenon", "ResultRef", "StructureRef", "Target", "WorldSpec", "WorldSpecError", "next_target_id", "world_from_structure"]
