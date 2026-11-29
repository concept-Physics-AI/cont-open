"""U4 화면 인수(브라우저 조작; 서버는 따로 띄운다. playwright 필요, 저장소 의존성 아님).
단계 1: 이미지·장면 만들기 → 장면을 돌려 '이 보기 저장'(새 version)·'지점 저장' 3개 → 400턴 넘기기 → 결과 모음에서 최초 결과 열기·원본 받기 해시 확인 → 프로젝트 둘 분리
단계 2(서버를 껐다 켠 뒤): 지점 목록 3개 복원 → 두 번째 지점에서 이어 하기(카메라·재생 위치 복원) → 새 요청 → 원래 흐름 지점으로 돌아와 원본 불변 확인
단계 3: (400턴 이상 채운 뒤) 결과 모음·최초 결과 원본 받기·프로젝트 둘 분리 — 실제 LLM으로 405턴을 보내지 않으려고 단계 1을 --no-bulk로 돌리고 대화 파일에 턴을 채운 뒤 서버를 다시 켜 실행한다
사용: python u4_screen.py <URL> <출력폴더> <라벨> <1|2|3> [--real] [--no-bulk] [--channel chrome]   (--real: 실제 LLM이 연결된 서버)"""
import hashlib, json, os, sys, urllib.request
from playwright.sync_api import sync_playwright

URL, OUT, LABEL, PHASE = sys.argv[1].rstrip("/"), sys.argv[2], sys.argv[3], sys.argv[4]
CHANNEL = sys.argv[sys.argv.index("--channel") + 1] if "--channel" in sys.argv else None
REAL = "--real" in sys.argv
NO_BULK = "--no-bulk" in sys.argv
os.makedirs(OUT, exist_ok=True)
STATE = os.path.join(OUT, "u4_state.json")
rec = {"label": LABEL, "url": URL, "phase": PHASE, "real_llm": REAL, "checks": {}}
SCENE_Q = "하이브리드 본딩 접근·정렬·접촉 장면을 보여줘."
IMG_Q = "뜨거운 컵에서 김이 나는 모습을 그림으로 보여줘."


def check(n, ok, d=""):
    rec["checks"][n] = {"ok": bool(ok), "detail": str(d)[:300]}


def get(path):
    with urllib.request.urlopen(URL + path, timeout=60) as r:
        return r.read()


