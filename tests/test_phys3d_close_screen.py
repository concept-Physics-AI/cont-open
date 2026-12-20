"""첫 화면 마무리: 빈 저장 배지 숨김, 범례 의미(현재·비교·공통 범위), 복원 전후 카메라 동일, 긴 대화 읽기 위치,
1440×960·1366×768·390px × 기본·긴 대화·조건 펼침·저장 오류·충돌 안내(15조합)에서 입력창·보내기·다시 저장·충돌 해결·조건 필드에 실제로 접근되는지.
위치 비교만 하지 않고 각 요소에 스크롤해 들어간 뒤 그 지점의 맨 위 요소가 자기 자신인지 확인하고, Playwright의 실제 조작 가능성 검사(가려짐 포함)도 통과해야 한다.
CONT_SCREEN_MATRIX_OUT 에 경로를 주면 15조합 결과 표를 JSON으로 남긴다. 소프트웨어 렌더러(SwiftShader)에서의 자동 측정이며 실제 GPU 측정이 아니다."""
from __future__ import annotations

from phys_panel import show
import json
import os
import threading

import pytest

from cont.view.phys3d.server import make_server

sync_api = pytest.importorskip("playwright.sync_api")

SIZES = {"1440x960": (1440, 960), "1366x768": (1366, 768), "390x844": (390, 844)}
STATES = ("default", "long_chat", "cond_open", "save_error", "conflict")


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path))
    srv = make_server(0, "close-screen-test")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.fixture()
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
        yield b
        b.close()


def _open(browser, url, w=1440, h=960, need_ready=True):
    pg = browser.new_page(viewport={"width": w, "height": h})
    pg.errs = []
    pg.on("pageerror", lambda e: pg.errs.append(str(e)))
    pg.goto(url)
    if not need_ready:       # 저장 결과가 없는 세션 복원은 '저장 결과 없음' 안내가 장면을 대신하므로 ready가 거짓이다(저장 계약)
        pg.wait_for_function("!!window.__phys", timeout=20000)
        return pg
    try:
        pg.wait_for_function("window.__phys && window.__phys.ready === true", timeout=20000)
    except Exception:
        pytest.skip("이 환경의 브라우저에서 3D 장면을 준비하지 못했다(WebGL 없음)")
    return pg


def _say(pg, text):
    show(pg, "chat")
    show(pg, "chat")
    pg.fill("#chatin", text)
    pg.click("#chatsend")
    pg.wait_for_function("!document.getElementById('chatsend').disabled", timeout=20000)


def _scenario_to_1750(pg):
    _say(pg, "가운데에 2000N을 걸어줘")
    _say(pg, "가운데에 3500N을 걸어줘")
    _say(pg, "이 하중을 반으로 줄여줘")
    idx = pg.evaluate("window.__phys.S.data.geometry.parts.findIndex(q=>q&&q.kind==='load')")
    pg.evaluate(f"(()=>{{const p=window.__phys;p.S.sel={idx};p.V1.selPart={idx};p.V1.dirty=true}})()")
    pg.evaluate("window.__phys.saveSession()")
    pg.wait_for_function("document.getElementById('sessid').dataset.state==='saved'", timeout=10000)


CAM_JS = "(()=>{const p=window.__phys,V=p.V1;return {cam:JSON.parse(JSON.stringify(V.cam)),cw:V.cv.clientWidth,ch:V.cv.clientHeight,scale:p.S.scale,hi:document.getElementById('lghi').textContent,sel:p.S.sel}})()"


def test_empty_save_badge_is_hidden_and_real_state_is_shown(browser, base):
    pg = _open(browser, base + "/?example=beam")
    assert pg.evaluate("getComputedStyle(document.getElementById('sessid')).display") == "none"      # 내용 없는 배지는 보이지 않는다
    _scenario_to_1750(pg)
    assert pg.evaluate("getComputedStyle(document.getElementById('sessid')).display") != "none"
    assert pg.inner_text("#sessid") == "저장됨"
    assert pg.errs == []


