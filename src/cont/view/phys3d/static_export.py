"""phys3d 작업 화면의 정적 검토 내보내기(서버 없이 열리는 검토 배포용).

서버 모드(`page.page()`를 서버가 내주는 경로)의 HTML·JS는 건드리지 않는다. 여기서는 `page.page()`가 만든 문자열에
검토본 전용 조각(연결 필요 안내, 보존된 예시 결과, 연결 재확인, 입력 보존)만 덧붙인다.

- 서버가 없으면: 3D 형상·선택·단면·재생 등 화면 안에서 되는 탐색은 그대로 되고, 빌드 때 저장한 예시 결과를
  '보존된 예시 결과(테스트 모드)'로 열람한다. 대화·계산·CAD 편집·저장은 '연결 필요'로 안내하며 성공처럼 보이지 않는다.
- 서버가 있으면(API 기준 주소를 빌드 인자로 준 경우): 처음 `/api/info` 확인에 성공하면 모든 요청이 서버로 간다.
- 보존된 예시 결과는 이 저장소의 해석식·유한차분 코드가 빌드 시점에 낸 값이며 서버 계산도 실측도 아니다.
"""
from __future__ import annotations

import html
import json
import re
from typing import Any, Mapping

from cont.view.phys3d import chat, data
from cont.view.phys3d.page import page
from cont.view.switcher import with_switcher

SCHEMA = "cont.phys3d.preserved/0.1"
LABEL = "보존된 예시 결과(테스트 모드)"
WORK_FILE = "physics-work.html"
PAGES = {"studio": "index.html", "physics": "physics.html", "fab": "fab.html"}

# 화면(app_js)이 처음 요청하는 조건과 같아야 한다(tests/test_review_site.py가 실제 요청과 대조한다).
_HEAT = {**chat.DEFAULTS["heat"], "steps": 60}
CASES: list[tuple[str, dict[str, Any]]] = [
    ("beam", dict(chat.DEFAULTS["beam"])),
    ("heat", dict(_HEAT)),
    ("heat", {**_HEAT, "material": "aluminum"}),   # 비교 A/B 화면의 B 재질 기본값
]

NEED = "연결 필요: 서버에 연결해야 대화·계산·CAD 편집·저장을 할 수 있습니다."


def build_bundle() -> dict[str, Any]:
    """보존할 예시 결과. 서버의 /api/beam·/api/heat와 같은 함수로 만들되 서버 저장소(result_ref)는 만들지 않는다."""
    items = []
    for kind, params in CASES:
        out = data.beam_payload(dict(params)) if kind == "beam" else data.heat_payload(dict(params))
        out["evidence"] = chat.evidence_card(kind, {**chat.DEFAULTS[kind], **params}, out, {})
        out["preserved"] = {"label": LABEL, "note": "빌드 때 저장한 계산 결과입니다. 서버에서 새로 계산한 결과가 아닙니다."}
        items.append({"kind": kind, "params": params, "payload": out})
    return {"schema": SCHEMA, "label": LABEL, "items": items}


