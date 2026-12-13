"""검토 화면 HTML(한 파일). 밝은 배경·남색 구조·청록 강조. Studio·FAB·프로젝트에 연결하지 않는다."""
from __future__ import annotations

import json
import os

from cont.view.phys3d.app_js import APP_JS
from cont.view.phys3d.data import MATERIALS
from cont.view.phys3d.redesign_js import REDESIGN_JS
from cont.view.phys3d.tree_js import TREE_JS
from cont.view.phys3d.mobile_layout import MOBILE_CSS
from cont.view.phys3d.gen_js import GEN_CSS, GEN_HTML, GEN_JS
from cont.view.phys3d.link_open_js import LINK_OPEN_JS, FAB_PIN_JS
from cont.view.examples import EXAMPLES_CSS, EXAMPLES_JS

# 예시 질문의 상태 고르기(Physics 보 흐름). 화면이 이미 가진 값만 본다: 확인 패널, 계산 결과, 고정 안내, 막힘 안내. 서버·모델을 부르지 않는다
PHYS_PANELS_JS = r"""
/* 상세 설정(조건 편집·화면 표현·근거)은 요청했을 때 한 번에 하나만 펼친다. 접어도 입력·선택·결과는 그대로(숨기기만 한다), 열고 닫는 것은 조건 개정·저장·계산을 부르지 않는다.
   키보드: 요약 줄에서 Enter/Space로 열고 닫는다. 열린 패널 안에서 Esc를 누르면 그 패널을 닫고 초점을 연 버튼(요약 줄)으로 돌려준다(목록 상자가 열려 있을 때의 Esc는 건드리지 않는다). */
(function(){const ids=['condBox','viewBox'],ev=()=>document.querySelector('#evid details.more'),all=()=>ids.map(i=>document.getElementById(i)).concat([ev()]).filter(Boolean);
 function wire(d){if(d.__pn)return;d.__pn=1;d.addEventListener('toggle',()=>{if(!d.open)return;all().forEach(o=>{if(o!==d&&o.open)o.open=false});window.__panelOpen=d.id||'evid'});
  d.addEventListener('keydown',e=>{if(e.key!=='Escape'||!d.open||e.defaultPrevented)return;const a=document.activeElement;if(a&&a.tagName==='SELECT')return;   /* 목록 상자의 Esc는 상자만 닫는다 */
   d.open=false;const sm=d.querySelector('summary');if(sm)sm.focus();window.__panelOpen=(all().find(o=>o.open)||{}).id||null;e.preventDefault()})}
 all().forEach(wire);window.__panels={all,open:()=>(all().find(o=>o.open)||{}).id||null}})();
"""
PHYS_EXAMPLES_JS = r"""
(function(){const box=document.getElementById('exq'),inp=document.getElementById('chatin');if(!box||!inp||!window.ContExamples)return;const ex=ContExamples.mount(box,inp);
 function pick(){const P=window.__phys,S=P&&P.S;
  if(document.getElementById('lkp'))return ex.set('physics.beam.missing');
  if(!S||S.kind!=='beam')return ex.set(null);                      /* 보 흐름부터 적용한다. 다른 대상에는 아직 예시를 내지 않는다(없는 기능을 제안하지 않음) */
  const pin=(document.getElementById('fabpinnote')||{}).textContent||'';
  if(S.data)return ex.set(/담았습니다|담겨 있습니다/.test(pin)?'physics.beam.pinned':'physics.beam.done');
  const blocked=document.getElementById('recalcnow')&&document.getElementById('recalcnow').disabled;
  ex.set(blocked?'physics.blocked':'physics.beam.ready')}
 window.__exq={pick:pick,state:()=>ex.state()};
 let q=0;const mo=new MutationObserver(()=>{if(q)return;q=1;setTimeout(()=>{q=0;pick()},0)});   /* 화면 글자가 바뀔 때만 다시 고른다(같은 상태면 예시는 그대로) */
 mo.observe(document.body,{childList:true,characterData:true,subtree:true});
 pick();
})();
"""
from cont.view.phys3d.reviews_js import REVIEWS_JS
from cont.view.phys3d.cad_form import CAD_FORM_JS
from cont.view.phys3d.renderer_js import RENDERER_JS

