"""한 CAD의 세 위치에 독립 검토 창을 열어 실제 브라우저로 조작한다(PC 1440 · 모바일 390).

- 세 위치(구멍 둘레·하중 끝면·윗면)에서 새 검토 A·B·C → 각 창이 자기 위치·대화·조건·가설을 가진다(계산 호출 없음).
- 3D에서 다른 부위를 눌러도 만든 창의 위치·대화·조건·입력 중 글은 그대로이고, 늦게 온 응답은 원래 창에 들어간다.
- 카메라를 돌리면 연결선이 부위를 따라가고, 창 이동·접기·닫기는 계산을 일으키지 않으며 자료를 지우지 않는다.
- 새로고침하면 검토 대상·대화·창 배치·선택·카메라·입력 중 글이 복원되고 계산 호출은 늘지 않는다.
- 390px에서는 상세를 한 번에 하나만 보이고(A·B·C 칩), 다른 검토 내용은 보존된다.
AI 응답은 테스트 모드, 계산은 실제 구멍 판 계산기다.
"""
from __future__ import annotations

import json
import os
import pathlib
import socket
import threading
import urllib.request

import pytest

from cont.fab.store import render_store
from cont.runtime_gateway import make_gateway
from cont.view.phys3d.page import page as physics_page
from cont.view.phys3d.server import make_server
from cont.view.switcher import with_switcher

sync_api = pytest.importorskip("playwright.sync_api")
gmsh = pytest.importorskip("gmsh")
ARGS = ["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
NAV = {"studio": "/studio", "physics": "/physics", "fab": "/fab", "home": "/"}
EVID = os.environ.get("CONT_EVIDENCE_DIR")


class _Prov:
    name, model = "test-mode", "t"

    def __init__(self):
        self.rel = threading.Event()
        self.entered = threading.Event()
        self.seen = []

    def complete(self, messages, **opts):
        from cont_models.llm import LLMResponse
        self.seen.append(messages[-1].content)
        if "HOLD" in messages[-1].content:
            self.entered.set()
            assert self.rel.wait(60)
        return LLMResponse(text="테스트용 응답: " + messages[-1].content[:24], provider="test", model="t")


@pytest.fixture()
def plate_file(tmp_path):
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("p")
        box = gmsh.model.occ.addBox(0, 0, 0, 120, 60, 4)
        c = gmsh.model.occ.addCylinder(40, 30, -1, 0, 0, 6, 8)
        gmsh.model.occ.cut([(3, box)], [(3, c)])
        gmsh.model.occ.synchronize()
        f = tmp_path / "hole_plate.step"
        gmsh.write(str(f))
    finally:
        gmsh.finalize()
    return f


@pytest.fixture()
def gw(tmp_path, monkeypatch):
    import test_fab_workspace_ui as T
    root = T._mk_root(tmp_path / "assets")
    monkeypatch.setenv("CONT_ASSETS_DIR", str(root))
    monkeypatch.setenv("CONT_CONNECTED_TOOLS", ",".join(T.CONN))
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "phys"))
    for k, v in (("CONT_STUDIO_URL", "/studio"), ("CONT_PHYSICS_URL", "/physics"), ("CONT_FAB_URL", "/fab"), ("CONT_HOME_URL", "/")):
        monkeypatch.setenv(k, v)
    prov = _Prov()
    phys = make_server(0, "review-flow", prov)
    threading.Thread(target=phys.serve_forever, daemon=True).start()
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    pages = {"/fab": render_store(T.catalog()).encode(), "/physics": with_switcher(physics_page("/physics-api", "review-flow"), "physics", NAV, "server").encode()}
    pages["/physics/"] = pages["/physics"]
    srv = make_gateway(port, {"physics": phys.server_address[1], "fab": phys.server_address[1], "studio": phys.server_address[1]}, pages, f"http://127.0.0.1:{port}")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{port}", prov
    finally:
        prov.rel.set()
        srv.shutdown(); srv.server_close(); phys.shutdown(); phys.server_close()


@pytest.fixture()
def br():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
        yield b
        b.close()


def _shot(pg, name):
    if EVID:
        d = pathlib.Path(EVID)
        d.mkdir(parents=True, exist_ok=True)
        pg.screenshot(path=str(d / name))


