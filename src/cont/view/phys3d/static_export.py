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
LABEL = "기본 조건 계산 결과"
WORK_FILE = "physics-work.html"   # 옛 주소 보존용 이동 화면(작업 화면 본체는 physics.html)
TOOLS_FILE = "physics-tools.html"  # 계산 도구·계산 방법(엔진 목록, 기존 Physics 화면)
PAGES = {"studio": "index.html", "physics": "physics.html", "fab": "fab.html"}

# 화면(app_js)이 처음 요청하는 조건과 같아야 한다(tests/test_review_site.py가 실제 요청과 대조한다).
_HEAT = {**chat.DEFAULTS["heat"], "steps": 60}
CASES: list[tuple[str, dict[str, Any]]] = [
    ("beam", dict(chat.DEFAULTS["beam"])),
    ("heat", dict(_HEAT)),
    ("heat", {**_HEAT, "material": "aluminum"}),   # 비교 A/B 화면의 B 재질 기본값
]

NEED = "연결 필요: 계산 서버에 연결되지 않아 보내지 않았습니다. 입력한 문장은 그대로 있습니다(자동으로 다시 보내지 않습니다)."
NEED_SESSION = "세션 선택 필요: 세션을 고르기 전이라 보내지 않았습니다. 입력한 문장은 그대로 있습니다. 세션을 열거나 새 세션으로 시작하세요."

# 연결 상태기계(화면 JS의 ST.state와 같은 이름). '/api/info 응답 성공'과 '작업 세션 연결 성공'은 다른 단계다.
STATES = ("static", "server_reachable", "session_bound")
STATE_TEXT = {
    "static": "서버 미연결(정적 화면)",
    "server_reachable": "서버 연결됨 · 세션 미선택(수정·저장·계산 잠김)",
    "session_bound": "세션 연결됨 · 수정·저장·계산 사용 가능",
}
# 연결 상태(한곳): 요약 한 줄 + 펼침. '의도된 미연결(서버 주소 없음)'과 '서버 주소는 있는데 응답 없음(연결 장애)'을 구분한다.
CONN_SUM = {
    "intended": "화면 탐색 가능 · 계산 서버 미연결",
    "fault": "서버 응답 없음 · 연결 장애 가능(화면 탐색은 됩니다)",
}
CONN_MORE = {
    "intended": "이 검토 화면은 서버 없이 열려 있습니다. 3D 보기·선택·단면·재생과 기본 조건 계산 결과 열람은 됩니다. 대화·계산·CAD 편집·저장은 계산 서버가 연결된 뒤에 쓸 수 있습니다.",
    "fault": "서버 주소가 지정되어 있지만 응답이 없습니다. 서버가 꺼져 있거나 주소·접근 설정에 문제가 있을 수 있습니다(자세한 주소는 개발 정보). 화면 탐색은 됩니다.",
}
# 내장 결과 띠(출처만): 무엇이며 어떻게 만들었고 서버 결과가 아님을 짧게. 연결 상태는 위 한곳에서만 말한다.
BAR_TEXT = {
    "static": f"{LABEL} · 서버 미연결 · 빌드 때 이 저장소의 해석식·유한차분 코드로 계산해 내장 · 서버 결과·실측 아님",
    "server_reachable": f"{LABEL} · 서버 연결됨(세션 선택 전) · 빌드 때 계산해 내장 · 서버 결과 아님(저장되지 않음)",
    "session_bound": f"{LABEL} · 세션 연결됨 · 빌드 때 계산해 내장 · 서버 결과 아님(계산하면 서버 결과로 바뀜)",
}


