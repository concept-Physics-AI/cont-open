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
from urllib.parse import parse_qs, urlsplit

from cont.dialogue.studio_chat import MAX_TEXT, StaleVersion, StudioChatError, StudioSession
from cont.dialogue.studio_jobs import JobError, PersistFailed, QueueFull, RequestConflict, StudioJobs
from cont.dialogue.studio_workspace import Workspace, WorkspaceError
from cont.view.result_viewer import CSS as VIEWER_CSS, HTML as VIEWER_HTML, JS as VIEWER_JS
from cont.view.switcher import with_switcher
from cont.view.iso_svg import iso_svg
from cont.view.scene4d import scene4d_page
from cont.view.viewer3d import viewer_data
from cont.assets import AssetError, AssetRegistry
from cont.assets.files import asset_card, asset_file
from cont.fab.explore import explore_page
from cont.view.workspaces import physics_page

MAX_BODY = 4000


class StudioApp:
    """화면 상태·작업 관리. 모델 실행은 작업 관리자의 실행기 하나가 하고, 요청 처리 스레드는 모델 실행을 기다리지 않는다(wait 요청 제외)."""

    def __init__(self, session: "StudioSession | Workspace", build: str = "", jobs: StudioJobs | None = None, assets: "AssetRegistry | None" = None):
        self.assets = assets
        self.ws = session if isinstance(session, Workspace) else Workspace.from_session(session)
        self.session = self.ws.get()                       # 기본 프로젝트(프로젝트를 지정하지 않은 요청이 쓴다)
        self.build = build or os.environ.get("CONT_BUILD_ID", "") or "개발 검토본(배포 이름 미지정)"
        self.jobs = jobs or StudioJobs(self.ws.root, self._execute)
        self._est_cache: dict[str, Any] = {}
        self.identity: dict[str, Any] = {}                 # make_server가 시작할 때 한 번 채운다

    def _execute(self, job: dict[str, Any], ctx: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        ex = getattr(ctx, "extra", None) or {}
        aj = ex.get("anchor_job")
        if aj:                                                     # 앞선 같은 새 대화의 작업이 끝났다면 그 결과 턴 뒤에 이어 붙인다
            pj = self.jobs.get(aj)
            if pj and pj["status"] == "completed" and (pj.get("result") or {}).get("turn_seq"):
                ex["anchor"] = pj["result"]["turn_seq"]
        t = self.ws.get(job.get("project")).run_turn(job["text"], ctx)
        d = t.to_dict()
        sess = self.ws.get(job.get("project"))
        res: dict[str, Any] = {"kind": t.kind}
        if t.seq:
            res["turn_seq"], res["thread"] = t.seq, sess.root_of(t.seq)         # 결과는 접수된 원래 대화에 귀속한다
        if t.data.get("save_failed"):                      # 결과 파일은 저장됐지만 대화 기록을 쓰지 못했다: 완료로만 보이지 않게 표시한다
            res["recoverable"] = True
            ctx.note("결과 파일은 저장됐지만 대화 기록 저장에 실패했습니다(" + str(t.data["save_failed"]) + "). 서버를 다시 켜면 결과 모음에서 '복구됨'으로 찾을 수 있습니다.")
        if t.kind == "image":
            res["image_id"] = t.data["image"]["id"]
        elif t.kind == "scene":
            res["scene_id"] = t.data["scene"]["id"]
        elif t.kind == "structure":
            res["structure_id"] = t.data["structure"]["id"]
            res["target_id"], res["version"] = t.data["structure"].get("target_id"), int(t.data["structure"].get("version") or 1)
        return res, d

    def _estimates(self, sess: StudioSession) -> dict[str, Any]:
        """예상 시간: 이 프로젝트의 실제 이미지 실행 기록에서만(기록이 모자라면 범위 없음). 이미지 수가 같으면 다시 계산하지 않는다."""
        from cont.dialogue.job_estimate import estimates
        recs = [t.data["image"] for t in sess.turns if t.kind == "image" and isinstance(t.data.get("image"), dict)]
        key = (id(sess), len(recs))
        if self._est_cache.get("key") != key:
            self._est_cache = {"key": key, "val": estimates(recs)}
        return self._est_cache["val"]

    def snapshot(self, session: StudioSession | None = None) -> dict[str, Any]:
        sess = session or self.session
        gen = getattr(sess, "generator", None)
        return {**sess.state_json(), "jobs": self.jobs.snapshot(), "build": self.build,
                "estimates": self._estimates(sess), "generator": ({"name": getattr(gen, "name", None), "real": bool(getattr(gen, "real", False))} if gen is not None else None),
                "projects": [{"id": p["id"], "name": p["name"]} for p in self.ws.projects]}


CONNECTED_TOOLS = frozenset({"structure.pipe", "structure.cup", "structure.beam", "calc.beam_deflection"})      # 이 서버에서 실제로 연결된 도구(Studio 구조 단면·보 처짐 계산)
NAV = {"studio": "/", "physics": "/physics", "fab": "/fab"}     # 세 작업 공간은 한 서버 안의 주소로 오간다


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


def make_handler(app: StudioApp, port: int):
    pages = {"/": with_switcher(PAGE, "studio", NAV).encode("utf-8"),
             "/physics": _with_results(with_switcher(physics_page(), "physics", NAV)).encode("utf-8"),
             "/fab": with_switcher(explore_page(), "fab", NAV).encode("utf-8")}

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
            if path == "/api/identity":                     # 실행본: 시작 때 고정한 기록. 소스 폴더의 현재 HEAD가 아니다
                from cont.runtime_identity import public_view
                return self._json(200, public_view(app.identity))        # 실행 경로·프로세스·로컬 폴더는 공개하지 않는다(로컬 진단 기록 runtime_identity.json에만)
            if path == "/fab/board":
                from cont.fab import board_view as fv
                return self._send(200, fv.page().encode("utf-8"), "text/html; charset=utf-8")
            q = parse_qs(urlsplit(self.path).query)
            pid = q.get("project", [None])[0]
            if path.startswith("/api/") and not app.ws.has(pid):
                return self._json(404, {"error": "그 프로젝트가 없습니다"})
            sess = app.ws.get(pid) if path.startswith("/api/") else app.session
            if path == "/api/assets" or path.startswith("/api/asset/"):
                return self._assets(path)
            if path == "/api/projects":
                return self._json(200, {"projects": app.ws.listing(), "default": app.ws.default_id})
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
            if path == "/api/threads":                                 # 대화 목록(작업과 별개)
                return self._json(200, {"threads": sess.threads(), "current": (sess.root_of(sess._head) if sess._head else None)})
            if path == "/api/jobs":                                    # 작업함: 이 프로젝트의 모든 작업을 원래 대화·요청·기준 버전과 함께
                return self._json(200, {"jobs": app.jobs.listing(sess.project_id if pid else None, default_id=app.ws.default_id), "server_time": app.jobs._clock()})
            if path in ("/api/turns", "/api/points"):
                try:
                    a, b = int(q.get("before" if path == "/api/turns" else "offset", ["0"])[0]), int(q.get("limit", ["24"])[0])
                except ValueError:
                    return self._json(400, {"error": "before·offset·limit은 정수여야 합니다"})
                return self._json(200, sess.turns_page(a, b) if path == "/api/turns" else sess.flux.page(a, b))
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
                    from cont.structure.view3d import page as _v3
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
            if path in ("/api/thread/new", "/api/thread/continue", "/api/thread/link"):
                d = self._body()
                if d is None:
                    return self._json(400, {"error": "요청 형식이 맞지 않습니다"})
                tp = d.get("project")
                if (tp is not None and not isinstance(tp, str)) or not app.ws.has(tp):
                    return self._json(404, {"error": "그 프로젝트가 없습니다"})
                ts = app.ws.get(tp)
                try:
                    if path == "/api/thread/new":
                        out = ts.new_thread()
                    elif path == "/api/thread/continue":
                        n = d.get("turn")
                        if isinstance(n, bool) or not isinstance(n, int):
                            return self._json(400, {"error": "turn은 정수여야 합니다"})
                        out = ts.continue_from(n)
                    else:
                        jid = d.get("job_id")
                        jv = app.jobs.get(jid) if isinstance(jid, str) else None
                        if jv is None:
                            return self._json(404, {"error": "그 작업이 없습니다"})
                        if (jv.get("project") or app.ws.default_id) != ts.project_id:
                            return self._json(409, {"error": "다른 프로젝트의 작업 결과는 연결할 수 없습니다"})
                        if jv["status"] != "completed" or not (jv.get("result") or {}).get("turn_seq"):
                            return self._json(409, {"error": "아직 성공으로 끝나지 않은 작업은 연결할 수 없습니다"})
                        t = ts.link_result(jid, jv["result"]["turn_seq"], jv.get("text", ""))
                        out = {"linked_turn": t.seq}
                except StudioChatError as e:
                    return self._json(400, {"error": str(e)})
                return self._json(200, {**out, **app.snapshot(ts)})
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
                        if d.get("kind") == "result":                            # 없는 결과를 담지 않는다. 담는 순간의 version을 고정한다
                            rec = sess.result(str(d.get("ref_id", "")))
                            if rec is None:
                                return self._json(404, {"error": "그 결과가 이 프로젝트에 없습니다"})
                            ver = rec.get("version", 1)
                        else:
                            ver = d.get("version")
                        bd.add(str(d.get("kind")), str(d.get("ref_id", "")), ver, str(d.get("title") or ""), exp)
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
                        return self._json(400, {"error": "op는 add·remove·move·repin 중 하나여야 합니다"})
                    return self._json(200, fv.view(bd, sess))
                except fb.Conflict as e:
                    return self._json(409, {"error": str(e), "current_revision": e.current})
                except fb.BoardError as e:
                    return self._json(400, {"error": str(e)})
            if path == "/api/project":
                d = self._body()
                if d is None or not isinstance(d.get("name"), str):
                    return self._json(400, {"error": "프로젝트 이름이 필요합니다"})
                try:
                    return self._json(201, {"new_project": app.ws.create(d["name"]), **app.snapshot()})
                except WorkspaceError as e:
                    return self._json(400, {"error": str(e)})
            if path == "/api/structure/change":                                      # 조건 패널: 자연어와 같은 변경 서비스·같은 저장 경로
                from cont.dialogue import change_service as cs
                d = self._body()
                if d is None or not isinstance(d.get("target"), str) or not isinstance(d.get("expected_version"), str) or not isinstance(d.get("changes"), list):
                    return self._json(400, {"error": "target(문자열)·expected_version(문자열)·changes(목록)가 필요합니다"})
                pid = d.get("project")
                if pid is not None and not isinstance(pid, str) or not app.ws.has(pid):
                    return self._json(404, {"error": "그 프로젝트가 없습니다"})
                sess = app.ws.get(pid)
                if app.jobs.snapshot()["active"]:
                    return self._json(409, {"error": "진행 중인 작업이 있어 지금은 조건을 바꿀 수 없습니다. 끝나거나 취소한 뒤 다시 시도하세요"})
                try:
                    t = sess.panel_change(d["target"], d["expected_version"], d["changes"])
                except cs.ChangeError as e:
                    return self._json(409 if e.code == "version_conflict" else 422, e.to_dict())
                return self._json(201, {"turn": t.to_dict(), **app.snapshot(sess)})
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
            rid = d.get("request_id")
            if rid is not None and not isinstance(rid, str):
                return self._json(400, {"error": "요청 ID 형식이 맞지 않습니다"})
            pid = d.get("project")
            if (pid is not None and not isinstance(pid, str)) or not app.ws.has(pid):
                return self._json(404, {"error": "그 프로젝트가 없습니다"})
            pid = pid or app.ws.default_id
            extra: dict[str, Any] = {}
            seen, res = d.get("seen"), d.get("resolve")
            if seen is not None:                                  # 요청을 낸 화면이 보고 있던 구조 version(대상 ID → version). 저장 시점의 version과 다르면 조용히 적용하지 않는다
                if not isinstance(seen, dict) or len(seen) > 100 or any(not isinstance(k, str) or len(k) > 80 or isinstance(v, bool) or not isinstance(v, int) for k, v in seen.items()):
                    return self._json(400, {"error": "seen 형식이 맞지 않습니다"})
                extra["seen"] = dict(seen)
            if res is not None:
                if not isinstance(res, dict) or not isinstance(res.get("id"), str) or res.get("mode") not in ("latest", "branch"):
                    return self._json(400, {"error": "resolve 형식이 맞지 않습니다"})
                extra["resolve"] = {"id": res["id"][:40], "mode": res["mode"]}
            ss = app.ws.get(pid)
            after = d.get("after")
            if after is not None and (not isinstance(after, str) or app.jobs.get(after) is None):
                return self._json(400, {"error": "선행 작업을 찾지 못했습니다"})
            anchor = ss._head
            if after is not None:                                      # 후속 작업은 선행 작업의 대화에 이어 붙는다(그 사이 다른 대화로 옮겨도 마찬가지)
                pv = app.jobs.get(after) or {}
                extra["anchor_job"] = after
                if (pv.get("link") or {}).get("anchor") is not None:
                    anchor = pv["link"]["anchor"]
            elif anchor == 0:                                          # 새 대화의 첫 요청이 아직 끝나지 않았다면(그 뒤 새 대화를 다시 시작하지 않았다면) 같은 새 대화에 이어 붙인다
                for aj in app.jobs.snapshot()["active"]:
                    lk = aj.get("link") or {}
                    if (aj.get("project") or app.ws.default_id) == pid and lk.get("anchor") == 0 and lk.get("epoch") == ss.thread_epoch:
                        extra["anchor_job"] = aj["job_id"]
                        break
            extra["anchor"] = anchor
            extra["anchor_epoch"] = ss.thread_epoch
            extra["anchor_max"] = max((t.seq for t in ss.turns), default=0)
            heads = ss._chain_structure_heads()
            lt = max(heads.values(), key=lambda r: r["turn"]) if heads else None
            link = {"project": pid, "thread": (ss.root_of(anchor) if anchor else None), "anchor": anchor, "epoch": ss.thread_epoch, "request_text": text.strip()[:200],
                    "target_id": lt["target_id"] if lt else None, "base_version": (lt["version"] if lt else None),
                    "inputs": {"seen": extra.get("seen"), "resolve": extra.get("resolve")}}
            try:
                job, created = app.jobs.submit(text.strip()[:MAX_TEXT], rid, pid, extra, link, after)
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
    """Ollama가 들고 있는 LLM을 GPU에서 내리는 함수. 실제 호출은 cont.llm 어댑터 안에 있다(규칙 7). 주소를 모르면 None."""
    from cont.llm.providers import ollama_unload_fn
    return ollama_unload_fn(provider)


def make_server(session: "StudioSession | Workspace", port: int = 8771, build: str = "", jobs: StudioJobs | None = None, assets: "AssetRegistry | None" = None,
                identity_config: dict[str, Any] | None = None) -> ThreadingHTTPServer:
    app = StudioApp(session, build, jobs, assets)
    from cont.runtime_identity import capture
    app.identity = capture({"port": port, "build": build, **(identity_config or {})})
    if app.ws.root is not None:                                      # 로컬 진단 기록(관리자용): 실행 경로·프로세스·상세 설정. 저장 폴더 안에만 둔다
        try:
            dp = Path(app.ws.root) / "runtime_identity.json"
            tmp = dp.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(app.identity, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, dp)
        except OSError:
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app, port))
    srv.studio_app = app  # type: ignore[attr-defined]
    return srv


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", required=True, help="대화 기록 폴더(저장소 밖에 두세요)")
    ap.add_argument("--port", type=int, default=8771)
    ap.add_argument("--llm", nargs="?", const="", default=None, metavar="공급자", help="대화에 쓸 LLM (이름을 비우면 기본 공급자)")
    ap.add_argument("--generator", default="fake", help="이미지 생성기 이름(기본 fake = 테스트 모드: 고정 응답 사용 · AI 모델 미호출, 자리표시 그림이며 화면에도 그렇게 표시된다). 이미지를 끄려면 none")
    ap.add_argument("--sequential-gpu", action="store_true", help="이미지를 만들기 전에 LLM을 GPU에서 내리고, 만든 뒤 이미지 모델을 내린다(GPU 메모리가 둘을 함께 담지 못할 때)")
    ap.add_argument("--style", default=None, metavar="스타일ID", help="이미지 요청마다 입힐 ConT 스타일(config/generation/styles.yaml). 비우면 스타일 없이 만든다")
    ap.add_argument("--assets", default=os.environ.get("CONT_ASSETS_DIR") or None, help="이미지 자산 폴더(저장소 밖). registry.json이 있으면 FAB 물리 둘러보기에 쓴다. 기본: 환경 변수 CONT_ASSETS_DIR")
    ap.add_argument("--build", default="", help="화면에 표시할 배포 이름(없으면 환경 변수 CONT_BUILD_ID)")
    a = ap.parse_args(argv)
    provider = None
    if a.llm is not None:
        from cont.llm import get_provider
        provider = get_provider(a.llm or None)
    gen = None
    if a.generator != "none":
        from cont.generation import get_generator
        gen = get_generator(a.generator)
    before = after = None
    if a.sequential_gpu and gen is not None:
        before = ollama_unloader(provider) if provider is not None else None
        after = getattr(gen, "release", None)
    reg = AssetRegistry(Path(a.assets) / "registry.json", Path(a.assets)).load() if a.assets else None
    srv = make_server(StudioSession(provider, root=a.root, generator=gen, before_image=before, after_image=after, image_style=a.style), a.port, a.build, None, reg,
                      identity_config={"llm": getattr(provider, "name", None), "generator": getattr(gen, "name", None), "generator_real": bool(getattr(gen, "real", False)), "generator_mode": ("" if gen is None else ("실제 AI 이미지 모델" if getattr(gen, "real", False) else "테스트 모드 · 고정 응답 사용 · AI 모델 미호출")),
                                       "style": a.style, "sequential_gpu": a.sequential_gpu, "root": a.root})
    ident = srv.studio_app.identity  # type: ignore[attr-defined]
    print(f"실행본: SHA {ident['code_sha'][:7] or '미확인'}{' (변경 있음)' if ident['tree_dirty_at_start'] else ''}  모듈 {ident['module_path']}  시작 {ident['started_at']}")
    print(f"http://127.0.0.1:{a.port}  (끝내기: Ctrl+C)  LLM: {getattr(provider, 'name', '연결 안 됨')}  이미지: {getattr(gen, 'name', '없음')}{'' if gen is None else (' (실제)' if getattr(gen, 'real', False) else ' (테스트 모드)')}  폴더: {a.root}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


PAGE_CSS = """
.m.st{color:var(--sub,#596674);font-size:.92em}.chs{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}.chs button{font:inherit;padding:6px 14px;border:1px solid var(--sig,#0F766E);border-radius:999px;background:#fff;color:var(--sig,#0F766E);cursor:pointer;min-height:40px}.chs button:hover{background:var(--me,#E6F4F1)}
.m.st button{font:inherit;padding:2px 10px;border:1px solid var(--line,#E2E7E7);border-radius:8px;background:#fff;cursor:pointer}
.toast{position:fixed;right:14px;top:52px;z-index:60;max-width:min(360px,calc(100% - 28px));background:#fff;border:1px solid #1f2d3a;border-radius:8px;padding:10px 12px;font-size:14px;display:flex;flex-direction:column;gap:6px}.toast[hidden]{display:none}.rowj{border-top:1px solid #d9dee3;padding:8px 0;display:flex;flex-direction:column;gap:4px;font-size:14px}.rowj small{color:#4a5560}.rowj .acts{display:flex;gap:6px;flex-wrap:wrap}.rowj .mine{font-weight:600}.jc{display:flex;flex-direction:column;align-items:flex-start;gap:6px;max-width:min(520px,100%);color:#1f2d3a}.jnew{animation:jin .15s ease-out}.jc .jt{font-weight:600}.jel,.jest,.jnote{font-size:.88em}
.jph{width:100%;min-height:72px;border:1px dashed var(--line,#E2E7E7);border-radius:10px;background:linear-gradient(90deg,#f3f6f6,#e9eeee,#f3f6f6);background-size:200% 100%;animation:jsh 1.6s linear infinite}.jph.big{min-height:220px}
.conn{padding:8px 12px;border-radius:8px;background:#FFF7E6;border:1px solid #F0C36D;color:#6B4A00;margin:6px 0}
.jc button{font:inherit;padding:2px 10px;border:1px solid var(--line,#E2E7E7);border-radius:8px;background:#fff;cursor:pointer;min-height:34px}.jc button:focus-visible{outline:3px solid #2a6df4;outline-offset:2px}.jdone{color:#1f2d3a}.conn[hidden]{display:none}
@keyframes jsh{from{background-position:200% 0}to{background-position:-200% 0}}@keyframes jin{from{opacity:0}to{opacity:1}}
@media (prefers-reduced-motion:reduce){.jph,.jnew{animation:none}}
.jl{margin-top:10px;font-size:.85em;color:var(--sub,#596674)}.jl div{overflow-wrap:anywhere}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.6 system-ui,"Malgun Gothic","Apple SD Gothic Neo",sans-serif}
.shell{display:flex;height:calc(100dvh - var(--psw,0px))}
#side{width:230px;flex:none;border-right:1px solid var(--line);background:var(--panel);padding:12px;overflow:auto;display:flex;flex-direction:column;gap:8px}#side h2{font-size:13px;color:var(--sub);margin:10px 0 0;font-weight:600}#side select,#side button{width:100%;text-align:left;max-width:none}
#side button{font:inherit;font-size:14px;min-height:40px;padding:0 12px;border:1px solid var(--line);border-radius:10px;background:#fff;cursor:pointer}.shell.closed #side{display:none}
#sb{font:inherit;width:40px;height:40px;border:1px solid var(--line);border-radius:10px;background:#fff;cursor:pointer;padding:0}
@media(max-width:760px){#side{position:fixed;z-index:30;top:var(--psw,0px);bottom:0;left:0;width:min(280px,86vw);box-shadow:4px 0 24px rgba(0,0,0,.2)}}
main{display:flex;flex-direction:column;flex:1;min-width:0;height:100%;max-width:880px;margin:0 auto;padding:0 16px}
.bar{display:flex;align-items:center;gap:8px;padding:12px 0 8px}.bar h1{font-size:18px;margin:0;flex:1}
#log{flex:1;overflow:auto;padding:8px 2px 16px;display:flex;flex-direction:column;gap:12px;min-height:200px}
.empty{margin:auto;text-align:center;color:var(--sub);max-width:46ch}.empty b{display:block;font-size:22px;color:var(--ink);margin-bottom:6px}.empty p{margin:0 0 12px}.empty small{display:block;margin-top:12px;font-size:13px}
.vs{font-size:12.5px;color:var(--sig)}.vs.old{color:var(--hyp,#A96F4F)}
.ex{display:flex;flex-wrap:wrap;gap:8px;justify-content:center}.ex button{font:inherit;padding:6px 14px;border:1px solid var(--sig);border-radius:999px;background:#fff;color:var(--sig);cursor:pointer;min-height:40px}.ex button:hover{background:var(--me)}
#pj{font:inherit;font-size:14px;color:var(--ink);background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:0 10px;height:40px;max-width:210px;min-width:0}
.m{max-width:72ch;padding:9px 14px;border-radius:12px;white-space:pre-wrap;overflow-wrap:anywhere}
.u{align-self:flex-end;background:var(--me)}.a{align-self:flex-start;background:var(--panel);border:1px solid var(--line)}.a.refused{border-color:var(--bad);color:var(--bad)}
.rc{display:flex;gap:12px;align-items:center;margin-top:8px;padding:8px;border:1px solid var(--line);border-radius:10px;background:var(--bg);width:max-content;max-width:100%;cursor:pointer;text-align:left;color:var(--ink)}
.rc img{width:112px;height:112px;object-fit:cover;border-radius:6px;background:#fff;flex:none}.rc .cap{display:flex;flex-direction:column;gap:4px;align-items:flex-start;font-size:14px}.rc .cap span.go{color:var(--sig);font-weight:600}
form{display:flex;gap:8px;padding:10px 0 14px;border-top:1px solid var(--line)}
textarea{flex:1;resize:none;font:inherit;color:inherit;background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:9px 12px;height:48px}
form button{min-width:84px}
.gal{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;padding:14px;overflow:auto}
.gal button{flex-direction:column;align-items:stretch;height:auto;padding:6px;text-align:left;gap:4px;font-size:13px}.gal img{width:100%;aspect-ratio:1;object-fit:cover;border-radius:6px;background:#fff}
.pane{padding:14px;overflow:auto}.cap1{padding:8px 0;border-top:1px solid var(--line);font-size:14px}.cap1:first-child{border-top:0}.cap1 small{display:block;color:var(--sub)}
.st{display:inline-block;font-size:12.5px;padding:0 8px;border-radius:10px;border:1px solid var(--line);margin-left:6px;color:var(--sub)}.st.on{border-color:var(--sig);color:var(--sig)}
#env{margin-top:10px;padding-top:10px;border-top:1px solid var(--line);font-size:13px;color:var(--sub)}
@media(max-width:600px){main{padding:0 10px}.rc img{width:88px;height:88px}}
"""

PAGE = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ConT Studio</title><style>""" + VIEWER_CSS + PAGE_CSS + """</style></head><body>
<div class="shell"><aside id="side" aria-label="목록"><h2>프로젝트</h2><select id="pj" aria-label="프로젝트"></select><button type="button" id="np">새 프로젝트</button>
<h2>검토 지점</h2><button type="button" id="pb">FLUX 검토 지점 <span id="pn"></span></button>
<h2>대화와 작업</h2><button type="button" id="nt">다른 이야기 시작</button><button type="button" id="jb">작업함 <span id="jbn"></span></button>
<h2>결과</h2><button type="button" id="gb">결과 모음 <span id="gn"></span></button><button type="button" id="ib">실행 정보</button></aside>
<main>
<div class="bar"><button type="button" id="sb" aria-controls="side" aria-expanded="true" aria-label="왼쪽 목록 접기·펼치기">☰</button><h1>대화</h1></div>
<div id="brn" class="m a st" hidden></div>
<div id="log" role="log" aria-live="polite"></div>
<form id="f"><textarea id="t" rows="1" maxlength="600" placeholder="무엇이든 말씀해 보세요" aria-label="말 입력"></textarea><button id="b" class="pri" type="submit">보내기</button></form>
</main></div>
<div class="ov" id="gal" role="dialog" aria-modal="true" aria-labelledby="galt" hidden><div class="box"><header><h2 id="galt">결과 모음</h2><button type="button" id="galx" aria-label="닫기">닫기</button></header>
 <div class="gal" id="galg"></div><div class="vtools"><span id="galn" class="badge"></span><span class="sp"></span><button type="button" id="galm">더 보기</button></div></div></div>
<div class="ov" id="pts" role="dialog" aria-modal="true" aria-labelledby="ptst" hidden><div class="box" style="width:min(640px,100%)"><header><h2 id="ptst">검토 지점</h2><button type="button" id="ptsx" aria-label="닫기">닫기</button></header>
 <div class="pane"><p class="cap1"><small>지점에서 이어 하면 그 위치 뒤에 새 갈래가 생기고, 원래 대화·결과는 그대로 남습니다. 결과를 크게 연 뒤 '지점 저장'으로 카메라·선택·재생 위치까지 남길 수 있습니다.</small></p>
 <button type="button" id="ptsn">지금 위치 저장</button><div id="ptsl"></div><button type="button" id="ptsm" hidden>더 보기</button></div></div></div>
<div class="ov" id="jbx" role="dialog" aria-modal="true" aria-labelledby="jbxt" hidden><div class="box" style="width:min(680px,100%)"><header><h2 id="jbxt">작업함</h2><button type="button" id="jbxx" aria-label="닫기">닫기</button></header>
 <div class="pane"><p class="cap1"><small>대화와 작업은 따로 움직입니다. 작업은 요청한 대화에 결과가 붙고, 다른 대화에서 쓰려면 '이 대화에 연결'로 결과 참조를 만듭니다. 원래 대화는 바뀌지 않습니다.</small></p>
 <h3>대화</h3><div id="jbt"></div><h3>작업</h3><div id="jbl"></div></div></div></div>
<div id="toast" class="toast" role="status" aria-live="polite" hidden></div>
<div class="ov" id="inf" role="dialog" aria-modal="true" aria-labelledby="inft" hidden><div class="box" style="width:min(560px,100%)"><header><h2 id="inft">지금 할 수 있는 일과 실행 정보</h2><button type="button" id="infx" aria-label="닫기">닫기</button></header>
 <div class="pane"><div id="caps"></div><div id="env"></div></div></div></div>
""" + VIEWER_HTML + """
<script>""" + VIEWER_JS + r"""
const $=id=>document.getElementById(id),log=$("log"),esc=ConT.esc;let busy=false,total=0,galItems=[],galOff=0,PJ=null,ptsOff=0;
try{PJ=new URLSearchParams(location.search).get("project")||sessionStorage.getItem("cont.project")}catch(e){PJ=new URLSearchParams(location.search).get("project")}
const U=u=>PJ?u+(u.includes("?")?"&":"?")+"project="+encodeURIComponent(PJ):u;
const R=ConT.result,num=R.num,badge=R.badge,sbadge=R.sbadge;
const item=r=>Object.assign(R.item(r),{open:r.kind==="scene"||r.kind==="structure"?"/physics?result="+encodeURIComponent(r.id)+(r.project?"&project="+encodeURIComponent(r.project):""):null});     // 같은 결과 ID를 Physics에서 연다
function near(){return log.scrollHeight-log.scrollTop-log.clientHeight<80}
function add(cls,txt){const d=document.createElement("div");d.className="m "+cls;d.textContent=txt;log.appendChild(d);return d}
const EXAMPLES=[["열 전달 설명","뜨거운 컵이 식는 이유를 쉽게 설명해줘."],["관 단면","가운데가 좁은 관을 단면으로 보여줘."],["컵 단면","컵을 단면으로 보여줘. 높이 90mm, 지름 80mm."],["보 단면","양 끝이 받쳐진 강재 보를 단면으로 보여줘."]];
function emptyState(){const d=document.createElement("div");d.className="empty";const h=document.createElement("b");h.textContent="무엇을 함께 살펴볼까요?";d.appendChild(h);
 const p=document.createElement("p");p.textContent="궁금한 것을 말하거나, 보고 싶은 그림·구조를 요청해 보세요. 예시를 누르면 입력칸에 채워지고, 보내기를 눌러야 실행됩니다.";d.appendChild(p);
 const w=document.createElement("div");w.className="ex";for(const [k,t] of EXAMPLES){const b=document.createElement("button");b.type="button";b.textContent=k;b.title=t;b.onclick=()=>{const i=$("t");i.value=t;i.focus()};w.appendChild(b)}d.appendChild(w);
 return d}
function verState(r,list){if(!r.target_id)return"";const newer=list.some(x=>x.kind==="structure"&&x.target_id===r.target_id&&x.version>r.version);
 if(newer)return'<span class="vs old">이전 버전 · 더 새 version이 있음</span>';return r.version>1?'<span class="vs">최신 version</span>':""}
function card(r,list){const sc=r.kind==="scene",st=r.kind==="structure",b=document.createElement("button");b.type="button";b.className="rc";b.setAttribute("aria-label",(st?"구조 단면 ":sc?"장면 ":"이미지 ")+num(r.id)+" 크게 보기");
 const src=R.thumb(r);
 b.innerHTML='<img loading="lazy" decoding="async" alt="" src="'+src+'"><span class="cap">'+(st?R.stbadge(r):sc?sbadge(r):badge(r))+'<span>'+(st?esc(r.name)+(r.version>1?" · v"+r.version:""):sc?"장면 "+esc(num(r.id))+" · "+esc(r.name):"이미지 "+esc(num(r.id))+" · "+esc(r.real?r.model:"테스트 모드"))+'</span>'+(st?verState(r,list):"")+'<span class="go">'+(st?"크게 보기":sc?"크게 보기 · 돌려보기·4D 재생":"크게 보기")+'</span></span>';
 b.onclick=()=>ConT.viewer.open(list.map(item),list.indexOf(r),b);return b}
const PH={llm:"요청을 이해하고 답하는 중입니다.",model_prep:"이미지 모델을 준비하고 있습니다.",generating:"이미지를 만들고 있습니다.",saving:"결과를 저장하고 있습니다."};
const SEENJ=new Set();let poll=null,lastJobs=[],pending=null,lost=false,SNAP={now:0,est:{},gen:null,at:Date.now()};
function fmtS(x){x=Math.max(0,Math.round(x));return x>=60?Math.floor(x/60)+"분 "+(x%60)+"초":x+"초"}
function elapsedOf(j){return SNAP.now?(SNAP.now-(j.created||SNAP.now))+(Date.now()-SNAP.at)/1000:0}
function estOf(){const c=Object.values(SNAP.est||{}).filter(e=>SNAP.gen&&e.model===SNAP.gen.name);if(c.length!==1)return null;const e=c[0],r=[];
 if(e.cold)r.push("처음 불러올 때 "+e.cold.low_s+"~"+e.cold.high_s+"초(기록 "+e.cold.n+"건)");if(e.warm)r.push("모델이 준비된 뒤 "+e.warm.low_s+"~"+e.warm.high_s+"초(기록 "+e.warm.n+"건)");
 return r.length?{text:r.join(" · "),high:Math.max(e.cold?e.cold.high_s:0,e.warm?e.warm.high_s:0)}:null}
function statusText(j){if(j.status==="queued")return"요청을 받았습니다. "+(j.ahead?"앞선 작업 "+j.ahead+"건이 끝나기를 기다리고 있습니다.":"곧 시작합니다.");
 if(j.status==="cancel_requested")return j.cancel_mode==="interrupt"?"취소 요청됨 · 생성을 멈추는 중입니다. 아직 취소가 끝나지 않았습니다.":"취소 요청됨 · 지금 하던 계산이 끝나기를 기다립니다. 끝나도 그 결과는 대화에 넣지 않습니다.";
 return PH[j.phase]||"처리 중입니다."}
function jobLine(j){const d=document.createElement("div");d.className="m a st jc"+(SEENJ.has(j.job_id)?"":" jnew");SEENJ.add(j.job_id);d.dataset.job=j.job_id;d.dataset.created=j.created||"";d.setAttribute("role","status");d.setAttribute("aria-live","polite");
 const t=document.createElement("div");t.className="jt";t.textContent=statusText(j);d.appendChild(t);
 const img=j.phase==="model_prep"||j.phase==="generating"||j.phase==="saving",ph=document.createElement("div");ph.className="jph"+(img?" big":"");ph.setAttribute("aria-hidden","true");d.appendChild(ph);
 const el=document.createElement("div");el.className="jel";el.dataset.el="1";el.textContent="경과 "+fmtS(elapsedOf(j));d.appendChild(el);
 if(img&&j.status==="running"){const e=estOf(),x=document.createElement("div");x.className="jest";
  x.textContent=e?("예상 시간(같은 모델·해상도·단계 수의 실제 실행 기록): "+e.text):"예상 시간: 같은 설정의 실행 기록이 부족해 표시하지 않습니다.";
  if(e&&elapsedOf(j)>e.high)x.textContent+=" · 예상보다 오래 걸리고 있습니다. 서버 작업은 계속 진행 중입니다.";d.appendChild(x)}
 if(j.phase==="generating"&&j.status==="running"){const n=document.createElement("div");n.className="jnote";n.textContent="기다리는 동안 기존 결과를 열어 보거나 입력할 수 있습니다. 진행률은 측정할 수 없어 표시하지 않습니다.";d.appendChild(n)}
 if(j.status!=="cancel_requested"){const c=document.createElement("button");c.type="button";c.textContent="취소 요청";c.setAttribute("aria-label","이 작업 취소 요청");c.onclick=()=>cancel(j.job_id);d.appendChild(c)}return d}
function dismissed(){try{return JSON.parse(sessionStorage.getItem("cont.dj")||"[]")}catch(e){return[]}}
function doneLine(j){const d=document.createElement("div");d.className="m a jc jdone"+(SEENJ.has("d"+j.job_id)?"":" jnew");SEENJ.add("d"+j.job_id);d.dataset.job=j.job_id;d.setAttribute("role","status");
 const msg={cancelled:"취소 완료. 이 작업의 결과는 대화에 넣지 않았고 기존 결과는 그대로입니다.",failed:"작업이 실패했습니다"+(j.error?": "+j.error:"")+". 입력한 내용과 기존 결과는 그대로입니다.",interrupted:"서버가 다시 시작되어 이 작업은 중단됐습니다. 자동으로 다시 실행하지 않았습니다. 필요하면 다시 요청해 주세요."}[j.status];
 const t=document.createElement("div");t.className="jt";t.textContent=msg;d.appendChild(t);
 const c=document.createElement("button");c.type="button";c.textContent="닫기";c.onclick=()=>{try{sessionStorage.setItem("cont.dj",JSON.stringify(dismissed().concat(j.job_id)))}catch(e){}d.remove()};d.appendChild(c);
 const r=document.createElement("button");r.type="button";r.textContent="같은 내용 다시 요청";r.onclick=()=>{$("t").value=j.text.slice(0,400);$("t").focus()};d.appendChild(r);return d}
function setConn(ok){let b=$("conn");if(!b){b=document.createElement("div");b.id="conn";b.hidden=true;b.setAttribute("role","status");b.className="conn";log.parentNode.insertBefore(b,log)}
 if(ok&&lost){lost=false;b.textContent="다시 연결됐습니다. 작업 상태를 불러왔습니다.";setTimeout(()=>{if(!lost)b.hidden=true},3000);b.hidden=false}
 else if(!ok){lost=true;b.hidden=false;b.textContent="서버와 연결이 끊겼습니다. 서버에서 진행 중인 작업은 계속될 수 있어 실패로 보지 않습니다. 다시 연결하는 중입니다(같은 작업 ID로 상태를 복구합니다)."}}
setInterval(()=>{for(const e of document.querySelectorAll("[data-el]")){const c=+e.closest("[data-created]").dataset.created;if(c&&SNAP.now)e.textContent="경과 "+fmtS((SNAP.now-c)+(Date.now()-SNAP.at)/1000)}},1000);
function paint(s){const keep=near(),top=log.scrollTop;log.textContent="";total=s.results_total||s.images_total||0;$("gn").textContent=total?"("+total+")":"";
 const pid=s.project.id;
 SNAP={now:(s.jobs||{}).server_time||0,est:s.estimates||{},gen:s.generator||null,at:Date.now()};
 const allAct=((s.jobs&&s.jobs.active)||[]).filter(j=>(j.project||s.projects[0].id)===pid),here=j=>{const lk=j.link||{},t=lk.thread;return t===undefined||t===null?((s.thread===null||s.thread===undefined)&&(lk.epoch===undefined||lk.epoch===s.epoch)):t===s.thread},act=allAct.filter(here);lastJobs=allAct;THR=s.thread;PJ=pid;try{sessionStorage.setItem("cont.project",pid)}catch(e){}
 $("pn").textContent=s.points_total?"("+s.points_total+")":"";const br=$("brn");br.hidden=!s.branched;br.textContent=s.branched?"이 대화 흐름 밖에 다른 갈래 "+s.other_turns+"턴이 저장되어 있습니다. '검토 지점'에서 이어 하기로 오갈 수 있고, 어느 쪽도 지워지지 않습니다.":"";
 const sel=$("pj");if(sel.dataset.n!==String(s.projects.length)||sel.value!==pid){sel.textContent="";for(const p of s.projects){const o=document.createElement("option");o.value=p.id;o.textContent=p.name+" ("+p.id+")";sel.appendChild(o)}sel.value=pid;sel.dataset.n=String(s.projects.length)}
 if(!s.turns.length&&!act.length){log.innerHTML="";log.appendChild(emptyState())}
 const imgs=s.turns.filter(t=>t.kind==="image"||t.kind==="scene"||t.kind==="structure").map(t=>Object.assign({project:pid,version:1,parent:null},t.kind==="scene"?t.data.scene:t.kind==="structure"?t.data.structure:Object.assign({kind:"image"},t.data.image)));
 if(s.turns_more)add("a","(이전 대화 "+(s.turns_total-s.turns.length)+"턴은 저장되어 있으며 이 화면에는 최근 "+s.turns.length+"턴만 보입니다.)");
 SEEN={};for(const r of imgs)if(r.kind==="structure"&&r.target_id)SEEN[r.target_id]=r.version;const lastTurn=s.turns[s.turns.length-1];
 for(const t of s.turns){if(t.text)add("u",t.text);const d=add("a"+(t.kind==="refused"?" refused":""),t.reply);if(t.seq&&t.seq!==s.head&&t.kind!=="refused"){const cb=document.createElement("button");cb.type="button";cb.textContent="여기서 이어가기";cb.setAttribute("aria-label","이 답변에서 이어가기(원래 흐름은 지워지지 않습니다)");cb.onclick=()=>threadOp("/api/thread/continue",{turn:t.seq});d.appendChild(document.createElement("br"));d.appendChild(cb)}
  if(t===lastTurn&&t.data&&Array.isArray(t.data.choices)&&!act.length){const bx=document.createElement("div");bx.className="chs";for(const c of t.data.choices){const b=document.createElement("button");b.type="button";b.textContent=c.label;b.onclick=()=>send(c.text,c.resolve?{resolve:c.resolve}:null);bx.appendChild(b)}d.appendChild(bx)}if(t.kind==="image")d.appendChild(card(imgs.find(x=>x.id===t.data.image.id),imgs));else if(t.kind==="scene")d.appendChild(card(imgs.find(x=>x.id===t.data.scene.id),imgs));else if(t.kind==="structure")d.appendChild(card(imgs.find(x=>x.id===t.data.structure.id),imgs))}
 for(const j of act){add("u",j.text);log.appendChild(jobLine(j))}
 {const ds=dismissed();for(const j of((s.jobs&&s.jobs.recent)||[]).filter(j=>(j.project||s.projects[0].id)===pid&&["cancelled","failed","interrupted"].includes(j.status)&&!ds.includes(j.job_id)))log.appendChild(doneLine(j))}
 if(keep||pending){log.scrollTop=log.scrollHeight;pending=null}else log.scrollTop=top;
 $("caps").innerHTML=s.capabilities.map(c=>'<div class="cap1"><b>'+esc(c.name)+'</b><span class="st '+(c.state==="연결됨"?"on":"")+'">'+esc(c.state)+'</span><small>'+esc(c.note)+'</small></div>').join("");
 const rec=((s.jobs&&s.jobs.recent)||[]).slice().reverse();
 $("env").innerHTML=esc("배포: "+s.build+" · LLM: "+(s.llm||"연결 안 됨")+(s.saved?" · 대화 기록 저장됨":" · 저장 안 함")+" · 대기열 최대 "+((s.jobs||{}).queue_max||"-")+"건 · 같은 요청 ID 중복 방지는 최근 "+((s.jobs||{}).keep_jobs||"-")+"건 기록 안에서만")
  +(rec.length?'<div class="jl"><b>최근 작업</b>'+rec.map(j=>'<div>'+esc(j.job_id+" · "+j.status+(j.error?" · "+j.error:"")+(j.notes&&j.notes.length?" · "+j.notes.join(" / "):""))+'</div>').join("")+'</div>':"")
  +((s.jobs||{}).persist_error?'<div class="jl">작업 기록 저장 실패: '+esc(s.jobs.persist_error)+'</div>':"");
 notifyDone(s,pid);$("jbn").textContent=allAct.length?"("+allAct.length+" 진행)":"";
 if(allAct.length&&!poll)poll=setInterval(load,1000);if(!allAct.length&&poll&&!lost){clearInterval(poll);poll=null}}
try{const sy=new URLSearchParams(location.search).get("say");if(sy){$("t").value=sy.slice(0,400)}}catch(e){}
let THR=null;
function toast(msg,actions){const t=$("toast");t.textContent="";const m=document.createElement("div");m.textContent=msg;t.appendChild(m);for(const a of actions||[]){const b=document.createElement("button");b.type="button";b.textContent=a.label;b.onclick=()=>{a.fn();t.hidden=true};t.appendChild(b)}const x=document.createElement("button");x.type="button";x.textContent="닫기";x.onclick=()=>{t.hidden=true};t.appendChild(x);t.hidden=false}
function notified(){try{return JSON.parse(sessionStorage.getItem("cont.nt")||"[]")}catch(e){return[]}}
function notifyDone(s,pid){const seen=notified();let ch=false;for(const j of((s.jobs&&s.jobs.recent)||[])){if((j.project||s.projects[0].id)!==pid||seen.includes(j.job_id))continue;
  const th=(j.result||{}).thread??(j.link||{}).thread,elsewhere=th!==undefined&&th!==null&&th!==s.thread;
  if(j.status==="completed"&&elsewhere){seen.push(j.job_id);ch=true;toast("다른 대화에서 요청한 작업이 끝났습니다: "+((j.link||{}).request_text||j.text).slice(0,40),[{label:"결과 열기",fn:()=>openJobResult(j)},{label:"이 대화에 연결",fn:()=>linkJob(j.job_id)}])}
  else if(["failed","blocked","interrupted"].includes(j.status)&&elsewhere){seen.push(j.job_id);ch=true;toast("다른 대화의 작업이 끝나지 못했습니다("+j.status+"): "+(j.error||""),[{label:"작업함",fn:()=>openBox()}])}
  else if(j.status==="completed"||["failed","blocked","interrupted","cancelled"].includes(j.status)){seen.push(j.job_id);ch=true}}
 if(ch)try{sessionStorage.setItem("cont.nt",JSON.stringify(seen.slice(-200)))}catch(e){}}
async function threadOp(path,body){try{const r=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(Object.assign({project:PJ},body||{}))});const j=await r.json();if(!r.ok){toast(j.error||"처리하지 못했습니다");return null}pending=true;paint(j);return j}catch(e){toast("서버에 연결하지 못했습니다");return null}}
async function linkJob(id){const j=await threadOp("/api/thread/link",{job_id:id});if(j)toast("이 대화에 결과 참조를 연결했습니다. 이어서 말씀하실 수 있습니다.")}
async function openJobResult(j){const rid=(j.result||{}).image_id||(j.result||{}).scene_id||(j.result||{}).structure_id;if(!rid)return;try{const r=await (await fetch(U("/api/result/"+rid))).json();ConT.viewer.open([item(r)],0,$("jb"))}catch(e){toast("결과를 열지 못했습니다")}}
async function openBox(){const [a,b]=await Promise.all([fetch(U("/api/threads")).then(r=>r.json()),fetch(U("/api/jobs")).then(r=>r.json())]);
 const T=$("jbt");T.textContent="";for(const t of a.threads){const d=document.createElement("div");d.className="rowj";d.innerHTML='<span class="'+(t.current?"mine":"")+'">'+esc(t.title||"(제목 없음)")+(t.current?" · 지금 대화":"")+'</span><small>턴 '+t.turns+'개</small>';const c=document.createElement("button");c.type="button";c.textContent="이 대화로 이동";c.disabled=t.current;c.onclick=async()=>{if(await threadOp("/api/thread/continue",{turn:t.tip}))ConT.modal.close($("jbx"))};const w=document.createElement("div");w.className="acts";w.appendChild(c);d.appendChild(w);T.appendChild(d)}
 if(!a.threads.length)T.textContent="아직 대화가 없습니다.";
 const L=$("jbl");L.textContent="";for(const j of b.jobs){const d=document.createElement("div");d.className="rowj";const lk=j.link||{};const th=(j.result||{}).thread??lk.thread;
  d.innerHTML='<span>'+esc((lk.request_text||j.text).slice(0,60))+'</span><small>'+esc(j.status+(j.wait_reason?" · "+j.wait_reason:"")+(j.error?" · "+j.error:"")+" · "+j.job_id+(th?" · 원래 대화 #"+th:" · 새 대화")+(lk.target_id?" · 대상 "+lk.target_id+(lk.base_version?" v"+lk.base_version:""):""))+'</small>';
  const w=document.createElement("div");w.className="acts";
  if(j.status==="completed"&&(j.result||{}).turn_seq){const o=document.createElement("button");o.type="button";o.textContent="결과 열기";o.onclick=()=>openJobResult(j);w.appendChild(o);if(th!==THR){const k=document.createElement("button");k.type="button";k.textContent="이 대화에 연결";k.onclick=async()=>{await linkJob(j.job_id);ConT.modal.close($("jbx"))};w.appendChild(k)}}
  if(["queued","running"].includes(j.status)){const k=document.createElement("button");k.type="button";k.textContent="취소 요청";k.onclick=()=>cancel(j.job_id);w.appendChild(k)}
  if(["queued","running","completed"].includes(j.status)){const k=document.createElement("button");k.type="button";k.textContent="이 작업 뒤에 이어서 요청";k.onclick=()=>{AFTER=j.job_id;ConT.modal.close($("jbx"));$("t").placeholder="이 작업이 성공한 뒤에 실행할 요청을 입력하세요";$("t").focus()};w.appendChild(k)}
  d.appendChild(w);L.appendChild(d)}
 if(!b.jobs.length)L.textContent="아직 작업이 없습니다.";ConT.modal.open($("jbx"),$("jb"))}
