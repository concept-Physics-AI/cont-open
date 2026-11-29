"""U1 화면 인수(브라우저 조작 스크립트; 서버·모델 연결은 따로 띄운다. playwright 필요, 저장소 의존성 아님): 실제 이미지 두 장 생성 → 각각 확대 → 닫고 후속 대화 → 새로고침 후 복원.
사용: python u1_screen.py <URL> <출력폴더> <라벨> [--headed] [--channel chrome]
서버는 따로 띄운다. 이 스크립트는 브라우저만 조작하고 결과를 JSON·스크린샷·영상으로 남긴다."""
import json, os, sys, time, hashlib, urllib.request
from playwright.sync_api import sync_playwright

URL, OUT, LABEL = sys.argv[1].rstrip("/"), sys.argv[2], sys.argv[3]
HEADED = "--headed" in sys.argv
CHANNEL = sys.argv[sys.argv.index("--channel") + 1] if "--channel" in sys.argv else None
os.makedirs(OUT, exist_ok=True)
rec = {"label": LABEL, "url": URL, "steps": [], "checks": {}}
Q_A = "뜨거운 컵에서 김이 나는 모습을 그림으로 보여줘."
Q_B = "눈 덮인 산 위로 해가 뜨는 모습을 그림으로 보여줘."


def shot(pg, name):
    pg.screenshot(path=os.path.join(OUT, name + ".png"))


def check(name, ok, detail=""):
    rec["checks"][name] = {"ok": bool(ok), "detail": detail}


def say(pg, text, tag, want_cards=None, timeout=900000):
    n = pg.locator("#log .m.a").count()
    pg.fill("#t", text)
    pg.click("#b")
    t0 = time.time()
    pg.wait_for_function("n => document.querySelectorAll('#log .m.a').length > n && !document.querySelector('#log .m.a:last-child').textContent.includes('답하는 중')", arg=n, timeout=timeout)
    last = pg.locator("#log .m.a").last
    rec["steps"].append({"step": tag, "user": text, "reply": last.inner_text()[:600], "seconds": round(time.time() - t0, 1), "refused": "refused" in (last.get_attribute("class") or "")})
    if want_cards is not None:
        check(tag + "_cards", pg.locator("#log .rc").count() == want_cards, f"cards={pg.locator('#log .rc').count()}")
    shot(pg, tag)


def viewer_state(pg):
    return pg.evaluate("""() => {const v=document.getElementById('vw');const im=v.querySelector('#vws img');
      return {open:!v.hidden,title:document.getElementById('vwt').textContent,badge:document.getElementById('vwb').textContent,
      w:im?im.naturalWidth:0,h:im?im.naturalHeight:0,src:im?im.getAttribute('src'):null,box:v.querySelector('.box').getBoundingClientRect().toJSON(),vh:innerHeight,vw:innerWidth}}""")


def focus_is(pg, locator_selector, index):
    return pg.evaluate("([s,i]) => document.activeElement === document.querySelectorAll(s)[i]", [locator_selector, index])


