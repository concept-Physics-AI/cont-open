"""코드+데이터 독립 복원 후 저장 세션 재개 시험 (단일 도구).

무엇을 하나
  코드 복원(Git bundle 또는 저장소 ref) -> git fsck -> 데이터 복원 + 파일별 SHA-256 비교 -> heavy.lock 확보 ->
  복원 코드·복원 데이터만으로 서버 기동 -> 원래 경로 미참조·sys.path 증명 -> 화면(playwright)에서 저장 세션 재개 ->
  정상 종료(CTRL_BREAK) -> lock 해제.
  같은 실행 안에서 '모델 호출 0'과 '계산 0'을 함께 기록한다(결과 JSON의 zero_proof).

지켜지는 규칙
  - 강제 종료(TerminateProcess/taskkill/kill)는 쓰지 않는다. 정상 종료가 안 되면 사실과 승인 요청 문구만 남기고 lock은 지우지 않는다.
  - 이 시험의 통과는 인자로 준 SHA 하나의 복구 가능성만 보인다. 후보 SHA가 바뀌면 새 인자로 다시 실행한다.
  - 산출 폴더(--out)는 비어 있어야 한다. 다른 실행의 결과·로그 파일이 섞여 들어오는 것을 막기 위해서다.
  - 결과 JSON의 evidence_run_id(실행 시각|SHA|포트)는 이 실행의 증거에만 붙는다. 화면 점검 보조 스크립트가 같은 ID를
    적지 않은 결과는 이 실행의 증거로 받아들이지 않는다.
  - 로그 파일 유무나 계산 횟수를 확인하지 못하면 통과가 아니라 '미확인'(status=unconfirmed)으로 적고 all_checks_ok는 false다.

인자 (경로·SHA·포트·번들명은 모두 인자 또는 환경변수. 코드에 박힌 값 없음)
  --sha <40자>  --code-source <번들|저장소>  --preserved <보존 data 폴더>  --code-dst <빈 폴더>  --data-dst <빈 폴더>
  --port <포트>  --out <빈 산출 폴더>  --lock <heavy.lock 경로, 또는 환경변수 CONT_HEAVY_LOCK>
  --session-id <ID> 또는 --session-evidence <session_final.json>
  선택: --ref  --forbid <원래 경로 접두>(반복; 환경변수 CONT_RECOVER_FORBID는 os.pathsep 구분)
        --protected-port <건드리면 안 되는 기존 서버 포트>(반복; 환경변수 CONT_RECOVER_PROTECTED_PORTS는 쉼표 구분)
        --llm <공급자> --llm-log <모델 호출 로그 경로(기본: <out>/llm_calls.jsonl)>
        --screen-extra <tools/restore_screen.py 경로> --screen-extra-arg <추가 인자>(반복) --no-screen

사용 예 (자리표시자 경로)
  python tools/recover_and_resume.py --sha <전체 40자 SHA> --code-source <번들.bundle 또는 저장소 경로> \\
     --preserved <보존본 data 폴더> --code-dst <복원 코드 경로> --data-dst <복원 데이터 경로> --port <빈 포트> \\
     --out <빈 산출 폴더> --lock <heavy.lock 경로> --session-id <세션 ID> --forbid <원래 코드 경로 접두> \\
     --screen-extra tools/restore_screen.py

시험 범위
  순수 판정 함수(인자 검사, 로그·계산 0 판정, 증거 ID 대조, 하드코딩 탐지)는 tests/test_recover_tool.py가 임시 폴더로 시험한다.
  서버 기동·heavy.lock·psutil·playwright·CTRL_BREAK 종료가 필요한 통합 실행은 Windows 노트북에서만 가능하며 샌드박스에서는 실행하지 않았다.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

R: dict = {"checks": {}}

LLM_LOG_NAME = "llm_calls.jsonl"
PASS, FAIL, UNCONFIRMED = "pass", "fail", "unconfirmed"


# ---------------------------------------------------------------- 순수 함수(서버·브라우저 없이 시험 가능)

def sha256(p: str) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def norm(p: str) -> str:
    return os.path.normcase(os.path.abspath(p))


def under(path: str, prefix: str) -> bool:
    return os.path.normcase(path).startswith(os.path.normcase(prefix))


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sha", required=True, help="복원할 전체 40자 SHA")
    ap.add_argument("--code-source", required=True, help="Git bundle 파일 또는 저장소 경로")
    ap.add_argument("--ref", default=None, help="코드 원본이 저장소일 때 가져올 ref(없으면 모든 브랜치·태그)")
    ap.add_argument("--preserved", required=True, help="보존본 data 폴더(읽기 전용으로만 쓴다)")
    ap.add_argument("--code-dst", required=True, help="복원 코드 경로(비어 있어야 함)")
    ap.add_argument("--data-dst", required=True, help="복원 데이터 경로(비어 있어야 함)")
    ap.add_argument("--port", type=int, required=True, help="복원 서버 포트(비어 있어야 함)")
    ap.add_argument("--out", required=True, help="산출 폴더(비어 있거나 없어야 함)")
    ap.add_argument("--lock", default=os.environ.get("CONT_HEAVY_LOCK", ""), help="heavy.lock 경로(환경변수 CONT_HEAVY_LOCK)")
    ap.add_argument("--session-id", default=None, help="재개할 저장 세션 ID")
    ap.add_argument("--session-evidence", default=None, help="세션 ID를 담은 JSON(id|session|session_id 키) 경로")
    ap.add_argument("--forbid", action="append", default=[], help="참조하면 안 되는 원래 경로 접두(반복 가능; 환경변수 CONT_RECOVER_FORBID)")
    ap.add_argument("--protected-port", type=int, action="append", default=[], help="쓰면 안 되는 기존 서버 포트(반복 가능; 환경변수 CONT_RECOVER_PROTECTED_PORTS)")
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--cad-engine", default="gmsh")
    ap.add_argument("--lock-wait", type=float, default=1200.0)
    ap.add_argument("--no-screen", action="store_true", help="화면 점검 생략(이 경우 계산 0 은 '미확인')")
    ap.add_argument("--llm", default="", help="서버에 붙일 LLM 공급자 이름(비우면 공급자 없음)")
    ap.add_argument("--llm-log", default="", help="모델 호출 로그 경로(기본: <out>/%s)" % LLM_LOG_NAME)
    ap.add_argument("--screen-extra", default="", help="상세 화면 점검 스크립트 경로(예: tools/restore_screen.py)")
    ap.add_argument("--screen-extra-arg", action="append", default=[], help="상세 화면 점검에 그대로 넘길 추가 인자(반복 가능)")
    return ap


def effective_forbid(forbid: list[str], env: dict | None = None) -> list[str]:
    env = os.environ if env is None else env
    extra = [x for x in (env.get("CONT_RECOVER_FORBID") or "").split(os.pathsep) if x]
    return [*forbid, *[x for x in extra if x not in forbid]]


def effective_protected_ports(ports: list[int], env: dict | None = None) -> set[int]:
    env = os.environ if env is None else env
    out = set(ports)
    for x in (env.get("CONT_RECOVER_PROTECTED_PORTS") or "").split(","):
        if x.strip().isdigit():
            out.add(int(x.strip()))
    return out


def validate_args(a, env: dict | None = None) -> str | None:
    """오류 문구 또는 None."""
    if not re.fullmatch(r"[0-9a-f]{40}", a.sha):
        return "--sha는 전체 40자 소문자 16진 SHA"
    if a.port in effective_protected_ports(a.protected_port, env):
        return "보호된 기존 서버 포트는 쓸 수 없음: %d" % a.port
    if not a.lock:
        return "--lock(또는 환경변수 CONT_HEAVY_LOCK)이 필요함"
    if not (a.session_id or a.session_evidence):
        return "--session-id 또는 --session-evidence가 필요함"
    return None


def make_evidence_run_id(started: str, sha: str, port: int) -> str:
    """이 실행의 증거 식별자: 실행 시각|SHA|포트."""
    return "%s|%s|%d" % (started, sha, port)


def out_dir_state(out: str) -> tuple[bool, str]:
    """산출 폴더가 이 실행 전용인지(없거나 비어 있음)."""
    if not os.path.exists(out):
        return True, "없음(새로 만든다)"
    if not os.path.isdir(out):
        return False, "산출 경로가 폴더가 아님"
    left = sorted(os.listdir(out))
    if left:
        return False, "산출 폴더가 비어 있지 않음(다른 실행의 증거가 섞일 수 있어 쓰지 않는다): " + ", ".join(left[:5])
    return True, "빈 폴더"


def log_state(path: str | None) -> dict:
    """모델 호출 로그 상태. state: absent(파일 없음, 확인됨) | present(줄 수) | unknown(확인 못함)."""
    if not path:
        return {"state": "unknown", "lines": None, "reason": "로그 경로 없음"}
    try:
        with open(path, "rb") as f:
            n = sum(1 for ln in f if ln.strip())
        return {"state": "present", "lines": n}
    except FileNotFoundError:
        parent = os.path.dirname(os.path.abspath(path))
        if os.path.isdir(parent):
            return {"state": "absent", "lines": 0}
        return {"state": "unknown", "lines": None, "reason": "로그 폴더 없음: 파일 없음을 확인할 수 없음"}
    except OSError as e:
        return {"state": "unknown", "lines": None, "reason": repr(e)}


def judge_llm_calls(before: dict, after: dict, server_log_env_set: bool) -> dict:
    """실행 전후 로그 상태로 '모델 호출 0'을 판정. 확인하지 못하면 통과가 아니라 unconfirmed."""
    if not server_log_env_set:
        return {"status": UNCONFIRMED, "calls": None, "reason": "서버에 호출 로그 경로를 지정하지 않아 호출 0을 증명할 수 없음"}
    if before.get("state") == "unknown" or after.get("state") == "unknown":
        return {"status": UNCONFIRMED, "calls": None, "reason": "로그 파일 유무를 확인하지 못함: %s / %s" % (before.get("reason"), after.get("reason"))}
    if before.get("state") == "present" and (before.get("lines") or 0) > 0:
        return {"status": FAIL, "calls": None, "reason": "실행 전에 이미 호출 기록이 있어 이 실행의 호출 수로 쓸 수 없음"}
    n_after = after.get("lines") or 0
    if after.get("state") == "present" and n_after > 0:
        return {"status": FAIL, "calls": n_after, "reason": "복원 중 모델 호출 기록 %d건" % n_after}
    return {"status": PASS, "calls": 0, "reason": "실행 전 %s, 실행 후 %s(호출 0)" % (before.get("state"), after.get("state"))}


def _as_count(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def instrumentation_state(requested_log: str, proc_env_log, provider: str, server_started: bool) -> dict:
    """계측 활성 상태: 호출 로그 경로 지정이 '실행 중인 서버 프로세스의 환경'에 실제 적용됐는지(읽어 온 값과 대조)와 기록 방식.
    proc_env_log 는 psutil 로 서버 프로세스에서 읽은 CONT_PHYS3D_LLM_LOG. 읽지 못하면(None) 통과가 아니라 unconfirmed."""
    base = {"log_path_requested": requested_log, "log_path_in_server_env": proc_env_log, "log_mode": "append_jsonl(서버가 모델 호출마다 JSON 한 줄을 덧붙임; 파일은 첫 호출 때 생김)",
            "provider_attached": bool(provider), "provider": provider or None}
    if not server_started:
        return {**base, "status": UNCONFIRMED, "reason": "서버를 띄우지 못해 계측 적용 여부를 확인하지 못함"}
    if not proc_env_log:
        return {**base, "status": UNCONFIRMED, "reason": "서버 프로세스의 환경에서 CONT_PHYS3D_LLM_LOG를 읽지 못함"}
    if norm(str(proc_env_log)) != norm(requested_log):
        return {**base, "status": FAIL, "reason": "서버 환경의 로그 경로가 지정한 경로와 다름"}
    note = "" if provider else " (공급자 미연결: 모델 호출 0은 호출 경로가 없어서일 수 있으므로 호출 0의 증거 가치가 약함)"
    return {**base, "status": PASS, "reason": "서버 프로세스 환경의 로그 경로가 지정한 경로와 같음" + note}


def judge_compute_runs(before, after) -> dict:
    """화면 점검 전후 compute_runs 0→0. 값이 없거나 정수가 아니면 unconfirmed."""
    b, a = _as_count(before), _as_count(after)
    if b is None or a is None:
        return {"status": UNCONFIRMED, "before": before, "after": after, "reason": "compute_runs를 읽지 못함(화면 점검 생략 포함)"}
    if b == 0 and a == 0:
        return {"status": PASS, "before": b, "after": a, "reason": "0→0"}
    return {"status": FAIL, "before": b, "after": a, "reason": "계산 횟수가 0→0이 아님: %d→%d" % (b, a)}


def judge_evidence_match(expected_id: str, detail: dict | None) -> dict:
    """보조 점검 결과가 이 실행의 evidence_run_id를 적고 있는지."""
    got = (detail or {}).get("evidence_run_id")
    if not got:
        return {"ok": False, "reason": "결과에 evidence_run_id 없음(다른 실행의 파일일 수 있음)", "got": None}
    if got != expected_id:
        return {"ok": False, "reason": "evidence_run_id 불일치(다른 실행의 증거)", "got": got}
    return {"ok": True, "reason": "일치", "got": got}


_HARDCODE_PATTERNS = {
    "windows_drive_path": re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/](?=[A-Za-z0-9_.$])"),
    "unc_or_user_path": re.compile(r"(?:\\\\[A-Za-z0-9_.$-]+\\|/Us" r"ers/|/ho" r"me/[a-z])"),
    "full_sha": re.compile(r"\b[0-9a-f]{40}\b"),
    "short_sha_candidate": re.compile(r"\b(?:run_|wt_)[0-9a-f]{7}\b|501762c"),
    "fixed_port": re.compile(r"\b88(?:1[0-9]|[2-9][0-9])\b"),
    "bundle_name": re.compile(r"[A-Za-z0-9_.-]+\.bundle\b(?!\s*[|>,)])"),
}


def find_hardcoded(text: str) -> dict[str, list[str]]:
    """코드·docstring에 박힌 PC 경로·특정 SHA·포트·번들명을 찾는다(자리표시자 <...>는 해당 없음)."""
    hits: dict[str, list[str]] = {}
    for name, rx in _HARDCODE_PATTERNS.items():
        found = [m.group(0) for m in rx.finditer(text)]
        if found:
            hits[name] = found[:5]
    return hits


# ---------------------------------------------------------------- 실행부(Windows 노트북 전용 통합 흐름)

def run(a: list[str], cwd: str | None = None, timeout: int = 900):
    r = subprocess.run(a, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()


def check(name: str, ok: bool, detail=None, status: str | None = None):
    st = status or (PASS if ok else FAIL)
    R["checks"][name] = {"ok": bool(ok) and st == PASS, "status": st, "detail": detail}
    print({PASS: "PASS ", FAIL: "FAIL ", UNCONFIRMED: "UNCONFIRMED "}[st] + name, flush=True)
    return R["checks"][name]["ok"]


def restore_code(a) -> bool:
    dst = a.code_dst
    if os.path.exists(dst) and os.listdir(dst):
        return check("code_dst_empty", False, "복원 코드 경로가 비어 있지 않음(덮어쓰지 않는다): " + dst)
    src = a.code_source
    os.makedirs(dst, exist_ok=True)
    rc, o, e = run(["git", "init", "-q", dst])
    if not check("git_init", rc == 0, e[-200:]):
        return False
    if os.path.isfile(src):
        rc, o, e = run(["git", "-C", dst, "bundle", "verify", src]); R["bundle_verify"] = [rc, (o + e)[-300:]]
        if not check("bundle_verify", rc == 0, (o + e)[-200:]):
            return False
        spec = ["+refs/*:refs/bundle/*"]
    else:
        spec = ["+%s:refs/restore/ref" % a.ref] if a.ref else ["+refs/heads/*:refs/restore/heads/*", "+refs/tags/*:refs/restore/tags/*"]
    rc, o, e = run(["git", "-C", dst, "fetch", "-q", src, *spec]); R["fetch"] = [rc, e[-200:]]
    if not check("git_fetch", rc == 0, e[-200:]):
        return False
    rc, o, e = run(["git", "-C", dst, "checkout", "--detach", a.sha]); R["checkout"] = [rc, e[-200:]]
    if not check("git_checkout_sha", rc == 0, e[-200:]):
        return False
    rc, head, _ = run(["git", "-C", dst, "rev-parse", "HEAD"])
    check("head_equals_sha", head == a.sha, head)
    rc, o, e = run(["git", "-C", dst, "fsck", "--full"]); R["fsck"] = [rc, (o + e)[-400:]]
    check("git_fsck_full", rc == 0, (o + e)[-200:])
    rc, st, _ = run(["git", "-C", dst, "status", "--short"])
    check("code_tree_clean", st == "", st[:200])
    return head == a.sha


def restore_data(a) -> bool:
    src, dst = a.preserved, a.data_dst
    if os.path.exists(dst) and os.listdir(dst):
        return check("data_dst_empty", False, "복원 데이터 경로가 비어 있지 않음(덮어쓰지 않는다): " + dst)
    if norm(src) == norm(dst) or under(norm(dst), norm(src)) or under(norm(src), norm(dst)):
        return check("data_dst_separate", False, "보존본과 복원 경로가 겹침")
    if os.path.exists(dst):
        os.rmdir(dst)
    shutil.copytree(src, dst)
    bad, n, extra = [], 0, []
    for d, _, fs in os.walk(src):
        for f in fs:
            s = os.path.join(d, f); t = os.path.join(dst, os.path.relpath(s, src)); n += 1
            if not os.path.exists(t) or sha256(s) != sha256(t):
                bad.append(os.path.relpath(s, src))
    for d, _, fs in os.walk(dst):
        for f in fs:
            if not os.path.exists(os.path.join(src, os.path.relpath(os.path.join(d, f), dst))):
                extra.append(f)
    R["data_files_compared"] = n; R["data_mismatch"] = bad; R["data_extra"] = extra
    return check("data_hash_equal", not bad and not extra and n > 0, {"files": n, "mismatch": len(bad), "extra": len(extra)})


def load_heavy_lock(code: str):
    p = os.path.join(code, "tools", "acceptance", "heavy_lock.py")
    sp = importlib.util.spec_from_file_location("heavy_lock_restored", p)
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
    return m


def import_probe(py: str, code: str, env: dict):
    """서버와 같은 환경(cwd=복원 코드, 같은 env)에서 제품 모듈을 import해 sys.path와 실제 모듈 출처를 기록한다."""
    code_src = os.path.join(code, "src")
    prog = (
        "import sys,json,os,site\n"
        "import cont,cont_models\n"
        "import cont.view.phys3d.server\n"
        "mods={k:getattr(v,'__file__',None) for k,v in list(sys.modules.items()) if getattr(v,'__file__',None)}\n"
        "print(json.dumps({'prefix':sys.prefix,'base_prefix':sys.base_prefix,'cwd':os.getcwd(),'path':sys.path,'cont':cont.__file__,'cont_models':cont_models.__file__,'mods':mods},ensure_ascii=True))\n")
    r = subprocess.run([py, "-c", prog], cwd=code, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        return {"rc": r.returncode, "err": r.stderr[-500:]}
    d = json.loads(r.stdout.strip().splitlines()[-1])
    # 인터프리터 자체(sys.prefix·sys.base_prefix) 아래 경로는 표준 라이브러리·설치 패키지이므로 '추가 경로'가 아니다.
    prefix = norm(d["prefix"]); base_prefix = norm(d["base_prefix"])
    extra_entries = [p for p in d["path"] if p and not under(p, code) and not under(p, prefix) and not under(p, base_prefix)]
    from_extra_all = sorted({m for m, f in d["mods"].items() if any(under(f, e) for e in extra_entries)})
    from_extra = [m for m in from_extra_all if m.split(".")[0] in ("cont", "cont_models")]
    from_code = sum(1 for f in d["mods"].values() if under(f, code_src))
    pth = []
    sp_dir = os.path.join(d["prefix"], "Lib", "site-packages")
    if os.path.isdir(sp_dir):
        for f in os.listdir(sp_dir):
            if f.lower().endswith((".pth", ".egg-link")):
                try:
                    txt = open(os.path.join(sp_dir, f), encoding="utf-8", errors="replace").read()
                    if any(e.lower() in txt.lower() for e in extra_entries):
                        pth.append(f)
                except OSError:
                    pass
    return {"cwd": d["cwd"], "sys_path": d["path"], "cont": d["cont"], "cont_models": d["cont_models"], "extra_sys_path_entries": extra_entries,
            "extra_entries_added_by_pth": pth, "modules_loaded_from_extra_entries": from_extra, "other_modules_from_extra_entries": len(from_extra_all) - len(from_extra),
            "interpreter_prefix": d["prefix"], "modules_from_restored_code": from_code, "n_modules": len(d["mods"])}


def process_proof(server_pid: int, a, forbid_all: list[str]) -> dict:
    import psutil
    forbid = [*forbid_all, a.preserved]
    out = {"forbid_prefixes": forbid, "procs": []}
    for pid in (server_pid,):   # 제어 스크립트 자신의 명령줄에는 --preserved가 있으므로 검사 대상에서 제외(자기 참조 오탐 방지)
        try:
            c = psutil.Process(pid)
            cl = c.cmdline(); cwd = c.cwd(); env = c.environ()
            mm = [m.path for m in c.memory_maps()]; of = [f.path for f in c.open_files()]
            texts = cl + [cwd] + [v for v in env.values()] + mm + of
            hits = sorted({t for t in texts if any(f.lower() in t.lower() for f in forbid)})
            out["procs"].append({"pid": pid, "cmdline": cl, "cwd": cwd, "created": c.create_time(), "ppid": c.ppid(),
                                 "PYTHONPATH": env.get("PYTHONPATH"), "CONT_PHYS3D_DATA": env.get("CONT_PHYS3D_DATA"),
                                 "CONT_PHYS3D_LLM_LOG": env.get("CONT_PHYS3D_LLM_LOG"),
                                 "open_files": of, "n_memory_maps": len(mm), "forbidden_hits": hits,
                                 "cwd_under_code_dst": under(cwd, a.code_dst), "data_env_is_data_dst": norm(env.get("CONT_PHYS3D_DATA", "")) == norm(a.data_dst)})
        except Exception as e:  # 프로세스가 이미 끝났거나 접근 불가
            out["procs"].append({"pid": pid, "error": repr(e)})
    return out


def graceful_stop(p: subprocess.Popen, timeout: float = 60.0) -> dict:
    """CTRL_BREAK_EVENT를 서버 프로세스 그룹에 보낸다(서버 arm_signals: SIGBREAK -> KeyboardInterrupt -> 소켓 닫기). 강제 종료 없음."""
    import signal
    o: dict = {"pid": p.pid}
    try:
        p.send_signal(signal.CTRL_BREAK_EVENT); o["method"] = "send_signal"
    except Exception as e:
        o["send_signal_error"] = repr(e)
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.FreeConsole(); ok = bool(k.AttachConsole(p.pid)); o["attach"] = ok
        if ok:
            k.SetConsoleCtrlHandler(None, True); k.GenerateConsoleCtrlEvent(1, p.pid); k.FreeConsole(); o["method"] = "attach_console"
    try:
        o["exit_code"] = p.wait(timeout=timeout); o["stopped"] = True
    except subprocess.TimeoutExpired:
        o["stopped"] = False
    return o


def _compute_runs(base: str):
    try:
        return json.loads(urllib.request.urlopen(base + "/api/info", timeout=20).read().decode("utf-8")).get("compute_runs")
    except Exception:
        return None


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    err = validate_args(a)
    if err:
        print(err, file=sys.stderr); return 2
    ok_out, why = out_dir_state(a.out)
    if not ok_out:
        print(why, file=sys.stderr); return 2
    os.makedirs(a.out, exist_ok=True)
    a.llm_log = a.llm_log or os.path.join(a.out, LLM_LOG_NAME)
    forbid_all = effective_forbid(a.forbid)
    started = time.strftime("%Y-%m-%dT%H:%M:%S")
    eid = make_evidence_run_id(started, a.sha, a.port)
    R.update({"args": vars(a), "started": started, "evidence_run_id": eid,
              "scope_note": "이 결과는 인자로 준 SHA에만 해당하며 다른 SHA·다른 실행의 통과로 쓰지 않는다. 같은 실행의 증거는 evidence_run_id로 묶는다"})
    server = None; rec = None; hl = None; so = se = None
    R["zero_proof"] = {"evidence_run_id": eid, "model_calls": {"log_path": a.llm_log}, "compute_runs": {}}
    try:
        if not restore_code(a) or not restore_data(a):
            return finish(a, 1)
        sid = a.session_id
        if not sid:
            sf = json.load(open(a.session_evidence, encoding="utf-8")); sid = sf.get("id") or sf.get("session") or sf.get("session_id")
        R["session_id"] = sid
        sess_path = os.path.join(a.data_dst, "sessions", str(sid) + ".json")
        if not check("session_file_present", os.path.exists(sess_path), sess_path):
            return finish(a, 1)
        R["session_sha_before"] = sha256(sess_path)
        import socket
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", a.port)); s.close(); port_free = True
        except OSError:
            s.close(); port_free = False
        if not check("port_free", port_free, a.port):
            return finish(a, 1)
        env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONPATH", "PYTHONHOME") and not k.upper().startswith("ACC_")}
        env.update({"PYTHONUTF8": "1", "PYTHONPATH": os.path.join(a.code_dst, "src"), "CONT_PHYS3D_DATA": a.data_dst, "CONT_PHYS3D_CAD_ENGINE": a.cad_engine,
                    "CONT_PHYS3D_LLM_LOG": a.llm_log})
        # (a) 모델 호출 로그: 서버 기동 전 상태. 이미 있으면 이 실행의 증거가 아니므로 실패
        st_before = log_state(a.llm_log)
        R["zero_proof"]["model_calls"]["before"] = st_before
        check("llm_log_not_preexisting", st_before["state"] == "absent", st_before,
              status=PASS if st_before["state"] == "absent" else (UNCONFIRMED if st_before["state"] == "unknown" else FAIL))
        R["import_probe"] = import_probe(a.python, a.code_dst, env)
        ip = R["import_probe"]
        check("import_from_restored_code", bool(ip.get("cont")) and under(ip.get("cont", ""), a.code_dst) and under(ip.get("cont_models", ""), a.code_dst), {k: ip.get(k) for k in ("cont", "cont_models")})
        check("product_modules_not_from_extra_sys_path", not ip.get("modules_loaded_from_extra_entries"),
              {"extra_entries": ip.get("extra_sys_path_entries"), "pth": ip.get("extra_entries_added_by_pth"), "modules_from_extra": ip.get("modules_loaded_from_extra_entries"),
               "note": "extra 항목이 있으면 이 PC 환경(.pth) 의존이며, 제품 import에 쓰인 모듈이 있으면 FAIL"})
        hl = load_heavy_lock(a.code_dst)
        rec = hl.acquire(a.lock, "recover-" + a.sha[:7], "복구 후 세션 재개 시험", wait_s=a.lock_wait)
        R["lock_acquired"] = {k: rec.get(k) for k in ("owner", "pid", "token", "acquired_at")}
        so = open(os.path.join(a.out, "server.out.txt"), "w", encoding="utf-8"); se = open(os.path.join(a.out, "server.err.txt"), "w", encoding="utf-8")
        cmd = [a.python, "-m", "cont.view.phys3d.server", "--port", str(a.port), "--cad-engine", a.cad_engine]
        if a.llm:
            cmd += ["--llm", a.llm]
        server = subprocess.Popen(cmd, cwd=a.code_dst, env=env, stdout=so, stderr=se, creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        hl.set_child(a.lock, rec["token"], server.pid)
        R["server"] = {"pid": server.pid, "cmd": cmd, "started": time.strftime("%Y-%m-%dT%H:%M:%S")}
        base = "http://127.0.0.1:%d" % a.port

        def jget(path):
            return json.loads(urllib.request.urlopen(base + path, timeout=20).read().decode("utf-8"))
        ok = False
        for _ in range(120):
            try:
                jget("/api/session?id=" + str(sid)); ok = True; break
            except Exception:
                if server.poll() is not None:
                    break
                time.sleep(1)
        if not check("server_healthy", ok, a.port):
            return finish(a, 1, server, so, se, hl, rec)
        R["info_before_screen"] = jget("/api/info")
        runs_before = _compute_runs(base)       # (b) 화면 점검 전 compute_runs
        R["process_proof"] = process_proof(server.pid, a, forbid_all)
        hits = [h for p in R["process_proof"]["procs"] for h in p.get("forbidden_hits", [])]
        check("no_original_path_reference", not hits and all(p.get("cwd_under_code_dst") for p in R["process_proof"]["procs"] if p["pid"] == server.pid), hits)
        check("server_data_is_restored_path", all(p.get("data_env_is_data_dst") for p in R["process_proof"]["procs"] if p["pid"] == server.pid))
        env_seen = next((p.get("CONT_PHYS3D_LLM_LOG") for p in R["process_proof"]["procs"] if p.get("pid") == server.pid), None)
        instr = instrumentation_state(a.llm_log, env_seen, a.llm, True)
        R["zero_proof"]["instrumentation"] = instr
        check("llm_log_instrumentation_active", instr["status"] == PASS, instr, status=instr["status"])
        runs_after = None
        if not a.no_screen:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                b = pw.chromium.launch(); pg = b.new_page(viewport={"width": 1400, "height": 850})
                pg.goto("%s/?session=%s" % (base, sid))
                pg.wait_for_function("window.__phys&&window.__phys.ready===true&&document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=90000)
                time.sleep(4)
                rex = pg.evaluate("window.__phys.S.restoreExec")
                R["screen"] = {"sessid": pg.inner_text("#sessid"), "state": pg.get_attribute("#sessid", "data-state"), "restore_exec_id": rex,
                               "msgs": pg.evaluate("[...document.querySelectorAll('#msgs .m')].map(e=>e.textContent).slice(-6)")}
                try:
                    R["screen"]["exec_log"] = jget("/api/compute_log?exec_id=" + str(rex))
                except Exception as e:
                    R["screen"]["exec_log_err"] = repr(e)
                pg.screenshot(path=os.path.join(a.out, "restored_screen.png")); b.close()
            check("screen_resumed_session", bool(R["screen"]["restore_exec_id"]) and len(R["screen"]["msgs"]) > 0,
                  {"restore_exec_id": R["screen"]["restore_exec_id"], "n_msgs": len(R["screen"]["msgs"]), "sessid_text": R["screen"]["sessid"]})
            R["info_after_screen"] = jget("/api/info")
            if a.screen_extra:
                cmd2 = [sys.executable, a.screen_extra, "--base", base, "--session", str(sid), "--out", a.out, "--data-dst", a.data_dst,
                        "--llm-log", a.llm_log, "--evidence-run-id", eid, *a.screen_extra_arg]
                ex = subprocess.run(cmd2, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)
                R["screen_extra"] = {"script": os.path.basename(a.screen_extra), "rc": ex.returncode, "tail": (ex.stdout or "")[-600:], "err": (ex.stderr or "")[-400:]}
                check("screen_extra_ran", ex.returncode == 0, R["screen_extra"])
                detail = None
                try:
                    detail = json.load(open(os.path.join(a.out, "restore_screen_detail.json"), encoding="utf-8"))
                except (OSError, ValueError):
                    pass
                m = judge_evidence_match(eid, detail)
                R["screen_extra"]["evidence_match"] = m
                check("screen_extra_evidence_same_run", m["ok"], m)
            runs_after = _compute_runs(base)
        R["zero_proof"]["compute_runs"] = judge_compute_runs(runs_before, runs_after)
        R["session_sha_after"] = sha256(sess_path)
        R["session_file_changed_by_resume"] = R["session_sha_before"] != R["session_sha_after"]
        return finish(a, 0, server, so, se, hl, rec)
    except Exception as e:
        R["exception"] = repr(e); print("EXC", repr(e), flush=True)
        return finish(a, 1, server, so, se, hl, rec)


def finish(a, rc: int, server=None, so=None, se=None, hl=None, rec=None) -> int:
    zp = R.setdefault("zero_proof", {})
    mc = zp.setdefault("model_calls", {"log_path": getattr(a, "llm_log", "")})
    if server is not None:
        mc["after_screen"] = log_state(a.llm_log)
        st = graceful_stop(server); R["stop"] = st
        check("graceful_stop", st.get("stopped") and st.get("exit_code") in (0, None), st)
        if not st.get("stopped"):
            R["stop_blocked"] = ("서버가 정상 종료 신호에 응답하지 않음. 강제 종료는 하지 않았고 lock도 지우지 않았다. "
                                 "승인 요청 문구: 'PID %d(및 그 자식)를 강제 종료하고 heavy.lock(token %s)을 해제하는 것을 승인합니다'" % (server.pid, (rec or {}).get("token")))
            rc = 1; rec = None
    for f in (so, se):
        try:
            f and f.close()
        except OSError:
            pass
    if server is not None or "before" in mc:
        mc["after"] = log_state(a.llm_log)
        instr = zp.get("instrumentation") or instrumentation_state(getattr(a, "llm_log", ""), None, getattr(a, "llm", ""), server is not None)
        zp["instrumentation"] = instr
        j = judge_llm_calls(mc.get("before") or {"state": "unknown", "reason": "서버 기동 전 상태 없음"}, mc["after"], server is not None and instr["status"] != FAIL)
        mc.update(j)
        check("model_calls_zero", j["status"] == PASS, j, status=j["status"])
    else:
        mc.update({"status": UNCONFIRMED, "calls": None, "reason": "서버를 띄우지 못해 호출 0 미확인"})
        check("model_calls_zero", False, mc, status=UNCONFIRMED)
    cr = zp.get("compute_runs") or judge_compute_runs(None, None)
    zp["compute_runs"] = cr
    check("compute_runs_zero_to_zero", cr["status"] == PASS, cr, status=cr["status"])
    zp["summary"] = {"evidence_run_id": zp.get("evidence_run_id"), "instrumentation": (zp.get("instrumentation") or {}).get("status", UNCONFIRMED),
                     "log_path": mc.get("log_path"), "model_calls": mc.get("calls"), "model_calls_status": mc.get("status"),
                     "compute_runs_before": cr.get("before"), "compute_runs_after": cr.get("after"), "compute_runs_status": cr["status"]}
    if hl is not None and rec is not None:
        R["lock_released"] = bool(hl.release(a.lock, rec["token"]))
        check("lock_released", R["lock_released"] and not os.path.exists(a.lock))
    if server is not None:
        R["port_after_stop_listening"] = None
        try:
            import psutil
            R["port_after_stop_listening"] = any(c.laddr.port == a.port and c.status == "LISTEN" for c in psutil.net_connections("tcp"))
        except Exception as e:
            R["port_after_stop_listening"] = repr(e)
        check("port_released", R["port_after_stop_listening"] is False, R["port_after_stop_listening"])
    R["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    R["all_checks_ok"] = all(c["ok"] for c in R["checks"].values()) and rc == 0
    R["unconfirmed_checks"] = sorted(k for k, c in R["checks"].items() if c["status"] == UNCONFIRMED)
    try:
        R["out_files"] = sorted(os.listdir(a.out))
    except OSError:
        pass
    json.dump(R, open(os.path.join(a.out, "recover_result.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({"evidence_run_id": R.get("evidence_run_id"), "all_checks_ok": R["all_checks_ok"], "unconfirmed": R["unconfirmed_checks"],
                      "checks": {k: v["status"] for k, v in R["checks"].items()}}, ensure_ascii=True, indent=1))
    return 0 if R["all_checks_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
