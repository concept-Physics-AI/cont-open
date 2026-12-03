"""검토 배포용 Studio 한 장: 일반 Studio 화면(serve_studio.PAGE)을 그대로 쓰고, 정적 파일로 열릴 때의 연결 상태만 더한다.

- 화면 구성(프로젝트·이전 대화·갈래·검토 지점(FLUX)·결과 모음·대화 입력·결과 미리보기)은 serve_studio.PAGE와 같은 코드다.
  이 모듈은 그 HTML을 복사하지 않고 불러와 두 가지만 바꾼다. ① `/api/…` 요청의 대상 주소(Studio 서버 주소가 없으면 네트워크 요청 없이 '서버 연결 필요'),
  ② 서버가 없을 때의 첫 화면(빈 새 대화를 과거 이력처럼 보이지 않게 입력을 막고, 체결 시작 템플릿 링크를 둔다).
- 서버 주소는 빌드 인자(--studio-server)로만 정한다. 키·계정·사용자 프로젝트·대화 기록은 이 파일에 들어가지 않는다.
- CORS·인증은 이 모듈의 일이 아니다(서버가 다른 출처이면 서버 쪽 허용 설정이 있어야 읽힌다).
"""
from __future__ import annotations

import html
import json
import re
from typing import Mapping

from cont.dialogue.serve_studio import PAGE
from cont.view.switcher import with_switcher

TEMPLATE_FILE = "fastening.html"          # 체결(M10 볼트) 시작 템플릿: 기존 정적 체결 화면을 그대로 둔 파일
_PHYS_OPEN = '"/physics?result="'

_CSS = """
.sstate{margin:0 0 8px;padding:8px 12px;border:1px solid var(--line,#E2E7E7);border-radius:10px;background:var(--panel,#F6F8F8);font-size:13.5px;color:var(--ink,#1B2229)}
.sstate[data-s=offline]{border-color:#B9C4CC}.sstate[data-s=fail]{border-color:var(--bad,#B3261E);color:var(--bad,#B3261E)}.sstate[data-s=ok]{border-color:var(--sig,#0F766E)}
.sstate summary{cursor:pointer;display:inline}.sstate p{margin:6px 0 0;color:var(--sub,#596674);font-size:13px}.sstate button{font:inherit;margin-left:8px;padding:2px 10px;border:1px solid var(--line,#E2E7E7);border-radius:8px;background:#fff;cursor:pointer}
.offnote{min-height:1.4em;margin:0 0 6px;font-size:13px;color:var(--bad,#B3261E)}
.start a.card{font:inherit;display:flex;flex-direction:column;align-items:flex-start;gap:4px;padding:12px 14px;border:1px solid var(--sig,#0F766E);border-radius:12px;background:#fff;color:var(--ink);text-decoration:none}
.start a.card b{font-size:15px}.start a.card span{font-size:13px;color:var(--sub)}
"""

_BAR = ('<div id="sstate" class="sstate" role="status" aria-live="polite" data-s="init">Studio 연결 확인 중…</div>'
        '<div id="offnote" class="offnote" role="status" aria-live="polite"></div>')

# 주소 지정이 없으면 /api 요청은 네트워크로 나가지 않고 같은 형식의 오류 응답(503, offline)을 받는다.
_SHIM = r"""<script>(function(){
const C=window.__STUDIO_STATIC__||{server:""},B=C.server||"";window.__SSB=B;
const rw=u=>(typeof u==="string"&&u.charAt(0)==="/"&&u.indexOf("/api/")===0&&B)?B+u:u;
const of=window.fetch.bind(window);
window.fetch=function(u,o){if(typeof u==="string"&&u.indexOf("/api/")===0){
 if(!B)return Promise.resolve(new Response(JSON.stringify({error:"서버 연결 필요",offline:true}),{status:503,headers:{"Content-Type":"application/json"}}));
 return of(B+u,o)}return of(u,o)};
if(B){for(const [K,A] of [[HTMLImageElement,"src"],[HTMLIFrameElement,"src"],[HTMLAnchorElement,"href"]]){
 const d=Object.getOwnPropertyDescriptor(K.prototype,A);if(!d||!d.set)continue;
 Object.defineProperty(K.prototype,A,{configurable:true,enumerable:d.enumerable,get:d.get,set(v){d.set.call(this,rw(v))}})}
 const fix=e=>{if(e.nodeType!==1)return;for(const el of [e].concat(Array.from(e.querySelectorAll("img[src],iframe[src],a[href]")))){
  for(const a of ["src","href"]){const v=el.getAttribute&&el.getAttribute(a);if(v&&v.indexOf("/api/")===0)el.setAttribute(a,B+v)}}};
 new MutationObserver(ms=>{for(const m of ms){if(m.type==="childList")m.addedNodes.forEach(fix);else fix(m.target)}}).observe(document,{subtree:true,childList:true,attributes:true,attributeFilter:["src","href"]})}
})();</script>"""

