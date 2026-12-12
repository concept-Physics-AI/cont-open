"""C-02: 검토 결과 탭은 그 결과를 계산할 때의 조건(run.inputs)을 보여 준다. 지금 입력 중인 조건으로 채우지 않는다.

- 3000 N으로 계산한 뒤 조건 탭에서 3200으로 고쳐도(저장 전·저장 후 모두) 결과 카드의 계산 조건은 3000 N이다.
- 카드는 계산 요청 응답의 run_id로 고른다. '5000이 없음' 같은 부재 확인을 합격 조건으로 쓰지 않는다.
- 입력 기록이 없는 옛 실행은 '확인 불가'로 표시하고 현재 값(3200)으로 보충하지 않는다.
AI 호출은 없다. 계산은 실제 구멍 판 계산기를 쓴다.
"""
from __future__ import annotations

import pytest

from test_physics_review_flow import _new, _open, _tab, br, gw, plate_file  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser


def _calc(pg, rid, load):
    """조건을 저장하고 계산을 시작한다. 계산 요청 응답에서 run_id를 읽어 돌려준다."""
    w = f".grw[data-review='{rid}']"
    _tab(pg, w, "cond")
    pg.select_option(f"{w} [data-k=mat]", "steel")
    pg.fill(f"{w} [data-k=load]", str(load))
    pg.click(f"{w} [data-act=savecond]")
    pg.wait_for_function("(a)=>{const r=window.__gen.W.T.reviews.find(x=>x.review_id===a[0]);return r.conditions&&Number(r.conditions.load_n)===a[1]}", arg=[rid, load], timeout=15000)
    _tab(pg, w, "cond")
    with pg.expect_response(lambda r: r.request.method == "POST" and "/api/target" in r.url and '"review_calc"' in (r.request.post_data or "")) as info:
        pg.click(f"{w} [data-act=calc]")
    body = info.value.json()
    run_id = body.get("run_id") or (body.get("run") or {}).get("run_id")
    assert run_id, body
    _tab(pg, w, "res")
    pg.wait_for_selector(f"{w} .grrun[data-run='{run_id}'][data-state=done]", timeout=180000)
    return w, run_id


def test_result_card_shows_the_conditions_of_that_run_not_the_current_form(gw, br, plate_file):
    pg, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    rid = _new(pg, by["hole.1"], False)
    w, run_id = _calc(pg, rid, 3000)
    card = f"{w} .grruncond[data-run='{run_id}']"
    run = pg.evaluate("(id)=>window.__gen.W.T.runs.find(x=>x.run_id===id)", run_id)
    assert run["inputs"]["load_n"] == 3000 and run["review_id"] == rid                                 # 응답의 run_id가 가리키는 바로 그 실행
    assert pg.inner_text(f"{card} [data-f=load]") == "3000 N"
    assert "강재" in pg.inner_text(f"{card} [data-f=mat]") or run["inputs"]["material"]["name"] in pg.inner_text(f"{card} [data-f=mat]")
    assert pg.inner_text(f"{card} [data-f=face]")

    _tab(pg, w, "cond")                                                                               # 저장하지 않은 편집 3200
    pg.fill(f"{w} [data-k=load]", "3200")
    pg.press(f"{w} [data-k=load]", "Tab")
    _tab(pg, w, "res")
    assert pg.inner_text(f"{card} [data-f=load]") == "3000 N"
    _tab(pg, w, "cond")
    assert pg.input_value(f"{w} [data-k=load]") == "3200"                                              # 지금 편집값은 그대로 3200

    pg.click(f"{w} [data-act=savecond]")                                                              # 저장한 뒤에도 결과의 조건은 3000
    pg.wait_for_function("(r)=>Number(window.__gen.W.T.reviews.find(x=>x.review_id===r).conditions.load_n)===3200", arg=rid, timeout=15000)
    _tab(pg, w, "res")
    assert pg.inner_text(f"{card} [data-f=load]") == "3000 N"
    assert "이전 조건의 결과" in pg.inner_text(f"{w} .grrun[data-run='{run_id}']")
    assert pg.evaluate("(r)=>window.__gen.W.T.runs.filter(x=>x.review_id===r).length", rid) == 1       # 자동 재계산 없음
    assert not prov.seen and not errs, errs