def _json_script(obj: object) -> str:
    return json.dumps(obj, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")


STATIC_CSS = """
body.stoff #condBox{opacity:.55}body.stoff #chatsend{opacity:.5;cursor:not-allowed}
#connreq{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:6px 18px}#connreq span.rc{font-size:12px;color:#53657a}
#presbar{margin:6px 18px;border-color:#d9822b;color:#7c2d12;background:#fff7ec}
.stnotice{font-size:12px;color:#8e2418;border-left:3px solid #c0392b;padding:2px 8px;background:#fdecea;border-radius:4px}
"""

STATIC_JS = r"""
(function(){'use strict';
const $=id=>document.getElementById(id);
let CFG={},BUN={items:[]};try{CFG=JSON.parse($('cfg').textContent)||{}}catch(e){}try{BUN=JSON.parse($('preserved').textContent)||{items:[]}}catch(e){}
const BASE=String(CFG.api_base||'').replace(/\/+$/,'');
const NEED=__NEED__;
const ST=window.__static={online:false,info:null,rechecks:0};
const real=window.fetch.bind(window);
function canon(o){const r={};Object.keys(o).sort().forEach(k=>{const v=o[k];r[k]=(typeof v==='string'&&v!==''&&!isNaN(Number(v)))?Number(v):v});return JSON.stringify(r)}
const KEYS={};for(const it of BUN.items||[])KEYS[it.kind+'|'+canon(it.params)]=JSON.stringify(it.payload);
const json=(code,body)=>new Response(typeof body==='string'?body:JSON.stringify(body),{status:code,headers:{'Content-Type':'application/json; charset=utf-8'}});
function offline(path,o){let u;try{u=new URL(path,'http://x.invalid')}catch(e){return Promise.reject(new TypeError('bad url'))}
 if(u.pathname==='/api/info')return Promise.reject(new TypeError('서버 없음'));
 const m=/^\/api\/(beam|heat)$/.exec(u.pathname),meth=String((o&&o.method)||'GET').toUpperCase();
 if(m&&meth==='GET'){const p={};u.searchParams.forEach((v,k)=>{p[k]=v});const hit=KEYS[m[1]+'|'+canon(p)];if(hit)return Promise.resolve(json(200,hit))}
 return Promise.resolve(json(503,{error:NEED,connection_required:true}))}
const probe=real(BASE+'/api/info',{cache:'no-store'}).then(r=>{if(!r.ok)throw new Error('info '+r.status);return r.json()}).then(j=>{if(!isInfo(j))throw new Error('not info');ST.online=true;ST.info=j}).catch(()=>{ST.online=false});
function isInfo(j){return !!j&&typeof j==='object'&&('code_sha' in j||'compute_runs' in j)}
window.fetch=function(u,o){const url=String(u),path=(BASE&&url.indexOf(BASE)===0)?url.slice(BASE.length):url;return probe.then(()=>ST.online?real(u,o):offline(path,o))};
// ---- 입력(draft) 보존: sessionStorage, 안 되면 메모리 ----
const mem={};function dset(k,v){try{sessionStorage.setItem('cont.draft.'+k,v)}catch(e){mem[k]=v}}function dget(k){try{const v=sessionStorage.getItem('cont.draft.'+k);if(v!==null)return v}catch(e){}return mem[k]||''}
document.addEventListener('input',ev=>{const t=ev.target;if(t&&(t.id==='chatin'||t.id==='pdin'))dset(t.id,t.value)},true);
{const c=$('chatin');if(c&&!c.value){const v=dget('chatin');if(v)c.value=v}}
$('chatform').addEventListener('submit',()=>{setTimeout(()=>{const c=$('chatin');if(c)dset('chatin',c.value)},0)});
// ---- 연결 필요 안내 ----
function notice(msg){const n=$('stnotice');n.textContent=msg||NEED;n.hidden=false}
function blockIfOffline(ev){if(ST.online)return false;ev.preventDefault();ev.stopImmediatePropagation();notice();return true}
$('chatform').addEventListener('submit',ev=>{blockIfOffline(ev)},true);
document.addEventListener('click',ev=>{const t=ev.target&&ev.target.closest&&ev.target.closest('#sugg button,#femres button,#resbar button,#savebar button,#pdlg button[type=submit],.m.e button');if(t)blockIfOffline(ev)},true);
document.addEventListener('submit',ev=>{if(ev.target&&ev.target.closest&&ev.target.closest('#pdlg'))blockIfOffline(ev)},true);
function lockConds(){document.querySelectorAll('#condBox input,#condBox select,#condBox button,#chatsend').forEach(e=>{e.disabled=true})}
const mo=new MutationObserver(()=>{if(!ST.online)lockConds()});
function applyOffline(){document.body.classList.add('stoff');document.body.classList.remove('noconn');window.__conn='static';$('connreq').hidden=false;$('condnote').hidden=false;lockConds();mo.observe($('cond'),{childList:true,subtree:true});
 document.querySelectorAll('#cases button,#chatin').forEach(e=>{e.disabled=false});
 const S=window.__phys&&window.__phys.S;if(S&&S.data)$('ready').hidden=true;
 $('ri_shalab').textContent='서버 SHA(연결 안 됨)';$('ri_sha').textContent='연결 안 됨';$('ri_cmp').textContent='';$('ri_start').textContent='';$('engine').textContent='서버 없음 · AI 대화 사용 불가(연결 필요)';$('engmode').textContent='연결 필요'}
function goOnline(j){ST.online=true;ST.info=j;mo.disconnect();window.__conn='ok';document.body.classList.remove('stoff','noconn');$('connreq').hidden=true;$('condnote').hidden=true;$('stnotice').hidden=true;
 document.querySelectorAll('#condBox input,#condBox select,#condBox button,#chatsend,#chatin,#cases button').forEach(e=>{e.disabled=false});
 const ss=String(CFG.screen_sha||'확인 불가'),vs=String(j.code_sha||j.sha||j.git_sha||'확인 불가');
 $('ri_shalab').textContent='서버 SHA';$('ri_sha').textContent=vs.slice(0,12);$('ri_start').textContent=j.started_utc||j.started_at||j.started||'';$('ri_cmp').textContent=(ss==='확인 불가'||vs==='확인 불가')?'':(ss===vs?'(서버와 같음)':'(서버와 다름)');
 $('engine').textContent=j.llm_provider?('실제 AI: '+j.llm_provider):'테스트 모드 · AI 모델 미호출';$('engmode').textContent=j.llm_provider?'AI 해석':'테스트 모드';
 const s=$('status');if(s){s.textContent='서버에 연결되었습니다. 지금 보이는 결과는 보존된 예시이며, 계산하면 서버 결과로 바뀝니다.';s.className='status'}}
async function recheck(){const b=$('recheck'),m=$('rcmsg');b.disabled=true;m.textContent='확인 중…';ST.rechecks++;
 try{const r=await real(BASE+'/api/info',{cache:'no-store'});if(!r.ok)throw new Error('info '+r.status);const j=await r.json();if(!isInfo(j))throw new Error('not info');goOnline(j)}   // 새로고침하지 않는다: 입력·선택·보기·열린 결과는 그대로
 catch(e){m.textContent='아직 연결되지 않았습니다('+new Date().toTimeString().slice(0,8)+' 확인)';b.disabled=false}}
$('recheck').onclick=recheck;
setInterval(()=>{const S=window.__phys&&window.__phys.S,on=!!(S&&S.data&&S.data.preserved);$('presbar').hidden=!on},300);
probe.then(()=>{if(!ST.online)setTimeout(applyOffline,150)});
})();
""".replace("__NEED__", json.dumps(NEED, ensure_ascii=False))

_BANNER_OLD = ('<div id="connreq" class="jobbar" data-state="failed" role="alert" hidden>서버에 연결할 수 없습니다(연결 필요). 계산·편집은 서버가 연결된 뒤에만 쓸 수 있습니다. '
               '<button type="button" onclick="location.reload()">다시 확인</button></div>')
_BANNER_NEW = ('<div id="connreq" class="jobbar" data-state="failed" role="alert" hidden><span>서버에 연결할 수 없습니다(연결 필요). 3D 보기·선택·단면·재생과 보존된 예시 결과 열람은 됩니다. '
               '대화·계산·CAD 편집·저장은 서버가 연결된 뒤에 쓸 수 있습니다.</span> <button type="button" id="recheck">다시 확인</button> <span class="rc" id="rcmsg" role="status" aria-live="polite"></span></div>'
               f'<div id="presbar" class="jobbar" role="status" hidden>{LABEL} — 빌드 때 저장해 둔 계산 결과를 열람 중입니다. 서버에서 새로 계산한 결과가 아니며 실측 검증 전입니다.</div>')


def _sub(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f"static export anchor not found exactly once: {old[:50]!r}")
    return text.replace(old, new, 1)


def _project_label(page_html: str) -> str:
    """공통 상단 메뉴 오른쪽에 현재 프로젝트를 표시한다(서버 연결 전에는 '(연결 전)')."""
    m = re.search(r'(<span class="psr">.*?</span>)(</div>)', page_html, re.S)
    if not m:
        raise ValueError("switcher bar not found")
    chip = '<span class="psp" id="cont-project">프로젝트: (연결 전)</span>'
    out = page_html[: m.end(1)] + chip + page_html[m.end(1):]
    css = ".psw .psp{margin-left:14px;font-size:12.5px;color:#EEF1F4;border:1px solid #3A434D;border-radius:12px;padding:1px 10px;white-space:nowrap}"
    return _sub(out, "</style>", css + "</style>") if "</style>" in out else out


def _dev_footer(sha: str, api_base: str) -> str:
    e = html.escape
    return (f'<style>.cont-dev{{position:fixed;right:10px;bottom:8px;z-index:30;font:12px system-ui,sans-serif;background:rgba(255,255,255,.94);border:1px solid #DDE2E7;border-radius:8px;padding:2px 8px;color:#59636D;max-width:340px}}'
            f'.cont-dev summary{{cursor:pointer}}.cont-dev div{{margin:2px 0}}.cont-dev b{{color:#1B2229;font-weight:600}}</style>'
            f'<details class="cont-dev" id="cont-dev"><summary>개발 정보</summary><div>화면 SHA <b id="cont-screen-sha">{e(sha[:12])}</b></div>'
            f'<div>서버 SHA(연결 안 됨) — 이 화면은 서버에 연결하지 않습니다</div><div>API 기준 주소 <b>{e(api_base) or "지정 안 함"}</b></div></details>'
            f'<script>(function(){{try{{var n=sessionStorage.getItem("cont.project_name");if(n){{var e=document.getElementById("cont-project");if(e)e.textContent="프로젝트: "+n}}}}catch(x){{}}}})();</script>')


def decorate_page(page_html: str, current: str, sha: str, api_base: str) -> str:
    """index.html·physics.html·fab.html에 프로젝트 표시, 개발 정보(화면 SHA), 필요하면 작업 화면 진입을 덧붙인다."""
    out = _project_label(page_html)
    if current == "physics":
        entry = ('<section class="cont-work-entry" id="work-entry" style="border:1px solid #14a3a3;border-radius:16px;padding:14px 18px;margin:0 0 26px;background:#f3fbfb">'
                 '<h2 style="margin:0 0 4px;font-size:18px">작업 화면</h2>'
                 '<p style="margin:0 0 8px;font-size:13.5px;color:#59636D">보와 열전달의 3D 형상을 돌려 보고 선택·단면·재생을 해 볼 수 있습니다. 서버가 없으면 보존된 예시 결과(테스트 모드)를 보여 주고, 대화·계산·CAD 편집·저장은 연결 필요로 안내합니다.</p>'
                 f'<a id="open-work" href="{WORK_FILE}" style="display:inline-block;background:#17304f;color:#fff;border-radius:8px;padding:6px 16px;text-decoration:none">작업 화면 열기</a></section>')
        out = _sub(out, '<main class="pg">', '<main class="pg">' + entry)
    if current == "work":                       # 작업 화면은 자체 '실행 정보'(개발 정보)가 있다
        return out
    return _sub(out, "</body>", _dev_footer(sha, api_base) + "\n</body>")


def work_page(api_base: str, sha: str, urls: Mapping[str, str] | None = None) -> str:
    """검토 배포용 작업 화면 한 파일(보존된 결과를 내장)."""
    p = page(api_base, sha)
    p = _sub(p, _BANNER_OLD, _BANNER_NEW)
    p = _sub(p, '<div>실행 SHA(서버) <b id="ri_sha">확인 중</b></div>', '<div><span id="ri_shalab">서버 SHA</span> <b id="ri_sha">확인 중</b></div>')
    p = _sub(p, '<div id="sugg" class="sugg"></div>', '<div id="stnotice" class="stnotice" role="status" aria-live="polite" hidden></div><div id="sugg" class="sugg"></div>')
    p = _sub(p, '<div class="kv"><div id="target"></div>', '<div id="condnote" class="note" hidden>연결 필요: 조건을 바꿔 다시 계산하려면 서버 연결이 필요합니다.</div><div class="kv"><div id="target"></div>')
    p = _sub(p, "</style></head>", STATIC_CSS + "</style></head>")
    m = re.search(r'<script type="application/json" id="looks">.*?</script>', p, re.S)
    if not m:
        raise ValueError("looks script anchor not found")
    extra = f'\n<script type="application/json" id="preserved">{_json_script(build_bundle())}</script>\n<script>{STATIC_JS}</script>'
    p = p[: m.end()] + extra + p[m.end():]
    p = with_switcher(p, "physics", dict(PAGES) if urls is None else dict(urls))
    return decorate_page(p, "work", sha, api_base)