_POST = r"""<script>(function(){
const C=window.__STUDIO_STATIC__||{server:"",template:"fastening.html"},B=C.server||"",$=id=>document.getElementById(id),bar=$("sstate");
function note(t){$("offnote").textContent=t}
function setBar(s,t,detail,btn){bar.dataset.s=s;bar.textContent="";const d=document.createElement("details");const sm=document.createElement("summary");sm.textContent=t;d.appendChild(sm);
 if(detail){const p=document.createElement("p");p.textContent=detail;d.appendChild(p)}bar.appendChild(d);
 if(btn){const b=document.createElement("button");b.type="button";b.textContent=btn.label;b.onclick=btn.fn;bar.appendChild(b)}}
function dis(id,why){const e=$(id);if(e){e.disabled=true;e.title=why}}
if(!B){
 const WHY="서버 연결이 필요합니다";
 setBar("offline","화면 탐색 가능 · Studio 서버 미연결","이 검토 화면은 정적 파일이라 저장된 프로젝트와 대화를 읽지 못합니다. 서버 주소가 지정되면 같은 화면이 프로젝트 목록·이전 대화·검토 기록·결과 모음을 서버에서 읽어 옵니다. 연결 정보는 화면 아래 '개발 정보'에 있습니다.");
 const sel=$("pj");sel.textContent="";const o=document.createElement("option");o.textContent="서버 연결 필요";sel.appendChild(o);sel.disabled=true;
 for(const id of ["np","phb","pb","gb","ib"])dis(id,WHY);
 $("h1").textContent="Studio · 서버 미연결";
 $("t").placeholder="서버에 연결되면 입력할 수 있습니다. 작성한 문장은 지워지지 않습니다";dis("b","서버 연결 전에는 보낼 수 없습니다");
 const log=$("log");log.textContent="";const e=document.createElement("div");e.className="empty";
 const h=document.createElement("b");h.textContent="서버에 연결되면 이전 대화와 프로젝트가 여기에 열립니다";e.appendChild(h);
 const p=document.createElement("p");p.textContent="지금은 연결된 Studio 서버가 없습니다. 과거 대화는 서버 연결이 필요합니다. 비어 있는 새 대화를 과거 이력처럼 보이지 않게 입력을 막아 두었습니다.";e.appendChild(p);
 const w=document.createElement("div");w.className="start";w.setAttribute("role","group");w.setAttribute("aria-label","시작하기");
 const a=document.createElement("a");a.className="card";a.href=C.template||"fastening.html";a.id="open-template";
 a.innerHTML="<b>체결 시작 템플릿 열기</b><span>M10 볼트 조인트 체결 화면(서버 없이 열립니다)</span>";w.appendChild(a);
 for(const [t,s] of [["새 프로젝트 만들기","서버 연결 필요"],["기존 프로젝트 이어 열기","서버 연결 필요"],["저장된 결과·검토 기록 열기","서버 연결 필요"],["보 대상을 Physics에서 열기","서버 연결 필요"]]){
  const b=document.createElement("button");b.type="button";b.disabled=true;const x=document.createElement("b");x.textContent=t;const y=document.createElement("span");y.textContent=s;b.appendChild(x);b.appendChild(y);w.appendChild(b)}
 e.appendChild(w);log.appendChild(e);
 const msg="서버 연결 필요: 대화는 Studio 서버가 연결된 뒤에 보낼 수 있습니다. 작성 중인 문장은 그대로 남아 있습니다. 자동으로 다시 보내지 않습니다.";
 window.addEventListener("keydown",ev=>{if(ev.target&&ev.target.id==="t"&&ev.key==="Enter"&&!ev.shiftKey&&!ev.isComposing){ev.stopImmediatePropagation();ev.preventDefault();note(msg)}},true);
 $("f").addEventListener("submit",ev=>{ev.stopImmediatePropagation();ev.preventDefault();note(msg)},true);
}else{
 const Q=p=>"project="+encodeURIComponent(p);
 let reached=false;
 async function upd(){
  if(!reached)return;const pj=$("pj").value;
  if(!pj){setBar("noproject","서버에 연결됨 · 프로젝트를 선택하세요","서버: "+B+" · 서버에는 닿았지만 열린 프로젝트가 없습니다. 왼쪽 목록에서 프로젝트를 고르거나 새 프로젝트를 만드세요. 프로젝트를 열기 전에는 대화를 보낼 수 없습니다.");return}
  let n="",t="";try{const r=await fetch("/api/state?"+Q(pj));if(r.ok){const j=await r.json();n=" · 대화 "+j.turns_total+"턴 · 결과 "+j.results_total+"개 · 검토 기록 "+j.points_total+"개"}}catch(e){}
  setBar("open","프로젝트 열림 · "+($("pj").selectedOptions[0]||{}).textContent+n,"서버: "+B+" · 열기와 조회는 읽기만 합니다(모델 호출·계산·저장 없음). 이전 대화 조회는 화면 기록을 읽는 것이며 모델이 이 기록을 문맥으로 쓰는지와는 별개입니다.")}
 async function probe(){try{const r=await fetch("/api/state");if(!r.ok)throw new Error("state "+r.status);await r.json();reached=true;await upd();return true}
  catch(e){reached=false;setBar("fail","서버에 닿지 못했습니다(연결된 서버의 장애일 수 있음)","서버: "+B+" · 서버가 꺼져 있거나 이 화면의 출처를 허용하지 않을 수 있습니다. 화면 탐색과 체결 시작 템플릿은 계속 쓸 수 있습니다.",{label:"다시 확인",fn:async()=>{if(await probe()&&window.load)window.load()}});return false}}
 probe();
 new MutationObserver(()=>upd()).observe($("h1"),{childList:true,characterData:true,subtree:true});
 $("pj").addEventListener("change",()=>setTimeout(upd,300));
 function row(c,t){const d=document.createElement("div");d.className="m "+c;d.textContent=t;return d}
 let oldest=0,box=null;
 async function older(btn){
  const pj=$("pj").value;if(!pj)return;
  if(!oldest){const j=await (await fetch("/api/state?"+Q(pj))).json();oldest=j.turns.length?j.turns[0].seq:0}
  const r=await fetch("/api/turns?before="+oldest+"&limit=40&"+Q(pj));if(!r.ok){note("이전 대화를 불러오지 못했습니다("+r.status+")");return}
  const j=await r.json();
  if(!box){box=document.createElement("div");box.id="older";const h=document.createElement("div");h.className="phl";h.textContent="보관된 이전 대화(화면 조회 · 읽기 전용)";box.appendChild(h);btn.parentNode.parentNode.insertBefore(box,btn.parentNode.nextSibling)}
  const frag=document.createDocumentFragment();for(const t of j.turns){if(t.text)frag.appendChild(row("u",t.text));frag.appendChild(row("a"+(t.kind==="refused"?" refused":""),t.reply))}
  const h=box.firstChild;h.after(frag);if(j.turns.length)oldest=j.turns[0].seq;
  btn.disabled=!j.has_more;btn.textContent=j.has_more?"더 이전 대화 불러오기":"가장 처음 대화까지 모두 불러옴";h.textContent="보관된 이전 대화(화면 조회 · 읽기 전용) · "+box.querySelectorAll(".m").length+"개 표시"}
 new MutationObserver(()=>{for(const m of $("log").querySelectorAll(".m.a")){if(m.dataset.older||!m.textContent.startsWith("(이전 대화"))continue;m.dataset.older="1";oldest=0;box=null;
   const b=document.createElement("button");b.type="button";b.id="olderbtn";b.textContent="이전 대화 불러오기";b.onclick=()=>older(b);m.appendChild(document.createElement("br"));m.appendChild(b)}}).observe($("log"),{childList:true});
}
})();</script>"""