def test_reopened_result_shows_the_same_run_conditions_and_starts_no_calculation(gw, br, plate_file):
    """UI-13: 3000 N으로 계산한 뒤 3200으로 고쳐 저장하고 화면을 다시 열어도, 같은 run_id의 결과 카드는 3000 N이다. 다시 여는 동안 계산 요청은 없다."""
    pg, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    rid = _new(pg, by["hole.1"], False)
    w, run_id = _calc(pg, rid, 3000)
    _tab(pg, w, "cond")
    pg.fill(f"{w} [data-k=load]", "3200")
    pg.click(f"{w} [data-act=savecond]")
    pg.wait_for_function("(r)=>Number(window.__gen.W.T.reviews.find(x=>x.review_id===r).conditions.load_n)===3200", arg=rid, timeout=15000)
    sha = pg.evaluate("(id)=>{const x=window.__gen.W.T.runs.find(r=>r.run_id===id);return [x.inputs.source_sha256,JSON.stringify(x.inputs)]}", run_id)
    posts = []
    pg.on("request", lambda r: posts.append(r.post_data or "") if r.method == "POST" and "/api/target" in r.url else None)
    pg.reload()
    pg.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===1", timeout=30000)
    pg.wait_for_selector(w, timeout=20000)
    _tab(pg, w, "res")
    card = f"{w} .grruncond[data-run='{run_id}']"
    pg.wait_for_selector(card, timeout=20000)
    assert pg.inner_text(f"{card} [data-f=load]") == "3000 N"                                          # 같은 run_id, 계산 당시 조건
    assert pg.evaluate("(id)=>{const x=window.__gen.W.T.runs.find(r=>r.run_id===id);return [x.inputs.source_sha256,JSON.stringify(x.inputs)]}", run_id) == sha   # 기록된 입력이 그대로
    _tab(pg, w, "cond")
    assert pg.input_value(f"{w} [data-k=load]") == "3200"                                              # 지금 조건은 3200
    assert pg.evaluate("(r)=>window.__gen.W.T.runs.filter(x=>x.review_id===r).length", rid) == 1
    assert not [b for b in posts if "calc" in b], posts                                               # 다시 여는 동안 계산 요청 0
    assert not prov.seen and not errs, errs


def test_run_without_recorded_inputs_shows_unknown_not_current_values(gw, br, plate_file):
    pg, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    rid = _new(pg, by["hole.1"], False)
    w, run_id = _calc(pg, rid, 3000)
    _tab(pg, w, "cond")
    pg.fill(f"{w} [data-k=load]", "3200")
    pg.click(f"{w} [data-act=savecond]")
    pg.wait_for_function("(r)=>Number(window.__gen.W.T.reviews.find(x=>x.review_id===r).conditions.load_n)===3200", arg=rid, timeout=15000)
    # 옛 기록 흉내: 화면이 받은 실행 기록에서 입력을 지운다(이 시험은 표시 규칙만 본다. 서버 기록은 바꾸지 않는다)
    pg.evaluate("(id)=>{const g=window.__gen;const x=g.W.T.runs.find(r=>r.run_id===id);delete x.inputs.load_n;delete x.inputs.material;g.paint()}", run_id)
    _tab(pg, w, "res")
    card = f"{w} .grruncond[data-run='{run_id}']"
    assert "확인 불가" in pg.inner_text(f"{card} [data-f=load]")
    assert "확인 불가" in pg.inner_text(f"{card} [data-f=mat]")
    assert "3200" not in pg.inner_text(card)                                                          # 현재 값으로 보충하지 않는다
    assert pg.inner_text(f"{card} [data-f=face]")                                                     # 남아 있는 기록(면)은 그대로 보인다
    pg.evaluate("(id)=>{const g=window.__gen;const x=g.W.T.runs.find(r=>r.run_id===id);delete x.inputs;g.paint()}", run_id)
    _tab(pg, w, "res")
    assert pg.inner_text(card).count("확인 불가") == 3
    assert not errs, errs
