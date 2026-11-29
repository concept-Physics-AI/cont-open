"""보 3D 보기 표현 품질: 공통 색 범위·범례 숫자·계산 없음 표시·핀/롤러 구분·실행 정보 영역·공통 x 범위.
데이터·HTML 수준 시험이다. 실제 브라우저 그림은 별도 증거(샌드박스 Chrome)로만 확인하며 이 시험은 브라우저를 쓰지 않는다. 계산 함수를 직접 부른다(공급자 없음)."""
import json
import re

import pytest

from cont.structure.calc import beam_deflection
from cont.structure.scene3d import beam_scene
from cont.structure.spec import BeamSpec, Load, Support
from cont.structure.view3d import norm_value, page, scene_peak, shared_range

E = 200000.0


def beam(P, L=400.0, kinds=("pin", "roller")):
    return BeamSpec(length=L, width=20.0, depth=30.0, loads=(Load("load.center", L / 2, P),),
                    supports=(Support("support.left", 0.0, kinds[0]), Support("support.right", L, kinds[1])))


def scene(P, L=400.0, calc=True):
    b = beam(P, L)
    return beam_scene(b, beam_deflection(b, E) if calc else None)


def data_of(html):
    m = re.search(r"const DATA=(\{.*?\});\n?const S=DATA", html, re.S)
    return json.loads(m.group(1).replace("<\\/", "</"))


def test_common_range_is_shared_not_per_result():
    s1, s2 = scene(1000.0), scene(500.0)
    rng = shared_range(s2, s1)
    assert rng["unit"] == "mm" and rng["min"] == 0
    assert rng["max"] == pytest.approx(scene_peak(s1), rel=1e-12) and rng["max"] == pytest.approx(0.148148148, abs=1e-8)
    # 고정된 범위에서 500N의 최대는 범위의 절반, 1000N은 끝: 각자 최대로 정규화하지 않는다
    assert norm_value(scene_peak(s1), rng) == pytest.approx(1.0)
    assert norm_value(scene_peak(s2), rng) == pytest.approx(0.5, abs=1e-6)
    own = shared_range(s2)
    assert norm_value(scene_peak(s2), own) == pytest.approx(1.0)               # 혼자 볼 때만 자기 범위(범례에 '이 결과 기준'으로 적는다)


def test_page_embeds_common_range_and_legend_numbers_with_unit():
    s1, s2 = scene(1000.0), scene(500.0)
    html = page(s2, s1, [{"label": "하중(N)", "before": 1000, "after": 500}], compare_open=True)
    d = data_of(html)
    assert d["range"]["max"] == pytest.approx(0.148148148, abs=1e-8) and d["range"]["unit"] == "mm" and d["compare_open"] is True
    assert d["before_scene"]["calc_ref"]["max_deflection_mm"] == pytest.approx(0.148148148, abs=1e-8)
    assert 'id="cv0"' in html and "공통 색 범위" in html and "공통 범위" in html           # 비교용 두 번째 캔버스와 범례 문구
    assert "RNG.min" in html and "RNG.max" in html and "RNG.unit" in html                 # 범례 숫자와 단위는 공통 범위에서 온다
    assert "정규화" in html and 'data-xm="norm"' in html and 'data-xm="mm"' in html       # 정규화 x/L는 별도 모드, 기본은 물리 x(mm)
    assert page(s2, s1)[:0] == "" and data_of(page(s2, s1))["compare_open"] is False


def test_actual_displacement_unchanged_and_display_scale_separate():
    s1, s2 = scene(1000.0), scene(500.0)
    html = page(s2, s1)
    d = data_of(html)
    assert min(d["scene"]["mesh"]["dy_mm"]) == pytest.approx(-scene_peak(s2))          # 데이터의 dy는 실제 mm 그대로
    assert d["auto_k"] > 1 and "표시 전용" in html and "표시 배율" in html
    k_both = d["auto_k"]
    assert k_both == pytest.approx(min(40.0 / scene_peak(s1), 200.0), abs=0.1)         # 배율은 두 결과 중 큰 쪽 기준으로 공통


def test_missing_calc_is_not_painted_as_zero():
    miss = scene(500.0, calc=False)
    assert miss["deformed"] is False and scene_peak(miss) is None
    assert shared_range(miss) is None                                                   # 0~0 범위를 만들지 않는다
    html = page(miss)
    d = data_of(html)
    assert d["range"] is None and "계산 없음" in html and "0 처짐이 아님" in html
    assert "LAYERS.quantity.NONE" in html                                              # 값이 없으면 값 색 대신 '계산 없음' 색
    # 한쪽만 계산이 있으면 범위는 계산이 있는 쪽만으로 만든다
    r = shared_range(miss, scene(1000.0))
    assert r["max"] == pytest.approx(0.148148148, abs=1e-8)


