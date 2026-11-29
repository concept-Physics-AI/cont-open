"""U2 화면 인수(브라우저 조작; 서버는 따로 띄운다. playwright 필요, 저장소 의존성 아님).
생성 중 상태 조회·기존 결과 열기·화면 이동·새로고침·취소·중복 없음을 확인하고 report.json·스크린샷·영상을 남긴다.
사용: python u2_screen.py <URL> <출력폴더> <라벨> [--real] [--channel chrome]   (--real: 실제 LLM·모델이 연결된 서버)"""
import json, os, sys, time, urllib.request
from playwright.sync_api import sync_playwright

URL, OUT, LABEL = sys.argv[1].rstrip("/"), sys.argv[2], sys.argv[3]
CHANNEL = sys.argv[sys.argv.index("--channel") + 1] if "--channel" in sys.argv else None
os.makedirs(OUT, exist_ok=True)
rec = {"label": LABEL, "url": URL, "real_model": "--real" in sys.argv, "checks": {}, "latency_ms": {}}
IMGQ = "뜨거운 컵에서 김이 나는 모습을 그림으로 보여줘."


def check(n, ok, d=""):
    rec["checks"][n] = {"ok": bool(ok), "detail": d}


def get(path):
    t0 = time.perf_counter()
    with urllib.request.urlopen(URL + path, timeout=30) as r:
        body = r.read()
    return (time.perf_counter() - t0) * 1000, body