# 사용자에게 보이는 표시명만 바꾼다(FLUX 지점 → 검토 기록 / 이어서 검토). id·API·저장 키(studio_flux.json, ckp-…)·함수 이름은 그대로다.
DISPLAY_RENAMES = (
    ('id="pb">FLUX 검토 지점 ', 'id="pb">검토 기록 '),
    ('<h2>검토 지점</h2>', '<h2>검토 기록</h2>'),
    ('<h2 id="ptst">검토 지점</h2>', '<h2 id="ptst">검토 기록</h2>'),
    ("'검토 지점'에서 이어 하기로", "'검토 기록'에서 이어서 검토로"),
    ('b.textContent="여기서 이어 하기"', 'b.textContent="이어서 검토"'),
    ("지점에서 이어 하면 그 위치 뒤에", "검토 기록에서 이어서 검토하면 그 위치 뒤에"),
    ("'지점 저장'으로", "'검토 기록 저장'으로"),
    (">지점 저장</button>", ">검토 기록 저장</button>"),
    ('msg(o.ok?"지점 "+o.j.point.id+"을', 'msg(o.ok?"검토 기록 "+o.j.point.id+"을'),
    ("아직 저장한 지점이 없습니다", "아직 저장한 검토 기록이 없습니다"),
)


def _inject(page: str, cfg: dict[str, str]) -> str:
    if page.count("</style></head>") != 1 or page.count('<div id="brn"') != 1 or page.count("</body></html>") != 1:
        raise ValueError("Studio page anchors changed")
    if _PHYS_OPEN not in page:
        raise ValueError("physics open anchor not found")
    page = page.replace(_PHYS_OPEN, '(window.__SSB||"")+' + _PHYS_OPEN)
    for old, new in DISPLAY_RENAMES:
        if old not in page:
            raise ValueError("display name anchor changed: " + old)
        page = page.replace(old, new)
    page = page.replace("가짜 자리표시 그림", "테스트용 자리표시 그림")        # 공개 검토 화면의 표기 규칙(원본 PAGE는 건드리지 않는다)
    conf = "<script>window.__STUDIO_STATIC__=" + json.dumps(cfg, ensure_ascii=False).replace("</", "<\\/") + ";</script>"
    page = page.replace("</style></head>", _CSS + "</style></head>", 1)
    page = page.replace("<body>", "<body>" + conf + _SHIM, 1)
    page = page.replace('<div id="brn"', _BAR + '<div id="brn"', 1)
    return page.replace("</body></html>", _POST + "</body></html>", 1)


