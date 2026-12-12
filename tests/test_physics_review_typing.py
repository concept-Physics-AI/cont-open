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