def _open(gw, br, plate_file, vp):
    url, prov = gw
    pg = br.new_page(viewport={"width": vp[0], "height": vp[1]})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(url + "/physics?project=prj-rv")
    pg.wait_for_selector("#gentry:not([hidden])", timeout=20000)
    pg.set_input_files("#ent_file", str(plate_file))
    pg.wait_for_selector("#gws:not([hidden])", timeout=60000)
    pg.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.solver.supported === true", timeout=30000)
    refs = pg.evaluate("window.__gen.W.T.solver.refs")
    by = {v: int(k) for k, v in refs.items()}
    return pg, prov, by, errs


def _new(pg, part, mobile, float_win=True):
    """새 검토를 만든다. PC 기본은 오른쪽 고정이므로, 장면 위 독립 창이 필요한 시험은 float_win=True(기본)로 사용자가 누르는 '창으로 펼치기'를 실제로 누른다.
    float_win=False면 기본 고정 상태 그대로 둔다(모바일은 항상 고정)."""
    pg.evaluate("id=>window.__gen.select(id)", part)
    if mobile:
        pg.evaluate("()=>{const b=document.querySelector('#gseg button[data-aux=rev]');if(b&&b.getAttribute('aria-pressed')!=='true')b.click()}")
    n0 = pg.evaluate("window.__gen.W.T.reviews.length")
    pg.click("#grevnew")
    pg.wait_for_function("n=>window.__gen.W.T.reviews.length===n+1", arg=n0, timeout=20000)
    rid = pg.evaluate("window.__gen.W.T.reviews.at(-1).review_id")
    if float_win and not mobile:
        pg.wait_for_selector("#grfloat:not([hidden])", timeout=10000)
        pg.click("#grfloat")
        pg.wait_for_selector(f".grw[data-review='{rid}']", timeout=10000)
        pg.wait_for_function("(r)=>window.__gen.W.T.layout.panels[r].floating===true", arg=rid, timeout=10000)
    return rid


def _tab(pg, root, name):
    """검토 창의 네 메뉴(대화·조건·가설·근거·결과) 중 하나를 연다. 화면만 바뀌며 서버 호출은 없다."""
    if root.startswith(".grw[data-review='") and not pg.is_visible(f"{root} .grbody"):                   # 요약 줄로 접힌 창은 칩으로 가져와 펼친 뒤 쓴다(사용자와 같은 경로)
        pg.click(f".grchip[data-review='{root.split(chr(39))[1]}']")
        pg.wait_for_selector(f"{root} .grbody", state="visible", timeout=10000)
    pg.click(f"{root} [data-act=tab][data-tab={name}]")


def _runs(pg):
    return pg.evaluate("fetch('/physics-api/api/target?id='+window.__gen.W.T.target_id+'&project=prj-rv').then(r=>r.json()).then(j=>j.runs.length)")


