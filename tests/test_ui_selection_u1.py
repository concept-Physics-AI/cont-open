"""U1: 결과 선택 처리 통일. PC(도킹)와 390px(모달) 모두에서 카드 클릭·이전/다음·선택 해제·새로고침 뒤에
화면에 보이는 결과, '선택한 결과' 칩, 후속 요청의 대상(요청 payload의 selected와 실제로 바뀐 대상)이 같아야 한다. 시험용 응답(모델 호출 없음)."""
import json
import threading

import pytest

from test_beam_link_contract import env, studio, _create  # noqa: F401
from cont.dialogue.serve_studio import make_server as studio_server

sync_api = pytest.importorskip("playwright.sync_api")
ARGS = ["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
MODIFY = json.dumps({"structure": {"op": "modify", "kind": "beam", "changes": {"load_n": 3000}}}, ensure_ascii=False)


@pytest.fixture
def two(tmp_path, env):  # noqa: F811
    s, prov = studio(tmp_path, _create(length=500, load_n=1500), _create(length=700, load_n=2500), MODIFY)
    a = s.turn("길이 500mm 보에 1500N 하중 구조를 만들어 주세요").data["structure"]
    b = s.turn("길이 700mm 보에 2500N 하중 다른 보를 만들어 주세요").data["structure"]
    st = studio_server(s, 0, "t")
    threading.Thread(target=st.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{st.server_port}", s, prov, a, b
    st.shutdown(); st.server_close()


def chip(pg):
    return "" if pg.is_hidden("#selc") else pg.inner_text("#selc")


def pressed(pg):
    return pg.eval_on_selector_all("#log button.rc", "bs=>bs.filter(b=>b.getAttribute('aria-pressed')==='true').map(b=>b.dataset.rid)")


@pytest.mark.parametrize("vp", [("pc", 1440, 900), ("m390", 390, 844)])
def test_selection_is_one_state_across_card_prev_next_clear_and_reload(two, vp):
    base, s, prov, a, b = two
    name, w, h = vp
    docked = w >= 1000
    with sync_api.sync_playwright() as p:
        try:
            br = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = br.new_page(viewport={"width": w, "height": h})
        bodies = []
        pg.on("request", lambda r: bodies.append(r.post_data) if r.method == "POST" and r.url.endswith("/api/turn") else None)
        pg.goto(base + "/"); pg.wait_for_selector("#log button.rc"); pg.wait_for_timeout(800)
        assert pressed(pg) == [b["id"]] and "보 2" in chip(pg)                         # 처음엔 마지막 결과
        pg.click(f'#log button.rc[data-rid="{a["id"]}"]'); pg.wait_for_timeout(400)     # 카드 클릭 → 먼저 만든 보
        assert pressed(pg) == [a["id"]] and "보 1" in chip(pg)
        if docked:
            assert "보 1" in pg.inner_text("#vwt")
        else:
            assert pg.is_visible("#vw") and "보 1" in pg.inner_text("#vwt")
        pg.click("#vwn"); pg.wait_for_timeout(300)                                       # 다음 → 화면의 결과가 바뀌면 선택도 바뀐다
        assert "보 2" in pg.inner_text("#vwt") and pressed(pg) == [b["id"]] and "보 2" in chip(pg)
        pg.click("#vwp"); pg.wait_for_timeout(300)                                       # 이전
        assert "보 1" in pg.inner_text("#vwt") and pressed(pg) == [a["id"]] and "보 1" in chip(pg)
        if not docked:
            pg.click("#vwx"); pg.wait_for_timeout(300)
            assert pg.is_hidden("#vw") and pressed(pg) == [a["id"]]                      # 모달을 닫아도 선택은 칩으로 보인다
        pg.reload(); pg.wait_for_selector("#log button.rc"); pg.wait_for_timeout(1200)    # 새로고침: 마지막이 아니라 고른 보 1이 복원된다
        assert pressed(pg) == [a["id"]] and "보 1" in chip(pg)
        if docked:
            assert "보 1" in pg.inner_text("#vwt")
        n0 = prov.calls
        pg.fill("#t", "방금 만든 것의 하중을 3000N으로 바꿔 주세요"); pg.click("#b")
        pg.wait_for_function("document.getElementById('log').innerText.includes('3000')", timeout=30000)
        sent = json.loads(bodies[-1])
        assert (sent.get("extra") or sent).get("selected") == a["id"] or sent.get("selected") == a["id"]      # 요청 대상 = 화면에서 고른 보 1
        assert prov.calls == n0 + 1
        for _ in range(60):                                                              # 답이 보인 직후 저장이 끝나기 전에 읽는 경합을 막는다(CI 부하 시 관측됨)
            heads = s._chain_structure_heads()
            if heads[a["target_id"]]["version"] == 2:
                break
            pg.wait_for_timeout(250)
        assert heads[a["target_id"]]["version"] == 2 and heads[b["target_id"]]["version"] == 1   # 실제 바뀐 것은 보 1뿐
        pg.wait_for_function("document.querySelectorAll('#log button.rc').length===3", timeout=30000)   # 새 version 카드가 나올 때까지
        pg.wait_for_timeout(600)
        assert "보 1" in chip(pg) and "v2" in chip(pg)                                    # 새 version이 나와도 선택은 같은 보
        if docked:
            pg.click("#selc"); pg.wait_for_timeout(300)                                   # 선택 해제: 칩이 사라지고 큰 미리보기도 비운다
            assert chip(pg) == "" and pressed(pg) == [] and "결과를 고르면" in pg.inner_text("#vw")
        else:
            pg.click("#selc"); pg.wait_for_timeout(300)
            assert chip(pg) == "" and pressed(pg) == []
        pg.reload(); pg.wait_for_selector("#log button.rc"); pg.wait_for_timeout(1200)
        assert chip(pg) == "" and pressed(pg) == []                                       # 해제한 상태가 새로고침 뒤에도 유지된다(마지막 결과를 몰래 다시 고르지 않는다)
        br.close()
