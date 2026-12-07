"""보가 아닌 지원 CAD(구멍 판 STEP)의 한 흐름을 실제 브라우저로: 열기 → 부위·면 선택 → 재료·하중 입력 → 실제 계산 → 결과를 같은 장면에 색으로 → 조건 변경·비교 →
새로고침 복원 → FAB 왕복(대상·결과·개정·입력 지문 확인) → 오래된 결과 거절. PC(1440)와 390px에서 같은 흐름을 본다.
계산은 실제 구멍 판 계산기(Gmsh+scikit-fem)이다. AI 응답은 테스트 모드다."""
from __future__ import annotations

import base64
import io
import json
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


class _Prov:
    name, model = "test-mode", "t"

    def complete(self, messages, **opts):
        from cont_models.llm import LLMResponse
        return LLMResponse(text="테스트용 응답", provider="test", model="t")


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
        monkeypatch.setenv(k, v)                                                    # 게이트웨이가 정하는 한 출처 주소(runtime_gateway와 같다)
    phys = make_server(0, "flow-test", _Prov())
    threading.Thread(target=phys.serve_forever, daemon=True).start()
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    pages = {"/fab": render_store(T.catalog()).encode(),
             "/physics": with_switcher(physics_page("/physics-api", "flow-test"), "physics", NAV, "server").encode()}
    pages["/physics/"] = pages["/physics"]
    srv = make_gateway(port, {"physics": phys.server_address[1], "fab": phys.server_address[1], "studio": phys.server_address[1]}, pages, f"http://127.0.0.1:{port}")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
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


def _api(gw, path, body=None):
    req = urllib.request.Request(gw + "/physics-api" + path, data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"_status": e.code, **json.loads(e.read())}


def _shot(pg):
    from PIL import Image
    return Image.open(io.BytesIO(pg.locator("#gcv").screenshot())).convert("RGB")


def _scene_changed_and_scaled(before, after):
    """계산 전후 같은 장면의 화면을 비교한다: 많은 픽셀이 바뀌었고, 눈금(viridis)의 연두·노랑 끝 색이 구멍 가장자리에 나타났다."""
    diff = yellow = 0
    for x in range(0, after.width, 2):
        for y in range(0, after.height, 2):
            a, b = after.getpixel((x, y)), before.getpixel((x, y))
            if sum(abs(p - q) for p, q in zip(a, b)) > 60:
                diff += 1
            if a[0] > 150 and a[1] > 180 and a[2] < 120:
                yellow += 1
    return diff, yellow


def _aux(pg, name, mobile):
    if mobile:
        pg.evaluate("n=>{const b=document.querySelector('#gseg button[data-aux='+n+']');if(b&&b.getAttribute('aria-pressed')!=='true')b.click()}", name)


