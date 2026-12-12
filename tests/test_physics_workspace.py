"""Physics 범용 작업 공간(SC25·29·58): 진입 선택, 보 이외 CAD 열기·부위 선택, 같은 대상을 가리키는 조건·대화·근거, 계산 미지원, 저장·다시 열기.

보 하중 변경 시험은 '기존 기능 보존' 증거이고, 이 파일은 새 범용 본문의 증거다. 둘을 섞어 완료로 올리지 않는다.
실제 STEP 파일은 시험 안에서 Gmsh로 만든다(원통 + 판 두 부품, 보가 아니다). 3D를 못 여는 환경에서는 브라우저 시험만 건너뛴다(필수 브라우저 모드에서는 실패).
"""
from __future__ import annotations

import base64
import json
import threading
import urllib.request

import pytest

from cont.view.phys3d import gen_target
from cont.view.phys3d.server import make_server

sync_api = pytest.importorskip("playwright.sync_api")
gmsh = pytest.importorskip("gmsh")
ARGS = ["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]


class _Prov:
    name = "test-mode"
    model = "t"

    def __init__(self):
        self.seen = []

    def complete(self, messages, **opts):
        from cont_models.llm import LLMResponse
        self.seen.append([m.content for m in messages])
        return LLMResponse(text="테스트용 응답: 이 부위의 크기는 측정값 기준입니다.", provider="test", model="t")


@pytest.fixture()
def step_file(tmp_path):
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("bracket")
        gmsh.model.occ.addCylinder(0, 0, 0, 0, 0, 30, 10)
        gmsh.model.occ.addBox(30, 0, 0, 20, 20, 5)
        gmsh.model.occ.synchronize()
        f = tmp_path / "bracket.step"
        gmsh.write(str(f))
    finally:
        gmsh.finalize()
    return f


@pytest.fixture()
def srv(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "d"))
    prov = _Prov()
    s = make_server(0, "ws-test", prov)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{s.server_address[1]}", prov
    finally:
        s.shutdown()
        s.server_close()


