"""보 왕복: Studio 보 카드 클릭 → Physics(명시적 확인·계산) → FAB 고정 → Studio로 같은 보 열기. 합성 데이터·테스트용 응답이며 실제 모델 확인이 아니다.
끝까지 같은 프로젝트·대상·Studio 결과(ID·개정·해시)·Physics 세션 개정·실행 ID·결과 ID·페이로드 해시가 이어지는지 직접 대조하고,
조회·이동·고정 구간에서 계산·대화·이미지·S8 호출이 없는지 구간별 요청 기록으로 따로 센다(대화 공급자 호출 수와 별개)."""
import glob
import hashlib
import json
import re
import urllib.request

import pytest

from test_beam_link_contract import env, studio, _create, tree, NoGen, Counting  # noqa: F401
from cont.dialogue.serve_studio import make_server as studio_server
from cont.runtime_gateway import make_gateway
from cont.view.phys3d.page import page
from cont.view.phys3d.server import make_server as physics_server
from cont.view.switcher import with_switcher
import socket
import threading
from cont.view.phys3d import pinned_ref

sync_api = pytest.importorskip("playwright.sync_api")

# 계산·모델을 부르는 진입점(읽기 조회와 구분): Physics 계산, 대화/턴, 이미지 생성, S8 실행 요청
COMPUTE = re.compile(r"/api/(beam|heat)\?|/api/chat\b|/api/turn\b|/api/image/(gen|make)|/api/s8/(run|start|submit)\b(?!/)")


@pytest.fixture
def gateway(tmp_path, env, monkeypatch):  # noqa: F811
    """test_link_open_ui의 통합 주소 구성과 같되, Studio가 Physics 열기 주소를 알도록 CONT_PHYS3D_URL을 게이트웨이 주소로 둔다."""
    sk = socket.socket(); sk.bind(("127.0.0.1", 0)); port = sk.getsockname()[1]; sk.close()
    monkeypatch.setenv("CONT_PHYS3D_URL", f"http://127.0.0.1:{port}/physics")
    s, prov = studio(tmp_path, _create(length=500, load_n=1500))
    rec = s.turn("길이 500 보에 1500N").data["structure"]
    st = studio_server(s, 0, "t")
    ph = physics_server(0, "t", None)
    nav = {"studio": "/", "physics": "/physics", "fab": "/fab"}
    pages = {"/physics": with_switcher(page("/physics-api", "t"), "physics", nav, "server").encode()}
    pages["/physics/"] = pages["/physics"]
    gw = make_gateway(port, {"studio": st.server_port, "physics": ph.server_port, "fab": ph.server_port}, pages, f"http://127.0.0.1:{port}")
    for x in (st, ph, gw):
        threading.Thread(target=x.serve_forever, daemon=True).start()
    prov.studio = s                                                                                # 시험이 같은 Studio 세션에서 수정(새 개정)을 만들 수 있게 한다
    yield f"http://127.0.0.1:{gw.server_port}", rec, prov, tmp_path
    for x in (gw, st, ph):
        x.shutdown(); x.server_close()


def _get(url):
    with urllib.request.urlopen(url, timeout=20) as r:
        return r.status, json.loads(r.read())


