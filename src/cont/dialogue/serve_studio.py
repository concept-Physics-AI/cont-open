"""새 Studio 화면: 대상·프로젝트 없이 시작하는 실제 LLM 대화 (표준 라이브러리만 사용, 127.0.0.1에서만 받는다).

실행:  python -m cont.dialogue.serve_studio --root <대화 폴더> --llm [공급자] [--build 이름]
처음 화면에는 장면·볼트·본딩 결과를 열지 않는다. 연결된 기능과 연결 전 기능은 화면에 그대로 적는다(`studio_chat.CAPABILITIES`).
개발 검토본과 공개본은 같은 화면 코드를 쓰고, 아래 "연결 환경" 줄(배포 이름·LLM)만 다르다.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from cont.view.ui_tokens import TOKENS_CSS, TOKENS_VERSION
from urllib.parse import quote, parse_qs, urlsplit

from cont.dialogue.s8_panel import S8_CSS, S8_HTML, S8_JS, S8_SIDE
from cont.dialogue.studio_chat import MAX_TEXT, StaleVersion, StudioChatError, StudioSession
from cont.dialogue.studio_jobs import JobError, PersistFailed, QueueFull, RequestConflict, StudioJobs
from cont.dialogue.studio_workspace import Workspace, WorkspaceError
from cont.view.result_viewer import CSS as VIEWER_CSS, HTML as VIEWER_HTML, JS as VIEWER_JS
from cont.view.switcher import with_switcher
from cont.view.examples import EXAMPLES_CSS, EXAMPLES_JS
from cont.view.iso_svg import iso_svg
from cont.view.scene4d import scene4d_page
from cont.view.viewer3d import viewer_data
from cont.assets import AssetError, AssetRegistry
from cont.assets.files import asset_card, asset_file
from cont.fab.explore import explore_page
from cont.fab import s8_pin as _s8_pin_reg  # noqa: F401  (고정 기록 읽기 모듈 등록)
from cont.view.phys3d import pinned_ref as _pinned_ref_reg  # noqa: F401
from cont.view.workspaces import physics_page

MAX_BODY = 32000        # 질문 2,000자(UTF-8 최대 8KB, JSON 이스케이프 시 더 큼)·참조 20개가 들어가도록. 본문 한도 때문에 질문이 조용히 거절되지 않게 한다


class StudioApp:
    """화면 상태·작업 관리. 모델 실행은 작업 관리자의 실행기 하나가 하고, 요청 처리 스레드는 모델 실행을 기다리지 않는다(wait 요청 제외)."""

    def __init__(self, session: "StudioSession | Workspace", build: str = "", jobs: StudioJobs | None = None, assets: "AssetRegistry | None" = None):
        self.assets = assets
        self.ws = session if isinstance(session, Workspace) else Workspace.from_session(session)
        from cont.dialogue import results_index as _ri
        self.ws.asset_resolver = lambda aid: _ri.asset_identity(assets, aid)           # 실행 직전 자산 동일성 재검사에 쓴다
        self.session = self.ws.get()                       # 기본 프로젝트(프로젝트를 지정하지 않은 요청이 쓴다)
        self.build = build or os.environ.get("CONT_BUILD_ID", "") or "개발 검토본(배포 이름 미지정)"
        self.jobs = jobs or StudioJobs(self.ws.root, self._execute)
        self.identity: dict[str, Any] = {}                 # make_server가 시작할 때 한 번 채운다
        from cont.dialogue import studio_link
        self.physics_base = studio_link.clean_base(os.environ.get("CONT_PHYS3D_URL"))    # Physics 작업 화면 서버 주소(없으면 열기 링크를 만들지 않는다)
        from cont.dialogue import s8_link
        self.s8_client = s8_link.client_from_env()         # 엔진(S8) 개발용 연결. 주소가 없으면 '연결 안 됨'으로만 표시한다
        self._s8_runners: dict[str, Any] = {}
        self._ai_cache: tuple[float, dict[str, Any]] | None = None

    def ai_status(self, fresh: bool = False) -> dict[str, Any]:
        """대화 AI 상태. state: ready(서비스 응답+선택 모델 목록에 있음)·model_missing(서비스는 응답하나 선택 모델이 없음)·unreachable(연결 안 됨)·test_mode·none·unchecked.
        ready는 '생성 성공'이 아니라 연결·모델 존재 확인이다. last_ok는 호출 기록의 마지막 실제 성공(없으면 null). 5초 캐시, 확인 때 생성 요청은 보내지 않는다."""
        import time as _t
        now = _t.monotonic()
        if not fresh and self._ai_cache and now - self._ai_cache[0] < 5.0:
            return self._ai_cache[1]
        prov = getattr(self.session, "provider", None)
        snap = self.jobs.snapshot()
        out: dict[str, Any] = {"provider": getattr(prov, "name", None), "model": getattr(prov, "model", None), "jobs_active": int(snap.get("active") or 0), "queue_max": snap.get("queue_max")}
        if prov is None:
            out["state"] = "none"
        elif getattr(prov, "model", "") == "echo":
            out["state"] = "test_mode"
        elif hasattr(prov, "probe"):
            pr = prov.probe()
            out.update(service=pr["service"], model_present=pr["model_present"], loaded=pr["loaded"])
            out["state"] = "unreachable" if not pr["service"] else "model_missing" if pr["model_present"] is False else "ready"
            if pr.get("reason"):
                out["reason"] = pr["reason"]
        elif hasattr(prov, "ping"):
            ok, why = prov.ping()
            out["state"] = "ready" if ok else "unreachable"
            if not ok:
                out["reason"] = why
        else:
            out["state"] = "unchecked"
        gen = getattr(self.session, "generator", None)
        if gen is None:
            out["image"] = {"state": "none"}                          # 이미지 생성기를 연결하지 않은 배포
        elif hasattr(gen, "probe"):
            out["image"] = gen.probe()                                # 서비스 상태만 읽는다(생성 요청 없음)
        else:
            out["image"] = {"state": "ready" if getattr(gen, "real", False) else "test_mode"}
        try:
            from cont_models.llm.logged import read_calls
            root = self.ws.root
            calls = read_calls(Path(root) / "llm_calls.jsonl", 20) if root else []
            ok_calls = [c for c in calls if c.get("ok") and not c.get("test_mode")]
            out["last_ok"] = ({"at": ok_calls[-1].get("at"), "ms": ok_calls[-1].get("ms"), "request_id": ok_calls[-1].get("request_id")} if ok_calls else None)
            out["last_failed"] = bool(calls and not calls[-1].get("ok"))
        except Exception:
            out["last_ok"] = None
        self._ai_cache = (now, out)
        return out

    def s8(self, sess: Any):
        """프로젝트별 S8 실행 관리자(저장 폴더가 있는 프로젝트만)."""
        from cont.dialogue import s8_link
        r = self._s8_runners.get(sess.project_id)
        if r is None:
            r = self._s8_runners[sess.project_id] = s8_link.S8Runner(s8_link.S8Client(self.s8_client.base, token_env=self.s8_client.token_env, timeout=self.s8_client.timeout), s8_link.S8Store(sess.root, sess.project_id))
        return r

    def _execute(self, job: dict[str, Any], ctx: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        t = self.ws.get(job.get("project")).run_turn(job["text"], ctx)
        d = t.to_dict()
        res: dict[str, Any] = {"kind": t.kind}
        if t.data.get("save_failed"):                      # 결과 파일은 저장됐지만 대화 기록을 쓰지 못했다: 완료로만 보이지 않게 표시한다
            res["recoverable"] = True
            ctx.note("결과 파일은 저장됐지만 대화 기록 저장에 실패했습니다(" + str(t.data["save_failed"]) + "). 서버를 다시 켜면 결과 모음에서 '복구됨'으로 찾을 수 있습니다.")
        if t.kind == "image":
            res["image_id"] = t.data["image"]["id"]
        elif t.kind == "scene":
            res["scene_id"] = t.data["scene"]["id"]
        elif t.kind == "structure":
            res["structure_id"] = t.data["structure"]["id"]
        return res, d

    def snapshot(self, session: StudioSession | None = None) -> dict[str, Any]:
        return {**(session or self.session).state_json(), "jobs": self.jobs.snapshot(), "build": self.build,
                "projects": [{"id": p["id"], "name": p["name"]} for p in self.ws.projects], "physics_url": self.physics_base}


def _material_identity(sess: Any, mid: str) -> dict[str, Any]:
    from cont.dialogue.materials import MaterialStore
    return MaterialStore(sess.root).identity(mid)


def _draft_exists(app: Any, sess: Any):
    """초안 참조 검사: 이 사용자의 이 프로젝트에서 읽을 수 있는 자료인가(ok · missing · changed · ambiguous). 결과는 kind·id·개정으로 정확히 대조한다."""
    from cont.dialogue import results_index as ri
    reg = app.assets

    def exists(r: dict[str, Any]) -> str:
        if r["kind"] == "asset":
            return "ok" if reg is not None and r["id"] in reg.assets else "missing"
        if r["kind"] == "material":                       # 이 프로젝트 폴더의 자료만(다른 프로젝트·사용자의 ID는 missing)
            from cont.dialogue.materials import MaterialStore
            return MaterialStore(sess.root).identity(r["id"])["status"]
        return ri.resolve_ref(sess, r) if sess.root is not None else "missing"
    return exists


CONNECTED_TOOLS = frozenset({"structure.pipe", "structure.cup", "structure.beam", "calc.beam_deflection"})      # 이 서버에서 실제로 연결된 도구(Studio 구조 단면·보 처짐 계산)
NAV = {"studio": "/", "physics": "/physics", "fab": "/fab"}     # 세 작업 공간은 한 서버 안의 주소로 오간다(단독 실행 기본값. 게이트웨이 뒤에서는 make_server(nav=...)로 /studio와 시작 화면 주소를 준다)     # 세 작업 공간은 한 서버 안의 주소로 오간다


PHYSICS_CSS = ".sr{max-width:1100px;margin:16px auto;padding:0 16px}.sr .card{padding:16px}.srl{display:flex;flex-wrap:wrap;gap:12px;margin-top:10px}.srl button{width:200px;text-align:left;border:1px solid var(--line,#E2E7E7);border-radius:10px;background:#fff;padding:8px;cursor:pointer;font:inherit;color:inherit}.srl img{width:100%;display:block;border-radius:6px}.srl span{display:block;font-size:13px;margin-top:6px}"
PHYSICS_PANEL = """<div class="sr"><section class="card" aria-label="Studio에서 만든 결과 열기"><h2>Studio에서 만든 결과 <select id="srp" aria-label="프로젝트"></select></h2>
<p class="sub">Studio와 같은 결과 ID·version을 같은 확대 보기로 엽니다. 설명용 장면은 계산·측정 결과가 아니며, 이 화면의 계산·조건 입력은 아직 연결되지 않았습니다.</p>
<div class="srl" id="srl"><span id="srn">불러오는 중…</span></div></section></div>"""
PHYSICS_JS = r"""
(function(){const R=ConT.result,esc=ConT.esc;let list=[];
 const it=r=>R.item(r);
 const PJ=new URLSearchParams(location.search).get("project");
 async function load(){let j;try{const ps=await (await fetch("/api/projects")).json(),sel=$("srp");if(!sel.options.length){for(const p of ps.projects){const o=document.createElement("option");o.value=p.id;o.textContent=p.name+" ("+p.id+")";sel.appendChild(o)}sel.value=PJ||ps.default;sel.onchange=()=>{location.search="?project="+encodeURIComponent(sel.value)}}
  j=await (await fetch("/api/results?limit=100&project="+encodeURIComponent($("srp").value||PJ||ps.default))).json()}catch(e){$("srn").textContent="결과 목록을 불러오지 못했습니다.";return}
  list=j.results;const box=document.getElementById("srl");box.textContent="";
  if(!list.length){box.innerHTML='<span>아직 Studio에서 만든 결과가 없습니다.</span>';return}
  list.forEach((r,i)=>{const b=document.createElement("button");b.type="button";const sc=r.kind==="scene";
   b.setAttribute("aria-label",(sc?"장면 ":"이미지 ")+R.num(r.id)+" 크게 보기");
   b.innerHTML='<img alt="" loading="lazy" src="'+esc(R.thumb(r))+'"><span>'+(sc?"장면 "+esc(R.num(r.id))+" · "+esc(r.name):"이미지 "+esc(R.num(r.id)))+'</span><span>'+esc(r.id)+'</span>';
   b.onclick=()=>ConT.viewer.open(list.map(it),i,b);box.appendChild(b)});
  const want=new URLSearchParams(location.search).get("result");
  if(want){const i=list.findIndex(r=>r.id===want);if(i>=0)ConT.viewer.open(list.map(it),i,document.activeElement)}}
 function $(id){return document.getElementById(id)}
 document.addEventListener("DOMContentLoaded",load);
})();
"""


def _with_results(page: str) -> str:
    """Physics 화면에 Studio 결과 열기 패널과 같은 확대 보기를 단다(같은 결과 ID·version)."""
    page = page.replace("</style>", VIEWER_CSS + PHYSICS_CSS + "</style>", 1)
    return page.replace("</body>", PHYSICS_PANEL + VIEWER_HTML + "<script>" + VIEWER_JS + PHYSICS_JS + "</script></body>", 1)


def make_handler(app: StudioApp, port: int, nav: dict[str, str] | None = None):
    NV = dict(nav) if nav else dict(NAV)
    pages = {"/": with_switcher(PAGE, "studio", NV, "server").encode("utf-8"),
             "/physics": _with_results(with_switcher(physics_page(), "physics", NV, "server")).encode("utf-8"),
             "/fab": with_switcher(explore_page(), "fab", NV, "server").encode("utf-8")}

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj: Any) -> None:
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _s8_get(self, path: str, sess: Any) -> None:
            """엔진 연결 읽기 경로. 저장된 결과를 여는 경로는 S8을 부르지 않는다(호출 기록 calls.jsonl에 남지 않는다)."""
            from cont.dialogue import s8_link as sl
            run = app.s8(sess)
            if path == "/api/s8/config":
                return self._json(200, {"configured": app.s8_client.configured, "release": sl.RELEASE, "scope": sl.SCOPE_LABEL, "materials": list(sl.MATERIALS), "storage": sess.root is not None,
                                        "label": "개발용 연결 · 사용 배포본 " + sl.RELEASE})
            if sess.root is None:
                return self._json(400, {"error": "저장 폴더가 없는 임시 세션에서는 엔진 결과를 쓸 수 없습니다"})
            if path == "/api/s8/runs":
                items = run.store.list()
                for it in items:
                    if it.get("state") == "ok":
                        it["status"] = sl.effective_status(it, run.is_live(it["record_id"]))
                return self._json(200, {"runs": items, "project": sess.project_id})
            if path == "/api/s8/calls":
                c = run.store.calls()
                return self._json(200, {"count": len(c), "calls": c})
            m = re.fullmatch(r"/api/s8/run/(s8r-\d{3,})", path)
            if m:
                st, b, why = run.store.read(m.group(1))
                if b is None:
                    return self._json(404 if st == "missing" else 409, {"state": st, "error": why})
                b = dict(b)
                b["status"] = sl.effective_status(b, run.is_live(b["record_id"]))
                b["source"] = "live_run" if run.is_live(b["record_id"]) else "saved_result"      # 저장된 결과 열람(S8 호출 없음)
                return self._json(200, b)
            return self._json(404, {"error": "알 수 없는 경로입니다"})

        def _s8_post(self, path: str) -> None:
            from cont.dialogue import s8_link as sl
            d = self._body()
            if d is None:
                return self._json(400, {"error": "요청 형식이 맞지 않습니다"})
            pid = d.get("project")
            if pid is not None and not isinstance(pid, str) or not app.ws.has(pid):
                return self._json(404, {"error": "그 프로젝트가 없습니다"})
            sess = app.ws.get(pid)
            if sess.root is None:
                return self._json(400, {"error": "저장 폴더가 없는 임시 세션에서는 엔진 결과를 쓸 수 없습니다"})
            if not app.s8_client.configured:
                return self._json(503, {"error": "엔진(S8) 주소가 설정되지 않았습니다. 서버를 켤 때 CONT_S8_URL을 지정하세요", "code": "not_configured"})
            run = app.s8(sess)
            try:
                if path == "/api/s8/check":
                    return self._json(200, run.check(d.get("input")))
                if path == "/api/s8/run":
                    b = run.start(d.get("input"), rerun_of=d.get("rerun_of") if isinstance(d.get("rerun_of"), str) else None)
                    return self._json(202, {"record_id": b["record_id"], "revision": b["revision"], "caller_ref": b["caller_ref"], "status": b["status"], "mode": "new_run" if not b.get("rerun_of") else "recalculation"})
                m = re.fullmatch(r"/api/s8/run/(s8r-\d{3,})/cancel", path)
                if m:
                    run.cancel(m.group(1))
                    return self._json(200, {"record_id": m.group(1), "requested": "cancel"})
            except sl.S8Error as e:
                return self._json(e.http if 400 <= e.http < 600 else 502, {"error": e.message or e.code, "code": e.code, "detail": e.detail})
            return self._json(404, {"error": "알 수 없는 경로입니다"})

        def _assets(self, path: str) -> None:
            reg = app.assets
            if path == "/api/assets":
                if reg is None:
                    return self._json(200, {"assets": [], "connected": sorted(CONNECTED_TOOLS), "summary": {"total": 0}})
                out = []
                for a in sorted(reg.assets.values(), key=lambda x: x.asset_id):
                    d = asset_card(a, CONNECTED_TOOLS)
                    try:
                        asset_file(reg, a.asset_id, "card" if a.card_path else "original")
                        d["file"] = "ok"
                    except AssetError as e:
                        d["file"] = "missing" if str(e).startswith("missing") else "changed"
                    out.append(d)
                return self._json(200, {"assets": out, "connected": sorted(CONNECTED_TOOLS), "summary": reg.summary()})
            parts = path.split("/")                                   # /api/asset/<id>/<변형>
            if reg is None or len(parts) != 5:
                return self._send(404, b"not found", "text/plain")
            try:
                f, ctype = asset_file(reg, parts[3], parts[4])
                body = f.read_bytes()
            except (AssetError, OSError) as e:
                return self._send(404 if not str(e).startswith("changed") else 409, str(e).encode("utf-8"), "text/plain; charset=utf-8")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "private, max-age=3600")       # 같은 이미지를 다시 받지 않게 한다(파일이 바뀌면 해시 대조가 먼저 막는다)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            path = "/" if path == "/index.html" else path
            if path == "/favicon.ico":                      # 아이콘은 없다. 브라우저 콘솔에 404 오류가 남지 않게 빈 응답
                self.send_response(204)
                self.send_header("Content-Length", "0")
                return self.end_headers()
            if path in pages:
                return self._send(200, pages[path], "text/html; charset=utf-8")
            if path == "/fab/board":
                from cont.fab import board_view as fv
                return self._send(200, fv.page().encode("utf-8"), "text/html; charset=utf-8")
            mfp = re.fullmatch(r"/fab/pin/(pin-[0-9a-f]{24})", path)
            if mfp:                                                              # 고정된 S8 결과 화면(읽기 전용, 본문 사본에서만 그림)
                from cont.fab import s8_pin as sp
                q0 = parse_qs(urlsplit(self.path).query); p0 = q0.get("project", [None])[0]
                if not app.ws.has(p0):
                    return self._send(404, "그 프로젝트가 없습니다".encode("utf-8"), "text/plain; charset=utf-8")
                s0 = app.ws.get(p0)
                back = "/fab/board?project=" + quote(s0.project_id)
                if not sp.is_s8_pin(s0.root, mfp.group(1)):                      # Physics 고정 결과: 읽기 전용 화면(고정 본문 사본만, 계산 없음)
                    from cont.view.phys3d import pinned_ref as pr
                    pg = pr.read_pin_in(s0.root, s0.project_id, mfp.group(1))
                    sr = ((pg.get("studio") or {}).get("studio_result") or {}) if pg.get("loadable") else {}
                    su = f"/?result={quote(str(sr['id']))}&project={quote(s0.project_id)}" if sr.get("id") else ""
                    ps = ((pg.get("source") or {}).get("session_id") or "") if pg.get("loadable") else ""
                    pu = f"{app.physics_base}/?session={quote(str(ps))}&project={quote(s0.project_id)}" if ps and app.physics_base and re.fullmatch(r"[0-9a-f]{8,64}", str(ps)) else ""
                    return self._send(200 if pg.get("loadable") else 404, pr.render_html(pg, back, su, pu).encode("utf-8"), "text/html; charset=utf-8")
                got = sp.read_s8_pin(s0.root, s0.project_id, mfp.group(1))
                return self._send(200 if got.get("loadable") else 404, sp.render_html(got, back).encode("utf-8"), "text/html; charset=utf-8")
            if path == "/api/identity":                     # 실행본: 시작 때 고정한 기록. 소스 폴더의 현재 HEAD가 아니다
                return self._json(200, app.identity)
            q = parse_qs(urlsplit(self.path).query)
            pid = q.get("project", [None])[0]
            if path.startswith("/api/") and not app.ws.has(pid):
                return self._json(404, {"error": "그 프로젝트가 없습니다"})
            sess = app.ws.get(pid) if path.startswith("/api/") else app.session
            if path == "/api/assets" or path.startswith("/api/asset/"):
                return self._assets(path)
            if path == "/api/activity":                       # 진행 중인 작업 수(대화 작업·S8 계산). 앞단이 유휴 종료 전에 확인한다
                s8 = sum(1 for r in list(app._s8_runners.values()) for t in list(r._live.values()) if t.is_alive())
                return self._json(200, {"jobs_active": int(app.jobs.snapshot().get("active") or 0), "s8_active": s8})
            if path == "/api/ai/status":                      # 대화 AI 준비 상태(읽기 전용). 화면이 입력 전에 보여 준다
                return self._json(200, app.ai_status())
            if path == "/api/llm/calls":                      # 공급자 호출 기록(공급자·모델·요청 ID·성공/실패). 본문·비밀값 없음
                from cont_models.llm.logged import read_calls
                root = os.environ.get("CONT_STUDIO_ROOT")
                return self._json(200, {"calls": read_calls(Path(root) / "llm_calls.jsonl") if root else []})
            if path == "/api/projects":
                return self._json(200, {"projects": app.ws.listing(), "default": app.ws.default_id})
            mpin = re.fullmatch(r"/api/fab/pin/(pin-[0-9a-f]{24})", path)
            if mpin:                                                             # 고정 참조 읽기(읽기 전용: 계산·모형·저장 없음). 읽지 못하면 값을 돌려주지 않는다
                from cont.fab import s8_pin as sp
                if sp.is_s8_pin(sess.root, mpin.group(1)):                      # S8 열전도 결과 고정
                    got = sp.read_s8_pin(sess.root, sess.project_id, mpin.group(1))
                    return self._json(200 if got.get("loadable") else 404, got)
                from cont.view.phys3d import pinned_ref as pr
                got = pr.read_pin_in(sess.root, sess.project_id, mpin.group(1))   # 호출한 세션의 프로젝트 폴더에서만 읽는다(환경 변수의 저장 루트에 기대지 않음)
                return self._json(200 if got.get("loadable") else 404, got)
            if path.startswith("/api/s8/"):
                return self._s8_get(path, sess)
            if path == "/api/fab/board":
                from cont.fab import board as fb, board_view as fv
                if sess.root is None:
                    return self._json(400, {"error": "저장 폴더가 없는 임시 세션에서는 FAB 내 작업을 쓸 수 없습니다"})
                try:
                    return self._json(200, fv.view(fb.Board(sess.root, sess.project_id), sess))
                except fb.BoardError as e:
                    return self._json(500, {"error": str(e)})
            if path == "/api/state":
                return self._json(200, app.snapshot(sess))
            if path in ("/api/turns", "/api/points"):
                try:
                    a, b = int(q.get("before" if path == "/api/turns" else "offset", ["0"])[0]), int(q.get("limit", ["24"])[0])
                except ValueError:
                    return self._json(400, {"error": "before·offset·limit은 정수여야 합니다"})
                return self._json(200, sess.turns_page(a, b) if path == "/api/turns" else sess.flux.page(a, b))
            m = re.fullmatch(r"/api/result/((?:img|scn|str)-\d{3,}-[0-9a-f]{12})/physics_seed", path)
            if m:                                           # Physics 작업 화면에 넘길 참조(읽기 전용). 다른 프로젝트의 결과나 없는 ID는 404
                seed = sess.physics_seed(m.group(1), app.physics_base)
                return self._json(200, seed) if seed else self._json(404, {"error": "그 결과가 없습니다"})
            m = re.fullmatch(r"/api/result/((?:img|scn|str)-\d{3,}-[0-9a-f]{12})(/versions)?", path)
            if m:
                got = sess.versions(m.group(1)) if m.group(2) else sess.result(m.group(1))
                return self._json(200, {"versions": got} if m.group(2) else got) if got else self._json(404, {"error": "그 결과가 없습니다"})
            m = re.fullmatch(r"/api/job/(job-[0-9a-f]{12})", path)
            if m:
                j = app.jobs.get(m.group(1))
                return self._json(200, j) if j else self._json(404, {"error": "그 작업이 없습니다"})
            if path == "/api/images":
                try:
                    off, lim = int(q.get("offset", ["0"])[0]), int(q.get("limit", ["24"])[0])
                except ValueError:
                    return self._json(400, {"error": "offset·limit은 정수여야 합니다"})
                return self._json(200, sess.images(off, lim))
            if path == "/api/materials":                    # 이 프로젝트의 자료 목록과 지원·미지원 형식(읽기 전용)
                from cont.dialogue import materials as mt
                return self._json(200, {"materials": mt.MaterialStore(sess.root).list(), "formats": mt.FORMATS})
            mm = re.fullmatch(r"/api/material/(mat-[0-9a-f]{16})/file", path)
            if mm:                                          # 올린 자료 파일(이미지 미리보기). 다른 프로젝트·사용자의 ID는 404
                from cont.dialogue import materials as mt
                st = mt.MaterialStore(sess.root)
                p, ident = st.path(mm.group(1)), st.identity(mm.group(1))
                if p is None or ident["status"] != "ok":
                    return self._json(404, {"error": "그 자료가 없습니다"})
                kind = next((m["kind"] for m in st.list() if m["id"] == mm.group(1)), "")
                ctype = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(p.suffix.lower(), "text/plain; charset=utf-8")
                body = p.read_bytes()
                self.send_response(200); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store"); self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Disposition", "inline" if kind == "image" else "attachment"); self.end_headers(); self.wfile.write(body)
                return
            md = re.fullmatch(r"/api/draft/(drf-[0-9a-f]{16})", path)
            if md:                                          # FAB가 넘긴 질문 초안 읽기(읽을 때마다 자료 존재·소속을 다시 검사, 모델 호출 없음)
                from cont.dialogue import drafts as dr
                code, body = dr.DraftStore(sess.root).read(md.group(1), _draft_exists(app, sess))
                return self._json(code, body)
            if path == "/api/results/all":                  # 이미지·장면·구조·S8 계산·고정 스냅샷을 한 목록으로(읽기 전용, 계산 없음)
                from cont.dialogue import results_index as ri
                try:
                    off, lim = int(q.get("offset", ["0"])[0]), int(q.get("limit", ["24"])[0])
                except ValueError:
                    return self._json(400, {"error": "offset·limit은 정수여야 합니다"})
                ks = [k for k in (q.get("kinds", [""])[0]).split(",") if k] or None
                if ks and any(k not in ri.KINDS for k in ks):
                    return self._json(400, {"error": "알 수 없는 결과 종류입니다", "kinds": list(ri.KINDS)})
                return self._json(200, ri.unified(sess, ks, off, lim))
            if path == "/api/results":                      # 이미지·장면을 함께 최신 순으로(공통 결과 목록)
                try:
                    off, lim = int(q.get("offset", ["0"])[0]), int(q.get("limit", ["24"])[0])
                except ValueError:
                    return self._json(400, {"error": "offset·limit은 정수여야 합니다"})
                return self._json(200, sess.results(off, lim))
            m = re.fullmatch(r"/api/scene/(scn-\d{3,}-[0-9a-f]{12})(/view|/thumb\.svg)?", path)
            if m:
                rec = sess.scene_record(m.group(1))
                if rec is None:
                    return self._send(404, b"not found", "text/plain")
                if not m.group(2):
                    return self._json(200, rec)
                sv = sess.scene_spec(m.group(1))
                if sv is None:
                    return self._send(404, b"not found", "text/plain")
                if m.group(2) == "/view":
                    return self._send(200, scene4d_page(sv[0], sv[1], title=rec["name"], embed=q.get("embed") == ["1"]).encode("utf-8"), "text/html; charset=utf-8")
                svg = iso_svg(viewer_data(sv[0].to_assembly()), 240, 180, label=rec["name"], background="#EEF2F5")
                if 'xmlns="' not in svg[:200]:                 # <img>로 쓰는 단독 SVG에는 이름공간이 있어야 브라우저가 그린다
                    svg = svg.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1)
                return self._send(200, svg.encode("utf-8"), "image/svg+xml")
            m = re.fullmatch(r"/api/structure/(str-\d{3,}-[0-9a-f]{12})(/view\.svg|/thumb\.svg|/compare|/scene3d\.json|/view3d)?", path)
            if m:
                if not m.group(2):
                    rec = sess.structure_record(m.group(1))
                    return self._json(200, rec) if rec else self._send(404, b"not found", "text/plain")
                if m.group(2) in ("/scene3d.json", "/view3d"):
                    sc3 = sess.structure_scene3d(m.group(1))
                    if sc3 is None:
                        return self._json(404, {"error": "3D 보기는 보 구조만 지원합니다(컵·관은 아직 연결되지 않았습니다)"})
                    if m.group(2) == "/scene3d.json":
                        return self._json(200, sc3)
                    from cont.view.structure_view3d import page as _v3
                    bf = sc3["before"]["scene"] if sc3["before"] else None
                    rr = sess.result(m.group(1)) or {}
                    fabinfo = {"project": sess.project_id, "ref_id": m.group(1), "version": rr.get("version", 1), "title": f"{rr.get('name', '보')} (version {rr.get('version', 1)})"}
                    return self._send(200, _v3(sc3["scene"], bf, sc3["changes"], title="보 3D 보기", fab=fabinfo).encode("utf-8"), "text/html; charset=utf-8")
                if m.group(2) == "/compare":
                    cmp = sess.structure_compare(m.group(1))
                    return self._json(200, cmp) if cmp else self._json(404, {"error": "비교할 이전 version이 없습니다"})
                try:
                    sc = float(q["scale"][0]) if "scale" in q else None
                except ValueError:
                    return self._json(400, {"error": "scale은 숫자여야 합니다"})
                got = sess.structure_svg(m.group(1), sc)
                if got is None:
                    return self._send(404, b"not found", "text/plain")
                return self._send(200, got[0].encode("utf-8"), "image/svg+xml")
            m = re.fullmatch(r"/api/image/([A-Za-z0-9-]+)", path)
            if m:
                png = sess.image_bytes(m.group(1))
                return self._send(200, png, "image/png") if png else self._send(404, b"not found", "text/plain")
            return self._send(404, b"not found", "text/plain")

        def _body(self) -> dict[str, Any] | None:
            if not self.headers.get("Content-Type", "").startswith("application/json"):
                return None
            origin = self.headers.get("Origin")
            if origin and urlsplit(origin).netloc != self.headers.get("Host"):
                return None
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if not 0 <= n <= MAX_BODY:
                    return None
                d = json.loads(self.rfile.read(n) or b"{}")
                return d if isinstance(d, dict) else None
            except (ValueError, UnicodeDecodeError):
                return None

        def do_POST(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            mc = re.fullmatch(r"/api/job/(job-[0-9a-f]{12})/cancel", path)
            if mc:
                if self._body() is None:
                    return self._json(400, {"error": "요청 형식이 맞지 않습니다"})
                j = app.jobs.cancel(mc.group(1))
                return self._json(200, {"job": j, **app.snapshot(app.ws.get(j.get("project")))}) if j else self._json(404, {"error": "그 작업이 없습니다"})
            if path.startswith("/api/s8/"):
                return self._s8_post(path)
            if path == "/api/fab/board":
                from cont.fab import board as fb, board_view as fv
                d = self._body()
                if d is None or not isinstance(d.get("op"), str):
                    return self._json(400, {"error": "요청 형식이 맞지 않습니다"})
                pid = d.get("project")
                if pid is not None and not isinstance(pid, str) or not app.ws.has(pid):
                    return self._json(404, {"error": "그 프로젝트가 없습니다"})
                sess = app.ws.get(pid)
                if sess.root is None:
                    return self._json(400, {"error": "저장 폴더가 없는 임시 세션에서는 FAB 내 작업을 쓸 수 없습니다"})
                bd, exp = fb.Board(sess.root, sess.project_id), d.get("expected_revision")
                try:
                    if d["op"] == "add":
                        if d.get("kind") == "result" and str(d.get("ref_id", "")).startswith("pin-"):    # 고정 참조: 읽혀야만 담는다
                            from cont.view.phys3d import pinned_ref as pr
                            from cont.fab import s8_pin as sp
                            got = sp.read_s8_pin(sess.root, sess.project_id, str(d.get("ref_id"))) if sp.is_s8_pin(sess.root, str(d.get("ref_id"))) else pr.read_pin(sess.project_id, str(d.get("ref_id")))
                            if not got.get("loadable"):
                                return self._json(404, {"error": str(got.get("label"))})
                            ver = got["revision"]
                        elif d.get("kind") == "result":                            # 없는 결과를 담지 않는다. 담는 순간의 version을 고정한다
                            rec = sess.result(str(d.get("ref_id", "")))
                            if rec is None:
                                return self._json(404, {"error": "그 결과가 이 프로젝트에 없습니다"})
                            ver = rec.get("version", 1)
                        else:
                            ver = d.get("version")
                        bd.add(str(d.get("kind")), str(d.get("ref_id", "")), ver, str(d.get("title") or ""), exp)
                    elif d["op"] == "pin_session":                               # Physics 결과를 고정 참조로 쓰고(이미 있으면 그대로) 보드에 담는다. 명시적 새로 고정이다
                        from cont.view.phys3d import pinned_ref as pr
                        if not isinstance(d.get("session_id"), str):
                            return self._json(400, {"error": "session_id가 필요합니다"})
                        pin = pr.pin_result(sess.project_id, d["session_id"], role=str(d.get("role") or "current"), revision=d.get("session_revision"), session_sha256=d.get("session_sha256"))
                        if not pin.get("loadable"):
                            return self._json(400, {"error": str(pin.get("label"))})
                        be = pin["board"]
                        bd.add(be["kind"], be["ref_id"], be["version"], be["title"], exp)
                    elif d["op"] in ("import_preview", "import_local"):         # 브라우저 배치 → 프로젝트 내 작업(미리보기는 읽기만, 가져오기는 확인 뒤 저장)
                        from cont.fab import local_import as li
                        if d["op"] == "import_preview":
                            pv = li.preview(d.get("layout"))
                            return self._json(200 if pv.get("ok") else 400, pv)
                        if d.get("confirm") is not True:
                            return self._json(400, {"error": "미리보기를 확인한 뒤 확인 표시(confirm)와 함께 보내야 가져옵니다"})
                        res = li.import_layout(sess.root, bd, d.get("layout"), exp, d.get("titles") if isinstance(d.get("titles"), dict) else None)
                        return self._json(200 if res.get("ok") else 500, res)
                    elif d["op"] == "pin_s8":                                    # 저장된 S8 결과를 고정 참조(본문 사본)로 쓰고 보드에 담는다. 명시적 고정이다(엔진 호출 없음)
                        from cont.fab import s8_pin as sp
                        from cont.dialogue import s8_link as sl
                        rid = d.get("record_id")
                        if not isinstance(rid, str):
                            return self._json(400, {"error": "record_id가 필요합니다"})
                        pin = sp.pin_s8(sess.root, sess.project_id, rid, sl.S8Store(sess.root, sess.project_id))
                        if not pin.get("loadable"):
                            return self._json(400, {"error": str(pin.get("label"))})
                        be = pin["board"]
                        bd.add(be["kind"], be["ref_id"], be["version"], be["title"], exp)
                    elif d["op"] == "remove":
                        bd.remove(str(d.get("item_id", "")), exp)
                    elif d["op"] == "move":
                        bd.move(str(d.get("item_id", "")), d.get("to_index"), exp)
                    elif d["op"] == "repin":
                        rec = sess.result(str(d.get("ref_id", "")))
                        if rec is None:
                            return self._json(404, {"error": "그 결과가 이 프로젝트에 없습니다"})
                        bd.repin(str(d.get("item_id", "")), str(d.get("ref_id")), rec.get("version", 1), exp, lineage=fv.check_lineage(sess))
                    else:
                        return self._json(400, {"error": "op는 add·pin_session·pin_s8·import_preview·import_local·remove·move·repin 중 하나여야 합니다"})
                    return self._json(200, fv.view(bd, sess))
                except fb.Conflict as e:
                    return self._json(409, {"error": str(e), "current_revision": e.current})
                except fb.BoardError as e:
                    return self._json(400, {"error": str(e)})
            if path == "/api/material":                       # 자료 올리기: 본문은 파일 바이트 그대로(application/octet-stream), 이름은 ?name=
                from cont.dialogue import materials as mt
                q = parse_qs(urlsplit(self.path).query)
                pid = q.get("project", [None])[0]
                if not app.ws.has(pid):
                    return self._json(404, {"error": "그 프로젝트가 없습니다"})
                origin = self.headers.get("Origin")
                if origin and urlsplit(origin).netloc != self.headers.get("Host"):
                    return self._json(403, {"error": "같은 주소의 화면에서만 올릴 수 있습니다"})
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    n = -1
                if not 0 < n <= mt.MAX_IMAGE_BYTES:
                    return self._json(413, {"error": "파일 크기가 맞지 않습니다(최대 %dMB)" % (mt.MAX_IMAGE_BYTES // (1024 * 1024)), "code": "too_large"})
                data = self.rfile.read(n)
                try:
                    rec, new = mt.MaterialStore(app.ws.get(pid).root).add(q.get("name", [""])[0], data)
                except mt.MaterialError as e:
                    return self._json(e.http, {"error": e.message, "code": e.code})
                return self._json(201 if new else 200, {"material": rec, "created": new})
            if path == "/api/draft":                          # FAB → Studio 질문 초안 저장(자료는 이 프로젝트에서 확인된 것만)
                from cont.dialogue import drafts as dr
                d = self._body()
                if d is None:
                    return self._json(400, {"error": "본문이 올바르지 않습니다"})
                pid = d.get("project")
                if (pid is not None and not isinstance(pid, str)) or not app.ws.has(pid):
                    return self._json(404, {"error": "그 프로젝트가 없습니다"})
                sess = app.ws.get(pid)
                try:
                    return self._json(201, dr.DraftStore(sess.root).create(d.get("text"), d.get("refs", []), _draft_exists(app, sess)))
                except dr.DraftError as e:
                    return self._json(400, {"error": str(e)})
            if path == "/api/project":
                d = self._body()
                if d is None or not isinstance(d.get("name"), str):
                    return self._json(400, {"error": "프로젝트 이름이 필요합니다"})
                try:
                    return self._json(201, {"new_project": app.ws.create(d["name"]), **app.snapshot()})
                except WorkspaceError as e:
                    return self._json(400, {"error": str(e)})
            mp = re.fullmatch(r"/api/(point|scene/(scn-\d{3,}-[0-9a-f]{12})/version|point/(ckp-\d{3,})/resume)", path)
            if mp:
                d = self._body()
                if d is None:
                    return self._json(400, {"error": "요청 형식이 맞지 않습니다"})
                pid = d.get("project")
                if pid is not None and not isinstance(pid, str) or not app.ws.has(pid):
                    return self._json(404, {"error": "그 프로젝트가 없습니다"})
                sess = app.ws.get(pid)
                try:
                    if mp.group(3):                                         # 이어 하기: 작업이 도는 중에는 흐름을 바꾸지 않는다
                        if app.jobs.snapshot()["active"]:
                            return self._json(409, {"error": "진행 중인 작업이 있어 지금은 이어 할 수 없습니다. 끝나거나 취소한 뒤 다시 시도하세요"})
                        return self._json(200, {**sess.resume(mp.group(3)), **app.snapshot(sess)})
                    if mp.group(2):
                        view = d.get("view")
                        if not isinstance(view, dict):
                            return self._json(400, {"error": "view(카메라·단계 배속)가 필요합니다"})
                        exp = d.get("expect_latest")
                        if exp is not None and not isinstance(exp, str):
                            return self._json(400, {"error": "expect_latest 형식이 맞지 않습니다"})
                        rec, created = sess.add_scene_version(mp.group(2), view, str(d.get("label") or ""), exp)
                        return self._json(201 if created else 200, {"result": rec, "created": created, **app.snapshot(sess)})
                    sel, cam = d.get("selection"), d.get("camera")
                    if (sel is not None and not isinstance(sel, dict)) or (cam is not None and not isinstance(cam, dict)) or not isinstance(d.get("label", ""), str):
                        return self._json(400, {"error": "selection·camera·label 형식이 맞지 않습니다"})
                    pt = sess.save_point(d.get("label", ""), sel, cam, d.get("playback_t", 0.0))
                    return self._json(201, {"point": pt, **app.snapshot(sess)})
                except StaleVersion as e:
                    return self._json(409, {"error": str(e), "latest": e.latest})
                except StudioChatError as e:
                    return self._json(400, {"error": str(e)})
            if path != "/api/turn":
                return self._send(404, b"not found", "text/plain")
            d = self._body()
            text = d.get("text") if d else None
            if not isinstance(text, str) or not text.strip():
                return self._json(400, {"error": "말을 입력하세요"})
            if len(text.strip()) > MAX_TEXT:                      # 길이는 글자(코드 포인트) 수. 조용히 자르지 않고 이유와 한도를 알려 거절한다(입력한 문장은 화면이 그대로 둔다)
                return self._json(400, {"code": "text_too_long", "error": "질문이 너무 깁니다(%d자 / 최대 %d자). 입력한 문장은 그대로 두었습니다. 줄여서 다시 보내 주세요" % (len(text.strip()), MAX_TEXT), "limit": MAX_TEXT, "length": len(text.strip())})
            rid = d.get("request_id")
            if rid is not None and not isinstance(rid, str):
                return self._json(400, {"error": "요청 ID 형식이 맞지 않습니다"})
            pid = d.get("project")
            if (pid is not None and not isinstance(pid, str)) or not app.ws.has(pid):
                return self._json(404, {"error": "그 프로젝트가 없습니다"})
            pid = pid or app.ws.default_id
            st = app.ai_status()
            if st.get("state") in ("unreachable", "model_missing"):   # 연결이 없거나 선택 모델이 없으면 접수하지 않는다(대기열에 쌓지 않음). 입력한 문장은 화면이 그대로 둔다
                return self._json(503, {"code": "ai_unavailable", "error": "대화 AI와 연결되지 않아 요청을 접수하지 않았습니다. 입력한 문장은 그대로 두었습니다. 로그인·프로젝트·저장된 결과 보기는 계속 쓸 수 있고, 연결이 돌아오면 같은 문장을 다시 보내 주세요", "ai": st})
            did = d.get("draft_id")
            if did is not None:                                   # FAB에서 온 초안: 전송 시점에 이 사용자의 이 프로젝트에서 초안·자료가 아직 유효한지 다시 검사한다
                from cont.dialogue import drafts as dr
                psess = app.ws.get(pid)
                code, body = dr.DraftStore(psess.root).read(did if isinstance(did, str) else "", _draft_exists(app, psess))
                if code != 200 or not body.get("sendable"):
                    return self._json(409, {"code": "draft_invalid", "error": body.get("error") or "연결된 자료가 바뀌었거나 없어져 보내지 않았습니다. FAB에서 다시 골라 보내 주세요"})
                from cont.dialogue import results_index as ri
                pinned = [ri.asset_identity(app.assets, r["id"]) if r["kind"] == "asset" else _material_identity(psess, r["id"]) if r["kind"] == "material" else ri.ref_identity(psess, r) for r in body["refs"]]        # 자산도 해시를 다시 대조해 고정한다(digest 없는 자산은 통과시키지 않는다)
                if any(r.get("status", "ok") != "ok" for r in pinned):
                    return self._json(409, {"code": "draft_invalid", "error": "연결된 자료가 바뀌었거나 없어져 보내지 않았습니다. FAB에서 다시 골라 보내 주세요"})
                draft_pin = {"draft_id": did, "refs": [{k: r.get(k) for k in ("kind", "id", "revision", "digest")} for r in pinned]}     # 검증한 순간의 종류·ID·개정·내용 해시를 작업에 고정한다
            extra: dict[str, Any] = {}
            if did is not None:
                extra["draft"] = draft_pin
            sel = d.get("selected")                               # 화면에서 사용자가 고른 결과. 후속 요청의 '방금 만든 것·이것'이 가리킬 대상(없으면 키 없음)
            if sel is not None:
                if not isinstance(sel, str) or not re.fullmatch(r"(?:img|scn|str)-\d{3,}-[0-9a-f]{12}", sel):
                    return self._json(400, {"error": "선택한 결과 형식이 맞지 않습니다"})
                extra["selected"] = sel
            seen, res = d.get("seen"), d.get("resolve")
            if seen is not None:                                  # 요청을 낸 화면이 보고 있던 구조 version(대상 ID → version). 저장 시점의 version과 다르면 조용히 적용하지 않는다
                if not isinstance(seen, dict) or len(seen) > 100 or any(not isinstance(k, str) or len(k) > 80 or isinstance(v, bool) or not isinstance(v, int) for k, v in seen.items()):
                    return self._json(400, {"error": "seen 형식이 맞지 않습니다"})
                extra["seen"] = dict(seen)
            if res is not None:
                if not isinstance(res, dict) or not isinstance(res.get("id"), str) or res.get("mode") not in ("latest", "branch"):
                    return self._json(400, {"error": "resolve 형식이 맞지 않습니다"})
                extra["resolve"] = {"id": res["id"][:40], "mode": res["mode"]}
            try:
                job, created = app.jobs.submit(text.strip()[:MAX_TEXT], rid, pid, extra)
            except QueueFull as e:
                return self._json(429, {"error": str(e)})
            except PersistFailed as e:
                return self._json(503, {"error": str(e)})
            except RequestConflict as e:
                return self._json(409, {"error": str(e)})
            except JobError as e:
                return self._json(400, {"error": str(e)})
            if d.get("wait") is True:                                      # 시험·스크립트용: 끝날 때까지 기다린 뒤 턴을 함께 돌려준다
                done = app.jobs.wait(job["job_id"]) or job
                return self._json(200, {"turn": done.get("turn"), "job": {k: v for k, v in done.items() if k != "turn"}, **app.snapshot(app.ws.get(pid))})
            return self._json(202 if created else 200, {"job": job, "duplicate": not created, **app.snapshot(app.ws.get(pid))})

        def log_message(self, *_: Any) -> None:
            pass

    return Handler


def ollama_unloader(provider: Any):
    """Ollama가 들고 있는 LLM을 GPU에서 내리는 함수. 실제 호출은 cont_models.llm 어댑터 안에 있다(규칙 7). 주소를 모르면 None."""
    from cont_models.llm.providers import ollama_unload_fn
    return ollama_unload_fn(provider)


def make_server(session: "StudioSession | Workspace", port: int = 8771, build: str = "", jobs: StudioJobs | None = None, assets: "AssetRegistry | None" = None,
                identity_config: dict[str, Any] | None = None, s8_url: str | None = None, nav: dict[str, str] | None = None) -> ThreadingHTTPServer:
    app = StudioApp(session, build, jobs, assets)
    if s8_url is not None:
        app.s8_client.base = s8_url.rstrip("/")
    from cont.runtime_identity import capture
    app.identity = capture({"port": port, "build": build, **(identity_config or {})})
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app, port, nav))
    srv.studio_app = app  # type: ignore[attr-defined]
    return srv


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", required=True, help="대화 기록 폴더(저장소 밖에 두세요)")
    ap.add_argument("--port", type=int, default=8771)
    ap.add_argument("--llm", nargs="?", const="", default=None, metavar="공급자", help="대화에 쓸 LLM (이름을 비우면 기본 공급자)")
    ap.add_argument("--generator", default="fake", help="이미지 생성기 이름(기본 fake — 가짜 자리표시 그림이며 화면에도 그렇게 표시된다). 이미지를 끄려면 none")
    ap.add_argument("--sequential-gpu", action="store_true", help="이미지를 만들기 전에 LLM을 GPU에서 내리고, 만든 뒤 이미지 모델을 내린다(GPU 메모리가 둘을 함께 담지 못할 때)")
    ap.add_argument("--style", default=None, metavar="스타일ID", help="이미지 요청마다 입힐 ConT 스타일(config/models/generation/styles.yaml). 비우면 스타일 없이 만든다")
    ap.add_argument("--assets", default=os.environ.get("CONT_ASSETS_DIR") or None, help="이미지 자산 폴더(저장소 밖). registry.json이 있으면 FAB 물리 둘러보기에 쓴다. 기본: 환경 변수 CONT_ASSETS_DIR")
    ap.add_argument("--build", default="", help="화면에 표시할 배포 이름(없으면 환경 변수 CONT_BUILD_ID)")
    a = ap.parse_args(argv)
    provider = None
    if a.llm is not None:
        from cont_models.llm import get_provider
        provider = get_provider(a.llm or None)
    gen = None
    if a.generator != "none":
        from cont_models.generation import get_generator
        gen = get_generator(a.generator)
    before = after = None
    if a.sequential_gpu and gen is not None:
        before = ollama_unloader(provider) if provider is not None else None
        after = getattr(gen, "release", None)
    reg = AssetRegistry(Path(a.assets) / "registry.json", Path(a.assets)).load() if a.assets else None
    srv = make_server(StudioSession(provider, root=a.root, generator=gen, before_image=before, after_image=after, image_style=a.style), a.port, a.build, None, reg,
                      identity_config={"llm": getattr(provider, "name", None), "generator": getattr(gen, "name", None), "generator_real": bool(getattr(gen, "real", False)),
                                       "style": a.style, "sequential_gpu": a.sequential_gpu, "root": a.root})
    ident = srv.studio_app.identity  # type: ignore[attr-defined]
    print(f"실행본: SHA {ident['code_sha'][:7] or '미확인'}{' (변경 있음)' if ident['tree_dirty_at_start'] else ''}  모듈 {ident['module_path']}  시작 {ident['started_at']}")
    print(f"http://127.0.0.1:{a.port}  (끝내기: Ctrl+C)  LLM: {getattr(provider, 'name', '연결 안 됨')}  이미지: {getattr(gen, 'name', '없음')}{'' if gen is None else (' (실제)' if getattr(gen, 'real', False) else ' (가짜)')}  폴더: {a.root}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


PAGE_CSS = """
.m.st{color:var(--sub,#596674);font-size:.92em}.chs{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}.chs button{font:inherit;padding:6px 14px;border:1px solid var(--sig,#0F766E);border-radius:999px;background:#fff;color:var(--sig,#0F766E);cursor:pointer;min-height:40px}.chs button:hover{background:var(--me,#E6F4F1)}
.aistat{margin:0 0 6px;padding:6px 10px;border-radius:8px;border:1px solid var(--line,#E2E7E7);background:#fff;color:var(--sub,#596674);font-size:.9em}.aistat.bad{border-color:var(--bad,#B3261E);color:var(--bad,#B3261E)}
.m.st button{font:inherit;padding:2px 10px;border:1px solid var(--line,#E2E7E7);border-radius:8px;background:#fff;cursor:pointer}
.jl{margin-top:10px;font-size:.85em;color:var(--sub,#596674)}.jl div{overflow-wrap:anywhere}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.6 system-ui,"Malgun Gothic","Apple SD Gothic Neo",sans-serif}
.shell{display:flex;height:calc(100dvh - var(--psw,0px))}.shell>main{min-width:360px;flex:1 1 58%}.rc[aria-pressed=true]{outline:2px solid var(--sig);outline-offset:1px}
#side{width:272px;flex:none;border-right:1px solid var(--line);background:var(--panel);padding:12px;overflow:auto;display:flex;flex-direction:column;gap:8px}#side h2{font-size:13px;color:var(--sub);margin:12px 0 0;font-weight:600}#side select,#side button,#side input{width:100%;text-align:left;max-width:none}
#side button{font:inherit;font-size:14px;min-height:40px;padding:0 12px;border:1px solid var(--line);border-radius:10px;background:#fff;cursor:pointer}.shell.closed #side{display:none}
#hq{font:inherit;font-size:14px;min-height:40px;padding:0 12px;border:1px solid var(--line);border-radius:10px;background:var(--bg);color:var(--ink)}
.hl{display:flex;flex-direction:column;gap:6px}.hl .hi{display:flex;gap:10px;align-items:center;padding:6px;border:1px solid var(--line);border-radius:10px;background:#fff}.hl .hi img,.hl .hi .ph{width:44px;height:44px;border-radius:6px;object-fit:cover;background:var(--bg);flex:none;border:1px solid var(--line)}
.hl .hi .tx{flex:1;min-width:0;font-size:13.5px;line-height:1.35}.hl .hi .tx b{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.hl .hi .tx small{color:var(--sub)}#side .hl .hi button{width:auto;flex:none;min-height:40px;padding:0 10px;color:var(--sig);border-color:var(--sig);font-size:13px}#side .hl .hi{flex-wrap:wrap}.hl .hi .tx{flex:1 1 90px}.hl p{margin:0;font-size:13px;color:var(--sub)}
#sbx{display:none}#side .grow{flex:1}#side .foot{border-top:1px solid var(--line);padding-top:8px;display:flex;flex-direction:column;gap:6px}
#sb{font:inherit;width:40px;height:40px;border:1px solid var(--line);border-radius:10px;background:#fff;cursor:pointer;padding:0}
@media(max-width:760px){#side #sbx{display:block;width:auto;align-self:flex-end}#side{position:fixed;z-index:30;top:var(--psw,0px);bottom:0;left:0;width:min(300px,88vw);box-shadow:4px 0 24px rgba(24,44,64,.2)}}
main{display:flex;flex-direction:column;flex:1;min-width:0;height:100%;max-width:1240px;margin:0 auto;padding:0 20px}
.bar{display:flex;align-items:center;gap:8px;padding:12px 0 8px}.bar h1{font-size:18px;margin:0;flex:1}
#ctx{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center;padding:6px 12px;margin-bottom:6px;border:1px solid var(--line);border-left:3px solid var(--hyp);border-radius:8px;background:#fff;font-size:14px;color:var(--sub)}#ctx button{min-height:40px;padding:0 10px;color:var(--sig);border-color:var(--sig)}
#log{flex:1;overflow:auto;padding:8px 0 16px;display:flex;flex-direction:column;gap:12px;min-height:200px}
.empty{margin:auto;text-align:center;color:var(--sub);max-width:52ch}.empty b{display:block;font-size:22px;color:var(--ink);margin-bottom:6px}.empty p{margin:0 0 12px}.empty small{display:block;margin-top:12px;font-size:13px}
.phl{font-size:13px;color:var(--sub)}.phl a,.phl span.t{display:block;padding:6px 8px;border:1px solid var(--line);border-radius:8px;background:#fff;margin-top:6px;overflow-wrap:anywhere}.phl a{color:var(--sig);text-decoration:none}.phl p{margin:6px 0 0}.nextact{display:inline-flex;align-items:center;min-height:40px;margin:8px 0 0;padding:0 14px;border-radius:8px;background:var(--sig);color:#fff;font-weight:600;text-decoration:none}
.start{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;margin:14px 0;text-align:left}.start button{font:inherit;display:flex;flex-direction:column;align-items:flex-start;gap:4px;padding:12px 14px;border:1px solid var(--line);border-radius:12px;background:#fff;color:var(--ink);cursor:pointer;height:auto;text-align:left}.start button:hover:not(:disabled){border-color:var(--sig)}.start button:disabled{color:var(--sub);cursor:default;background:var(--panel)}.start b{font-size:15px}.start span{font-size:13px;color:var(--sub)}
.vs{font-size:12.5px;color:var(--sig)}.vs.old{color:var(--hyp,#A96F4F)}
.ex{display:flex;flex-wrap:wrap;gap:8px;justify-content:center}.ex button{font:inherit;padding:6px 14px;border:1px solid var(--sig);border-radius:999px;background:#fff;color:var(--sig);cursor:pointer;min-height:40px}.ex button:hover{background:var(--me)}
#pj{font:inherit;font-size:14px;color:var(--ink);background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:0 10px;height:40px;max-width:none;min-width:0}
.m{max-width:min(86%,78ch);padding:9px 14px;border-radius:12px;white-space:pre-wrap;overflow-wrap:anywhere}
.u{align-self:flex-end;background:var(--me)}.a{align-self:flex-start;background:var(--panel);border:1px solid var(--line)}.a.refused{border-color:var(--bad);color:var(--bad)}
.rc{display:flex;gap:10px;align-items:center;margin:8px 8px 0 0;padding:6px 10px 6px 6px;border:1px solid var(--line);border-radius:10px;background:var(--bg);width:max-content;max-width:100%;cursor:pointer;text-align:left;color:var(--ink);min-height:40px}
.rc img{width:72px;height:72px;object-fit:cover;border-radius:6px;background:#fff;flex:none}.rc .cap{display:flex;flex-direction:column;gap:4px;align-items:flex-start;font-size:14px}.rc .cap span.go{color:var(--sig);font-weight:600}
#comp{padding:8px 0 14px}.chips{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:8px;align-items:center}.chip{display:inline-flex;align-items:center;min-height:40px;padding:0 12px;border:1px solid var(--line);border-radius:999px;background:#fff;font-size:14px;color:var(--sub);max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}button.chip{cursor:pointer;color:var(--sig);border-color:var(--sig);font:inherit;font-size:14px}button.chip:disabled{color:var(--sub);border-color:var(--line)}
form{display:flex;gap:8px;align-items:flex-end;padding:8px;border:1px solid var(--line);border-radius:14px;background:var(--panel)}
textarea{flex:1;resize:none;font:inherit;color:inherit;background:transparent;border:0;border-radius:10px;padding:9px 8px;height:48px;outline-offset:0}
form button{min-width:84px}form button#att{min-width:40px;width:40px;padding:0;font-size:20px}#atn{font-size:12.5px;color:var(--sub);margin:6px 4px 0}
.gal{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;padding:14px;overflow:auto}
.gal button{flex-direction:column;align-items:stretch;height:auto;padding:6px;text-align:left;gap:4px;font-size:13px}.gal img{width:100%;aspect-ratio:1;object-fit:cover;border-radius:6px;background:#fff}
.pane{padding:14px;overflow:auto}.cap1{padding:8px 0;border-top:1px solid var(--line);font-size:14px}.cap1:first-child{border-top:0}.cap1 small{display:block;color:var(--sub)}
.st{display:inline-block;font-size:12.5px;padding:0 8px;border-radius:10px;border:1px solid var(--line);margin-left:6px;color:var(--sub)}.st.on{border-color:var(--sig);color:var(--sig)}
#env{margin-top:10px;padding-top:10px;border-top:1px solid var(--line);font-size:13px;color:var(--sub)}
#side #np{width:100%;background:var(--sig);border-color:var(--sig);color:#fff;font-weight:600}
.mm{position:relative;flex:none}.mm>summary{list-style:none;cursor:pointer;width:40px;height:40px;display:flex;align-items:center;justify-content:center;border:1px solid var(--line);border-radius:10px;background:#fff;font-size:20px}.mm>summary::-webkit-details-marker{display:none}
#pjw label{display:block;font-size:12px;color:var(--sub);margin-bottom:2px}#pjw select{width:100%}.mm>div{position:absolute;right:0;top:44px;z-index:20;min-width:220px;display:flex;flex-direction:column;gap:6px;padding:8px;background:#fff;border:1px solid var(--line);border-radius:10px;box-shadow:0 8px 24px rgba(24,44,64,.14)}
.cur{font-size:13px;color:var(--sub);margin-right:auto;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}
.wm{display:flex;flex-direction:column;gap:6px;padding:6px 0;border-top:1px solid var(--line);margin-top:6px}.wm .chip{justify-content:flex-start}
.cur:not(.warn){display:none}#h1{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}   /* 프로젝트명은 공통 헤더에 한 번만 보인다 */#mat>summary{display:none}#mat{margin:0 0 8px}
#f .plus{flex:none;width:40px;height:40px;border:1px solid var(--line);border-radius:10px;background:#fff;font-size:20px;line-height:1;cursor:pointer}
main:not(.is-empty) #exq:not(.open){display:none}.det{margin-top:6px;font-size:13px;color:var(--sub)}.det summary{cursor:pointer}.det div{margin-top:4px}
main.is-empty #log{flex:0 0 auto;min-height:0;padding-top:12vh}.empty .qa{display:flex;gap:8px;justify-content:center;flex-wrap:wrap;margin:6px 0}.exm{font-size:13px;color:var(--sub)}.exm summary{cursor:pointer;display:inline-block;padding:6px 10px}.exm .ex{margin-top:6px}
.mat{margin:0 0 8px;border:1px solid var(--line);border-radius:10px;background:#fff}.mat>summary{cursor:pointer;min-height:40px;display:flex;align-items:center;gap:8px;padding:0 12px;font-size:14px;color:var(--ink)}
.matb{padding:4px 12px 12px;display:flex;flex-direction:column;gap:8px}.matup{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.matbtn{display:inline-flex;align-items:center;min-height:44px;padding:0 14px;border:1px solid var(--sig);border-radius:10px;color:var(--sig);font-weight:600;cursor:pointer;background:#fff}
#matf{position:absolute;width:1px;height:1px;opacity:0}#matf:focus-visible+*,.matbtn:focus-within{outline:2px solid var(--sig)}#matst{font-size:13px;color:var(--sub)}#matst.bad{color:#9a3412}.matfmt{margin:0;font-size:12.5px;color:var(--sub);line-height:1.5}
#matl{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px;max-height:180px;overflow:auto}#matl li{display:flex;gap:8px;align-items:center;min-height:40px;padding:4px 8px;border:1px solid var(--line);border-radius:8px;font-size:14px}
#matl label{display:flex;gap:8px;align-items:center;flex:1;min-width:0;cursor:pointer}#matl input{width:20px;height:20px;flex:none}#matl .nm{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}#matl .st{font-size:12px;color:var(--sub);flex:none}#matl img{width:32px;height:32px;object-fit:cover;border-radius:4px;flex:none}
.comp-drop{outline:2px dashed var(--sig);outline-offset:-4px}.m.u.ref{font-size:12.5px;color:var(--sub);background:transparent;border:0;padding:0 4px;margin-top:-4px}#cur.warn{color:#9a3412;font-weight:600}
@media(max-width:600px){main{padding:0 10px}.rc img{width:64px;height:64px}.m{max-width:94%}}
"""

PAGE = """<!doctype html><html lang="ko" data-ui-tokens="ui-tokens-2.0"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ConT Studio</title><style>""" + VIEWER_CSS + EXAMPLES_CSS + PAGE_CSS + S8_CSS + TOKENS_CSS.replace(".cont-ui", "body") + """</style></head><body>
<div class="shell"><aside id="side" aria-label="작업 목록"><button type="button" id="sbx" aria-label="목록 닫기">닫기 ✕</button><button type="button" id="np" class="pri" title="새 프로젝트를 만들어 새 작업을 시작합니다">＋ 새 작업</button><input type="search" id="hq" placeholder="작업 검색" aria-label="작업 검색"><h2>최근 작업</h2><div id="hl" class="hl" role="list" aria-label="최근 작업 목록"></div><button type="button" id="pb">전체 보기 <span id="pn"></span></button><div class="grow"></div></aside>
<main>
<div class="bar"><button type="button" id="sb" aria-controls="side" aria-expanded="true" aria-label="왼쪽 목록 접기·펼치기">☰</button><h1 id="h1">대화</h1><details class="mm" id="mm"><summary aria-label="더 보기">⋯</summary><div><div id="pjw"><label for="pj">프로젝트</label><select id="pj" aria-label="프로젝트"></select></div><div class="wm" id="wm" role="group" aria-label="작업"><button type="button" class="chip" id="gb">결과 모음 <span id="gn"></span></button>"""+S8_SIDE+"""<button type="button" class="chip" id="imgb" title="입력칸에 이미지 요청 문장을 채웁니다(보내기를 눌러야 실행)">이미지 만들기</button><button type="button" class="chip" id="phb" aria-expanded="false" aria-controls="phl">Physics에서 열기</button><button type="button" class="chip" id="exo" aria-pressed="false">예시 질문</button></div><button type="button" id="sv" title="지금 대화 위치를 검토 기록으로 남깁니다(모델 호출·계산 없음)">검토 기록 저장</button><button type="button" id="ib">설정 · 개발 정보</button></div></details></div>
<div id="ctx" role="status" hidden><span id="ctxt"></span><button type="button" id="ctxo">열기 ›</button></div>
<div id="brn" class="m a st" hidden></div>
<div id="log" role="log" aria-live="polite"></div>
<div id="comp"><div class="chips"><button type="button" class="chip" id="selc" hidden></button><span class="cur" id="cur">열린 프로젝트 없음</span></div><div id="phl" class="phl" hidden></div>
<details id="mat" class="mat"><summary id="mats">자료 <span id="matn"></span></summary><div class="matb">
 <div class="matup"><label class="matbtn" for="matf">파일 올리기</label><input type="file" id="matf" multiple accept=".txt,.md,.csv,.json,.png,.jpg,.jpeg,.webp"><span id="matst" role="status" aria-live="polite"></span></div>
 <p class="matfmt" id="matfmt"></p><ul id="matl" aria-label="이 프로젝트의 자료"></ul></div></details>
<div id="ai" class="aistat" role="status" aria-live="polite" hidden></div>
<div id="dref" class="note" role="status" hidden></div>
<div id="exq" hidden></div><form id="f"><button type="button" id="matplus" class="plus" aria-label="자료 추가" aria-expanded="false" aria-controls="mat">＋</button><textarea id="t" rows="1" placeholder="무엇이든 말씀해 보세요" aria-label="말 입력" aria-describedby="tcount"></textarea><button id="b" class="pri" type="submit">보내기</button></form><div id="tcount" class="note" role="status" aria-live="polite" hidden></div></div>
</main></div>
<div class="ov" id="gal" role="dialog" aria-modal="true" aria-labelledby="galt" hidden><div class="box"><header><h2 id="galt">결과 모음</h2><button type="button" id="galx" aria-label="닫기">닫기</button></header>
 <div class="gal" id="galg"></div><div id="galc" class="galc" aria-label="계산·고정 결과"></div><div class="vtools"><span id="galn" class="badge"></span><span class="sp"></span><button type="button" id="galm">더 보기</button></div></div></div>
<div class="ov" id="pts" role="dialog" aria-modal="true" aria-labelledby="ptst" hidden><div class="box" style="width:min(640px,100%)"><header><h2 id="ptst">검토 기록</h2><button type="button" id="ptsx" aria-label="닫기">닫기</button></header>
 <div class="pane"><p class="cap1"><small>검토 기록에서 이어서 검토하면 그 위치 뒤에 새 갈래가 생기고, 원래 대화·결과는 그대로 남습니다. 결과를 크게 연 뒤 '검토 기록 저장'으로 카메라·선택·재생 위치까지 남길 수 있습니다.</small></p>
 <button type="button" id="ptsn">검토 기록 저장</button><div id="ptsl"></div><button type="button" id="ptsm" hidden>더 보기</button></div></div></div>
<div class="ov" id="inf" role="dialog" aria-modal="true" aria-labelledby="inft" hidden><div class="box" style="width:min(560px,100%)"><header><h2 id="inft">지금 할 수 있는 일과 실행 정보</h2><button type="button" id="infx" aria-label="닫기">닫기</button></header>
 <div class="pane"><div id="caps"></div><div id="env"></div></div></div></div>
""" + S8_HTML + VIEWER_HTML + """
<script>""" + VIEWER_JS + EXAMPLES_JS + r"""
const $=id=>document.getElementById(id),log=$("log"),esc=ConT.esc;let busy=false,total=0,galItems=[],galOff=0,PJ=null,ptsOff=0;
try{PJ=new URLSearchParams(location.search).get("project")||sessionStorage.getItem("cont.project")}catch(e){PJ=new URLSearchParams(location.search).get("project")}
const U=u=>PJ?u+(u.includes("?")?"&":"?")+"project="+encodeURIComponent(PJ):u;
const R=ConT.result,num=R.num,badge=R.badge,sbadge=R.sbadge;
let PHYS="";
const physUrl=r=>PHYS&&r.project?PHYS+"/?project="+encodeURIComponent(r.project)+"&result="+encodeURIComponent(r.id):null;     // 보 결과만, 프로젝트·결과 ID만 담아 Physics 작업 화면을 연다
const item=r=>Object.assign(R.item(r),{open:r.kind==="structure"&&r.structure_kind==="beam"&&physUrl(r)?physUrl(r):r.kind==="scene"||r.kind==="structure"?"/physics?result="+encodeURIComponent(r.id)+(r.project?"&project="+encodeURIComponent(r.project):""):null});     // 같은 결과 ID를 Physics에서 연다     // 같은 결과 ID를 Physics에서 연다
function near(){return log.scrollHeight-log.scrollTop-log.clientHeight<80}
function add(cls,txt){const d=document.createElement("div");d.className="m "+cls;const i=txt.indexOf("\n\n상세: ");if(i>0&&/(^| )a( |$)/.test(cls)){d.textContent=txt.slice(0,i);const x=document.createElement("details");x.className="det";const s=document.createElement("summary");s.textContent="반영 조건·가정";const p=document.createElement("div");p.textContent=txt.slice(i+6);x.append(s,p);d.appendChild(x)}else d.textContent=txt;log.appendChild(d);return d}
const EXAMPLES=[["열 전달 설명","뜨거운 컵이 식는 이유를 쉽게 설명해줘."],["관 단면","가운데가 좁은 관을 단면으로 보여줘."],["컵 단면","컵을 단면으로 보여줘. 높이 90mm, 지름 80mm."],["보 단면","양 끝이 받쳐진 강재 보를 단면으로 보여줘."],["선반 만들기","길이 600mm 선반에 800N을 올려줘."],["선반 수정","선반 깊이를 14mm로 바꿔줘."]];
function emptyState(){const d=document.createElement("div");d.className="empty";const h=document.createElement("b");h.textContent="무엇을 함께 살펴볼까요?";d.appendChild(h);
 const p=document.createElement("p");p.textContent="아래 입력칸에 질문을 쓰세요. 자료는 ＋, 이미지·결과·Physics는 ⋯ 메뉴에서 찾을 수 있습니다.";d.appendChild(p);
 const x=document.createElement("details");x.className="exm";const sm=document.createElement("summary");sm.textContent="예시 질문";x.appendChild(sm);
 const w=document.createElement("div");w.className="ex";for(const [k,t] of EXAMPLES){const b=document.createElement("button");b.type="button";b.textContent=k;b.title=t;b.onclick=()=>{const i=$("t");i.value=t;i.focus()};w.appendChild(b)}x.appendChild(w);d.appendChild(x);
 return d}
function verState(r,list){if(!r.target_id)return"";const newer=list.some(x=>x.kind==="structure"&&x.target_id===r.target_id&&x.version>r.version);
 if(newer)return'<span class="vs old">이전 버전 · 더 새 version이 있음</span>';return r.version>1?'<span class="vs">최신 version</span>':""}
function card(r,list){const sc=r.kind==="scene",st=r.kind==="structure",b=document.createElement("button");b.type="button";b.className="rc";b.dataset.rid=r.id;b.dataset.k=st?(r.structure_kind==="beam"?"beam":"structure"):sc?"scene":"image";b.setAttribute("aria-pressed","false");b.setAttribute("aria-label",(st?"구조 단면 ":sc?"장면 ":"이미지 ")+num(r.id)+" 크게 보기");
 const src=R.thumb(r);
 b.innerHTML='<img loading="lazy" decoding="async" alt="" src="'+src+'"><span class="cap">'+(st?R.stbadge(r):sc?sbadge(r):badge(r))+'<span>'+(st?esc(r.name)+(r.version>1?" · v"+r.version:""):sc?"장면 "+esc(num(r.id))+" · "+esc(r.name):"이미지 "+esc(num(r.id))+" · "+esc(r.model))+'</span>'+(st?verState(r,list):"")+'<span class="go">'+(st?"크게 보기":sc?"크게 보기 · 돌려보기·4D 재생":"크게 보기")+'</span></span>';
 try{b.dataset.nm=item(r).title}catch(e){}   // 선택 칩에 쓸 이름(뷰어 제목과 같다)
 b.onclick=()=>ConT.viewer.open(list.map(item),list.indexOf(r),b);return b}
const PH={llm:"답하는 중",model_prep:"모델 준비 중",generating:"이미지 생성 중",saving:"결과 저장 중"};
let poll=null,lastJobs=[],pending=null;
function statusText(j){if(j.status==="queued")return"순서를 기다리는 중"+(j.ahead?"(앞에 "+j.ahead+"건)":"");
 if(j.status==="cancel_requested")return j.cancel_mode==="interrupt"?"취소 요청됨 · 생성을 멈추는 중":"취소 요청됨 · 현재 계산 종료 대기";
 const el=j.started?Math.max(0,Math.round(Date.now()/1000-j.started)):0;
 return(PH[j.phase]||"처리 중")+(j.phase==="generating"?" · 다른 결과를 보면서 기다릴 수 있어요.":"")+(el>5?" · "+el+"초 경과":"")+(el>20&&!j.phase?" · 모델을 처음 준비하면 1분 넘게 걸릴 수 있어요. 기다리지 않으려면 취소할 수 있습니다.":"")}
function jobLine(j){const d=document.createElement("div");d.className="m a st";d.dataset.job=j.job_id;d.setAttribute("role","status");
 d.appendChild(document.createTextNode(statusText(j)+"　"));
 if(j.status!=="cancel_requested"){const c=document.createElement("button");c.type="button";c.textContent="취소";c.onclick=()=>cancel(j.job_id);d.appendChild(c)}return d}
function paint(s){const keep=near(),top=log.scrollTop;log.textContent="";total=s.results_total||s.images_total||0;$("gn").textContent=total?"("+total+")":"";
 const pid=s.project.id;PHYS=s.physics_url||"";
 $("h1").textContent=s.project.name;try{sessionStorage.setItem("cont.project_name",s.project.name)}catch(e){}
 const act=((s.jobs&&s.jobs.active)||[]).filter(j=>(j.project||s.projects[0].id)===pid);lastJobs=act;PJ=pid;try{sessionStorage.setItem("cont.project",pid)}catch(e){}try{const u=new URL(location.href);if(u.searchParams.get("project")!==pid){u.searchParams.set("project",pid);history.replaceState(null,"",u.pathname+u.search+u.hash)}}catch(e){}   // 프로젝트를 바꾸면 주소도 바꿔, 새로고침이 열려 있던 프로젝트로 돌아오게 한다
 $("pn").textContent=s.points_total?"("+s.points_total+")":"";{const lt=s.turns[s.turns.length-1],bad=lt&&lt.data&&lt.data.save_failed,c=$("cur");c.classList.toggle("warn",!!bad);c.textContent=bad?"저장 실패(대화 기록) · 결과 파일은 저장됨 · "+s.project.name:"저장됨(서버 확인 "+new Date().toTimeString().slice(0,5)+") · "+s.project.name}
 if(CTX.pid!==pid){CTX.pid=pid;CTX.text="";}$("ctx").hidden=!CTX.text;$("ctxt").textContent=CTX.text;
 const hk=pid+":"+s.points_total;if(hk!==HK){HK=hk;hist()}const br=$("brn");br.hidden=!s.branched;br.textContent=s.branched?"이 대화 흐름 밖에 다른 갈래 "+s.other_turns+"턴이 저장되어 있습니다. '검토 기록'에서 이어서 검토로 오갈 수 있고, 어느 쪽도 지워지지 않습니다.":"";
 const sel=$("pj");if(sel.dataset.n!==String(s.projects.length)||sel.value!==pid){sel.textContent="";for(const p of s.projects){const o=document.createElement("option");o.value=p.id;o.textContent=s.projects.filter(q=>q.name===p.name).length>1?p.name+" ("+p.id+")":p.name;sel.appendChild(o)}sel.value=pid;sel.dataset.n=String(s.projects.length)}
 const empty=!s.turns.length&&!act.length;document.querySelector("main").classList.toggle("is-empty",empty);if(empty){log.innerHTML="";log.appendChild(emptyState())}
 const imgs=s.turns.filter(t=>t.kind==="image"||t.kind==="scene"||t.kind==="structure").map(t=>Object.assign({project:pid,version:1,parent:null},t.kind==="scene"?t.data.scene:t.kind==="structure"?t.data.structure:Object.assign({kind:"image"},t.data.image)));
 if(s.turns_more)add("a","(이전 대화 "+(s.turns_total-s.turns.length)+"턴은 저장되어 있으며 이 화면에는 최근 "+s.turns.length+"턴만 보입니다.)");
 SEEN={};for(const r of imgs)if(r.kind==="structure"&&r.target_id)SEEN[r.target_id]=r.version;const lastTurn=s.turns[s.turns.length-1];
 {const k=imgs.filter(r=>r.kind==="structure"&&r.structure_kind==="beam").map(r=>r.id).join(",");if(load.beams!==undefined&&load.beams!==k&&!$("phl").hidden)physList();load.beams=k}   /* 펼쳐 둔 보 목록은 보가 생기거나 바뀌면 다시 읽는다(예전의 빈 안내가 남지 않게) */
 EXLAST=s.turns.length?s.turns[s.turns.length-1].kind:"";
 for(const t of s.turns){if(t.text)add("u",t.text);{const dc=t.data&&t.data.draft_context;if(dc&&dc.length)add("u ref","참조한 자료: "+dc.map(c=>(c.name||c.id)+(c.kind==="material"?(c.read?" (내용 전달"+(c.truncated?", 일부":"")+")":" (본문 미전달)"):"")).join(" · "))}const d=add("a"+(t.kind==="refused"?" refused":""),t.reply);
  if(t===lastTurn&&t.data&&Array.isArray(t.data.choices)&&!act.length){const bx=document.createElement("div");bx.className="chs";for(const c of t.data.choices){const b=document.createElement("button");b.type="button";b.textContent=c.label;b.onclick=()=>send(c.text,c.resolve?{resolve:c.resolve}:null);bx.appendChild(b)}d.appendChild(bx)}if(t.kind==="image")d.appendChild(card(imgs.find(x=>x.id===t.data.image.id),imgs));else if(t.kind==="scene")d.appendChild(card(imgs.find(x=>x.id===t.data.scene.id),imgs));else if(t.kind==="structure"){const sr=imgs.find(x=>x.id===t.data.structure.id);d.appendChild(card(sr,imgs));const pu=sr&&sr.structure_kind==="beam"&&physUrl(sr);if(pu){const a=document.createElement("a");a.className="nextact";a.href=pu;a.dataset.rid=sr.id;a.textContent="Physics에서 조건 설정";d.appendChild(a)}}}/* 보 결과의 다음 행동 하나: 같은 탭에서 이 결과로 Physics를 연다(확인 전에는 계산하지 않는다) */
 for(const j of act){add("u",j.text);log.appendChild(jobLine(j))}
 if(keep||pending){log.scrollTop=log.scrollHeight;pending=null}else log.scrollTop=top;
 $("caps").innerHTML=s.capabilities.map(c=>'<div class="cap1"><b>'+esc(c.name)+'</b><span class="st '+(c.state==="연결됨"?"on":"")+'">'+esc(c.state)+'</span><small>'+esc(c.note)+'</small></div>').join("");
 const rec=((s.jobs&&s.jobs.recent)||[]).slice().reverse();
 $("env").innerHTML=esc("배포: "+s.build+" · LLM: "+(s.llm||"연결 안 됨")+(s.saved?" · 대화 기록 저장됨":" · 저장 안 함")+" · 대기열 최대 "+((s.jobs||{}).queue_max||"-")+"건 · 같은 요청 ID 중복 방지는 최근 "+((s.jobs||{}).keep_jobs||"-")+"건 기록 안에서만")
  +(rec.length?'<div class="jl"><b>최근 작업</b>'+rec.map(j=>'<div>'+esc(j.job_id+" · "+j.status+(j.error?" · "+j.error:"")+(j.notes&&j.notes.length?" · "+j.notes.join(" / "):""))+'</div>').join("")+'</div>':"")
  +((s.jobs||{}).persist_error?'<div class="jl">작업 기록 저장 실패: '+esc(s.jobs.persist_error)+'</div>':"");
 if(act.length&&!poll)poll=setInterval(load,1000);if(!act.length&&poll){clearInterval(poll);poll=null}}
try{const sy=new URLSearchParams(location.search).get("say");if(sy){$("t").value=sy}}catch(e){}
async function physList(){const box=$("phl");box.textContent="";let all;
 try{all=(await (await fetch(U("/api/results?limit=100"))).json()).results}catch(e){box.textContent="결과 목록을 불러오지 못했습니다.";return}
 const best={};for(const r of all)if(r.kind==="structure"&&r.structure_kind==="beam"&&r.target_id&&(!best[r.target_id]||best[r.target_id].version<r.version))best[r.target_id]=r;
 const list=Object.values(best);
 if(!list.length){const p=document.createElement("p");p.textContent="이 프로젝트에는 아직 보 구조가 없습니다. 대화로 보를 만들면 여기서 열 수 있습니다.";box.appendChild(p);return}
 for(const r of list){const lab=r.name+" · "+r.target_id+" · v"+r.version;const u=physUrl(r);let e;
  if(u){e=document.createElement("a");e.href=u;e.textContent=lab+" 열기"}/* 같은 탭에서 연다. 새 탭이 필요하면 브라우저의 새 탭 열기를 쓴다 */else{e=document.createElement("span");e.className="t";e.textContent=lab+" · Physics 작업 화면 주소가 정해지지 않았습니다"}box.appendChild(e)}
 const p=document.createElement("p");p.textContent="주소에는 프로젝트와 결과 ID만 담깁니다. 이 탭에서 Physics로 이동하면 Studio가 읽은 값이 표로 나타나고, 내가 확인한 값만 Physics가 이어 받습니다(확인 전에는 계산하지 않습니다).";box.appendChild(p)}
$("phb").onclick=()=>{const box=$("phl"),open=box.hidden;box.hidden=!open;$("phb").setAttribute("aria-expanded",String(open));if(open)physList()};
async function aiStat(){const el=$("ai");if(!el)return;try{const r=await fetch("/api/ai/status");if(!r.ok){el.hidden=true;return}const a=await r.json();let t="",bad=false;
  if(a.state==="unreachable"){t="대화 AI와 연결되지 않았습니다. 지금은 새 대화를 보낼 수 없고, 입력한 문장은 그대로 남습니다. 로그인·프로젝트·저장된 결과 보기는 계속 쓸 수 있습니다. 연결이 돌아오면 이 안내가 사라집니다.";bad=true}
  else if(a.state==="model_missing"){t="대화 AI 서비스는 응답하지만 선택한 모델("+(a.model||"")+")이 목록에 없습니다. 새 대화는 막혀 있고 입력한 문장은 남습니다. 모델이 준비되면 이 안내가 사라집니다.";bad=true}
  else if(a.state==="test_mode")t="테스트 모드 응답입니다(실제 AI 연결이 아님).";
  else if(a.image&&a.image.state==="unreachable")t="이미지 생성 서비스와 연결되지 않았습니다. 이미지 요청은 접수되지 않으며 다른 그림으로 대신하지 않습니다. 대화와 계산은 계속 쓸 수 있습니다.";
  else if(a.jobs_active>0&&a.queue_max)t="처리 중인 요청이 "+a.jobs_active+"건 있습니다. 새 요청은 순서를 기다리며, 대기는 최대 "+a.queue_max+"건까지 받습니다.";
  el.textContent=t;el.className="aistat"+(bad?" bad":"");el.hidden=!t;$("b").disabled=bad;aiLater(bad)}catch(e){}}
let aiT=null;function aiLater(bad){if(aiT){clearTimeout(aiT);aiT=null}if(bad)aiT=setTimeout(aiStat,15000)}    // 연결이 없을 때만 15초 뒤 다시 확인한다(정상이면 타이머 없음)
addEventListener("focus",()=>aiStat());document.addEventListener("visibilitychange",()=>{if(!document.hidden)aiStat()});aiStat();
async function load(){try{paint(await (await fetch(U("/api/state"))).json())}catch(e){}}
function rid(){const a=new Uint8Array(12);crypto.getRandomValues(a);return"req-"+Array.from(a,x=>x.toString(16).padStart(2,"0")).join("")}
async function post(body,tries){for(let i=0;i<tries;i++){try{return await fetch("/api/turn",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(Object.assign({project:PJ},body))})}catch(e){await new Promise(r=>setTimeout(r,800))}}return null}
async function cancel(id){try{paint((await (await fetch("/api/job/"+id+"/cancel",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"})).json()))}catch(e){}}
let SEEN={},HK="",CTX={pid:null,text:""},HP=[];
(function(){const sh=document.querySelector(".shell"),sb=$("sb");let closed=innerWidth<=760;try{const v=localStorage.getItem("cont.side");if(v!==null)closed=v==="0"}catch(e){}if(innerWidth<=760)closed=true;   // 좁은 화면에서는 저장된 값과 관계없이 닫힌 채로 시작(대화가 가려지지 않게)
 function set(c){closed=c;sh.classList.toggle("closed",c);sb.setAttribute("aria-expanded",String(!c));try{localStorage.setItem("cont.side",c?"0":"1")}catch(e){}}set(closed);sb.onclick=()=>set(!closed);$("sbx").onclick=()=>{set(true);sb.focus()};window.__closeSide=()=>{if(innerWidth<=760)set(true)}})();
const MAXT=2000,clen=s=>[...s].length;
function tcount(){const n=clen($("t").value.trim()),e=$("tcount");if(n<=MAXT*0.8){e.hidden=true;e.textContent="";return}e.hidden=false;e.textContent=n>MAXT?"질문이 너무 깁니다("+n+"자 / 최대 "+MAXT+"자). 줄여야 보낼 수 있습니다. 입력한 내용은 그대로 있습니다.":n+"자 / 최대 "+MAXT+"자"}
function draftOtherProject(){if(!DRAFT||DRAFT.pj===PJ)return false;const box=$("dref");box.hidden=false;box.textContent="이 질문에는 다른 프로젝트("+DRAFT.pj+")의 자료가 연결되어 있어 보내지 않았습니다. 입력한 내용은 그대로 있습니다. ";
 const a=document.createElement("button");a.type="button";a.textContent="원래 프로젝트로 돌아가기";a.onclick=()=>{$("pj").value=DRAFT.pj;$("pj").onchange()};
 const b=document.createElement("button");b.type="button";b.textContent="자료 없이 이 프로젝트에 보내기";b.onclick=()=>{DRAFT=null;draftChip();send()};box.appendChild(a);box.appendChild(b);return true}
async function send(over,extra){if(busy)return;const v=(over||$("t").value).trim();if(!v)return;if(clen(v)>MAXT){tcount();return}if(draftOtherProject())return;busy=true;
 if(!DRAFT&&MSEL.size&&!(await matDraft(v))){busy=false;return}
 if(DRAFT&&!(await draftRecheck())){busy=false;return}
 if(DRAFT){extra=Object.assign({draft_id:DRAFT.draft_id},extra||{})}
 if(SEL&&/^str-/.test(SEL))extra=Object.assign({selected:SEL},extra||{});          // 화면에서 고른 결과: 후속 요청의 '방금 만든 것'이 가리킬 대상
 const id=rid();pending=true;
 try{const r=await post(Object.assign({text:v,request_id:id,seen:SEEN},extra||{}),3);                         // 응답을 잃으면 같은 요청 ID로 다시 보내므로 두 번 만들어지지 않는다
  if(!r){add("a refused","서버에 연결하지 못했습니다. 작업이 등록됐는지 상태를 다시 확인합니다.");await load()}
  else{const j=await r.json();if(!r.ok){add("a refused",j.error||"요청을 처리하지 못했습니다");if(j.code==="ai_unavailable")aiStat()}else{if(!over)$("t").value="";if(DRAFT){try{const u=new URL(location.href);u.searchParams.delete("draft");history.replaceState(null,"",u.pathname+u.search+u.hash)}catch(e){}}if(DRAFT&&DRAFT.refs&&DRAFT.refs.some(r=>r.kind==="material")){MSEL.clear();matSaveSel();matCount();matPaint()}DRAFT=null;draftChip();paint(j)}}}
 catch(e){add("a refused","요청을 처리하지 못했습니다")}
 busy=false;$("t").focus()}
async function galMore(reset){if(reset){galItems=[];galOff=0;$("galg").textContent=""}
 const j=await (await fetch(U("/api/results?offset="+galOff+"&limit=24"))).json();galOff+=j.results.length;
 for(const r of j.results){galItems.push(r);const sc=r.kind==="scene",st=r.kind==="structure",b=document.createElement("button");b.type="button";b.setAttribute("aria-label",(st?"구조 단면 ":sc?"장면 ":"이미지 ")+num(r.id)+" 크게 보기");
  b.innerHTML='<img loading="lazy" decoding="async" alt="" src="'+R.thumb(r)+'"><span>'+(st?esc(r.name)+" ":sc?"장면 ":"이미지 ")+(st?"":esc(num(r.id)))+(r.version>1?" v"+r.version:"")+' '+(st?R.stbadge(r):sc?sbadge(r):badge(r))+(r.status&&r.status!=="ok"&&r.status!=="unsaved"?' <span class="badge fake">'+(r.status==="missing"?"파일 없음":"파일이 바뀜")+'</span>':"")+(r.recovered?' <span class="badge">복구됨</span>':"")+'</span>';
  b.onclick=()=>ConT.viewer.open(galItems.map(item),galItems.indexOf(r),b);$("galg").appendChild(b)}
 $("galn").textContent=j.total?(galOff+" / "+j.total+"건"):"아직 만든 결과가 없습니다";$("galm").hidden=galOff>=j.total;if(reset)calcRes()}
const CK={ok:"",missing:"파일 없음",tampered:"저장 기록이 바뀜",hash_mismatch:"저장 기록이 바뀜",unreadable:"읽을 수 없음",failed:"실패",cancelled:"취소됨",interrupted:"중단됨"};
async function calcRes(){const box=$("galc");box.textContent="";let j;try{j=await (await fetch(U("/api/results/all?kinds=s8_run,pin,physics_pin&limit=50"))).json()}catch(e){return}
 if(!j.results||!j.results.length)return;const h=document.createElement("h3");h.textContent="계산·고정 결과";box.appendChild(h);
 for(const r of j.results){const row=document.createElement("div");row.className="calcrow";const lab=document.createElement("span");lab.textContent=r.kind_label+" · "+r.title+(CK[r.status]?" · "+CK[r.status]:(CK[r.status]===undefined&&r.status!=="ok"?" · "+r.status:""));row.appendChild(lab);
  if(r.open){const b=document.createElement(r.kind==="pin"||r.kind==="physics_pin"?"a":"button");
   if(r.kind==="physics_pin"){b.href="/fab/pin/"+encodeURIComponent(r.ref.id)+(PJ?"?project="+encodeURIComponent(PJ):"");b.textContent="고정 결과 열기"}
   else if(r.kind==="pin"){b.href="/fab/pin/"+encodeURIComponent(r.ref.id)+(PJ?"?project="+encodeURIComponent(PJ):"");b.textContent="고정 결과 열기"}
   else{b.type="button";b.textContent="열전도 계산에서 열기";b.onclick=()=>{ConT.modal.close($("gal"));window.__s8open&&window.__s8open(r.ref.id)}}row.appendChild(b)}
  box.appendChild(row)}}
$("f").addEventListener("submit",e=>{e.preventDefault();send()});
$("t").addEventListener("input",tcount);$("t").addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();send()}});
$("gb").onclick=async e=>{await galMore(true);ConT.modal.open($("gal"),e.currentTarget)};$("galm").onclick=()=>galMore(false);$("galx").onclick=()=>ConT.modal.close($("gal"));
$("ib").onclick=e=>ConT.modal.open($("inf"),e.currentTarget);$("infx").onclick=()=>ConT.modal.close($("inf"));
for(const id of ["gal","inf"])$(id).addEventListener("mousedown",e=>{if(e.target===$(id))ConT.modal.close($(id))});
$("pj").onchange=()=>{PJ=$("pj").value;try{sessionStorage.setItem("cont.project",PJ)}catch(e){}load();if(window.__closeSide)window.__closeSide()};

let DRAFT=null;
async function draftLoad(){const qs=new URLSearchParams(location.search),di=qs.get("draft");if(!di)return;const box=$("dref"),pj0=PJ;
 try{const r=await fetch("/api/draft/"+encodeURIComponent(di)+(PJ?"?project="+encodeURIComponent(PJ):""));const j=await r.json();
  if(PJ!==pj0)return;                                                                   // 읽는 동안 프로젝트를 바꿨으면 이 응답은 지금 프로젝트의 입력·문맥에 쓰지 않는다
  if(!r.ok){box.hidden=false;box.textContent=(j.error||"초안을 열지 못했습니다")+" · 질문 내용은 직접 입력해 주세요";return}
  j.pj=pj0;DRAFT=j;if($("t").value.trim()&&$("t").value!==j.text){box.hidden=false;box.textContent="작성 중인 질문이 있어 초안의 질문을 입력칸에 넣지 않았습니다. 초안의 연결 자료 "+j.refs.length+"건은 그대로 연결되어 있습니다.";return}
  $("t").value=j.text;tcount();$("t").focus();draftChip()}catch(e){box.hidden=false;box.textContent="초안을 열지 못했습니다. 질문 내용은 직접 입력해 주세요"}}
function draftChip(){const box=$("dref");if(!DRAFT){box.hidden=true;return}const bad=DRAFT.refs.filter(r=>r.status!=="ok");
 box.hidden=false;box.textContent=DRAFT.refs.length?("연결된 자료 "+DRAFT.refs.length+"건: "+DRAFT.refs.map(r=>((MATS.find(m=>m.id===r.id)||{}).name||r.id)+(r.status==="ok"?"":" ("+(r.status==="missing"?"없어짐":(r.status==="ambiguous"?"종류 불분명":"바뀜"))+")")).join(", ")+(bad.length?" · 확인되지 않는 자료가 있어 보내기 전에 FAB에서 다시 골라 주세요":" · 보내기를 누르기 전에는 모델을 호출하지 않습니다")):"이전 화면에서 가져온 질문 초안입니다. 보내기를 누르기 전에는 모델을 호출하지 않습니다."}
function draftBlocked(msg){const box=$("dref");box.hidden=false;box.textContent=msg+" 입력한 질문과 연결 자료는 그대로 있습니다. ";
 const a=document.createElement("button");a.type="button";a.textContent="다시 확인해서 보내기";a.onclick=()=>send();
 const b=document.createElement("button");b.type="button";b.textContent="자료 없이 보내기";b.onclick=()=>{DRAFT=null;draftChip();send()};box.appendChild(a);box.appendChild(b)}
async function draftRecheck(){if(!DRAFT)return true;const pj0=PJ,d0=DRAFT;try{const r=await fetch("/api/draft/"+encodeURIComponent(DRAFT.draft_id)+(PJ?"?project="+encodeURIComponent(PJ):""));const j=await r.json();
 if(PJ!==pj0||DRAFT!==d0)return false;                                               // 확인하는 동안 프로젝트나 초안이 바뀌었으면 이 응답은 쓰지 않고 보내지도 않는다
 if(!r.ok){draftBlocked((j.error||"초안의 자료를 확인하지 못했습니다.")+" 자료를 지우지 않았고 보내지도 않았습니다.");return false}      // 자료를 몰래 떼어 일반 질문으로 보내지 않는다
 j.pj=d0.pj;DRAFT=j;draftChip();if(!j.sendable){draftBlocked("연결된 자료 중 확인되지 않는 것이 있어 보내지 않았습니다.");return false}return true}catch(e){if(PJ===pj0)draftBlocked("초안의 자료를 확인하지 못했습니다(연결 문제). 보내지 않았습니다.");return false}}
async function openWanted(){const w=new URLSearchParams(location.search).get("result");if(!w||!/^(img|scn|str)-[0-9]{3,}-[0-9a-f]{12}$/.test(w))return;const pj0=PJ;
 try{const r=await fetch(U("/api/result/"+w));                                          // 목록을 쪽마다 넘기지 않고 ID로 바로 조회한다(읽기 전용)
  if(PJ!==pj0)return;                                                                   // 읽는 동안 프로젝트를 바꿨으면 이 응답은 지금 프로젝트의 화면에 쓰지 않는다
  if(!r.ok){add("a refused","열려는 결과 "+w+"를 이 프로젝트에서 찾지 못했습니다");return}
  const x=await r.json();if(PJ!==pj0)return;if(x.latest===undefined)x.latest=true;ConT.viewer.open([item(x)],0,document.activeElement)}catch(e){add("a refused","결과를 열지 못했습니다")}}
let SEL=null,SELNAME="",knownLast=null,pjSeen=null,matPj=null;
const selKey=()=>"cont.sel."+PJ;
function selSave(v){try{if(v)sessionStorage.setItem(selKey(),JSON.stringify(v));else sessionStorage.setItem(selKey(),"")}catch(e){}}
function selLoad(){try{const t=sessionStorage.getItem(selKey());if(t===null)return undefined;return t?JSON.parse(t):null}catch(e){return undefined}}
/* 상황별 예시 질문: 선택한 결과·자료·마지막 답으로 고른다(모델·서버 호출 없음). 누르면 입력칸만 채운다 */
let EXQ=null,EXLAST="";
function exq(){if(!EXQ){if(!window.ContExamples||!$("exq"))return;EXQ=ContExamples.mount($("exq"),$("t"))}
 const b=SEL?[...document.querySelectorAll("#log button.rc")].find(x=>x.dataset.rid===SEL):null,k=b?b.dataset.k:"";
 EXQ.set(k==="beam"?"studio.beam":k==="structure"?"studio.structure":k==="image"?"studio.image":EXLAST==="refused"?"studio.blocked":(typeof MATS!=="undefined"&&MATS.length)?"studio.materials":"studio.empty")}
function selChip(){exq();const c=$("selc");document.querySelectorAll("#log button.rc").forEach(b=>b.setAttribute("aria-pressed",String(!!SEL&&b.dataset.rid===SEL)));
 if(!SEL){c.hidden=true;return}c.hidden=false;c.textContent="선택한 결과: "+SELNAME+" ✕";c.title="후속 요청이 이 결과를 가리킵니다. 누르면 선택을 해제합니다(결과는 지워지지 않습니다)";c.setAttribute("aria-label",c.title)}
function setSel(rid,name){SEL=rid||null;SELNAME=rid?(name||rid):"";selSave(rid?{rid:SEL,name:SELNAME}:null);selChip()}
function cardName(b){return b.dataset.nm||b.dataset.rid}
function autoPick(){const rcs=[...document.querySelectorAll("#log button.rc")];if(PJ!==pjSeen){pjSeen=PJ;knownLast=null;SEL=null;SELNAME="";if(ConT.viewer.docked)ConT.viewer.empty();selChip()}
 if(!rcs.length)return;const last=rcs[rcs.length-1],id=last.dataset.rid;
 if(knownLast===null){knownLast=id;const st=selLoad();                          // 새로고침: 마지막 결과가 아니라 마지막에 '선택한' 결과(또는 선택 없음)를 복원한다
  if(st===null)return;                                                          // 사용자가 선택을 해제했었음 → 선택 없음 유지
  const want=st&&rcs.find(b=>b.dataset.rid===st.rid)||(st?null:last);
  if(want){if(ConT.viewer.docked)want.click();else setSel(want.dataset.rid,st&&st.name||cardName(want))}return}
 if(id!==knownLast){knownLast=id;if(ConT.viewer.docked)last.click();else setSel(id,cardName(last))}selChip()}
(function(){const mp=$("matplus"),mt=$("mat");if(mp&&mt)mp.onclick=()=>{mt.open=!mt.open;mp.setAttribute("aria-expanded",String(mt.open))};   // 자료 추가는 입력줄 옆 ＋
 const eo=$("exo"),eq=$("exq");if(eo&&eq)eo.onclick=()=>{const on=!eq.classList.contains("open");eq.classList.toggle("open",on);eo.setAttribute("aria-pressed",String(on))};   // 예시는 빈 대화이거나 사용자가 열었을 때만
 const mm=$("mm");if(mm)mm.addEventListener("click",e=>{const b=e.target.closest&&e.target.closest("button");if(b&&b.id!=="x"&&b.id!=="exo")setTimeout(()=>{mm.open=false},0)})})();
(function(){const mq=matchMedia("(min-width:1000px)"),v=$("vw"),sh=document.querySelector(".shell");
 function apply(){const on=mq.matches;ConT.viewer.docked=on;v.classList.toggle("dock",on);
  if(on){if(v.parentNode!==sh){sh.appendChild(v);let pref=null;try{pref=localStorage.getItem("cont.side")}catch(e){}if(pref===null)sh.classList.add("closed")}if(!ConT.viewer.current())ConT.viewer.empty();else v.hidden=false}
  else{if(v.parentNode!==document.body)document.body.appendChild(v);v.hidden=true;v.classList.remove("empty")}}
 mq.addEventListener("change",apply);apply();
 ConT.viewer.onselect=(it)=>{if(it&&it.rid&&/^str-/.test(it.rid))setSel(it.rid,it.title||it.rid);else if(it&&it.rid)setSel(null)};   // 구조 결과만 후속 요청의 대상이 된다
 ConT.viewer.onclear=()=>setSel(null);
 $("selc").onclick=()=>{setSel(null);if(ConT.viewer.docked)ConT.viewer.empty();else{const w=$("vw");if(!w.hidden)ConT.modal.close(w)}};
 const p0=paint;paint=function(s){p0(s);autoPick();if(matPj!==PJ){matPj=PJ;matLoad()}}})();

let MATS=[],MSEL=new Set(),MFMT=null;
const matKey=()=>"cont.msel."+PJ,matQ=()=>PJ?"?project="+encodeURIComponent(PJ):"";
function matSaveSel(){try{sessionStorage.setItem(matKey(),JSON.stringify([...MSEL]))}catch(e){}}
function matCount(){const k=[...MSEL].filter(i=>MATS.some(m=>m.id===i)).length;$("matn").textContent=MATS.length?"("+MATS.length+"건"+(k?" · 질문에 연결 "+k:"")+")":""}
function matSt(t,bad){const e=$("matst");e.textContent=t;e.className=bad?"bad":""}
function matFmtText(){if(!MFMT)return;const f=MFMT;$("matfmt").textContent="지원: 텍스트 "+f.text.ext.join("·")+"(내용을 질문에 전달, 최대 "+Math.round(f.text.max_bytes/1024)+"KB) · 이미지 "+f.image.ext.join("·")+"(보관·질문 연결만, 이미지 내용은 아직 모델에 전달되지 않음, 최대 "+Math.round(f.image.max_bytes/1048576)+"MB) · 미지원: "+f.unsupported.ext.join("·")}
function matPaint(){const ul=$("matl");ul.textContent="";for(const m of MATS){const li=document.createElement("li"),lb=document.createElement("label"),cb=document.createElement("input");cb.type="checkbox";cb.checked=MSEL.has(m.id);cb.setAttribute("aria-label","질문에 연결: "+m.name);
  cb.onchange=()=>{if(cb.checked)MSEL.add(m.id);else MSEL.delete(m.id);matSaveSel();matCount()};lb.appendChild(cb);
  if(m.kind==="image"){const im=document.createElement("img");im.alt="";im.loading="lazy";im.src="/api/material/"+m.id+"/file"+matQ();lb.appendChild(im)}
  const nm=document.createElement("span");nm.className="nm";nm.textContent=m.name;nm.title=m.name;lb.appendChild(nm);li.appendChild(lb);
  const st=document.createElement("span");st.className="st";st.textContent=m.state;li.appendChild(st);ul.appendChild(li)}
 matCount();matFmtText();exq()}
async function matLoad(){const pj0=PJ;try{const r=await fetch("/api/materials"+matQ());const j=await r.json();if(PJ!==pj0)return;if(!r.ok){matSt(j.error||"자료 목록을 읽지 못했습니다",true);return}
  MATS=j.materials;MFMT=j.formats;let saved=[];try{saved=JSON.parse(sessionStorage.getItem(matKey())||"[]")}catch(e){}MSEL=new Set(saved.filter(i=>MATS.some(m=>m.id===i)));matPaint();if(DRAFT&&DRAFT.pj===PJ)draftChip()}catch(e){if(PJ===pj0)matSt("자료 목록을 읽지 못했습니다. 잠시 뒤 다시 열어 주세요",true)}}
async function matUpload(files){const pj0=PJ;for(const f of files){
  if(f.size>5*1048576){matSt(f.name+": 5MB를 넘어 올리지 않았습니다",true);continue}
  matSt("올리는 중: "+f.name);
  try{const r=await fetch("/api/material?name="+encodeURIComponent(f.name)+(PJ?"&project="+encodeURIComponent(PJ):""),{method:"POST",headers:{"Content-Type":"application/octet-stream"},body:f});let j={};try{j=await r.json()}catch(e){}
   if(PJ!==pj0)return;
   if(!r.ok){matSt(f.name+": "+(j.error||"올리지 못했습니다")+" (다시 올려 보세요)",true);continue}      // 서버가 저장을 확인해 준 것만 목록에 올린다
   MSEL.add(j.material.id);matSaveSel();await matLoad();matSt(j.created?"저장됨(서버 확인): "+f.name:"이미 올려 둔 자료입니다: "+f.name)}catch(e){matSt(f.name+": 서버에 연결하지 못해 올리지 못했습니다. 파일은 그대로 있으니 다시 올려 보세요",true)}}}
$("matf").onchange=async e=>{const fs=[...e.target.files];e.target.value="";if(fs.length){$("mat").open=true;await matUpload(fs)}};
for(const ev of ["dragover","dragenter"])$("comp").addEventListener(ev,e=>{if(e.dataTransfer&&[...e.dataTransfer.types].includes("Files")){e.preventDefault();$("comp").classList.add("comp-drop")}});
for(const ev of ["dragleave","drop"])$("comp").addEventListener(ev,()=>$("comp").classList.remove("comp-drop"));
$("comp").addEventListener("drop",async e=>{if(e.dataTransfer&&e.dataTransfer.files.length){e.preventDefault();$("mat").open=true;await matUpload([...e.dataTransfer.files])}});
// 질문에 연결한 자료로 초안을 만든다(서버가 이 프로젝트의 자료인지 확인). 실패하면 보내지 않고 질문·선택한 자료를 그대로 둔다
async function matDraft(v){const ids=[...MSEL].filter(i=>MATS.some(m=>m.id===i));if(!ids.length)return true;const pj0=PJ;
 try{const r=await fetch("/api/draft",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({project:PJ,text:v,refs:ids.map(i=>({kind:"material",id:i}))})});const j=await r.json();
  if(PJ!==pj0)return false;
  if(!r.ok){matBlocked((j.error||"자료를 연결하지 못했습니다")+".");return false}
  j.pj=pj0;DRAFT=j;return true}catch(e){if(PJ===pj0)matBlocked("서버에 연결하지 못해 자료를 연결하지 못했습니다.");return false}}
function matBlocked(msg){const box=$("dref");box.hidden=false;box.textContent=msg+" 보내지 않았습니다. 입력한 질문과 선택한 자료는 그대로 있습니다. ";
 const a=document.createElement("button");a.type="button";a.textContent="다시 보내기";a.onclick=()=>send();const b=document.createElement("button");b.type="button";b.textContent="자료 없이 보내기";b.onclick=()=>{MSEL.clear();matSaveSel();matCount();matPaint();box.hidden=true;send()};box.appendChild(a);box.appendChild(b);$("cur").textContent="저장 안 됨 · 질문은 입력칸에 있습니다";$("cur").classList.add("warn")}
draftLoad();openWanted();
$("imgb").onclick=()=>{const i=$("t");if(!i.value)i.value="이미지를 만들어줘: ";i.focus()};
const psl=document.getElementById("cont-pslot");if(psl)psl.appendChild($("pjw"));      // 초대 로그인 앞단 뒤(HTTPS 공개 주소)에서만 로그아웃을 보인다
$("np").onclick=async()=>{const d=new Date(),z=x=>String(x).padStart(2,"0"),n="새 작업 "+d.getFullYear()+"-"+z(d.getMonth()+1)+"-"+z(d.getDate())+" "+z(d.getHours())+":"+z(d.getMinutes());   // 브라우저 입력창(prompt)은 막히면 아무 일도 없어 보여, 기본 이름으로 바로 만들고 선택한다
const r=await fetch("/api/project",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({name:n})});const j=await r.json();if(!r.ok){add("a refused",j.error||"만들지 못했습니다");return}PJ=j.new_project.id;await load();if(window.__closeSide)window.__closeSide()};
document.addEventListener("cont:results-changed",load);
const pthumb=p=>{const id=p.selection&&p.selection.result_id;if(!id)return null;const q=PJ?"?project="+encodeURIComponent(PJ):"";return id.startsWith("img-")?"/api/image/"+id+q:id.startsWith("scn-")?"/api/scene/"+id+"/thumb.svg"+q:id.startsWith("str-")?"/api/structure/"+id+"/thumb.svg"+q:null};
function hrow(p){const d=document.createElement("div");d.className="hi";d.setAttribute("role","listitem");const u=pthumb(p);let im;if(u){im=document.createElement("img");im.alt="";im.loading="lazy";im.src=u}else{im=document.createElement("span");im.className="ph";im.setAttribute("aria-hidden","true")}
 const tx=document.createElement("span");tx.className="tx";const b=document.createElement("b");b.textContent=p.label||p.id;const sm=document.createElement("small");sm.textContent="대화 "+p.turn_count+"턴"+(p.subject&&p.subject.name?" · "+p.subject.name:"");tx.appendChild(b);tx.appendChild(sm);
 const go=document.createElement("button");go.type="button";go.textContent="이어서 검토";go.setAttribute("aria-label",(p.label||p.id)+" 이어서 검토");go.onclick=()=>resume(p.id);d.appendChild(im);d.appendChild(tx);d.appendChild(go);return d}
function histPaint(){const box=$("hl"),q=$("hq").value.trim().toLowerCase();box.textContent="";const list=HP.filter(p=>!q||((p.label||"")+" "+(p.subject&&p.subject.name||"")+" "+p.id).toLowerCase().includes(q));
 if(!list.length){const e=document.createElement("p");e.textContent=HP.length?"찾는 작업이 없습니다.":"아직 저장한 작업 기록이 없습니다. 오른쪽 위 ⋯ 메뉴의 '검토 기록 저장'으로 남길 수 있습니다.";box.appendChild(e);return}
 for(const p of list)box.appendChild(hrow(p))}
async function hist(){try{const j=await (await fetch(U("/api/points?offset=0&limit=50"))).json();HP=j.points||[]}catch(e){HP=[]}histPaint()}
$("hq").addEventListener("input",histPaint);
async function ptsMore(reset){if(reset){ptsOff=0;$("ptsl").textContent=""}const j=await (await fetch(U("/api/points?offset="+ptsOff+"&limit=24"))).json();ptsOff+=j.points.length;
 for(const p of j.points){const d=document.createElement("div");d.className="cap1";const sel=p.selection&&p.selection.result_id;
  d.innerHTML='<b>'+esc(p.label)+'</b> <span class="st">'+esc(p.id)+'</span><small>대화 '+p.turn_count+'턴 위치'+(p.subject?" · 대상: "+esc(p.subject.kind==="scene"||p.subject.kind==="structure"?p.subject.name:"이미지"):" · 대상 없음")+(sel?" · 선택 결과 "+esc(sel)+(p.conditions?" (version "+p.conditions.result_version+")":""):"")+(p.camera?" · 카메라 저장":"")+(p.playback_t?" · 재생 "+p.playback_t.toFixed(1)+"초":"")+'</small>';
  const b=document.createElement("button");b.type="button";b.textContent="이어서 검토";b.onclick=()=>resume(p.id);d.appendChild(b);$("ptsl").appendChild(d)}
 $("ptsm").hidden=ptsOff>=j.total;if(!j.total)$("ptsl").innerHTML='<p class="cap1">아직 저장한 검토 기록이 없습니다.</p>'}
async function resume(id){const r=await fetch("/api/point/"+id+"/resume",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({project:PJ})});const j=await r.json();
 if(!r.ok){alert(j.error||"이어 하지 못했습니다");return}ConT.modal.close($("pts"));CTX.text="이어서 검토 중 · 이전 결과는 그대로 보관";if(window.__closeSide)window.__closeSide();paint(j);
 if(j.warnings&&j.warnings.length)add("a refused",j.warnings.join(" "));
 const sid=j.restore&&j.restore.selection&&j.restore.selection.result_id;
 if(sid){const all=(await (await fetch(U("/api/results?limit=100"))).json()).results,i=all.findIndex(x=>x.id===sid);
  if(i>=0){const c=j.restore.camera||{};ConT.viewer.open(all.map(item),i,$("pb"),j.restore.camera||j.restore.selection.parts.length?Object.assign({},c,{playback_t:j.restore.playback_t,parts:j.restore.selection.parts}):null)}}}
$("pb").onclick=async e=>{await ptsMore(true);ConT.modal.open($("pts"),e.currentTarget)};$("ptsm").onclick=()=>ptsMore(false);$("ptsx").onclick=()=>ConT.modal.close($("pts"));
async function savePt(){const r=await fetch("/api/point",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({project:PJ,label:""})});if(r.ok){HK="";await load();if(!$("pts").hidden)await ptsMore(true)}else{try{add("a refused",(await r.json()).error||"검토 기록을 저장하지 못했습니다")}catch(e){add("a refused","검토 기록을 저장하지 못했습니다")}}}
$("ptsn").onclick=savePt;$("sv").onclick=savePt;$("ctxo").onclick=e=>{ptsMore(true).then(()=>ConT.modal.open($("pts"),e.target))};
$("pts").addEventListener("mousedown",e=>{if(e.target===$("pts"))ConT.modal.close($("pts"))});
""" + S8_JS + r"""
load();
</script></body></html>"""

if __name__ == "__main__":
    main()
