"""보 3D 장면: 기준 보(400×20×30mm, 양끝 단순 지지, 중앙 집중하중, E=200000MPa)의 해석식 기준값과 장면 데이터 불변식.
기준값은 독립 해석식 P L³/(48 E I)이며, 제품을 실행해 얻은 값이 아니다(여기서는 계산 함수를 시험한다). 가짜 공급자 사용."""
import http.client
import json
import threading

import pytest

from cont.dialogue import studio_chat as sc
from cont.dialogue.serve_studio import make_server
from cont_models.llm.base import LLMResponse
from cont.structure.calc import beam_deflection
from cont.structure.scene3d import beam_scene
from cont.structure.spec import BeamSpec, Load
from cont.view.structure_view3d import page

E = 200000.0


def beam(P):
    return BeamSpec(length=400.0, width=20.0, depth=30.0, loads=(Load("load.center", 200.0, P),))


def test_reference_values_match_independent_formula():
    I = 20 * 30 ** 3 / 12
    assert I == 45000
    for P in (1000.0, 500.0):
        c = beam_deflection(beam(P), E)
        assert c["max_deflection_mm"] == pytest.approx(P * 400 ** 3 / (48 * E * I), rel=1e-12)
    assert beam_deflection(beam(1000.0), E)["max_deflection_mm"] == pytest.approx(0.148148148, abs=1e-8)
    assert beam_deflection(beam(500.0), E)["max_deflection_mm"] == pytest.approx(0.074074074, abs=1e-8)


def test_scene_mesh_invariants_and_actual_displacement_not_scaled():
    b = beam(1000.0)
    c = beam_deflection(b, E)
    sc3 = beam_scene(b, c)
    m = sc3["mesh"]
    nv = len(m["positions"]) // 3
    assert sc3["deformed"] and sc3["cad"] is False and sc3["units"] == {"length": "mm"}
    assert all(0 <= i < nv for i in m["indices"]) and len(m["indices"]) // 3 == len(m["face_part"])
    assert {p["id"] for p in sc3["parts"]} == {"beam.body", "support.left", "support.right", "load.center"}
    # 처짐은 아래(음수 y), 실제 mm 값 그대로(표시 배율이 섞이지 않는다). 최대는 표본 최대와 같다.
    assert min(m["dy_mm"]) == pytest.approx(-c["sampled_max_mm"], rel=1e-6) and max(m["dy_mm"]) <= 0
    assert sc3["calc_ref"]["max_deflection_mm"] == c["max_deflection_mm"]
    body_vs = {m["indices"][3 * f + j] for f, p in enumerate(m["face_part"]) if p == 0 for j in range(3)}
    assert body_vs == set(range(len(body_vs)))                                # 몸체 정점은 앞쪽 연속 번호
    sup = {m["indices"][3 * f + j] for f, p in enumerate(m["face_part"]) if p in (1, 2) for j in range(3)}
    assert all(m["dy_mm"][v] == 0 for v in sup)                                # 지지 표시는 움직이지 않는다
    ends = [i for i in body_vs if m["positions"][3 * i] in (0.0, 400.0)]
    assert ends and all(abs(m["dy_mm"][i]) < 1e-9 for i in ends)               # 지지점 위 보 끝의 변위는 0
    load_vs = {m["indices"][3 * f + j] for f, p in enumerate(m["face_part"]) if p == 3 for j in range(3)}
    mid = [m["dy_mm"][i] for i in body_vs if abs(m["positions"][3 * i] - 200.0) < 1e-9]
    assert all(abs(m["dy_mm"][v] - mid[0]) < 1e-9 for v in load_vs)            # 하중 표시는 하중점 변위만큼 내려간다(강체 이동)
    assert len(body_vs) == 4 * (len(m["positions"]) and 41)                    # 41개 단면 × 4 정점의 연속 표면