def page(studio_server: str, urls: Mapping[str, str]) -> str:
    """검토 배포용 Studio 한 장(index.html). studio_server가 비어 있으면 서버 없는 상태의 화면이다."""
    p = _inject(PAGE, {"server": studio_server, "template": TEMPLATE_FILE})
    return with_switcher(p, "studio", dict(urls))


def server_note(studio_server: str) -> tuple[str, str]:
    """개발 정보(작은 푸터)의 서버 줄: (바꿀 문장, 새 문장). 서버가 없으면 기존 문장을 그대로 둔다."""
    old = "서버 SHA(연결 안 됨) — 이 화면은 서버에 연결하지 않습니다"
    if not studio_server:
        return old, old
    e = html.escape
    return old, f"Studio 서버 {e(studio_server)} · 서버 SHA는 연결 뒤 '실행 정보'에서 확인"


def template_bar(page_html: str) -> str:
    """체결 시작 템플릿 화면 맨 위에 일반 Studio로 돌아가는 줄을 단다."""
    bar = ('<div id="tplbar" role="note" style="margin:0;padding:6px 14px;background:#F1F5F6;border-bottom:1px solid #DDE2E7;font:13px system-ui,sans-serif;color:#44505B">'
           '체결 시작 템플릿 · 서버 없이 열리는 정적 화면입니다. <a href="index.html" style="color:#0F766E">일반 Studio(프로젝트·대화·결과 모음)로 가기</a></div>')
    m = re.search(r'<div class="psw" role="banner">.*?</div>', page_html, re.S)
    if not m:
        raise ValueError("switcher bar not found")
    return page_html[: m.end()] + bar + page_html[m.end():]