CSS = """
:root{--ink:#182C40;--sub:#596674;--line:#E2E7E7;--bg:#FAFAF7;--card:#FFFFFF;--teal:#397F83;--amber:#d9822b;--hyp:#A96F4F}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 Pretendard,'Noto Sans KR','Malgun Gothic',system-ui,sans-serif}
header{display:flex;align-items:center;gap:16px;padding:10px 18px;background:#fff;border-bottom:1px solid var(--line)}header h1{font-size:16px;margin:0;font-weight:700}header .sp{flex:1}
.pill{font-size:12px;color:var(--sub);border:1px solid var(--line);border-radius:999px;padding:2px 10px}
button,select,input{font:inherit;color:inherit}button{background:#fff;border:1px solid var(--line);border-radius:8px;padding:5px 13px;cursor:pointer}
button:hover{border-color:var(--teal)}button[aria-pressed=true]{background:var(--ink);color:#fff;border-color:var(--ink)}button:focus-visible,input:focus-visible,select:focus-visible,canvas:focus-visible{outline:2px solid var(--teal);outline-offset:2px}
.main{display:grid;grid-template-columns:minmax(0,1fr) var(--aiw,clamp(320px,28%,420px));gap:12px;padding:12px 16px;max-width:1900px;margin:0 auto}.rail{min-width:0;display:flex;flex-direction:column;gap:10px;align-self:start}
.col{min-width:0;display:flex;flex-direction:column;gap:10px}.bar{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.bar .sp{flex:1}
#vp{position:relative;display:grid;grid-template-columns:1fr;gap:8px;height:clamp(460px,66vh,820px);min-height:0}#vp.two{grid-template-columns:1fr 1fr}
.cvw{position:relative;min-width:0;border-radius:12px;overflow:hidden;border:1px solid var(--line);background:#edf1f5}canvas{width:100%;height:100%;display:block;touch-action:none;cursor:grab}canvas:active{cursor:grabbing}
.jobbar{display:flex;gap:8px;align-items:center;font-size:12px;padding:4px 8px;margin:4px 0;border:1px solid var(--line);border-radius:8px;background:#f6f8fb}.jobbar[data-state=failed]{border-color:#c0392b;color:#8e2418}.jobbar[data-state=canceled]{border-color:#c98a00}.jobbar button{font-size:12px;padding:1px 8px}
.chip{position:absolute;left:12px;top:10px;background:rgba(255,255,255,.88);border:1px solid var(--line);border-radius:8px;padding:3px 10px;font-size:12px;color:var(--sub);pointer-events:none}
#legend{position:absolute;right:10px;top:10px;bottom:10px;width:104px;z-index:4;display:flex;flex-direction:row;gap:8px;background:rgba(255,255,255,.9);border:1px solid var(--line);border-radius:10px;padding:8px;pointer-events:none}
#legend[hidden]{display:none}#lgbar{width:16px;border-radius:4px;border:1px solid var(--line)}.lgl{display:flex;flex-direction:column;justify-content:space-between;font-size:12px;font-variant-numeric:tabular-nums;white-space:nowrap}
.lgt{position:absolute;left:8px;bottom:8px;right:auto;font-size:11px;color:var(--sub);max-width:92px;line-height:1.3;display:none}
#tip{position:absolute;z-index:5;background:#17304f;color:#fff;border-radius:6px;padding:4px 9px;font-size:12px;pointer-events:none;max-width:320px}#tip[hidden]{display:none}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px}.card h2{font-size:13px;margin:0 0 8px;color:var(--sub);font-weight:600}
label{display:flex;flex-direction:column;gap:2px;margin:6px 0;font-size:13px}label.i{flex-direction:row;align-items:center;gap:8px}.row{display:flex;gap:8px;align-items:center}.row input[type=range]{flex:1;min-width:0}.row input[type=number]{width:84px}
select,input[type=number]{border:1px solid var(--line);border-radius:6px;padding:3px 6px;background:#fff}
.graphs{display:grid;grid-template-columns:1fr 1fr;gap:10px}.graphs .card{padding:8px 10px}.graphs svg{width:100%;height:auto;display:block}.cap{font-size:12px;color:var(--sub);margin-top:2px}
.gl{stroke:#e5eaf0}.ax{font-size:10px;fill:#53657a}.axl{font-size:11px;fill:#53657a}
.status{font-size:12px;color:var(--sub)}.status.busy{color:var(--teal)}.status.err{color:#b3261e}
#timebar,#beamplayrow{display:flex;align-items:center;gap:10px;flex-wrap:wrap}#seek,#t01{flex:1;min-width:140px}#tread{font-variant-numeric:tabular-nums;font-size:13px;min-width:170px}
.note{font-size:12px;color:var(--sub)}#nogl{padding:20px}
#vp.two #legend{right:calc(50% - 52px);z-index:7}.stat{display:flex;flex-wrap:wrap;gap:4px;margin-bottom:6px}.stat span{font-size:11px;background:#eef3f8;border:1px solid var(--line);border-radius:6px;padding:1px 6px;color:var(--sub)}.stat b{color:var(--ink);font-weight:600;margin-right:3px}.side{align-self:start}.side>*{flex-shrink:0}
.chat{display:flex;flex-direction:column;gap:8px}.msgs{display:flex;flex-direction:column;gap:8px;max-height:36vh;min-height:120px;overflow:auto;padding-right:2px}
.m{border-radius:10px;padding:7px 10px;font-size:13px;white-space:pre-wrap;max-width:94%}.m.u{align-self:flex-end;background:var(--ink);color:#fff}.m.a{align-self:flex-start;background:#eef3f8;border:1px solid var(--line)}.m.e{background:#fdecea;border-color:#f3c5c0}.m small{display:block;color:var(--sub);margin-top:3px}.m.u small{color:#cfe0f2}
.chatform{display:flex;gap:6px}.chatform input{flex:1;min-width:0;border:1px solid var(--line);border-radius:8px;padding:7px 10px}.chatform button{background:var(--teal);color:#fff;border-color:var(--teal)}
.sugg{display:flex;flex-wrap:wrap;gap:6px}.sugg button{font-size:12px;padding:3px 9px;border-radius:999px;color:var(--sub)}
.selbar{font-size:12px;color:var(--sub);display:flex;flex-wrap:wrap;gap:6px;align-items:center;min-height:24px}.selbar b{color:var(--ink)}.selbar button{font-size:12px;padding:2px 8px}
.femres{display:grid;gap:8px;margin-bottom:8px}.femitem{border:1px solid var(--line);border-radius:8px;padding:6px 8px;font-size:12px;display:grid;gap:3px}.femitem.prev_conditions,.femitem.prev_geometry,.femitem.previous{background:#f6f8fb;color:var(--sub)}.femhead{font-weight:600}.femwarn{color:#b45309}.femmeta,.femnote{color:var(--sub);font-size:11px}.fembar{display:flex;gap:6px;flex-wrap:wrap}.m.e button{margin:4px 4px 0 0;font-size:12px}.ev{display:grid;gap:6px}.ev div{font-size:13px;display:grid;grid-template-columns:76px 1fr;gap:6px}.ev b{color:var(--sub);font-weight:600}.ev .hl{cursor:pointer;border-radius:6px;padding:2px 4px}.ev .hl:hover,.ev .hl.on{background:#e6f6f6}
details.fold>summary,details.more>summary{cursor:pointer;font-weight:600;color:var(--sub);font-size:13px}details.fold{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:8px 12px}details.fold .graphs{margin-top:8px}
details.card.fold h2{margin-top:12px}
[hidden]{display:none!important}.ready{position:absolute;inset:0;z-index:6;display:flex;flex-direction:column;gap:10px;align-items:center;justify-content:center;background:rgba(244,247,250,.92);text-align:center;color:var(--ink,#0f2a4a)}.ready small{color:#b45309}.kv div{margin:2px 0;font-size:13px}.kv b{font-weight:600}
#tabs{display:inline-flex;gap:10px;flex-wrap:wrap}#tabs .grp{display:inline-flex;gap:2px;padding-left:10px;border-left:2px solid var(--line)}#tabs .grp:first-child{border-left:0;padding-left:0}#tabs .grp button{border-radius:0}#tabs .grp button:first-child{border-radius:8px 0 0 8px}#tabs .grp button:last-child{border-radius:0 8px 8px 0}#tabs .grp button:only-child{border-radius:8px}
.camlab{display:inline-flex;margin:0}.defchip{left:12px;top:auto;bottom:10px;background:rgba(255,255,255,.94);color:var(--ink);font-variant-numeric:tabular-nums}
.priorchip{border-color:#b45309;color:#7c2d12;white-space:normal;max-width:calc(100% - 24px);pointer-events:auto}
.chatform{align-items:flex-end}.inwrap{flex:1;min-width:0;display:flex;flex-direction:column;gap:3px}.intarget{font-size:12px;color:var(--sub)}.intarget b{color:var(--ink)}
.chatform textarea{width:100%;resize:vertical;min-height:44px;max-height:160px;border:1px solid var(--line);border-radius:8px;padding:7px 10px;font:inherit}
.lim{border-left:3px solid var(--amber);padding-left:8px;font-size:12px;color:#8a4b0d;margin:4px 0}details.badges>summary{cursor:pointer;font-size:12px;color:var(--sub)}
h2 #sessid{position:static;display:inline-block;margin:0 6px 0 4px;pointer-events:auto}
#vp.hasleg:not(.two) .cvw{margin-right:122px}.loadtag{transform:translate(-50%,-100%);pointer-events:none;font-weight:700;color:var(--ink);background:rgba(255,255,255,.92);z-index:3}
.resbar{font-size:12px;background:#eef3f8;border:1px solid var(--line);border-radius:8px;padding:4px 8px;margin-bottom:6px}.resbar button{font-size:12px;padding:1px 8px}.small{font-size:11px}.lim.ok{border-left-color:var(--line);color:var(--sub)}
.side .chat{min-height:0}.detail{display:flex;flex-direction:column;gap:10px;min-width:0}@media(min-width:1001px) and (min-height:620px){body{height:100vh;display:flex;flex-direction:column;overflow:hidden}.main{flex:1 1 auto;min-height:0;width:100%;overflow:hidden;align-items:stretch}.col:not(.side){overflow:auto;min-height:0}.side{display:flex;flex-direction:column;gap:10px;min-height:0;overflow:hidden;align-self:stretch}.side .chat{flex:13 1 0;min-height:220px;overflow:hidden}.msgs{flex:1 1 0;min-height:60px;max-height:none;overflow:auto}.detail{flex:8 1 0;min-height:0;overflow:auto;padding-right:2px}}@media(max-width:1000px),(max-height:619px){.msgs{max-height:34vh}}
@media(max-width:1000px){.main{grid-template-columns:1fr}.graphs{grid-template-columns:1fr}#vp.two{grid-template-columns:1fr}}
#sessid:empty,#engmode:empty,.pill:empty{display:none}#newmsg{align-self:flex-end;font-size:12px;padding:2px 10px;border-color:var(--teal);color:var(--teal)}
#pdlg{position:absolute;z-index:6;width:260px;max-width:calc(100% - 12px);background:#fff;border:1px solid var(--teal);border-radius:10px;box-shadow:0 6px 20px rgba(0,0,0,.22);padding:6px 8px;display:grid;gap:4px;font-size:12px}#pdlg[hidden]{display:none}#pdlg .pdhelp{font-size:11.5px;color:var(--mut,#53657a)}#pdlg .pdh{display:flex;justify-content:space-between;align-items:center}#pdlg .pds{margin-left:6px;margin-right:auto;font-size:11px;color:var(--mut,#666)}#pdlg .pdr{min-height:0;color:var(--ink);max-height:3.2em;overflow:hidden}#pdlg .pdr.bad{color:#a33}#pdlg form{display:flex;gap:4px}#pdlg input{flex:1;min-width:0}#pdlg.pdb{position:fixed;left:6px;right:6px;bottom:6px;top:auto;width:auto;max-width:none}
@media(max-width:1000px){body:has(#pdlg.pdb:not([hidden])){padding-bottom:260px}}
body.noconn #condBox,body.noconn #cases,body.noconn #chatform{opacity:.5;pointer-events:none}
@media(prefers-reduced-motion:reduce){*{scroll-behavior:auto}}

header h1{font-size:18px}header button,.stagebar button,#obsPanel button,#planBox button,#hypPanel button{min-height:40px}
header{flex-wrap:wrap;position:relative}#addchips{display:inline-flex;gap:6px}#addchips button{border-radius:999px}
.pop{position:absolute;z-index:20;left:18px;top:100%;background:#fff;border:1px solid var(--line);border-radius:12px;box-shadow:0 8px 24px rgba(24,44,64,.14);padding:10px;display:grid;gap:6px;min-width:260px;max-width:calc(100vw - 36px)}.pop .note{margin:0}.pop button{text-align:left;min-height:40px}.pop button[disabled]{opacity:.6;cursor:not-allowed}
.stage>*{flex-shrink:0}.diffitem[aria-pressed=true] .val{color:#bfe3e5}.diffitem[aria-pressed=true] .tag{color:#e8eef2;border-color:#8fa3b5}.stagebar{display:flex;gap:8px;align-items:center;flex-wrap:wrap}#modeSeg{display:inline-flex}#modeSeg button{border-radius:0;min-width:64px}#modeSeg button:first-child{border-radius:8px 0 0 8px}#modeSeg button:last-child{border-radius:0 8px 8px 0}#modeSeg button+button{margin-left:-1px}
#tabs .grp:first-child{display:none}#tabs .grp:nth-child(2){border-left:0;padding-left:0}
#stage[data-diff="1"] #vp .cvw{outline:2px dashed var(--hyp);outline-offset:-2px}.diffchip{left:12px;top:44px;border-color:var(--hyp);color:#7a4a30;white-space:normal;max-width:calc(100% - 140px)}
details.obs{padding:8px 12px}details.obs>summary{min-height:40px;display:flex;align-items:center;gap:8px}#obsbody{display:grid;gap:10px;padding-top:6px}.obsrow{display:grid;gap:4px}
.legendrow{display:grid;grid-template-columns:1fr 1fr;gap:10px}.legendrow>div{border:1px solid var(--line);border-radius:10px;padding:8px 10px;font-size:13px}.sw{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:6px;vertical-align:-1px}.sw.obs{background:var(--teal)}.sw.res{background:transparent;border:2px dashed var(--hyp)}
.diffitem{display:flex;gap:8px;flex-wrap:wrap;align-items:center;width:100%;text-align:left;margin:4px 0}.diffitem .val{font-variant-numeric:tabular-nums;color:var(--teal)}.tag{font-size:11px;border:1px solid var(--line);border-radius:999px;padding:0 8px;color:var(--sub)}.tag.hyp{border-color:var(--hyp);color:var(--hyp);font-weight:600}
#hypPanel{border-color:var(--hyp)}#hypPanel h2{color:var(--hyp)}#hyplist{list-style:none;margin:6px 0;padding:0;display:grid;gap:8px}
#planBox h2{margin-bottom:6px}#plangrid{display:grid;grid-template-columns:70px 1fr;gap:6px 8px;align-items:center;font-size:13px}#planin{width:110px;min-height:40px}.recalc{margin-top:8px;font-size:13px;border-left:3px solid var(--amber);padding:4px 8px;background:#fff7ed;border-radius:4px}.recalc[data-state=done]{border-color:var(--teal);background:#f1f8f8}.recalc[data-state=fail]{border-color:#c0392b;background:#fdecea}#planBox .row{display:flex;flex-wrap:wrap;gap:8px}#planBox .row button{flex:1 1 auto;white-space:nowrap}#plannote,#planprev{overflow-wrap:anywhere}.stages{list-style:none;margin:8px 0 0;padding:0;display:flex;flex-wrap:wrap;gap:4px;font-size:12px}.stages li{padding:2px 8px;border:1px solid var(--line);border-radius:10px;color:#667}.stages li[aria-current=step]{background:#fff7ed;border-color:var(--amber);color:#222;font-weight:700}.stages li[data-s=done][aria-current=step]{background:#f1f8f8;border-color:var(--teal)}.stages li[data-s=rejected][aria-current=step]{background:#fdecea;border-color:#c0392b}.stages li.past{color:#222}
.planprev{font-size:13px;margin:8px 0}.aiextra{display:flex;gap:6px;flex-wrap:wrap;align-items:center}.aiextra button[disabled]{opacity:.6;cursor:not-allowed}
.chatform button#chatsend,#chatsend{min-height:44px}#chatin{min-height:44px}
@media(max-width:1000px){.main{grid-template-columns:1fr}.stage{order:1}.side{order:2}.rail{order:3}.legendrow{grid-template-columns:1fr}}
/* 작업 공간(2026-12-12 개편): 왼쪽 모델·검토 트리 | 중앙 대상·결과 | 오른쪽 대화·조건·근거(한 번에 하나). 보조 패널을 닫으면 중앙이 넓어진다 */
.main{grid-template-columns:var(--lw,232px) minmax(0,1fr) var(--aiw,clamp(320px,26%,400px))}
.main .lefttree{grid-column:1;grid-row:1;min-width:0;display:flex;flex-direction:column;gap:10px;align-self:stretch;overflow:auto}
.main .rail,.main .side{grid-column:3;grid-row:1}.main .stage{grid-column:2;grid-row:1}
.main[data-aux=none]{grid-template-columns:var(--lw,232px) minmax(0,1fr)}.main[data-aux=none] .rail,.main[data-aux=none] .side{display:none}
.lefttree:empty{display:none}.main:has(.lefttree:empty){grid-template-columns:minmax(0,1fr) var(--aiw,clamp(320px,28%,420px))}.main:has(.lefttree:empty) .stage{grid-column:1}.main:has(.lefttree:empty) .rail,.main:has(.lefttree:empty) .side{grid-column:2}.main[data-aux=none]:has(.lefttree:empty){grid-template-columns:minmax(0,1fr)}
#workhead{gap:10px;padding:6px 14px}#workhead h1{font-size:16px;display:flex;align-items:center;gap:8px;margin:0}#workhead #cases button{padding:3px 11px}
#wh_primary{background:var(--teal);color:#fff;border-color:var(--teal);font-weight:600}#wh_primary[hidden]{display:none}
.whmore{position:relative}.whmore>summary{list-style:none;cursor:pointer;border:1px solid var(--line);border-radius:8px;padding:4px 12px;background:#fff;font-size:14px}.whmore>summary::-webkit-details-marker{display:none}.whmore[open]>summary{border-color:var(--teal)}
.whmenu{position:absolute;right:0;top:calc(100% + 6px);z-index:25;background:#fff;border:1px solid var(--line);border-radius:12px;box-shadow:0 8px 24px rgba(24,44,64,.14);padding:10px;display:grid;gap:8px;min-width:230px}.whmenu #addchips{display:flex;flex-wrap:wrap}
/* 기본 화면: 모델·검토 트리는 닫아 두고(트리 단추로 연다) 장면이 가장 넓다. 열면 왼쪽 열로 나타난다 */
.treetoggle{display:inline-block}
/* 같은 동작은 한 곳에: FAB에 담기는 작업 헤더의 주 동작이 대신 누른다. 떠 있는 단추는 화면에서만 감춘다 */
#fabpin{position:absolute!important;left:-9999px!important;width:1px!important;height:1px!important;overflow:hidden!important}
@media(min-width:1001px){
.main{grid-template-columns:minmax(0,1fr) var(--aiw,clamp(320px,26%,400px))}
.main .lefttree{display:none}.main .stage{grid-column:1}.main .rail,.main .side{grid-column:2}
.main[data-tree=open]{grid-template-columns:var(--lw,232px) minmax(0,1fr) var(--aiw,clamp(320px,26%,400px))}
.main[data-tree=open] .lefttree{display:flex;grid-column:1}.main[data-tree=open] .stage{grid-column:2}.main[data-tree=open] .rail,.main[data-tree=open] .side{grid-column:3}
.main[data-aux=none]{grid-template-columns:minmax(0,1fr)}.main[data-aux=none][data-tree=open]{grid-template-columns:var(--lw,232px) minmax(0,1fr)}
}
@media(max-width:1000px){.treetoggle{display:inline-block}.main .lefttree{display:none;grid-column:1;grid-row:3;order:4}.main[data-tree=open] .lefttree{display:flex}.main:has(.lefttree:empty) .stage{grid-column:1}}
.main[data-aux=cond] .side,.main[data-aux=chat] .rail,.main[data-aux=evid] .rail{display:none}
.main[data-aux=chat] #detail,.main[data-aux=evid] .chat{display:none}
#auxSeg button[data-alert="1"]::after{content:" ●";color:#b3261e;font-size:10px}
#auxSeg{display:inline-flex;gap:0}#auxSeg button{border-radius:0;margin-left:-1px}#auxSeg button:first-child{border-radius:8px 0 0 8px;margin-left:0}#auxSeg button:last-child{border-radius:0 8px 8px 0}
@media(max-width:1000px){.main[data-aux]{grid-template-columns:1fr}.main .stage,.main .rail,.main .side{grid-column:1}.main .stage{grid-row:1}.main .rail,.main .side{grid-row:2}}

@media(min-width:1001px) and (min-height:620px){.rail{overflow:auto;max-height:100%;align-self:stretch}}
"""