def build_bundle() -> dict[str, Any]:
    """보존할 예시 결과. 서버의 /api/beam·/api/heat와 같은 함수로 만들되 서버 저장소(result_ref)는 만들지 않는다."""
    items = []
    for kind, params in CASES:
        out = data.beam_payload(dict(params)) if kind == "beam" else data.heat_payload(dict(params))
        out["evidence"] = chat.evidence_card(kind, {**chat.DEFAULTS[kind], **params}, out, {})
        out["preserved"] = {"label": LABEL, "note": "빌드 때 저장한 기본 조건 계산 결과입니다. 서버에서 새로 계산한 결과가 아닙니다."}
        items.append({"kind": kind, "params": params, "payload": out})
    return {"schema": SCHEMA, "label": LABEL, "items": items}


def _json_script(obj: object) -> str:
    return json.dumps(obj, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")


STATIC_CSS = """
body.stoff #condBox{opacity:.55}body.stoff #chatsend{opacity:.7}
#connreq{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:6px 18px;border-color:#9fb3c8;color:#17304f;background:#eef4fb}#connreq[data-state=failed]{border-color:#c0392b;color:#8e2418;background:#fdf3f2}#connreq span.rc{font-size:12px;color:#53657a}#connreq .cmore{flex-basis:100%;font-size:12px}#connreq .cmore summary{cursor:pointer}
#presbar{margin:6px 18px;border-color:#b8c4d0;color:#33475b;background:#f6f8fb}
#sessbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:6px 18px;border-color:#17304f;color:#17304f;background:#eef4fb}#sessbar button{font-size:12px}#sessbar input{font-size:12px;width:15em}
#resbadge{margin:6px 18px;border-color:#14a3a3;color:#0f5f5f;background:#f3fbfb}.cstate{margin:2px 0;font-size:12px;color:#53657a}.opentools{font-size:12px;margin-left:8px}
.stnotice{font-size:12px;color:#8e2418;border-left:3px solid #c0392b;padding:2px 8px;background:#fdecea;border-radius:4px}
"""

STATIC_JS = r"""
(function(){'use strict';
const $=id=>document.getElementById(id);
let CFG={},BUN={items:[]};try{CFG=JSON.parse($('cfg').textContent)||{}}catch(e){}try{BUN=JSON.parse($('preserved').textContent)||{items:[]}}catch(e){}
const BASE=String(CFG.api_base||'').replace(/\/+$/,'');
const NEED=__NEED__,NEED_SESSION=__NEED_SESSION__,STATE_TEXT=__STATE_TEXT__,BAR_TEXT=__BAR_TEXT__,CONN_SUM=__CONN_SUM__,CONN_MORE=__CONN_MORE__;
// 연결 상태기계: static(서버 미연결) → server_reachable(/api/info 성공, 세션 없음) → session_bound(세션을 열었거나 새로 시작). 수정·저장·계산은 session_bound에서만 서버로 간다.
const ST=window.__static={online:false,state:'static',history:['static'],info:null,session:null,sessionNew:false,rechecks:0,selNotice:null};
function setState(s){if(ST.state!==s){ST.state=s;ST.history.push(s)}ST.online=s!=='static';document.body.dataset.connstate=s;const c=$('cstate');if(c)c.textContent='연결 상태: '+STATE_TEXT[s]+(s==='session_bound'?(ST.session?' ('+ST.session.slice(0,8)+')':' (새 세션)'):'');try{paintBars()}catch(e){}}
const real=window.fetch.bind(window);
function canon(o){const r={};Object.keys(o).sort().forEach(k=>{const v=o[k];r[k]=(typeof v==='string'&&v!==''&&!isNaN(Number(v)))?Number(v):v});return JSON.stringify(r)}
const KEYS={};for(const it of BUN.items||[])KEYS[it.kind+'|'+canon(it.params)]=JSON.stringify(it.payload);
const json=(code,body)=>new Response(typeof body==='string'?body:JSON.stringify(body),{status:code,headers:{'Content-Type':'application/json; charset=utf-8'}});
function offline(path,o){let u;try{u=new URL(path,'http://x.invalid')}catch(e){return Promise.reject(new TypeError('bad url'))}
 if(u.pathname==='/api/info')return Promise.reject(new TypeError('서버 없음'));
 const m=/^\/api\/(beam|heat)$/.exec(u.pathname),meth=String((o&&o.method)||'GET').toUpperCase();
 if(m&&meth==='GET'){const p={};u.searchParams.forEach((v,k)=>{p[k]=v});const hit=KEYS[m[1]+'|'+canon(p)];if(hit)return Promise.resolve(json(200,hit))}
 return Promise.resolve(json(503,ST.state==='server_reachable'?{error:NEED_SESSION,session_required:true}:{error:NEED,connection_required:true}))}
function isInfo(j){return !!j&&typeof j==='object'&&('code_sha' in j||'compute_runs' in j)}
const probe=real(BASE+'/api/info',{cache:'no-store'}).then(r=>{if(!r.ok)throw new Error('info '+r.status);return r.json()}).then(j=>{if(!isInfo(j))throw new Error('not info');ST.info=j;setState('server_reachable')}).catch(()=>{setState('static')});
// 세션을 열기 전(server_reachable)에는 '서버 정보·세션 목록·세션 읽기'만 서버로 보낸다. 계산·대화·편집·저장 요청은 서버에 닿지 않는다.
function openOk(path,o){let u;try{u=new URL(path,'http://x.invalid')}catch(e){return false}if(String((o&&o.method)||'GET').toUpperCase()!=='GET')return false;return u.pathname==='/api/info'||u.pathname==='/api/sessions'||u.pathname==='/api/session'}
function watchOpen(path,r){if(!r.ok)return r;const id=new URLSearchParams(path.split('?')[1]||'').get('id');return r.clone().json().then(j=>{if(j&&j.state&&j.revision!=null&&ST.state==='server_reachable')bind(id,'open');return r}).catch(()=>r)}   // 응답을 화면에 넘기기 전에 상태를 바꾼다: 이어지는 복원 요청은 session_bound로 간다
window.fetch=function(u,o){const url=String(u),path=(BASE&&url.indexOf(BASE)===0)?url.slice(BASE.length):url;return probe.then(()=>{
 if(ST.state==='session_bound')return real(u,o);
 if(ST.state==='server_reachable'&&openOk(path,o))return /^\/api\/session\?/.test(path)?real(u,o).then(r=>watchOpen(path,r)):real(u,o);
 return offline(path,o)})};
// ---- 입력(draft) 보존: sessionStorage, 안 되면 메모리 ----
const mem={};function dset(k,v){try{sessionStorage.setItem('cont.draft.'+k,v)}catch(e){mem[k]=v}}function dget(k){try{const v=sessionStorage.getItem('cont.draft.'+k);if(v!==null)return v}catch(e){}return mem[k]||''}
document.addEventListener('input',ev=>{const t=ev.target;if(t&&(t.id==='chatin'||t.id==='pdin'))dset(t.id,t.value)},true);
{const c=$('chatin');if(c&&!c.value){const v=dget('chatin');if(v)c.value=v}}
$('chatform').addEventListener('submit',()=>{setTimeout(()=>{const c=$('chatin');if(c)dset('chatin',c.value)},0)});
// ---- 연결 필요·세션 선택 필요 안내 ----
function notice(msg){const n=$('stnotice');n.textContent=msg||(ST.state==='server_reachable'?NEED_SESSION:NEED);n.hidden=false}
function gate(){if(ST.state==='session_bound')return false;notice();return true}   // 보내기 버튼·Enter·선택 팝업·추천 버튼이 모두 이 한 규칙을 쓴다: 문장은 지우지 않고 서버 요청·자동 재전송 없이 안내만 한다
window.__sendGate=gate;
function blockIfOffline(ev){if(ST.state==='session_bound')return false;ev.preventDefault();ev.stopImmediatePropagation();gate();return true}
$('chatform').addEventListener('submit',ev=>{blockIfOffline(ev)},true);
document.addEventListener('click',ev=>{const t=ev.target&&ev.target.closest&&ev.target.closest('#sugg button,#femres button,#resbar button,#savebar button,.m.e button');if(t)blockIfOffline(ev)},true);
// 선택 팝업(#pdlg)의 보내기는 app_js의 제출 처리가 같은 window.__sendGate를 불러 안내한다(여기서 가로채지 않는다)
function lockConds(){document.querySelectorAll('#condBox input,#condBox select,#condBox button').forEach(e=>{e.disabled=true})}
const mo=new MutationObserver(()=>{if(ST.state!=='session_bound')lockConds()});
function showInfo(j){const ss=String(CFG.screen_sha||'확인 불가'),vs=String(j.code_sha||j.sha||j.git_sha||'확인 불가');
 $('ri_shalab').textContent='서버 SHA';$('ri_sha').textContent=vs.slice(0,12);$('ri_start').textContent=j.started_utc||j.started_at||j.started||'';$('ri_cmp').textContent=(ss==='확인 불가'||vs==='확인 불가')?'':(ss===vs?'(서버와 같음)':'(서버와 다름)');
 $('engine').textContent=j.llm_provider?('실제 AI: '+j.llm_provider):'테스트 모드 · AI 모델 미호출';$('engmode').textContent=j.llm_provider?'AI 해석':'테스트 모드'}
function applyOffline(){if(ST.state!=='static')return;document.body.classList.add('stoff');document.body.classList.remove('noconn');window.__conn='static';{const k=BASE?'fault':'intended',c=$('connreq');c.hidden=false;c.dataset.state=k==='fault'?'failed':'info';$('conn_sum').textContent=CONN_SUM[k];$('conn_text').textContent=CONN_MORE[k]}$('sessbar').hidden=true;lockConds();mo.observe($('cond'),{childList:true,subtree:true});
 document.querySelectorAll('#cases button,#chatin,#chatsend').forEach(e=>{e.disabled=false});
 const S=window.__phys&&window.__phys.S;if(S&&S.data)$('ready').hidden=true;
 $('ri_shalab').textContent='서버 SHA(연결 안 됨)';$('ri_sha').textContent='연결 안 됨';$('ri_cmp').textContent='';$('ri_start').textContent='';$('engine').textContent='서버 없음 · AI 대화 사용 불가(연결 필요)';$('engmode').textContent='연결 필요'}
// ---- server_reachable: 서버는 있으나 세션이 없다. 목록에서 열거나 새로 시작하기 전에는 수정·저장·계산을 막는다 ----
function enterReachable(){if(ST.state!=='server_reachable')return;document.body.classList.add('stoff');document.body.classList.remove('noconn');window.__conn='reachable';$('connreq').hidden=true;$('sessbar').hidden=false;lockConds();mo.observe($('cond'),{childList:true,subtree:true});
 document.querySelectorAll('#cases button,#chatin,#chatsend').forEach(e=>{e.disabled=false});const S=window.__phys&&window.__phys.S;if(S&&S.data)$('ready').hidden=true;
 showInfo(ST.info); refreshList()}
function sessMsg(t){$('sessmsg').textContent=t}
async function refreshList(){const box=$('sesslist');box.textContent='';
 try{const r=await real(BASE+'/api/sessions',{cache:'no-store'});if(!r.ok)throw new Error('sessions '+r.status);const j=await r.json(),L=(j&&j.sessions)||[];
  if(!L.length){sessMsg('서버에 연결되었습니다. 저장된 세션이 없습니다. 새 세션으로 시작하세요(고르기 전에는 수정·저장·계산을 할 수 없습니다).');return}
  sessMsg('서버에 연결되었습니다. 열 세션을 고르거나 새로 시작하세요(고르기 전에는 수정·저장·계산을 할 수 없습니다).');
  for(const it of L){const b=document.createElement('button');b.type='button';b.className='sessitem';b.dataset.sid=it.id;b.textContent=it.id.slice(0,8)+' · '+(it.kind==='beam'?'보':it.kind==='heat'?'열':'?')+' · 개정 '+it.revision+' · '+String(it.saved_at||'').replace('T',' ')+' · 대화 '+it.messages+'줄';b.onclick=()=>openSession(it.id);box.appendChild(b)}}
 catch(e){sessMsg('세션 목록을 가져오지 못했습니다(이 서버는 목록을 주지 않을 수 있습니다). 세션 ID를 입력해 열거나 새 세션으로 시작하세요.')}}
async function openSession(id){const P=window.__phys;if(!P||!/^[a-z0-9-]{8,40}$/.test(id||'')){sessMsg('세션 ID 형식이 올바르지 않습니다(영문 소문자·숫자·하이픈 8~40자).');return}
 sessMsg('세션을 여는 중…');try{await P.restoreSession(id)}catch(e){}
 if(ST.state!=='session_bound')sessMsg('세션을 열지 못했습니다. 목록에서 다른 세션을 고르거나 새 세션으로 시작하세요(고르기 전에는 수정·저장·계산을 할 수 없습니다).')}
$('sessopen').onclick=()=>openSession(($('sessid_in').value||'').trim());
$('sessnew').onclick=()=>{try{const u=new URL(location.href);if(u.searchParams.has('session')){u.searchParams.delete('session');history.replaceState(null,'',u)}}catch(e){}bind(null,'new')};
// ---- session_bound: 세션을 열었거나(서버가 세션을 돌려줌) 새로 시작했다 ----
function selSnap(){const P=window.__phys;if(!P||!P.S)return null;const S=P.S,r=P.selRef?P.selRef():null;return{sel:S.sel,kind:S.kind,target:(S.data&&S.data.target_id)||null,label:(r&&r.label)||''}}
function selValid(S,CH){const x=S.sel;if(x<0||x===90||x===0)return true;if(S.kind==='beam')return !!(S.data&&S.data.geometry&&S.data.geometry.parts&&S.data.geometry.parts[x]);
 if(x>=1&&x<=4)return true;if(x===10||x===11)return !!S.cadMesh;if(x>=20&&x<100)return (x-20)<((CH&&CH.holes)||[]).length;if(x>=100)return !!(S.partRef&&S.partRef[x]);return false}
function checkSel(pre){const P=window.__phys;if(!P||!pre||pre.sel<0)return;const S=P.S,now=selSnap();
 const carried=now.sel===pre.sel&&now.kind===pre.kind&&now.target===pre.target&&selValid(S,P.CH);   // 같은 종류·같은 대상이고 번호가 세션 형상에 실제로 있을 때만 이어 간다
 if(carried)return;if(now.sel===pre.sel&&now.sel>=0&&P.onPick)P.onPick(null);   // 번호가 같아도 다른 대상일 수 있다: 해제
 const msg='정적 화면에서 고른 대상('+(pre.label||'선택')+')이 지금 연 세션의 형상과 같은 대상인지 확인되지 않아 선택을 해제했습니다. 작성 중인 문장은 그대로 있습니다. 필요하면 다시 선택하세요.';
 ST.selNotice=msg;notice(msg);const m=$('msgs');if(m){const d=document.createElement('div');d.className='m a';d.textContent=msg;m.appendChild(d)}}
function settle(pre,how){if(how==='new'){setTimeout(()=>checkSel(pre),0);return}
 let n=0;const t=setInterval(()=>{n++;const ex=window.__execId;if((n>2&&!(typeof ex==='string'&&ex.indexOf('restore-')===0))||n>200){clearInterval(t);checkSel(pre)}},50)}   // 세션 복원(화면 단계)이 끝난 뒤에 대조한다
function bind(id,how){if(ST.state==='session_bound')return;const pre=selSnap();ST.session=id||null;ST.sessionNew=how==='new';setState('session_bound');
 mo.disconnect();window.__conn='ok';document.body.classList.remove('stoff','noconn');$('connreq').hidden=true;$('sessbar').hidden=true;$('stnotice').hidden=true;
 document.querySelectorAll('#condBox input,#condBox select,#condBox button,#chatsend,#chatin,#cases button').forEach(e=>{e.disabled=false});
 showInfo(ST.info||{});if(how==='new'){const e=$('ri_sid');if(e)e.textContent='새 세션(첫 저장 때 ID 부여)'}
 const s=$('status');if(s){s.textContent=how==='new'?'새 세션으로 시작했습니다. 지금 보이는 결과는 내장된 기본 조건 계산 결과이며, 계산하면 서버 결과로 바뀝니다.':'세션을 열었습니다.';s.className='status'}
 settle(pre,how)}
async function recheck(){const b=$('recheck'),m=$('rcmsg');b.disabled=true;m.textContent='확인 중…';ST.rechecks++;
 try{const r=await real(BASE+'/api/info',{cache:'no-store'});if(!r.ok)throw new Error('info '+r.status);const j=await r.json();if(!isInfo(j))throw new Error('not info');
  if(ST.state==='static'){ST.info=j;setState('server_reachable');enterReachable()}}   // 새로고침하지 않는다: 입력·선택·보기·열린 결과는 그대로. 서버가 보여도 세션을 고르기 전에는 잠겨 있다
 catch(e){m.textContent='아직 연결되지 않았습니다('+new Date().toTimeString().slice(0,8)+' 확인)';b.disabled=false}}
$('recheck').onclick=recheck;
function paintBars(){const P=window.__phys,S=P&&P.S,d=S&&S.data,pres=!!(d&&d.preserved),pb=$('presbar');pb.hidden=!pres;if(pres)$('presbar_t').textContent=BAR_TEXT[ST.state];
 const rb=$('resbadge'),srv=!!(d&&!d.preserved&&d.result_ref&&ST.state==='session_bound');rb.hidden=!srv;if(srv)rb.textContent='서버 결과 · 결과 ID '+String(d.result_ref.result_id||'').slice(0,12)+(S.fromSaved?' · 세션에 저장된 결과를 복원한 것(다시 계산하지 않음)':' · 이 세션에서 서버가 계산함')}
setInterval(paintBars,300);
probe.then(()=>{if(ST.state==='static')setTimeout(applyOffline,150);else setTimeout(enterReachable,150)});
})();
""".replace("__NEED__", json.dumps(NEED, ensure_ascii=False)).replace("__NEED_SESSION__", json.dumps(NEED_SESSION, ensure_ascii=False)).replace("__STATE_TEXT__", json.dumps(STATE_TEXT, ensure_ascii=False)).replace("__BAR_TEXT__", json.dumps(BAR_TEXT, ensure_ascii=False)).replace("__CONN_SUM__", json.dumps(CONN_SUM, ensure_ascii=False)).replace("__CONN_MORE__", json.dumps(CONN_MORE, ensure_ascii=False))

_BANNER_OLD = ('<div id="connreq" class="jobbar" data-state="failed" role="alert" hidden>서버에 연결할 수 없습니다(연결 필요). 계산·편집은 서버가 연결된 뒤에만 쓸 수 있습니다. '
               '<button type="button" onclick="location.reload()">다시 확인</button></div>')
_BANNER_NEW = ('<div id="connreq" class="jobbar" data-state="info" role="status" hidden><strong id="conn_sum">' + CONN_SUM["intended"] + '</strong> '
               '<button type="button" id="recheck">다시 확인</button> <span class="rc" id="rcmsg" role="status" aria-live="polite"></span>'
               '<details class="cmore" id="conn_more"><summary>자세히</summary><div id="conn_text">' + CONN_MORE["intended"] + '</div>'
               f'<div id="cstate" class="cstate" role="status" aria-live="polite">연결 상태: {STATE_TEXT["static"]}</div></details></div>'
               '<div id="sessbar" class="jobbar" role="region" aria-label="세션 선택" hidden><span id="sessmsg" role="status" aria-live="polite">서버에 연결되었습니다. 어느 세션을 열지 고르세요. 고르기 전에는 수정·저장·계산을 할 수 없습니다.</span>'
               '<span id="sesslist"></span><button type="button" id="sessnew">새 세션으로 시작</button>'
               '<input id="sessid_in" type="text" placeholder="세션 ID" aria-label="세션 ID" autocomplete="off" spellcheck="false"><button type="button" id="sessopen">ID로 열기</button></div>'
               f'<div id="presbar" class="jobbar" role="status" hidden><span id="presbar_t">{BAR_TEXT["static"]}</span></div>'
               '<div id="resbadge" class="jobbar" role="status" hidden></div>')


def _sub(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f"static export anchor not found exactly once: {old[:50]!r}")
    return text.replace(old, new, 1)


def _project_label(page_html: str) -> str:
    """공통 상단 메뉴 오른쪽에 현재 프로젝트를 표시한다(서버 연결 전에는 '(연결 전)')."""
    if 'id="cont-project"' in page_html:           # 공통 메뉴(cont.view.switcher)가 이미 프로젝트 칸을 낸다
        return page_html
    m = re.search(r'(<span class="psr">.*?</span>)(</div>)', page_html, re.S)
    if not m:
        raise ValueError("switcher bar not found")
    chip = '<span class="psp" id="cont-project">프로젝트: (연결 전)</span>'
    out = page_html[: m.end(1)] + chip + page_html[m.end(1):]
    css = ".psw .psp{margin-left:14px;font-size:12.5px;color:#EEF1F4;border:1px solid #3A434D;border-radius:12px;padding:1px 10px;white-space:nowrap}"
    return _sub(out, "</style>", css + "</style>") if "</style>" in out else out


def _dev_footer(sha: str, api_base: str, serve: bool = False) -> str:
    e = html.escape
    howto = ('<div>서버 직접 실행(개발용): <code>python -m cont.service.serve</code> → 이 컴퓨터 안에서만 열리는 주소 127.0.0.1:8770/physics</div>' if serve else '')
    return (f'<style>.cont-dev{{position:fixed;right:10px;bottom:8px;z-index:30;font:12px system-ui,sans-serif;background:rgba(255,255,255,.94);border:1px solid #DDE2E7;border-radius:8px;padding:2px 8px;color:#59636D;max-width:340px}}'
            f'.cont-dev summary{{cursor:pointer}}.cont-dev div{{margin:2px 0}}.cont-dev b{{color:#1B2229;font-weight:600}}</style>'
            f'<details class="cont-dev" id="cont-dev"><summary>개발 정보</summary><div>화면 SHA <b id="cont-screen-sha">{e(sha[:12])}</b></div>'
            f'<div>서버 SHA(연결 안 됨) — 이 화면은 서버에 연결하지 않습니다</div><div>API 기준 주소 <b>{e(api_base) or "지정 안 함"}</b></div>{howto}</details>'
            f'<script>(function(){{try{{var n=sessionStorage.getItem("cont.project_name");if(n){{var e=document.getElementById("cont-project");if(e)e.textContent="프로젝트: "+n}}}}catch(x){{}}}})();</script>')


_SERVE_NOTE = re.compile(r'<p class="warn" id="wb-static">.*?</p>', re.S)


def decorate_page(page_html: str, current: str, sha: str, api_base: str) -> str:
    """index.html·fab.html·physics-tools.html에 프로젝트 표시와 개발 정보(화면 SHA)를 덧붙인다.

    current: studio | fab | tools(계산 도구·계산 방법, 기존 Physics 화면) | work(작업 화면). 기준 화면 3개의 원본은 바꾸지 않고 검토 빌드 결과에만 덧붙인다.
    """
    out = _project_label(page_html)
    if current == "tools":
        entry = ('<section class="cont-work-entry" id="work-entry" style="border:1px solid #14a3a3;border-radius:16px;padding:10px 18px;margin:0 0 22px;background:#f3fbfb">'
                 '<p style="margin:0;font-size:13.5px;color:#59636D">계산 도구·계산 방법을 보여 주는 보조 화면입니다. '
                 f'<a id="open-work" href="{PAGES["physics"]}" style="color:#17304f;font-weight:600">Physics 작업 화면으로 돌아가기</a></p></section>')
        out = _sub(out, '<main class="pg">', '<main class="pg">' + entry)
        # 서버를 직접 켜는 명령·주소는 일반 안내에서 빼고 개발 정보 안으로 옮긴다
        out = _SERVE_NOTE.sub(lambda _m: '<p class="warn" id="wb-static">이 공개 화면은 미리 계산한 예시입니다. 값을 바꿔 계산하려면 계산 서버를 연결해야 합니다(직접 실행 방법은 화면 아래 개발 정보).</p>', out)
        return _sub(out, "</body>", _dev_footer(sha, api_base, serve=True) + "\n</body>")
    if current == "work":                       # 작업 화면은 자체 개발 정보가 있다
        return out
    return _sub(out, "</body>", _dev_footer(sha, api_base) + "\n</body>")


def redirect_page(target: str) -> str:
    """옛 주소(physics-work.html)를 보존하는 이동 화면: 작업 화면은 이제 physics.html이다."""
    t = html.escape(target)
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta http-equiv="refresh" content="0;url={t}"><title>ConT Physics</title></head>'
            f'<body><p>Physics 작업 화면은 <a id="to-work" href="{t}">{t}</a>로 옮겼습니다.</p></body></html>')