def _post(base, body):
    req = urllib.request.Request(base + "/api/target", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _get(base, path):
    with urllib.request.urlopen(base + path) as r:
        return json.loads(r.read())


def test_import_real_step_makes_non_beam_parts_and_never_computes(srv, step_file):
    base, prov = srv
    st, t = _post(base, {"action": "import", "filename": "bracket.step", "b64": base64.b64encode(step_file.read_bytes()).decode()})
    assert st == 200 and t["kind"] == "cad" and len(t["parts"]) == 2
    assert {p["kind"] for p in t["parts"]} == {"body"} and all(p["volume_mm3"] > 0 for p in t["parts"])
    assert t["source"]["sha256"] and t["solver"]["supported"] is False
    full = _get(base, "/api/target?id=" + t["target_id"])
    assert set(full["mesh"]) == {"1", "2"} and all(len(v) >= 27 for v in full["mesh"].values())
    pid = t["parts"][0]["id"]
    st, c = _post(base, {"action": "calc", "id": t["target_id"], "part_id": pid})
    assert st == 409 and c["supported"] is False and c["reason"] == "계산 미지원"                 # 보로 바꿔 계산하지 않는다
    again = _get(base, "/api/target?id=" + t["target_id"])
    assert again["runs"][-1]["state"] == "unsupported" and again["runs"][-1]["part_id"] == pid
    assert "results" not in again and "deflection" not in json.dumps(again)                        # 물리 해석 값이 없다


def test_chat_note_material_are_bound_to_the_same_part_and_persist(srv, step_file):
    base, prov = srv
    _, t = _post(base, {"action": "import", "filename": "bracket.stp", "b64": base64.b64encode(step_file.read_bytes()).decode()})
    tid, pid = t["target_id"], t["parts"][1]["id"]
    st, r = _post(base, {"action": "chat", "id": tid, "part_id": pid, "text": "이 부위 크기는?", "base_revision": t["revision"]})
    assert st == 200 and r["bound"] == {"target_id": tid, "part_id": pid} and r["mode"] == "provider"
    assert "사실 묶음" in prov.seen[-1][0] and "size_mm" in prov.seen[-1][0] and "계산 미지원" in prov.seen[-1][0]   # 공급자에는 측정값과 '수치 만들지 말 것'만 준다
    st, _ = _post(base, {"action": "chat", "id": tid, "part_id": pid, "text": "낡은 개정이어도 대화는 덧붙는다", "base_revision": t["revision"]})
    assert st == 200                                                                                # 덧붙이기는 다른 변경과 충돌하지 않는다(저장 시점에 최신 기록에 합친다)
    cur = _get(base, "/api/target?id=" + tid)
    st, _ = _post(base, {"action": "material", "id": tid, "part_id": pid, "material": "steel", "base_revision": cur["revision"]})
    assert st == 200
    assert _post(base, {"action": "material", "id": tid, "part_id": pid, "material": "copper", "base_revision": cur["revision"]})[0] == 409   # 같은 항목을 낡은 화면이 덮어쓰면 거절
    st, n = _post(base, {"action": "note", "id": tid, "part_id": pid, "text": "구멍 위치 확인", "base_revision": _get(base, "/api/target?id=" + tid)["revision"]})
    assert st == 200 and n["notes"][-1]["part_id"] == pid and n["materials"][str(pid)]["material"] == "steel"
    assert all(m["part_id"] == pid for m in n["chat"])
    assert _post(base, {"action": "import", "filename": "x.exe", "b64": "AA=="})[0] == 400
    assert _post(base, {"action": "material", "id": tid, "part_id": 99, "material": "steel"})[0] == 400


def _open(p, base, q, vp):
    try:
        b = p.chromium.launch(args=ARGS)
    except Exception as e:
        pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
    pg = b.new_page(viewport={"width": vp[0], "height": vp[1]})
    pg.errs, pg.reqs = [], []
    pg.on("pageerror", lambda e: pg.errs.append(str(e)))
    pg.on("request", lambda r: pg.reqs.append(r.url))
    pg.goto(base + q)
    return b, pg


def test_default_entry_offers_four_choices_and_does_not_open_a_beam(srv):
    base, _ = srv
    with sync_api.sync_playwright() as p:
        b, pg = _open(p, base, "/", (1440, 900))
        pg.wait_for_selector("#gentry:not([hidden])", timeout=15000)
        txt = pg.inner_text("#gentry")
        assert all(k in txt for k in ("새 작업", "CAD 가져오기", "기존 작업", "예제"))
        pg.wait_for_timeout(1500)
        assert not [u for u in pg.reqs if "/api/beam" in u or "/api/heat" in u], pg.reqs        # 기본 진입이 보를 계산하지 않는다
        assert not pg.is_visible("#mainGrid") and not pg.is_visible("#cases")
        pg.click("#ent_beam")                                                                  # 예제 = 기존 보 화면 그대로
        pg.wait_for_function("window.__phys && window.__phys.S.data && window.__phys.S.kind==='beam'", timeout=30000)
        assert pg.is_visible("#mainGrid") and "example=beam" in pg.url
        assert not pg.errs, pg.errs
        b.close()


def test_start_from_dialogue_opens_the_composer_in_the_same_project(srv):
    base, prov = srv
    with sync_api.sync_playwright() as p:
        b, pg = _open(p, base, "/?project=prj-001", (1440, 900))
        writes = []
        pg.on("request", lambda r: writes.append(r.post_data_json) if r.method == "POST" else None)
        pg.wait_for_selector("#gentry:not([hidden])")
        assert pg.get_by_role("heading", name="무엇을 알아보고 싶으세요?").is_visible()
        pg.get_by_role("button", name="대화로 시작").click()
        pg.wait_for_function("window.__gen && document.activeElement.id === 'gin'")
        assert "project=prj-001" in pg.url and pg.is_visible("#gchat")
        assert pg.evaluate("window.__gen.W.T.kind") == "blank"
        assert not pg.is_visible("#gscene") and not pg.is_visible("#gcond") and not pg.is_visible("#gevid")
        example = pg.locator("#gexamples button").first
        example.click()
        assert pg.input_value("#gin") == example.inner_text()
        pg.locator("#gexamples button").last.click()
        assert pg.input_value("#gin") == example.inner_text()
        pg.get_by_role("button", name="3D 작업 화면 열기").click()
        assert pg.is_visible("#gscene") and pg.input_value("#gin") == example.inner_text()
        pg.reload()
        pg.wait_for_function("window.__gen && window.__gen.W.T.kind === 'blank'")
        assert pg.is_visible("#gscene")
        assert len(b.contexts[0].pages) == 1
        assert writes == [{"action": "create", "name": "", "project": "prj-001"}]
        assert not prov.seen and not pg.errs
        b.close()


def test_open_non_beam_cad_select_part_and_everything_points_at_it(srv, step_file):
    base, _ = srv
    with sync_api.sync_playwright() as p:
        b, pg = _open(p, base, "/?project=prj-001", (1440, 900))
        pg.wait_for_selector("#gentry:not([hidden])", timeout=15000)
        pg.set_input_files("#ent_file", str(step_file))
        pg.wait_for_function("document.body.dataset.mode==='gen' && window.__gen", timeout=60000)
        try:
            pg.wait_for_function("window.__gen.W.V && window.__gen.W.V.ok", timeout=10000)
        except Exception:
            pytest.skip("이 환경의 브라우저에서 3D 장면을 준비하지 못했다(WebGL 없음)")
        tid = pg.evaluate("window.__gen.W.T.target_id")
        assert "target=" + tid in pg.url and "project=prj-001" in pg.url
        assert pg.locator("#gtreebody button[data-part]").count() == 2
        assert pg.evaluate("window.__gen.W.T.kind") == "cad" and not [u for u in pg.reqs if "/api/beam" in u]
        sc = pg.locator("#gscene").bounding_box()
        assert sc["width"] > 600 and sc["height"] > 400                                          # 큰 장면
        # 3D 장면을 직접 눌러 부위를 고른다(트리가 아니라 장면 클릭)
        pg.wait_for_timeout(800)
        picked = None
        for fx, fy in ((0.5, 0.5), (0.4, 0.5), (0.6, 0.5), (0.5, 0.4), (0.5, 0.6), (0.35, 0.55), (0.65, 0.55)):
            pg.mouse.click(sc["x"] + sc["width"] * fx, sc["y"] + sc["height"] * fy)
            pg.wait_for_timeout(150)
            picked = pg.evaluate("window.__gen.W.sel")
            if picked:
                break
        assert picked, "장면 클릭으로 부위가 선택되지 않았다"
        pid = str(picked)
        # 조건·대화·근거·상자가 같은 대상·같은 부위를 가리킨다
        assert pg.get_attribute("#gwho", "data-target") == tid and pg.get_attribute("#gwho", "data-part") == pid
        name = pg.inner_text("#gselname")
        assert name in pg.inner_text("#gcondbody") and name in pg.inner_text("#gchatfor") and tid in pg.inner_text("#gchatfor")
        assert pid + " · " + name in pg.inner_text("#gevidbody")
        assert "sha256" not in pg.inner_text("#gevidbody")                                                    # 파일 지문은 상세 안에 접혀 있다
        pg.click("#gsrcdetail summary")
        assert "sha256" in pg.inner_text("#gevidbody")                                                       # 펼치면 근거가 그대로 있다
        assert name in pg.inner_text("#gbox") and pg.get_attribute("#gtreebody button[aria-selected=true]", "data-part") == pid
        # 계산 미지원: 요청해도 숫자 대신 미지원이 이력에 남고 보 계산은 일어나지 않는다
        pg.click("#gcalc")
        pg.wait_for_function("document.querySelector('#gruns').innerText.includes('계산 미지원')", timeout=10000)
        assert "계산 미지원" in pg.inner_text("#gunsup") and "보 모델로 바꿔 계산하지 않습니다" in pg.inner_text("#gcalcmsg")
        # 선택 부위 상자를 끌어도 선택·값은 그대로
        bx = pg.locator("#gbox").bounding_box()
        pg.mouse.move(bx["x"] + 8, bx["y"] + 8)
        pg.mouse.down()
        pg.mouse.move(bx["x"] + 120, bx["y"] + 90, steps=4)
        pg.mouse.up()
        assert pg.locator("#gbox").bounding_box()["x"] > bx["x"] + 50 and pg.evaluate("window.__gen.W.sel") == picked
        # 재료 연결·대화·메모
        pg.select_option("#gmat", "steel")
        pg.wait_for_function("window.__gen.W.T.materials && window.__gen.W.T.materials['%s']" % pid, timeout=10000)
        pg.fill("#gin", "이 부위의 크기는?")
        pg.click("#gsend")
        pg.wait_for_function("window.__gen.W.T.chat.length===2", timeout=15000)
        assert "테스트용 응답" in pg.inner_text("#gmsgs")
        pg.fill("#gin", "구멍 위치 확인 필요")
        pg.click("#gnote")
        pg.wait_for_function("window.__gen.W.T.notes.length===1", timeout=10000)
        # 저장 → 다시 열기: 같은 대상·대화·메모·이력·재료가 그대로 돌아온다
        # 프로젝트에 속한 대상은 그 프로젝트 문맥으로만 열린다(다른 프로젝트·문맥 없음은 403)
        pg.goto(base + "/?target=" + tid + "&project=prj-001")
        pg.wait_for_function("window.__gen && window.__gen.W.T", timeout=20000)
        T = pg.evaluate("window.__gen.W.T")
        assert T["target_id"] == tid and len(T["chat"]) == 2 and len(T["notes"]) == 1 and T["materials"][pid]["material"] == "steel"
        assert T["runs"][-1]["state"] == "unsupported" and T["revision"] >= 5
        assert "계산 미지원" in pg.inner_text("#gruns") and not [u for u in pg.reqs if "/api/beam" in u]
        assert not pg.errs, pg.errs
        b.close()


def test_390_scene_first_with_one_auxiliary_panel(srv, step_file):
    base, _ = srv
    st, t = _post(base, {"action": "import", "filename": "bracket.step", "b64": base64.b64encode(step_file.read_bytes()).decode()})
    with sync_api.sync_playwright() as p:
        b, pg = _open(p, base, "/?target=" + t["target_id"], (390, 844))
        pg.wait_for_function("window.__gen && window.__gen.W.T", timeout=20000)
        try:
            pg.wait_for_function("window.__gen.W.V && window.__gen.W.V.ok", timeout=10000)
        except Exception:
            pytest.skip("이 환경의 브라우저에서 3D 장면을 준비하지 못했다(WebGL 없음)")
        assert pg.locator("#gscene").bounding_box()["y"] < 200 and pg.locator("#gscene").bounding_box()["height"] >= 260
        assert not pg.evaluate("document.documentElement.scrollWidth>innerWidth+1")
        visible = lambda: [s for s in ("#gcolL", "#gcond", "#gchat", "#gevid") if pg.is_visible(s)]
        pg.click("#gseg button[data-aux=chat]")
        assert pg.is_visible("#gchat") and not pg.is_visible("#gcond") and not pg.is_visible("#gevid")
        pg.focus("#gin")                                                                          # 입력칸이 아래 탭에 가려지지 않는다
        ib, sb = pg.locator("#gin").bounding_box(), pg.locator("#gseg").bounding_box()
        assert ib["y"] + ib["height"] <= sb["y"] + 1 or pg.evaluate("document.activeElement.id")=="gin"
        pg.evaluate("document.getElementById('gin').scrollIntoView({block:'center'})")
        ib = pg.locator("#gin").bounding_box()
        assert ib["y"] + ib["height"] <= sb["y"] + 1, (ib, sb)
        pg.click("#gseg button[data-aux=evid]")
        assert pg.is_visible("#gevid") and not pg.is_visible("#gchat")
        pg.click("#gseg button[data-aux=cond]")
        assert pg.is_visible("#gcond") and "계산 미지원" in pg.inner_text("#gcond")
        pg.click("#gseg button[data-aux=cond]")                                                   # 같은 탭을 다시 누르면 닫혀 장면이 전부 보인다
        assert not pg.is_visible("#gcond") and not pg.is_visible("#gchat")
        assert not pg.errs, pg.errs
        b.close()