let AFTER=null;
$("nt").onclick=()=>threadOp("/api/thread/new",{});$("jb").onclick=()=>openBox();$("jbxx").onclick=()=>ConT.modal.close($("jbx"));$("jbx").addEventListener("mousedown",e=>{if(e.target===$("jbx"))ConT.modal.close($("jbx"))});
async function load(){try{const r=await fetch(U("/api/state"));if(!r.ok)throw new Error("state");const j=await r.json();setConn(true);paint(j)}catch(e){setConn(false);if(!poll)poll=setInterval(load,2000)}}
function rid(){const a=new Uint8Array(12);crypto.getRandomValues(a);return"req-"+Array.from(a,x=>x.toString(16).padStart(2,"0")).join("")}
async function post(body,tries){for(let i=0;i<tries;i++){try{return await fetch("/api/turn",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(Object.assign({project:PJ},body))})}catch(e){await new Promise(r=>setTimeout(r,800))}}return null}
async function cancel(id){try{paint((await (await fetch("/api/job/"+id+"/cancel",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"})).json()))}catch(e){}}
let SEEN={};
(function(){const sh=document.querySelector(".shell"),sb=$("sb");let closed=innerWidth<=760;try{const v=localStorage.getItem("cont.side");if(v!==null)closed=v==="0"}catch(e){}
 function set(c){closed=c;sh.classList.toggle("closed",c);sb.setAttribute("aria-expanded",String(!c));try{localStorage.setItem("cont.side",c?"0":"1")}catch(e){}}set(closed);sb.onclick=()=>set(!closed)})();
async function send(over,extra){if(busy)return;const v=(over||$("t").value).trim();if(!v)return;busy=true;
 const id=rid();pending=true;
 try{const r=await post(Object.assign({text:v,request_id:id,seen:SEEN},AFTER?{after:AFTER}:{},extra||{}),3);AFTER=null;$("t").placeholder="무엇이든 말씀해 보세요";                         // 응답을 잃으면 같은 요청 ID로 다시 보내므로 두 번 만들어지지 않는다
  if(!r){add("a refused","서버에 연결하지 못했습니다. 요청이 등록됐는지 같은 요청 ID로 상태를 다시 확인합니다(다시 보내도 두 번 만들어지지 않습니다).");setConn(false);if(!poll)poll=setInterval(load,2000);await load()}
  else{const j=await r.json();if(!r.ok){add("a refused",j.error||"요청을 처리하지 못했습니다")}else{if(!over)$("t").value="";paint(j)}}}
 catch(e){add("a refused","요청을 처리하지 못했습니다")}
 busy=false;$("t").focus()}
async function galMore(reset){if(reset){galItems=[];galOff=0;$("galg").textContent=""}
 const j=await (await fetch(U("/api/results?offset="+galOff+"&limit=24"))).json();galOff+=j.results.length;
 for(const r of j.results){galItems.push(r);const sc=r.kind==="scene",st=r.kind==="structure",b=document.createElement("button");b.type="button";b.setAttribute("aria-label",(st?"구조 단면 ":sc?"장면 ":"이미지 ")+num(r.id)+" 크게 보기");
  b.innerHTML='<img loading="lazy" decoding="async" alt="" src="'+R.thumb(r)+'"><span>'+(st?esc(r.name)+" ":sc?"장면 ":"이미지 ")+(st?"":esc(num(r.id)))+(r.version>1?" v"+r.version:"")+' '+(st?R.stbadge(r):sc?sbadge(r):badge(r))+(r.status&&r.status!=="ok"&&r.status!=="unsaved"?' <span class="badge fake">'+(r.status==="missing"?"파일 없음":"파일이 바뀜")+'</span>':"")+(r.recovered?' <span class="badge">복구됨</span>':"")+'</span>';
  b.onclick=()=>ConT.viewer.open(galItems.map(item),galItems.indexOf(r),b);$("galg").appendChild(b)}
 $("galn").textContent=j.total?(galOff+" / "+j.total+"건"):"아직 만든 결과가 없습니다";$("galm").hidden=galOff>=j.total}
$("f").addEventListener("submit",e=>{e.preventDefault();send()});
$("t").addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();send()}});
$("gb").onclick=async e=>{await galMore(true);ConT.modal.open($("gal"),e.currentTarget)};$("galm").onclick=()=>galMore(false);$("galx").onclick=()=>ConT.modal.close($("gal"));
$("ib").onclick=e=>ConT.modal.open($("inf"),e.currentTarget);$("infx").onclick=()=>ConT.modal.close($("inf"));
for(const id of ["gal","inf"])$(id).addEventListener("mousedown",e=>{if(e.target===$(id))ConT.modal.close($(id))});
$("pj").onchange=()=>{PJ=$("pj").value;try{sessionStorage.setItem("cont.project",PJ)}catch(e){}load()};
$("np").onclick=async()=>{const n=prompt("새 프로젝트 이름");if(!n)return;const r=await fetch("/api/project",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({name:n})});const j=await r.json();if(!r.ok){add("a refused",j.error||"만들지 못했습니다");return}PJ=j.new_project.id;await load()};
document.addEventListener("cont:results-changed",load);
async function ptsMore(reset){if(reset){ptsOff=0;$("ptsl").textContent=""}const j=await (await fetch(U("/api/points?offset="+ptsOff+"&limit=24"))).json();ptsOff+=j.points.length;
 for(const p of j.points){const d=document.createElement("div");d.className="cap1";const sel=p.selection&&p.selection.result_id;
  d.innerHTML='<b>'+esc(p.label)+'</b> <span class="st">'+esc(p.id)+'</span><small>대화 '+p.turn_count+'턴 위치'+(p.subject?" · 대상: "+esc(p.subject.kind==="scene"||p.subject.kind==="structure"?p.subject.name:"이미지"):" · 대상 없음")+(sel?" · 선택 결과 "+esc(sel)+(p.conditions?" (version "+p.conditions.result_version+")":""):"")+(p.camera?" · 카메라 저장":"")+(p.playback_t?" · 재생 "+p.playback_t.toFixed(1)+"초":"")+'</small>';
  const b=document.createElement("button");b.type="button";b.textContent="여기서 이어 하기";b.onclick=()=>resume(p.id);d.appendChild(b);$("ptsl").appendChild(d)}
 $("ptsm").hidden=ptsOff>=j.total;if(!j.total)$("ptsl").innerHTML='<p class="cap1">아직 저장한 지점이 없습니다.</p>'}
async function resume(id){const r=await fetch("/api/point/"+id+"/resume",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({project:PJ})});const j=await r.json();
 if(!r.ok){alert(j.error||"이어 하지 못했습니다");return}ConT.modal.close($("pts"));paint(j);
 if(j.warnings&&j.warnings.length)add("a refused",j.warnings.join(" "));
 const sid=j.restore&&j.restore.selection&&j.restore.selection.result_id;
 if(sid){const all=(await (await fetch(U("/api/results?limit=100"))).json()).results,i=all.findIndex(x=>x.id===sid);
  if(i>=0){const c=j.restore.camera||{};ConT.viewer.open(all.map(item),i,$("pb"),j.restore.camera||j.restore.selection.parts.length?Object.assign({},c,{playback_t:j.restore.playback_t,parts:j.restore.selection.parts}):null)}}}
$("pb").onclick=async e=>{await ptsMore(true);ConT.modal.open($("pts"),e.currentTarget)};$("ptsm").onclick=()=>ptsMore(false);$("ptsx").onclick=()=>ConT.modal.close($("pts"));
$("ptsn").onclick=async()=>{const r=await fetch("/api/point",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({project:PJ,label:""})});if(r.ok){await ptsMore(true);load()}};
$("pts").addEventListener("mousedown",e=>{if(e.target===$("pts"))ConT.modal.close($("pts"))});
load();
</script></body></html>"""

if __name__ == "__main__":
    main()