def test_beam_round_trip_keeps_project_target_revision_and_result(gateway):
    base, rec, prov, tmp = gateway
    phase = {"n": "A"}
    reqs = {"A": [], "B": [], "C": [], "D": []}
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: reqs[phase["n"]].append(f"{r.method} {r.url}"))
        # A) Studio 실제 카드의 'Physics에서 열기'로 시작(주소 직행 아님): 확인한 값만 열고 새 계산은 하지 않는다
        pg.goto(f"{base}/?project=prj-001")
        pg.evaluate("document.getElementById('mm').open=true")
        pg.click("#phb")                                                                         # 입력 위 'Physics에서 열기' → 보 목록 → 같은 탭
        pg.wait_for_selector("#phl a", timeout=20000)
        assert pg.get_attribute("#phl a", "target") is None
        pg.locator("#phl a").first.click()                                                       # 같은 탭에서 Physics로 이동한다(새 탭을 열지 않는다)
        studio_pg = pg
        pg.wait_for_load_state()
        pg.wait_for_selector("#lkp table", timeout=20000)
        assert f"result={rec['id']}" in pg.url and "project=prj-001" in pg.url
        for cb in pg.locator("#lkp input[type=checkbox]").all():
            cb.check()
        pg.locator("#lkp input[type=text][aria-label='탄성계수 E (MPa)']").fill("210000")
        pg.click("#lkp button")
        pg.wait_for_url("**session=*")
        sid = pg.url.split("session=")[1].split("&")[0]
        pg.wait_for_function("window.__phys&&window.__phys.S", timeout=30000)
        j0 = _get(f"{base}/physics-api/api/session?id={sid}")[1]
        assert not (j0["state"].get("result_refs") or {}).get("current")                        # 열기만으로는 계산 결과가 없다
        assert [u for u in reqs["A"] if COMPUTE.search(u)] == []                                 # A 구간 계산 호출 0
        # B) 명시적 계산(이 구간에서만 계산 호출이 있다)
        phase["n"] = "B"
        pg.wait_for_selector("#recalcnow", state="visible", timeout=20000)
        pg.wait_for_function("window.__reviewRun&&window.__reviewRun.available()", timeout=20000)   # 검토 정보가 준비되기 전의 클릭은 '불러오는 중' 안내만 한다(직접 계산으로 내려가지 않는다)
        pg.click("#recalcnow")
        pg.wait_for_function("!!window.__phys.S.data", timeout=90000)                           # 주 실행(서버 작업)이 끝나면 저장된 결과를 불러와 표시한다
        for _ in range(100):
            j1 = _get(f"{base}/physics-api/api/session?id={sid}")
            if (j1[1]["state"].get("result_refs") or {}).get("current"):
                break
            pg.wait_for_timeout(200)
        st1 = j1[1]["state"]
        cur = st1["result_refs"]["current"]
        assert cur and cur.get("run_id") and cur.get("result_id")
        assert any(u.startswith("POST") and "/api/reviews" in u for u in reqs["B"])             # 명시적 실행은 서버 작업(run)을 접수했다. 계산은 서버에서 일어난다
        lk = st1["link"]
        assert lk["project_id"] == "prj-001" and lk["studio_result"]["id"] == rec["id"]
        assert lk["studio_result"]["version"] == rec["version"] and re.fullmatch(r"[0-9a-f]{64}", lk["studio_result"]["sha256"])
        assert lk["world"]["target_id"] == rec["target_id"]                                      # 대상
        # C) FAB 고정 → FAB 카드 → Studio 복귀. 이 구간에는 계산·대화·이미지·S8 호출이 없다(고정 파일 쓰기는 정상)
        phase["n"] = "C"
        pg.wait_for_selector("#fabpin", state="visible", timeout=10000)
        pg.click("#wh_primary")
        pg.wait_for_function("/고정해 담았습니다/.test(document.getElementById('fabpinnote').textContent)", timeout=20000)
        board = _get(f"{base}/api/fab/board?project=prj-001")[1]
        pins = [i for i in board["items"] if i.get("pin")]
        assert len(pins) == 1 and pins[0]["state"] == "ok"
        # 고정 직후의 다음 행동은 방금 고정한 결과의 사람용 화면(원시 JSON이나 빈 배치 화면이 아니다). 같은 결과를 다시 담으면 쓰지 않고 기존 고정본을 가리킨다
        assert pg.get_attribute("#fabpinopen", "href") == pins[0]["open_url"] == f"/fab/pin/{pins[0]['ref_id']}?project=prj-001"
        n_post = len([u for u in reqs["C"] if u.startswith("POST") and "/api/fab/board" in u])
        pg.evaluate("document.getElementById('fabpin').click()")
        pg.wait_for_function("/이미 FAB에 담겨 있습니다/.test(document.getElementById('fabpinnote').textContent)", timeout=20000)
        assert len([u for u in reqs["C"] if u.startswith("POST") and "/api/fab/board" in u]) == n_post == 1
        assert pg.get_attribute("#fabpinopen", "href") == pins[0]["open_url"] and len(pg.context.pages) == 1        # 여기까지 한 탭
        assert pins[0]["pin_result_id"] == cur["result_id"]
        assert pins[0]["current_version"] == j1[1]["revision"]                                   # 고정한 Physics 세션 개정(결과 개정의 대체값이 아님)
        assert pins[0]["studio_url"] == f"/?result={rec['id']}&project=prj-001"
        # 고정 파일을 디스크에서 직접 읽어 바이트·해시·식별자를 대조한다
        files = glob.glob(str(tmp / "**/fab_pins/pin-*.json"), recursive=True)
        assert len(files) == 1
        raw = open(files[0], "rb").read()
        sha_before = hashlib.sha256(raw).hexdigest()
        got = pinned_ref.verify_pin_bytes(raw, "prj-001", pins[0]["ref_id"])
        assert got["loadable"] and got["status"] == "ok"
        doc = json.loads(raw.decode("utf-8"))["body"]
        assert doc["project_id"] == "prj-001"
        assert doc["source"]["run_id"] == cur["run_id"] and doc["source"]["result_id"] == cur["result_id"]
        assert doc["source"]["session_id"] == sid and doc["source"]["session_revision"] == j1[1]["revision"]
        assert doc["source"]["cad_version"] == cur["cad_version"]
        assert re.fullmatch(r"[0-9a-f]{64}", doc["source"]["payload_sha256"])
        assert doc["studio"]["studio_result"] == lk["studio_result"]                             # 고정에 담긴 Studio 원본 식별(ID·개정·해시)
        assert doc["studio"]["world"]["target_id"] == rec["target_id"]
        pg.click("#fabpinopen")                                                                  # 같은 탭에서 고정 결과 화면
        pg.wait_for_url("**/fab/pin/**")
        first = pg.inner_text("main")
        assert "최대 처짐" in first and " mm" in first and f"개정 {j1[1]['revision']}" in first and "읽기 전용" in first     # 값·단위·개정이 첫 화면에
        assert pg.evaluate("document.querySelector('main table').rows[0].cells[0].textContent") == "최대 처짐"     # 기록되지 않은 '요약' 빈 줄을 두지 않는다: 값이 첫 줄
        assert pg.evaluate("document.querySelector('details').open") is False                     # 식별자·해시는 접혀 있다
        nx = pg.evaluate("[...document.querySelectorAll('.nx a')].map(a=>[a.textContent,a.getAttribute('href')])")
        assert [n[0] for n in nx] == ["Physics로 돌아가기", "Studio에서 계속", "FAB 내 작업"] and f"session={sid}" in nx[0][1] and "project=prj-001" in nx[0][1] and nx[1][1] == f"/?result={rec['id']}&project=prj-001", nx
        pg.click(".nx a:has-text('Physics로 돌아가기')")                                           # 같은 세션으로 돌아간다(다시 계산하지 않는다)
        pg.wait_for_url("**session=*")
        pg.wait_for_function("window.__phys&&window.__phys.S&&!!window.__phys.S.data", timeout=30000)
        assert sid in pg.url and _get(f"{base}/physics-api/api/session?id={sid}")[1]["revision"] == j1[1]["revision"]
        pg.goto(pg.url.replace("&project=prj-001", ""))                                          # 주소에 세션만 있어도 서버 세션에 저장된 프로젝트 연결을 확인해 보여 준다
        pg.wait_for_function("(document.getElementById('linkstate')||{dataset:{}}).dataset.k==='linked'", timeout=30000)
        assert "project=" not in pg.url and "prj-001" in pg.inner_text("#linkstate")
        pg.goto(f"{base}/fab/board?project=prj-001")
        pg.wait_for_selector("a.b:has-text('Studio에서 이 보 보기')", timeout=15000)
        pg.click("a.b:has-text('Studio에서 이 보 보기')")
        pg.wait_for_url("**result=*")
        assert f"result={rec['id']}" in pg.url and "project=prj-001" in pg.url
        pg.wait_for_function("document.body.innerText.includes('Physics에서 편집')", timeout=20000)  # 같은 보의 큰 보기(viewer)가 열림
        pg.wait_for_selector("#vw img", timeout=15000)
        src = pg.get_attribute("#vw img", "src")
        assert f"/api/structure/{rec['id']}/" in src and "project=prj-001" in src                 # 돌아온 큰 보기가 같은 Studio 구조 결과(ID)·프로젝트의 그림을 보여 준다
        href = pg.get_attribute("#vwo", "href")
        assert rec["id"] in href and "project=prj-001" in href                                    # '편집' 링크도 같은 결과
        assert "찾지 못했습니다" not in pg.inner_text("body")
        st_after = _get(f"{base}/api/results/all?project=prj-001&kinds=structure")[1]
        assert [i["ref"]["id"] for i in st_after["results"]] == [rec["id"]]                        # Studio 쪽 원본이 그대로이고 새 결과가 생기지 않았다
        assert st_after["results"][0]["ref"]["revision"] == rec["version"]
        # 고정 원본은 이동·열기 뒤에도 바이트 그대로
        assert hashlib.sha256(open(files[0], "rb").read()).hexdigest() == sha_before
        # D) 고정한 계산 결과를 읽기 전용 화면으로 연다. 기대 해시는 고정 파일이 아니라 Physics 산출물에서 독립적으로 다시 계산한다
        phase["n"] = "D"
        runs0 = _get(f"{base}/physics-api/api/info")[1]["compute_runs"]                            # 서버 쪽 계산 실행 수(브라우저 요청 수와 별개)
        n_res0 = len(glob.glob(str(tmp / "**/runs/results.jsonl"), recursive=True)) and sum(len(open(f).read().splitlines()) for f in glob.glob(str(tmp / "**/runs/results.jsonl"), recursive=True))
        from cont.view.phys3d import fem_store
        stt, bundle = fem_store.read(cur)
        assert stt == "ok"
        expect_payload_sha = hashlib.sha256(fem_store._raw(bundle["payload"]).encode()).hexdigest()
        expect_max = bundle["payload"]["results"]["deflection"]["max_mm"]
        assert expect_payload_sha == doc["source"]["payload_sha256"]                              # 고정 파일의 기록과 산출물에서 다시 계산한 값이 같다
        pg.goto(base + pins[0]["open_url"])
        pg.wait_for_selector("text=읽기 전용", timeout=15000)
        txt = pg.inner_text("body")
        assert f"{expect_max:.6g} mm" in txt and "계산하지 않았" in txt                           # 표시값은 고정 payload의 값(최신 세션 값으로 바꾸지 않음)
        pg.click("summary:has-text('근거와 식별자')")
        txt = pg.inner_text("body")
        for want in (expect_payload_sha, cur["run_id"], cur["result_id"], sid, str(j1[1]["revision"]), pins[0]["pin_sha256"], rec["id"]):
            assert want in txt, want                                                              # run·개정·해시·원본 구조 결과 전체 값이 화면에 있다
        assert pg.get_attribute("a:has-text('원본 구조 결과 열기')", "href") == f"/?result={rec['id']}&project=prj-001"
        assert _get(f"{base}/physics-api/api/info")[1]["compute_runs"] == runs0                    # 서버 내부 계산 실행 수 불변
        assert sum(len(open(f).read().splitlines()) for f in glob.glob(str(tmp / "**/runs/results.jsonl"), recursive=True)) == n_res0   # 새 산출물 없음
        assert hashlib.sha256(open(files[0], "rb").read()).hexdigest() == sha_before
        b.close()
    assert not errs, errs
    bad = [u for u in reqs["C"] if COMPUTE.search(u)]
    assert bad == [], bad                                                                       # C 구간(고정·이동·조회) 계산·대화·이미지·S8 호출 0
    assert [u for u in reqs["D"] if COMPUTE.search(u)] == []                                    # D 구간(고정 결과 열기)도 계산 호출 0
    assert prov.calls == 1                                                                      # 대화 공급자는 시험 준비 때 보를 만든 1회뿐
