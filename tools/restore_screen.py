"""독립 복원 서버의 상세 화면 점검(tools/recover_and_resume.py 의 --screen-extra 로 호출).

복원된 서버 주소·세션만 대상으로 화면을 열어 복원 안내·계산 로그·compute_runs·모델 호출 로그 줄 수를 기록한다.
특정 후보의 경로·SHA·포트는 없다. 모두 인자로 받는다.

사용 예 (자리표시자)
  python tools/restore_screen.py --base http://127.0.0.1:<포트> --session <세션 ID> --out <산출 폴더> \\
     --data-dst <복원 데이터 경로> --llm-log <모델 호출 로그> --evidence-run-id <실행 증거 ID> \\
     [--extra-session 이름=세션ID ...] [--missing-result-session 이름]

--missing-result-session 은 '--extra-session 으로 준 이름' 하나를 골라, 복원 데이터 사본에서 그 세션의 현재 결과 파일을 지운 뒤
다시 열어 누락 안내가 뜨는지 본다(보존본은 건드리지 않음).
결과 restore_screen_detail.json 에는 받은 evidence_run_id 가 그대로 적히며, 호출한 쪽이 자기 실행의 ID와 대조한다.
브라우저(playwright)가 필요한 부분은 노트북에서만 실행했다(샌드박스 시험은 인자 해석·요약 함수만).
"""
from __future__ import annotations

import argparse
import datetime
import glob
import json
import os
import sys
import time
import urllib.request

SNAP_JS = """(()=>{const q=window.__phys,S=q&&q.S;if(!S)return null;return {keys:Object.keys(S).slice(0,60),restoreExec:S.restoreExec||null,
  noResult:!!S.noResult,unavail:JSON.parse(JSON.stringify(S.unavail||[])),validity:S.validity?JSON.parse(JSON.stringify(S.validity)):null}})()"""


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True, help="복원 서버 주소(예: http://127.0.0.1:<포트>)")
    ap.add_argument("--session", required=True, help="재개할 저장 세션 ID")
    ap.add_argument("--out", required=True, help="산출 폴더(이 실행 전용)")
    ap.add_argument("--data-dst", required=True, help="복원 데이터 경로(누락 시험은 이 사본에서만)")
    ap.add_argument("--llm-log", default="-", help="모델 호출 로그 경로('-'이면 줄 수 미확인)")
    ap.add_argument("--evidence-run-id", required=True, help="호출한 실행의 증거 ID(결과에 그대로 적는다)")
    ap.add_argument("--extra-session", action="append", default=[], help="이름=세션ID (반복 가능)")
    ap.add_argument("--missing-result-session", default="", help="결과 파일을 지워 다시 열어 볼 --extra-session 이름")
    return ap


def parse_extra_sessions(items: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for it in items:
        name, sep, sid = it.partition("=")
        if not sep or not name or not sid:
            raise ValueError("--extra-session은 이름=세션ID 형식: %r" % it)
        out[name] = sid
    return out


def count_lines(path: str):
    """줄 수. 경로가 '-'거나 읽지 못하면 None(미확인). 파일 없음은 0이 아니라 None으로 두고 판정은 호출한 쪽이 한다."""
    if path == "-":
        return None
    try:
        with open(path, "rb") as f:
            return sum(1 for ln in f if ln.strip())
    except OSError:
        return None


def now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    extras = parse_extra_sessions(a.extra_session)
    if a.missing_result_session and a.missing_result_session not in extras:
        print("--missing-result-session 이름이 --extra-session에 없음", file=sys.stderr); return 2
    from playwright.sync_api import sync_playwright

    def jget(path):
        return json.load(urllib.request.urlopen(a.base + path, timeout=60))

    rec = {"evidence_run_id": a.evidence_run_id, "started": now(), "base": a.base, "session": a.session, "views": {}}

    def open_view(ctx, name, session, shot):
        info0, n0 = jget("/api/info"), count_lines(a.llm_log)
        pg = ctx.new_page(); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto("%s/?session=%s" % (a.base, session))
        pg.wait_for_function("!!window.__phys&&!!window.__phys.S&&document.getElementById('msgs').innerText.length>20", timeout=90000)
        try:
            pg.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=30000); restore_msg = True
        except Exception:
            restore_msg = False
        time.sleep(4)
        snap = pg.evaluate(SNAP_JS)
        rex = pg.evaluate("window.__phys.S.restoreExec")
        try:
            clog = jget("/api/compute_log?exec_id=" + str(rex))
        except Exception as e:
            clog = {"error": str(e)[:100]}
        msgs = pg.evaluate("[...document.querySelectorAll('#msgs .m')].map(e=>e.textContent).slice(-6)")
        pg.screenshot(path=os.path.join(a.out, "restore_" + shot + ".png"))
        info1, n1 = jget("/api/info"), count_lines(a.llm_log)
        v = {"name": name, "session": session, "restore_msg_seen": restore_msg, "snap": snap, "msgs": msgs, "restore_exec": rex, "compute_log": clog, "page_errors": errs,
             "compute_runs_before": info0.get("compute_runs"), "compute_runs_after": info1.get("compute_runs"),
             "llm_log_lines_before": n0, "llm_log_lines_after": n1}
        rec["views"][name] = v
        pg.close()
        return v

    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1440, "height": 960})
        open_view(ctx, "main_session", a.session, "main")
        for name, sid in extras.items():
            try:
                open_view(ctx, name, sid, name)
            except Exception as e:
                rec["views"][name] = {"error": repr(e)[:300]}
        if a.missing_result_session:
            sid = extras[a.missing_result_session]
            refs = ((jget("/api/session?id=" + sid).get("state") or {}).get("result_refs") or {})
            cur = refs.get("current") or next(iter(refs.values()), None)
            miss = {"result_refs": {k: {f: v.get(f) for f in ("run_id", "result_id", "sha256")} for k, v in refs.items()}}
            if cur and cur.get("run_id"):
                files = [f for f in glob.glob(os.path.join(a.data_dst, "**", "*" + str(cur["run_id"]) + "*"), recursive=True) if os.path.isfile(f)]
                miss["target_run_id"] = cur["run_id"]
                miss["files_found"] = [os.path.relpath(f, a.data_dst) for f in files]
                for f in files:
                    os.remove(f)
                miss["deleted_in_restored_copy_only"] = True
                open_view(ctx, a.missing_result_session + "_after_deleting_result_file", sid, a.missing_result_session + "_missing_result")
            rec["missing_result_test"] = miss
        ctx.close(); b.close()
    rec["finished"] = now()
    json.dump(rec, open(os.path.join(a.out, "restore_screen_detail.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("restore_screen_detail ok views=%s" % list(rec["views"].keys()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
