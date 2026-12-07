"""검토별 비동기 실행(서버 작업): 화면과 분리된 생명주기로 한 검토의 현재 조건을 계산하고, 응답은 **그 검토의 세션에만** 기록한다.

- 시작은 저장된 검토 세션의 조건과 개정을 고정(base_revision·params)해 작업 ID(run-…)를 만든다. 같은 요청 ID(request_id)의 재전송은 새 실행을 만들지 않는다.
  검토마다 동시에 하나만 실행한다. 다른 검토의 실행·화면과 섞이지 않는다.
- 끝났을 때 세션의 개정이 고정한 값과 같고 저장 조건도 같을 때만 현재 결과로 올린다. 그 사이에 조건·세션이 바뀌었으면 결과는 **이력**에만 남기고 현재 결과로 올리지 않는다(late).
- 취소는 '요청'과 '엔진 중단 확인'을 구분한다. 이 계산 엔진(보 해석해·열 유한차분)은 중간에 멈출 수 없어 취소 요청 뒤에도 끝까지 돌 수 있고, 그 결과는 취소 뒤 도착으로 이력에만 남긴다.
- 서버가 다시 시작되면 실행 중이던 작업은 이어지지 않는다: 기록에는 interrupted로 남기고 조용히 성공으로 쓰지 않는다.
- 지원 범위: 보·열 두 경로(기존 해석). 그 밖의 종류는 접수 단계에서 이유를 적어 거절한다. 성공형 샘플 결과를 만들지 않는다.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

from cont.view.phys3d import data, session

REQ = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
RUN_ID = re.compile(r"^run-[0-9a-f]{16}$")
KEEP = 50                        # 검토마다 남기는 실행 기록 수(오래된 기록부터 정리). 프로젝트 전체 상한이 아니라 검토별이다
KEEP_REQ = 5000                  # 요청 ID(멱등 키) 색인 보존 수. 실행 기록이 정리돼도 같은 요청 ID는 새 실행이 되지 않는다
ACTIVE = ("queued", "running")
_RUNNING: dict[str, dict[str, Any]] = {}
_G = threading.Lock()
_COMPUTE = threading.Lock()
DURING_COMPUTE: Callable[[dict[str, Any]], None] | None = None     # 시험용: 엔진을 시작한 직후 호출(엔진이 도는 중의 취소·조건 변경을 흉내 낼 때만 쓴다). 운영에서는 None
BEFORE_COMPUTE: Callable[[dict[str, Any]], None] | None = None     # 시험용: 계산 직전 호출(느린 실행을 흉내 낼 때만 쓴다). 운영에서는 None
AFTER_ADOPT_SAVE: Callable[[dict[str, Any]], None] | None = None   # 시험용: 세션 반영 직후·끝 상태 확정 전에 호출(취소 경합 장벽). 운영에서는 None
AFTER_FINAL: Callable[[dict[str, Any]], None] | None = None        # 시험용: 끝 상태 확정 직후·원장 기록 전에 호출. 운영에서는 None


class RunError(ValueError):
    def __init__(self, msg: str, http: int = 400):
        super().__init__(msg)
        self.http = http


def _file(project: str) -> Path:
    from cont.view.phys3d import reviews
    return reviews._dir() / (project + ".runs.json")


def _doc(project: str) -> dict[str, Any]:
    p = _file(project)
    if not p.is_file() or p.is_symlink():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        raise RunError("실행 기록 파일을 읽을 수 없습니다(원본은 그대로 두었습니다)", 422)


_UNLOGGED: dict[str, tuple[str, dict[str, Any]]] = {}   # 끝 상태를 원장에 못 적은 실행(메모리에만 확정). 다음 조회 때 다시 적는다


def _reconcile(r: dict[str, Any]) -> None:
    """끊긴 실행(원장에는 대기·실행 중인데 메모리에 없음)을 실제로 남은 흔적과 대조해 사실대로 정한다. 재시작이라고 단정하지 않는다."""
    ref = r.get("result_ref") or {}
    cur = None
    try:
        from cont.view.phys3d import session
        cur = ((session.load(r["session_id"])["state"].get("result_refs") or {}).get("current") or {}).get("run_id")
    except Exception:
        cur = None
    if ref.get("run_id") and cur == ref["run_id"]:
        r["state"], r["reason"], r["reconciled"] = "done", "원장에 끝 상태를 적기 전에 기록이 끊겼지만 결과는 이 검토 세션에 반영되어 있어 사실대로 정리했습니다", True
    elif ref.get("run_id"):
        r["state"], r["reason"], r["reconciled"] = "late", "결과 산출물은 저장됐지만 현재 결과로 반영된 것은 확인되지 않아 이력에만 남깁니다(원장 기록이 끊긴 원인은 확정하지 못함)", True
    else:
        r["state"], r["reason"] = "interrupted", "이어지지 않았습니다(서버 재시작 또는 기록 중단 — 원인은 확정하지 못했고 결과 산출물은 확인되지 않았습니다). 같은 조건으로 다시 실행할 수 있습니다"


def _load(project: str) -> list[dict[str, Any]]:
    runs = _doc(project).get("runs") or []
    for i, r in enumerate(runs):
        if r.get("state") in ACTIVE and r["run_id"] not in _RUNNING:
            u = _UNLOGGED.get(r["run_id"])
            if u is not None and u[0] == project:                    # 이 프로세스가 확정했지만 원장에 못 적은 실행은 확정 상태를 그대로 쓴다
                runs[i] = {k: v for k, v in u[1].items() if not k.startswith("_")}
            else:
                _reconcile(r)
    return runs


def _retry_unlogged(project: str) -> None:
    for rid, (pr, run) in list(_UNLOGGED.items()):
        if pr != project:
            continue
        try:
            _update(project, run)
            _UNLOGGED.pop(rid, None)
        except (OSError, RunError):
            pass


def _req_index(project: str) -> dict[str, dict[str, Any]]:
    idx = _doc(project).get("request_ids")
    return idx if isinstance(idx, dict) else {}


def _trim(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """검토마다 최근 KEEP개만 남긴다(진행 중 실행은 항상 남긴다). 프로젝트 전체를 한 번에 자르지 않는다."""
    per: dict[str, int] = {}
    keep: list[dict[str, Any]] = []
    for r in reversed(runs):
        n = per.get(r["review_id"], 0)
        if n < KEEP or r.get("state") in ACTIVE:
            keep.append(r)
            per[r["review_id"]] = n + 1
    keep.reverse()
    return keep


def _save(project: str, runs: list[dict[str, Any]]) -> None:
    idx = dict(_req_index(project))
    for r in runs:                                                  # 모든 실행의 요청 ID를 색인에 남긴다(기록이 정리돼도 멱등 키는 유지)
        if r.get("request_id"):
            idx[r["request_id"]] = {"review_id": r["review_id"], "run_id": r["run_id"]}
    if len(idx) > KEEP_REQ:
        idx = dict(list(idx.items())[-KEEP_REQ:])
    runs = _trim(runs)
    d = _file(project).parent
    d.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".rr.", suffix=".tmp", dir=str(d))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"schema": "cont.phys3d.review_runs/1", "project_id": project, "runs": runs, "request_ids": idx}, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, d / (project + ".runs.json"))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _update(project: str, run: dict[str, Any]) -> None:
    with _G:
        runs = _load(project)
        for i, r in enumerate(runs):
            if r["run_id"] == run["run_id"]:
                runs[i] = {k: v for k, v in run.items() if not k.startswith("_")}
                break
        else:
            runs.append({k: v for k, v in run.items() if not k.startswith("_")})
        _save(project, runs)


def _view(r: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in r.items() if not k.startswith("_")}


def _stamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _execute(project: str, run: dict[str, Any]) -> None:
    kind, params, sid = run["kind"], run["params"], run["session_id"]
    try:
        if BEFORE_COMPUTE is not None:
            BEFORE_COMPUTE(run)
        while not _COMPUTE.acquire(timeout=0.2):                    # 전역 직렬 계산: 앞선 실행이 끝나길 기다리는 동안은 queued다
            if run.get("cancel_requested"):
                run.update(state="cancelled", finished_at=_stamp(), reason="대기 중에 취소를 요청해 엔진을 시작하지 않았습니다", engine_stopped=True)
                _finish(project, run)
                return
        try:
            if run.get("cancel_requested"):
                run.update(state="cancelled", finished_at=_stamp(), reason="취소를 요청해 엔진을 시작하지 않았습니다", engine_stopped=True)
                _finish(project, run)
                return
            run["state"] = "running"
            if DURING_COMPUTE is not None:
                DURING_COMPUTE(run)
            from cont.view.phys3d import chat
            out = data.beam_payload(dict(params)) if kind == "beam" else data.heat_payload(dict(params))
            out["evidence"] = chat.evidence_card(kind, {**chat.DEFAULTS[kind], **params}, out, {})
            ptr = session.record_result(kind, dict(params), out)
        finally:
            _COMPUTE.release()
    except Exception as e:                                          # 계산·산출물 기록 실패는 실패로 남기고 현재 결과를 바꾸지 않는다
        run.update(state="failed", finished_at=_stamp(), reason=f"{type(e).__name__}: {str(e)[:200]}")
        _finish(project, run)
        return
    run["result_ref"] = {k: ptr.get(k) for k in ("run_id", "result_id", "sha256", "calculated_at")}
    try:
        _update(project, run)                                       # 체크포인트: 산출물은 저장됐다(끊겨도 재조회 때 세션과 대조해 사실대로 정리할 수 있다)
    except (OSError, RunError):
        pass
    why = None
    with _G:                                                        # 취소 요청과 결과 채택의 최종 경계: 이 잠금 안에서 한쪽만 이긴다
        if run.get("cancel_requested"):
            why = "취소를 요청한 뒤 도착한 결과입니다(엔진은 중간에 멈출 수 없었습니다). 현재 결과로 올리지 않았습니다"
        else:
            run["adopting"] = True
    if not why:
        try:
            body = session.load(sid)
            st = body["state"]
            if body["revision"] != run["base_revision"] or not session._same_cond(params, (st.get("params") or {}).get(kind) or {}):
                why = "실행하는 동안 이 검토의 조건이 바뀌어 이전 조건의 결과로 이력에만 남겼습니다"
            else:
                st.pop("restore_check", None)
                st.pop("saved_result", None)
                refs = dict(st.get("result_refs") or {})
                refs.pop("current_prior", None)
                refs["current"] = ptr
                st["result_refs"] = refs
                session.save(st, sid, body["revision"])
                if AFTER_ADOPT_SAVE is not None:
                    AFTER_ADOPT_SAVE(run)                           # 시험용 장벽: 세션에는 반영됐고 끝 상태는 아직 확정되지 않은 지점
        except session.SessionConflict:
            why = "저장하는 순간 이 검토가 다른 곳에서 바뀌어 이력에만 남겼습니다"
        except session.SessionError as e:
            why = f"이 검토 세션에 기록하지 못해 이력에만 남겼습니다({str(e)[:120]})"
        except OSError as e:                                        # 디스크 오류: 산출물은 남았으니 참조를 이력에 보존하고 현재 결과로는 올리지 않는다
            why = f"이 검토 세션을 저장하지 못했습니다({type(e).__name__}). 결과는 이력에 참조로 남겼고 현재 결과로 올리지 않았습니다"
        except Exception as e:                                      # 예상 밖 오류도 반영하지 않은 것으로 이력에 남기고 반영 중 표시를 반드시 푼다
            why = f"이 검토 세션에 기록하는 중 오류가 났습니다({type(e).__name__}). 현재 결과로 올리지 않았습니다"
    with _G:                                                        # 반영 중 해제와 끝 상태 확정을 한 잠금 안에서 한다: 취소는 이 사이에 끼어들 수 없다
        run["adopting"] = False
        if why:
            run.update(state="cancelled_late" if run.get("cancel_requested") else "late", reason=why, engine_stopped=False if run.get("cancel_requested") else None)
        else:
            run["state"] = "done"
        run["finished_at"] = _stamp()
    if AFTER_FINAL is not None:
        AFTER_FINAL(run)                                            # 시험용 장벽: 끝 상태는 확정됐고 원장 기록은 아직인 지점
    _finish(project, run)


def _finish(project: str, run: dict[str, Any]) -> None:
    try:
        _update(project, run)
    except (OSError, RunError) as e:                                # 끝 상태를 원장에 못 적었다: 메모리 등록은 풀되 확정 상태를 따로 보관해 조회에 쓰고 다시 적는다(성공으로도 재시작으로도 단정하지 않는다)
        run["ledger_error"] = type(e).__name__
        _UNLOGGED[run["run_id"]] = (project, run)
    finally:
        with _G:
            _RUNNING.pop(run["run_id"], None)


def start(project: str, review_id: Any, request_id: Any) -> dict[str, Any]:
    from cont.view.phys3d import reviews
    project = reviews._check_project(project)
    if not isinstance(request_id, str) or not REQ.match(request_id):
        raise RunError("request_id는 8~64자의 영문·숫자·_·-여야 합니다")
    doc = reviews._read(project)
    rv = next((r for r in doc["reviews"] if r["review_id"] == review_id), None)
    if rv is None:
        raise RunError("그 검토가 없습니다", 404)
    with _G:
        runs = _load(project)
        dup = next((r for r in runs if r.get("request_id") == request_id), None)
        if dup is None:
            old = _req_index(project).get(request_id)
            if old is not None:                                       # 실행 기록은 정리됐지만 같은 요청 ID가 쓰인 적이 있다: 새 실행을 만들지 않는다
                if old.get("review_id") != review_id:
                    raise RunError("같은 요청 ID가 다른 검토에 쓰였습니다", 409)
                return {"run": {"run_id": old.get("run_id"), "request_id": request_id, "review_id": review_id, "state": "history_trimmed",
                                "reason": "이 요청은 이미 처리되었고 오래된 실행 기록은 보존 한도로 정리되었습니다. 새로 실행하지 않았습니다"}, "created": False}
        if dup is not None:                                           # 같은 요청 ID의 재전송: 새 실행을 만들지 않는다
            if dup["review_id"] != review_id:
                raise RunError("같은 요청 ID가 다른 검토에 쓰였습니다", 409)
            return {"run": _view(_RUNNING.get(dup["run_id"]) or dup), "created": False}
        if any(r["review_id"] == review_id and r["run_id"] in _RUNNING for r in runs) or any(x["review_id"] == review_id for x in _RUNNING.values()):
            raise RunError("이 검토는 이미 실행 중입니다. 끝난 뒤 다시 시작해 주세요", 409)
        body = session.load(rv["session_id"])
        st = body["state"]
        kind = st.get("kind")
        if kind not in ("beam", "heat"):
            raise RunError("이 검토의 계산 종류는 서버 실행을 지원하지 않습니다(보·열만 지원). 계산하지 않았습니다", 422)
        params = (st.get("params") or {}).get(kind)
        if not isinstance(params, dict):
            raise RunError("이 검토에 저장된 조건이 없어 실행하지 않았습니다", 422)
        run = {"run_id": "run-" + secrets.token_hex(8), "request_id": request_id, "review_id": review_id, "session_id": rv["session_id"], "project_id": project, "kind": kind,
               "base_revision": body["revision"], "params": dict(params), "state": "queued" if _COMPUTE.locked() else "running", "started_at": _stamp(), "cancel_requested": False}
        _RUNNING[run["run_id"]] = run
        runs.append(_view(run))
        try:
            _save(project, runs)                                      # 접수 기록이 남지 않으면 접수하지 않는다(메모리 등록을 되돌리고 명시적으로 실패)
        except (OSError, RunError) as e:
            _RUNNING.pop(run["run_id"], None)
            raise RunError(f"실행 기록을 저장하지 못해 접수하지 않았습니다({type(e).__name__}). 계산하지 않았습니다", 507)
    try:
        threading.Thread(target=_execute, args=(project, run), daemon=True).start()
    except RuntimeError as e:                                         # 스레드를 못 만들면 끝 상태를 남기고 실패로 알린다
        run.update(state="failed", finished_at=_stamp(), reason=f"실행을 시작하지 못했습니다({type(e).__name__})")
        _finish(project, run)
        raise RunError("실행을 시작하지 못했습니다. 계산하지 않았습니다", 503)
    return {"run": _view(run), "created": True}


def get(project: str, run_id: Any) -> dict[str, Any]:
    from cont.view.phys3d import reviews
    project = reviews._check_project(project)
    if not isinstance(run_id, str) or not RUN_ID.match(run_id):
        raise RunError("실행 ID 형식이 맞지 않습니다")
    _retry_unlogged(project)                                         # 잠금 밖에서: 끝 상태를 못 적은 실행이 있으면 먼저 다시 적어 본다
    with _G:
        live = _RUNNING.get(run_id)
        if live is not None and live.get("project_id") == project:
            return {"run": _view(live)}
        u = _UNLOGGED.get(run_id)
        if u is not None and u[0] == project:
            return {"run": _view(u[1])}
        r = next((x for x in _load(project) if x["run_id"] == run_id), None)
    if r is None:
        raise RunError("그 실행을 찾을 수 없습니다", 404)
    return {"run": r}


def cancel(project: str, run_id: Any) -> dict[str, Any]:
    out = get(project, run_id)
    run = out["run"]
    if run["state"] not in ACTIVE:
        raise RunError("이미 끝난 실행은 취소할 수 없습니다", 409)
    with _G:
        live = _RUNNING.get(run_id)
        if live is None or live.get("state") not in ACTIVE:         # 잠금 안에서 실제 상태를 다시 확인한다(밖에서 읽은 값은 오래됐을 수 있다)
            raise RunError("이미 끝난 실행은 취소할 수 없습니다", 409)
        if live.get("adopting"):
            raise RunError("결과를 반영하는 중이라 취소할 수 없습니다. 끝난 뒤 이력에서 확인해 주세요", 409)
        live["cancel_requested"] = True
        view = _view(live)
        try:                                                           # 취소 요청을 디스크에 남긴다(다시 읽어도 요청 사실이 보인다)
            runs = _load(project)
            for i, r in enumerate(runs):
                if r["run_id"] == run_id:
                    runs[i] = view
            _save(project, runs)
        except (OSError, RunError):
            live["cancel_requested"] = False
            raise RunError("취소 요청을 기록하지 못했습니다. 다시 시도해 주세요", 507)
    note = ("대기 중이라 엔진을 시작하지 않고 취소됩니다" if view["state"] == "queued" else
            "취소를 요청했습니다. 엔진은 중간에 멈출 수 없어 끝까지 돌 수 있고, 그 결과는 현재 결과로 올리지 않고 이력에만 남깁니다")
    return {"run": view, "note": note}


def history(project: str, review_id: Any) -> dict[str, Any]:
    """검토별 실행 이력(최신 순): 시각·조건 요약·상태·사유·결과 참조. 읽기만 하며 계산하지 않는다."""
    from cont.view.phys3d import reviews
    project = reviews._check_project(project)
    _retry_unlogged(project)
    with _G:
        runs = [r for r in _load(project) if r["review_id"] == review_id]
        live = {k: v for k, v in _RUNNING.items()}
    items = []
    for r in reversed(runs):
        r = _view(live.get(r["run_id"]) or r)
        items.append({"run_id": r["run_id"], "state": r["state"], "kind": r["kind"], "started_at": r.get("started_at"), "finished_at": r.get("finished_at"),
                      "base_revision": r.get("base_revision"), "params": r.get("params"), "reason": r.get("reason"), "result_ref": r.get("result_ref"),
                      "adopted": r["state"] == "done", "cancel_requested": r.get("cancel_requested", False),
                      "reconciled": bool(r.get("reconciled")), "ledger_error": r.get("ledger_error")})
    return {"project": project, "review_id": review_id, "keep_per_review": KEEP, "runs": items, "read_only": True}


def history_result(project: str, review_id: Any, run_id: Any) -> dict[str, Any]:
    """이력의 실행 하나가 만든 결과를 읽기 전용으로 읽는다(저장된 산출물과 해시 대조만, 계산·채택·세션 변경 없음). 이 프로젝트·이 검토의 실행만 열린다.
    삭제·변조·읽기 실패는 상태로 알리고 자동으로 다시 계산하지 않는다."""
    from cont.view.phys3d import reviews, studio_read
    project = reviews._check_project(project)
    if not isinstance(run_id, str) or not RUN_ID.match(run_id):
        raise RunError("실행 ID 형식이 맞지 않습니다")
    out = history(project, review_id)
    h = next((x for x in out["runs"] if x["run_id"] == run_id), None)
    if h is None:
        raise RunError("이 검토의 실행 이력에 없는 실행입니다", 404)
    ref = h.get("result_ref") or {}
    if not ref.get("run_id"):
        return {"run": h, "result": {"status": "none", "reason": "이 실행은 저장된 결과 산출물이 없습니다(실패·취소·중단)"}, "read_only": True, "current_result": False}
    res = studio_read._result_summary(ref, False)
    cur = None
    try:
        from cont.view.phys3d import session
        rv = next(r for r in reviews._read(project)["reviews"] if r["review_id"] == review_id)
        cur = (((session.load(rv["session_id"])["state"].get("result_refs") or {}).get("current")) or {}).get("run_id")
    except Exception:
        cur = None
    return {"run": h, "result": res, "read_only": True, "current_result": bool(cur and cur == ref.get("run_id")),
            "note": "저장된 결과를 읽기만 했습니다. 현재 결과로 올리거나 다시 계산하지 않았습니다"}


def summary(project: str, review_id: str) -> dict[str, Any]:
    """검토 탭에 보이는 실행 요약: 가장 최근 실행의 상태와 이력 수. 읽기만 한다."""
    try:
        with _G:
            runs = [r for r in _load(project) if r["review_id"] == review_id]
            live = [x for x in _RUNNING.values() if x["review_id"] == review_id and x.get("project_id") == project]
    except RunError:
        return {"state": "unreadable"}
    if live:
        r = _view(live[0])
    elif runs:
        r = runs[-1]
    else:
        return {"state": "none", "history": 0}
    return {"state": r["state"], "run_id": r["run_id"], "reason": r.get("reason"), "cancel_requested": r.get("cancel_requested", False),
            "history": sum(1 for x in runs if x["state"] in ("late", "cancelled_late")), "total": len(runs)}