HTML = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ConT Physics</title><style>""" + CSS + MOBILE_CSS + GEN_CSS + EXAMPLES_CSS + """</style></head><body>
<header id="workhead"><h1 id="wh_h1"><span id="wh_title">물리 검토</span> <span id="wh_meta" class="pill"></span></h1>
<span id="cases" role="group" aria-label="사례"><button data-kind="beam" aria-pressed="true">보 3D</button> <button data-kind="heat" aria-pressed="false">열전달 4D</button></span>
<button id="treetoggle" type="button" aria-expanded="false" aria-controls="lefttree" class="treetoggle">트리</button>
<span class="sp"></span><span id="status" class="status" role="status" aria-live="polite"></span><button id="wh_primary" type="button" class="primary" hidden></button>
<details id="whmore" class="whmore"><summary>더보기</summary><div class="whmenu"><span id="addchips" role="group" aria-label="물리 작업"><button id="addphysb" type="button" aria-expanded="false" aria-controls="addphys">＋ 물리</button><button id="obsbtn" type="button" aria-expanded="false" aria-controls="obsPanel">관측 연결</button><button id="cmpbtn" type="button" aria-expanded="false" aria-controls="obsPanel">비교</button></span>
<div id="addphys" class="pop" hidden role="group" aria-label="물리 추가"><b>보려는 물리</b><button type="button" data-kind="beam">보 처짐 — 정적 해석 (지원)</button><button type="button" data-kind="heat">구멍 있는 판 열전달 — 4D (지원)</button><button type="button" disabled aria-describedby="addphyswhy">냉각 구조 · 그 외 물리 (연결 전)</button><div class="note" id="addphyswhy">연결 전: 냉각 구조(K0–K4)와 다른 물리는 아직 화면에 연결되지 않았습니다.</div></div>
<button id="shot">화면 저장(PNG)</button></div></details></header>
<div id="connreq" class="jobbar" data-state="failed" role="alert" hidden>서버에 연결할 수 없습니다(연결 필요). 계산·편집은 서버가 연결된 뒤에만 쓸 수 있습니다. <button type="button" onclick="location.reload()">다시 확인</button></div>
<div class="main" id="mainGrid" data-aux="none">
<aside class="lefttree" id="lefttree" aria-label="모델·검토 트리"></aside>
<aside class="rail" id="rail" aria-label="조건과 화면 표현"><div id="railbody" class="railbody">
 <details class="card fold" id="condBox"><summary>계산 조건 <span class="note" id="condsum">(바꾸면 다시 계산합니다)</span></summary>
  <div class="kv"><div id="target"></div><div>선택 부품 <b id="sel">없음</b></div><div id="numbers"></div></div>
  <div id="cond"></div></details>
 <details class="card fold" id="viewBox"><summary>화면 표현 <span class="note">(계산값은 바뀌지 않습니다)</span></summary>
  <div id="scalerow"><label>변형 표시 확대 배율 <span class="row"><input id="scale" type="range" min="0" max="6" step="0.05" value="4.5"><b id="scaleval"></b></span></label><div class="row"><button id="scaleauto">자동</button><button id="scale1">×1 (실제)</button></div><div class="note" id="scaleinfo"></div></div>
  <div id="exprow"><label>부품 분해(표시용) <input id="explode" type="range" min="0" max="1.5" step="0.05" value="0"></label></div>
  <label class="i">외형 <select id="lookSel" aria-label="화면 외형(계산 재질과 별개)"></select></label><label class="i">표시 <select id="dmodeSel" aria-label="표시 방식"></select></label><label class="i">조명 <select id="lightSel" aria-label="조명"></select></label>
  <label class="i"><input type="checkbox" id="clipon"> 단면 사용</label><label>단면 축 <select id="axis"></select></label><label>단면 위치 <input id="cpos" type="range" min="0" max="1" step="0.005" value="0.5"></label><label class="i"><input type="checkbox" id="cflip"> 반대쪽 제거</label><div class="note" id="clipinfo"></div>
  <label class="i"><input type="checkbox" id="shadow" checked> 그림자</label><label class="i"><input type="checkbox" id="edges" checked> 모서리선</label></details>
 <details class="card fold" id="runinfo"><summary>개발 정보 <span class="note">(코드 버전·AI 해석 방식·그래픽)</span></summary>
  <div class="kv"><div>대상 <b id="ri_target"></b></div><div>저장 번호 <b id="ri_sid">아직 없음</b></div><div>복원 정보 <b id="ri_restore">없음</b></div><div>실행 SHA(서버) <b id="ri_sha">확인 중</b></div><div>화면 SHA <b id="ri_screen">확인 중</b> <span id="ri_cmp" class="note"></span></div><div>API 기준 주소 <b id="ri_base"></b></div><div>시작 <b id="ri_start"></b></div><div>대화 해석 <b id="engine"></b></div><div>화면 구분 <b>검토 화면 · 독립 실행</b></div><div class="note">GL: <span id="glinfo"></span></div></div></details>
