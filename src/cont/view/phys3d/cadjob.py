"""CAD 계산 작업: 형상 생성·편집·검증·표시 메시·STEP을 '같은 형상 버전'으로 한 번에 돌려주는 단일 입구.

계산 위치는 두 가지다. 같은 코드가 둘 다에서 돈다.
- 국소: 이 프로세스에서 OCP로 직접 계산(OCP를 쓸 수 있을 때).
- 원격: 승인된 CAD 계산 환경(cadworker)에 작업을 보내고 상태를 받아 온다(이 PC에서 OCP를 못 쓸 때).
결과에는 `computed_on`이 들어가 어디서 계산했는지 보고에 그대로 쓸 수 있다.

좌표·단위는 cad.py 머리말의 정의를 따른다(mm).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import platform
import tempfile
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable

from cont.view.phys3d import cad

Progress = Callable[[str, float], None]


class Canceled(Exception):
    pass


class CadWorkerError(cad.CadError):
    """원격 CAD 계산 환경과 통신하지 못했거나 작업이 비정상 종료됨. 호출자는 마지막 유효 형상을 유지한다."""


def _dims(kind: str, dims: dict[str, Any]) -> dict[str, float]:
    keys = ("length", "width", "depth") if kind == "beam" else ("lx", "ly", "thickness")
    return {k: float(dims[k]) for k in keys}


def _apply_edit(m: cad.CadModel, edit: dict[str, Any]) -> cad.CadModel:
    op = edit.get("op")
    if op == "add_hole":
        return cad.add_hole(m, float(edit["d"]), float(edit["x"]), float(edit["y"]))
    if op == "edit_hole":
        return cad.edit_hole(m, int(edit["index"]), **{k: float(edit[k]) for k in ("d", "x", "y") if edit.get(k) is not None})
    if op == "add_feature":
        return cad.add_feature(m, dict(edit["feature"]))
    if op == "edit_feature":
        return cad.edit_feature(m, int(edit["index"]), **{k: float(edit[k]) for k in ("r", "d", "depth", "width", "height", "x", "y") if edit.get(k) is not None})
    if op == "edit_dimension":
        return cad.edit_dimension(m, str(edit["name"]), float(edit["value"]))
    raise cad.CadError(f"알 수 없는 편집 연산입니다: {op}")


def run_spec(spec: dict[str, Any], progress: Progress | None = None, cancelled: Callable[[], bool] | None = None) -> dict[str, Any]:
    """spec = {kind, dims, holes, features, edit?, mesh?: quality, step?: bool}. OCP가 있는 곳에서만 호출한다."""
    def stage(name: str, frac: float) -> None:
        if cancelled and cancelled():
            raise Canceled()
        if progress:
            progress(name, frac)

    timings: dict[str, int] = {}
    t = time.time()

    def lap(k: str) -> None:
        nonlocal t
        timings[k] = int((time.time() - t) * 1000)
        t = time.time()

    kind = "beam" if spec.get("kind") == "beam" else "plate"
    stage("형상 생성", 0.05)
    m = cad.build(kind, _dims(kind, spec["dims"]), spec.get("holes") if kind == "plate" else None, spec.get("features") if kind == "plate" else None)
    if spec.get("edit"):
        m = _apply_edit(m, spec["edit"])
    lap("build_ms")
    stage("형상 검증", 0.3)
    out: dict[str, Any] = {"ok": True, "kind": kind, "version": m.version, "dims": m.dims, "holes": [dict(h) for h in m.holes], "features": [dict(f) for f in m.features],
                           "history": m.history, "validate": cad.validate(m)}
    lap("validate_ms")
    if spec.get("mesh"):
        stage("표시 메시", 0.5)
        mesh = cad.tessellate_cached(m, str(spec["mesh"]))
        out["mesh"] = {**mesh, "version": m.version}
        lap("mesh_ms")
    if spec.get("step"):
        stage("STEP 저장·재열기", 0.75)
        with tempfile.TemporaryDirectory() as td:
            p = cad.export_step(m, os.path.join(td, "part.step"))
            raw = p.read_bytes()
            reopen = cad.reopen_check(m, p)
        out["step"] = {"version": m.version, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw), "b64": base64.b64encode(raw).decode("ascii"), "reopen": reopen}
        lap("step_ms")
    stage("완료", 1.0)
    out["timings"] = timings
    out["computed_on"] = {"where": "local", "host": platform.node(), "python": platform.python_version(), "pid": os.getpid(), "engine": cad.engine_info(), "kernel": cad.engine_info()["kernel"]}
    return out


# ---------------------------------------------------------------- 계산 위치 선택
_CFG: dict[str, Any] = {"url": os.environ.get("CONT_PHYS3D_CAD_URL", ""), "token": os.environ.get("CONT_CAD_TOKEN", "")}


def configure(url: str = "", token: str = "") -> None:
    _CFG["url"], _CFG["token"] = url.rstrip("/"), token


def remote_url() -> str:
    return str(_CFG["url"]).rstrip("/")


def _req(method: str, path: str, body: dict | None = None, timeout: float = 15.0) -> dict[str, Any]:
    h = {"Content-Type": "application/json"}
    if _CFG["token"]:
        h["Authorization"] = "Bearer " + str(_CFG["token"])
    r = urllib.request.Request(remote_url() + path, data=json.dumps(body).encode() if body is not None else None, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as f:
            return json.loads(f.read())
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error", str(e))
        except Exception:
            msg = str(e)
        raise CadWorkerError(f"CAD 계산 환경이 요청을 거부했습니다({e.code}): {msg}")
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise CadWorkerError(f"CAD 계산 환경에 연결하지 못했습니다({type(e).__name__}). 마지막 유효 형상을 유지합니다.")


def worker_health() -> dict[str, Any]:
    if not remote_url():
        return {"configured": False, "local_ocp": cad.available()}
    try:
        return {"configured": True, **_req("GET", "/health", timeout=4.0), "local_ocp": cad.available()}
    except CadWorkerError as e:
        return {"configured": True, "ok": False, "error": str(e), "local_ocp": cad.available()}


def run_remote(spec: dict[str, Any], progress: Progress | None = None, cancelled: Callable[[], bool] | None = None, timeout_s: float = 120.0) -> dict[str, Any]:
    jid = _req("POST", "/job", {"spec": spec})["id"]
    t0 = time.time()
    while True:
        if cancelled and cancelled():
            try:
                _req("POST", f"/job/{jid}/cancel", {})
            except CadWorkerError:
                pass
            raise Canceled()
        if time.time() - t0 > timeout_s:
            try:
                _req("POST", f"/job/{jid}/cancel", {})
            except CadWorkerError:
                pass
            raise CadWorkerError(f"CAD 계산이 {int(timeout_s)}초 안에 끝나지 않았습니다. 마지막 유효 형상을 유지합니다.")
        j = _req("GET", f"/job/{jid}")
        if progress and j.get("stage"):
            progress(j["stage"], float(j.get("progress", 0)))
        if j["status"] == "done":
            res = j["result"]
            res["computed_on"] = {**res.get("computed_on", {}), "where": "remote", "worker_url": remote_url()}
            return res
        if j["status"] == "failed":
            raise cad.CadError(j.get("error") or "CAD 계산 실패")
        if j["status"] == "canceled":
            raise Canceled()
        time.sleep(0.1)


def _kill_tree(pid: int) -> None:
    """이 작업 프로세스와 그 자식만 끝낸다(다른 Python·LLM 프로세스는 건드리지 않는다). Windows의 가상환경 실행기는 자식 인터프리터를 따로 띄우므로 트리째 끝낸다."""
    import signal
    import subprocess
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=10)             # 이 PID의 트리만
        else:
            os.killpg(pid, signal.SIGKILL)
    except Exception:
        try:
            os.kill(pid, signal.SIGKILL if os.name != "nt" else signal.SIGTERM)
        except Exception:
            pass


def pid_alive(pid: int) -> bool:
    import subprocess
    if os.name == "nt":
        raw = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, timeout=10).stdout or b""     # 콘솔 코드페이지 문제를 피해 바이트로 읽는다
        return f'"{pid}"'.encode() in raw
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def run_process(spec: dict[str, Any], progress: Progress | None = None, cancelled: Callable[[], bool] | None = None, timeout_s: float = 120.0, kill_wait_s: float = 10.0) -> dict[str, Any]:
    """같은 PC의 별도 프로세스(cadproc)에서 계산한다. 시간은 단조 시계로 재고, 입력 전달·종료 대기에도 제한을 둔다.
    취소·시간 초과는 이 작업의 프로세스 트리만 끝내 마지막 유효 형상을 보존한다. 단계별 시각(초)은 결과의 process.phases에 남긴다."""
    import queue
    import subprocess
    import sys
    mono = time.monotonic
    t0 = mono()
    ph: dict[str, float] = {}
    mark = lambda k: ph.setdefault(k, round(mono() - t0, 3))
    kw: dict[str, Any] = {"start_new_session": True} if os.name != "nt" else {}
    p = subprocess.Popen([sys.executable, "-m", "cont.view.phys3d.cadproc"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", env=dict(os.environ), **kw)
    mark("spawned")
    q: "queue.Queue[str | None]" = queue.Queue()
    err: list[str] = []
    threading.Thread(target=lambda: ([q.put(ln) for ln in p.stdout], q.put(None)), daemon=True).start()           # type: ignore[union-attr]
    threading.Thread(target=lambda: err.append(p.stderr.read()[-600:]), daemon=True).start()                      # type: ignore[union-attr]

    def feed() -> None:                                       # 입력 전달이 막혀도 시간 제한 감시가 멈추지 않도록 별도 스레드에서 쓴다
        try:
            p.stdin.write(json.dumps(spec))                  # type: ignore[union-attr]
            p.stdin.close()                                  # type: ignore[union-attr]
            mark("input_sent")
        except (OSError, ValueError):
            ph.setdefault("input_failed", round(mono() - t0, 3))
    threading.Thread(target=feed, daemon=True).start()
    res, error, child_pid, why = None, None, None, None
    try:
        while True:
            if cancelled and cancelled():
                why = "canceled"
                raise Canceled()
            if mono() - t0 > timeout_s:
                why = "timeout"
                raise CadWorkerError(f"CAD 계산이 {int(timeout_s)}초 안에 끝나지 않아 작업 프로세스를 끝냈습니다. 마지막 유효 형상을 유지합니다.")
            try:
                ln = q.get(timeout=0.1)
            except queue.Empty:
                continue
            if ln is None:
                mark("stdout_closed")
                break
            try:
                o = json.loads(ln)
            except ValueError:
                continue
            if "hello" in o:
                child_pid = o["hello"]["pid"]
                mark("child_started")
            elif "progress" in o:
                mark("first_progress")
                if progress:
                    progress(o["progress"][0], float(o["progress"][1]))
            elif "result" in o:
                res = o["result"]
                mark("result_received")
            elif "error" in o:
                error = o
                mark("error_received")
    except (Canceled, CadWorkerError) as e:
        e.process = {"phases": ph, "pids": [p.pid, child_pid], "ended": why}      # type: ignore[attr-defined]
        raise
    finally:
        if p.poll() is None:
            _kill_tree(p.pid)
        try:
            p.wait(timeout=kill_wait_s)                        # 종료 대기에도 제한을 둔다
            mark("exited")
        except subprocess.TimeoutExpired:
            ph["exit_wait_timeout"] = round(mono() - t0, 3)
        if child_pid and why and pid_alive(child_pid):
            _kill_tree(child_pid)
    if res is None and error is None:
        raise CadWorkerError("CAD 작업 프로세스가 결과 없이 종료되었습니다(코드 %s). 마지막 유효 형상을 유지합니다. %s" % (p.returncode, (err[0] if err else "")[-200:]))
    if error is not None:
        raise (cad.CadError(error["error"]) if error.get("kind") == "cad" else CadWorkerError("CAD 작업 프로세스 오류: " + error["error"]))
    res["computed_on"] = {**res.get("computed_on", {}), "where": "local-process"}
    res["process"] = {"phases": ph, "pid": child_pid, "launcher_pid": p.pid, "exit_code": p.returncode, "timeout_s": timeout_s}
    return res


def run(spec: dict[str, Any], progress: Progress | None = None, cancelled: Callable[[], bool] | None = None) -> dict[str, Any]:
    """실행 위치: 원격 지정 시 원격, 아니면 이 PC(Gmsh는 별도 프로세스, OCP는 이 프로세스). 선택한 엔진을 쓸 수 없으면 이유를 밝히고 다른 엔진으로 바꾸지 않는다."""
    if remote_url():
        return run_remote(spec, progress, cancelled)
    if cad.available():
        if cad.engine() == "gmsh" and os.environ.get("CONT_PHYS3D_CAD_INPROC") != "1":
            return run_process(spec, progress, cancelled)
        return run_spec(spec, progress, cancelled)
    st = cad.engine_status()
    raise cad.CadError(f"CAD 엔진({cad.engine()})을 쓸 수 없습니다: {st['label']}" + (f" — {st['detail']}" if st.get("detail") else "") + ". 설정(CONT_PHYS3D_CAD_ENGINE)을 확인하세요. 다른 엔진으로 자동 전환하지 않습니다.")


def kernel_ready() -> bool:
    """CAD 계산이 가능한 경로가 있는가(선택한 엔진이 이 PC에서 가능하거나 지정된 원격 환경이 있음)."""
    return bool(remote_url()) or cad.available()


# ---------------------------------------------------------------- 근거 카드 요약(같은 형상은 한 번만 계산)
_DESC: dict[str, dict[str, Any]] = {}


def describe(kind: str, params: dict[str, Any], holes: list[dict[str, float]] | None = None, features: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    if not kernel_ready():
        return None
    k = "beam" if kind == "beam" else "plate"
    dims = ({"length": params["length"], "width": params["width"], "depth": params["depth"]} if k == "beam" else {"lx": params["lx"], "ly": params["ly"], "thickness": params["thickness"]})
    spec = {"kind": k, "dims": dims, "holes": holes or [], "features": (features or []) if k == "plate" else []}
    key = json.dumps(spec, sort_keys=True)
    if key not in _DESC:
        r = run(spec)
        if len(_DESC) > 128:
            _DESC.pop(next(iter(_DESC)))
        _DESC[key] = {"kernel": r["computed_on"].get("kernel", "?"), "engine": r["computed_on"].get("engine"), "operations": [h["op"] for h in r["history"]], "dims_mm": r["dims"], "holes": r["holes"], "features": r["features"], **r["validate"],
                      "computed_on": r["computed_on"], "note": "화면의 3D 메시는 이 CAD 솔리드를 삼각분할한 것이고 계산 격자는 아닙니다."}
    return _DESC[key]
