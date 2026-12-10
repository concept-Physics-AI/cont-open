"""검토 실패 안내·저장 실패 안내·기존 배치의 명시적 정리. 합성 CAD/시험 공급자, 실제 HTTP·브라우저."""
import json
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

from test_physics_review_flow import _new, _open, br, gw, plate_file  # noqa: F401
from test_physics_ui_v28 import _aux

pytestmark = pytest.mark.browser
VPS = [((1280, 720), False), ((390, 844), True)]


def _visible_error(pg, text, mobile):
    # 닫힌 details의 부모가 visible이어도 실제 오류 글자는 보이지 않을 수 있다.
    assert pg.evaluate('''(text)=>{const w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);while(w.nextNode()){if(w.currentNode.textContent.includes(text)){const r=document.createRange();r.selectNode(w.currentNode);if([...r.getClientRects()].some(x=>x.height>0&&x.width>0))return true}}return false}''', text)
    if mobile:
        box = pg.get_by_role('alert').filter(has_text=text).bounding_box()
        assert box and box['y'] >= 0 and box['y'] + box['height'] <= pg.viewport_size['height'] - 60


def _shot(pg, name):
    if os.environ.get('CONT_REVIEW_FEEDBACK_SHOTS'):
        d = Path(os.environ['CONT_REVIEW_FEEDBACK_SHOTS'])
        d.mkdir(parents=True, exist_ok=True)
        pg.screenshot(path=str(d / name))


@pytest.mark.parametrize('vp,mobile', VPS)
@pytest.mark.parametrize('fork', [False, True])
def test_create_failure_visible_outside_closed_help_and_retry(gw, br, plate_file, vp, mobile, fork):
    pg, prov, by, errs = _open(gw, br, plate_file, vp)
    rid = _new(pg, by['hole.1'], mobile)
    before = pg.evaluate('window.__gen.W.T.reviews.length')
    def fail(route):
        body = route.request.post_data_json if route.request.method == 'POST' else {}
        if body.get('action') == 'review_create':
            route.fulfill(status=503, content_type='application/json', body=json.dumps({'error': '시험용 생성 실패'}))
        else:
            route.continue_()
    pg.route('**/api/target**', fail)
    button = f".grlist li[data-review='{rid}'] .grfork" if fork else '#grevnew'
    pg.click(button)
    expect(pg.get_by_text('시험용 생성 실패', exact=True)).to_be_visible(timeout=3000)
    _visible_error(pg, '시험용 생성 실패', mobile)
    expect(pg.locator('#greverror')).to_be_visible()
    expect(pg.locator('#greverror')).to_contain_text('시험용 생성 실패')
    assert pg.get_attribute('#grevhint', 'open') is None
    assert pg.evaluate('window.__gen.W.T.reviews.length') == before
    _shot(pg, f'create_failure_{fork}_{vp[0]}.png')
    pg.unroute('**/api/target**', fail)
    pg.click(button)
    pg.wait_for_function('(n)=>window.__gen.W.T.reviews.length===n+1', arg=before)
    expect(pg.locator('#greverror')).to_be_hidden()
    assert not prov.seen and not pg.evaluate('window.__gen.W.T.runs')
    assert not errs