</div></aside>
<div class="col stage" id="stage" data-diff="0">
 <div class="bar stagebar"><span id="modeSeg" role="group" aria-label="보기 모드"><button type="button" data-mode="struct" aria-pressed="false">구조</button><button type="button" data-mode="phys" aria-pressed="true">물리</button><button type="button" data-mode="diff" aria-pressed="false">차이</button></span><span id="tabs" role="group" aria-label="표현"></span><span class="sp"></span><span role="group" aria-label="카메라"><label class="i camlab">시점 <select id="camSel" aria-label="시점 선택"><option value="iso">등각</option><option value="front">정면</option><option value="top">위</option><option value="side">측면</option><option value="end">끝면</option></select></label> <button id="fitbtn" type="button" title="대상 전체가 보이도록 맞춤">맞춤</button></span> <span id="auxSeg" role="group" aria-label="보조 패널(한 번에 하나)"><button id="railtoggle" type="button" data-aux="cond" aria-expanded="false" aria-pressed="false" aria-controls="rail">조건</button><button id="aitoggle" type="button" data-aux="chat" aria-expanded="false" aria-pressed="false" aria-controls="aiside">대화</button><button id="evtoggle" type="button" data-aux="evid" aria-expanded="false" aria-pressed="false" aria-controls="aiside">근거</button></span></div>
 <div id="vp"><div id="legend"><div id="lgbar"></div><div class="lgl"><span id="lghi"></span><span id="lgmid"></span><span id="lglo"></span></div></div><div class="cvw"><div id="ready" class="ready">장면을 준비하는 중입니다…</div><canvas id="cv" aria-label="3D 보기: 끌어서 회전, 휠로 확대, Shift 끌기로 이동, 클릭으로 선택"></canvas><div class="chip" id="chipA">A</div><div class="chip defchip" id="defchip" role="status"></div><div class="chip loadtag" id="loadtag" hidden></div><div class="chip diffchip" id="diffchip" role="status" hidden>차이 보기 — 관측이 연결되지 않아 표시할 차이가 없습니다(연결 전). 3D에는 예측만 보입니다.</div>
  <div id="tip" hidden></div></div>
  <div class="cvw" id="cv2wrap" hidden><canvas id="cv2" aria-label="비교 B 3D 보기"></canvas><div class="chip">B · 비교 재질 <select id="bmat" aria-label="비교 재질"></select></div><div class="chip defchip priorchip" id="bprior" role="status" hidden></div></div></div>
 <div class="note" id="lgcap"><b id="lgname"></b> · <span id="lgnote"></span></div>
 <div id="timebar" class="card" hidden><button id="play" aria-pressed="false">재생</button><input id="seek" type="range" min="0" max="60" value="0" aria-label="시간 이동"><span id="tread"></span>
  <label class="i">재생 <select id="speed"><option value="fit" selected>전체 구간 8초</option><option value="1">실제 시간 ×1</option><option value="5">실제 시간 ×5</option><option value="20">실제 시간 ×20</option></select></label><span id="rate" class="note"></span>
  <span class="note">재생은 계산기가 낸 시각별 프레임입니다. 프레임 사이는 보간하지 않습니다.</span></div>
 <div id="beamplay" class="card" hidden><span id="beamplayrow"><button id="beamplayb">설명용 재생</button></span> <span class="note">정적 해석입니다. 이전 하중 → 현재 하중 전환은 설명용 재생이며 진동·시간 응답이 아닙니다(물리 시간 없음).</span>
  <input id="t01" type="range" min="0" max="1" step="0.01" value="1" aria-label="이전→현재 전환 위치"></div>
