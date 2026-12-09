"""v2.8 화면 정리: 결과 요약과 상세 분리(V28-03), 장면 선택과 활성 검토 구분(V28-04), 같은 결과 비교 안내(V28-05). PC 1440·390px, 실제 계산."""
from __future__ import annotations

import pytest

from test_physics_review_flow import _new, _open, _tab, br, gw, plate_file  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser
VPS = [((1440, 900), False), ((390, 844), True)]


def _root(rid, mobile):
    return "#grevdetail" if mobile else f".grw[data-review='{rid}']"


def _show(pg, rid, mobile):
    pg.click(f".grchip[data-review='{rid}']")
    return _root(rid, mobile)


def _calc(pg, rid, mobile, load):
    r = _show(pg, rid, mobile)
    _tab(pg, r, "cond")
    pg.select_option(f"{r} [data-k=mat]", "steel")
    pg.fill(f"{r} [data-k=load]", load)
    n = pg.evaluate("window.__gen.W.T.runs.filter(r=>r.state==='done').length")
    pg.click(f"{r} [data-act=calc]", timeout=8000)
    pg.wait_for_function("(n)=>window.__gen.W.T.runs.filter(r=>r.state==='done').length>n", arg=n, timeout=180000)


def _aux(pg, n, mobile):
    if mobile:
        pg.evaluate("n=>{const b=document.querySelector('#gseg button[data-aux='+n+']');if(b&&b.getAttribute('aria-pressed')!=='true')b.click()}", n)


def _gcalc(pg, mobile, load, first=False):
    """전역 조건 패널의 [계산](단일 대상 흐름)으로 결과를 만든다."""
    if first:
        refs = pg.evaluate("window.__gen.W.T.solver.refs")
        pg.evaluate(f"window.__gen.select({next(int(k) for k, v in refs.items() if v == 'edge.x1')})")
    _aux(pg, "cond", mobile)
    pg.select_option("#gmat", "steel")
    if first:
        pg.click("#gsetface")
    pg.fill("#gload", load)
    pg.wait_for_function("(v)=>document.getElementById('gload').value===v", arg=load, timeout=5000)   # 값이 입력된 것을 확인한 뒤 계산(느린 실행 환경에서 다시 그려져도 같은 값으로 계산)
    n = pg.evaluate("window.__gen.W.T.runs.filter(r=>r.state==='done').length")
    pg.click("#gcalc")
    pg.wait_for_function("(n)=>window.__gen.W.T.runs.filter(r=>r.state==='done').length>n", arg=n, timeout=180000)
    _aux(pg, "evid", mobile)


def _runs(pg):
    return pg.evaluate("window.__gen.W.T.runs.filter(r=>r.state==='done').map(r=>r.result_id)")


@pytest.mark.parametrize("vp,mobile", VPS)
def test_result_card_shows_summary_first_and_keeps_technical_details_folded(gw, br, plate_file, vp, mobile):
    pg, prov, by, errs = _open(gw, br, plate_file, vp)
    _gcalc(pg, mobile, "3000", first=True)
    pg.wait_for_selector("#gresult[data-state=current]", state="attached", timeout=20000)
    box = pg.inner_text("#gresult")
    assert "MPa" in pg.inner_text("#gvm") and "선택한 지점의 값이 아닙니다" in box and "현재 조건" in box and "3000 N" in box.replace(",", "")
    assert pg.get_attribute("#gdetail", "open") is None                                        # 상세는 접혀 있다
    assert not pg.is_visible("#gdetail .note")                                                 # 격자·입력 지문·저장 개정은 접힌 안에 있다
    before = pg.evaluate("window.__gen.W.T.runs.length")
    pg.click("#gdetail summary")                                                               # 펼치기는 계산·조건 저장을 만들지 않는다
    assert pg.is_visible("#gdetail .note") and "입력 지문" in pg.inner_text("#gdetail")
    assert pg.evaluate("window.__gen.W.T.runs.length") == before
    assert not errs, errs


@pytest.mark.parametrize("vp,mobile", VPS)
def test_scene_selection_and_active_review_are_shown_separately(gw, br, plate_file, vp, mobile):
    pg, prov, by, errs = _open(gw, br, plate_file, vp)
    a = _new(pg, by["hole.1"], mobile)
    b = _new(pg, by["edge.x1"], mobile)
    pg.click(f".grchip[data-review='{a}']")
    pa = pg.evaluate("(a)=>window.__gen.W.T.reviews.find(r=>r.review_id===a).selection.part_name", a)
    pg.wait_for_function("(p)=>document.getElementById('gactive').innerText.includes(p)", arg=pa, timeout=10000)
    txt = pg.inner_text("#gactive")
    assert "활성 검토" in txt and pa in txt and pg.get_attribute("#gactive", "data-state") == "active"
    pg.evaluate("()=>{window.__gen.W.sel=null;window.__gen.paint()}")                          # 장면에서 새로 고른 부위를 비운다
    assert pg.inner_text("#gselname") == "없음" and pa in pg.inner_text("#gactive")           # 검토의 고정 부위는 그대로
    assert "새로 고른 부위" in pg.inner_text("#gtarget")
    pg.click(f".grchip[data-review='{b}']")                                                    # 활성 검토를 바꾸면 이름·고정 부위가 함께 바뀐다
    pb = pg.evaluate("(b)=>window.__gen.W.T.reviews.find(r=>r.review_id===b).selection.part_name", b)
    pg.wait_for_function("(p)=>document.getElementById('gactive').innerText.includes(p)", arg=pb, timeout=10000)
    assert pb in pg.inner_text("#gactive") and "활성 검토 B" in pg.inner_text("#gactive")
    assert pg.evaluate("(a)=>window.__gen.W.T.reviews.find(r=>r.review_id===a).selection.part_name", a) == pa     # A의 고정 부위는 바뀌지 않았다
    assert not errs, errs