def test_pc_three_independent_windows_pin_late_reply_camera_layout_close_reload(gw, br, plate_file):
    pg, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    a = _new(pg, by["hole.1"], False)
    b = _new(pg, by["edge.x1"], False)
    c = _new(pg, by["top"], False)
    pg.wait_for_function("document.querySelectorAll('.grw').length===3")
    assert pg.evaluate("[...document.querySelectorAll('.grw .grb')].map(e=>e.textContent)") == ["A", "B", "C"]
    pg.wait_for_function("document.querySelectorAll('#grevlines g[data-review]').length===3", timeout=10000)
    assert _runs(pg) == 0                                                                  # 세 검토를 만들어도 계산하지 않았다
    for rid, part in ((a, "hole.1"), (b, "edge.x1"), (c, "top")):
        assert pg.evaluate("r=>window.__gen.W.T.reviews.find(x=>x.review_id===r).selection.part_id", rid) == by[part]
    wa = f".grw[data-review='{a}']"
    wb = f".grw[data-review='{b}']"
    wc = f".grw[data-review='{c}']"
    # A: 조건 입력 + 저장, 입력 중인 글(보내기 전)
    _tab(pg, wa, 'cond')
    pg.select_option(f"{wa} [data-k=mat]", "steel")
    _tab(pg, wa, 'cond')
    pg.fill(f"{wa} [data-k=load]", "5000")
    _tab(pg, wa, 'cond')
    pg.select_option(f"{wa} [data-k=face]", "edge.x1")
    _tab(pg, wa, 'cond')
    pg.click(f"{wa} [data-act=savecond]")
    pg.wait_for_function("r=>window.__gen.W.T.reviews.find(x=>x.review_id===r).conditions!==null", arg=a)
    _tab(pg, wc, 'chat')
    pg.fill(f"{wc} textarea.grin", "C에 쓰던 글(보내지 않음)")
    # A 고정 상태에서 3D의 다른 부위를 눌러도(활성 선택 변경) A·B·C는 그대로
    pg.evaluate("id=>window.__gen.select(id)", by["bottom"])
    assert pg.evaluate("window.__gen.W.sel") == by["bottom"]
    assert pg.evaluate("r=>window.__gen.W.T.reviews.find(x=>x.review_id===r).selection.part_id", a) == by["hole.1"]
    _tab(pg, wa, 'cond')
    _tab(pg, wc, 'cond')
    _tab(pg, wa, 'chat')
    _tab(pg, wc, 'chat')
    assert pg.input_value(f"{wa} [data-k=load]") == "5000" and pg.input_value(f"{wc} textarea.grin") == "C에 쓰던 글(보내지 않음)"
    # A에 질문(응답 보류) → 응답 대기 중 B에 질문 → B 응답이 먼저 → A 응답이 나중에 와도 A 창으로
    _tab(pg, wa, 'chat')
    pg.fill(f"{wa} textarea.grin", "HOLD 구멍 둘레는?")
    _tab(pg, wa, 'chat')
    pg.click(f"{wa} [data-act=send]")
    assert prov.entered.wait(30)
    _tab(pg, wb, 'chat')
    pg.fill(f"{wb} textarea.grin", "하중면 경계는?")
    _tab(pg, wb, 'chat')
    pg.click(f"{wb} [data-act=send]")
    _tab(pg, wb, 'chat')
    pg.wait_for_selector(f"{wb} .grthread .a", timeout=30000)
    _tab(pg, wb, 'chat')
    assert "하중면 경계는?" in pg.inner_text(f"{wb} .grthread") and "구멍 둘레는?" not in pg.inner_text(f"{wb} .grthread")
    _tab(pg, wa, 'chat')
    assert pg.is_visible(f"{wa} .grwait")                                                  # A는 아직 답을 기다린다
    prov.rel.set()
    _tab(pg, wa, 'chat')
    pg.wait_for_selector(f"{wa} .grthread .a", timeout=30000)
    _tab(pg, wa, 'chat')
    assert "구멍 둘레는?" in pg.inner_text(f"{wa} .grthread") and "하중면 경계는?" not in pg.inner_text(f"{wa} .grthread")
    _tab(pg, wc, 'chat')
    assert pg.inner_text(f"{wc} .grthread").count("테스트용 응답") == 0                     # C에는 아무것도 섞이지 않았다
    # A 가설 + 근거
    _tab(pg, wa, 'hyp')
    pg.fill(f"{wa} [data-k=hclaim]", "구멍 가장자리에서 응력이 집중된다")
    _tab(pg, wa, 'hyp')
    pg.click(f"{wa} [data-act=addhyp]")
    _tab(pg, wa, 'hyp')
    pg.wait_for_selector(f"{wa} .grhyp")
    _tab(pg, wa, 'hyp')
    pg.fill(f"{wa} .grhyp [data-k=etext]", "계산 전 관찰: 구멍 주변 변형 집중")
    _tab(pg, wa, 'hyp')
    pg.click(f"{wa} .grhyp [data-act=addev]")
    _tab(pg, wa, 'hyp')
    pg.wait_for_selector(f"{wa} .grhyp .grev li")
    _tab(pg, wa, 'hyp')
    assert "검토 중" in pg.inner_text(f"{wa} .grhyp") and pg.evaluate("r=>window.__gen.W.T.reviews.find(x=>x.review_id===r).hypotheses.length", b) == 0
    # 키보드 대안: 창 머리글에서 화살표 키로 옮긴다(끌기 없이), 계산 호출 없음
    pg.focus(f"{wa} .grwh")
    ya0 = pg.evaluate("a=>window.__gen.W.T.layout.panels[a].y", a)
    pg.keyboard.press("ArrowDown")
    pg.wait_for_function("(v)=>window.__gen.W.T.layout.panels[v[0]].y>v[1]", arg=[a, ya0])
    assert _runs(pg) == 0
    # 카메라를 돌리면 연결선이 따라간다
    x0 = pg.evaluate("document.querySelector(\"#grevlines g[data-review='%s'] circle\").getAttribute('cx')" % a)
    pg.evaluate("window.__gen.W.V.cam.az += 0.7; window.__gen.W.V.dirty = true")
    pg.wait_for_function("(a)=>document.querySelector(\"#grevlines g[data-review='\"+a[0]+\"'] circle\").getAttribute('cx')!==a[1]", arg=[a, x0], timeout=10000)
    # 창 이동(끌기) · 접기 · 닫기: 계산·자료 변화 없음
    hd = pg.locator(f"{wc} .grwh")
    box = hd.bounding_box()
    pg.mouse.move(box["x"] + 60, box["y"] + 10); pg.mouse.down(); pg.mouse.move(box["x"] + 200, box["y"] + 90, steps=6); pg.mouse.up()
    pg.wait_for_function("(c)=>{const p=window.__gen.W.T.layout.panels[c];return p&&p.x>0.1}", arg=c, timeout=10000)
    pos_c = pg.evaluate("(s)=>{const e=document.querySelector(s);return [e.offsetLeft,e.offsetTop]}", wc)
    pg.click(f".grchip[data-review='{b}']")                                                              # B를 활성으로 가져와 펼친 뒤
    pg.wait_for_selector(f"{wb} .grbody", state="visible", timeout=10000)
    pg.click(f"{wb} [data-act=collapse]")                                                                # 직접 접는다
    pg.wait_for_function("b=>window.__gen.W.T.layout.panels[b].collapsed===true", arg=b)
    assert not pg.is_visible(f"{wb} .grbody")
    pg.click(f"{wb} [data-act=close]")
    pg.wait_for_function("b=>document.querySelector(\".grw[data-review='\"+b+\"']\")===null", arg=b)
    assert pg.evaluate("window.__gen.W.T.reviews.length") == 3 and "닫힘" in pg.inner_text(f".grchip[data-review='{b}']")        # 닫아도 검토는 있다
    assert _runs(pg) == 0
    _shot(pg, "review_pc_three_windows.png")
    # 다시 열면 대화가 그대로
    pg.click(f".grtog[data-review='{b}']")
    pg.wait_for_selector(wb)
    assert "하중면 경계는?" in pg.inner_text(f"{wb} .grthread")
    # A 계산(명시 요청) → 같은 창에서 상태·결과
    _tab(pg, wa, 'cond')
    pg.click(f"{wa} [data-act=calc]")
    _tab(pg, wa, 'res')
    pg.wait_for_selector(f"{wa} .grrun[data-state=done]", timeout=120000)
    _tab(pg, wa, 'res')
    assert "현재 조건과 같은 입력" in pg.inner_text(f"{wa} .grrun") and _runs(pg) == 1
    pg.evaluate("window.__gen.W.V.cam.el = 0.35; window.__gen.W.V.dirty = true")
    pg.wait_for_timeout(900)
    _tab(pg, wc, 'chat')
    draft_c = pg.input_value(f"{wc} textarea.grin")
    # 새로고침: 대상·대화·배치·선택·카메라·글이 복원되고 계산 호출은 늘지 않는다
    pg.reload()
    pg.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.V && window.__gen.W.T.reviews.length===3", timeout=30000)
    pg.wait_for_function("document.querySelectorAll('.grw').length===3", timeout=20000)
    assert _runs(pg) == 1
    assert pg.evaluate("window.__gen.W.sel") == by["bottom"]
    assert pg.evaluate("window.__gen.W.V.cam.el") == pytest.approx(0.35, abs=1e-6)
    _tab(pg, wc, 'chat')
    assert pg.input_value(f"{wc} textarea.grin") == draft_c == "C에 쓰던 글(보내지 않음)"
    _tab(pg, wa, 'chat')
    _tab(pg, wa, 'hyp')
    assert "구멍 둘레는?" in pg.inner_text(f"{wa} .grthread") and "구멍 가장자리에서 응력이 집중된다" in pg.inner_text(f"{wa} .grhyp")
    pos_c2 = pg.evaluate("(s)=>{const e=document.querySelector(s);return [e.offsetLeft,e.offsetTop]}", wc)
    assert abs(pos_c2[0] - pos_c[0]) <= 3 and abs(pos_c2[1] - pos_c[1]) <= 3
    assert pg.evaluate("r=>window.__gen.W.T.reviews.find(x=>x.review_id===r).selection.geometry_sha256", a) == pg.evaluate("window.__gen.W.T.source.sha256")
    _shot(pg, "review_pc_restored.png")
    assert errs == []