<details id="obsPanel" class="card fold obs"><summary>관측과 예측 <span class="note" id="obsstate">관측 연결 전 · 예측만 표시</span></summary>
<div id="obsbody"><div class="obsrow"><span><b>관측</b> <span id="obsfile">연결된 관측 파일 없음</span></span><span><button id="obsconnect" type="button" disabled aria-describedby="obsconnwhy">관측 파일 연결</button></span><div id="obsconnwhy" class="note">연결 전: 관측 파일을 읽어 비교하는 기능은 이 화면에 아직 연결되지 않았습니다. 연결 뒤에는 파일 해시·센서·단위·시간·품질이 맞는 값만 비교하며, 빠진 값을 0으로 채우거나 보간하지 않습니다.</div></div>
<div class="legendrow"><div id="lg_diff"><span class="sw obs"></span><b>관측 차이</b> = 관측 − 예측<br><span class="note">부호: +는 관측이 예측보다 큼. 측정에서 나온 값입니다. <b id="lgdiffv">연결 전</b></span></div><div id="lg_res"><span class="sw res"></span><b>물리식 잔차</b><br><span class="note">예측이 지배 방정식을 만족하는 정도입니다. 관측과 무관한 별개 값입니다. <b id="lgresv">연결 전</b></span></div></div>
<div id="difflist" role="group" aria-label="차이 지점"></div><div><button id="hypbtn" type="button" disabled aria-describedby="hypwhy">숨은 물리 살펴보기</button> <span class="note" id="hypwhy">차이 지점을 고르면 쓸 수 있습니다. 결과는 가설 후보이며 원인이 확정된 것이 아닙니다.</span></div>
 <details id="graphsBox" class="fold"><summary>예측 그래프·수치 <span class="note">(요청하거나 근거를 확인할 때 펼칩니다)</span></summary><div class="graphs"><div class="card"><div id="g1"></div><div class="cap" id="g1t"></div></div><div class="card"><div id="g2"></div><div class="cap" id="g2t"></div></div></div></details>