with sync_playwright() as p:
    kw = {"headless": not HEADED}
    if CHANNEL:
        kw["channel"] = CHANNEL
    b = p.chromium.launch(**kw)
    ctx = b.new_context(viewport={"width": 1280, "height": 860}, record_video_dir=os.path.join(OUT, "video"), record_video_size={"width": 1280, "height": 860})
    pg = ctx.new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)[:200]))
    pg.on("console", lambda m: errs.append("console:" + m.text[:200]) if m.type == "error" else None)
    pg.on("response", lambda r: errs.append(f"HTTP {r.status} {r.url}") if r.status >= 400 else None)
    try:
        pg.goto(URL + "/")
        pg.wait_for_selector("#log")
        env0 = pg.evaluate("() => fetch('/api/state').then(r=>r.json()).then(s=>({build:s.build,llm:s.llm,caps:s.capabilities.map(c=>c.name+':'+c.state)}))")
        rec["env"] = env0
        check("first_screen_neutral", "안녕하세요" in pg.inner_text("#log") and pg.locator("#log .rc").count() == 0 and "볼트" not in pg.content() and "본딩" not in pg.content())
        check("no_floating_side_panel", pg.locator("aside").count() == 0)
        shot(pg, "00_first")
        say(pg, "안녕.", "1_greet")
        say(pg, "뜨거운 컵이 식는 이유가 궁금해.", "2_explain")
        say(pg, Q_A, "3_image_A", want_cards=1)
        say(pg, Q_B, "4_image_B", want_cards=2)
        pg.wait_for_function("() => [...document.querySelectorAll('#log .rc img')].every(i=>i.complete&&i.naturalWidth>0)", timeout=60000)
        shot(pg, "4b_two_cards")
        cards = pg.locator("#log .rc")
        # A 확대 → Escape로 닫기 → 포커스 복원
        cards.nth(0).click()
        st = viewer_state(pg)
        check("A_opens", st["open"] and st["w"] > 0 and st["title"] == "이미지 1", json.dumps(st, ensure_ascii=False)[:200])
        a_src = st["src"]
        shot(pg, "5_viewer_A")
        pg.keyboard.press("Escape")
        check("A_closed_by_escape", not viewer_state(pg)["open"])
        check("A_focus_restored", focus_is(pg, "#log .rc", 0))
        # B 확대 → 닫기 단추로 닫기
        cards.nth(1).click()
        st = viewer_state(pg)
        check("B_opens", st["open"] and st["w"] > 0 and st["title"] == "이미지 2" and st["src"] != a_src, json.dumps(st, ensure_ascii=False)[:200])
        shot(pg, "6_viewer_B")
        pg.click("#vwx")
        check("B_closed_by_button", not viewer_state(pg)["open"])
        check("B_focus_restored", focus_is(pg, "#log .rc", 1))
        # A 다시 열어 다음/확대/맞춤/실행 정보
        cards.nth(0).click()
        check("viewer_nav_visible_for_two", pg.locator("#vwn").is_visible() and pg.locator("#vwp").is_visible())
        pg.click("#vwn")
        check("next_goes_to_B", viewer_state(pg)["title"] == "이미지 2")
        pg.click("#vwa")
        w1 = pg.evaluate("() => document.querySelector('#vws img').getBoundingClientRect().width")
        pg.click("#vwf")
        w2 = pg.evaluate("() => document.querySelector('#vws img').getBoundingClientRect().width")
        check("zoom_and_fit_change_size", w1 != w2, f"zoomed={w1:.0f} fit={w2:.0f}")
        pg.click("#vwi summary")
        info = pg.inner_text("#vwdl")
        rec["viewer_info_B"] = info
        check("run_info_has_model_seed_hash", all(k in info for k in ("모델", "seed", "해시", "결과 ID")), info[:200])
        dl = pg.get_attribute("#vwd", "href")
        data = urllib.request.urlopen(URL + dl).read()
        check("download_link_is_original_png", data[:4] == b"\x89PNG" and len(data) > 1000, f"{len(data)} bytes sha12={hashlib.sha256(data).hexdigest()[:12]}")
        shot(pg, "7_viewer_info")
        pg.keyboard.press("Escape")
        # 닫고 후속 대화
        say(pg, "방금 만든 두 이미지는 각각 무엇을 묘사한 거야?", "8_followup_after_close", want_cards=2)
        # 결과 모음
        pg.click("#gb")
        pg.wait_for_selector("#galg button")
        check("gallery_lists_two", pg.locator("#galg button").count() == 2 and "2" in pg.inner_text("#galn"), pg.inner_text("#galn"))
        check("gallery_more_button_hidden_when_all_loaded", not pg.locator("#galm").is_visible())
        shot(pg, "9_gallery")
        pg.locator("#galg button").nth(1).click()
        check("gallery_open_oldest", viewer_state(pg)["title"] == "이미지 1")
        pg.keyboard.press("Escape")
        check("gallery_still_open_after_viewer_close", pg.evaluate("() => !document.getElementById('gal').hidden"))
        check("gallery_focus_back_on_thumb", focus_is(pg, "#galg button", 1))
        pg.keyboard.press("Escape")
        check("gallery_closed", pg.evaluate("() => document.getElementById('gal').hidden"))
        # 새로고침 복원
        before_turns = pg.evaluate("() => fetch('/api/state').then(r=>r.json()).then(s=>s.turns.length)")
        pg.reload()
        pg.wait_for_selector("#log .rc")
        pg.wait_for_function("() => [...document.querySelectorAll('#log .rc img')].every(i=>i.complete&&i.naturalWidth>0)", timeout=60000)
        n_cards = pg.locator("#log .rc").count()
        after_turns = pg.evaluate("() => fetch('/api/state').then(r=>r.json()).then(s=>s.turns.length)")
        check("reload_restores_two_cards", n_cards == 2, f"cards={n_cards}")
        check("reload_does_not_add_turns", before_turns == after_turns, f"{before_turns}->{after_turns}")
        pg.locator("#log .rc").nth(0).click()
        sa = viewer_state(pg)
        pg.keyboard.press("Escape")
        pg.locator("#log .rc").nth(1).click()
        sb = viewer_state(pg)
        pg.keyboard.press("Escape")
        check("reload_A_B_reopen_same_files", sa["src"] == a_src and sb["w"] > 0 and sa["src"] != sb["src"], f"A={sa['src']} B={sb['src']}")
        shot(pg, "10_after_reload")
        # 탭 왕복(보이기/숨기기 이벤트)으로 중복 전송이 없는지
        pg.evaluate("() => {document.dispatchEvent(new Event('visibilitychange'));window.dispatchEvent(new Event('focus'));window.dispatchEvent(new Event('blur'))}")
        pg.wait_for_timeout(500)
        t3 = pg.evaluate("() => fetch('/api/state').then(r=>r.json()).then(s=>s.turns.length)")
        check("tab_roundtrip_no_duplicate", t3 == after_turns, f"{after_turns}->{t3}")
        # 키보드만으로 열고 닫기
        pg.evaluate("() => document.getElementById('t').blur()")
        got = False
        for _ in range(40):
            pg.keyboard.press("Tab")
            if pg.evaluate("() => document.activeElement && document.activeElement.classList.contains('rc')"):
                got = True
                break
        pg.keyboard.press("Enter")
        opened = viewer_state(pg)["open"]
        pg.keyboard.press("Escape")
        check("keyboard_only_open_close", got and opened and not viewer_state(pg)["open"])
        # 390px 모바일
        pg.set_viewport_size({"width": 390, "height": 844})
        pg.wait_for_timeout(300)
        shot(pg, "11_mobile_chat")
        inp = pg.locator("#t").bounding_box()
        check("mobile_input_visible", inp and inp["y"] + inp["height"] <= 844 and inp["x"] >= 0 and inp["x"] + inp["width"] <= 390, str(inp))
        pg.locator("#log .rc").nth(0).click()
        sm = viewer_state(pg)
        shot(pg, "12_mobile_viewer")
        bx = sm["box"]
        check("mobile_viewer_fullscreen", abs(bx["width"] - 390) < 2 and abs(bx["height"] - 844) < 2, f"{bx['width']:.0f}x{bx['height']:.0f}")
        pg.keyboard.press("Escape")
        check("no_page_errors", not errs, "; ".join(errs[:3]))
    except Exception as e:
        rec["error"] = f"{type(e).__name__}: {str(e)[:500]}"
        try:
            shot(pg, "zz_error")
        except Exception:
            pass
    finally:
        vpath = pg.video.path() if pg.video else None
        ctx.close()
        b.close()
        rec["video"] = vpath
rec["all_ok"] = "error" not in rec and all(c["ok"] for c in rec["checks"].values())
json.dump(rec, open(os.path.join(OUT, "report.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("ALL_OK" if rec["all_ok"] else "FAIL", [k for k, c in rec["checks"].items() if not c["ok"]], rec.get("error", ""))
