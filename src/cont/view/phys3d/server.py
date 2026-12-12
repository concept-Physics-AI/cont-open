"""독립 검토 서버: 렌더러 계약 데이터를 만드는 무상태 계산 창구. 기존 Studio 서버·프로젝트·저장소를 쓰지 않는다.

    python -m cont.view.phys3d.server --port 8801
"""
from __future__ import annotations

import argparse
import json
import time
import os
import threading
from typing import Any
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from cont.view.phys3d import cadjob, chat, data, run_info, runlog, session, step_store
from cont.view.phys3d.jobs import JobStore
from cont.view.phys3d.page import page
from cont.view.switcher import with_switcher


def _params(q: dict[str, list[str]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for k, v in q.items():
        s = v[0]
        try:
            out[k] = float(s)
        except ValueError:
            out[k] = s
    return out


def _features(qs: dict[str, list[str]]) -> list[dict[str, Any]]:
    """쿼리 `features=<JSON 배열>`(필렛·모따기·포켓·단차 사양). 형식이 틀리면 ValueError."""
    raw = (qs.get("features") or [""])[0]
    if not raw:
        return []
    arr = json.loads(raw)
    if not isinstance(arr, list) or len(arr) > 16 or any(not isinstance(f, dict) or "op" not in f for f in arr):
        raise ValueError("features는 op가 있는 객체 목록(최대 16개)이어야 합니다")
    return arr


def _holes(qs: dict[str, list[str]]) -> list[dict[str, float]]:
    """쿼리 `holes=d:x:y,d:x:y` 를 구멍 목록으로 읽는다(잘못된 값은 ValueError)."""
    raw = (qs.get("holes") or [""])[0]
    out = []
    for part in [x for x in raw.split(",") if x]:
        d, x, y = (float(v) for v in part.split(":"))
        out.append({"d": d, "x": x, "y": y})
    return out


def _spec(qs: dict[str, list[str]], mesh: str | None = None, step: bool = False) -> dict[str, Any]:
    q = _params(qs)
    kind = "beam" if q.get("kind") == "beam" else "plate"
    dims = ({k: q.get(k, d) for k, d in (("length", 400.0), ("width", 20.0), ("depth", 30.0))} if kind == "beam"
            else {k: q.get(k, d) for k, d in (("lx", 100.0), ("ly", 60.0), ("thickness", 10.0))})
    return {"kind": kind, "dims": dims, "holes": _holes(qs) if kind == "plate" else [], "features": _features(qs) if kind == "plate" else [], "mesh": mesh, "step": step}


COMPUTE_LOG = runlog.LOG   # 서버가 실제로 계산기에 들어간 기록(계산기 입구에서 남긴다: data.beam_payload·heat_payload, fem_conditions.run_conditions)


_ARMED = False


def arm_signals() -> None:
    """종료 신호(SIGTERM·Windows 콘솔 중단)를 Ctrl+C와 같은 정상 종료 경로(소켓 닫기, 종료 코드 0)로 보내고, 끊어진 연결(SIGPIPE)은 무시한다. 주 스레드에서만 동작한다."""
    import signal

    def _graceful(_sig: int, _frm: object) -> None:
        raise KeyboardInterrupt

    try:
        for name in ("SIGTERM", "SIGBREAK"):
            sg = getattr(signal, name, None)
            if sg is not None:
                signal.signal(sg, _graceful)
        if hasattr(signal, "SIGPIPE"):
            signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    except (ValueError, OSError):
        pass


def _note_runs(provider, text: str, st0: dict, res: dict, req: dict | None, rejected: dict | None) -> list[dict]:
    """한 대화 요청의 실행 레코드를 만들어 서버에 보관하고 돌려준다(기록 실패가 대화 응답을 막지 않는다)."""
    try:
        ver_in = chat.geom_version(st0)
        ver_out = chat.geom_version({"kind": res.get("kind"), "params": res.get("params"), "holes": res.get("holes"), "features": res.get("features")}) if res.get("ok") and not rejected else None
        runs = run_info.build_for_request(text=text[:500], state=st0, res=res, req=req, provider=provider, ver_in=ver_in, ver_out=ver_out, rejected=rejected)
        run_info.put_pending(runs)
        return runs
    except Exception as e:                                                        # 기록 실패는 대화를 막지 않되 응답에 드러낸다(조용히 없는 척하지 않는다)
        if isinstance(res, dict):
            res["run_info_error"] = f"{type(e).__name__}: {str(e)[:160]}"
        return []


def make_server(port: int = 8801, build: str = "", provider=None) -> ThreadingHTTPServer:
    from cont.runtime_identity import capture, public_view
    ident = capture({"port": port, "build": build or "물리 검토 화면(독립 실행)", "scope": "phys3d-review"})
    html = with_switcher(page(), "physics", None, "server").encode("utf-8")      # 공통 상단 메뉴(Studio·FAB과 같은 모듈)
    jobs = JobStore(cadjob.run)
    lock = threading.Semaphore(2)                                     # 동시 계산을 제한해 서버가 계산 폭주로 멈추지 않게 한다(화면은 서버 계산과 별개로 계속 그려진다)

    class H(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, ctype: str, headers: dict[str, str] | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):   # 화면이 오래된 요청을 취소한 경우
                pass

        def _json(self, code: int, obj: object) -> None:
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _target_act(self, gt, gr, b, act, tid, base, provider, lock):
            if act == "create":
                return self._json(200, gt.create_blank(b.get("name", "")))
            if act == "import":
                return self._json(200, gt.import_cad(b.get("filename", ""), b.get("b64", ""), b.get("name", "")))
            if act == "attach":
                return self._json(200, gt.attach_cad(tid, b.get("filename", ""), b.get("b64", "")))
            if act == "unit":
                return self._json(200, gt.set_unit(tid, b.get("unit", ""), base))
            if act == "conditions":
                return self._json(200, gt.set_conditions(tid, b.get("params") or {}, b.get("part_id"), base))
            if act == "note":
                return self._json(200, gt.add_note(tid, b.get("part_id"), b.get("text", ""), base))
            if act == "material":
                return self._json(200, gt.link_material(tid, b.get("part_id"), b.get("material", ""), base))
            if act == "chat":
                return self._json(200, gt.chat(tid, b.get("part_id"), b.get("text", ""), provider, base))
            if act == "calc":
                with lock:                                              # 계산은 동시 수를 제한한다
                    out = gt.calc(tid, b.get("part_id"), b.get("params") or {}, base)
                return self._json(200 if out.get("supported") else 409, out)
            if act == "review_create":
                return self._json(200, gr.create(tid, b.get("part_id"), b.get("name", ""), b.get("point"), b.get("parent_id"), b.get("purpose", "")))
            if act == "review_chat":
                return self._json(200, gr.chat(tid, b.get("review_id"), b.get("text", ""), provider, b.get("request_id", ""), b.get("refs")))
            if act in ("shared_create_preview", "shared_create", "shared_preview", "shared_apply", "shared_scope"):
                from cont.view.phys3d import gen_shared as gsh
                P = b.get("params") or {}
                if act == "shared_create_preview":
                    return self._json(200, gsh.create_preview(tid, list(b.get("review_ids") or []), P))
                if act == "shared_create":
                    return self._json(200, gsh.create(tid, b.get("name", ""), list(b.get("review_ids") or []), P, b.get("plan_fp")))
                if act == "shared_preview":
                    return self._json(200, gsh.preview(tid, b.get("shared_id"), P))
                if act == "shared_scope":
                    return self._json(200, gsh.set_scope(tid, b.get("review_id"), str(b.get("mode") or ""), P, bool(b.get("dry_run"))))
                return self._json(200, gsh.apply(tid, b.get("shared_id"), P, b.get("shared_rev"), b.get("plan_fp")))
            if act == "review_conditions":
                return self._json(200, gr.set_conditions(tid, b.get("review_id"), b.get("params") or {}, base))
            if act == "review_hyp":
                return self._json(200, gr.hypothesis(tid, b.get("review_id"), b.get("op", ""), b))
            if act == "review_draft":
                return self._json(200, gr.draft_set(tid, b.get("review_id"), b.get("kind", ""), b.get("value"), b.get("base_draft_rev"), b.get("base_cond_rev")))
            if act == "review_layout":
                return self._json(200, gr.layout(tid, b.get("panels") or {}, b.get("active"), base))
            if act == "review_calc":
                return self._json(200, gr.calc_start(tid, b.get("review_id"), b.get("params") or {}, b.get("request_id", "")))
            if act == "review_cancel":
                return self._json(200, gr.cancel(tid, b.get("run_id")))
            return self._json(400, {"error": "알 수 없는 동작입니다"})

        def do_GET(self) -> None:  # noqa: N802
            u = urlsplit(self.path)
            runlog.set_exec(self.headers.get("X-Exec-Id"), self.headers.get("X-Request-Id"))
            if u.path in ("/", "/index.html"):
                return self._send(200, html, "text/html; charset=utf-8")
            if u.path == "/__scope":                           # 브라우저 임시 보관의 사용자 범위: 로그인 앞단 없이 이 서버를 직접 띄운 실행만 'local'. 앞단 뒤에서는 앞단이 사용자별 값을 준다
                if os.environ.get("CONT_BEHIND_FRONT"):
                    return self._send(404, b'{"error":"not here"}', "application/json")
                return self._send(200, b'{"scope":"local"}', "application/json", {"Cache-Control": "no-store"})
            if u.path == "/favicon.ico":
                return self._send(204, b"", "image/x-icon")
            if u.path == "/api/info":
                return self._json(200, {**public_view(ident), "compute_runs": len(COMPUTE_LOG), "llm_provider": getattr(provider, "name", None), "materials": data.MATERIALS,
                                        "scope": {"beam": "양 끝 핀·롤러 단순 지지 · 집중하중 하나 · 해석해", "heat": "2차원 판 · 네 변 온도 고정 · 유한차분(크랭크-니콜슨)"}})
            if u.path == "/api/compute_log":
                q = parse_qs(u.query)
                return self._json(200, runlog.view(int((q.get("since") or ["0"])[0] or 0), (q.get("exec_id") or [None])[0]))
            if u.path in ("/api/beam", "/api/heat"):
                try:
                    with lock:
                        p = _params(parse_qs(u.query))
                        kind = "beam" if u.path.endswith("beam") else "heat"
                        out = data.beam_payload(p) if kind == "beam" else data.heat_payload(p)
                        out["evidence"] = chat.evidence_card(kind, {**chat.DEFAULTS[kind], **p}, out, {})
                        from cont.view.phys3d import session
                        out["result_ref"] = session.record_result(kind, p, out)      # 서버가 만든 결과의 참조(세션은 이 참조만 저장한다)
                        return self._json(200, out)
                except (data.ViewerDataError, ValueError) as e:
                    return self._json(400, {"error": str(e)})
            if u.path == "/api/targets":                       # 범용 작업 공간: 대상 목록(읽기 전용, 요청한 프로젝트의 대상만)
                from cont.view.phys3d import gen_target
                with gen_target.project_scope((parse_qs(u.query).get("project") or [""])[0]):
                    return self._json(200, {"schema": "cont.phys3d.targets/0.1", "targets": gen_target.list_targets()})
            if u.path == "/api/target":                        # 범용 작업 공간: 대상 한 개(부위·메시·메모·대화·이력)
                from cont.view.phys3d import gen_target, gen_review
                try:
                    with gen_target.project_scope((parse_qs(u.query).get("project") or [""])[0]):
                        tid0 = (parse_qs(u.query).get("id") or [""])[0]
                        gen_target._read(tid0)                                 # 프로젝트 경계 확인(먼저)
                        try:
                            gen_review.reconcile(tid0)
                        except gen_target.TargetError:
                            pass
                        return self._json(200, gen_target.get(tid0))
                except gen_target.ProjectMismatch as e:
                    return self._json(403, {"error": str(e), "project_mismatch": True})
                except gen_target.TargetError as e:
                    return self._json(404, {"error": str(e)})
            if u.path in ("/api/target/result", "/api/target/verify", "/api/target/original"):    # 범용 작업 공간: 결과 격자·돌아온 결과 확인·원본 내려받기
                from cont.view.phys3d import gen_target, cad_original
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                try:
                  with gen_target.project_scope(q.get("project", "")):
                    if u.path == "/api/target/result":
                        return self._json(200, gen_target.result(q.get("id", ""), q.get("result", "")))
                    if u.path == "/api/target/verify":
                        return self._json(200, gen_target.verify(q.get("id", ""), q.get("result", ""), q.get("fp", ""), q.get("rev")))
                    rec = gen_target.get(q.get("id", ""), mesh=False)
                    o = (rec.get("source") or {}).get("original") or {}
                    got = cad_original.get(o.get("artifact_id", ""), o.get("sha256"))
                    return self._send(200, got["bytes"], "application/octet-stream", {"Content-Disposition": 'attachment; filename="' + (rec["source"]["filename"] or "original").replace('"', "") + '"', "X-Original-Sha256": got["sha256"]})
                except gen_target.ProjectMismatch as e:
                    return self._json(403, {"error": str(e), "project_mismatch": True})
                except gen_target.ResultUnavailable as e:
                    return self._json(422, {"error": str(e), "result_unavailable": True, "code": e.code})
                except (gen_target.TargetError, cad_original.OriginalError) as e:
                    return self._json(404, {"error": str(e)})
            if u.path == "/api/sessions":                      # 화면이 '어느 세션을 열지' 고르는 최소 목록(읽기 전용, 기존 응답 계약은 바꾸지 않는다)
                from cont.view.phys3d import session
                return self._json(200, {"schema": "cont.phys3d.sessions/0.1", "sessions": session.list_sessions()})
            if u.path == "/api/reviews":                       # 같은 프로젝트의 이름 붙인 검토 목록·두 검토 비교(읽기 전용, 계산 없음)
                from cont.view.phys3d import reviews
                code, out = reviews.handle_get(parse_qs(u.query))
                return self._json(code, out)
            if u.path == "/api/link/session":                  # Studio가 Physics 세션의 변경·결과를 ID·개정·해시로 읽는다(읽기 전용, 프로젝트 접근 검사 포함)
                from cont.view.phys3d import studio_read
                code, out = studio_read.handle_get(parse_qs(u.query))
                return self._json(code, out)
            if u.path == "/api/session":
                try:
                    from cont.view.phys3d import session
                    body = session.load((parse_qs(u.query).get("id") or [""])[0])
                    body["geom_version"] = chat.saved_version(body["state"])        # 서버가 저장본에서 확인한 기준(첫 수정부터 이 값을 쓴다)
                    return self._json(200, body)
                except session.SessionError as e:
                    return self._json(404, {"error": str(e)})
            if u.path == "/api/cad/request/context":            # 현재 세션의 CAD(서버 보관 STEP)와 읽은 면 목록(읽기만, 계산하지 않음)
                from cont.view.phys3d import cad_form
                return self._json(200, cad_form.context((parse_qs(u.query).get("session") or [""])[0]))
            if u.path == "/api/cad/mesh":
                try:
                    r = cadjob.run(_spec(parse_qs(u.query), mesh=(parse_qs(u.query).get("quality") or ["standard"])[0]))
                    return self._json(200, {**r["mesh"], "computed_on": r["computed_on"]})
                except (ValueError, KeyError) as e:                   # CadError는 ValueError 하위
                    return self._json(400, {"error": str(e)})
            if u.path == "/api/cad/step":
                q = parse_qs(u.query)
                aid = (q.get("id") or [""])[0]
                try:
                    if aid:                                           # 보관된 산출물을 그대로 다시 내준다(재생성하지 않는다)
                        a = step_store.get(aid)
                    else:                                             # 산출물 ID 없이 형상만 주면 새로 내보내 새 산출물로 보관한다(받는 파일의 해시가 응답 머리에 있다)
                        a = step_store.get(step_store.put(cadjob.run(_spec(q, step=True))["step"])["artifact_id"])
                    return self._send(200, a["raw"], "application/step", {"X-Step-Artifact-Id": a["artifact_id"], "X-Step-Sha256": a["sha256"],
                                                                         "Content-Disposition": 'attachment; filename="part.step"'})
                except step_store.StepArtifactError as e:
                    return self._json(404, {"error": str(e)})
                except (ValueError, KeyError) as e:
                    return self._json(400, {"error": str(e)})
            if u.path == "/api/cad/health":
                from cont.view.phys3d import cad
                try:
                    eng = {"selected": cad.engine(), "status": cad.engine_status(), "info": cad.engine_info()}
                except cad.CadError as e:
                    eng = {"error": str(e)}
                return self._json(200, {**cadjob.worker_health(), "engine": eng, "where": "원격" if cadjob.remote_url() else "이 PC"})
            if u.path.startswith("/api/cadjob/"):
                j = jobs.get(u.path.split("/")[3])
                return self._json(200, j.view()) if j else self._json(404, {"error": "작업을 찾을 수 없습니다"})
            if u.path == "/api/heat/verify":
                try:
                    with lock:
                        return self._json(200, data.heat_verification(_params(parse_qs(u.query))))
                except (data.ViewerDataError, ValueError) as e:
                    return self._json(400, {"error": str(e)})
            return self._send(404, b"not found", "text/plain")

        def do_POST(self) -> None:  # noqa: N802
            u = urlsplit(self.path)
            runlog.set_exec(self.headers.get("X-Exec-Id"), self.headers.get("X-Request-Id"))
            if u.path == "/api/cadjob":
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(n) or b"{}")
                    return self._json(200, jobs.submit(body["spec"], body.get("seq")).view(False))
                except (ValueError, KeyError) as e:
                    return self._json(400, {"error": f"작업 요청을 읽지 못했습니다: {e}"})
            if u.path.startswith("/api/cadjob/") and u.path.endswith("/cancel"):
                j = jobs.cancel(u.path.split("/")[3])
                return self._json(200, j.view(False)) if j else self._json(404, {"error": "작업을 찾을 수 없습니다"})
            if u.path == "/api/cad/request/check":             # CAD 해석 요청 확인(계산하지 않는다): 서버가 보관한 STEP 산출물에서 읽은 솔리드·면 목록으로만 선택을 검증한다
                try:
                    from cont.service import cad_request
                    from cont.view.phys3d import step_store
                    n = int(self.headers.get("Content-Length") or 0)
                    if n > 200_000:
                        return self._json(413, {"error": "요청이 너무 큽니다"})
                    b = json.loads(self.rfile.read(n) or b"{}")
                    if not isinstance(b, dict) or not isinstance(b.get("card"), dict):
                        return self._json(400, {"error": "card(객체)가 필요합니다", "errors": [{"field": "card", "code": "bad_type", "message": "card는 객체여야 합니다"}]})
                    inv, aid = None, b.get("step_artifact_id")
                    if aid is not None:
                        try:
                            a = step_store.get(aid if isinstance(aid, str) else "")
                        except step_store.StepArtifactError as e:
                            return self._json(404 if "없습니다" in str(e) else 409 if "해시" in str(e) or "다릅니다" in str(e) else 400, {"error": str(e)})
                        inv = cad_request.inventory_from_step(a["raw"], a["sha256"], a.get("cad_version"))
                    out = cad_request.build_request(b["card"], inv)                                # 구속 검증·승인 엔진은 아직 연결되지 않아 constraints_verified·engine은 비어 있다
                    return self._json(200, out)
                except ValueError as e:
                    return self._json(400, {"error": f"요청을 읽지 못했습니다: {e}"})
            if u.path == "/api/reviews":                       # 검토 담기·복제·이름 바꾸기·목록에서 빼기(계산하지 않는다)
                try:
                    from cont.view.phys3d import reviews
                    n = int(self.headers.get("Content-Length") or 0)
                    if n > 20_000:
                        return self._json(413, {"error": "요청이 너무 큽니다"})
                    code, out = reviews.handle_post(json.loads(self.rfile.read(n) or b"{}"))
                    return self._json(code, out)
                except ValueError as e:
                    return self._json(400, {"error": f"요청을 읽지 못했습니다: {e}"})
            if u.path == "/api/link/open":                        # Studio 보 → Physics 열기(변환·확정 → 새 세션). 계산하지 않는다
                try:
                    from cont.view.phys3d import link_open
                    n = int(self.headers.get("Content-Length") or 0)
                    if n > 200_000:
                        return self._json(413, {"error": "요청이 너무 큽니다"})
                    code, out = link_open.handle(json.loads(self.rfile.read(n) or b"{}"))
                    return self._json(code, out)
                except ValueError as e:
                    return self._json(400, {"error": f"요청을 읽지 못했습니다: {e}"})
            if u.path == "/api/session":
                try:
                    from cont.view.phys3d import session
                    n = int(self.headers.get("Content-Length") or 0)
                    if n > session.MAX_REQUEST_BYTES:
                        return self._json(413, {"error": "저장 내용이 너무 큽니다"})
                    b = json.loads(self.rfile.read(n) or b"{}")
                    with chat.session_lock(str(b.get("id") or "")):
                        out = session.save(b.get("state"), b.get("id"), b.get("base_revision"))
                        out["geom_version"] = chat.note_saved(out["id"], b["state"])  # 저장된 상태에서 만든 기준
                    return self._json(200, out)
                except session.SessionConflict as e:
                    return self._json(409, {"error": str(e), "current_revision": e.current})
                except (session.SessionError, ValueError) as e:
                    return self._json(400, {"error": str(e)})
            if u.path == "/api/fem/recompute":
                try:
                    from cont.view.phys3d import fem_store
                    n = int(self.headers.get("Content-Length") or 0)
                    if n > 200000:
                        return self._json(413, {"error": "요청이 너무 깁니다"})
                    b = json.loads(self.rfile.read(n) or b"{}")
                    ptr = next((p for p in (b.get("results") or []) if p.get("run_id") == b.get("run_id")), None)
                    if ptr is None:
                        return self._json(404, {"error": "다시 계산할 저장 결과를 찾을 수 없습니다"})
                    st = b.get("state") or {}
                    with lock:
                        new = fem_store.recompute(ptr, st.get("kind", ""), st.get("params") or {}, st.get("holes") or [], st.get("features") or [])
                    results = [new] + [p for p in b["results"]][: fem_store.MAX_POINTERS - 1]
                    ver = fem_store.current_version(st.get("kind", ""), st.get("params") or {}, st.get("holes") or [], st.get("features") or [])
                    return self._json(200, {"pointer": new, "results": results, "classified": fem_store.classify(results, ver, b.get("saved"), include_cards=True, aliases=(fem_store.legacy_version(st.get("kind", ""), st.get("params") or {}, st.get("holes") or [], st.get("features") or []),))})
                except (ValueError, KeyError) as e:
                    return self._json(400, {"error": str(e)})
                except Exception as e:  # 계산기 오류는 기존 결과를 건드리지 않고 알린다
                    return self._json(500, {"error": f"다시 계산하지 못했습니다: {type(e).__name__}: {str(e)[:200]}"})
            if u.path == "/api/target":                        # 범용 작업 공간 쓰기: 만들기·CAD 가져오기·메모·재료 연결·대화·계산 요청(계산 엔진이 없으면 '계산 미지원')
                from cont.view.phys3d import gen_target as gt, gen_review as gr, gen_shared as gsh
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    if n > 12_000_000:
                        return self._json(413, {"error": "요청이 너무 큽니다"})
                    b = json.loads(self.rfile.read(n) or b"{}")
                    act, tid, base = b.get("action"), str(b.get("id") or ""), b.get("base_revision")
                    with gt.project_scope(b.get("project")):
                        return self._target_act(gt, gr, b, act, tid, base, provider, lock)
                except gt.ProjectMismatch as e:
                    return self._json(403, {"error": str(e), "project_mismatch": True})
                except gt.TargetConflict as e:
                    return self._json(409, {"error": str(e), "current_revision": e.current, "conflict": True})
                except gsh.SharedConflict as e:
                    return self._json(409, {"error": str(e), "shared_conflict": True, "current_shared_rev": e.current})
                except gsh.PlanChanged as e:
                    return self._json(409, {"error": str(e), "plan_changed": True})
                except gr.DraftConflict as e:
                    return self._json(409, {"error": str(e), "draft_conflict": True, "current_draft": e.current})
                except gt.UnitUnconfirmed as e:
                    return self._json(409, {"error": str(e), "unit_unconfirmed": True})
                except gt.TargetError as e:
                    return self._json(400, {"error": str(e)})
                except ValueError as e:
                    return self._json(400, {"error": f"요청을 읽지 못했습니다: {e}"})
            if u.path != "/api/chat":
                return self._send(404, b"not found", "text/plain")
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n > 120000:
                    return self._json(413, {"error": "요청이 너무 깁니다"})
                body = json.loads(self.rfile.read(n) or b"{}")
                text = str(body.get("text", "")).strip()
                if not text:
                    return self._json(400, {"error": "말씀하실 내용을 입력해 주세요"})
                req, st0 = body.get("req"), body.get("state") or {}
                rid = (str((req or {}).get("request_id") or "")[:64] or None) if isinstance(req, dict) else None   # 요청 ID는 그대로 돌려줄 뿐 판정에 쓰지 않는다(화면이 요청과 응답을 짝지을 때 쓴다)
                with chat.session_lock(str((req or {}).get("session") or "")), lock:
                    bad = chat.check_seq(req)
                    if bad:
                        return self._json(409, {"ok": False, **bad, "changes": [], "request_id": rid})
                    if isinstance(st0, dict) and "link_pending" in st0:                  # Studio 연결로 만든 세션: 확인이 끝나기 전에는 계산·결과 기록을 하지 않는다(기본값으로 채우지 않는다)
                        from cont.view.phys3d import beam_link
                        allowed, why = beam_link.compute_allowed(st0)
                        if not allowed:
                            return self._json(200, {"ok": False, "gate": "confirm_required", "pending": why, "changes": [], "payload": None, "request_id": rid,
                                                    "reply": "Studio에서 가져온 조건 중 확인이 끝나지 않은 항목이 있어 계산하지 않았습니다: " + ", ".join(why) + ". Physics에서 값을 확인·확정한 뒤 다시 요청해 주세요."})
                    res = chat.handle(text[:500], st0, provider)
                    bad = chat.check_base(req, st0, res)                            # 변경 요청만: 기준·대상·선택 검사(질문·조회는 건너뜀)
                    if bad:
                        runs = _note_runs(provider, text, st0, res, req, bad)                  # 거절된 요청도 실행정보로 남긴다(성공 결과와 구분)
                        return self._json(409, {"ok": False, **bad, "changes": [], "runs": runs, "request_id": rid})   # 거절: 형상·조건·결과는 그대로(계산 결과도 기록하지 않는다)
                    chat.commit_request(req, st0, res)
                    if isinstance(res, dict) and isinstance(res.get("payload"), dict) and res.get("kind") in ("beam", "heat"):
                        from cont.view.phys3d import session
                        res["payload"]["result_ref"] = session.record_result(res["kind"], dict(res.get("params") or {}), {k: v for k, v in res["payload"].items() if k != "result_ref"})   # 대화가 계산한 결과도 서버가 기록한 참조로
                    if isinstance(res, dict):
                        res["request_id"] = rid
                        res["runs"] = _note_runs(provider, text, st0, res, req, None)         # 실행정보(해석 → CAD 수정 → 계산 → 내보내기): 서버가 만들고 세션 저장 때 서버 레코드로 채운다
                        res["run_summary"] = run_info.summary_line(res["runs"])
                    return self._json(200, res)
            except (ValueError, KeyError) as e:
                return self._json(400, {"error": f"요청을 읽지 못했습니다: {e}"})

        def log_message(self, *_: object) -> None:
            pass

        def log_request(self, code: Any = "-", size: Any = "-") -> None:
            """요청 한 건의 접근 기록(시각·방법·경로·상태·요청/실행 ID)을 데이터 폴더의 runs/access.jsonl에 남긴다. 본문·질의 문장은 쓰지 않고 경로는 200자까지만 쓴다.
            화면의 요청(trace 네트워크 기록)과 서버 쪽 처리를 같은 ID로 맞춰 보기 위한 진단 기록이다. 쓰지 못해도 요청 처리에는 영향이 없다.
            환경 변수 CONT_ACCESS_LOG=1일 때만 쓴다(기본은 끔): 읽기 요청이 데이터 폴더를 바꾸지 않는다는 계약을 지키기 위해서다."""
            if os.environ.get("CONT_ACCESS_LOG") != "1":
                return
            try:
                ex, rq = getattr(runlog._TL, "exec", (None, None))
                d = session.data_dir().parent / "runs"
                d.mkdir(parents=True, exist_ok=True)
                row = {"at": time.time(), "method": self.command, "path": self.path.split("?")[0][:200], "status": int(code) if str(code).isdigit() else str(code), "exec_id": ex, "request_id": rq}
                with open(d / "access.jsonl", "a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
            except OSError:
                pass

    class Srv(ThreadingHTTPServer):
        def service_actions(self) -> None:                                # serve_forever가 주기적으로(0.1초 간격) 주 스레드에서 부른다
            if _ARMED:
                arm_signals()                                              # Gmsh 초기화는 SIGTERM·SIGPIPE 처리를 기본 동작으로 되돌린다(확인함). 계산 뒤에도 정상 종료와 SIGPIPE 무시를 다시 건다.
    return Srv(("127.0.0.1", port), H)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8801)
    ap.add_argument("--build", default="")
    ap.add_argument("--llm", default="", help="cont_models.llm 공급자 이름(비우면 규칙 해석 · 테스트 모드)")
    ap.add_argument("--cad-engine", default="", help="CAD 실행 구현(ocp|gmsh). 비우면 환경 변수 CONT_PHYS3D_CAD_ENGINE, 그것도 없으면 ocp")
    ap.add_argument("--cad-url", default="", help="승인된 CAD 계산 환경(cadworker) 주소. 비우면 이 PC의 OCP를 쓴다")
    a = ap.parse_args(argv)
    if a.cad_engine:
        os.environ["CONT_PHYS3D_CAD_ENGINE"] = a.cad_engine
    cadjob.configure(a.cad_url or cadjob.remote_url(), os.environ.get("CONT_CAD_TOKEN", ""))
    prov = None
    if a.llm:
        from cont_models.llm import get_provider
        prov = get_provider(a.llm)
    srv = make_server(a.port, a.build, prov)
    global _ARMED
    _ARMED = True
    arm_signals()
    print(f"http://127.0.0.1:{srv.server_address[1]}  (끝내기: Ctrl+C)", flush=True)   # 파이프로 읽는 쪽(시험·실행기)이 주소를 받으려면 비우기가 필요하다
    try:
        srv.serve_forever(poll_interval=0.1)
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