</div></details>
</div>
<aside class="col side" id="aiside"> <section class="card chat" aria-label="ConT와 탐구하기"><h2>ConT와 탐구하기 <span id="sessid" class="chip" title="이 대화·형상·보기 상태는 자동 저장되며 주소의 ?session= 으로 복원됩니다"></span><span id="engmode" class="pill"></span></h2><div id="jobbar" class="jobbar" role="status" aria-live="polite" hidden></div>
  <div id="savebar" class="selbar" role="status" aria-live="polite" hidden></div>
  <div id="selbar" class="selbar" aria-live="polite"></div>
  <div id="msgs" class="msgs" role="log" aria-live="polite" tabindex="0" aria-label="대화 기록"></div><button id="newmsg" type="button" hidden>새 응답 보기 ↓</button>
  <div id="sugg" class="sugg"></div>
  <div id="exq" hidden></div>
  <form id="chatform" class="chatform"><div class="inwrap"><div id="intarget" class="intarget" aria-live="polite"></div><textarea id="chatin" rows="2" maxlength="500" autocomplete="off" placeholder="예: 이 하중을 반으로 줄여줘" aria-label="ConT에게 말하기"></textarea><div class="note small" id="inhelp">Enter 전송 · Shift+Enter 줄바꿈</div></div><button id="chatsend" type="submit">보내기</button></form>
 </section>
 <div class="detail" id="detail">