def post(path, body):
    rq = urllib.request.Request(URL + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(rq, timeout=900) as r:
        return json.loads(r.read())


def settle(pg, n_cards, timeout=900000):
    pg.wait_for_function("n => document.querySelectorAll('#log .rc').length >= n && !document.querySelector('#log .st')", arg=n_cards, timeout=timeout)


def view_state(pg):
    return pg.evaluate("""() => new Promise(res => { const f = document.querySelector('#vws iframe'); const id = String(Math.random());
      const h = e => { if (e.data && e.data.cont === 'view-state' && e.data.id === id) { removeEventListener('message', h); res(e.data.state) } };
      addEventListener('message', h); f.contentWindow.postMessage({cont: 'get-view', id}, location.origin); setTimeout(() => res(null), 3000) })""")


with sync_playwright() as p:
    kw = {"headless": True}
    if CHANNEL:
        kw["channel"] = CHANNEL
    else:
        kw["args"] = ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]
    b = p.chromium.launch(**kw)
    ctx = b.new_context(viewport={"width": 1280, "height": 860}, record_video_dir=os.path.join(OUT, "video"), record_video_size={"width": 1280, "height": 860})
    pg = ctx.new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)[:200]))
    pg.on("response", lambda r: errs.append(f"HTTP {r.status} {r.url}") if r.status >= 400 else None)
    try:
        pg.goto(URL + "/"); pg.wait_for_selector("#log"); pg.wait_for_selector("#pj option", state="attached")
        if PHASE in ("1", "3"):
          if PHASE == "1":
            check("project_id_given_without_subject", pg.locator("#pj").input_value() == "prj-001")
            pg.fill("#t", IMG_Q); pg.click("#b"); settle(pg, 1)
            pg.fill("#t", SCENE_Q); pg.click("#b"); settle(pg, 2)
            res = json.loads(get("/api/results"))["results"]
            img = next(r for r in res if r["kind"] == "image")
            scn = next(r for r in res if r["kind"] == "scene")
            pg.screenshot(path=os.path.join(OUT, "u4_01_cards.png"))
            # 이미지 지점
            pg.locator("#log .rc").first.click(); pg.wait_for_selector("#vw:not([hidden])")
            pg.click("#vwk"); pg.wait_for_function("document.getElementById('vwmsg').textContent.includes('ckp-')")
            check("point1_saved_from_image", "ckp-001" in pg.locator("#vwmsg").inner_text(), pg.locator("#vwmsg").inner_text())
            pg.keyboard.press("Escape")
            # 장면: 돌리고 → 보기 저장(새 version) → 지점 저장 2개(카메라·단계)
            pg.locator("#log .rc").nth(1).click(); pg.wait_for_selector("#vws iframe")
            fr = pg.frame_locator("#vws iframe"); fr.locator("canvas").wait_for(timeout=30000)
            cv = fr.locator("canvas"); cv.focus()
            for _ in range(4):
                pg.keyboard.press("ArrowRight")
            pg.keyboard.press("+")
            s_before = view_state(pg)
            pg.click("#vwv"); pg.wait_for_function("document.getElementById('vwmsg').textContent.includes('version')")
            check("view_saved_as_new_version", "version 2" in pg.locator("#vwmsg").inner_text(), pg.locator("#vwmsg").inner_text())
            pg.click("#vwk"); pg.wait_for_function("document.getElementById('vwmsg').textContent.includes('ckp-002')")
            fr.locator(".stage").nth(1).click()
            s2 = view_state(pg)
            pg.click("#vwk"); pg.wait_for_function("document.getElementById('vwmsg').textContent.includes('ckp-003')")
            check("point_has_camera_and_playback", s_before and s2 and s2["playback_t"] > 0 and abs(s_before["azimuth"]) > 1, json.dumps([s_before, s2]))
            pg.screenshot(path=os.path.join(OUT, "u4_02_scene_saved.png"))
            pg.keyboard.press("Escape")
            vers = json.loads(get(f"/api/result/{scn['id']}/versions"))["versions"]
            check("version_chain_original_kept", [v["version"] for v in vers] == [1, 2] and vers[1]["parent"] == scn["id"] and all(v["status"] == "ok" for v in vers))
            json.dump({"img": img["id"], "scn": scn["id"]}, open(STATE, "w"))
          else:
            kept0 = json.load(open(STATE)); img = {"id": kept0["img"]}; scn = {"id": kept0["scn"]}
            img["sha256"] = next(r for r in json.loads(get("/api/results"))["results"] if r["id"] == img["id"])["sha256"]
          if PHASE == "1" and not NO_BULK:
            # 400턴 넘기기(화면 조작이 아닌 API 반복)
            for n in range(405):
                post("/api/turn", {"text": f"더미 말 {n}", "request_id": f"req-u4-bulk-{n:05d}", "wait": True})
          if PHASE == "3" or not NO_BULK:
            st = json.loads(get("/api/state"))
            check("turns_beyond_400_kept", st["turns_total"] > 400 and len(st["turns"]) == 60, f"저장된 턴 {st['turns_total']}, 화면 {len(st['turns'])}")
            pg.reload(); pg.wait_for_selector("#log")
            pg.click("#gb"); pg.wait_for_selector("#gal:not([hidden])"); pg.wait_for_selector("#galg button")
            pg.wait_for_function("document.querySelectorAll('#galg button').length >= 3")
            check("gallery_lists_all_results", pg.locator("#galn").inner_text().startswith("3 / 3"), pg.locator("#galn").inner_text())
            check("older_turns_notice", "저장되어 있으며" in pg.locator("#log").inner_text())
            pg.screenshot(path=os.path.join(OUT, "u4_03_gallery_after_400.png"))
            pg.locator("#galg button").last.click(); pg.wait_for_selector("#vw:not([hidden])")      # 가장 오래된 결과 = 최초 이미지
            first_id = pg.locator("#vwdl").text_content()
            check("first_result_opens_after_400", img["id"] in first_id, first_id[:120])
            href = pg.locator("#vwd").get_attribute("href")
            raw = get(href)
            check("first_result_download_hash_matches", hashlib.sha256(raw).hexdigest() == img["sha256"], href)
            pg.screenshot(path=os.path.join(OUT, "u4_04_first_result_after_400.png"))
            pg.keyboard.press("Escape"); pg.keyboard.press("Escape")
            # 프로젝트 둘 분리
            pg.once("dialog", lambda d: d.accept("두 번째 프로젝트"))
            pg.click("#np"); pg.wait_for_function("document.getElementById('pj').options.length === 2")
            check("second_project_selected", pg.locator("#pj").input_value() == "prj-002")
            check("second_project_empty", "안녕하세요" in pg.locator("#log").inner_text() and pg.locator("#gn").inner_text() == "")
            pg.fill("#t", "두 번째 프로젝트에서 안녕"); pg.click("#b")
            pg.wait_for_function("document.querySelector('#log').innerText.includes('두 번째 프로젝트에서 안녕') && !document.querySelector('#log .st')", timeout=900000)
            pg.select_option("#pj", "prj-001"); pg.wait_for_function("document.getElementById('gn').textContent.includes('3')")
            check("first_project_unchanged", "두 번째 프로젝트에서 안녕" not in pg.locator("#log").inner_text() and pg.locator("#gn").inner_text() == "(3)")
            pg.screenshot(path=os.path.join(OUT, "u4_05_projects.png"))
        else:
            kept = {"turns_total": json.loads(get("/api/state"))["turns_total"]}
            pg.click("#pb"); pg.wait_for_selector("#pts:not([hidden])"); pg.wait_for_selector("#ptsl .cap1 button")
            check("three_points_restored_after_restart", pg.locator("#ptsl .cap1 button").count() >= 3, pg.locator("#ptsl").inner_text()[:200])
            res_before = json.loads(get("/api/results"))
            pg.screenshot(path=os.path.join(OUT, "u4_06_points_after_restart.png"))
            # 최신순이므로 ckp-002는 두 번째 아래쪽: 이름으로 찾는다
            pg.locator("#ptsl .cap1", has_text="ckp-002").locator("button").click()
            pg.wait_for_selector("#vws iframe"); fr = pg.frame_locator("#vws iframe"); fr.locator("canvas").wait_for(timeout=30000)
            pg.wait_for_timeout(1500)
            sv = view_state(pg)
            pt = json.loads(get("/api/points"))["points"]
            p2 = next(x for x in pt if x["id"] == "ckp-002")
            check("camera_restored_from_point", sv and abs(sv["azimuth"] - p2["camera"]["azimuth"]) < 1.0 and abs(sv["elevation"] - p2["camera"]["elevation"]) < 1.0, json.dumps([sv, p2["camera"]]))
            pg.screenshot(path=os.path.join(OUT, "u4_07_resumed_view.png"))
            pg.keyboard.press("Escape")
            pg.fill("#t", "이 지점에서 다시 말해 볼게요"); pg.click("#b")
            pg.wait_for_function("document.querySelector('#log').innerText.includes('이 지점에서 다시 말해 볼게요') && !document.querySelector('#log .st')", timeout=900000)
            st = json.loads(get("/api/state"))
            check("branch_notice_shown", pg.locator("#brn").is_visible())
            check("new_work_branches_without_losing_original", st["branched"] and st["turns_total"] < kept["turns_total"], f"흐름 {st['turns_total']}턴 (원래 {kept['turns_total']}턴), 다른 갈래 {st['other_turns']}턴")
            res_after = json.loads(get("/api/results"))
            check("results_unchanged_by_branch", [r["id"] for r in res_after["results"]] == [r["id"] for r in res_before["results"]] and all(r["status"] == "ok" for r in res_after["results"]))
            pg.screenshot(path=os.path.join(OUT, "u4_08_branch.png"))
            pts = json.loads(get("/api/points"))["points"]
            auto = [x for x in pts if x["auto"]]
            check("original_tip_kept_as_point", len(auto) >= 1, str(len(auto)))
            pg.click("#pb"); pg.wait_for_selector("#ptsl .cap1 button")
            pg.locator("#ptsl .cap1", has_text="이어 하기 전 위치").first.locator("button").click()
            pg.wait_for_function("!document.querySelector('#log').innerText.includes('이 지점에서 다시 말해 볼게요')")
            st2 = json.loads(get("/api/state"))
            check("return_to_original_line", st2["turns_total"] == kept["turns_total"] and st2["other_turns"] == 1, f"{st2['turns_total']}턴, 다른 갈래 {st2['other_turns']}턴")
    finally:
        rec["page_errors"] = errs
        ctx.close(); b.close()
rec["all_ok"] = all(c["ok"] for c in rec["checks"].values()) and not [e for e in rec["page_errors"] if "favicon" not in e]
json.dump(rec, open(os.path.join(OUT, f"u4_report_phase{PHASE}.json"), "w"), ensure_ascii=False, indent=1)
print(json.dumps({k: v["ok"] for k, v in rec["checks"].items()}, ensure_ascii=False), "all_ok=", rec["all_ok"], "errors=", rec["page_errors"])
sys.exit(0 if rec["all_ok"] else 1)
