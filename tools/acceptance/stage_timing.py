"""Studio 이미지 요청의 구간별 시간 측정(실행 중인 서버 하나에 대해). 전체 인수 시간을 생성 속도로 쓰지 않기 위한 것이다.

구간: 작업 대기(created→started) · 문맥 구성 · LLM · GPU 교대(LLM 해제+이미지 모델 해제) · 이미지 모델 적재 · 이미지 추론 · PNG 인코딩 · 저장 · 화면 표시.
서버는 별도 포트·별도 --root로 따로 띄운다(측정 전용 폴더). 사용: python stage_timing.py --url http://127.0.0.1:8781 --out <폴더> [--runs 3] [--browser]
--browser: 실제 Chrome에서 보내고 job 완료(서버 시각)부터 결과 카드 이미지가 그려질 때까지를 화면 표시로 잰다(같은 PC의 시계).
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
import urllib.request
from pathlib import Path

IMG_Q = "뜨거운 컵에서 김이 나는 모습을 그림으로 보여줘."
HELLO = "안녕하세요."


def get(url, path):
    with urllib.request.urlopen(url + path, timeout=60) as r:
        return json.loads(r.read())


def post(url, path, body):
    rq = urllib.request.Request(url + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(rq, timeout=1800) as r:
        return json.loads(r.read())


def find_job(state, job_id):
    def walk(o):
        if isinstance(o, dict):
            if o.get("job_id") == job_id:
                return o
            for v in o.values():
                r = walk(v)
                if r:
                    return r
        elif isinstance(o, list):
            for v in o:
                r = walk(v)
                if r:
                    return r
    return walk(state)


def stage_row(url, kind, text):
    t0 = time.time()
    r = post(url, "/api/turn", {"text": text, "wait": True})
    wall = time.time() - t0
    job = r.get("job") or {}
    turn = r.get("turn") or {}
    img = (turn.get("data") or {}).get("image") or {}
    tm = dict(img.get("timings") or {})
    p = (img.get("params") or {}).get("timing") or {}
    created, started, finished = job.get("created"), job.get("started"), job.get("finished")
    row = {"kind": kind, "text": text, "turn_kind": turn.get("kind"), "client_wall_s": round(wall, 3),
           "queue_wait_s": round(started - created, 3) if started and created else None,
           "job_run_s": round(finished - started, 3) if started and finished else None,
           "context_s": tm.get("context_s"), "llm_s": tm.get("llm_s"), "gpu_swap_s": tm.get("gpu_swap_s"),
           "model_load_s": p.get("load_s"), "infer_s": p.get("infer_s"), "encode_s": p.get("encode_s"), "save_s": tm.get("save_s"),
           "generate_total_s": tm.get("generate_total_s"), "sdxl_cold": p.get("cold"), "job_id": job.get("job_id"),
           "image_id": img.get("id"), "sha256": img.get("sha256")}
    if turn.get("kind") != "image" and kind == "image":
        row["note"] = (turn.get("reply") or "")[:160]
    return row


def summarize(rows, key):
    xs = [r[key] for r in rows if r.get(key) is not None]
    return {"n": len(xs), "median": round(statistics.median(xs), 3), "min": min(xs), "max": max(xs)} if xs else None


def browser_runs(url, n):
    from playwright.sync_api import sync_playwright
    out = []
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        pg = b.new_page()
        pg.goto(url + "/"); pg.wait_for_selector("#log")
        for i in range(n):
            before = pg.locator("#log .rc").count()
            t_click = time.time()
            pg.fill("#t", IMG_Q); pg.click("#b")
            pg.wait_for_function("n => document.querySelectorAll('#log .rc').length > n && !document.querySelector('#log .st')", arg=before, timeout=1800000)
            pg.wait_for_function("() => { const i = [...document.querySelectorAll('#log .rc img')].pop(); return i && i.complete && i.naturalWidth > 0 }", timeout=120000)
            t_vis = time.time()
            st = get(url, "/api/state")
            jobs = [j for j in ((st.get("jobs") or {}).get("recent") or []) if isinstance(j, dict) and j.get("finished")]
            fin = max((j["finished"] for j in jobs), default=None)
            out.append({"run": i + 1, "click_to_visible_s": round(t_vis - t_click, 3), "job_finished_to_visible_s": round(t_vis - fin, 3) if fin else None})
        b.close()
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--browser", action="store_true")
    ap.add_argument("--browser-only", action="store_true", help="API 구간 측정은 건너뛰고 화면 표시만 잰다(이미 측정한 서버에 이어서)")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    st = get(a.url, "/api/state")
    rows = [] if a.browser_only else [stage_row(a.url, "hello_first", HELLO)]
    rows += [] if a.browser_only else [stage_row(a.url, "image", IMG_Q) for _ in range(a.runs)]
    res = {"url": a.url, "build": st.get("build"), "rows": rows,
           "image_summary": {} if a.browser_only else {k: summarize([r for r in rows if r["kind"] == "image" and r["turn_kind"] == "image"], k)
                             for k in ("client_wall_s", "queue_wait_s", "job_run_s", "context_s", "llm_s", "gpu_swap_s", "model_load_s", "infer_s", "encode_s", "save_s")}}
    if a.browser or a.browser_only:
        res["browser_display"] = browser_runs(a.url, a.runs)
    (out / ("stage_timing_browser.json" if a.browser_only else "stage_timing.json")).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
