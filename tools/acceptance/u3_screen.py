"""U3 화면 인수(브라우저 조작; 서버는 따로 띄운다. playwright 필요, 저장소 의존성 아님).
장면 요청 → 결과 카드 → 확대 보기(3D 회전·확대·부품 선택·4D 단계 재생) → 닫기·포커스 복귀 → 새로고침 복원 → Physics에서 같은 결과 ID로 열기 → U1 이미지 회귀.
사용: python u3_screen.py <URL> <출력폴더> <라벨> [--real] [--channel chrome]   (--real: 실제 LLM이 연결된 서버)"""
import hashlib, json, os, sys, urllib.request
from playwright.sync_api import sync_playwright

URL, OUT, LABEL = sys.argv[1].rstrip("/"), sys.argv[2], sys.argv[3]
CHANNEL = sys.argv[sys.argv.index("--channel") + 1] if "--channel" in sys.argv else None
os.makedirs(OUT, exist_ok=True)
rec = {"label": LABEL, "url": URL, "real_llm": "--real" in sys.argv, "checks": {}}
SCENE_Q = "하이브리드 본딩 접근·정렬·접촉 장면을 보여줘."
IMG_Q = "뜨거운 컵에서 김이 나는 모습을 그림으로 보여줘."


def check(n, ok, d=""):
    rec["checks"][n] = {"ok": bool(ok), "detail": str(d)[:300]}


def get(path):
    with urllib.request.urlopen(URL + path, timeout=30) as r:
        return r.read()


def settle(pg, n_cards, timeout=900000):
    pg.wait_for_function("n => document.querySelectorAll('#log .rc').length >= n && !document.querySelector('#log .st')", arg=n_cards, timeout=timeout)