def test_legend_says_current_vs_compare_and_common_range_and_suggestion_text(browser, base):
    pg = _open(browser, base + "/?example=beam")
    _scenario_to_1750(pg)
    note = pg.inner_text("#lgnote")
    assert "현재 1750 N" in note and "비교 3500 N" in note and "공통 범위" in note
    assert pg.evaluate("window.__phys.S.scale") == 46 and "0.5185" in pg.inner_text("#lghi")           # 범위를 현재 결과에 맞춰 줄이지 않는다
    sug = pg.eval_on_selector_all("#sugg button", "e=>e.map(x=>x.textContent)")
    assert "하중 변화가 처짐에 미친 영향을 설명해줘" in sug and not any("바뀐 이유" in t for t in sug)
    _say(pg, "하중 변화가 처짐에 미친 영향을 설명해줘")                                                 # 추천 질문이 실제로 처리되는 문장이다
    assert "하중" in pg.inner_text("#msgs") and pg.locator("#msgs .m.e").count() == 0


def test_restore_keeps_saved_camera_scale_legend_and_viewport(browser, base):
    pg = _open(browser, base + "/?example=beam")
    _scenario_to_1750(pg)
    before = pg.evaluate(CAM_JS)
    sid = pg.evaluate("window.__phys.CH.sid")
    pg2 = _open(browser, f"{base}/?session={sid}")
    pg2.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=20000)
    pg2.wait_for_timeout(1200)                                                                      # 맞춤이 덮어쓰는지 보려면 몇 프레임 지나야 한다
    show(pg2, "chat"); pg2.wait_for_timeout(500)
    after = pg2.evaluate(CAM_JS)
    assert after == before, (before, after)                                                         # 카메라·표시 영역 크기·배율·범례·선택이 저장 전과 같다
    assert "선택 없음" not in pg2.inner_text("#msgs") and "중앙 하중" in pg2.inner_text("#intarget") + pg2.inner_text("#selbar")


def test_reading_position_is_kept_when_new_reply_arrives_while_scrolled_up(browser, base):
    pg = _open(browser, base + "/?example=beam")
    pg.evaluate("(()=>{const m=document.getElementById('msgs');for(let i=0;i<60;i++){const d=document.createElement('div');d.className='m a';d.textContent='과거 메시지 '+i;m.appendChild(d)}m.scrollTop=1e9})()")
    held = []
    pg.route("**/api/chat", lambda route: held.append(route))                                       # 응답을 붙잡아 두었다가, 사용자가 위로 올려 읽는 도중에 풀어 준다
    n0 = pg.evaluate("document.getElementById('msgs').children.length")
    show(pg, "chat")
    show(pg, "chat")
    pg.fill("#chatin", "계산해줘 / 최대 처짐은?")
    pg.click("#chatsend")
    pg.wait_for_function("window.__phys && document.getElementById('chatsend').disabled", timeout=5000)
    pg.wait_for_timeout(300)
    assert held
    pg.evaluate("(()=>{const m=document.getElementById('msgs');m.scrollTop=120;m.dispatchEvent(new Event('scroll'))})()")
    held[0].continue_()
    pg.wait_for_function(f"document.getElementById('msgs').children.length>={n0 + 2}", timeout=20000)    # 사용자 메시지 + 응답이 모두 도착
    st = pg.evaluate("(()=>{const m=document.getElementById('msgs');return {top:m.scrollTop,gap:m.scrollHeight-m.scrollTop-m.clientHeight,btn:!document.getElementById('newmsg').hidden}})()")
    assert abs(st["top"] - 120) < 3 and st["gap"] > 100 and st["btn"], st                           # 읽던 위치 유지 + 새 응답 안내
    pg.click("#newmsg")                                                                              # 안내 버튼이 최신 응답을 보여 준다
    near = pg.evaluate("(()=>{const m=document.getElementById('msgs');return m.scrollHeight-m.scrollTop-m.clientHeight})()")
    assert near < 4 and pg.evaluate("document.getElementById('newmsg').hidden")
    last = pg.evaluate("(()=>{const m=document.getElementById('msgs'),l=m.lastElementChild.getBoundingClientRect(),i=document.getElementById('chatin').getBoundingClientRect();return [l.bottom,i.top]})()")
    assert last[0] <= last[1] + 1                                                                   # 최신 응답이 입력창 뒤에 숨지 않는다