@pytest.mark.parametrize("vp,mobile", [((1440, 900), False), ((390, 844), True)])
def test_plate_step_flow_open_select_condition_calc_change_compare_restore_roundtrip(gw, br, plate_file, vp, mobile):
    pg = br.new_page(viewport={"width": vp[0], "height": vp[1]})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(gw + "/physics?project=prj-flow")
    pg.wait_for_selector("#gentry:not([hidden])", timeout=20000)
    pg.set_input_files("#ent_file", str(plate_file))
    pg.wait_for_selector("#gws:not([hidden])", timeout=60000)
    pg.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.solver.supported === true", timeout=30000)
    tid = pg.evaluate("window.__gen.W.T.target_id")
    assert "target=" + tid in pg.url
    T = pg.evaluate("window.__gen.W.T")
    refs = T["solver"]["refs"]
    end_x1 = next(int(k) for k, v in refs.items() if v == "edge.x1")
    # 부위(면) 선택: 트리에서 하중 면을 고른다
    _aux(pg, "tree", mobile)
    pg.click(f"#gtreebody button[data-part='{end_x1}']")
    assert pg.evaluate("window.__gen.W.sel") == end_x1 and "끝면 x1" in pg.inner_text("#gwho")
    # 재료·하중·면 입력
    _aux(pg, "cond", mobile)
    assert "구멍" in pg.inner_text("#grange") and "STL" in pg.inner_text("#grange")                        # 지원 범위가 화면에 있다
    pg.select_option("#gmat", "steel")
    pg.fill("#gload", "5000")
    pg.click("#gsetface")
    assert pg.input_value("#gface") == "edge.x1"
    before = _shot(pg)
    pg.click("#gcalc")
    pg.wait_for_selector("#gresult[data-state=current]", state="attached", timeout=120000)
    a_id = pg.get_attribute("#gresult", "data-result")
    _aux(pg, "evid", mobile)
    assert "MPa" in pg.inner_text("#gvm") and pg.evaluate("window.__gen.W.T.runs.at(-1).state") == "done"
    pg.wait_for_selector("#glegend:not([hidden])")
    pg.wait_for_timeout(800)
    diff, yellow = _scene_changed_and_scaled(before, _shot(pg))
    assert diff > 2000 and yellow >= 8, (diff, yellow, "결과 색이 같은 중앙 장면에 보이지 않는다")
    vm_a = pg.evaluate("window.__gen.W.T.runs.at(-1).summary.vm_max_MPa")
    # 조건 변경: 이 결과는 새 조건의 것이 아니므로 '이전 조건'으로 표시된다
    _aux(pg, "cond", mobile)
    pg.fill("#gload", "10000")
    pg.dispatch_event("#gload", "change")
    pg.wait_for_selector("#gstale:not([hidden])", timeout=10000)
    assert "이전 조건" in pg.inner_text("#gstale") and pg.get_attribute("#gresult", "data-state") == "stale"
    pg.click("#gcalc")
    pg.wait_for_function("(a)=>{const e=document.querySelector('#gresult');return e&&e.dataset.result!==a&&e.dataset.state==='current'}", arg=a_id, timeout=120000)
    b_id = pg.get_attribute("#gresult", "data-result")
    vm_b = pg.evaluate("window.__gen.W.T.runs.at(-1).summary.vm_max_MPa")
    assert vm_b == pytest.approx(2 * vm_a, rel=1e-6)
    _aux(pg, "evid", mobile)
    pg.wait_for_selector("#gcmptable")
    txt = pg.inner_text("#gcmptable")
    assert "+100" in txt and "10000" in txt.replace(",", "")                                                # B−A 변화율이 표에 있다
    pg.click("#gshowa")
    pg.wait_for_function("(a)=>document.querySelector('#gresult').dataset.result===a", arg=a_id, timeout=20000)
    assert pg.get_attribute("#gresult", "data-state") == "stale"                                            # A는 지금 조건(10000 N)과 다르다
    pg.click("#gshowb")
    pg.wait_for_function("(b)=>document.querySelector('#gresult').dataset.result===b", arg=b_id, timeout=20000)
    # 새로고침 복원: 선택 부위·카메라·열린 보조창(·보고 있던 결과)
    pg.evaluate("window.__gen.W.V.cam.az = 1.1; window.__gen.W.V.cam.el = 0.2; window.__gen.W.V.dirty = true")
    pg.wait_for_timeout(900)
    aux0 = pg.evaluate("document.getElementById('gws').dataset.aux")
    pg.reload()
    pg.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.V", timeout=30000)
    pg.wait_for_function("window.__gen.W.show !== null", timeout=30000)
    assert pg.evaluate("window.__gen.W.sel") == end_x1
    cam = pg.evaluate("({az:window.__gen.W.V.cam.az, el:window.__gen.W.V.cam.el})")
    assert cam["az"] == pytest.approx(1.1, abs=1e-6) and cam["el"] == pytest.approx(0.2, abs=1e-6)
    assert pg.evaluate("document.getElementById('gws').dataset.aux") == aux0
    # FAB 왕복: 메뉴가 같은 대상·결과·개정·입력 지문을 싣는다
    hrefs = pg.evaluate("[...document.querySelectorAll('.psw nav a')].map(a=>a.getAttribute('href'))")
    fab_href = next(h for h in hrefs if h.startswith("/fab"))
    for k in ("target=" + tid, "tres=" + b_id, "tfp=", "trev="):
        assert k in fab_href, (k, fab_href)
    fp_b = pg.evaluate("window.__gen.W.T.runs.at(-1).fingerprint")
    pg.click(".psw nav a[href^='/fab']")
    pg.wait_for_selector("#p-fx", state="attached", timeout=20000)
    assert tid in pg.text_content(".psw")                                                                     # FAB 상단에도 같은 대상 ID
    back = pg.evaluate("[...document.querySelectorAll('.psw nav a')].map(a=>a.getAttribute('href')).find(h=>h.startsWith('/physics'))")
    assert f"tres={b_id}" in back and f"tfp={fp_b}" in back
    pg.click(".psw nav a[href^='/physics']")
    pg.wait_for_selector("#garrive[data-state=same]", timeout=30000)
    assert b_id in pg.inner_text("#garrive") and "같은 결과" in pg.inner_text("#garrive")
    pg.wait_for_selector("#gresult[data-state=current]", state="attached", timeout=20000)
    assert pg.get_attribute("#gresult", "data-result") == b_id
    assert "tres=" not in pg.url                                                                            # 확인한 뒤 주소에 남기지 않는다
    # 다른 탭에서 조건이 바뀐 뒤 옛 결과로 돌아오면 새 조건에 적용하지 않는다
    r = _api(gw, "/api/target", {"action": "conditions", "id": tid, "part_id": end_x1, "params": {"material": "steel", "load_n": 777, "load_face": "edge.x1"}})
    assert r.get("_status") == 403 and r.get("project_mismatch")                                            # 프로젝트 없이 다른 프로젝트의 대상을 바꿀 수 없다
    r = _api(gw, "/api/target", {"action": "conditions", "id": tid, "part_id": end_x1, "project": "prj-flow", "params": {"material": "steel", "load_n": 777, "load_face": "edge.x1"}})
    assert r.get("conditions", {}).get("load_n") == 777
    pg.goto(f"{gw}/physics?target={tid}&project=prj-flow&tres={b_id}&tfp={fp_b}&trev=1")
    pg.wait_for_selector("#garrive[data-state=stale]", timeout=30000)
    assert "이전 조건" in pg.inner_text("#garrive")
    assert pg.evaluate("window.__gen.W.show") is None or pg.evaluate("window.__gen.W.T.current_fingerprint") != fp_b
    pg.wait_for_timeout(500)
    assert pg.locator("#gresult[data-state=current]").count() == 0                                          # 오래된 결과가 새 조건의 결과로 표시되지 않는다
    # 없는 결과
    pg.goto(f"{gw}/physics?target={tid}&project=prj-flow&tres=res-nope&tfp=x&trev=1")
    pg.wait_for_selector("#garrive[data-state=missing]", timeout=30000)
    assert not errs, errs


def test_new_work_blank_then_attach_cad_from_the_same_space(gw, br, plate_file):
    pg = br.new_page(viewport={"width": 1440, "height": 900})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(gw + "/physics")
    pg.wait_for_selector("#gentry:not([hidden])", timeout=20000)
    pg.fill("#ent_name", "빈 작업에서 시작")
    pg.click("#ent_create")
    pg.wait_for_selector("#gws:not([hidden])", timeout=30000)
    pg.wait_for_selector("#gattach", state="attached")
    tid = pg.evaluate("window.__gen.W.T.target_id")
    pg.set_input_files("#gattach", str(plate_file))
    pg.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.kind==='cad' && window.__gen.W.T.target_id===" + json.dumps(tid), timeout=60000)
    assert pg.evaluate("window.__gen.W.T.parts.length") >= 6 and pg.evaluate("window.__gen.W.T.solver.supported") is True
    assert pg.evaluate("window.__gen.W.T.source.original.linked.target_id") == tid
    assert not errs, errs