def test_stale_or_unsupported_calc_gives_no_displacement_not_zero_claim():
    b = beam(1000.0)
    stale = beam_deflection(beam(500.0), E)                       # 다른 구조 version의 계산
    s = beam_scene(b, stale)
    assert s["deformed"] is False and "curve" not in s and all(v == 0 for v in s["mesh"]["dy_mm"]) and "version" in s["reason"]
    none = beam_scene(b, None)
    assert none["deformed"] is False and none["reason"]
    unsup = beam_scene(b, beam_deflection(b, None))
    assert unsup["deformed"] is False and "탄성계수" in unsup["reason"]


def test_page_embeds_data_safely_and_labels_static_comparison():
    b1, b2 = beam(1000.0), beam(500.0)
    s1, s2 = beam_scene(b1, beam_deflection(b1, E)), beam_scene(b2, beam_deflection(b2, E))
    html = page(s2, s1, [{"name": "load_n", "label": "하중(N)", "before": 1000, "after": 500}])
    assert "정적 조건 비교" in html and "CAD 형상이 아닙니다" in html and "</script><script" not in html
    assert "시간에 따른 진동 해석이 아닙니다" in html
    assert "정적 조건 비교" not in page(s1)


class Canned:
    name = model = "canned"

    def __init__(self, *r):
        self.r = list(r)

    def complete(self, messages, **o):
        return LLMResponse(self.r.pop(0), "canned", "canned")


class NoGen:
    name, real = "forbidden", True

    def generate(self, *a, **k):
        raise AssertionError("구조 요청에서 이미지 생성기가 호출됐다")


def J(**kw):
    return json.dumps({"structure": kw}, ensure_ascii=False)


def test_http_beam_3d_before_after_and_non_beam_not_supported(tmp_path):
    replies = [J(op="create", kind="beam", params={"length": 400, "width": 20, "depth": 30, "load_n": 1000}),
               J(op="calculate", kind="beam", target="latest", conditions={"load_n": 1000, "youngs_modulus_mpa": 200000}),
               J(op="modify", kind="beam", target="latest", changes={"load_n": 500}),
               J(op="calculate", kind="beam", target="latest", conditions={"load_n": 500, "youngs_modulus_mpa": 200000}),
               J(op="create", kind="pipe", params={})]
    srv = make_server(sc.StudioSession(Canned(*replies), root=tmp_path, generator=NoGen()), 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    try:
        def post(t):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
            c.request("POST", "/api/turn", json.dumps({"text": t, "wait": True}), {"Content-Type": "application/json"})
            return json.loads(c.getresponse().read())["turn"]

        def get(p):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            c.request("GET", p)
            r = c.getresponse()
            return r.status, r.read()
        post("길이 400mm 폭 20mm 깊이 30mm 보, 중앙에 1000N"); t2 = post("하중 1000N, 탄성계수 200000MPa로 계산해줘")
        post("하중을 500N으로 바꿔줘"); t4 = post("하중 500N, 탄성계수 200000MPa로 계산해줘")
        v2 = t4["data"]["structure"]
        st, body = get(f"/api/structure/{v2['id']}/scene3d.json")
        d = json.loads(body)
        assert st == 200 and d["scene"]["deformed"] and d["before"] and d["before"]["scene"]["deformed"] and d["changes"]
        assert d["scene"]["calc_ref"]["max_deflection_mm"] == pytest.approx(0.074074074, abs=1e-8)
        assert d["before"]["scene"]["calc_ref"]["max_deflection_mm"] == pytest.approx(0.148148148, abs=1e-8)
        st, body = get(f"/api/structure/{v2['id']}/view3d")
        assert st == 200 and b"<canvas" in body
        pipe = post("가운데가 좁은 관 단면")
        pipe_id = pipe["data"]["structure"]["id"]
        assert get(f"/api/structure/{pipe_id}/view3d")[0] == 404
    finally:
        srv.shutdown()
