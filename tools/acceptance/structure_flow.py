"""Studio 관 흐름 화면 인수 스크립트(실제 LLM·실제 Chrome): 인사 → 관 단면 → 확대 → 수정 → 이전 버전 비교 → 지점 저장 → (서버 재시작) → 복원 → Physics.

사용: python structure_flow.py phase1 OUT_DIR [URL]   /   python structure_flow.py phase2 OUT_DIR [URL]
phase1과 phase2 사이에 서버를 같은 --root로 다시 켠다. 결과(JSON)·스크린샷·영상은 OUT_DIR에 쓴다. 결과를 합격으로 바꾸지 않는다: 관찰한 값만 적는다.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:8781"
SAY = ["안녕", "가운데가 좁은 관을 단면으로 보여줘.", "가운데 반지름을 8mm로 바꿔줘."]


def api(path: str) -> dict:
    with urlopen(URL + path, timeout=30) as r:
        return json.loads(r.read())


def send(page, text: str, expect_a: int, shot: Path | None = None, timeout: int = 240) -> float:
    t0 = time.time()
    page.fill("#t", text)
    page.click("#b")
    page.wait_for_function("n => document.querySelectorAll('#log .m.a:not(.st)').length >= n", arg=expect_a, timeout=timeout * 1000)
    dt = round(time.time() - t0, 1)
    page.wait_for_timeout(300)
    if shot:
        page.screenshot(path=str(shot))
    return dt


def phase1(out: Path) -> dict:
    res: dict = {"phase": 1, "url": URL, "steps": []}
    with sync_playwright() as p:
        br = p.chromium.launch(channel="chrome") if False else p.chromium.launch()
        ctx = br.new_context(viewport={"width": 1280, "height": 800}, record_video_dir=str(out / "video1"), record_video_size={"width": 1280, "height": 800})
        pg = ctx.new_page()
        pg.goto(URL)
        pg.wait_for_selector("#t")
        pg.screenshot(path=str(out / "01_default.png"))
        res["steps"].append({"say": SAY[0], "seconds": send(pg, SAY[0], 1, out / "02_greeting.png")})
        res["steps"].append({"say": SAY[1], "seconds": send(pg, SAY[1], 2, out / "03_pipe_card.png")})
        pg.wait_for_selector(".rc")
        pg.click(".rc")
        pg.wait_for_selector("#vw:not([hidden]) img")
        pg.wait_for_timeout(500)
        pg.screenshot(path=str(out / "04_pipe_zoom.png"))
        pg.click("#vwa")
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(out / "05_pipe_zoomed_in.png"))
        pg.click("#vwx")
        res["steps"].append({"say": SAY[2], "seconds": send(pg, SAY[2], 3, out / "06_modified_card.png")})
        pg.wait_for_function("document.querySelectorAll('.rc').length >= 2")
        pg.locator(".rc").nth(1).click()
        pg.wait_for_selector("#vw:not([hidden]) img")
        pg.wait_for_timeout(500)
        pg.screenshot(path=str(out / "07_v2_zoom.png"))
        pg.click("#vwc")
        pg.wait_for_timeout(1200)
        pg.screenshot(path=str(out / "08_compare.png"))
        pg.click("#vwk")
        pg.wait_for_timeout(1200)
        res["point_message"] = pg.inner_text("#vwmsg")
        pg.screenshot(path=str(out / "09_point_saved.png"))
        pg.click("#vwx")
        ctx.close()
        br.close()
    st = api("/api/state")
    res["turn_kinds"] = [t["kind"] for t in st["turns"]]
    res["results"] = [{k: r.get(k) for k in ("id", "kind", "target_id", "version", "parent", "stale", "latest", "status", "sha256", "params", "generator", "structure_version", "world_version")} for r in api("/api/results?limit=50")["results"]]
    res["points"] = api("/api/points?limit=10")["points"]
    res["replies"] = [t["reply"] for t in st["turns"]]
    (out / "phase1.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


def phase2(out: Path) -> dict:
    res: dict = {"phase": 2, "url": URL}
    before = json.loads((out / "phase1.json").read_text(encoding="utf-8"))
    with sync_playwright() as p:
        br = p.chromium.launch()
        ctx = br.new_context(viewport={"width": 1280, "height": 800}, record_video_dir=str(out / "video2"), record_video_size={"width": 1280, "height": 800})
        pg = ctx.new_page()
        pg.goto(URL)
        pg.wait_for_selector(".rc")
        pg.wait_for_timeout(500)
        pg.screenshot(path=str(out / "10_after_restart.png"))
        res["cards_after_restart"] = pg.locator(".rc").count()
        pg.click("#pb")
        pg.wait_for_selector("#ptsl button")
        pg.screenshot(path=str(out / "11_points.png"))
        pg.locator("#ptsl button").first.click()
        pg.wait_for_selector("#vw:not([hidden]) img")
        pg.wait_for_timeout(800)
        pg.screenshot(path=str(out / "12_restored_view.png"))
        res["viewer_title"] = pg.inner_text("#vwt")
        pg.click("#vwx")
        rid = [r for r in before["results"] if r["latest"]][0]["id"]
        pg2 = ctx.new_page()
        pg2.goto(f"{URL}/physics?result={rid}")
        pg2.wait_for_selector("#vw:not([hidden]) img", timeout=15000)
        pg2.wait_for_timeout(600)
        pg2.screenshot(path=str(out / "13_physics_same_result.png"))
        res["physics_viewer_title"] = pg2.inner_text("#vwt")
        ctx.close()
        br.close()
    after = api("/api/results?limit=50")["results"]
    key = lambda rs: {r["id"]: (r["sha256"], r["version"], r["target_id"], r["structure_version"], r["world_version"]) for r in rs}
    res["same_results_after_restart"] = key(after) == key(before["results"])
    res["results_after"] = [{k: r.get(k) for k in ("id", "version", "stale", "latest", "status")} for r in after]
    (out / "phase2.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


BEAM_SAY = ["양 끝이 받쳐진 강재 보를 단면으로 보여줘.", "보 가운데에 1000N 하중이 걸리면 처짐을 계산해줘.", "관 안 압력은 몇 MPa야?"]


def beam(out: Path) -> dict:
    """같은 서버·같은 프로젝트에서 보를 만들고 계산한 뒤, 지원하지 않는 계산(관 압력)을 물어 설명하는지 본다. 관찰한 값만 적는다."""
    res: dict = {"phase": "beam", "url": URL, "steps": []}
    with sync_playwright() as p:
        br = p.chromium.launch()
        ctx = br.new_context(viewport={"width": 1280, "height": 800}, record_video_dir=str(out / "video3"), record_video_size={"width": 1280, "height": 800})
        pg = ctx.new_page()
        pg.goto(URL)
        pg.wait_for_selector("#t")
        n = pg.locator("#log .m.a:not(.st)").count()
        for i, text in enumerate(BEAM_SAY):
            n += 1
            res["steps"].append({"say": text, "seconds": send(pg, text, n, out / f"b{i + 1}_{'beam' if i == 0 else 'calc' if i == 1 else 'unsupported'}.png")})
        pg.locator(".rc").last.click()
        pg.wait_for_selector("#vw:not([hidden]) img")
        pg.wait_for_timeout(600)
        pg.screenshot(path=str(out / "b4_beam_viewer.png"))
        res["viewer_title"] = pg.inner_text("#vwt")
        pg.click("#vwx")
        ctx.close()
        br.close()
    st = api("/api/state")
    res["turn_kinds"] = [t["kind"] for t in st["turns"]]
    res["replies"] = [t["reply"] for t in st["turns"]][-3:]
    res["results"] = [{k: r.get(k) for k in ("id", "kind", "target_id", "version", "stale", "latest", "status", "params", "generator", "structure_version", "world_version", "calc")} for r in api("/api/results?limit=50")["results"]]
    (out / "beam.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


CUP_SAY = ["가운데가 좁은 관을 단면으로 보여줘.", "컵을 단면으로 보여줘. 높이 90mm, 지름 80mm.", "컵 벽 두께를 4mm로 바꿔줘.", "관 하나 더 보여줘.", "관 가운데 반지름을 6mm로 바꿔줘.", "컵이 몇 분 만에 식어?"]


def cup(out: Path) -> dict:
    """관·컵·관이 한 프로젝트에 있을 때 컵 만들기·수정, 관이 둘일 때 되묻기, 컵 냉각(미지원) 질문을 본다. 관찰한 값만 적는다."""
    res: dict = {"phase": "cup", "url": URL, "steps": []}
    with sync_playwright() as p:
        br = p.chromium.launch()
        ctx = br.new_context(viewport={"width": 1280, "height": 800}, record_video_dir=str(out / "video4"), record_video_size={"width": 1280, "height": 800})
        pg = ctx.new_page()
        pg.goto(URL)
        pg.wait_for_selector("#t")
        n = pg.locator("#log .m.a:not(.st)").count()
        for i, text in enumerate(CUP_SAY):
            n += 1
            res["steps"].append({"say": text, "seconds": send(pg, text, n, out / f"c{i + 1}.png")})
        pg.locator(".rc").first.click()
        pg.wait_for_selector("#vw:not([hidden]) img")
        pg.wait_for_timeout(600)
        pg.screenshot(path=str(out / "c7_viewer.png"))
        res["viewer_title"] = pg.inner_text("#vwt")
        pg.click("#vwx")
        ctx.close()
        br.close()
    st = api("/api/state")
    res["turn_kinds"] = [t["kind"] for t in st["turns"]]
    res["replies"] = [t["reply"] for t in st["turns"]]
    res["results"] = [{k: r.get(k) for k in ("id", "kind", "target_id", "version", "stale", "latest", "status", "params", "generator")} for r in api("/api/results?limit=50")["results"]]
    (out / "cup.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


ASK_SAY = ["가운데가 좁은 관을 단면으로 보여줘.", "관 하나 더 보여줘.", "컵을 단면으로 보여줘.", "관 가운데 반지름을 5mm로 바꿔줘.", "관 1이야."]


def ask(out: Path) -> dict:
    """같은 종류(관)가 둘이고 마지막에 다른 종류(컵)를 만든 뒤, 대상을 말하지 않은 수정 요청을 하면 되묻는지 본다. 관찰한 값만 적는다."""
    res: dict = {"phase": "ask", "url": URL, "steps": []}
    with sync_playwright() as p:
        br = p.chromium.launch()
        ctx = br.new_context(viewport={"width": 1280, "height": 800})
        pg = ctx.new_page()
        pg.goto(URL)
        pg.wait_for_selector("#t")
        n = pg.locator("#log .m.a:not(.st)").count()
        for i, text in enumerate(ASK_SAY):
            n += 1
            res["steps"].append({"say": text, "seconds": send(pg, text, n, out / f"a{i + 1}.png")})
        ctx.close()
        br.close()
    st = api("/api/state")
    res["turn_kinds"] = [t["kind"] for t in st["turns"]]
    res["replies"] = [t["reply"] for t in st["turns"]]
    rs = api("/api/results?limit=50")["results"]
    res["results"] = [{k: r.get(k) for k in ("id", "target_id", "version", "latest", "params")} for r in rs]
    res["results_total"] = len(rs)
    (out / "ask.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


if __name__ == "__main__":
    ph, out = sys.argv[1], Path(sys.argv[2])
    if len(sys.argv) > 3:
        URL = sys.argv[3]
    out.mkdir(parents=True, exist_ok=True)
    print(json.dumps({"phase1": phase1, "phase2": phase2, "beam": beam, "cup": cup, "ask": ask}[ph](out), ensure_ascii=False, indent=1))