<section class="card" id="planBox" aria-label="변경안" hidden><h2>변경안 <span id="plantarget" class="note"></span></h2>
<div id="plangrid"><span>현재</span><b id="plancur">—</b><span>변경안</span><span><input id="planin" type="number" step="any" inputmode="decimal" aria-label="변경안 값" aria-describedby="planprev"> <span id="planunit"></span></span></div>
<div id="planprev" class="planprev" aria-live="polite"></div>
<div class="row"><button id="planapply" type="button" disabled>변경 요청 보내기</button><button id="plancancel" type="button">미리보기 지우기</button><button id="planundo" type="button" disabled aria-describedby="planundowhy">되돌리기</button></div>
<div id="planundowhy" class="note">되돌리기는 연결 전입니다(이전 형상을 서버에서 복원하는 기능이 없습니다). 지금은 대화로 이전 값을 다시 요청하세요.</div>
<ol id="planstages" class="stages" aria-label="변경 요청 진행 단계" hidden><li data-s="accepted">요청 접수</li><li data-s="reflected">변경 반영</li><li data-s="calc">계산 중</li><li data-s="done">계산 완료</li><li data-s="rejected">거절·실패</li></ol>
<div id="plannote" class="recalc" role="status" aria-live="polite" hidden></div></section>
<section class="card" id="hypPanel" aria-label="숨은 물리 후보" hidden><h2>숨은 물리 후보 <span class="tag hyp">가설</span></h2><div id="hypsrc" class="note"></div><ul id="hyplist"></ul><p class="note">후보는 가설입니다. 가능성 수치를 붙이지 않았고 원인이 확정된 것이 아니며, 확인하려면 추가 계산이나 관측이 필요합니다.</p><button id="hypclose" type="button">닫기</button></section>
<section class="card" id="resumeBox" aria-label="검토 기록"><h2>검토 기록</h2><div class="aiextra"><button id="resumebtn" type="button" disabled aria-describedby="resumewhy">검토 기록에서 이어보기</button><span class="note" id="resumewhy">연결 전: 목록은 아직 없습니다. 이 화면의 저장·복원은 주소의 ?session= 으로 합니다.</span></div></section>
 <section class="card" id="evid" aria-label="해석 근거"><h2>해석 근거 <span class="note" id="evidfor"></span></h2><div id="resbar" class="resbar" role="status" hidden></div><div id="femres" class="femres" hidden></div><div id="evidbody"></div>
  <details class="more"><summary>상세 근거(입력값·계산 방식·출처)</summary><div id="evidmore" class="kv"></div><div class="kv" id="prov"></div></details></section>
