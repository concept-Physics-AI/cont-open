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
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from cont.dialogue.studio_chat import MAX_TEXT, StudioSession
from cont.view.switcher import with_switcher
from cont.view.workspaces import fab_page, physics_page

MAX_BODY = 4000


class StudioApp:
    def __init__(self, session: StudioSession, build: str = ""):
        self.session, self.lock, self.build = session, threading.Lock(), build or os.environ.get("CONT_BUILD_ID", "") or "개발 검토본(배포 이름 미지정)"

    def snapshot(self) -> dict[str, Any]:
        return {**self.session.state_json(), "build": self.build}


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
            if path in pages:
                return self._send(200, pages[path], "text/html; charset=utf-8")
            if path == "/api/state":
                with app.lock:
                    return self._json(200, app.snapshot())
            m = re.fullmatch(r"/api/image/([A-Za-z0-9-]+)", path)
            if m:
                with app.lock:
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
            if urlsplit(self.path).path != "/api/turn":
                return self._send(404, b"not found", "text/plain")
            d = self._body()
            text = d.get("text") if d else None
            if not isinstance(text, str) or not text.strip():
                return self._json(400, {"error": "말을 입력하세요"})
            if not app.lock.acquire(blocking=False):
                return self._json(409, {"error": "이전 말에 답하는 중입니다. 끝난 뒤 다시 보내세요"})
            try:
                t = app.session.turn(text)
                return self._json(200, {"turn": t.to_dict(), **app.snapshot()})
            finally:
                app.lock.release()

        def log_message(self, *_: Any) -> None:
            pass

    return Handler


def ollama_unloader(provider: Any):
    """Ollama가 들고 있는 LLM을 GPU에서 내리는 함수(keep_alive=0). 이미지 모델에 메모리를 내줄 때 쓴다. 주소를 모르면 None."""
    base, model = getattr(provider, "base_url", ""), getattr(provider, "model", "")
    if not base or not model:
        return None
    root = re.sub(r"/v1/?$", "", base.rstrip("/"))

    def unload() -> None:
        req = urllib.request.Request(root + "/api/generate", data=json.dumps({"model": model, "keep_alive": 0}).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=30).read()
    return unload


def make_server(session: StudioSession, port: int = 8771, build: str = "") -> ThreadingHTTPServer:
    app = StudioApp(session, build)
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