def _reach(pg, sel, action="trial"):
    """요소에 스크롤로 도달하는지(맨 위 요소가 자기 자신인지)와 실제 조작 가능성(가려짐 포함)을 구분해 돌려준다."""
    loc = pg.locator(sel).first
    if loc.count() == 0 or not loc.is_visible():
        return "absent"
    before = loc.evaluate("e=>{const r=e.getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight&&r.left>=0&&r.right<=innerWidth}")
    try:
        loc.scroll_into_view_if_needed(timeout=3000)
    except Exception:
        return "unreachable"
    top = loc.evaluate("e=>{const r=e.getBoundingClientRect(),t=document.elementFromPoint(r.left+r.width/2,r.top+Math.min(r.height/2,12));return !!t&&(e===t||e.contains(t)||t.contains(e)&&t.tagName==='LABEL')}")
    if not top:
        return "covered"
    try:
        if action == "fill":
            loc.fill("x", timeout=3000)
            loc.fill("", timeout=3000)
        elif action == "field":                                       # 숫자 칸은 글자를 못 넣으므로 실제 클릭 가능성 + 키보드 초점으로 확인한다
            loc.click(trial=True, timeout=3000)
            loc.focus(timeout=3000)
            if not loc.evaluate("e=>document.activeElement===e"):
                return "covered"
        else:
            loc.click(trial=True, timeout=3000)
    except Exception:
        return "covered"
    return "in_view" if before else "by_scroll"


def _prepare(browser, base, state, w, h):
    if state == "long_chat":
        import urllib.request
        msgs = [{"cls": "u" if i % 2 == 0 else "a", "text": f"긴 대화 {i}번째 문장입니다. 하중과 처짐에 대해 이야기합니다.", "small": ""} for i in range(60)]
        req = urllib.request.Request(base + "/api/session", data=json.dumps({"id": None, "base_revision": 0, "state": {"kind": "beam", "messages": msgs}}).encode(), headers={"Content-Type": "application/json"}, method="POST")
        sid = json.loads(urllib.request.urlopen(req).read())["id"]
        pg = _open(browser, f"{base}/?session={sid}", w, h, need_ready=False)
        pg.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=20000)
        return pg
    pg = _open(browser, base + "/?example=beam", w, h)
    if state == "cond_open":
        pg.evaluate("document.getElementById('condBox').open=true")
    elif state in ("save_error", "conflict"):
        pg.evaluate("window.__phys.CH.holes=[{d:8,x:20,y:20}];window.__phys.saveSession()")
        pg.wait_for_function("document.getElementById('sessid').dataset.state==='saved'", timeout=10000)
        if state == "save_error":
            pg.route("**/api/session", lambda r: r.abort() if r.request.method == "POST" else r.continue_())
        else:
            pg.route("**/api/session", lambda r: r.fulfill(status=409, content_type="application/json", body=json.dumps({"error": "다른 창에서 먼저 저장했습니다."})) if r.request.method == "POST" else r.continue_())
        pg.evaluate("window.__phys.CH.holes=[{d:9,x:30,y:20}];window.__phys.saveSession()")
        pg.wait_for_selector("#saveretry" if state == "save_error" else "#conf_apply", timeout=8000)
    return pg


TARGETS = {
    "default": [("입력창", "#chatin", "fill"), ("보내기", "#chatsend", "trial")],
    "long_chat": [("입력창", "#chatin", "fill"), ("보내기", "#chatsend", "trial"), ("대화 기록", "#msgs", "trial")],
    "cond_open": [("입력창", "#chatin", "fill"), ("보내기", "#chatsend", "trial"), ("조건 필드", "#c_load_n", "field")],
    "save_error": [("입력창", "#chatin", "fill"), ("보내기", "#chatsend", "trial"), ("다시 저장", "#saveretry", "trial")],
    "conflict": [("입력창", "#chatin", "fill"), ("보내기", "#chatsend", "trial"), ("충돌: 내 변경 다시 적용", "#conf_apply", "trial"), ("충돌: 최신 불러오기", "#conf_load", "trial")],
}