</div></aside></div>
""" + GEN_HTML + """<div id="nogl" hidden>이 브라우저에서는 WebGL을 쓸 수 없어 3D를 그리지 못합니다.</div>
<script type="application/json" id="cfg">__CFG__</script>
<script type="application/json" id="mats">__MATS__</script>
<script type="application/json" id="looks">__LOOKS__</script>
<script>""" + RENDERER_JS + APP_JS + REDESIGN_JS + TREE_JS + LINK_OPEN_JS + FAB_PIN_JS + REVIEWS_JS + CAD_FORM_JS + GEN_JS + EXAMPLES_JS + PHYS_EXAMPLES_JS + PHYS_PANELS_JS + """
document.addEventListener('DOMContentLoaded',()=>{document.getElementById('fitbtn').onclick=()=>window.__phys.V1.fit(window.__phys.V1.bb);});
</script></body></html>"""


def api_base() -> str:
    """API 기준 주소(환경 변수 CONT_API_BASE). 비어 있으면 같은 출처로 요청한다. 키·비밀은 여기에 넣지 않는다."""
    return os.environ.get("CONT_API_BASE", "").strip().rstrip("/")


def page(api_base_value: str | None = None, screen_sha: str | None = None) -> str:
    from cont.buildinfo import git_sha
    from cont.view.phys3d import look
    cfg = {"api_base": api_base() if api_base_value is None else api_base_value.strip().rstrip("/"),
           "screen_sha": git_sha() if screen_sha is None else screen_sha}
    cfg_json = json.dumps(cfg, ensure_ascii=True).replace("<", "\\u003c")
    return (HTML.replace("__CFG__", cfg_json).replace("__MATS__", json.dumps(MATERIALS, ensure_ascii=False))
            .replace("__LOOKS__", json.dumps(look.public(), ensure_ascii=False)))