def test_mobile_390_one_detail_at_a_time_with_chips_and_preserved_others(gw, br, plate_file):
    pg, prov, by, errs = _open(gw, br, plate_file, (390, 844))
    a = _new(pg, by["hole.1"], True)
    b = _new(pg, by["edge.x1"], True)
    assert pg.evaluate("document.querySelectorAll('.grw').length") == 0                       # 모바일에는 떠 있는 창이 없다
    chips = pg.evaluate("[...document.querySelectorAll('.grchip')].map(e=>e.dataset.review)")
    assert chips == [a, b]
    pg.click(f".grchip[data-review='{a}']")
    pg.wait_for_function("a=>document.getElementById('grevdetail').dataset.review===a", arg=a)
    _tab(pg, '#grevdetail', 'chat')
    pg.fill("#grevdetail textarea.grin", "A 위치 질문(모바일)")
    _tab(pg, '#grevdetail', 'chat')
    pg.click("#grevdetail [data-act=send]")
    _tab(pg, '#grevdetail', 'chat')
    pg.wait_for_selector("#grevdetail .grthread .a", timeout=30000)
    pg.click(f".grchip[data-review='{b}']")
    pg.wait_for_function("b=>document.getElementById('grevdetail').dataset.review===b", arg=b)
    assert "A 위치 질문" not in pg.inner_text("#grevdetail")                                   # 한 번에 하나만, B는 A의 대화가 없다
    _tab(pg, '#grevdetail', 'chat')
    pg.fill("#grevdetail textarea.grin", "B에 쓰는 중")
    _tab(pg, '#grevdetail', 'chat')
    # 칩을 누른 직후 늦게 도착하는 배치 응답이 상세 창을 한 번 다시 그린다(입력 글·초점은 유지됨, 별도 시험으로 확인). Playwright의 '안정될 때까지 기다리기' 동작은
    # 그 사이 요소가 바뀌면 실패하므로(CI 1회·로컬 10회 중 3회) 화면 안 위치는 한 번의 페이지 내 계산으로 얻는다.
    _tab(pg, '#grevdetail', 'chat')
    ta = pg.evaluate("(()=>{const t=document.querySelector('#grevdetail textarea.grin');t.scrollIntoView({block:'nearest'});const r=t.getBoundingClientRect();return {y:r.top,height:r.height}})()")
    assert ta["y"] >= 0 and ta["y"] + ta["height"] <= 844 - 40                                  # 입력 칸이 화면 안(아래 탭 줄 위)에 있다
    pg.click(f".grchip[data-review='{a}']")
    pg.wait_for_function("a=>document.getElementById('grevdetail').dataset.review===a", arg=a)
    assert "A 위치 질문" in pg.inner_text("#grevdetail")
    pg.click(f".grchip[data-review='{b}']")
    pg.wait_for_function("b=>document.getElementById('grevdetail').dataset.review===b", arg=b)
    _tab(pg, '#grevdetail', 'chat')
    assert pg.input_value("#grevdetail textarea.grin") == "B에 쓰는 중"                         # 다른 검토로 갔다 와도 입력 중인 글이 보존
    _shot(pg, "review_390.png")
    pg.reload()
    pg.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===2", timeout=30000)
    assert pg.evaluate("window.__gen.W.T.reviews.map(r=>r.review_id)") == [a, b]
    assert errs == []