def post(path, body):
    rq = urllib.request.Request(URL + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(rq, timeout=30) as r:
        return json.loads(r.read())


def active(pg):
    return pg.locator("#log .st").count()


def done(pg, n, timeout=900000):
    pg.wait_for_function("n => document.querySelectorAll('#log .rc').length >= n && !document.querySelector('#log .st')", arg=n, timeout=timeout)


with sync_playwright() as p:
    kw = {"headless": True}
    if CHANNEL:
        kw["channel"] = CHANNEL
    b = p.chromium.launch(**kw)
    ctx = b.new_context(viewport={"width": 1280, "height": 860}, record_video_dir=os.path.join(OUT, "video"), record_video_size={"width": 1280, "height": 860})
    pg = ctx.new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)[:200]))
    pg.on("response", lambda r: errs.append(f"HTTP {r.status} {r.url}") if r.status >= 400 else None)
    posts = []
    pg.on("request", lambda r: posts.append(r.url) if r.method == "POST" and r.url.endswith("/api/turn") else None)
    try:
        pg.goto(URL + "/"); pg.wait_for_selector("#log")
        # 1) 첫 이미지
        pg.fill("#t", IMGQ); pg.click("#b"); done(pg, 1)
        check("first_image_card", pg.locator("#log .rc").count() == 1)
        # 2) 두 번째 이미지 요청 → 생성 중 상태 줄
        pg.fill("#t", IMGQ + " 한 번 더."); pg.click("#b")
        pg.wait_for_selector("#log .st", timeout=60000)
        pg.wait_for_function("() => { const e = document.querySelector('#log .st'); return !!e && /만들고 있습니다|준비하고 있습니다/.test(e.textContent) }", timeout=600000)
        st_text = pg.locator("#log .st").inner_text()
        check("status_line_shown", "취소" in st_text, st_text)
        check("status_line_single", pg.locator("#log .st").count() == 1)
        check("no_fake_progress", "%" not in st_text)
        pg.screenshot(path=os.path.join(OUT, "u2_01_generating.png"))
        # 3) 생성 중 조회 지연
        for name, path in (("state", "/api/state"), ("images", "/api/images"), ("image", "/api/image/" + json.loads(get("/api/images")[1])["images"][0]["id"])):
            ms, _ = get(path); rec["latency_ms"][name] = round(ms, 1)
        check("queries_fast_during_generation", max(rec["latency_ms"].values()) < 1000, str(rec["latency_ms"]))
        # 4) 생성 중 기존 결과 확대·닫기, 결과 모음
        pg.locator("#log .rc").first.click(); pg.wait_for_selector("#vw:not([hidden])")
        pg.screenshot(path=os.path.join(OUT, "u2_02_open_old_result_while_generating.png"))
        pg.keyboard.press("Escape")
        check("viewer_closed_not_cancel", active(pg) == 1)
        pg.click("#gb"); pg.wait_for_selector("#gal:not([hidden])"); pg.keyboard.press("Escape")
        # 5) 새로고침: 같은 작업, 추가 생성 없음
        jid_before = pg.locator("#log .st").get_attribute("data-job"); n_posts = len(posts)
        pg.reload(); pg.wait_for_selector("#log .st", timeout=30000)
        check("reload_same_job", pg.locator("#log .st").get_attribute("data-job") == jid_before, jid_before)
        check("reload_no_new_post", len(posts) == n_posts)
        # 6) Studio → Physics → Studio
        if pg.locator("a[href='/physics']").count():
            pg.locator("a[href='/physics']").first.click(); pg.wait_for_load_state()
            pg.go_back(); pg.wait_for_selector("#log")
            check("navigate_back_same_job", pg.locator("#log .st").count() == 1 and pg.locator("#log .st").get_attribute("data-job") == jid_before)
        done(pg, 2)
        check("completed_in_place_as_card", pg.locator("#log .rc").count() == 2)
        st = json.loads(get("/api/state")[1])
        check("one_turn_per_request", sum(1 for t in st["turns"] if t["kind"] == "image") == 2)
        pg.screenshot(path=os.path.join(OUT, "u2_03_completed.png"))
        # 7) 취소(실행 중)
        pg.fill("#t", IMGQ + " 취소해 볼 그림."); pg.click("#b")
        pg.wait_for_function("() => document.querySelector('#log .st') && /만들고 있습니다/.test(document.querySelector('#log .st').textContent)", timeout=600000)
        pg.click("#log .st button")
        pg.wait_for_function("() => !document.querySelector('#log .st')", timeout=600000)
        st2 = json.loads(get("/api/state")[1])
        last = st2["jobs"]["recent"][-1]
        check("running_cancel_outcome_matches", last["status"] in ("cancelled", "completed"), last["status"] + " " + " / ".join(last["notes"]))
        n_img = sum(1 for t in st2["turns"] if t["kind"] == "image")
        check("cancelled_not_applied_as_completion", (last["status"] == "cancelled" and n_img == 2) or (last["status"] == "completed" and n_img == 3), f"{last['status']} images={n_img}")
        pg.screenshot(path=os.path.join(OUT, "u2_04_after_cancel.png"))
        # 8) 취소 뒤 다음 요청
        pg.fill("#t", "안녕하세요"); pg.click("#b")
        pg.wait_for_selector("#log .st", timeout=60000)                      # 먼저 작업이 등록돼 상태 줄이 보인 뒤
        pg.wait_for_function("() => !document.querySelector('#log .st')", timeout=900000)   # 끝날 때까지(LLM을 다시 올리는 시간 포함)
        last_turn = json.loads(get("/api/state")[1])["turns"][-1]
        check("next_request_works_after_cancel", last_turn["kind"] == "chat" and last_turn["text"] == "안녕하세요", last_turn["kind"])
        # 9) U1 회귀
        pg.locator("#log .rc").first.click(); pg.wait_for_selector("#vw:not([hidden])")
        check("u1_enlarge_works", pg.evaluate("document.querySelector('#vws img').naturalWidth") > 0)
        pg.keyboard.press("Escape")
        pg.set_viewport_size({"width": 390, "height": 800}); pg.screenshot(path=os.path.join(OUT, "u2_05_mobile.png"))
    finally:
        rec["errors"] = errs
        check("no_browser_errors", not errs, "; ".join(errs[:3]))
        ctx.close(); b.close()
rec["all_ok"] = all(c["ok"] for c in rec["checks"].values())
json.dump(rec, open(os.path.join(OUT, "report.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(json.dumps({k: v["ok"] for k, v in rec["checks"].items()}, ensure_ascii=False), "latency", rec["latency_ms"])
sys.exit(0 if rec["all_ok"] else 1)
