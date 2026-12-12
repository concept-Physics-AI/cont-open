"""하중 칸에 실제 키보드로 입력한다(값을 한꺼번에 넣는 fill과 따로 둔다).
관측된 오동작: 따로 보이는 초안이 있을 때 전체 선택 뒤 3→4→0→0을 치면 4003이 된다(첫 글자 뒤 다시 그리기에서 캐럿이 맨 앞으로 감)."""
import pytest

from test_physics_review_flow import _new, _open, _tab, br, gw, plate_file  # noqa: F401
from test_physics_review_other_draft import _parked, _reopen, _viewing, _server, Writes

pytestmark = pytest.mark.browser
TRACE = """(s)=>{window.__k=[];const sel=s+' [data-k=load]';let node=document.querySelector(sel);
 const rec=(t,e)=>{const n=document.querySelector(sel),a=document.activeElement;window.__k.push({t:t,key:e&&e.key||'',v:n&&n.value,same:n===node,active:a===n?'load':(a&&(a.dataset.act||a.dataset.k||a.tagName))||null,caret:n?[n.selectionStart,n.selectionEnd]:null});node=n};
 for(const t of ['keydown','input','change','keyup','focusout','focusin'])document.addEventListener(t,e=>{if(t.startsWith('focus')||e.target.matches&&e.target.matches('[data-k=load]')||t==='keydown')rec(t,e)},true)}"""


def _type(x, w1, keys):
    x.click(f"{w1} [data-k=load]")
    x.keyboard.press("Control+A")
    x.evaluate(TRACE, w1)
    for k in keys:
        x.keyboard.press(k)
        x.wait_for_timeout(120)
    return x.input_value(f"{w1} [data-k=load]")


def _first_bad(x):
    log = x.evaluate("window.__k")
    for i, e in enumerate(log):
        if e["t"] == "keyup" and (not e["same"] or e["active"] != "load" or (e["caret"] and e["caret"][0] != len(e["v"] or ""))):
            return log[max(0, i - 4):i + 1]
    return None


@pytest.mark.parametrize("state", ["none", "card_closed", "card_closed_reopened", "card_open"])
def test_typing_3_4_0_0_with_real_keys_gives_3400(gw, br, plate_file, state):
    ctx2 = None
    if state == "none":
        x, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
        r1 = _new(x, by["hole.1"], False)
        w1 = f".grw[data-review='{r1}']"
        _tab(x, w1, "cond")
    elif state.startswith("card_closed"):
        x, y, ctx2, r1, r2, w1, errs = _parked(gw, br, plate_file)
        if state.endswith("reopened"):
            _reopen(x, w1)
    else:
        x, y, ctx2, r1, r2, w1, errs = _viewing(gw, br, plate_file)
    try:
        got = _type(x, w1, "3400")
        print("TYPING", state, got, "first_bad:", _first_bad(x))
        assert got == "3400", (got, _first_bad(x))
        x.keyboard.press("ArrowLeft"); x.keyboard.press("ArrowLeft"); x.keyboard.press("9"); x.wait_for_timeout(150)      # 중간 삽입
        assert x.input_value(f"{w1} [data-k=load]") == "34900"
        x.keyboard.press("Backspace"); x.wait_for_timeout(150)
        assert x.input_value(f"{w1} [data-k=load]") == "3400"
        x.keyboard.press("End"); x.keyboard.press("Backspace"); x.keyboard.press("5"); x.wait_for_timeout(150)
        assert x.input_value(f"{w1} [data-k=load]") == "3405"
        x.keyboard.press("Control+A"); x.evaluate("navigator.clipboard&&0"); x.keyboard.insert_text("3400"); x.wait_for_timeout(150)   # 붙여넣기에 해당(한 번의 input)
        x.keyboard.press("1"); x.wait_for_timeout(900)
        assert x.input_value(f"{w1} [data-k=load]") == "34001"
        assert x.evaluate("document.activeElement.dataset.k") == "load" and not errs
    finally:
        if ctx2:
            ctx2.close()


