"""하중 값 추적(3000→5000 표시 불일치 조사용 계측): 한 run_id에 대해 값이 지나가는 여섯 지점을 같은 표로 남긴다.

  ① 화면 입력 ② 서버로 간 요청 본문 ③ 서버가 확정한 조건·실행 입력 ④ 계산기 작업자에게 넘긴 입력(job)
  ⑤ 결과 파일의 입력과 파일 해시 ⑥ 결과 카드에 보이는 값

이 시험은 원인을 밝히거나 닫지 않는다. 어느 지점에서 값이 갈라지는지 보이게 할 뿐이다. 통과해도 3000→5000은 '원인 미확정'이다.
계측은 시험 쪽에서만 한다(제품 코드에 로그를 넣지 않는다): 브라우저 요청 가로채기 읽기, 작업자 호출 감싸기, 저장된 파일 읽기.
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re

import pytest

from cont.view.phys3d import gen_review, gen_target as gt
from test_physics_review_flow import _new, _open, _tab, br, gw, plate_file  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser
EVID = os.environ.get("CONT_TRACE_OUT", "")


class _Boundary:
    """gen_review가 계산기 작업자(subprocess)에 넘기는 job을 기록한다. 작업자는 그대로 실행한다."""

    def __init__(self, monkeypatch):
        self.jobs = []
        real = gen_review.subprocess.Popen

        class _P:
            def __init__(s, *a, **k):
                s._p = real(*a, **k)

            def communicate(s, inp=None, timeout=None):
                try:
                    j = json.loads(inp) if inp else {}
                    self.jobs.append({"load_n": j.get("load_n"), "material": (j.get("material") or {}).get("name"), "keys": sorted(j)})
                except Exception:
                    self.jobs.append({"unparsed": True})
                return s._p.communicate(inp, timeout=timeout)

            def __getattr__(s, n):
                return getattr(s._p, n)

        class _Sub:
            Popen = _P
            PIPE = gen_review.subprocess.PIPE
            TimeoutExpired = gen_review.subprocess.TimeoutExpired

            def __getattr__(s, n):
                return getattr(gen_review.subprocess, n)

        monkeypatch.setattr(gen_review, "subprocess", _Sub())


def _trace_one(pg, rid, load, boundary, reqs):
    w = f".grw[data-review='{rid}']"
    _tab(pg, w, "cond")
    pg.select_option(f"{w} [data-k=mat]", "steel")
    pg.fill(f"{w} [data-k=load]", str(load))
    ui_input = pg.input_value(f"{w} [data-k=load]")                                                    # ① 보내기 직전 화면 값
    pg.click(f"{w} [data-act=savecond]")
    pg.wait_for_function("(a)=>{const r=window.__gen.W.T.reviews.find(x=>x.review_id===a[0]);return r.conditions&&Number(r.conditions.load_n)===a[1]}", arg=[rid, load], timeout=15000)
    _tab(pg, w, "cond")
    pg.click(f"{w} [data-act=calc]")
    _tab(pg, w, "res")
    pg.wait_for_selector(f"{w} .grrun[data-state=done]", timeout=180000)
    return ui_input


def test_trace_one_run_from_input_to_card(gw, br, plate_file, monkeypatch):
    boundary = _Boundary(monkeypatch)
    pg, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    reqs = []

    def on_req(r):
        if r.method == "POST" and "/api/target" in r.url:
            try:
                b = json.loads(r.post_data or "{}")
            except Exception:
                b = {}
            if b.get("action") in ("review_conditions", "review_calc"):
                reqs.append({"action": b["action"], "load_n": float((b.get("params") or {}).get("load_n") or 0), "request_id": b.get("request_id"), "review_id": b.get("review_id")})
    pg.on("request", on_req)
    rid = _new(pg, by["hole.1"], False)
    ui_input = _trace_one(pg, rid, 3000, boundary, reqs)
    T = pg.evaluate("window.__gen.W.T")
    run = [x for x in T["runs"] if x.get("review_id") == rid][-1]
    rv = next(x for x in T["reviews"] if x["review_id"] == rid)
    res_path = gt.root() / f"{T['target_id']}.{'res-' + run['fingerprint'][:16]}.result.json"
    data = res_path.read_bytes()
    file_inputs = json.loads(data)["inputs"]
    card = pg.inner_text(f".grw[data-review='{rid}']") + "\n" + pg.inner_text("#gcolR")
    trace = {
        "run_id": run["run_id"], "review_id": rid, "fingerprint": run["fingerprint"],
        "1_ui_input": ui_input,
        "2_requests": reqs,
        "3_server_condition": {"review_conditions_load_n": float(rv["conditions"]["load_n"]), "run_inputs_load_n": float(run["inputs"]["load_n"])},
        "4_calculator_job": boundary.jobs,
        "5_result_file": {"inputs_load_n": float(file_inputs.get("load_n")), "sha256_file": hashlib.sha256(data).hexdigest(), "sha256_in_run": run.get("result_sha256")},
        "6_card_shows_3000": bool(re.search(r"3,?000", card)), "6_card_shows_5000": bool(re.search(r"5,?000", card)), "6_card_excerpt": [l for l in card.splitlines() if re.search(r"[0-9],?000|N\b", l)][:3],
    }
    print("LOAD_TRACE", json.dumps(trace, ensure_ascii=False))
    if EVID:
        pathlib.Path(EVID).mkdir(parents=True, exist_ok=True)
        (pathlib.Path(EVID) / "load_trace_3000.json").write_text(json.dumps(trace, ensure_ascii=False, indent=1), encoding="utf-8")
    assert trace["1_ui_input"] == "3000"
    assert [r["load_n"] for r in reqs if r["action"] == "review_conditions"] and all(r["load_n"] == 3000 for r in reqs if r["action"] == "review_conditions")
    assert trace["3_server_condition"] == {"review_conditions_load_n": 3000.0, "run_inputs_load_n": 3000.0}
    assert [float(j["load_n"]) for j in boundary.jobs] == [3000.0]                                               # 작업자에게 한 번, 3000으로 넘어갔다
    assert trace["5_result_file"]["inputs_load_n"] == 3000.0 and trace["5_result_file"]["sha256_file"] == trace["5_result_file"]["sha256_in_run"]
    assert not trace["6_card_shows_5000"]                                                              # ⑥ 카드에 5000이 보이지 않는다. 이 경로의 카드는 하중 값을 숫자로 보이지 않을 수 있어 3000 표시는 요구하지 않고 관찰로만 남긴다(미확인)
    assert not errs, errs
