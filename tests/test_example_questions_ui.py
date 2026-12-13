"""상황별 예시 질문(보 한 흐름). 합성 데이터·테스트용 응답이며 실제 모델 확인이 아니다.
예시는 상태가 바뀔 때 바뀌고, 누르면 입력칸만 채운다: 전송·모델 호출·계산·저장 0건. 쓰던 문장은 한 번 더 눌러야 바뀐다."""
import re

import pytest

from phys_panel import show
from test_beam_link_contract import env, studio, _create, tree, NoGen, Counting  # noqa: F401
from test_beam_roundtrip_ui import gateway, COMPUTE  # noqa: F401
from cont.view.examples import EXAMPLES

sync_api = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser
WRITE = re.compile(r"^(POST|PUT|PATCH|DELETE) ")


def _ex(pg):
    return pg.evaluate("[document.getElementById('exq').dataset.state,[...document.querySelectorAll('#exq button')].map(b=>b.textContent)]")


def test_examples_follow_the_work_and_only_fill_the_input(gateway):  # noqa: F811
    base, rec, prov, tmp = gateway
    reqs = []
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: reqs.append(f"{r.method} {r.url}"))
        writes = lambda n: [u for u in reqs[n:] if WRITE.match(u)]
        # Studio: 보 카드가 선택된 상태의 예시
        pg.goto(f"{base}/?project=prj-001")
        pg.wait_for_selector("#log button.rc", timeout=20000)
        pg.wait_for_function("document.getElementById('exq').dataset.state==='studio.beam'", timeout=10000)
        assert _ex(pg) == ["studio.beam", EXAMPLES["studio.beam"]]
        pg.evaluate("document.getElementById('mm').open=true"); pg.click("#exo")                  # 대화가 있으면 예시는 사용자가 열었을 때만 보인다
        calls0, n0 = prov.calls, len(reqs)
        pg.click("#exq button >> nth=0")                                                         # 빈 입력칸: 채우고 초점만
        assert pg.input_value("#t") == EXAMPLES["studio.beam"][0] and pg.evaluate("document.activeElement.id") == "t"
        pg.fill("#t", "내가 쓰던 문장")
        pg.click("#exq button >> nth=1")                                                         # 쓰던 문장은 지우지 않는다
        assert pg.input_value("#t") == "내가 쓰던 문장" and "한 번 더" in pg.inner_text("#exq .exqn")
        pg.click("#exq button >> nth=1")                                                         # 같은 예시를 다시 누르면 바꾼다
        assert pg.input_value("#t") == EXAMPLES["studio.beam"][1]
        pg.focus("#exq button >> nth=0"); pg.keyboard.press("Enter")                              # 키보드로도 고른다(방금 채운 예시는 바로 바뀐다)
        assert pg.input_value("#t") == EXAMPLES["studio.beam"][0]
        pg.wait_for_timeout(1200)
        assert prov.calls == calls0 and [u for u in writes(n0) if "/api/draft" not in u] == [], writes(n0)   # 전송·모델 호출 0(입력 초안 임시 저장은 기존 동작)
        pg.fill("#t", "")
        pg.click("#selc")                                                                        # 선택 해제 → 상태가 바뀌면 예시도 바뀐다
        pg.wait_for_function("document.getElementById('exq').dataset.state!=='studio.beam'", timeout=10000)
        assert _ex(pg)[0] in ("studio.empty", "studio.materials")
        # Physics: 필수값이 빠진 보 → 확인 뒤 계산 전 → 계산 뒤
        pg.goto(f"{base}/physics/?project=prj-001&result={rec['id']}")
        pg.wait_for_selector("#lkp table", timeout=20000)
        pg.wait_for_function("document.getElementById('exq').dataset.state==='physics.beam.missing'", timeout=10000)
        assert _ex(pg)[1] == EXAMPLES["physics.beam.missing"]
        for cb in pg.locator("#lkp input[type=checkbox]").all():
            cb.check()
        pg.locator("#lkp input[type=text][aria-label='탄성계수 E (MPa)']").fill("200000")
        pg.click("#lkp table ~ button")
        pg.wait_for_url("**session=*")
        pg.wait_for_function("window.__phys&&window.__phys.S", timeout=30000)
        pg.wait_for_function("document.getElementById('exq').dataset.state==='physics.beam.ready'", timeout=20000)
        show(pg, "chat")                                                                         # 예시는 대화 패널에 있다(기본은 닫힘). 확인 카드가 닫힌 뒤에 연다
        n1 = len(reqs)
        pg.click("#exq button >> nth=0")
        assert pg.input_value("#chatin") == EXAMPLES["physics.beam.ready"][0] and pg.evaluate("document.activeElement.id") == "chatin"
        pg.wait_for_timeout(1200)
        assert writes(n1) == [] and [u for u in reqs[n1:] if COMPUTE.search(u)] == []            # 예시 클릭만으로 전송·계산·저장 0
        pg.fill("#chatin", "")
        pg.wait_for_selector("#recalcnow", state="visible", timeout=20000)
        pg.wait_for_function("window.__reviewRun&&window.__reviewRun.available()", timeout=20000)
        pg.click("#recalcnow")
        pg.wait_for_function("!!window.__phys.S.data", timeout=90000)
        pg.wait_for_function("document.getElementById('exq').dataset.state==='physics.beam.done'", timeout=20000)
        assert _ex(pg)[1] == EXAMPLES["physics.beam.done"]
        s0 = pg.evaluate("window.__exq.state()")
        pg.mouse.move(400, 400); pg.mouse.wheel(0, 200); pg.wait_for_timeout(500)                 # 보기 조작에서는 예시가 그대로
        assert pg.evaluate("window.__exq.state()") == s0
        assert not errs, errs
        b.close()
