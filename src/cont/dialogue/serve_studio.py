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

from cont.dialogue.studio_chat import MAX_TEXT, StudioSession
from cont.dialogue.studio_jobs import JobError, QueueFull, RequestConflict, StudioJobs
from cont.view.result_viewer import CSS as VIEWER_CSS, HTML as VIEWER_HTML, JS as VIEWER_JS
from cont.view.switcher import with_switcher
from cont.view.workspaces import fab_page, physics_page

MAX_BODY = 4000


class StudioApp:
    """화면 상태·작업 관리. 모델 실행은 작업 관리자의 실행기 하나가 하고, 요청 처리 스레드는 모델 실행을 기다리지 않는다(wait 요청 제외)."""

    def __init__(self, session: StudioSession, build: str = "", jobs: StudioJobs | None = None):
        self.session, self.build = session, build or os.environ.get("CONT_BUILD_ID", "") or "개발 검토본(배포 이름 미지정)"
        self.jobs = jobs or StudioJobs(session.root, self._execute)

    def _execute(self, job: dict[str, Any], ctx: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        t = self.session.run_turn(job["text"], ctx)
        d = t.to_dict()
        res: dict[str, Any] = {"kind": t.kind}
        if t.kind == "image":
            res["image_id"] = t.data["image"]["id"]
        return res, d

    def snapshot(self) -> dict[str, Any]:
        return {**self.session.state_json(), "jobs": self.jobs.snapshot(), "build": self.build}


NAV = {"studio": "/", "physics": "/physics", "fab": "/fab"}     # 세 작업 공간은 한 서버 안의 주소로 오간다


def make_handler(app: StudioApp, port: int):
    pages = {"/": with_switcher(PAGE, "studio", NAV).encode("utf-8"),
             "/physics": with_switcher(physics_page(), "physics", NAV).encode("utf-8"),
             "/fab": with_switcher(fab_page(), "fab", NAV).encode("utf-8")}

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

        def do_GET(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            path = "/" if path == "/index.html" else path
            if path == "/favicon.ico":                      # 아이콘은 없다. 브라우저 콘솔에 404 오류가 남지 않게 빈 응답
                self.send_response(204)
                self.send_header("Content-Length", "0")
                return self.end_headers()
            if path in pages:
                return self._send(200, pages[path], "text/html; charset=utf-8")
            if path == "/api/state":
                return self._json(200, app.snapshot())
            m = re.fullmatch(r"/api/job/(job-[0-9a-f]{12})", path)
            if m:
                j = app.jobs.get(m.group(1))
                return self._json(200, j) if j else self._json(404, {"error": "그 작업이 없습니다"})
            if path == "/api/images":
                q = parse_qs(urlsplit(self.path).query)
                try:
                    off, lim = int(q.get("offset", ["0"])[0]), int(q.get("limit", ["24"])[0])
                except ValueError:
                    return self._json(400, {"error": "offset·limit은 정수여야 합니다"})
                return self._json(200, app.session.images(off, lim))
            m = re.fullmatch(r"/api/image/([A-Za-z0-9-]+)", path)
            if m:
                png = app.session.image_bytes(m.group(1))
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
                return self._json(200, {"job": j, **app.snapshot()}) if j else self._json(404, {"error": "그 작업이 없습니다"})
            if path != "/api/turn":
                return self._send(404, b"not found", "text/plain")
            d = self._body()
            text = d.get("text") if d else None
            if not isinstance(text, str) or not text.strip():
                return self._json(400, {"error": "말을 입력하세요"})
            rid = d.get("request_id")
            if rid is not None and not isinstance(rid, str):
                return self._json(400, {"error": "요청 ID 형식이 맞지 않습니다"})
            try:
                job, created = app.jobs.submit(text.strip()[:MAX_TEXT], rid)
            except QueueFull as e:
                return self._json(429, {"error": str(e)})
            except RequestConflict as e:
                return self._json(409, {"error": str(e)})
            except JobError as e:
                return self._json(400, {"error": str(e)})
            if d.get("wait") is True:                                      # 시험·스크립트용: 끝날 때까지 기다린 뒤 턴을 함께 돌려준다
                done = app.jobs.wait(job["job_id"]) or job
                return self._json(200, {"turn": done.get("turn"), "job": {k: v for k, v in done.items() if k != "turn"}, **app.snapshot()})
            return self._json(202 if created else 200, {"job": job, "duplicate": not created, **app.snapshot()})

        def log_message(self, *_: Any) -> None:
            pass

    return Handler


def ollama_unloader(provider: Any):
    """Ollama가 들고 있는 LLM을 GPU에서 내리는 함수. 실제 호출은 cont.llm 어댑터 안에 있다(규칙 7). 주소를 모르면 None."""
    from cont.llm.providers import ollama_unload_fn
    return ollama_unload_fn(provider)


def make_server(session: StudioSession, port: int = 8771, build: str = "", jobs: StudioJobs | None = None) -> ThreadingHTTPServer:
    app = StudioApp(session, build, jobs)
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app, port))
    srv.studio_app = app  # type: ignore[attr-defined]
    return srv


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", required=True, help="대화 기록 폴더(저장소 밖에 두세요)")
    ap.add_argument("--port", type=int, default=8771)
    ap.add_argument("--llm", nargs="?", const="", default=None, metavar="공급자", help="대화에 쓸 LLM (이름을 비우면 기본 공급자)")
    ap.add_argument("--generator", default="fake", help="이미지 생성기 이름(기본 fake — 가짜 자리표시 그림이며 화면에도 그렇게 표시된다). 이미지를 끄려면 none")
    ap.add_argument("--sequential-gpu", action="store_true", help="이미지를 만들기 전에 LLM을 GPU에서 내리고, 만든 뒤 이미지 모델을 내린다(GPU 메모리가 둘을 함께 담지 못할 때)")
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
    srv = make_server(StudioSession(provider, root=a.root, generator=gen, before_image=before, after_image=after), a.port, a.build)
    print(f"http://127.0.0.1:{a.port}  (끝내기: Ctrl+C)  LLM: {getattr(provider, 'name', '연결 안 됨')}  이미지: {getattr(gen, 'name', '없음')}{'' if gen is None else (' (실제)' if getattr(gen, 'real', False) else ' (가짜)')}  폴더: {a.root}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


PAGE_CSS = """
.m.st{color:var(--sub,#596674);font-size:.92em}.m.st button{font:inherit;padding:2px 10px;border:1px solid var(--line,#E2E7E7);border-radius:8px;background:#fff;cursor:pointer}
.jl{margin-top:10px;font-size:.85em;color:var(--sub,#596674)}.jl div{overflow-wrap:anywhere}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.6 system-ui,"Malgun Gothic","Apple SD Gothic Neo",sans-serif}
main{display:flex;flex-direction:column;height:calc(100dvh - var(--psw,0px));max-width:880px;margin:0 auto;padding:0 16px}
.bar{display:flex;align-items:center;gap:8px;padding:12px 0 8px}.bar h1{font-size:18px;margin:0;flex:1}
#log{flex:1;overflow:auto;padding:8px 2px 16px;display:flex;flex-direction:column;gap:12px;min-height:200px}
.empty{margin:auto;text-align:center;color:var(--sub)}.empty b{display:block;font-size:22px;color:var(--ink);margin-bottom:6px}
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
<main>
<div class="bar"><h1>대화</h1><button type="button" id="gb">결과 모음 <span id="gn"></span></button><button type="button" id="ib">실행 정보</button></div>
<div id="log" role="log" aria-live="polite"></div>
<form id="f"><textarea id="t" rows="1" maxlength="600" placeholder="무엇이든 말씀해 보세요" aria-label="말 입력"></textarea><button id="b" class="pri" type="submit">보내기</button></form>
</main>
<div class="ov" id="gal" role="dialog" aria-modal="true" aria-labelledby="galt" hidden><div class="box"><header><h2 id="galt">결과 모음</h2><button type="button" id="galx" aria-label="닫기">닫기</button></header>
 <div class="gal" id="galg"></div><div class="vtools"><span id="galn" class="badge"></span><span class="sp"></span><button type="button" id="galm">더 보기</button></div></div></div>
<div class="ov" id="inf" role="dialog" aria-modal="true" aria-labelledby="inft" hidden><div class="box" style="width:min(560px,100%)"><header><h2 id="inft">지금 할 수 있는 일과 실행 정보</h2><button type="button" id="infx" aria-label="닫기">닫기</button></header>
 <div class="pane"><div id="caps"></div><div id="env"></div></div></div></div>
""" + VIEWER_HTML + """
<script>""" + VIEWER_JS + r"""
const $=id=>document.getElementById(id),log=$("log"),esc=ConT.esc;let busy=false,total=0,galItems=[],galOff=0;
const num=id=>String(parseInt((id.match(/^img-(\d+)-/)||[0,0])[1],10));
const badge=r=>r.real?'<span class="badge real">실제 생성</span>':'<span class="badge fake">가짜 자리표시 그림(실제 이미지 아님)</span>';
function item(r){return{kind:"image",src:"/api/image/"+r.id,title:"이미지 "+num(r.id),badge:badge(r),alt:r.prompt,filename:r.id+".png",
 info:[["결과 ID",r.id],["구분",r.real?"실제 생성":"가짜 자리표시 그림(실제 이미지 아님)"],["모델",r.model],["seed",r.seed],["크기",r.width+"×"+r.height],["해시(sha256)",r.sha256],["요청 묘사",r.prompt]]}}
function near(){return log.scrollHeight-log.scrollTop-log.clientHeight<80}
function add(cls,txt){const d=document.createElement("div");d.className="m "+cls;d.textContent=txt;log.appendChild(d);return d}
function card(r,list){const b=document.createElement("button");b.type="button";b.className="rc";b.setAttribute("aria-label","이미지 "+num(r.id)+" 크게 보기");
 b.innerHTML='<img loading="lazy" decoding="async" alt="" src="/api/image/'+esc(r.id)+'"><span class="cap">'+badge(r)+'<span>이미지 '+esc(num(r.id))+' · '+esc(r.model)+'</span><span class="go">크게 보기</span></span>';
 b.onclick=()=>ConT.viewer.open(list.map(item),list.indexOf(r),b);return b}
const PH={llm:"답하는 중",model_prep:"모델 준비 중",generating:"이미지 생성 중",saving:"결과 저장 중"};
let poll=null,lastJobs=[],pending=null;
function statusText(j){if(j.status==="queued")return"순서를 기다리는 중"+(j.ahead?"(앞에 "+j.ahead+"건)":"");
 if(j.status==="cancel_requested")return j.cancel_mode==="interrupt"?"취소 요청됨 · 생성을 멈추는 중":"취소 요청됨 · 현재 계산 종료 대기";
 return(PH[j.phase]||"처리 중")+(j.phase==="generating"?" · 다른 결과를 보면서 기다릴 수 있어요.":"")}
function jobLine(j){const d=document.createElement("div");d.className="m a st";d.dataset.job=j.job_id;d.setAttribute("role","status");
 d.appendChild(document.createTextNode(statusText(j)+"　"));
 if(j.status!=="cancel_requested"){const c=document.createElement("button");c.type="button";c.textContent="취소";c.onclick=()=>cancel(j.job_id);d.appendChild(c)}return d}
function paint(s){const keep=near(),top=log.scrollTop;log.textContent="";total=s.images_total||0;$("gn").textContent=total?"("+total+")":"";
 const act=(s.jobs&&s.jobs.active)||[];lastJobs=act;
 if(!s.turns.length&&!act.length){log.innerHTML='<div class="empty"><b>안녕하세요.</b>무엇을 함께 살펴볼까요?</div>'}
 const imgs=s.turns.filter(t=>t.kind==="image").map(t=>t.data.image);
 for(const t of s.turns){if(t.text)add("u",t.text);const d=add("a"+(t.kind==="refused"?" refused":""),t.reply);if(t.kind==="image")d.appendChild(card(t.data.image,imgs))}
 for(const j of act){add("u",j.text);log.appendChild(jobLine(j))}
 if(keep||pending){log.scrollTop=log.scrollHeight;pending=null}else log.scrollTop=top;
 $("caps").innerHTML=s.capabilities.map(c=>'<div class="cap1"><b>'+esc(c.name)+'</b><span class="st '+(c.state==="연결됨"?"on":"")+'">'+esc(c.state)+'</span><small>'+esc(c.note)+'</small></div>').join("");
 const rec=((s.jobs&&s.jobs.recent)||[]).slice().reverse();
 $("env").innerHTML=esc("배포: "+s.build+" · LLM: "+(s.llm||"연결 안 됨")+(s.saved?" · 대화 기록 저장됨":" · 저장 안 함")+" · 대기열 최대 "+((s.jobs||{}).queue_max||"-")+"건")
  +(rec.length?'<div class="jl"><b>최근 작업</b>'+rec.map(j=>'<div>'+esc(j.job_id+" · "+j.status+(j.error?" · "+j.error:"")+(j.notes&&j.notes.length?" · "+j.notes.join(" / "):""))+'</div>').join("")+'</div>':"")
  +((s.jobs||{}).persist_error?'<div class="jl">작업 기록 저장 실패: '+esc(s.jobs.persist_error)+'</div>':"");
 if(act.length&&!poll)poll=setInterval(load,1000);if(!act.length&&poll){clearInterval(poll);poll=null}}
async function load(){try{paint(await (await fetch("/api/state")).json())}catch(e){}}
function rid(){const a=new Uint8Array(12);crypto.getRandomValues(a);return"req-"+Array.from(a,x=>x.toString(16).padStart(2,"0")).join("")}
async function post(body,tries){for(let i=0;i<tries;i++){try{return await fetch("/api/turn",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)})}catch(e){await new Promise(r=>setTimeout(r,800))}}return null}
async function cancel(id){try{paint((await (await fetch("/api/job/"+id+"/cancel",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"})).json()))}catch(e){}}
async function send(){if(busy)return;const v=$("t").value.trim();if(!v)return;busy=true;
 const id=rid();pending=true;
 try{const r=await post({text:v,request_id:id},3);                         // 응답을 잃으면 같은 요청 ID로 다시 보내므로 두 번 만들어지지 않는다
  if(!r){add("a refused","서버에 연결하지 못했습니다. 작업이 등록됐는지 상태를 다시 확인합니다.");await load()}
  else{const j=await r.json();if(!r.ok){add("a refused",j.error||"요청을 처리하지 못했습니다")}else{$("t").value="";paint(j)}}}
 catch(e){add("a refused","요청을 처리하지 못했습니다")}
 busy=false;$("t").focus()}
async function galMore(reset){if(reset){galItems=[];galOff=0;$("galg").textContent=""}
 const j=await (await fetch("/api/images?offset="+galOff+"&limit=24")).json();galOff+=j.images.length;
 for(const r of j.images){galItems.push(r);const b=document.createElement("button");b.type="button";b.setAttribute("aria-label","이미지 "+num(r.id)+" 크게 보기");
  b.innerHTML='<img loading="lazy" decoding="async" alt="" src="/api/image/'+esc(r.id)+'"><span>이미지 '+esc(num(r.id))+' '+badge(r)+'</span>';
  b.onclick=()=>ConT.viewer.open(galItems.map(item),galItems.indexOf(r),b);$("galg").appendChild(b)}
 $("galn").textContent=j.total?(galOff+" / "+j.total+"장"):"아직 만든 이미지가 없습니다";$("galm").hidden=galOff>=j.total}
$("f").addEventListener("submit",e=>{e.preventDefault();send()});
$("t").addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();send()}});
$("gb").onclick=async e=>{await galMore(true);ConT.modal.open($("gal"),e.currentTarget)};$("galm").onclick=()=>galMore(false);$("galx").onclick=()=>ConT.modal.close($("gal"));
$("ib").onclick=e=>ConT.modal.open($("inf"),e.currentTarget);$("infx").onclick=()=>ConT.modal.close($("inf"));
for(const id of ["gal","inf"])$(id).addEventListener("mousedown",e=>{if(e.target===$(id))ConT.modal.close($(id))});
load();
</script></body></html>"""

if __name__ == "__main__":
    main()
