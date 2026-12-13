"""U1 자료 영역(브라우저): 자료 올리기 → 선택 → 질문 참조 → 결과 → 저장 → 새로고침 뒤 재열기, 미지원 형식 표시,
/api/projects 성공 상태에서 /api/draft만 실패해도 질문·선택한 자료 유지, 프로젝트 B에는 A의 자료가 보이지 않음. PC·390px. 시험용 응답."""
import pytest

from test_materials import boot, call, TXT, PNG  # noqa: F401
from test_beam_link_contract import env  # noqa: F401

sync_api = pytest.importorskip("playwright.sync_api")
ARGS = ["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]


@pytest.mark.parametrize("vp", [("pc", 1440, 900), ("m390", 390, 844)])
def test_material_flow_in_browser(tmp_path, env, vp, request):  # noqa: F811
    name, w, h = vp
    base, st, prov, root = boot(tmp_path, "u_" + name)
    (tmp_path / "t.txt").write_bytes(TXT)
    (tmp_path / "설계.pdf").write_bytes(b"%PDF-1.4 x")
    (tmp_path / "사진.png").write_bytes(PNG)
    try:
        with sync_api.sync_playwright() as p:
            try:
                br = p.chromium.launch(args=ARGS)
            except Exception as e:
                pytest.skip(str(e)[:80])
            pg = br.new_page(viewport={"width": w, "height": h})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(base + "/"); pg.wait_for_selector("#mat"); pg.wait_for_timeout(600)
            pg.evaluate("document.getElementById('mat').open=true")
            assert "미지원" in pg.inner_text("#matfmt") and "pdf" in pg.inner_text("#matfmt") and "txt" in pg.inner_text("#matfmt")   # 지원·미지원 형식 표시
            pg.set_input_files("#matf", str(tmp_path / "설계.pdf"))
            pg.wait_for_function("document.getElementById('matst').textContent.includes('지원하지 않아')", timeout=15000)
            assert pg.inner_text("#matl") == ""                                                       # 미지원 파일은 목록에 없다
            pg.set_input_files("#matf", [str(tmp_path / "t.txt"), str(tmp_path / "사진.png")])
            pg.wait_for_function("document.querySelectorAll('#matl li').length===2", timeout=15000)
            assert "저장됨(서버 확인)" in pg.inner_text("#matst") or "이미 올려" in pg.inner_text("#matst")
            assert pg.eval_on_selector_all("#matl input", "bs=>bs.every(b=>b.checked)")                  # 올린 자료는 질문에 연결된 상태
            # /api/projects는 성공, /api/draft만 실패: 질문과 선택한 자료가 남고 대화는 만들어지지 않는다
            q = "자료의 하중 조건을 알려 주세요"
            pg.route("**/api/draft", lambda r: r.abort())
            n0 = len(prov.seen)
            pg.fill("#t", q); pg.click("#b"); pg.wait_for_function("document.getElementById('dref').textContent.includes('보내지 않았습니다')", timeout=15000)
            assert pg.input_value("#t") == q and len(prov.seen) == n0
            assert pg.eval_on_selector_all("#matl input", "bs=>bs.every(b=>b.checked)") and "저장 안 됨" in pg.text_content("#cur")
            assert pg.evaluate("document.documentElement.scrollWidth<=document.documentElement.clientWidth")
            pg.unroute("**/api/draft")
            pg.click("#dref button >> text=다시 보내기")                                                 # 복구 뒤 같은 질문·자료로 다시 보낸다
            pg.wait_for_function("document.getElementById('log').innerText.includes('참조한 자료')", timeout=40000)
            pg.wait_for_function("!document.getElementById('log').innerText.includes('답하는 중')", timeout=40000)
            txt = pg.inner_text("#log")
            assert "t.txt" in txt and "내용 전달" in txt and "사진.png" in txt and "본문 미전달" in txt
            assert "하중 조건: 2000 N" in prov.seen[-1] and "저장됨(서버 확인" in pg.text_content("#cur")
            assert pg.eval_on_selector_all("#matl input", "bs=>bs.every(b=>!b.checked)")                 # 보낸 뒤 연결 선택은 해제, 자료는 목록에 남는다
            pg.reload(); pg.wait_for_selector("#log .m"); pg.wait_for_timeout(1500)                      # 재열기: 질문·참조 기록과 자료 목록이 그대로
            assert "참조한 자료" in pg.inner_text("#log") and "t.txt" in pg.inner_text("#log")
            pg.evaluate("document.getElementById('mat').open=true"); pg.wait_for_function("document.querySelectorAll('#matl li').length===2", timeout=10000)
            calls = len(prov.seen)
            assert calls == n0 + 1                                                                        # 새로고침은 모델을 다시 부르지 않는다
            # 프로젝트 B에는 A의 자료가 보이지 않는다
            code, nb = call(base, "POST", "/api/project", {"name": "프로젝트 B"})
            pb = nb["new_project"]["id"] if isinstance(nb["new_project"], dict) else nb["new_project"]
            pg.goto(base + "/?project=" + pb); pg.wait_for_selector("#mat"); pg.wait_for_timeout(1500)                       # 프로젝트 B 링크로 열기
            pg.evaluate("document.getElementById('mat').open=true")
            pg.wait_for_function("document.querySelectorAll('#matl li').length===0", timeout=10000)
            # 앱 안에서 프로젝트를 바꾼 뒤 새로고침해도 열려 있던 프로젝트가 유지된다(주소가 따라 바뀐다). A로 돌아오면 A의 자료 2개가 그대로
            pa = call(base, "GET", "/api/projects")[1]["projects"][0]["id"]
            pg.goto(base + "/?project=" + pa); pg.wait_for_selector("#mat"); pg.wait_for_timeout(1200)
            pg.evaluate("v=>{const s=document.getElementById('pj');s.value=v;s.onchange()}", pb); pg.wait_for_function("location.search.includes('%s')" % pb, timeout=10000)
            pg.reload(); pg.wait_for_selector("#mat"); pg.wait_for_timeout(1500); pg.evaluate("document.getElementById('mat').open=true")
            assert pb in pg.url and pg.eval_on_selector_all("#matl li", "e=>e.length") == 0
            pg.evaluate("v=>{const s=document.getElementById('pj');s.value=v;s.onchange()}", pa); pg.wait_for_function("location.search.includes('%s')" % pa, timeout=10000)
            pg.reload(); pg.wait_for_selector("#mat"); pg.wait_for_timeout(1500); pg.evaluate("document.getElementById('mat').open=true")
            pg.wait_for_function("document.querySelectorAll('#matl li').length===2", timeout=10000)
            assert not errs, errs[:2]
            br.close()
    finally:
        st.shutdown(); st.server_close()
