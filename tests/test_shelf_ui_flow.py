"""N4 선반 전체 화면 완주(합성 데이터·테스트용 응답): Studio 입력창에 문장을 직접 써서 만들기 → 깊이 수정(20→14mm, 새 개정) → 두 개정을 각각 Physics에서 확인·서버 실행
→ 화면의 비교(변경 조건과 스칼라 차이) → 고정 → FAB 보드에서 Studio로 복귀 → 새 계산 → 이전 고정 다시 열기(값·해시 불변).
조회·이동·고정·재열기 구간은 계산·대화·이미지·S8 호출 요청을 따로 센다. 이 시험은 실제 모델 인수가 아니다(대화 응답은 시험용으로 미리 정한 두 건)."""
import glob
import hashlib
import json
import re
import socket
import threading
import urllib.request

import pytest

from test_beam_link_contract import env, studio, _create, NoGen, Counting  # noqa: F401
from test_shelf_flow import _modify
from cont.dialogue.serve_studio import make_server as studio_server
from cont.runtime_gateway import make_gateway
from cont.view.phys3d import fem_store, pinned_ref
from cont.view.phys3d.page import page
from cont.view.phys3d.server import make_server as physics_server
from cont.view.switcher import with_switcher

sync_api = pytest.importorskip("playwright.sync_api")
COMPUTE = re.compile(r"/api/(beam|heat)\?|/api/chat\b|/api/turn\b|/api/image/(gen|make)|/api/s8/(run|start|submit)\b(?!/)")
ARGS = ["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]


@pytest.fixture
def shelf_gateway(tmp_path, env, monkeypatch):  # noqa: F811
    sk = socket.socket(); sk.bind(("127.0.0.1", 0)); port = sk.getsockname()[1]; sk.close()
    monkeypatch.setenv("CONT_PHYS3D_URL", f"http://127.0.0.1:{port}/physics")
    s, prov = studio(tmp_path, _create(length=600, load_n=800, depth=20, width=100))             # 보 만들기 응답(첫 번째). 두 번째 응답(수정)은 대상 ID가 정해진 뒤에 넣는다
    st = studio_server(s, 0, "t")
    ph = physics_server(0, "t", None)
    nav = {"studio": "/", "physics": "/physics", "fab": "/fab"}
    pages = {"/physics": with_switcher(page("/physics-api", "t"), "physics", nav, "server").encode()}
    pages["/physics/"] = pages["/physics"]
    gw = make_gateway(port, {"studio": st.server_port, "physics": ph.server_port, "fab": ph.server_port}, pages, f"http://127.0.0.1:{port}")
    for x in (st, ph, gw):
        threading.Thread(target=x.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{gw.server_port}", s, prov, tmp_path
    for x in (gw, st, ph):
        x.shutdown(); x.server_close()


def _get(url):
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.loads(r.read())


def _structures(base):
    return _get(f"{base}/api/results/all?project=prj-001&kinds=structure")["results"]


def _send(pg, text, n_before, base):
    pg.fill("#t", text)
    pg.click("#b")
    pg.wait_for_function("document.getElementById('b').disabled===false", timeout=30000)
    end = __import__("time").time() + 20
    while __import__("time").time() < end:
        if len(_structures(base)) > n_before:
            return
        pg.wait_for_timeout(100)
    raise AssertionError("구조 결과가 생기지 않음 " + pg.evaluate("document.body.innerText.slice(-400)"))


def _confirm_open(pg):
    """Physics 첫 화면: 서버가 읽은 값을 확인하고(모두 체크, E 입력) 열기."""
    pg.wait_for_selector("#lkp table", timeout=20000)
    for cb in pg.locator("#lkp input[type=checkbox]").all():
        cb.check()
    pg.locator("#lkp input[type=text][aria-label='탄성계수 E (MPa)']").fill("210000")
    pg.click("#lkp button")
    pg.wait_for_url("**session=*")
    pg.wait_for_function("window.__phys&&window.__phys.S", timeout=30000)
    pg.wait_for_function("window.__reviewRun&&window.__reviewRun.available()", timeout=30000)
    return re.search(r"session=([0-9a-f]+)", pg.url).group(1)


NOTE2S = [None]
PENDING = {}                                                                                # 응답이 아직 오지 않은 요청(시간초과 때 원인 조사)


NETLOG = []                                                                                    # 클릭 뒤 POST 요청·응답(시각, 종류, 내용 앞부분)


def _track(pg):
    t0 = __import__("time").time()
    pg.on("request", lambda r: NETLOG.append((round(__import__("time").time() - t0, 1), "req", r.method, r.url.split("?")[0][-40:], (r.post_data or "")[:90])) if r.method == "POST" else None)
    pg.on("response", lambda r: NETLOG.append((round(__import__("time").time() - t0, 1), "res", r.status, r.url.split("?")[0][-40:], "")) if r.request.method == "POST" else None)
    pg.on("request", lambda r: PENDING.__setitem__(f"{r.method} {r.url.split('?')[0]}", __import__("time").time()))
    for ev in ("requestfinished", "requestfailed"):
        pg.on(ev, lambda r: PENDING.pop(f"{r.method} {r.url.split('?')[0]}", None))


LAGJS = """()=>{if(window.__lag)return;window.__lag={max:0,at:0,clicks:[],last:performance.now()};
 setInterval(()=>{const n=performance.now(),g=n-window.__lag.last-100;if(g>window.__lag.max){window.__lag.max=g;window.__lag.at=n}window.__lag.last=n},100);
 document.addEventListener('click',()=>window.__lag.clicks.push(performance.now()),true)}"""


def _run_main(pg, base, sid):
    _track(pg)
    pg.evaluate(LAGJS)                                                                           # 화면 주 스레드가 막히는지(타이머 지연)와 클릭 처리 시각을 잰다
    pg.wait_for_selector("#recalcnow", state="visible", timeout=20000)
    NETLOG.clear()
    pg.click("#recalcnow")                                                                       # 화면의 주 실행(서버 작업)
    try:
        pg.wait_for_function("!!window.__phys.S.data", timeout=90000)
    except Exception as e:                                                                        # 시간초과 원인 조사: 화면의 실행 상태·서버 이력·콘솔을 함께 남긴다(시간 증가·재시도 없음)
        info = pg.evaluate("()=>({managed:window.__reviewRun&&window.__reviewRun.managed(),available:window.__reviewRun&&window.__reviewRun.available(),reason:window.__reviewRun&&window.__reviewRun.reason&&window.__reviewRun.reason(),hasData:!!window.__phys.S.data,now:performance.now(),lag:window.__lag,url:location.href,note:(document.getElementById('revnote')||{}).textContent})")
        cur = (_get(f"{base}/physics-api/api/session?id={sid}")["state"].get("result_refs") or {}).get("current")
        import faulthandler, os                                                                   # 서버 스레드가 어디서 기다리는지(잠금·입출력) 남긴다
        ed = os.environ.get("CONT_EVIDENCE_DIR") or "."
        try:
            with open(os.path.join(ed, "threads-shelf-timeout.txt"), "w", encoding="utf-8") as f:
                import builtins, time as _t; now = _t.time(); f.write("pending_age_s=" + repr({k: round(now - v, 1) for k, v in PENDING.items()}) + " inflight_io_age_s=" + repr({k: (v[0], round(now - v[1], 1)) for k, v in getattr(builtins, "_CONT_INFLIGHT", {}).items()}) + "\n"); f.flush(); faulthandler.dump_traceback(file=f, all_threads=True)
        except OSError:
            pass
        raise AssertionError(f"주 실행 뒤 화면에 결과가 오지 않음: note_after_2s={NOTE2S[0]!r} post_log={NETLOG} page={info} server_current={bool(cur)} errs={getattr(pg, '_errs', None)}") from e
    for _ in range(100):
        cur = (_get(f"{base}/physics-api/api/session?id={sid}")["state"].get("result_refs") or {}).get("current")
        if cur:
            return cur
        pg.wait_for_timeout(200)
    raise AssertionError("현재 결과가 기록되지 않음")


def test_shelf_full_browser_flow(shelf_gateway):
    base, sess, prov, tmp = shelf_gateway
    phase = {"n": "A"}
    reqs = {k: [] for k in "ABCDEF"}
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(str(e)[:80])
        errs = []
        ctx = b.new_context(viewport={"width": 1440, "height": 900})
        ctx.on("request", lambda r: reqs[phase["n"]].append(f"{r.method} {r.url}"))
        st = ctx.new_page(); st.on("pageerror", lambda e: errs.append(str(e)))
        # A) Studio에서 문장으로 만들고 고친다
        st.goto(f"{base}/?project=prj-001")
        st.evaluate("document.getElementById('mm').open=true")
        st.click("#phb")                                                                         # 보가 없을 때 목록을 펼쳐 둔다: 빈 안내
        st.wait_for_function("document.getElementById('phl').textContent.includes('아직 보 구조가 없습니다')", timeout=20000)
        _send(st, "길이 600mm 깊이 20mm 폭 100mm 선반에 800N을 올려줘", 0, base)
        st.wait_for_selector("#phl a", timeout=20000)                                            # 보가 생기면 펼쳐 둔 목록이 스스로 바뀐다(예전 빈 안내가 남지 않는다)
        assert "아직 보 구조가 없습니다" not in st.inner_text("#phl")
        st.evaluate("document.getElementById('mm').open=true")
        st.click("#phb")
        s0 = _structures(base)[0]
        na = st.evaluate("[...document.querySelectorAll('a.nextact')].map(a=>[a.textContent,a.getAttribute('href'),a.getAttribute('target')])")
        assert len(na) == 1 and na[0][0] == "Physics에서 조건 설정" and s0["ref"]["id"] in na[0][1] and "project=prj-001" in na[0][1] and na[0][2] is None, na   # 결과 카드 아래 다음 행동 하나, 같은 탭
        s1 = [r for r in sess._all_results() if r["kind"] == "structure"][0]
        prov.r.append(_modify(s1["target_id"], depth=14))
        _send(st, "선반 깊이를 14mm로 바꿔줘", 1, base)
        structs = sorted([r for r in sess._all_results() if r["kind"] == "structure"], key=lambda r: r["version"])
        assert len(structs) == 2 and structs[1]["version"] == structs[0]["version"] + 1 and structs[1]["target_id"] == structs[0]["target_id"]
        v1, v2 = structs
        assert prov.calls == 2                                                                   # 대화 공급자는 만들기·수정 두 번뿐
        # B) 개정 v2를 Studio 목록에서, v1을 원본 보기의 편집 링크에서 Physics로 연다(주소 직행 아님)
        phase["n"] = "B"
        st.evaluate("document.getElementById('mm').open=true")
        st.click("#phb")
        st.wait_for_selector("#phl a", timeout=20000)
        pb = ctx.new_page(); pb.on("pageerror", lambda e: errs.append(str(e)))                   # 목록의 링크는 같은 탭에서 열린다. 두 개정을 나란히 보려는 사용자는 직접 새 탭에서 연다
        pb.goto(base + st.get_attribute("#phl a", "href") if st.get_attribute("#phl a", "href").startswith("/") else st.get_attribute("#phl a", "href"))
        sid_b = _confirm_open(pb)
        st.goto(f"{base}/?result={v1['id']}&project=prj-001")
        st.wait_for_selector("#vwo", timeout=20000)
        st.click("#vwo")                                                                         # 같은 탭에서 Physics로 이동한다
        st.wait_for_url(re.compile(r"/physics"), timeout=20000)
        pa = st
        sid_a = _confirm_open(pa)
        assert sid_a != sid_b
        lk_a = _get(f"{base}/physics-api/api/session?id={sid_a}")["state"]["link"]
        lk_b = _get(f"{base}/physics-api/api/session?id={sid_b}")["state"]["link"]
        assert lk_a["studio_result"]["id"] == v1["id"] and lk_b["studio_result"]["id"] == v2["id"]   # 두 검토가 각 개정을 가리킨다
        assert lk_a["world"]["target_id"] == lk_b["world"]["target_id"]
        assert [u for u in reqs["B"] if COMPUTE.search(u) and "/api/turn" not in u and "/api/chat" not in u] == []   # 열기·확인에는 계산 요청이 없다
        # C) 각 검토를 화면의 주 실행으로 계산
        phase["n"] = "C"
        cur_a = _run_main(pa, base, sid_a)
        cur_b = _run_main(pb, base, sid_b)
        assert cur_a["run_id"] != cur_b["run_id"] and cur_a["result_id"] != cur_b["result_id"]
        assert [u for u in reqs["C"] if re.search(r"/api/(beam|heat)\?", u)] == []               # 직접 계산이 아니라 서버 실행 작업이다
        # D) 화면의 비교: 변경한 조건과 스칼라 차이
        pb.reload()
        pb.wait_for_function("window.__reviewRun&&window.__reviewRun.scope()==='managed'", timeout=30000)
        pb.wait_for_selector("#revcmp:not([disabled])", timeout=20000)
        pb.click("#revcmp")
        pb.select_option("#revA", index=0)
        opts = pb.locator("#revA option").evaluate_all("els=>els.map(e=>e.value)")
        assert len(opts) == 2
        pb.select_option("#revA", opts[0]); pb.select_option("#revB", opts[1])
        pb.click("#revdo")
        pb.wait_for_selector("#revdiff p", timeout=20000)
        diff = pb.inner_text("#revdiff")
        assert "B − A 최대 처짐" in diff and "형상 개정" in diff                                   # 스칼라 차이와 개정 변화
        chg = pb.eval_on_selector("#revdiff", "e=>e.textContent")                                # 접힌 상세까지 포함
        assert "바뀐 조건 1건" in chg and ("깊이" in chg or "depth" in chg.lower()) and "14" in chg and "20" in chg   # 바뀐 조건(깊이 20→14)이 보인다
        # E) 고정 → FAB → Studio 복귀 → 새 계산 → 이전 고정 다시 열기
        phase["n"] = "D"
        pb.wait_for_selector("#fabpin", state="visible", timeout=10000)
        pb.evaluate("document.getElementById('fabpin').click()")
        pb.wait_for_function("/고정해 담았습니다/.test(document.getElementById('fabpinnote').textContent)", timeout=20000)
        board = _get(f"{base}/api/fab/board?project=prj-001")
        pins = [i for i in board["items"] if i.get("pin")]
        assert len(pins) == 1 and pins[0]["state"] == "ok" and pins[0]["pin_result_id"] == cur_b["result_id"]
        files = glob.glob(str(tmp / "**/fab_pins/pin-*.json"), recursive=True)
        assert len(files) == 1
        sha_before = hashlib.sha256(open(files[0], "rb").read()).hexdigest()
        stt, bundle = fem_store.read(cur_b)
        assert stt == "ok"
        max_b = bundle["payload"]["results"]["deflection"]["max_mm"]
        pb.goto(f"{base}/fab/board?project=prj-001")
        pb.wait_for_selector("a.b:has-text('Studio에서 이 보 보기')", timeout=15000)
        pb.click("a.b:has-text('Studio에서 이 보 보기')")
        pb.wait_for_url("**result=*")
        assert f"result={v2['id']}" in pb.url and "project=prj-001" in pb.url                    # 복귀한 큰 보기가 고정한 개정 v2
        # 새 계산(같은 검토를 다시 실행) 뒤에도 이전 고정은 그대로 열린다
        phase["n"] = "E"
        pb.goto(f"{base}/physics/?session={sid_b}&project=prj-001")
        pb.wait_for_function("window.__reviewRun&&window.__reviewRun.available()", timeout=30000)
        pb.wait_for_selector("#revrun:not([disabled])", timeout=20000)
        pb.click("#revrun")                                                                      # 같은 검토를 한 번 더 실행(새 계산)
        pb.wait_for_function("window.__reviewRun.reason()==='busy'", timeout=15000)
        pb.wait_for_function("window.__reviewRun.available()", timeout=90000)
        for _ in range(100):
            cur2 = (_get(f"{base}/physics-api/api/session?id={sid_b}")["state"].get("result_refs") or {}).get("current") or {}
            if cur2.get("run_id") and cur2["run_id"] != cur_b["run_id"]:
                break
            pb.wait_for_timeout(200)
        assert cur2.get("run_id") and cur2["run_id"] != cur_b["run_id"]                          # 새 계산이 실제로 있었다(현재 결과가 바뀜)
        phase["n"] = "F"
        pb.goto(base + pins[0]["open_url"])
        pb.wait_for_selector("text=읽기 전용", timeout=15000)
        txt = pb.inner_text("body")
        assert f"{max_b:.6g} mm" in txt and "계산하지 않았" in txt                               # 고정한 값(새 계산 값으로 바뀌지 않음)
        pb.click("summary:has-text('근거와 식별자')")
        txt = pb.inner_text("body")
        for want in (cur_b["run_id"], cur_b["result_id"], sid_b, v2["id"], pins[0]["pin_sha256"]):
            assert want in txt, want
        assert hashlib.sha256(open(files[0], "rb").read()).hexdigest() == sha_before             # 고정 파일 바이트 불변
        b.close()
    assert not errs, errs
    for ph in "DF":                                                                              # 고정·Studio 복귀(D)와 이전 고정 다시 열기(F)에는 계산·대화·이미지·S8 요청이 없다
        assert [u for u in reqs[ph] if COMPUTE.search(u)] == [], (ph, [u for u in reqs[ph] if COMPUTE.search(u)])
    assert prov.calls == 2