PAGE = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ConT Studio</title><style>
:root{--bg:#F5F7FA;--panel:#fff;--ink:#18385E;--sub:#5B6B7F;--line:#C9D3E0;--sig:#008E94;--bad:#B3261E;--me:#E3F2F3}
@media(prefers-color-scheme:dark){:root{--bg:#10151C;--panel:#171E27;--ink:#E6ECF4;--sub:#9AA9BC;--line:#2B3644;--sig:#38B6BC;--bad:#FF8A80;--me:#14343A}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 system-ui,sans-serif}
main{display:grid;grid-template-columns:minmax(0,1fr) 300px;gap:14px;padding:14px;height:100dvh}
@media(max-width:820px){main{grid-template-columns:1fr;height:auto}}
.card{background:var(--panel);border:1px solid var(--line);border-radius:8px;display:flex;flex-direction:column;min-height:0}
#log{flex:1;overflow:auto;padding:16px;display:flex;flex-direction:column;gap:12px;min-height:260px}
.empty{margin:auto;text-align:center;color:var(--sub)}.empty b{display:block;font-size:20px;color:var(--ink);margin-bottom:6px}
.m{max-width:78ch;padding:9px 13px;border-radius:10px;white-space:pre-wrap;overflow-wrap:anywhere}
.u{align-self:flex-end;background:var(--me)}.a{align-self:flex-start;border:1px solid var(--line)}.a.refused{border-color:var(--bad);color:var(--bad)}
form{display:flex;gap:8px;padding:12px;border-top:1px solid var(--line)}
textarea{flex:1;resize:none;font:inherit;color:inherit;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:8px 10px;height:46px}
button{font:inherit;border:0;border-radius:8px;padding:0 18px;background:var(--sig);color:#fff;cursor:pointer}button:disabled{opacity:.5;cursor:default}
:focus-visible{outline:2px solid var(--sig);outline-offset:2px}
aside{padding:14px;overflow:auto}h2{font-size:14px;margin:0 0 8px}.cap{padding:8px 0;border-top:1px solid var(--line);font-size:13.5px}.cap:first-of-type{border-top:0}
.st{display:inline-block;font-size:12px;padding:0 8px;border-radius:9px;border:1px solid var(--line);margin-left:6px;color:var(--sub)}.st.on{border-color:var(--sig);color:var(--sig)}
.res{border:1px dashed var(--line);border-radius:8px;padding:12px;margin-bottom:14px;color:var(--sub);font-size:13.5px}.cap small{display:block;color:var(--sub)}#env{margin-top:12px;padding-top:10px;border-top:1px solid var(--line);font-size:12.5px;color:var(--sub)}
</style></head><body>
<main>
<section class="card"><div id="log" role="log" aria-live="polite"></div>
<form id="f"><textarea id="t" rows="1" maxlength="600" placeholder="무엇이든 말씀해 보세요" aria-label="말 입력"></textarea><button id="b">보내기</button></form></section>
<aside class="card" aria-label="지금 할 수 있는 일"><h2>결과 영역</h2><div class="res" id="res"></div><h2>지금 할 수 있는 일</h2><div id="caps"></div><div id="env"></div></aside>
</main>
<script>
const $=id=>document.getElementById(id),log=$("log");let busy=false;
function add(cls,txt){const d=document.createElement("div");d.className="m "+cls;d.textContent=txt;log.appendChild(d);log.scrollTop=log.scrollHeight;return d}
function paint(s){log.textContent="";if(!s.turns.length){log.innerHTML='<div class="empty"><b>안녕하세요.</b>무엇을 함께 살펴볼까요?</div>'}
 for(const t of s.turns){if(t.text)add("u",t.text);add("a"+(t.kind==="refused"?" refused":""),t.reply)}
 res(s);$("caps").innerHTML=s.capabilities.map(c=>`<div class="cap"><b>${esc(c.name)}</b><span class="st ${c.state==="연결됨"?"on":""}">${esc(c.state)}</span><small>${esc(c.note)}</small></div>`).join("");
 $("env").textContent="배포: "+s.build+" · LLM: "+(s.llm||"연결 안 됨")+(s.saved?" · 대화 기록 저장됨":" · 저장 안 함")}
function res(s){const el=$("res");const im=[...s.turns].reverse().find(t=>t.kind==="image");
 if(!im){el.textContent=s.capabilities.some(c=>c.name==="이미지 만들기"&&c.state!=="연결 전")?"이미지를 요청하면 여기에 열립니다.":"이미지나 장면이 만들어지면 여기에 열립니다. 아직 연결되지 않았습니다.";return}
 const r=im.data.image;el.innerHTML=`<img src="/api/image/${esc(r.id)}" alt="생성된 이미지" style="max-width:100%;border-radius:6px;display:block;margin-bottom:6px"><small>${r.real?"실제 생성":"가짜 자리표시 그림(실제 이미지 아님)"} · ${esc(r.model)} · seed ${r.seed} · ${esc(r.sha256.slice(0,12))}<br>요청 묘사: ${esc(r.prompt)}</small>`}
function esc(x){return String(x).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]))}
async function load(){paint(await (await fetch("/api/state")).json())}
async function send(){if(busy)return;const v=$("t").value.trim();if(!v)return;busy=true;$("b").disabled=true;
 if(log.querySelector(".empty"))log.textContent="";add("u",v);const w=add("a","답하는 중…");$("t").value="";
 try{const r=await fetch("/api/turn",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({text:v})});const j=await r.json();
  if(!r.ok){w.textContent=j.error||"요청을 처리하지 못했습니다";w.classList.add("refused")}else paint(j)}
 catch(e){w.textContent="서버에 연결하지 못했습니다";w.classList.add("refused")}
 busy=false;$("b").disabled=false;$("t").focus()}
$("f").addEventListener("submit",e=>{e.preventDefault();send()});
$("t").addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();send()}});
load();
</script></body></html>"""

if __name__ == "__main__":
    main()