@pytest.mark.parametrize("vp,mobile", VPS)
def test_compare_warns_on_same_result_and_treats_equal_values_of_different_runs_as_valid(gw, br, plate_file, vp, mobile):
    pg, prov, by, errs = _open(gw, br, plate_file, vp)
    _gcalc(pg, mobile, "3000", first=True)
    _gcalc(pg, mobile, "3200")
    # 같은 조건을 다시 풀면 같은 입력 지문이라 새 결과가 만들어지지 않는다(서버 계약). '다른 실행·같은 값'은 화면 쪽 분기만 보려고
    # 두 번째 결과의 복사본(다른 결과 ID·같은 수치, 시험용 합성)을 이력에 추가해 확인한다.
    pg.evaluate("""()=>{const T=window.__gen.W.T,r=JSON.parse(JSON.stringify(T.runs.filter(x=>x.state==='done')[1]));r.result_id=r.result_id+'-copy';r.run_id=r.run_id+'-copy';r.fingerprint=r.fingerprint+'x';T.runs.push(r)}""")
    ids = _runs(pg)
    assert len(ids) == 3
    pg.evaluate("window.__gen.W.show=null")
    pg.evaluate("(r)=>document.querySelector(\".grunshow[data-res='\"+r+\"']\").click()", ids[1])
    pg.wait_for_selector("#gcmpa", state="attached", timeout=20000)
    pg.select_option("#gcmpa", ids[1]); pg.select_option("#gcmpb", ids[1])                     # 같은 결과를 양쪽에
    pg.wait_for_selector("#gcmpsame", state="attached")
    assert "같은 결과를 선택했습니다" in pg.inner_text("#gcmpsame") and pg.query_selector("#gcmptable") is None
    assert pg.evaluate("document.getElementById('gcmpa').value") == pg.evaluate("document.getElementById('gcmpb').value")   # 몰래 다른 결과로 바꾸지 않는다
    pg.select_option("#gcmpb", ids[2])                                                         # 다른 실행·같은 값
    pg.wait_for_selector("#gcmptable", state="attached")
    assert pg.query_selector("#gcmpsame") is None and "비교−기준" in pg.inner_text("#gcmptable") and "0 %" in pg.inner_text("#gcmptable")
    pg.select_option("#gcmpb", ids[0])                                                         # 조건이 다른 결과: 차이가 표에 나온다
    pg.wait_for_selector("#gcmptable", state="attached")
    import re
    assert re.search(r"최대 상당 응력\t.*\t.*\t[+\-−]?\d+(\.\d+)? %", pg.inner_text("#gcmptable")) and "0 %\n공칭" not in pg.inner_text("#gcmptable")   # 조건이 다르면 차이가 0이 아니다
    assert not errs, errs


def test_default_layout_expands_only_active_review_and_keeps_user_choice_pc(gw, br, plate_file):
    """V28-06: 검토가 여럿이면 활성 검토만 펼치고 나머지는 요약 줄로 둔다. 칩을 누르면 활성이 바뀌고, 사용자가 직접 접거나 편 상태는 유지된다."""
    pg, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    a = _new(pg, by["hole.1"], False)
    b = _new(pg, by["edge.x1"], False)
    c = _new(pg, by["hole.1"], False)
    col = lambda r: pg.get_attribute(f".grw[data-review='{r}']", "data-collapsed")
    pg.click(f".grchip[data-review='{c}']")
    pg.wait_for_function("(c)=>document.querySelector(\".grw[data-review='\"+c+\"']\").dataset.active==='true'", arg=c, timeout=10000)
    assert [col(a), col(b), col(c)] == ["true", "true", "false"]                                      # 활성 C만 펼침
    h_open = pg.evaluate("(c)=>document.querySelector(\".grw[data-review='\"+c+\"']\").offsetHeight", c)
    h_sum = pg.evaluate("(a)=>document.querySelector(\".grw[data-review='\"+a+\"']\").offsetHeight", a)
    assert h_sum < 80 < h_open                                                                         # 요약 줄은 장면을 거의 가리지 않는다
    pg.click(f".grchip[data-review='{a}']")                                                            # 칩으로 가져오면 A가 펼쳐지고 C는 요약으로
    pg.wait_for_function("(a)=>document.querySelector(\".grw[data-review='\"+a+\"']\").dataset.collapsed==='false'", arg=a, timeout=10000)
    assert [col(a), col(b), col(c)] == ["false", "true", "true"]
    pg.click(f".grw[data-review='{c}'] [data-act=collapse]")                                           # 요약 줄의 펼치기 버튼으로 C를 직접 펼침
    pg.wait_for_function("(c)=>document.querySelector(\".grw[data-review='\"+c+\"']\").dataset.collapsed==='false'", arg=c, timeout=10000)
    pg.click(f".grchip[data-review='{b}']")
    pg.wait_for_function("(b)=>document.querySelector(\".grw[data-review='\"+b+\"']\").dataset.active==='true'", arg=b, timeout=10000)
    assert col(c) == "false"                                                                           # 사용자가 편 C는 활성이 바뀌어도 유지
    assert not errs, errs
