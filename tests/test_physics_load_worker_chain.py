"""동일 계산 응답의 실행·작업자 표준 입력·결과 파일·카드를 대조한다.

실제 구멍 판 계산기 사용. 이 시험의 통과는 과거 3000→5000 원인 규명이 아니다.
"""
import hashlib
import json

import pytest

from cont.view.phys3d import gen_target as gt
from test_physics_material_reply_focus import br
from test_physics_review_flow import _open, gw, plate_file
from test_physics_ui_v28 import _aux

pytestmark = pytest.mark.browser


@pytest.mark.parametrize("vp,mobile", [((1440, 900), False), ((390, 844), True)])
def test_exact_calc_response_matches_worker_stdin_file_and_card(gw, br, plate_file, monkeypatch, vp, mobile):
    payloads = []
    original = gt.subprocess.run

    def record_worker(argv, *args, **kwargs):
        if isinstance(argv, list) and "cont.view.phys3d.gen_calc" in argv:
            payloads.append(json.loads(kwargs["input"]))
        return original(argv, *args, **kwargs)

    monkeypatch.setattr(gt.subprocess, "run", record_worker)
    pg, prov, by, errs = _open(gw, br, plate_file, vp)
    pg.click(f"#gtreebody button[data-part='{by['edge.x1']}']")
    _aux(pg, "cond", mobile)
    pg.select_option("#gmat", "steel")
    pg.fill("#gload", "3000")

    def is_calc(response):
        request = response.request
        return request.method == "POST" and request.url.endswith("/api/target") and request.post_data_json.get("action") == "calc"

    with pg.expect_response(is_calc, timeout=180000) as info:
        pg.click("#gcalc")
    response = info.value
    assert response.ok
    assert response.request.post_data_json["params"]["load_n"] == 3000
    body = response.json()
    run = body["run"]
    assert body["reused"] is False
    assert len(payloads) == 1
    assert payloads[0]["load_n"] == run["inputs"]["load_n"] == 3000
    assert body["result_id"] == run["result_id"]
    data = (gt.root() / run["result_file"]).read_bytes()
    assert hashlib.sha256(data).hexdigest() == run["result_sha256"]
    artifact = json.loads(data)
    assert artifact["inputs"] == run["inputs"]
    assert artifact["inputs"]["load_n"] == 3000
    assert artifact["bound"]["summary"] == run["summary"]
    # 120 × 60 × 4 mm 판의 전체 단면 기준 공칭 응력. 피크 응력 정확도 검증과 구분한다.
    assert run["summary"]["nominal_gross_stress_MPa"] == pytest.approx(12.5)
    pg.wait_for_function("rid=>window.__gen.W.T.runs.some(r=>r.run_id===rid)", arg=run["run_id"])
    _aux(pg, "evid", mobile)
    pg.wait_for_function("rid=>document.getElementById('gresult')?.dataset.result===rid", arg=run["result_id"])
    assert pg.get_attribute("#gresult", "data-fp") == run["fingerprint"]
    assert "3000 N" in pg.inner_text("#gresult").replace(",", "")
    assert not errs, errs