def canvas_hash(fr):
    return hashlib.sha256(fr.locator("canvas").screenshot()).hexdigest()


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
        pg.goto(URL + "/"); pg.wait_for_selector("#log")
        # 1) 장면 요청 → 카드
        pg.fill("#t", SCENE_Q); pg.click("#b"); settle(pg, 1)
        card = pg.locator("#log .rc").first
        sid = json.loads(get("/api/results"))["results"][0]["id"]
        check("scene_card_shown", "장면" in card.inner_text() and sid.startswith("scn-"), card.inner_text().replace("\n", " "))
        check("scene_card_labels_not_calculation", "설명용" in pg.locator("#log").inner_text())
        check("scene_card_thumbnail_renders", pg.evaluate("document.querySelector('#log .rc img').naturalWidth") > 0, "미리 그림이 깨지지 않고 그려졌는지")
        pg.screenshot(path=os.path.join(OUT, "u3_01_scene_card.png"))
        # 2) 확대 보기: 같은 뷰어에서 3D
        card.click(); pg.wait_for_selector("#vw:not([hidden])"); pg.wait_for_selector("#vws iframe")
        fr = pg.frame_locator("#vws iframe")
        fr.locator("canvas").wait_for(timeout=30000)
        check("viewer_title_and_info", "장면" in pg.locator("#vwt").inner_text() and sid in pg.locator("#vwdl").text_content(), pg.locator("#vwdl").text_content()[:120])
        check("no_image_only_buttons", not pg.locator("#vwd").is_visible() and not pg.locator("#vwf").is_visible())
        gl_ok = fr.locator(".msg").inner_text().strip() == ""
        check("webgl_available", gl_ok, fr.locator(".msg").inner_text())
        pg.wait_for_timeout(800)
        pg.screenshot(path=os.path.join(OUT, "u3_02_enlarged_3d.png"))
        if gl_ok:
            h0 = canvas_hash(fr)
            box = fr.locator("canvas").bounding_box()
            pg.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2); pg.mouse.down()
            pg.mouse.move(box["x"] + box["width"] / 2 + 140, box["y"] + box["height"] / 2 - 40, steps=12); pg.mouse.up()
            pg.wait_for_timeout(500)
            h1 = canvas_hash(fr)
            check("rotate_changes_view", h0 != h1)
            pg.screenshot(path=os.path.join(OUT, "u3_03_rotated.png"))
            pg.mouse.wheel(0, -400); pg.wait_for_timeout(400)
            check("zoom_changes_view", canvas_hash(fr) != h1)
            fr.locator("button.cam").click(); pg.wait_for_timeout(400)
            check("camera_reset_restores_view", canvas_hash(fr) == h0)
            # 4D 재생: 단계 버튼과 재생
            fr.locator("button.stage").nth(2).click(); pg.wait_for_timeout(500)
            h_contact = canvas_hash(fr)
            fr.locator("button.stage").nth(0).click(); pg.wait_for_timeout(500)
            h_approach = canvas_hash(fr)
            check("stage_changes_scene", h_contact != h_approach)
            pg.screenshot(path=os.path.join(OUT, "u3_04_stage_approach.png"))
            v0 = fr.locator("input[type=range]").input_value()
            fr.locator("button.play").click(); pg.wait_for_timeout(1500)
            v1 = fr.locator("input[type=range]").input_value()
            check("playback_advances", float(v1) > float(v0), f"{v0}->{v1}")
            fr.locator("button.play").click()
            check("playback_label_says_not_physical_time", "물리 시간이 아닙니다" in fr.locator(".sub").first.inner_text() or "물리 시간이 아닙니다" in fr.locator("body").inner_text())
            # 부품 선택
            fr.locator("button.key").first.click(); pg.wait_for_timeout(300)
            check("part_select_toggles", fr.locator("button.key").first.get_attribute("aria-pressed") == "true")
            pg.screenshot(path=os.path.join(OUT, "u3_05_part_selected.png"))
        # 3) 닫기·포커스 복귀
        pg.keyboard.press("Escape")                                   # 포커스가 장면 틀 안에 있어도 닫혀야 한다
        try:
            pg.wait_for_selector("#vw", state="hidden", timeout=5000)
        except Exception:
            pass
        check("close_returns_to_card", pg.locator("#vw").is_hidden() and pg.evaluate("document.activeElement.classList.contains('rc')"),
              f"hidden={pg.locator('#vw').is_hidden()} active={pg.evaluate('document.activeElement.className')}")
        # 4) 이미지도 같은 목록·뷰어 (U1 회귀)
        pg.fill("#t", IMG_Q); pg.click("#b"); settle(pg, 2)
        pg.locator("#log .rc").nth(1).click(); pg.wait_for_selector("#vws img")
        check("u1_image_enlarge_still_works", pg.evaluate("document.querySelector('#vws img').naturalWidth") > 0)
        pg.keyboard.press("ArrowLeft"); pg.wait_for_selector("#vws iframe")
        check("prev_next_moves_between_image_and_scene", pg.locator("#vwt").inner_text().startswith("장면"))
        pg.keyboard.press("Escape")
        # 5) 새로고침 복원
        pg.reload(); pg.wait_for_selector("#log .rc")
        check("reload_restores_both_cards", pg.locator("#log .rc").count() == 2)
        pg.locator("#log .rc").first.click(); pg.wait_for_selector("#vws iframe")
        check("reload_scene_opens_same_id", sid in pg.locator("#vwdl").text_content())
        # 6) 결과 모음
        pg.keyboard.press("Escape"); pg.click("#gb"); pg.wait_for_selector("#gal:not([hidden])")
        check("gallery_lists_both_kinds", pg.locator("#galg button").count() == 2, pg.locator("#galn").inner_text())
        check("gallery_thumbnails_render", pg.evaluate("[...document.querySelectorAll('#galg img')].every(i=>i.complete&&i.naturalWidth>0)"))
        pg.screenshot(path=os.path.join(OUT, "u3_06_gallery.png")); pg.keyboard.press("Escape")
        # 7) Physics에서 같은 결과 ID로 열기
        pg.locator("#log .rc").first.click(); pg.wait_for_selector("#vwo:not([hidden])")
        href = pg.locator("#vwo").get_attribute("href")
        check("physics_link_has_same_id", href.endswith(sid), href)
        pg.locator("#vwo").click(); pg.wait_for_selector("#vws iframe", timeout=30000)
        check("physics_opens_same_result_id", "/physics" in pg.url and sid in pg.locator("#vwdl").text_content(), pg.url)
        pg.frame_locator("#vws iframe").locator("canvas").wait_for(timeout=30000)
        pg.wait_for_timeout(600)
        pg.screenshot(path=os.path.join(OUT, "u3_07_physics_same_result.png"))
        pg.keyboard.press("Escape")
        check("physics_panel_lists_result", pg.locator("#srl button").count() == 2)
        check("physics_panel_thumbnails_render", pg.evaluate("[...document.querySelectorAll('#srl img')].every(i=>i.complete&&i.naturalWidth>0)"))
        # 8) Studio → Physics → Studio 이동 뒤에도 같은 결과
        pg.locator("a[href='/']").first.click(); pg.wait_for_selector("#log .rc")
        check("back_to_studio_keeps_results", pg.locator("#log .rc").count() == 2)
        # 모바일
        pg.set_viewport_size({"width": 390, "height": 800}); pg.locator("#log .rc").first.click(); pg.wait_for_selector("#vws iframe"); pg.wait_for_timeout(700)
        pg.screenshot(path=os.path.join(OUT, "u3_08_mobile.png"))
    finally:
        rec["errors"] = errs
        check("no_browser_errors", not errs, "; ".join(errs[:3]))
        ctx.close(); b.close()
rec["all_ok"] = all(c["ok"] for c in rec["checks"].values())
json.dump(rec, open(os.path.join(OUT, "report.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(json.dumps({k: v["ok"] for k, v in rec["checks"].items()}, ensure_ascii=False))
for k, v in rec["checks"].items():
    if not v["ok"]:
        print("FAIL", k, v["detail"])
sys.exit(0 if rec["all_ok"] else 1)
