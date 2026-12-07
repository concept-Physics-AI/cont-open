"""매체별 고정 결과: 보는 처짐 곡선·확대율, 열은 실제 계산 시각 프레임·범례·선택 시각 값. 모두 고정 당시 본문 사본만 읽고 계산하지 않는다. 합성 입력·실제 해석 코드."""
import copy
import json
import re

import pytest

from test_beam_link_contract import env, stated, physics_saved  # noqa: F401
from cont.view.phys3d import data, pinned_ref, session


def _heat_saved(stated, sid="heatlink00000001", **chg):
    st, _p, _ptr, _saved = physics_saved(stated)
    st = copy.deepcopy(st)
    params = {"duration_s": 30.0, "steps": 12, **chg}
    payload = data.heat_payload(params)
    ptr = session.record_result("heat", dict(params), payload)
    st["kind"] = "heat"
    st["params"] = {**st.get("params", {}), "heat": params}
    st["result_refs"] = {"current": ptr}
    return st, payload, ptr, session.save(st, sid)


def test_heat_pin_media_is_physical_time_series_from_real_frames(stated):
    st, payload, ptr, saved = _heat_saved(stated)
    pin = pinned_ref.pin_result("prj-001", saved["id"])
    assert pin["loadable"], pin
    got = pinned_ref.read_pin("prj-001", pin["pin_id"])
    m = got["media"]
    assert m["media_kind"] == "physical_time_series" and m["frames"] == len(payload["time"]["times"]) and m["time_unit"] == "s" and m["interpolation"] == "none"
    assert "설명용 영상 아님" in m["label"] and m["units"]["temperature"] == "°C" and m["method"] and m["limits"]       # 설명 영상과 구분, 단위·방법·한계 보존
    assert got["payload"]["time"]["times"] == payload["time"]["times"] and got["payload"]["results"]["temperature"]["frames"] == payload["results"]["temperature"]["frames"]


def test_heat_pin_renders_time_axis_legend_and_embedded_frames_equal_pinned(stated):
    st, payload, ptr, saved = _heat_saved(stated)
    pin = pinned_ref.pin_result("prj-001", saved["id"])
    got = pinned_ref.read_pin("prj-001", pin["pin_id"])
    html = pinned_ref.render_html(got)
    assert 'id="tsr"' in html and "범례" in html and "보간하지 않고" in html and "계산 기반 시간 결과" in html and "전체 최고 온도" in html
    emb = json.loads(re.search(r'<script id="tsdata" type="application/json">(.*?)</script>', html, re.S).group(1).replace("<\\/", "</"))
    assert emb["times"] == payload["time"]["times"] and emb["frames"] == payload["results"]["temperature"]["frames"]   # 화면이 쓰는 값은 고정 본문 그대로
    assert "원본 구조 결과" in html and "결과 본문 sha256" in html                                            # 근거는 상세에서 확인


def test_heat_pin_is_unchanged_after_new_heat_calculation(stated):
    st, payload, ptr, saved = _heat_saved(stated)
    pin = pinned_ref.pin_result("prj-001", saved["id"])
    first = pinned_ref.read_pin("prj-001", pin["pin_id"])
    p2 = {"duration_s": 60.0, "steps": 12}
    session.record_result("heat", dict(p2), data.heat_payload(p2))                                          # 같은 프로젝트의 새 열 계산
    again = pinned_ref.read_pin("prj-001", pin["pin_id"])
    assert again["loadable"] and again["payload"] == first["payload"] and again["sha256"] == first["sha256"]
    h1, h2 = pinned_ref.render_html(first), pinned_ref.render_html(again)
    assert h1 == h2                                                                                         # 고정 화면은 새 계산 뒤에도 같은 값·시간 프레임


def test_beam_pin_shows_deflection_curve_and_display_scale_note(stated):
    st, payload, ptr, saved = physics_saved(stated)
    pin = pinned_ref.pin_result("prj-001", saved["id"])
    got = pinned_ref.read_pin("prj-001", pin["pin_id"])
    assert got["media"]["media_kind"] == "deflection_curve"
    html = pinned_ref.render_html(got)
    assert "<svg" in html and "처짐 곡선" in html and "변형 확대율" in html and "새로 계산하지 않았습니다" in html


def test_unknown_payload_is_declared_not_drawn():
    assert pinned_ref.media_info({"kind": "heat", "results": {}})["media_kind"] == "unknown"
    assert pinned_ref.media_info(None)["media_kind"] == "unknown"
    bad = {"kind": "heat", "results": {"temperature": {"frames": [[1.0]]}}, "time": {"times": [0.0, 1.0]}}        # 프레임 수와 시각 수가 다르면 시간 결과로 그리지 않는다
    assert pinned_ref.media_info(bad)["media_kind"] == "unknown"