def work_page(api_base: str, sha: str, urls: Mapping[str, str] | None = None) -> str:
    """검토 배포용 작업 화면 한 파일(보존된 결과를 내장)."""
    p = page(api_base, sha)
    p = _sub(p, _BANNER_OLD, _BANNER_NEW)
    p = _sub(p, '<div>실행 SHA(서버) <b id="ri_sha">확인 중</b></div>', '<div><span id="ri_shalab">서버 SHA</span> <b id="ri_sha">확인 중</b></div>')
    p = _sub(p, '<div id="sugg" class="sugg"></div>', '<div id="stnotice" class="stnotice" role="status" aria-live="polite" hidden></div><div id="sugg" class="sugg"></div>')
    p = _sub(p, '<div class="kv"><div id="target"></div>', '<div id="condnote" class="note" hidden>연결 필요: 조건을 바꿔 다시 계산하려면 서버 연결이 필요합니다.</div><div class="kv"><div id="target"></div>')
    p = _sub(p, '<button id="shot">화면 저장(PNG)</button></div></details></header>', f'<button id="shot">화면 저장(PNG)</button></div></details><a id="open-tools" class="opentools" href="{TOOLS_FILE}">계산 도구·계산 방법</a></header>')
    p = _sub(p, '<div class="note">GL: <span id="glinfo"></span></div>', '<div class="note">GL: <span id="glinfo"></span></div><div class="note" id="ri_serve">서버 직접 실행(개발용): <code>python -m cont.service.serve</code> → 이 컴퓨터 안에서만 열리는 주소 127.0.0.1:8770/physics</div>')
    p = _sub(p, "</style></head>", STATIC_CSS + "</style></head>")
    m = re.search(r'<script type="application/json" id="looks">.*?</script>', p, re.S)
    if not m:
        raise ValueError("looks script anchor not found")
    extra = f'\n<script type="application/json" id="preserved">{_json_script(build_bundle())}</script>\n<script>{STATIC_JS}</script>'
    p = p[: m.end()] + extra + p[m.end():]
    p = with_switcher(p, "physics", dict(PAGES) if urls is None else dict(urls))
    out = decorate_page(p, "work", sha, api_base)
    return out.replace('<body>', '<body data-entry="example">', 1)       # 정적 검토 화면은 서버가 없어 새 작업·CAD 가져오기를 쓸 수 없다. 보 예제를 바로 연다