@pytest.mark.parametrize('vp,mobile', VPS)
@pytest.mark.parametrize('failure', ['http', 'network'])
def test_save_failure_survives_calc_and_retry_saves_current_input(gw, br, plate_file, vp, mobile, failure):
    pg, prov, by, errs = _open(gw, br, plate_file, vp)
    pg.evaluate('(id)=>window.__gen.select(id)', by['edge.x1'])
    _aux(pg, 'cond', mobile)
    calls = []
    def fail(route):
        body = route.request.post_data_json if route.request.method == 'POST' else {}
        if body.get('action') == 'conditions':
            if failure == 'network':
                route.abort('failed')
            else:
                route.fulfill(status=503, content_type='application/json', body=json.dumps({'error': '시험용 저장 실패'}))
        else:
            if body.get('action') == 'calc':
                calls.append(body)
            route.continue_()
    pg.route('**/api/target**', fail)
    pg.select_option('#gmat', 'steel')
    pg.fill('#gload', '3000')
    pg.press('#gload', 'Tab')
    expect(pg.locator('#gcondsaveerror')).to_be_visible(timeout=10000)
    expect(pg.locator('#gcondsaveerror')).to_contain_text('자동 저장')
    _visible_error(pg, '앞선 조건 자동 저장', mobile)
    pg.click('#gcalc')
    pg.wait_for_function("window.__gen.W.T.runs.some(r=>r.state==='done')", timeout=180000)
    expect(pg.locator('#gcondsaveerror')).to_be_visible()
    pg.locator('#gcondsaveerror').scroll_into_view_if_needed()
    _shot(pg, f'save_failure_after_calc_{failure}_{vp[0]}.png')
    assert calls[-1]['params']['load_n'] == 3000
    assert pg.evaluate('window.__gen.W.T.conditions.load_n') == 3000
    assert pg.evaluate("window.__gen.W.T.runs.filter(r=>r.state==='done').at(-1).inputs.load_n") == 3000
    count = pg.evaluate('window.__gen.W.T.runs.length')
    pg.unroute('**/api/target**', fail)
    pg.click('#gcondsaveretry')
    expect(pg.locator('#gcondsaveerror')).to_be_hidden(timeout=10000)
    assert pg.evaluate('window.__gen.W.T.runs.length') == count
    pg.reload()
    pg.wait_for_function('window.__gen && window.__gen.W.T && window.__gen.W.T.conditions')
    assert pg.evaluate('window.__gen.W.T.conditions.load_n') == 3000
    assert not prov.seen and not errs


def test_saved_layout_is_preserved_until_explicit_arrange_and_reload(gw, br, plate_file):
    pg, prov, by, errs = _open(gw, br, plate_file, (1280, 720))
    a = _new(pg, by['hole.1'], False)
    b = _new(pg, by['edge.x1'], False)
    # 예전 기본 위치와 사용자가 고른 위치를 서버에 준비. 실제 정리 동작은 버튼으로만 수행한다.
    pg.evaluate("""async(ids)=>{const t=window.__gen.W.T;
      const r=await fetch('/physics-api/api/target?project=prj-rv',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'review_layout',project:'prj-rv',id:t.target_id,panels:{[ids[0]]:{x:.01,y:.04,collapsed:true},[ids[1]]:{x:.4,y:.65,collapsed:false}},active:ids[1]})});if(!r.ok)throw Error('fixture layout failed')}""", [a,b])
    pg.reload()
    pg.wait_for_function('window.__gen && window.__gen.W.T && window.__gen.W.T.layout')
    old = pg.evaluate('window.__gen.W.T.layout')
    assert old['panels'][a]['y'] == .04 and old['panels'][b]['y'] == .65
    reviews = pg.evaluate('JSON.stringify(window.__gen.W.T.reviews)')
    pg.click('#grevarrange')
    pg.wait_for_function('(a)=>window.__gen.W.T.layout.panels[a].y===.15', arg=a)
    pg.reload()
    pg.wait_for_function('window.__gen && window.__gen.W.T && window.__gen.W.T.layout')
    new = pg.evaluate('window.__gen.W.T.layout')
    assert new['panels'][a]['y'] == .15 and new['panels'][b]['y'] == .15
    for rid in [a,b]:
        assert {k:v for k,v in old['panels'][rid].items() if k not in ('x','y')} == {k:v for k,v in new['panels'][rid].items() if k not in ('x','y')}
    assert new['active'] == old['active']
    _shot(pg, 'explicit_arrange_reopened_1280.png')
    assert pg.evaluate('JSON.stringify(window.__gen.W.T.reviews)') == reviews
    assert not pg.evaluate('window.__gen.W.T.runs') and not prov.seen and not errs