def test_a_redraw_between_keystrokes_keeps_the_caret_and_the_same_input(gw, br, plate_file):
    """입력 도중 다른 이유(다른 창의 변경 조회 등)로 본문이 다시 그려져도 치던 칸은 같은 요소·같은 캐럿으로 이어진다."""
    x, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    r1 = _new(x, by["hole.1"], False)
    w1 = f".grw[data-review='{r1}']"
    _tab(x, w1, "cond")
    x.click(f"{w1} [data-k=load]"); x.keyboard.press("Control+A")
    x.evaluate("(s)=>{window.__n0=document.querySelector(s+' [data-k=load]')}", w1)
    for k in "3400":
        x.keyboard.press(k)
        x.evaluate("()=>{const R=window.__gen.RV;for(const k in R.sig)R.sig[k]='';window.__gen.paint()}")      # 글자마다 전체 다시 그리기를 강제
        x.wait_for_timeout(80)
    assert x.input_value(f"{w1} [data-k=load]") == "3400"
    assert x.evaluate("(s)=>document.querySelector(s+' [data-k=load]')===window.__n0&&document.activeElement===window.__n0", w1)
    x.keyboard.press("ArrowLeft"); x.keyboard.press("7")
    x.evaluate("()=>{const R=window.__gen.RV;for(const k in R.sig)R.sig[k]='';window.__gen.paint()}")
    x.keyboard.press("8"); x.wait_for_timeout(150)
    assert x.input_value(f"{w1} [data-k=load]") == "340780" and not errs
    x.fill(f"{w1} [data-k=load]", "3400")                                                      # 값을 한꺼번에 넣는 경로(fill)는 따로 확인
    assert x.input_value(f"{w1} [data-k=load]") == "3400"


def _reload_and_wait(x):
    """검토 데이터 재조회(window.__gen.reload)를 보내고 응답이 적용될 때까지 기다린다."""
    with x.expect_response(lambda r: r.request.method == "GET" and "/api/target" in r.url, timeout=15000):
        x.evaluate("()=>{window.__gen.reload()}")
    x.wait_for_timeout(500)


@pytest.mark.parametrize("split", ["34|00", "3|400", "3400|"])
def test_in02_review_data_refresh_between_real_keystrokes_keeps_3400_on_screen_and_in_the_server_draft(gw, br, plate_file, split):
    """카드 없음 + 실제 키 입력 사이에 검토 데이터 재조회와 응답 적용이 끼어든다. 화면과 마지막 서버 초안이 모두 3400, 저장 조건·개정 불변, 조건 저장·계산 0."""
    from test_physics_review_other_draft import Writes, _server
    x, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    r1 = _new(x, by["hole.1"], False)
    w1 = f".grw[data-review='{r1}']"
    _tab(x, w1, "cond")
    d0, saved0, rev0, *_ = _server(x, r1)
    wr = Writes(x)
    x.click(f"{w1} [data-k=load]"); x.keyboard.press("Control+A")
    first, second = split.split("|")
    t = []
    for k in first:
        x.keyboard.press(k); x.wait_for_timeout(100)
    t.append(("after_first", x.input_value(f"{w1} [data-k=load]")))
    _reload_and_wait(x)
    t.append(("after_reload", x.input_value(f"{w1} [data-k=load]"), x.evaluate("document.activeElement.dataset.k")))
    for k in second:
        x.keyboard.press(k); x.wait_for_timeout(100)
    x.wait_for_timeout(2500)                                                                         # 정상 자동 보관 완료
    d1, saved1, rev1, *_ = _server(x, r1)
    shown = x.input_value(f"{w1} [data-k=load]")
    print("IN02", split, t, "final screen", shown, "server draft", (d1 or {}).get("value", {}), "rev", (d1 or {}).get("rev"), "saved", saved0, saved1, "cond_rev", rev0, rev1, "writes", wr.count())
    assert shown == "3400" and (saved1, rev1) == (saved0, rev0), (shown, saved1, rev1)
    assert str(((d1 or {}).get("value") or {}).get("load")) in ("3400", "3400.0"), d1
    c = wr.count()
    assert not any(k in c for k in ("save_conditions", "run", "compute")) and not errs, c