def test_pin_and_roller_have_distinct_marks_and_load_arrow_has_head():
    s = scene(500.0)
    kinds = {p["id"]: p.get("support_kind") for p in s["parts"] if p["kind"] == "support"}
    assert kinds == {"support.left": "pin", "support.right": "roller"}
    m = s["mesh"]
    nverts = {p["id"]: len({m["indices"][3 * f + j] for f, q in enumerate(m["face_part"]) if q == i for j in range(3)}) for i, p in enumerate(s["parts"])}
    assert nverts["support.left"] == 6 and nverts["support.right"] == 6 + 24            # 핀 = 삼각기둥, 롤러 = 삼각기둥 + 원(12각) 기둥
    assert nverts["load.center"] == 8 + 5                                              # 화살표 축(상자) + 뿔 머리
    html = page(s)
    assert "핀 지지(삼각형)" in html and "롤러 지지(삼각형+원)" in html and "<circle" in html and "<path" in html
    # 하중 머리 꼭짓점은 보 윗면 높이(d/2)에 있고 축은 그 위에 있다(아래 방향)
    lp = [i for i, p in enumerate(s["parts"]) if p["id"] == "load.center"][0]
    ys = sorted({m["positions"][3 * v + 1] for f, q in enumerate(m["face_part"]) if q == lp for v in m["indices"][3 * f:3 * f + 3]})
    assert ys[0] == pytest.approx(15.0) and ys[-1] == pytest.approx(15.0 + 60.0)


def test_run_info_is_collapsed_and_default_view_has_target_changes_values():
    s1, s2 = scene(1000.0), scene(500.0)
    html = page(s2, s1, [{"label": "하중(N)", "before": 1000, "after": 500}])
    assert '<details class="run" id="run">' in html and "<details class=\"run\" id=\"run\" open" not in html and "실행 정보" in html
    body = html.split("<script>")[0]
    for first in ('id="tgt"', 'id="ch"', 'id="f"'):
        assert body.index(first) < body.index('id="run"')                                # 대상·변경·핵심값이 실행 정보보다 먼저
    assert body.index('id="tgt"') < body.index('id="ch"') < body.index('id="f"')
    run_part = body[body.index('id="run"'):]
    assert 'id="runt"' in run_part and "f_input" not in body.split('id="run"')[0]
    js = html.split("<script>")[1]
    # 긴 식별자(계산 방법·입력 지문·구조 version·부품 ID)는 실행 정보 표(runt)로만 간다
    facts_tbl = js[js.index("let t='';"):js.index("$('f').innerHTML=t")]
    assert "inputs_fingerprint" not in facts_tbl and "r.source" not in facts_tbl and "structure_version" not in facts_tbl
    assert "r.inputs_fingerprint" in js[js.index("let run="):]


def test_layers_are_separate_concepts_and_renderer_is_described_accurately():
    html = page(scene(500.0))
    for name in ("LAYERS=", "material:", "quantity:", "selection:"):
        assert name in html
    assert "Canvas 2D" in html and "WebGL이 아니고 CAD 형상이 아닙니다" in html


def test_graph_text_is_outside_plot_and_x_range_is_common_physical():
    html = page(scene(500.0, L=600.0), scene(1000.0, L=400.0))
    js = html.split("<script>")[1]
    assert "LMAX=Math.max(" in js and "xmax=norm?1:LMAX" in js                           # 기본은 공통 물리 x 범위, 정규화는 별도 모드
    # 제목은 그림 영역(rect, y=m.t) 위쪽 여백에 놓는다
    assert 'class="ttl" x="\'+m.l+\'" y="16"' in js and "m={l:58,r:12,t:30,b:46}" in js
    assert "width=\"100%\"" in js and "svg{max-width:100%;height:auto" in html           # 390px에서 가로로 넘치지 않도록 폭에 맞춘다
    d = data_of(html)
    assert d["scene"]["size_mm"]["length"] == 600.0 and d["before_scene"]["size_mm"]["length"] == 400.0


def test_fit_uses_projected_bounds_with_finite_limits():
    js = page(scene(500.0)).split("<script>")[1]
    assert "const FIT={margin:0.08,minExtentFrac:0.06,maxMagnify:14}" in js
    assert "Math.max(x1-x0,ext)" in js and "base*FIT.maxMagnify" in js


def test_page_stays_safe_for_embedding():
    html = page(scene(500.0), scene(1000.0))
    assert "</script><script" not in html and html.count("</script>") == 1