def test_fifteen_combinations_all_controls_reachable_not_covered(browser, base):
    rows, bad = [], []
    for sz, (w, h) in SIZES.items():
        for st in STATES:
            pg = _prepare(browser, base, st, w, h)
            res = {name: (show(pg, "cond" if sel == "#c_load_n" else "chat"), _reach(pg, sel, act))[1] for name, sel, act in TARGETS[st]}
            over = pg.evaluate("document.documentElement.scrollWidth>innerWidth+1")                    # 가로 넘침
            if st == "long_chat":
                m = pg.evaluate("(()=>{const m=document.getElementById('msgs');m.scrollTop=1e9;const l=m.lastElementChild.getBoundingClientRect(),i=document.getElementById('chatin').getBoundingClientRect();m.scrollTop=0;const f=m.firstElementChild.getBoundingClientRect(),mb=m.getBoundingClientRect();return {last_above_input:l.bottom<=i.top+1,first_in_box:f.top>=mb.top-1,scrollable:m.scrollHeight>m.clientHeight}})()")
                res["과거·최신 메시지 도달"] = "ok" if m["last_above_input"] and m["first_in_box"] and m["scrollable"] else f"fail:{m}"
            rows.append({"size": sz, "state": st, "horizontal_overflow": over, **res})
            for k, v in res.items():
                if v not in ("in_view", "by_scroll", "ok"):
                    bad.append((sz, st, k, v))
            if over:
                bad.append((sz, st, "가로 넘침", True))
            assert pg.errs == []
            pg.close()
    out = os.environ.get("CONT_SCREEN_MATRIX_OUT")
    if out:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)
    assert not bad, bad


def test_legend_numbers_are_read_from_result_data_and_range_claim_matches_policy(browser, base):
    pg = _open(browser, base + "/?example=beam")
    _say(pg, "가운데에 1200N을 걸어줘")
    _say(pg, "가운데에 2600N을 걸어줘")
    note = pg.inner_text("#lgnote")
    assert "현재 2600 N" in note and "비교 1200 N" in note and "자동으로 줄이지 않음" in note        # 고정 문자열이 아니라 결과 데이터의 하중
    data = pg.evaluate("(()=>{const S=window.__phys.S,m=Math.max(S.data.results.deflection.max_mm,S.prev.results.deflection.max_mm);return {m,hi:parseFloat(document.getElementById('lghi').textContent)}})()")
    assert abs(data["hi"] - data["m"]) / data["m"] < 0.01                                          # 안내문과 실제 범위 정책(현재·비교 중 큰 값)이 같다
    pg.evaluate("window.__phys.S.prev={kind:'heat',results:{}}")
    for t in ("struct", "field"):                                                                 # 보기 탭을 오가며 범례를 다시 그린다
        pg.evaluate(f"document.querySelector('#tabs button[data-tab=\"{t}\"]').click()")
    note2 = pg.evaluate("document.getElementById('lgnote').textContent")
    assert "자동으로 줄이지 않음" not in note2 and "공통 범위" not in note2                        # 범위 정책과 맞지 않는 비교에는 문구를 붙이지 않는다


def test_engine_mode_badge_is_checking_until_known_and_unknown_on_failure(browser, base):
    pg = browser.new_page(viewport={"width": 1440, "height": 960})
    held = []
    pg.route("**/api/info", lambda r: held.append(r))
    pg.goto(base + "/?example=beam")
    pg.wait_for_function("window.__phys && window.__phys.ready === true", timeout=20000)
    assert pg.inner_text("#engmode") == "확인 중"                                                  # 모드를 모르는 동안 '테스트 모드'로 단정하지 않는다
    held[0].continue_()
    pg.wait_for_function("document.getElementById('engmode').textContent==='테스트 모드'", timeout=5000)
    assert pg.evaluate("getComputedStyle(document.getElementById('engmode')).display") != "none"   # 테스트 모드 배지는 숨기지 않는다
    pg2 = browser.new_page(viewport={"width": 1440, "height": 960})
    pg2.route("**/api/info", lambda r: r.abort())
    pg2.goto(base + "/?example=beam")
    pg2.wait_for_function("window.__phys && window.__phys.ready === true", timeout=20000)
    pg2.wait_for_function("document.getElementById('engmode').textContent==='확인 불가'", timeout=5000)


def test_failed_save_state_badge_is_not_hidden(browser, base):
    pg = _open(browser, base + "/?example=beam")
    pg.route("**/api/session*", lambda r: r.abort())
    _say(pg, "가운데에 2000N을 걸어줘")
    pg.evaluate("window.__phys.saveSession()")
    pg.wait_for_function("document.getElementById('sessid').dataset.state==='failed'", timeout=10000)
    assert pg.evaluate("getComputedStyle(document.getElementById('sessid')).display") != "none" and pg.inner_text("#sessid") != ""
