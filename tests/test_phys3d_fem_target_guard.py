"""판·FEM 문맥에서 실제 모델이 보 명령(보 화면 전환·보 하중 변경)을 냈을 때 대상이 틀린 변경이 실행되지 않는지.
실제 모델 경로에는 FEM 대화 실행이 연결돼 있지 않다(ALLOWED_OPS에 FEM 명령 없음). 이 시험은 테스트용 모델 응답으로 대상·작업 종류 검증을 확인하고,
FEM이 연결됐다는 증거로 쓰지 않는다. 실제 모델로 같은 문구를 보낸 기록은 별도(노트북)에 있다."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from cont.view.phys3d import chat

PLATE = {"kind": "heat", "params": {"lx": 100, "ly": 60, "thickness": 10, "nx": 31, "material": "steel"}, "holes": [{"d": 10, "x": 50, "y": 30}], "features": []}
TXT = "구멍 주변 응력집중을 FEM으로 계산해줘. 하중은 8000 N"


def _prov(actions):
    class P:
        name, model = "stub", "stub-1"

        def complete(self, messages, **o):
            return SimpleNamespace(text=json.dumps({"physics": {"actions": actions}}, ensure_ascii=False))
    return P()


@pytest.mark.parametrize("actions", [
    [{"op": "set", "param": "load_n", "value": 8000}],                                                  # 실제 모델이 낸 명령(기록: 'load_n은 heat 해석에서 바꿀 수 없음')
    [{"op": "switch", "kind": "beam"}, {"op": "set", "param": "load_n", "value": 8000}],                  # 보 화면으로 전환 + 하중
    [{"op": "set", "param": "load_at", "value": 25}],
    [{"op": "edit_hole", "index": 1, "d": 12}, {"op": "set", "param": "load_n", "value": 8000}],        # 다른 명령이 섞여도 이번 차례는 아무것도 실행하지 않는다
])
def test_beam_commands_in_plate_fem_context_are_not_executed(actions):
    r = chat.handle(TXT, PLATE, _prov(actions))
    assert r["ok"] and r["reply"] == chat.FEM_NOT_CONNECTED and r["changes"] == [] and r["ui"] == {}
    assert r["kind"] == "heat" and r.get("params") is None and r["engine"]["blocked"] == "fem_not_connected"   # 형상·조건·결과를 바꾸지 않음(보 화면 전환 없음)
    assert "payload" not in r


def test_plate_edit_without_fem_words_still_works_and_alias_dimensions_are_not_blocked():
    pytest.importorskip("cont.view.phys3d.cad")
    # FEM 말이 없으면 판 전체 길이 변경(보 이름 length → 판 lx 별칭)은 막지 않는다
    r = chat.handle("판 전체 길이를 120mm로", PLATE, _prov([{"op": "set", "param": "length", "value": 120, "unit": "mm"}]))
    assert r["ok"] and r["params"]["lx"] == 120
    # FEM 말이 있어도 별칭 치수만 있으면 보 명령이 아니므로 이 가드가 막지 않는다
    r2 = chat.handle("응력 계산 전에 판 전체 길이를 120mm로 해줘", PLATE, _prov([{"op": "set", "param": "length", "value": 120, "unit": "mm"}]))
    assert r2["reply"] != chat.FEM_NOT_CONNECTED


def test_beam_context_is_not_affected():
    r = chat.handle("가운데에 2000N을 걸어줘", {"kind": "beam", "params": {}}, _prov([{"op": "set", "param": "load_n", "value": 2000}]))
    assert r["ok"] and r["params"]["load_n"] == 2000


def test_rules_mode_test_mode_fem_unchanged():
    r = chat.handle("응력 계산해줘", PLATE)                       # 테스트 모드(규칙 해석)의 FEM 명령 경로는 그대로(이 가드는 실제 모델 경로에만 적용)
    assert r["engine"]["mode"] == "rules" and r["reply"] != chat.FEM_NOT_CONNECTED