@pytest.mark.parametrize("timing", ["reload_right_after_key", "reload_while_autosave_in_flight", "reload_after_autosave_done"])
@pytest.mark.parametrize("split", ["34|00", "3|400"])
def test_in02_with_a_saved_condition_and_overlapping_refresh(gw, br, plate_file, split, timing):
    """저장된 조건 3000(개정 있음)에서 실제 키 입력 + 검토 데이터 재조회가 겹친다(검토창이 서버 초안 4003을 남긴 구성). 화면·서버 초안 3400, 저장 조건·개정 불변."""
    from test_physics_review_other_draft import Writes, _server, _pair
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)       # 저장 조건 3000(개정 있음)이 준비된 검토. Y 창은 쓰지 않는다
    _tab(x, w1, "cond")
    x.wait_for_timeout(800)
    d0, saved0, rev0, *_ = _server(x, r1)
    wr = Writes(x)
    held, hold = [], {"on": True}
    if timing == "reload_while_autosave_in_flight":
        def h(route):
            if hold["on"] and route.request.method == "POST" and '"review_draft"' in (route.request.post_data or ""):
                held.append(route)
            else:
                route.continue_()
        x.route(lambda u: "/api/target" in u, h)
    x.click(f"{w1} [data-k=load]"); x.keyboard.press("Control+A")
    first, second = split.split("|")
    for k in first:
        x.keyboard.press(k)
    if timing == "reload_after_autosave_done":
        x.wait_for_timeout(1800)
    elif timing == "reload_while_autosave_in_flight":
        for _ in range(80):
            if held:
                break
            x.wait_for_timeout(50)
    _reload_and_wait(x)
    if held:
        hold["on"] = False                                                                           # 이후 요청은 그대로 보낸다
        for r in held:
            r.continue_()
        x.wait_for_timeout(500)
    mid = x.input_value(f"{w1} [data-k=load]")
    for k in second:
        x.keyboard.press(k); x.wait_for_timeout(60)
    x.wait_for_timeout(2500)
    d1, saved1, rev1, *_ = _server(x, r1)
    shown = x.input_value(f"{w1} [data-k=load]")
    print("IN02S", split, timing, "mid", mid, "final screen", shown, "server draft", ((d1 or {}).get("value") or {}).get("load"), "rev", (d1 or {}).get("rev"), "saved", saved0, saved1, "cond_rev", rev0, rev1, "writes", wr.count())
    assert shown == "3400" and (saved1, rev1) == (saved0, rev0), (shown, saved1, rev1)
    assert str(((d1 or {}).get("value") or {}).get("load")) in ("3400", "3400.0"), d1
    assert not errs


@pytest.mark.parametrize("when", ["f5_before_autosave", "f5_after_autosave_200"])
def test_in02_full_page_reload_between_real_keystrokes(gw, br, plate_file, when):
    """브라우저 전체 새로고침(F5)은 검토 조회 응답 갱신과 다르다. 자동 보관 전/후에 F5를 누르고 이어서 입력한다(캐럿은 칸을 눌러 끝으로 보낸다).
    경계: 새로고침으로 사라지는 입력(보관 전)은 서버·화면에 없고, 보관된 입력은 서버 초안으로 되살아난다. 어느 쪽도 저장 조건·개정은 그대로이고 값이 섞이지 않는다."""
    from test_physics_review_other_draft import Writes, _server, _pair, _reopen
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    _tab(x, w1, "cond")
    x.wait_for_timeout(800)
    d0, saved0, rev0, *_ = _server(x, r1)
    x.click(f"{w1} [data-k=load]"); x.keyboard.press("Control+A")
    for k in "34":
        x.keyboard.press(k)
    if when == "f5_after_autosave_200":
        x.wait_for_timeout(1800)
    mid_server = _server(x, r1)[0]
    _reopen(x, w1)
    after_f5 = x.input_value(f"{w1} [data-k=load]")
    d1 = _server(x, r1)[0]
    x.click(f"{w1} [data-k=load]"); x.keyboard.press("End")
    for k in "00":
        x.keyboard.press(k); x.wait_for_timeout(80)
    x.wait_for_timeout(2500)
    d2, saved2, rev2, *_ = _server(x, r1)
    shown = x.input_value(f"{w1} [data-k=load]")
    print("F5", when, "server_before_f5", ((mid_server or {}).get("value") or {}).get("load"), "after_f5 screen", after_f5, "server_after_f5", ((d1 or {}).get("value") or {}).get("load"), "-> typed 00 at end -> screen", shown, "server", ((d2 or {}).get("value") or {}).get("load"), "saved", saved0, saved2, "cond_rev", rev0, rev2)
    assert (saved2, rev2) == (saved0, rev0) and not errs
    if when == "f5_before_autosave":                  # 보관 전 입력(34)은 새로고침으로 사라지고 저장값 3000으로 돌아온다. 그 끝에 00을 치면 300000이다(화면=서버 초안, 섞이지 않음)
        assert (mid_server, after_f5, d1, shown, ((d2 or {}).get("value") or {}).get("load")) == (None, "3000", None, "300000", "300000")
    else:                                             # 보관(200)된 입력은 새로고침 뒤에도 서버 초안으로 되살아나고 이어 치면 3400이다
        assert (((mid_server or {}).get("value") or {}).get("load"), after_f5, shown, ((d2 or {}).get("value") or {}).get("load")) == ("34", "34", "3400", "3400")
    ctx2.close()
