"""Physics 범용 작업 공간 화면: 진입 선택(새 작업·CAD 가져오기·기존 작업·예제)과 공통 본문(대상 트리·큰 장면·선택 위치의 조건·대화·근거·실행 이력).

- 기본 진입은 어떤 대상도 열지 않는다. 보 해석은 '예제'를 골랐을 때(?example=beam) 기존 화면 그대로 열린다.
- 계산 엔진이 없는 대상은 열기·부위 선택·대화·재료 연결·메모·저장이 되고, 계산만 '계산 미지원'으로 막힌다. 보 모델로 바꿔 계산하지 않는다.
- 이 화면은 물리 수치를 만들지 않는다. 표시하는 수치는 서버가 형상에서 잰 값(크기·면적·부피)이다.
"""

GEN_CSS = r"""
body[data-mode=entry] .main,body[data-mode=gen] .main,body[data-mode=entry] #cases,body[data-mode=gen] #cases,body[data-mode] #addchips,body[data-mode=entry] #shot,body[data-mode=gen] #shot{display:none!important}
body:not([data-mode]) #gentry,body:not([data-mode]) #gws{display:none}
#gentry{padding:18px;display:grid;gap:14px;width:min(100%,980px);box-sizing:border-box;margin:0 auto}#gentry h2{margin:0;font-size:clamp(22px,3vw,30px);color:var(--ink)}
#entrygrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}
.ent{border:1px solid var(--line);border-radius:12px;background:#fff;padding:12px;display:grid;gap:8px;align-content:start}.ent h3{margin:0;font-size:15px}.ent button,.ent input,.ent label.btn{min-height:44px}.ent .note{margin:0}
#ent_new{border-color:var(--teal);padding:clamp(14px,3vw,24px);gap:12px}#ent_new .entry-actions{display:flex;flex-wrap:wrap;gap:8px;align-items:center}#ent_name{min-width:0;flex:1 1 200px;border:1px solid var(--line);border-radius:8px;padding:8px 12px}#ent_create{background:var(--teal);border-color:var(--teal);color:#fff;font-weight:700}#ent_create:disabled{opacity:.65;cursor:wait}
label.btn{display:inline-flex;align-items:center;justify-content:center;border:1px solid var(--teal);color:var(--teal);border-radius:8px;padding:0 12px;cursor:pointer;background:#fff}
#oldlist{list-style:none;margin:0;padding:0;display:grid;gap:6px}#oldlist button{width:100%;text-align:left;min-height:44px}
#gws{display:grid;grid-template-columns:210px minmax(0,1fr) 360px;gap:10px;padding:10px;height:calc(100vh - 66px);min-height:520px}
#gws .gcol{min-height:0;overflow:auto;display:grid;gap:10px;align-content:start}
#gscene{position:relative;min-height:0;border:1px solid var(--line);border-radius:12px;overflow:hidden;background:#e9eef3}#gcv{width:100%;height:100%;display:block;touch-action:none}
#gbox{position:absolute;left:12px;top:12px;z-index:3;background:#fff;border:1px solid var(--teal);border-radius:10px;padding:6px 10px;font-size:12.5px;max-width:260px;cursor:grab;box-shadow:0 4px 14px rgba(24,44,64,.18);touch-action:none}#gbox b{display:block}
#gws .tree{list-style:none;margin:0;padding:0;display:grid;gap:2px}#gws .tree button{width:100%;text-align:left;min-height:36px}#gws .tree button[aria-selected=true]{font-weight:700;background:#e4f1f2}
#gws .gcard{border:1px solid var(--line);border-radius:12px;background:#fff;padding:10px;display:grid;gap:6px;font-size:13px}#gws .gcard h3{margin:0;font-size:14px}#gws .gcard .tag{justify-self:start}
#gmsgs{display:grid;gap:6px;max-height:220px;overflow:auto}#gmsgs .u{justify-self:end;background:#e4f1f2;border-radius:10px;padding:4px 8px}#gmsgs .a{background:#f3f5f8;border-radius:10px;padding:4px 8px}
.gunsup{border-left:3px solid #b3261e;background:#fff3f1;padding:6px 8px;border-radius:4px}.grcconf{display:grid;gap:4px}.grodraft{display:grid;gap:4px;border-left-color:#8a6d00;background:#fff8e1}#gws .grodraft .grcbtn button{flex:1 1 130px;min-height:44px;height:auto;box-sizing:border-box}.grcconf .grct{font-size:15px}.grcrow{display:grid;grid-template-columns:minmax(7.5em,auto) 1fr;gap:2px 8px;font-size:14px;word-break:keep-all}.grcrow span{color:var(--sub)}.grcrow b{font-weight:600;overflow-wrap:anywhere}.grcbtn{display:flex;flex-wrap:wrap;gap:8px;margin:4px 0 0}#gws .grcconf .grcbtn button{flex:1 1 170px;min-height:44px;height:auto;box-sizing:border-box}#gws .grcconf .grcbtn button[data-act=ccmine]{background:var(--teal);border-color:var(--teal);color:#fff;font-weight:700}.grcmore summary{cursor:pointer;min-height:36px;display:inline-flex;align-items:center;font-size:13px;color:var(--sub)}.grcwarn{color:#b3261e}
.grruncond{margin-top:6px;padding:6px 8px;border-left:3px solid #51606b;background:#f6f4ef;border-radius:4px;font-size:13px}
#gws .kv{display:grid;gap:6px}#gws label{display:grid;gap:2px;font-size:12.5px}#gws .row{display:flex;gap:6px;flex-wrap:wrap}#gws .row>*{min-height:40px}
#garrive{margin:8px 10px 0;padding:8px 10px;border-radius:8px;border-left:4px solid #397F83;background:#f1f8f8;font-size:13px}#garrive[data-state=stale],#garrive[data-state=missing]{border-color:#b3261e;background:#fff3f1}
#glegend{position:absolute;right:10px;bottom:10px;z-index:3;background:rgba(255,255,255,.94);border:1px solid var(--line);border-radius:8px;padding:6px 8px;font-size:12px;max-width:230px}
#glegend .gbar{height:10px;border-radius:5px;background:linear-gradient(90deg,#440154,#3b528b,#21918c,#5ec962,#fde725);margin:4px 0 2px}#glegend .gbarl{display:flex;justify-content:space-between}
.gstalechip{background:#fdeceb;color:#b3261e;border-radius:8px;padding:0 6px}
.grscope{border:1px solid var(--line);border-radius:8px;padding:8px 10px;margin:6px 0}.gscopechip{display:inline-block;border:1px solid var(--line);border-radius:8px;padding:0 6px;background:#f3f6fa}
#gshdlg{position:fixed;inset:0;z-index:60;background:rgba(0,0,0,.4);display:flex;align-items:center;justify-content:center}.gshbox{background:#fff;border-radius:10px;width:min(560px,92vw);max-height:90vh;display:flex;flex-direction:column}.gshhead{padding:10px 14px;border-bottom:1px solid var(--line)}.gshhead h3{margin:0;font-size:16px}.gshbody{padding:10px 14px;overflow:auto;display:grid;gap:8px}.gshfoot{position:sticky;bottom:0;background:#fff;border-top:1px solid var(--line);padding:8px 14px;display:flex;gap:8px;justify-content:flex-end;flex-wrap:wrap}.gshrow{border:1px solid var(--line);border-radius:8px;padding:6px 8px;margin:4px 0}.gshcheck{display:block;min-height:36px}
@media(max-width:1000px){#gshdlg{align-items:flex-end}.gshbox{width:100vw;max-height:100vh;height:100vh;border-radius:0}.gshfoot button,.gshbody select,.gshbody input{min-height:44px}.gshfoot{justify-content:stretch}.gshfoot button{flex:1 1 40%}}
.gfilebad{background:#fdeceb;color:#b3261e;border-radius:8px;padding:0 6px}
.gfilestate{border:1px solid #b3261e;border-left-width:5px;background:#fff6f5;border-radius:8px;padding:8px 10px;margin-top:6px;overflow-wrap:anywhere}.gfilerow{display:flex;flex-wrap:wrap;gap:4px;margin:4px 0}.gfilechip{border:1px solid #08757a;color:#08757a;border-radius:8px;padding:0 6px;font-size:12px}.gfilechipold{border-style:dashed;color:#6b6b6b;border-color:#6b6b6b}
#gstale{position:absolute;left:10px;bottom:10px;z-index:3;background:#fff3f1;border:1px solid #b3261e;color:#7a1a14;border-radius:8px;padding:6px 8px;font-size:12px;max-width:min(60%,420px)}
.gcmp{width:100%;border-collapse:collapse;font-size:12px}.gcmp th,.gcmp td{border-bottom:1px solid var(--line);padding:3px 4px;text-align:right}.gcmp th:first-child,.gcmp th[scope=row]{text-align:left;font-weight:600}
.grunshow{min-height:32px;margin-left:4px}
.grw{position:absolute;z-index:4;display:flex;flex-direction:column;box-sizing:border-box;width:clamp(230px,31%,340px);max-height:58%;overflow:hidden;background:#fff;border:2px solid var(--teal);border-radius:10px;box-shadow:0 6px 18px rgba(24,44,64,.22);font-size:12.5px;pointer-events:auto}
.grw[data-active=true]{z-index:5;max-height:calc(100% - 16px);box-shadow:0 0 0 3px rgba(224,138,0,.55),0 6px 18px rgba(24,44,64,.22)}
.grw[data-sized=true]{max-height:calc(100% - 4px)}.grw[data-collapsed=true] :is(.grbody,.grresize){display:none}
.grwh{display:flex;flex:none;align-items:center;gap:6px;padding:4px 6px;cursor:grab;background:#f4f7fa;touch-action:none}.grwh button{min-height:28px;min-width:28px}
.grw .grbody{flex:1 1 auto;min-height:0;overflow:auto;align-content:start;overflow-wrap:anywhere}.grw .grtabs{flex-wrap:wrap}
.grresize{align-self:flex-end;flex:none;width:28px;height:24px;padding:0;border:0;border-radius:4px;background:#f4f7fa;color:#397f83;cursor:nwse-resize;touch-action:none}.grresize:focus-visible{outline:2px solid #397f83;outline-offset:-2px}
.grb{display:inline-flex;align-items:center;justify-content:center;min-width:22px;height:22px;border-radius:11px;color:#fff;font-weight:700;font-size:12px}.grname{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.grstate{font-size:11px;color:#7a5a00;max-width:72px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.grw[data-collapsed=true]{width:min(204px,31%)}
.grtabs{display:flex;gap:3px;flex-wrap:nowrap}.grtabs button{padding:4px 6px;white-space:nowrap;font-size:12px;border:1px solid var(--line);border-radius:8px;background:#fff;color:#1d3a4a}.grtabs button[aria-selected=true]{background:#e4f1f1;border-color:#397F83;font-weight:600}.grpane[hidden]{display:none}.grdet{border-top:1px solid var(--line);padding-top:6px}.gid{display:inline-block;vertical-align:baseline}.gid summary{cursor:pointer;color:#587083;font-size:11.5px}.grhelp{margin:4px 0}.grbody{padding:6px 8px;display:grid;gap:8px}.grsec{display:grid;gap:4px;border-top:1px solid var(--line);padding-top:6px}.grsec:first-of-type{border-top:0}
.grthread{display:grid;gap:4px;max-height:150px;overflow:auto}.grthread .u{justify-self:end;background:#e4f1f2;border-radius:10px;padding:3px 7px}.grthread .a{background:#f3f5f8;border-radius:10px;padding:3px 7px}
.grin{width:100%;box-sizing:border-box}.grhyp{border:1px solid var(--line);border-radius:8px;padding:5px;display:grid;gap:4px}.grev{margin:0;padding-left:16px}
#grevlayer{position:absolute;inset:0;pointer-events:none;z-index:4}#grevlines{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:3}
#grevbody{display:grid;gap:6px}.grlist{list-style:none;margin:0;padding:0;display:grid;gap:4px}.grlist li{display:flex;gap:4px;flex-wrap:wrap;align-items:center}.grchip{flex:1;text-align:left;min-height:36px;border:2px solid var(--line);background:#fff;color:#1a2a3a;border-radius:8px}.grchip[aria-pressed=true]{background:#fff6e6;color:#1a2a3a}
#grevdetail{display:block}.grdockbar{display:flex;align-items:center;gap:8px;justify-content:space-between;margin:0 0 6px}.grdockbar button{min-height:36px}.grdocknote{border:1px dashed var(--line);border-radius:8px;padding:8px;display:grid;gap:6px}#gws #grev{order:-1}
#gseg{display:none}
#gws #gwelcome{display:none}
#gws[data-welcome]{grid-template-columns:minmax(0,760px);justify-content:center;align-content:start;padding:clamp(16px,4vw,52px) 16px;box-sizing:border-box;height:auto;min-height:0}
#gws[data-welcome] #gcolL,#gws[data-welcome] #gscene,#gws[data-welcome] #gcolR>.gcard:not(#gchat){display:none}
#gws[data-welcome] #gcolR{display:grid;min-width:0;overflow:visible;gap:16px}
#gws[data-welcome] #gwelcome{display:grid;gap:10px}#gwelcome h2{font-size:clamp(22px,4vw,32px);margin:0}#gwelcome p{margin:0}#gwelcome button{min-height:44px}
#gws[data-welcome] #gchat{padding:clamp(14px,3vw,24px);gap:12px}#gws[data-welcome] #gchatfor,#gws[data-welcome] #gnote,#gws[data-welcome] #gmsgs:empty{display:none}
#gws[data-welcome] #gin{width:100%;box-sizing:border-box;min-height:90px;padding:10px 12px;border:1px solid var(--line);border-radius:8px;font:inherit}#gws[data-welcome] #gsend{min-height:44px;justify-self:end;background:var(--teal);border-color:var(--teal);color:#fff}
#gws[data-welcome] #gworkdetails{justify-self:start}body[data-mode=gen] #gws[data-welcome]~#gseg{display:none}
@media(max-width:1000px){#grevdetail{display:block}.grdockbar #grfloat{display:none}#grevlayer,#grevlines{display:none}#gws{grid-template-columns:1fr;height:auto}#gscene{order:-1;height:clamp(260px,44vh,420px)}body[data-mode=gen] #gseg{display:inline-flex;position:fixed;left:0;right:0;bottom:0;z-index:30;background:#fff;border-top:1px solid var(--line);padding:6px;gap:6px;justify-content:center}#gseg button{min-height:44px;flex:1}
 #gws[data-aux=none] .gcol{display:none}#gws[data-aux=rev] #gcolL{display:none}#gws[data-aux=rev] .gcond,#gws[data-aux=rev] .gchat,#gws[data-aux=rev] .gevid,#gws[data-aux=cond] #grev,#gws[data-aux=chat] #grev,#gws[data-aux=evid] #grev{display:none}#gws[data-aux=tree] #gcolR,#gws[data-aux=cond] #gcolL,#gws[data-aux=chat] #gcolL,#gws[data-aux=evid] #gcolL{display:none}
 #gws[data-aux=cond] .gchat,#gws[data-aux=cond] .gevid,#gws[data-aux=chat] .gcond,#gws[data-aux=chat] .gevid,#gws[data-aux=evid] .gcond,#gws[data-aux=evid] .gchat{display:none}#gws{padding-bottom:70px}}
"""

GEN_HTML = r"""
<section id="gentry" hidden aria-label="작업 시작">
 <div class="ent" id="ent_new">
  <h2>무엇을 알아보고 싶으세요?</h2>
  <p class="note">새 작업에서 궁금한 점을 대화로 이야기해 보세요.</p>
  <form class="entry-actions" id="ent_start">
   <input id="ent_name" type="text" maxlength="80" placeholder="작업 이름 (선택)" aria-label="새 작업 이름">
   <button id="ent_create" type="submit">대화로 시작</button>
  </form>
  <p class="note" id="ent_status" role="status" hidden></p>
 </div>
 <div id="entrygrid">
  <div class="ent" id="ent_cad"><h3>CAD 가져오기</h3><label class="btn" for="ent_file">STEP · STL 파일 선택</label><input id="ent_file" type="file" accept=".step,.stp,.stl" hidden><div class="note" id="ent_cadmsg">파일을 읽어 부품·면으로 나눕니다. 읽기만 하며 계산하지 않습니다.</div></div>
  <div class="ent" id="ent_old"><h3>기존 작업</h3><ul id="oldlist"><li class="note">목록을 불러오는 중…</li></ul></div>
  <div class="ent" id="ent_ex"><h3>예제</h3><button id="ent_beam" type="button">보 처짐(양 끝 단순 지지) — 계산 지원</button><p class="note">기존 보 계산 화면입니다. 하중을 바꿔 다시 계산할 수 있습니다.</p></div>
 </div>
</section>
<div id="garrive" hidden role="status" aria-live="polite"></div>
<section id="gws" hidden aria-label="범용 작업 공간">
 <div class="gcol" id="gcolL"><div class="gcard" id="gtree"><h3>부품·면 목록</h3><div id="gtreebody"></div></div><div class="gcard gruns"><h3>실행 이력</h3><ol id="gruns" style="margin:0;padding-left:18px"></ol><div class="note" id="grunsnote"></div></div></div>
 <div id="gscene"><canvas id="gcv" aria-label="3D 보기: 끌어서 회전, 휠로 확대, 클릭으로 부위 선택" tabindex="0"></canvas><div id="gbox" hidden role="group" aria-label="선택한 부위 상자(끌어서 위치만 옮길 수 있음)"></div><div id="glegend" hidden aria-live="polite"></div><div id="gstale" hidden role="status"></div><svg id="grevlines" aria-hidden="true"></svg><div id="grevlayer"></div></div>
 <div class="gcol" id="gcolR">
  <header id="gwelcome">
   <h2>무엇을 알아보고 싶으세요?</h2>
   <p class="note">만들려는 것과 궁금한 점을 이야기해 보세요.</p>
   <div class="row" id="gexamples" role="group" aria-label="예시 질문">
    <button type="button">선반이 무게를 얼마나 버틸 수 있는지 알고 싶어요.</button>
    <button type="button">부품에 열이 어떻게 전달되는지 보고 싶어요.</button>
   </div>
   <button type="button" id="gworkdetails">3D 작업 화면 열기</button>
  </header>
  <div class="gcard" id="gwho" aria-live="polite"></div>
  <div class="gcard grevcard" id="grev" data-panel="rev"><h3>검토 목록</h3><details class="grhelp"><summary>처음이라면</summary><div class="note">부위마다 따로 질문·조건·가설·근거를 정리하는 창을 만듭니다. 창을 옮기거나 접거나 닫아도 계산은 시작되지 않고 내용은 지워지지 않습니다. 하중은 부품에 작용하는 힘(N), 응력은 그 힘으로 재료 안에 생기는 힘의 세기(MPa)입니다. 가설은 확인이 필요한 설명이고, 근거는 가설을 뒷받침하거나 반대하는 관찰·측정·계산입니다.</div></details><div id="grevbody"></div><div id="grevdetail" data-review=""><div class="grdockbar"><b id="grdocktitle"></b><button type="button" data-act="float" id="grfloat" title="이 검토를 장면 위 독립 창으로 펼칩니다(질문·조건은 그대로)">창으로 펼치기</button></div><div class="grbody"></div></div></div>
  <div class="gcard gcond" id="gcond" data-panel="cond"><h3>조건</h3><div id="gcondbody"></div></div>
  <div class="gcard gchat" id="gchat" data-panel="chat"><h3>대화 <span class="note" id="gchatfor"></span></h3><div id="gmsgs" role="log" aria-live="polite"></div><form id="gform" style="display:grid;gap:6px"><textarea id="gin" rows="2" maxlength="500" aria-label="선택한 부위에 대해 말하기"></textarea><button id="gsend" type="submit">보내기</button></form><div class="row"><button id="gnote" type="button">메모로 저장</button></div></div>
  <div class="gcard gevid" id="gevid" data-panel="evid"><h3>근거</h3><div id="gevidbody"></div></div>
 </div>
</section>
<div id="gseg" role="group" aria-label="보조 패널"><button type="button" data-aux="tree" aria-pressed="false">대상</button><button type="button" data-aux="cond" aria-pressed="false">조건</button><button type="button" data-aux="rev" aria-pressed="false">검토</button><button type="button" data-aux="chat" aria-pressed="false">대화</button><button type="button" data-aux="evid" aria-pressed="false">근거</button></div>
"""

GEN_JS = r"""
(function(){'use strict';
const $=id=>document.getElementById(id);
const esc=s=>String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const Q=new URLSearchParams(location.search),TID=Q.get('target')||'',PJ=Q.get('project')||'';
const CFG=JSON.parse($('cfg').textContent),AB=String(CFG.api_base||'').replace(/\/+$/,'');
const api=p=>AB+p;
const ENTRY=document.body.dataset.entry!=='example'&&!(Q.get('session')||Q.get('example')||TID||Q.get('from')||Q.get('kind')||(Q.get('project')&&Q.get('result')));
const keep=()=>PJ?'&project='+encodeURIComponent(PJ):'';
const go=q=>{location.href=location.pathname+'?'+q+keep()};
async function jpost(b){if(!(await scopeLive()))return{ok:false,status:0,j:{error:'로그인한 계정이 바뀌었거나 로그인이 끝나 보내지 않았습니다.'}};if(PJ&&b.project==null)b=Object.assign({project:PJ},b);const r=await fetch(api('/api/target'),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});const j=await r.json().catch(()=>({error:'응답을 읽지 못했습니다'}));return{ok:r.ok,status:r.status,j}}
function fmt(v,n){return typeof v==='number'&&isFinite(v)?String(Math.round(v*Math.pow(10,n))/Math.pow(10,n)):'—'}
/* ---------- 진입 선택 ---------- */
async function entry(){document.body.dataset.mode='entry';$('gentry').hidden=false;
 $('ent_start').onsubmit=async ev=>{
  ev.preventDefault();
  const button=$('ent_create'),status=$('ent_status');
  if(button.disabled)return;
  button.disabled=true;status.hidden=false;status.textContent='작업을 만드는 중입니다…';
  try{
   const r=await jpost({action:'create',name:$('ent_name').value});
   if(r.ok){go('target='+encodeURIComponent(r.j.target_id)+'&focus=chat');return}
   status.textContent=r.j.error||'작업을 만들지 못했습니다. 다시 시도해 주세요.';
  }catch(e){status.textContent='서버에 연결할 수 없습니다. 다시 시도해 주세요.'}
  button.disabled=false;button.focus();
 };
 $('ent_beam').onclick=()=>go('example=beam');
 $('ent_file').onchange=async ev=>{const f=ev.target.files[0];if(!f)return;const m=$('ent_cadmsg');m.textContent='읽는 중… ('+f.name+')';
  const buf=new Uint8Array(await f.arrayBuffer());let s='';for(let i=0;i<buf.length;i+=0x8000)s+=String.fromCharCode.apply(null,buf.subarray(i,i+0x8000));
  const r=await jpost({action:'import',filename:f.name,b64:btoa(s)});
  if(r.ok){m.textContent='읽었습니다: 부위 '+r.j.parts.length+'개';go('target='+r.j.target_id)}else{m.textContent='읽지 못했습니다: '+(r.j.error||r.status)}};
 try{const [a,b]=await Promise.all([fetch(api('/api/targets?x=1'+keep())).then(r=>r.json()),fetch(api('/api/sessions')).then(r=>r.json()).catch(()=>({sessions:[]}))]);
  const ul=$('oldlist');ul.innerHTML='';
  for(const t of a.targets||[]){const li=document.createElement('li'),bt=document.createElement('button');bt.type='button';bt.dataset.target=t.target_id;bt.textContent=t.name+' · '+(t.kind==='cad'?'CAD '+t.parts+'부위':'빈 작업')+' · 개정 '+t.revision+' · 계산 '+t.calc;bt.onclick=()=>go('target='+t.target_id);li.appendChild(bt);ul.appendChild(li)}
  for(const s of (b.sessions||[]).slice(0,8)){const li=document.createElement('li'),bt=document.createElement('button');bt.type='button';bt.dataset.session=s.id;bt.textContent='해석 세션 '+(s.title||s.id)+' · '+(s.kind||'')+' · 계산 지원';bt.onclick=()=>go('session='+encodeURIComponent(s.id));li.appendChild(bt);ul.appendChild(li)}
  if(!ul.children.length)ul.innerHTML='<li class="note">저장된 작업이 없습니다. 새 작업이나 CAD 가져오기로 시작하세요.</li>'}catch(e){$('oldlist').innerHTML='<li class="note">목록을 불러오지 못했습니다(서버 연결 확인).</li>'}}
/* ---------- 범용 본문 ---------- */
const W={T:null,sel:null,V:null,mesh:null,seq:0,showSeq:0,fileErr:null,calcMsg:'',show:null,field:null,form:null,arrive:null,saveT:0};
const MAT={steel:'강재',aluminum:'알루미늄',copper:'구리',silicon:'실리콘',unset:'미지정'};
const CMAT={steel:'강재',aluminum:'알루미늄',copper:'구리',custom:'직접 입력(E·ν)'};
const FACES={'edge.x0':'끝면 x0','edge.x1':'끝면 x1','edge.y0':'끝면 y0','edge.y1':'끝면 y1',top:'윗면',bottom:'아랫면'};
/* 이 브라우저에 두는 화면 상태·검토 대화 초안. 로그인 사용자 범위(W.scope)·프로젝트·대상(·검토)이 모두 같을 때만 읽고 쓴다.
   범위를 확인할 수 없으면(로그인 만료·연결 실패) 읽지도 쓰지도 않는다. 사용자 범위가 없던 예전 보관분(cont.gen.view.*, cont.gen.draft.*)은 누구 것인지 알 수 없어 읽지 않고 지우지도 않는다 */
const LSV=1;
function lsKey(kind,rid){return W.scope?'cont.gen.'+kind+'.'+W.scope+'.'+TID+(rid?'.'+rid:''):null}
function lsPut(kind,rid,val){const k=lsKey(kind,rid);if(!k||W.dead)return false;try{if(val==null||val==='')localStorage.removeItem(k);else localStorage.setItem(k,JSON.stringify({v:LSV,scope:W.scope,project:PJ,target:TID,review:rid||null,val}));return true}catch(e){return false}}
function lsGet(kind,rid){const k=lsKey(kind,rid);if(!k)return null;try{const o=JSON.parse(localStorage.getItem(k)||'null');return o&&o.v===LSV&&o.scope===W.scope&&o.project===PJ&&o.target===TID&&(o.review||null)===(rid||null)?o.val:null}catch(e){return null}}
function mapP(p){return[p[0],p[2],-p[1]]}   // CAD(Z 위) → 화면(Y 위), 회전이라 감김은 유지된다
function build(T,asField){const m=new window.PhysMesh();for(const p of T.parts){const a=T.mesh[String(p.id)]||[];for(let i=0;i+8<a.length;i+=9){const P=[mapP([a[i],a[i+1],a[i+2]]),mapP([a[i+3],a[i+4],a[i+5]]),mapP([a[i+6],a[i+7],a[i+8]])];
  const u=window.PhysVec.sub(P[1],P[0]),v=window.PhysVec.sub(P[2],P[0]),n=window.PhysVec.norm(window.PhysVec.cross(u,v));m.tri(P[0],P[1],P[2],n,Number(p.id),asField?0:3,n)}}return m.finish()}
function bboxOf(m){const b=[1e9,1e9,1e9,-1e9,-1e9,-1e9];for(let i=0;i<m.pos.length;i+=3)for(let k=0;k<3;k++){b[k]=Math.min(b[k],m.pos[i+k]);b[3+k]=Math.max(b[3+k],m.pos[i+k])}return b}
const part=id=>W.T.parts.find(p=>String(p.id)===String(id));
const SV=()=>(W.T&&W.T.solver)||{};
const faceOf=id=>(SV().refs||{})[String(id)]||'';
const doneRuns=()=>(W.T.runs||[]).filter(r=>r.state==='done');
const fileBad=r=>!!r&&!!r.file_state&&r.file_state!=='ok'&&r.file_state!=='legacy';
const runById=rid=>doneRuns().find(r=>r.result_id===rid)||null;
function pick(hit){const id=hit&&hit.part>0?hit.part:null;RV.lastHit=id&&hit.p&&hit.p.length>=3?{part:id,cad:[hit.p[0],-hit.p[2],hit.p[1]]}:null;select(id)}
function select(id){W.sel=id==null?null:Number(id);if(W.V){W.V.selPart=W.sel==null?-1:W.sel;W.V.dirty=true}paint();saveView()}
/* 폼 상태: 저장된 조건에서 시작하고, 고치면 서버에 조건만 저장한다(계산은 '계산' 버튼) */
function matKeyOf(c){if(!c)return 'steel';const E=c.material&&c.material.E_MPa,nu=c.material&&c.material.nu,P=W.T.material_props||{};for(const k of Object.keys(P))if(P[k][1]===E&&P[k][2]===nu&&P[k][0]===c.material.name)return k;return 'custom'}
function formOf(c){return c?{mat:matKeyOf(c),E:c.material.E_MPa,nu:c.material.nu,load:c.load_n,face:c.load_face}:{mat:'',E:200000,nu:0.3,load:5000,face:'edge.x1'}}
function initForm(){W.form=formOf(W.T.conditions)}
function formParams(){const f=W.form;const p={material:f.mat==='custom'?'steel':f.mat,load_n:f.load,load_face:f.face};if(f.mat==='custom'){p.E_MPa=f.E;p.nu=f.nu}return p}
function formKey(){const f=W.form,P=W.T.material_props||{};let E,nu,nm;if(f.mat==='custom'){E=Number(f.E);nu=Number(f.nu);nm='사용자 입력'}else if(P[f.mat]){nm=P[f.mat][0];E=P[f.mat][1];nu=P[f.mat][2]}else return '';return[nm,E,nu,Number(f.load),f.face].join('|')}
function runKey(r){const i=r.inputs||{},m=i.material||{};return[m.name,m.E_MPa,m.nu,i.load_n,i.load_face].join('|')}
/* 실행 당시 조건: 실행 기록(run.inputs)에서만 읽는다. 기록에 없는 값은 null이며, 화면은 '확인 불가'로 표시하고 지금 입력 중인 값으로 채우지 않는다 */
const RUN_NA='확인 불가(기록 없음)';
function runCond(r){const i=(r&&r.inputs)||{},m=i.material||{};return{mat:m.name!=null?String(m.name)+(m.E_MPa!=null&&m.nu!=null?' (E '+m.E_MPa+' MPa, ν '+m.nu+')':''):null,load:i.load_n!=null?String(i.load_n)+' N':null,face:i.load_face?(FACES[i.load_face]||String(i.load_face)):null}}
const isCurrent=r=>!!r&&r.fingerprint===W.T.current_fingerprint&&runKey(r)===formKey();
function curRun(){const rs=doneRuns().filter(isCurrent);return rs.length?rs[rs.length-1]:null}
/* 조건 저장은 한 번에 하나씩 순서대로 보낸다(앞선 요청이 끝난 뒤, 그때의 최신 입력으로). 오래된 기본값 요청이 늦게 도착해 나중 입력·계산을 덮는 순서를 막는다 */
/* 자동 저장 실패는 계산 상태와 별도로 유지한다. 계산 성공만으로 앞선 저장 실패 안내를 지우지 않는다. */
function paintCondSave(){const e=$('gcondsaveerror'),m=$('gcondsavetext'),b=$('gcondsaveretry');const reveal=e&&e.hidden&&W.saveErr;if(e)e.hidden=!W.saveErr;if(m)m.textContent=W.saveErr?'앞선 조건 자동 저장에 실패했습니다: '+W.saveErr+' 계산 상태와는 별개입니다.':'';if(b)b.disabled=(W.saveN||0)>0;if(reveal&&rvNarrow())e.scrollIntoView({block:'center'})}
/* 저장 충돌(409): 거절된 요청(mine)·그 요청의 기준 개정(base)·화면에 보여 준 서버 값과 개정(server·rev)을 따로 둔다. 폼(W.form)은 건드리지 않으므로 거절 뒤 새로 고친 값도 남는다.
   충돌이 열려 있는 동안 자동 저장과 계산은 보내지 않는다. '내 값으로 다시 저장'은 보여 준 개정(rev)으로 보내고, 그 사이 또 바뀌었으면 다시 409로 이 안내를 갱신한다(자동 재시도 없음). */
/* 충돌 임시 보관(FB-102): 거절된 값·지금 입력·그때 본 서버 값과 개정을 이 브라우저에 둔다. 새로고침 뒤 복원만 하고 서버에는 쓰지 않는다. 충돌을 닫으면 지운다.
   보관하지 못하면(저장소 차단 등) 안내에 그 사실을 적는다. 다른 브라우저·기기로는 옮겨지지 않는다. */
const CKEY='cont.gen.condconf.'+TID,CVER=1;
/* 사용자 범위(/__scope): 로그인 앞단은 사용자별 불투명 값을, 로그인 없이 직접 띄운 실행은 'local'을 준다. 그 밖(404·로그인 만료·연결 실패)은 null이며 그때는 보관도 복원도 하지 않는다.
   보관분은 형식 버전·사용자 범위·프로젝트·대상이 모두 같을 때만 복원한다. 맞지 않는 보관분은 읽지도 지우지도 않는다(다른 사용자의 것일 수 있다). */
async function condScope(){try{const r=await fetch('/__scope',{cache:'no-store'});if(!r.ok)return null;const j=await r.json();return /^([0-9a-f]{16}|local)$/.test(j.scope||'')?j.scope:null}catch(e){return null}}
/* 열어 둔 화면의 계정과 지금 로그인한 계정이 같은지 확인한다(다른 탭에서 로그아웃·다른 계정 로그인, 로그인 만료, 뒤로 가기로 돌아온 화면).
   다르면 이 화면의 이전 내용을 숨기고 대기 중인 저장을 멈추며 아무것도 보내지 않는다. 연결 실패만으로는 판정하지 않는다. 서버 권한 판정과는 별개의 화면 보호다 */
async function scopeNow(){try{const r=await fetch('/__scope',{cache:'no-store'});if(r.status===401||r.status===403)return{gone:true};if(r.status===404)return{none:true};if(!r.ok)return{unknown:true};const j=await r.json();return /^([0-9a-f]{16}|local)$/.test(j.scope||'')?{scope:j.scope}:{unknown:true}}catch(e){return{unknown:true}}}
const SL={at:0,p:null,t:0};
/* 계정을 확인하지 못한 동안: 화면 내용을 가리고(지우지 않는다) 저장·전송을 멈춘다. 같은 계정으로 확인되면 그대로 이어 간다 */
function holdNote(on){let n=document.getElementById('ghold');const ws=$('gws');if(!on){if(n)n.remove();if(ws)ws.style.visibility='';return}
 if(ws)ws.style.visibility='hidden';if(n)return;n=document.createElement('div');n.id='ghold';n.className='gunsup';n.setAttribute('role','alert');n.style.cssText='margin:24px auto;max-width:560px';
 n.innerHTML='<b>로그인한 계정을 확인하지 못했습니다</b><div class="note">확인될 때까지 이 화면의 내용을 가리고 저장·전송을 멈춥니다. 입력한 내용은 지워지지 않았습니다. 연결이 돌아오면 자동으로 이어집니다.</div><button type="button" id="gholdretry">다시 확인</button>';
 if(ws&&ws.parentNode)ws.parentNode.insertBefore(n,ws);else document.body.appendChild(n);n.querySelector('button').onclick=()=>scopeLive(true)}
function scopeLive(force){if(W.dead)return Promise.resolve(false);if(!W.scope)return Promise.resolve(true);   // W.scope 없음: 계정 범위를 주지 않는 실행(로그인 앞단 없음)
 if(!force&&SL.p&&Date.now()-SL.at<1000)return SL.p;SL.at=Date.now();
 return SL.p=scopeNow().then(s=>{if(W.dead)return false;clearTimeout(SL.t);
  if(s.gone||(s.scope&&s.scope!==W.scope)){holdNote(false);lockOut(s.gone?'expired':'changed');return false}
  if(s.scope||W.scope==='local'){W.hold=false;holdNote(false);return true}   // 같은 계정 확인(또는 로그인 없는 직접 실행): 이어 간다
  W.hold=true;holdNote(true);SL.t=setTimeout(()=>scopeLive(true),3000);return false})}
function lockOut(why){if(W.dead)return;W.dead=why;for(const k in RV.dtimer){clearTimeout(RV.dtimer[k]);delete RV.dtimer[k]}clearTimeout(W.saveT);
 const ws=$('gws');if(ws){ws.hidden=true;ws.dataset.locked=why;for(const e of ws.querySelectorAll('input,textarea,select,button'))e.disabled=true;for(const e of ws.querySelectorAll('textarea,input:not([type=file]):not([type=checkbox]):not([type=radio])'))e.value=''}
 document.documentElement.dataset.contLocked='1';
 let n=document.getElementById('glocked');if(!n){n=document.createElement('div');n.id='glocked';n.className='gunsup';n.setAttribute('role','alert');n.style.cssText='margin:24px auto;max-width:560px';if(ws&&ws.parentNode)ws.parentNode.insertBefore(n,ws);else document.body.appendChild(n)}
 n.innerHTML='<b>'+(why==='expired'?'로그인이 끝났습니다':'로그인한 계정이 바뀌었습니다')+'</b><div class="note">이 화면에 열려 있던 이전 내용은 숨겼고, 여기서는 아무것도 저장하거나 보내지 않습니다. 서버에 저장된 내용은 그대로입니다.</div><a href="'+location.pathname+'">'+(why==='expired'?'다시 로그인':'지금 계정으로 다시 열기')+'</a>'}
function scopeWatch(){if(!W.scope)return;const chk=()=>{if(document.visibilityState!=='hidden')scopeLive(true)};addEventListener('focus',chk);document.addEventListener('visibilitychange',chk);addEventListener('pageshow',ev=>{if(ev.persisted)chk()});
 try{const bc=new BroadcastChannel('cont.gen');bc.onmessage=ev=>{const d=ev.data||{};if(d.wipe&&d.scope===W.scope)lockOut('expired')}}catch(e){}}
function condKeep(){if(!W.conf||W.dead)return;try{if(!W.scope)throw new Error('no scope');localStorage.setItem(CKEY,JSON.stringify({v:CVER,scope:W.scope,project:PJ,target:TID,conf:W.conf,form:W.form}));W.confKept=true}catch(e){W.confKept=false}}
function condDrop(){try{localStorage.removeItem(CKEY)}catch(e){}}
function condResolved(){condDrop();W.matLater=null;if(W.calcMsgConf){W.calcMsg='';W.calcMsgConf=false}}
function condRestore(){let k=null;try{k=JSON.parse(localStorage.getItem(CKEY)||'null')}catch(e){}
 if(!k||k.v!==CVER||!W.scope||k.scope!==W.scope||k.project!==PJ||k.target!==TID||!k.conf||!k.conf.mine||!k.form)return;
 const c=W.conf=Object.assign(k.conf,{restored:true});
 if(c.rev!==W.T.revision){if(c.rev!=null)c.seen={server:c.server,rev:c.rev};c.server=W.T.conditions||null;c.rev=W.T.revision}   // 그 사이 서버가 바뀌었으면 지금 읽은 최신 값을 보여 주고, 전에 본 값은 과거 값으로 따로 둔다(복원은 읽기만 한다)
 W.form=k.form;W.confKept=true;W.confReveal=true;$('gws').dataset.aux='cond'}
function condDesc(f){return (f.mat==='custom'?'직접 입력(E '+f.E+' MPa, ν '+f.nu+')':(CMAT[f.mat]||'재료 미선택'))+' · 하중 '+f.load+' N · '+(FACES[f.face]||f.face)}
function paintCondConf(){const e=$('gcondconflict'),m=$('gcondconftext'),c=W.conf,gc=$('gcalc');condKeep();if(!e)return;e.hidden=!c;
 if(!c){if(m)m.textContent='';if(gc&&gc.dataset.conf){gc.disabled=false;delete gc.dataset.conf}return}
 if(gc){gc.disabled=true;gc.dataset.conf='1'}
 const mine=condDesc(c.mine),now=condDesc(W.form),L=['다른 곳에서 먼저 조건을 바꿔 내 입력을 저장하지 않았습니다. 입력은 지워지지 않았습니다.','저장하지 못한 내 값: '+mine];
 if(now!==mine)L.push('그 뒤 고친 지금 입력: '+now);
 L.push('서버 최신 값(개정 '+c.rev+'): '+(c.server?condDesc(formOf(c.server)):'저장된 조건 없음'));
 if(c.seen)L.push('이전에 본 서버 값(개정 '+c.seen.rev+', 과거 값): '+(c.seen.server?condDesc(formOf(c.seen.server)):'저장된 조건 없음'));
 L.push('‘내 값으로 다시 저장’은 지금 입력을 위 서버 개정 기준으로 보냅니다. 그 사이 또 바뀌면 덮어쓰지 않고 다시 알려 드립니다. 고르기 전에는 계산을 시작하지 않습니다.');
 if(c.restored)L.unshift('새로고침 전에 저장하지 못한 입력을 이 브라우저에서 복원했습니다. 복원하면서 서버에 저장하거나 계산하지 않았습니다.');
 L.push(W.confKept===false?'이 브라우저에 임시 보관하지 못했습니다. 새로고침하거나 창을 닫으면 이 입력은 사라집니다.':'이 입력은 이 브라우저에만 임시 보관됩니다. 다른 기기나 브라우저에서는 보이지 않습니다.');
 m.innerHTML=L.map(esc).join('<br>');const busy=(W.saveN||0)>0||c.rev==null;$('gcondkeepmine').disabled=busy;$('gconduseserver').disabled=busy;if(W.confReveal){W.confReveal=false;e.scrollIntoView({block:'nearest'});e.tabIndex=-1;try{e.focus({preventScroll:true})}catch(x){}}}   // 충돌이 새로 생기거나 갱신되면 안내와 두 버튼을 화면 안으로 옮긴다(FB-103)
async function condUseServer(){const c=W.conf;if(!c)return;await reload();if(W.conf!==c)return;
 if(W.T.revision!==c.rev){W.conf=Object.assign({},c,{server:W.T.conditions||null,rev:W.T.revision});W.confReveal=true;paintCondConf();return}   // 고르는 사이 서버가 또 바뀜: 보지 않은 값을 적용하지 않고 새 값을 먼저 보여 준다
 W.conf=null;W.saveErr='';condResolved();W.form=formOf(c.server);paint()}
function flushSave(base){W.saveN=(W.saveN||0)+1;paintCondSave();W.saveP=(W.saveP||Promise.resolve()).then(async()=>{try{const sentForm=Object.assign({},W.form),b=base!=null?base:W.T.revision;const r=await jpost({action:'conditions',id:W.T.target_id,part_id:W.sel,params:formParams(),base_revision:b});if(r.status===409){W.saveErr='';const cf=W.conf={mine:sentForm,base:b,server:null,rev:null};await reload();cf.server=W.T.conditions||null;cf.rev=W.T.revision;W.confReveal=true;paint();return}if(r.ok){W.saveErr='';const had=W.conf,ml=W.matLater;W.conf=null;W.T=Object.assign(W.T,{conditions:r.j.conditions,current_fingerprint:r.j.current_fingerprint,revision:r.j.revision,materials:r.j.materials});syncCtx();paintResult();if(had){condResolved();/* 충돌 해결: 성공한 저장분의 보관만 정리한다. 미뤄 둔 재료 연결을 보내고, 저장을 기다리는 동안 고친 입력은 평소 자동 저장으로 잇는다 */if(ml){const x=await jpost({action:'material',id:W.T.target_id,part_id:ml.part_id,material:ml.material});if(x.ok){W.T.materials=x.j.materials;W.T.revision=x.j.revision}}if(JSON.stringify(W.form)!==JSON.stringify(sentForm))saveForm()}}else{W.saveErr=(r.j&&r.j.error)||'서버가 저장 요청을 처리하지 못했습니다.'}}catch(e){W.saveErr='서버 연결을 확인하세요. 입력한 내용은 화면에 남아 있습니다.'}finally{W.saveN--;paintCondSave();paintCondConf()}});return W.saveP}
async function saveForm(){if(!SV().supported||!W.form.mat)return;if(W.conf){paintCondConf();return}clearTimeout(W.saveT);W.saveT=setTimeout(()=>{W.saveT=null;flushSave()},350)}
/* 화면 상태 저장·복원(이 브라우저에 저장: 선택 부위·카메라·열린 보조창·선택 상자 위치·보고 있는 결과) */
function saveView(){try{const V=W.V,bx=$('gbox');lsPut('vstate',null,{sel:W.sel,aux:$('gws').dataset.aux,welcome:!!W.welcome,show:W.show,cam:V&&V.cam?{az:V.cam.az,el:V.cam.el,dist:V.cam.dist,t:V.cam.t}:null,box:bx&&bx.style.left?{l:bx.style.left,t:bx.style.top}:null})}catch(e){}}
function loadView(){return lsGet('vstate',null)}
/* 다른 작업 공간(Studio·FAB)으로 가는 메뉴가 같은 대상·결과·개정·입력 지문을 싣도록 문맥을 맞춘다 */
function syncCtx(){try{const T=W.T;let o={};try{o=JSON.parse(sessionStorage.getItem('cont.ctx')||'{}')||{}}catch(e){}
 const r=curRun();o.target=T.target_id;o.trev=String(T.revision);if(r){o.tres=r.result_id;o.tfp=r.fingerprint}else{delete o.tres;delete o.tfp}
 sessionStorage.setItem('cont.ctx',JSON.stringify(o))}catch(e){}}
function paint(){const T=W.T;if(!T)return;const p=W.sel==null?null:part(W.sel),tag=T.target_id+(p?' · 부위 '+p.id:''),fr=p?faceOf(p.id):'';
 document.title='ConT Physics · '+T.name;
 $('gwho').dataset.target=T.target_id;$('gwho').dataset.part=p?p.id:'';
 $('gwho').innerHTML='<b>'+esc(T.name)+'</b> <span class="tag">'+esc(T.kind==='cad'?'CAD':'빈 작업')+'</span> <span class="tag">개정 '+T.revision+'</span><div id="gtarget">장면에서 새로 고른 부위: <b id="gselname">'+(p?esc(p.name):'없음')+'</b> <span class="note">'+(fr?esc(FACES[fr]||fr):'')+'</span> <details class="gid"><summary>식별자</summary><span class="note">'+esc(tag)+'</span></details></div>'+'<div id="gactive" class="note"></div>'+(PJ?'<div><a id="gback" href="/studio?project='+encodeURIComponent(PJ)+'">Studio로 돌아가기</a></div>':'');paintActiveLine();
 let h='<h3 style="margin:0 0 4px;font-size:13px">'+esc(T.name)+'</h3>';
 if(!T.parts.length)h+='<p class="note">부위가 없습니다. 이 작업에는 아직 CAD가 연결되지 않았습니다. 아래 조건 칸에서 CAD를 붙일 수 있고, 메모와 대화는 지금도 쓸 수 있습니다.</p>';
 h+='<ul class="tree" role="tree">'+T.parts.map(q=>'<li role="none"><button type="button" role="treeitem" data-part="'+q.id+'" aria-selected="'+(String(W.sel)===String(q.id))+'">'+esc(q.name)+' <span class="note">'+esc(faceOf(q.id)?(FACES[faceOf(q.id)]||faceOf(q.id)):(q.kind==='body'?'부품':'면'))+'</span></button></li>').join('')+'</ul>';
 $('gtreebody').innerHTML=h;for(const b of $('gtreebody').querySelectorAll('button[data-part]'))b.onclick=()=>select(b.dataset.part);
 paintCond(p);paintChat(p);paintEvid(p);paintRuns();paintResult();paintRev();
 const bx=$('gbox');bx.hidden=!p;if(p){const raw=p.bbox==null,bb=raw?p.raw.bbox:p.bbox;const isFace=(raw?p.raw.volume:p.volume_mm3)==null,ar0=raw?p.raw.area:p.area_mm2;bx.innerHTML='<b>'+esc(p.name)+'</b> '+(isFace?'면적 '+fmt(ar0,1)+(raw?' (단위 확인 전·파일 단위²)':' mm²'):fmt(bb[3]-bb[0],1)+' × '+fmt(bb[4]-bb[1],1)+' × '+fmt(bb[5]-bb[2],1)+(raw?' (단위 확인 전·파일 단위)':' mm'))+'<br><span class="note">제목 표시줄을 끌어 창을 이동합니다.</span>'}
 $('gws').toggleAttribute('data-welcome',Boolean(W.welcome&&T.kind==='blank'));
 const seg=$('gws').dataset.aux;for(const b of $('gseg').querySelectorAll('button'))b.setAttribute('aria-pressed',String(b.dataset.aux===seg));syncCtx()}
function paintCond(p){const T=W.T,sv=SV(),u=T.source&&T.source.unit;let c='';
 if(T.kind==='blank')c+='<div class="gunsup" id="gattachbox" style="border-color:#397F83;background:#f1f8f8"><b>CAD가 아직 없습니다</b> — 이 작업에 CAD를 붙이면 부위를 고르고 계산 범위를 확인할 수 있습니다.<div class="row"><label class="btn" for="gattach">CAD 붙이기 (STEP·STL)</label><input id="gattach" type="file" accept=".step,.stp,.stl" hidden></div><div class="note" id="gattachmsg" role="status"></div></div>';
 if(u&&u.status==='unconfirmed')c+='<div class="gunsup" id="gunitbox" role="alert"><b>길이 단위 확인 필요</b> — '+esc(u.basis)+'. 확인하기 전에는 치수·면적·부피를 실제 값으로 보이지 않고 계산하지 않습니다.<div class="row"><label>파일의 길이 단위 <select id="gunit" aria-label="파일의 길이 단위"><option value="mm">mm</option><option value="cm">cm</option><option value="m">m</option><option value="inch">inch</option></select></label><button type="button" id="gunitok">단위 확인</button></div></div>';
 else if(u)c+='<div class="note" id="gunitnote">길이 단위: <b>'+esc(u.value)+'</b> — '+esc(u.basis)+'</div>';
 if(!p&&T.kind==='cad')c+='<p class="note">3D에서 부위를 클릭하거나 트리에서 고르세요. 선택한 부위의 조건·대화·근거가 여기에 모입니다.</p>';
 if(p){const raw=p.bbox==null,bb=raw?p.raw.bbox:p.bbox,sz=[0,1,2].map(i=>bb[i+3]-bb[i]),ar=raw?p.raw.area:p.area_mm2,vo=raw?p.raw.volume:p.volume_mm3,un=raw?'(파일 단위, mm 아님)':'mm';
  c+='<div class="kv"><div>부위 <b>'+esc(p.name)+'</b>'+(faceOf(p.id)?' <span class="tag">'+esc(FACES[faceOf(p.id)]||faceOf(p.id))+'</span>':'')+'</div>'+(vo==null?'<div>선택한 면의 면적 <b>'+fmt(ar,1)+' '+(raw?'(파일 단위²)':'mm²')+'</b></div></div><details class="grdet"><summary>상세 정보</summary><div class="note">면의 좌표 범위 '+sz.map(v=>fmt(v,2)).join(' × ')+' '+un+' (0인 방향은 면의 평평한 방향이며 부품 두께가 아닙니다)</div></details>':'<div>전체 크기 <b>'+sz.map(v=>fmt(v,2)).join(' × ')+' '+un+'</b></div><div>전체 표면적 <b>'+fmt(ar,1)+' '+(raw?'(파일 단위²)':'mm²')+'</b></div><div>부피 <b>'+fmt(vo,1)+' '+(raw?'(파일 단위³)':'mm³')+'</b></div></div>')}
 if(sv.supported&&!(u&&u.status==='unconfirmed'))c+=calcForm(p);
 else{if(p){const mt=(T.materials||{})[String(p.id)];c+='<label>재료 연결 <select id="gmat" aria-label="이 부위의 재료"><option value="">선택</option>'+Object.keys(MAT).map(k=>'<option value="'+k+'"'+(mt&&mt.material===k?' selected':'')+'>'+MAT[k]+'</option>').join('')+'</select></label>'+(mt?'<div class="note">연결됨: '+esc(MAT[mt.material]||mt.material)+' — 기록만 합니다(계산에 쓰이지 않음)</div>':'')}
  c+='<div class="gunsup" id="gunsup" role="status"><b>계산 미지원</b> — '+esc(sv.detail||(sv.supported?'길이 단위가 확정되지 않았습니다':''))+'</div><div class="row"><button type="button" id="gcalc">이 부위 계산 요청</button></div><div id="gcalcmsg" class="note" role="status">'+esc(W.calcMsg||'')+'</div>'}
 $('gcondbody').innerHTML=c;
 const at=$('gattach');if(at)at.onchange=async ev=>{const f=ev.target.files[0];if(!f)return;const m=$('gattachmsg');m.textContent='읽는 중… ('+f.name+')';const b64=await fileB64(f);const r=await jpost({action:'attach',id:T.target_id,filename:f.name,b64});if(r.ok){m.textContent='붙였습니다';go('target='+T.target_id)}else m.textContent='붙이지 못했습니다: '+(r.j.error||r.status)};
 const uo=$('gunitok');if(uo)uo.onclick=async()=>{const r=await jpost({action:'unit',id:T.target_id,unit:$('gunit').value,base_revision:T.revision});await after(r)};
 const sm=$('gmat');if(sm&&!sv.supported)sm.onchange=async()=>{if(!sm.value)return;const r=await jpost({action:'material',id:T.target_id,part_id:p.id,material:sm.value,base_revision:T.revision});await after(r)};
 const gc=$('gcalc');if(gc&&!sv.supported)gc.onclick=async()=>{const r=await jpost({action:'calc',id:T.target_id,part_id:p?p.id:null});W.calcMsg=(r.j.reason||'계산 미지원')+' — 이력에 남겼습니다. 보 모델로 바꿔 계산하지 않습니다.';await reload()};
 if(sv.supported&&$('gform2'))bindForm(p)}
function calcForm(p){const f=W.form,sv=SV(),P=W.T.material_props||{},isEnd=p&&/^edge\./.test(faceOf(p.id));
 return '<form id="gform2" class="kv" autocomplete="off" onsubmit="return false"><div class="note" id="grange">'+esc(sv.range||'')+'</div>'
 +'<label>재료 <select id="gmat" aria-label="계산에 쓸 재료"><option value="">선택</option>'+Object.keys(CMAT).map(k=>'<option value="'+k+'"'+(f.mat===k?' selected':'')+'>'+CMAT[k]+(P[k]?' (E '+P[k][1]+' MPa, ν '+P[k][2]+')':'')+'</option>').join('')+'</select></label>'
 +(f.mat==='custom'?'<label>탄성계수 E (MPa) <input id="gE" type="number" step="any" value="'+esc(f.E)+'" aria-label="탄성계수 MPa"></label><label>푸아송비 ν <input id="gnu" type="number" step="any" value="'+esc(f.nu)+'" aria-label="푸아송비"></label>':'')
 +'<label>하중 (N, 하중 면에 고르게 당김) <input id="gload" type="number" min="1" step="any" value="'+esc(f.load)+'" aria-label="하중 N"></label>'
 +'<label>하중 면 <select id="gface" aria-label="하중을 거는 끝면">'+['edge.x0','edge.x1','edge.y0','edge.y1'].map(k=>'<option value="'+k+'"'+(f.face===k?' selected':'')+'>'+FACES[k]+'</option>').join('')+'</select></label>'
 +'<div class="note" id="gfixed">반대쪽 끝면: 길이 방향 고정(나머지 방향은 자유, 강체 이동만 점으로 막음)</div>'
 +'<div class="row"><button type="button" id="gsetface"'+(isEnd?'':' disabled')+'>선택한 면을 하중 면으로</button><button type="button" id="gcalc">계산</button></div>'
 +'<div id="gcalcmsg" class="note" role="status">'+esc(W.calcMsg||'')+'</div>'
 +'<div id="gcondsaveerror" class="gunsup" role="alert"'+(W.saveErr?'':' hidden')+'><span id="gcondsavetext"></span><button type="button" id="gcondsaveretry">조건 저장 다시 시도</button></div>'
 +'<div id="gcondconflict" class="gunsup" role="alert"'+(W.conf?'':' hidden')+'><div id="gcondconftext"></div><div class="row"><button type="button" id="gcondkeepmine">내 값으로 다시 저장</button><button type="button" id="gconduseserver">서버 값 사용</button></div></div></form>'}
function bindForm(p){const f=W.form,T=W.T;
 paintCondSave();paintCondConf();$('gcondkeepmine').onclick=()=>{if(!W.conf||W.conf.rev==null)return;clearTimeout(W.saveT);W.saveT=null;return flushSave(W.conf.rev)};$('gconduseserver').onclick=condUseServer;$('gcondsaveretry').onclick=()=>{clearTimeout(W.saveT);W.saveT=null;return flushSave()};
 $('gmat').onchange=async()=>{const mat=$('gmat').value;f.mat=mat;const preset=mat==='steel'||mat==='aluminum'||mat==='copper';if(preset){const P=T.material_props[mat];f.E=P[1];f.nu=P[2]}
  /* 재료 선택으로 필요한 필드 변경은 응답을 기다리기 전에 끝낸다. 늦은 응답이 입력 중인 하중 DOM과 포커스를 없애지 않는다. */
  paintCond(p);
  if(preset&&p){if(W.conf)W.matLater={part_id:p.id,material:mat};   // 충돌 중에는 재료 연결 요청도 보내지 않고 해결 뒤로 미룬다
   else{const r=await jpost({action:'material',id:T.target_id,part_id:p.id,material:mat});if(r.ok){T.materials=r.j.materials;T.revision=r.j.revision}}}
  saveForm()};
 if($('gE'))$('gE').onchange=()=>{f.E=Number($('gE').value);saveForm();paintResult()};if($('gnu'))$('gnu').onchange=()=>{f.nu=Number($('gnu').value);saveForm();paintResult()};
 $('gload').oninput=()=>{f.load=Number($('gload').value);if(W.conf)condKeep();paintResult()};$('gload').onchange=()=>{f.load=Number($('gload').value);saveForm();paintResult()};
 $('gface').onchange=()=>{f.face=$('gface').value;saveForm();paintResult()};
 $('gsetface').onclick=()=>{if(p&&/^edge\./.test(faceOf(p.id))){f.face=faceOf(p.id);$('gface').value=f.face;saveForm();paintResult()}};
 $('gcalc').onclick=async()=>{const m=$('gcalcmsg');if(!f.mat){m.textContent='재료를 먼저 고르세요. 재료 없이 계산하지 않습니다.';return}if(W.conf){m.textContent='조건 저장 충돌을 먼저 정리해 주세요. 아래에서 내 값과 서버 값 중 하나를 고르면 계산할 수 있습니다.';return}const snapP=formParams(),snapSel=W.sel,snapTid=T.target_id;/* 클릭 시점의 입력·부위를 고정한다. 저장을 기다리는 동안 바꾼 입력은 계산에 섞지 않고 별도 입력으로 남는다 */ m.textContent='계산 중… (몇 초 걸립니다)';$('gcalc').disabled=true;
  if(W.saveT!=null||(W.saveN||0)>0){m.textContent='입력한 조건 저장을 마치는 중…';if(W.saveT!=null){clearTimeout(W.saveT);W.saveT=null;flushSave()}await W.saveP;if(W.conf){W.calcMsg='조건 저장이 충돌로 끝나 계산을 시작하지 않았습니다. 아래에서 내 값과 서버 값 중 하나를 고르면 계산할 수 있습니다.';W.calcMsgConf=true;const m2=$('gcalcmsg');if(m2)m2.textContent=W.calcMsg;return}m.textContent='계산 중… (몇 초 걸립니다)'}   // 계산 요청이 아직 나가지 않은 저장 요청을 앞지르지 않는다
  const r=await jpost({action:'calc',id:snapTid,part_id:snapSel,params:snapP,base_revision:T.revision});$('gcalc').disabled=false;
  if(r.ok&&r.j.supported){W.calcMsg=(r.j.reused?'같은 입력의 결과가 이미 있어 그 결과를 보여 줍니다: ':'계산했습니다: ')+r.j.result_id;W.show=r.j.result_id;await reload();showResult(r.j.result_id)}
  else{W.calcMsg=(r.j.error||r.j.reason||'계산하지 못했습니다');if(r.status===409&&r.j.conflict)W.calcMsg='다른 곳에서 먼저 바뀌었습니다. 최신 내용을 불러왔습니다.';await reload()}}}
async function fileB64(f){const buf=new Uint8Array(await f.arrayBuffer());let s='';for(let i=0;i<buf.length;i+=0x8000)s+=String.fromCharCode.apply(null,buf.subarray(i,i+0x8000));return btoa(s)}
function paintChat(p){const T=W.T;
 $('gchatfor').textContent=p?'· '+p.name+' ('+T.target_id+')':'· 대상 전체';
 $('gmsgs').innerHTML=(T.chat||[]).map(m=>'<div class="'+(m.role==='user'?'u':'a')+'" data-part="'+esc(m.part_id==null?'':m.part_id)+'">'+(m.part_id!=null&&m.part_id!==''?'<span class="note">['+esc((part(m.part_id)||{}).name||m.part_id)+'] </span>':'')+esc(m.text)+'</div>').join('')||'<div class="note">아직 대화가 없습니다.</div>';
 $('gin').placeholder=W.welcome&&T.kind==='blank'?'예: 선반 가운데에 10 kg을 올리면 얼마나 휠까요?':p?'예: 이 부위의 크기를 알려줘':'부위를 고르면 그 부위에 대해 말할 수 있습니다';}
function paintEvid(p){const T=W.T,s=T.source,o=s&&s.original,u=s&&s.unit;
 $('gevidbody').innerHTML='<div class="kv"><div>대상 <b>'+esc(T.target_id)+'</b></div><div>선택 부위 <b>'+(p?esc(p.id+' · '+p.name+(p.key?' · 식별 '+p.key:'')):'없음')+'</b></div><div>저장 개정 <b>'+T.revision+'</b></div>'
  +(s?'<div>원본 파일 <b>'+esc(s.filename)+'</b> ('+esc(s.format)+')</div><div>단위 <b>'+esc(u?(u.status==='unconfirmed'?'미확정':u.value+' ('+(u.status==='declared'?'파일에 선언됨':'사용자 확인')+')'):'')+'</b></div>'
   +'<details class="gdetail" id="gsrcdetail"><summary>원본 파일 상세 정보</summary><div class="note">크기 '+s.bytes+' B</div><div>파일 지문 sha256 <b style="word-break:break-all">'+esc(s.sha256)+'</b></div>'+(o?'<div>보관된 원본 <b>'+esc(o.artifact_id)+'</b> · 가져온 개정 '+o.linked.revision_at_import+'</div>':'')+'<div>읽은 방식 <b>'+esc(s.reader||'')+'</b></div></details>'+(o?'<div><a id="goriglink" href="'+api('/api/target/original?id='+encodeURIComponent(T.target_id))+'" download>원본 내려받기</a></div>':''):'<div>원본 파일 <b>없음</b></div>')
  +'<div>수치의 출처 <b>형상에서 잰 값</b>(크기·면적·부피)'+(doneRuns().length?'과 <b>계산기 출력</b>(아래 결과). 계산 기반 값이며 실측으로 검증된 값이 아닙니다.':'. 응력·온도·변위 등 물리 해석 값은 이 대상에 아직 없습니다.')+'</div></div>'
  +((T.notes||[]).filter(n=>p&&String(n.part_id)===String(p.id)).map(n=>'<div class="note">메모 '+esc(n.at)+' · '+esc(n.text)+'</div>').join(''))
  +'<div id="gresultbox"></div><div id="gcompare"></div>'}
function paintRuns(){const R=W.T.runs||[];$('gruns').innerHTML=R.map(r=>{const d=r.state==='done';return '<li data-run="'+esc(r.run_id||'')+'">'+esc((r.at||'').slice(11))+' · '+(r.part_id!=null?'부위 '+esc(r.part_id):'대상')+' · <b>'+esc(d?'계산 완료':(r.reason||r.state))+'</b>'+(d?' · '+(()=>{const i=r.inputs||{},m=i.material||{};return esc(m.name!=null?m.name:'재료 '+RUN_NA)+' '+(i.load_n!=null?fmt(i.load_n,0)+' N':'하중 '+RUN_NA)+' '+esc(FACES[i.load_face]||'')})()+(fileBad(r)?' · <span class="gfilebad" data-filestate="'+esc(r.file_state)+'">결과 파일을 확인할 수 없습니다 · 수치는 표시하지 않습니다</span>':' · 최대 '+fmt(r.summary.vm_max_MPa,1)+' MPa')+' <button type="button" class="grunshow" data-res="'+esc(r.result_id)+'">보기</button>':'')+'</li>'}).join('')||'<li class="note" style="list-style:none;margin-left:-18px">계산 이력 없음</li>';
 for(const b of $('gruns').querySelectorAll('.grunshow'))b.onclick=()=>showResult(b.dataset.res);
 $('grunsnote').textContent='대화 '+((W.T.chat||[]).length)+'건 · 메모 '+((W.T.notes||[]).length)+'건 저장됨'}
/* 결과: 같은 중앙 장면에 색으로 입히고, 요약·조건·비교는 근거 칸에 둔다 */
async function showResult(rid){const run=runById(rid);if(!run)return;W.show=rid;const tk=++W.showSeq;
 const j=await fetch(api('/api/target/result?id='+encodeURIComponent(W.T.target_id)+'&result='+encodeURIComponent(rid)+keep())).then(r=>r.json()).catch(()=>null);
 if(tk!==W.showSeq)return;                                  // 그 사이 다른 결과를 골랐다: 늦게 도착한 이전 응답은 화면을 바꾸지 않는다
 if(!j||!j.field){W.field=null;W.fileErr={rid,code:j&&j.code?j.code:(j?'other':'net')};applyField();paintResult();return}   // 열 수 없는 결과: 이전 결과의 색을 남기지 않는다
 W.fileErr=null;W.field={rid,f:j.field,integrity:j.integrity||''};applyField();paintResult();saveView()}
function applyField(){const V=W.V,T=W.T;if(!V||!V.ok||!T.parts.length)return;
 const fl=W.field&&W.field.f,run=W.show&&runById(W.show);
 if(!fl||!run){if(W.fieldOn){const m=build(T,false);W.mesh=m;V.setMeshes([m]);V.setField(new Uint8Array([0]),1,1,false);W.fieldOn=false;V.selPart=W.sel==null?-1:W.sel;V.dirty=true}return}
 const hi=W.cmpHi||fl.hi,nx=fl.nx,ny=fl.ny,u8=new Uint8Array(nx*ny);for(let j=0;j<ny;j++)for(let i=0;i<nx;i++){const v=fl.values[j][i];u8[j*nx+i]=v==null?0:Math.max(0,Math.min(255,Math.round(255*v/hi)))}
 if(!W.fieldOn||W.fieldMesh!==1){const m=build(T,true);W.mesh=m;V.setMeshes([m]);W.fieldMesh=1}
 V.setField(u8,nx,ny,true);const b=T.bbox_raw,sx=(nx-1)/nx/(b[3]-b[0]),sy=(ny-1)/ny/(b[4]-b[1]);
 V.fdom=[0.5/nx-b[0]*sx,0.5/ny+b[4]*sy,sx,sy];W.fieldOn=true;V.selPart=W.sel==null?-1:W.sel;V.dirty=true}
function paintResult(){const T=W.T;if(!T)return;const box=$('gresultbox'),lg=$('glegend'),run=W.show&&runById(W.show),cur=curRun();
 const bn=$('gstale');
 const stale=!!run&&!isCurrent(run);
 if(bn){bn.hidden=!run||!stale;bn.textContent=run&&stale?'지금 입력한 조건과 다른 이전 조건의 결과입니다. 이 결과를 새 조건에 적용하지 않습니다. 새 조건은 [계산]으로 다시 풉니다.':''}
 if(lg){lg.hidden=!(run&&W.field);if(run&&W.field){const hi=W.cmpHi||W.field.f.hi;lg.innerHTML='<b>상당(von Mises) 응력</b> '+(stale?'<span class="gstalechip">이전 조건</span>':'')+'<div class="gbar"></div><div class="gbarl"><span>0</span><span>'+fmt(hi,1)+' MPa</span></div><div class="note" title="위에서 본 판 표면의 계산 기반 복원 응력">계산 기반 복원 응력(위에서 본 면)</div>'}}
 if(!box)return;
 if(!run){box.innerHTML=doneRuns().length?'<div class="note">이력의 [보기]로 결과를 장면에 색으로 봅니다.</div>':'';paintCompare();return}
 if(W.fileErr&&W.fileErr.rid===run.result_id){if(lg)lg.hidden=true;const why={missing:'저장된 결과 파일이 없습니다.',changed:'저장된 결과 파일이 저장 당시와 다릅니다.',unreadable:'저장된 결과 파일을 읽을 수 없습니다.',ledger:'결과 파일이 실행 기록과 맞지 않습니다.',net:'서버에서 결과를 가져오지 못했습니다. 연결을 확인하세요.',other:'결과를 열지 못했습니다.'}[W.fileErr.code]||'결과를 열지 못했습니다.';
  box.innerHTML='<div class="gfilestate" id="gresult" role="alert" data-state="unavailable" data-result="'+esc(run.result_id)+'" data-code="'+esc(W.fileErr.code)+'"><b>결과 파일을 확인할 수 없습니다</b><div>'+why+' 이 결과의 숫자와 색은 표시하지 않습니다. 원본 파일은 지우거나 바꾸지 않았습니다. 다른 결과를 고르거나 [계산]으로 새로 계산하세요. 자동으로 다시 계산하지 않습니다.</div><details><summary>상세 정보</summary><div class="note">결과 '+esc(run.result_id)+' · 실행 '+esc(run.run_id||'')+' · 분류 '+esc(W.fileErr.code)+'</div></details></div>';paintCompare();return}
 const fi=W.field&&W.field.rid===run.result_id?W.field.integrity:'';
 const fchip=fi==='verified'?'<span class="gfilechip" data-integrity="verified" title="저장된 파일이 기록과 같다는 뜻입니다. 계산 모델의 타당성이나 실측 검증을 뜻하지 않습니다">파일 확인됨</span>':fi==='unverified_legacy'?'<span class="gfilechip gfilechipold" data-integrity="unverified_legacy" title="파일 확인 정보가 생기기 전에 저장된 결과입니다. 원본은 바꾸지 않고 참고용으로 엽니다">예전 결과 · 파일 확인 정보 없음</span>':'';
 const rchip=run.recovered?' <span class="gfilechip" data-recovered="1" title="서버가 다시 시작되기 전에 저장된 결과를 연결했습니다. 다시 계산하지 않았습니다">저장된 결과를 복구했습니다 · 추가 계산 없음</span>':'';
 const s=run.summary,i=run.inputs,rf=run.reference||{};
 box.innerHTML='<div class="kv" id="gresult" data-result="'+esc(run.result_id)+'" data-fp="'+esc(run.fingerprint)+'" data-state="'+(stale?'stale':'current')+'"><h4 style="margin:6px 0 0;font-size:13px">결과 '+esc(run.result_id)+(stale?' <span class="tag" style="background:#fdeceb;color:#b3261e">이전 조건</span>':' <span class="tag">현재 조건</span>')+'</h4><div class="gfilerow">'+fchip+rchip+'</div>'
  +'<div>조건 <b>'+esc(i.material.name)+' (E '+fmt(i.material.E_MPa,0)+' MPa, ν '+i.material.nu+') · '+fmt(i.load_n,0)+' N · '+esc(FACES[i.load_face])+' 당김 / '+esc(FACES[i.fixed_face])+' 고정</b></div>'
  +'<div>최대 상당 응력 <b id="gvm">'+fmt(s.vm_max_MPa,2)+' MPa</b> <span class="note">(계산 영역 전체의 최대값이며 선택한 지점의 값이 아닙니다)</span></div>'
  +'<div class="note">'+(stale?'지금 입력한 조건과 다른 이전 조건의 결과입니다. 새 조건은 [계산]으로 다시 풉니다.':'조건을 바꾸면 [계산]으로 다시 풉니다. 이전 결과는 그대로 남아 비교할 수 있습니다.')+'</div>'
  +'<details class="gdetail" id="gdetail"><summary>계산 조건과 상세 정보</summary>'
  +'<div>판 공칭 응력 '+fmt(s.nominal_gross_stress_MPa,2)+' MPa · 응력 집중 비 <b>'+fmt(s.vm_max_over_nominal,2)+'</b></div>'
  +'<div>하중 끝면 평균 변위 <b>'+fmt(s.end_face_mean_ux_mm,5)+' mm</b> · 평형 잔차 '+(run.equilibrium.residual_rel).toExponential(1)+'</div>'
  +(rf.applicable?'<div>참고식(Kt 순단면) 최대 응력 '+fmt(rf.sigma_max_ref_MPa,2)+' MPa — 2차 자료 인용, 원문 대조 미수행</div>':'<div class="note">참고식 비교 불가: '+esc((rf.reasons||[]).join(', '))+'</div>')
  +'<div class="note">격자 절점 '+run.mesh.nodes+' · 요소 '+run.mesh.tets+' · 입력 지문 '+esc(run.fingerprint.slice(0,12))+' · 저장 개정 '+run.saved_at_revision+'</div><div class="note">'+esc(run.scope_note)+'</div></details></div>';
 paintCompare()}
function paintCompare(){const el=$('gcompare');if(!el)return;const R=doneRuns().filter(r=>!fileBad(r)),nbad=doneRuns().length-R.length,badnote=nbad?'<div class="note gcmpbad" data-bad="'+nbad+'">결과 파일을 확인할 수 없는 결과 '+nbad+'건은 비교에서 뺐습니다(수치를 쓰지 않습니다).</div>':'';if(R.length<2){el.innerHTML=badnote+(R.length?'<div class="note">조건을 바꿔 다시 계산하면 이전 결과와 나란히 비교할 수 있습니다.</div>':'');return}
 const okById=rid=>R.find(r=>r.result_id===rid)||null;const A=W.cmpA&&okById(W.cmpA)?W.cmpA:R[R.length-2].result_id,B=W.cmpB&&okById(W.cmpB)?W.cmpB:R[R.length-1].result_id,ra=okById(A),rb=okById(B);
 const sa=ra.summary,sb=rb.summary,ia=ra.inputs,ib=rb.inputs,t=v=>String(v),n1=v=>fmt(v,2),same=A===B;
 const rvn=r=>{const v=(W.T.reviews||[]).find(x=>x.review_id===r.review_id);return v?v.name+' · ':''};
 const opt=v=>R.map(r=>'<option value="'+esc(r.result_id)+'"'+(r.result_id===v?' selected':'')+'>'+esc(rvn(r)+r.run_id+' · '+r.inputs.material.name+' · '+fmt(r.inputs.load_n,0)+' N · '+(FACES[r.inputs.load_face]||''))+'</option>').join('');
 const row=(l,a,b,f,u)=>{const d=(typeof a==='number'&&typeof b==='number'&&a!==0)?((b-a)/Math.abs(a)*100):null;return '<tr><th scope="row">'+l+'</th><td>'+f(a)+u+'</td><td>'+f(b)+u+'</td><td>'+(d==null?'—':(d>0?'+':'')+fmt(d,1)+' %')+'</td></tr>'};
 const table='<table id="gcmptable" class="gcmp"><thead><tr><th></th><th>기준</th><th>비교</th><th>비교−기준</th></tr></thead><tbody>'
  +row('재료',ia.material.name,ib.material.name,t,'')+row('하중',ia.load_n,ib.load_n,v=>fmt(v,0),' N')+row('하중 면',FACES[ia.load_face],FACES[ib.load_face],t,'')
  +row('최대 상당 응력',sa.vm_max_MPa,sb.vm_max_MPa,n1,' MPa')+row('공칭 응력',sa.nominal_gross_stress_MPa,sb.nominal_gross_stress_MPa,n1,' MPa')+row('응력 집중 비',sa.vm_max_over_nominal,sb.vm_max_over_nominal,n1,'')+row('끝면 평균 변위',sa.end_face_mean_ux_mm,sb.end_face_mean_ux_mm,v=>fmt(v,5),' mm')
  +'</tbody></table><div class="note">비교는 같은 단위·같은 물리량의 값을 나란히 놓은 것입니다. 차이 0은 두 계산의 값이 같다는 뜻이며 개선·악화를 뜻하지 않습니다.</div><div class="row"><button type="button" id="gshowa">기준을 색으로</button><button type="button" id="gshowb">비교를 색으로</button><button type="button" id="gshowab">같은 색 눈금(번갈아)</button></div>';
 el.innerHTML=badnote+'<h4 style="margin:8px 0 0;font-size:13px">결과 비교</h4><div class="row"><label>기준 결과 <select id="gcmpa">'+opt(A)+'</select></label><label>비교 결과 <select id="gcmpb">'+opt(B)+'</select></label></div>'
  +(same?'<div class="note gcmpsame" id="gcmpsame" role="alert" data-state="same">같은 결과를 선택했습니다. 다른 결과를 골라 주세요.</div>':table);
 $('gcmpa').onchange=()=>{W.cmpA=$('gcmpa').value;paintCompare()};$('gcmpb').onchange=()=>{W.cmpB=$('gcmpb').value;paintCompare()};
 if(same)return;
 $('gshowa').onclick=()=>{W.cmpHi=0;showResult(A)};$('gshowb').onclick=()=>{W.cmpHi=0;showResult(B)};
 $('gshowab').onclick=()=>{W.cmpHi=Math.max(sa.vm_max_MPa,sb.vm_max_MPa);showResult(W.show===A?B:A)}}
/* Studio·FAB에서 돌아왔을 때: 넘겨 받은 ID로 같은 결과인지 확인한다 */
async function arrival(){const tres=Q.get('tres'),tfp=Q.get('tfp'),trev=Q.get('trev');if(!tres&&!tfp)return;
 const v=await fetch(api('/api/target/verify?id='+encodeURIComponent(TID)+'&result='+encodeURIComponent(tres||'')+'&fp='+encodeURIComponent(tfp||'')+'&rev='+encodeURIComponent(trev||'')+keep())).then(r=>r.json()).catch(()=>null);
 const b=$('garrive');b.hidden=false;
 if(!v||!v.found){b.dataset.state='missing';b.innerHTML='<b>돌아왔지만 결과를 찾지 못했습니다</b> — 넘겨 받은 결과 '+esc(tres||'(없음)')+'이(가) 이 대상에 없습니다. 아무 결과도 적용하지 않았습니다.'}
 else if(v.same&&v.current){b.dataset.state='same';b.innerHTML='<b>같은 결과입니다</b> — 결과 '+esc(v.result_id)+' · 입력 지문 '+esc((v.fingerprint||'').slice(0,12))+' · 넘길 때 개정 '+esc(trev||'?')+' → 지금 개정 '+v.revision_now;W.show=v.result_id;W.arrived=v.result_id}
 else{b.dataset.state='stale';b.innerHTML='<b>이전 조건의 결과입니다</b> — '+esc((v.reasons||[]).join(' / '))+' 이 결과를 현재 조건에 적용하지 않고 \'이전 조건\'으로만 보여 줍니다.';W.show=v.found&&v.same?v.result_id:null;W.arrived=v.result_id}
 try{const u=new URL(location.href);['tres','tfp','trev'].forEach(k=>u.searchParams.delete(k));history.replaceState(null,'',u.pathname+u.search)}catch(e){}
 try{let o=JSON.parse(sessionStorage.getItem('cont.ctx')||'{}')||{};delete o.tres;delete o.tfp;delete o.trev;sessionStorage.setItem('cont.ctx',JSON.stringify(o))}catch(e){}
 return v}
async function after(r){if(r.status===409&&r.j.current_revision!=null){const m=$('gcalcmsg');if(m)m.textContent='다른 곳에서 먼저 바꿨습니다. 최신 내용을 불러왔습니다.';W.calcMsg='다른 곳에서 먼저 바꿨습니다. 최신 내용을 불러왔습니다.'}await reload()}
/* 창 배치는 더 새 것을 지킨다: 내가 검토를 고른 뒤에, 그보다 먼저 보낸 조회가 늦게 도착하면 옛 배치가 들어 있다(고른 창이 다시 접혔다). 저장 중이거나 화면의 배치 개정이 더 높으면 화면 것을 둔다 */
function adopt(j){const L0=W.T&&W.T.layout;if(L0&&j&&j.target_id===W.T.target_id&&((RV.lpend||0)>0||((j.layout||{}).rev||0)<(L0.rev||0)))j.layout=L0;W.T=j;if(!W.form||(!document.getElementById('gform2')&&!W.conf))initForm();paint();if(W.show&&W.field&&W.field.rid!==W.show)W.field=null;applyField()}
async function reload(){if(W.dead)return;const seq=++W.seq;const j=await fetch(api('/api/target?id='+encodeURIComponent(TID)+keep())).then(r=>r.json());if(seq!==W.seq)return;adopt(j)}
/* 충돌 처리용 조회: 서버의 최신 대상을 실제로 받아 화면에 반영했을 때만 true. 조회 실패·이상 응답은 false(아무것도 바꾸지 않는다). 다른 조회와 겹치면 다시 받는다 */
async function reloadSure(){for(let i=0;i<3;i++){if(W.dead)return false;const seq=++W.seq;let j=null;try{const r=await fetch(api('/api/target?id='+encodeURIComponent(TID)+keep()),{cache:'no-store'});if(r.ok)j=await r.json()}catch(e){}
  if(W.dead||!j||!Array.isArray(j.reviews))return false;if(seq!==W.seq)continue;adopt(j);return true}return false}
/* ---------- 독립 검토 창: 같은 CAD의 위치마다 대화·조건·가설·근거·실행을 따로 가진다(창 배치는 데이터와 별개) ---------- */
const RV={cconf:{},csave:{},busy:{},cmsg:{},copen:{},cshown:{},drev:{},dstate:{},dconf:{},dtimer:{},dq:{},dpend:{},dseen:{},tab:{},note:{},hold:{},cdraft:{},odraft:{},oview:{},omsg:{},cbase:{},sig:{},lastHit:null,seq:0,timer:0,err:{},lines:''};
const RVCOL=['#397F83','#c46a00','#6a4fb3','#a33a5b','#2f6fb0','#5b7f2a'];
const HYPL={unverified:'미검증',reviewing:'검토 중',supported:'지지',rejected:'기각',held:'판단 보류'};
const ROLEL={support:'지지',oppose:'반대',insufficient:'부족',reference:'참고'};
const KINDL={observation:'관찰',measurement:'측정(사용자 제공)',ai:'AI',calc:'계산 결과',synthetic:'시험용 합성(실제 관측 아님)'};
const RUNL={running:'계산 중…',cancel_requested:'취소 요청 중(엔진 중단 확인 중)',cancelled:'취소됨',failed:'계산을 완료하지 못했습니다.',interrupted:'서버 재시작으로 중단됨(자동으로 다시 계산하지 않았습니다)',done:'계산 완료',unsupported:'이 형상은 현재 계산을 지원하지 않습니다.'};
const rvList=()=>(W.T&&W.T.reviews)||[];
const rvOpenN=()=>{const lay=rvLay();return rvList().filter(r=>(lay.panels[r.review_id]||{open:true}).open!==false).length};
/* 기본 배치: 사용자가 접거나 펴 둔 창은 그대로, 정하지 않은 창은 활성 검토만 펼치고 나머지는 요약 줄로 둔다(큰 장면을 가리지 않게) */
const rvCollapsed=rid=>{const lay=rvLay(),p=lay.panels[rid]||{};if(p.collapsed!==undefined&&p.collapsed!==null)return!!p.collapsed;return rvOpenN()>1&&lay.active!==rid};
const rvLay=()=>(W.T&&W.T.layout)||{panels:{},active:null,rev:0};
const rvById=id=>rvList().find(r=>r.review_id===id)||null;
const rvNarrow=()=>matchMedia('(max-width:1000px)').matches;
/* 표시 방식: 기본은 오른쪽 고정(활성 검토 하나). 사용자가 '창으로 펼치기'를 눌러 floating=true가 된 검토만 장면 위에 창으로 뜬다. 옛 자료의 docked=false(이전 기본값)는 창 선택으로 읽지 않는다. */
const rvFloat=rid=>!rvNarrow()&&!!((rvLay().panels[rid]||{}).floating);
const rvCol=r=>RVCOL[(String(r.badge||'A').charCodeAt(0)-65+RVCOL.length*4)%RVCOL.length];
const rvRuns=r=>(W.T.runs||[]).filter(x=>x.review_id===r.review_id);
/* 검토 대화 초안: 이 화면에서 입력한 값은 메모리에 두고, 브라우저 보관은 사용자 범위가 확인될 때만 한다(위 lsPut·lsGet) */
const LDRAFT={};
function getDraft(id){if(id in LDRAFT)return LDRAFT[id];const v=lsGet('rdraft',id);return typeof v==='string'?v:''}
function setDraft(id,v){LDRAFT[id]=v||'';lsPut('rdraft',id,v||'')}
async function rpost(b){return jpost(Object.assign({id:TID},b))}
const dk=(rid,k)=>rid+':'+k;
async function rvDraftPush(rid,kind,value,force){const key=dk(rid,kind);const g0=(RV.cgen||{})[rid]||0;   /* 이 초안이 만들어진 뒤 조건 저장을 눌렀는지 가린다 */clearTimeout(RV.dtimer[key]);RV.dstate[key]='saving';RV.dpend[key]=(RV.dpend[key]||0)+1;
 /* 같은 초안은 한 번에 하나씩 순서대로 보낸다: 먼저 나간 요청이 끝난 뒤 최신 기준 개정으로 다음 요청을 보내므로 늦은 응답이 앞선 상태를 덮거나 409를 만들지 않는다 */
 const run=(RV.dq[key]||Promise.resolve()).catch(()=>{}).then(async()=>{const base=force!=null?force:(RV.drev[key]||0);if(kind==='cond'&&value&&(RV.csave[rid]||((RV.cgen||{})[rid]||0)!==g0))return 'fail';
  /* 따로 보여 주는 서버 초안(저장 조건보다 오래된 것)이 있으면 그 위에 새 입력을 덮어쓰지 않고, 저장 뒤 정리로 지우지도 않는다. 고르는 것은 사용자다 */
  if(kind==='cond'&&value&&force==null&&RV.odraft[rid])return 'held';
  if(kind==='cond'&&!value&&force==null){const cf=RV.dconf[key];if(cf&&cf.server&&cf.server.value){RV.odraft[rid]=cf.server;delete RV.dconf[key];delete RV.cbase[rid];return 'ok'}if(RV.odraft[rid]){delete RV.cbase[rid];return 'ok'}}
  const cb=kind==='cond'&&value?{base_cond_rev:RV.cbase[rid]!=null?RV.cbase[rid]:rcCondRev(rid)}:{};if(kind==='cond'&&!value)delete RV.cbase[rid];   // 줄 서 있던 조건 초안도 저장을 누른 뒤에는 보내지 않는다
  let x;try{x=await rpost({action:'review_draft',review_id:rid,kind,value,base_draft_rev:base,...cb})}catch(e){return 'fail'}
  /* 서버 초안이 비어 있으면(다른 곳에서 저장하며 정리됨) 고를 내용이 없다: 최신 초안 개정 기준으로 한 번만 다시 보낸다 */
  if(x.status===409&&x.j.draft_conflict&&value!=null&&value!==''&&(x.j.current_draft||{}).value==null||x.status===409&&x.j.draft_conflict&&value!=null&&value!==''&&(x.j.current_draft||{}).value===''){if(kind==='cond'&&(RV.csave[rid]||RV.cconf[rid]||((RV.cgen||{})[rid]||0)!==g0)){RV.drev[key]=Math.max(RV.drev[key]||0,(x.j.current_draft||{}).rev||0);return 'fail'}/* 그사이 조건 저장을 눌렀으면(끝났더라도) 다시 보내지 않는다: 저장됐으면 초안은 필요 없고, 거절됐으면 화면과 충돌 카드가 입력을 갖고 있다 */try{x=await rpost({action:'review_draft',review_id:rid,kind,value,base_draft_rev:(x.j.current_draft||{}).rev||0,...cb})}catch(e){return 'fail'}}
  if(x.status===409&&x.j.draft_conflict&&(value==null||value==='')&&!(x.j.current_draft||{}).value){RV.drev[key]=Math.max(RV.drev[key]||0,(x.j.current_draft||{}).rev||0);return 'ok'}   /* 비우려던 초안이 서버에서 이미 비어 있으면 고를 것이 없다 */
  if(x.ok){RV.drev[key]=Math.max(RV.drev[key]||0,x.j.draft.rev);if(RV.dconf[key])delete RV.dconf[key];if(kind==='cond'&&!value){delete RV.odraft[rid];delete RV.oview[rid]}return 'ok'}
  /* 조건 저장이 끝난 뒤의 초안 정리(또는 저장 전에 쓴 옛 초안의 늦은 응답)가 서버의 다른 초안과 만나면 저장 실패나 내 입력의 충돌로 다루지 않는다: 그 초안을 남겨 두고 따로 보여 준다 */
  if(x.status===409&&x.j.draft_conflict&&kind==='cond'&&(x.j.current_draft||{}).value&&(!value||RV.csave[rid]||((RV.cgen||{})[rid]||0)!==g0)){RV.odraft[rid]=x.j.current_draft;if(RV.dconf[key])delete RV.dconf[key];return value?'fail':'ok'}
  if(x.status===409&&x.j.draft_conflict){RV.dconf[key]={server:x.j.current_draft,local:value};return 'conflict'}
  return 'fail'});
 RV.dq[key]=run;const out=await run;RV.dpend[key]--;
 if(out==='conflict')RV.dstate[key]='conflict';else if(RV.dpend[key]>0){}else RV.dstate[key]=out==='ok'?'server':out==='held'?'held':'local';
 rvDraftPaint(rid);return out==='ok'}
/* 고른 뒤(내 값 저장·서버 값 사용)에는 서버에 남은 조건 임시 저장본을 비운다: 남겨 두면 새로고침 때 버린 입력이 되살아난다. 없으면 아무것도 보내지 않는다 */
/* 카드 버튼을 누르면 패널을 다시 그려 그 버튼이 사라진다. 포커스가 문서 맨 위로 빠지지 않게 한다: 카드가 남았으면 같은 버튼, 닫혔으면 그 검토의 하중 입력칸.
   그사이 사용자가 다른 곳을 골랐으면 건드리지 않는다 */
function rcFocus(rid,act,dock){const at=document.activeElement;if(at&&at!==document.body&&at.isConnected)return;const h=dock?$('grevdetail'):document.querySelector('.grw[data-review="'+rid+'"]');if(!h||(dock&&h.dataset.review!==rid))return;
 const t=h.querySelector('.grcconf [data-act="'+act+'"]')||(act==='savecond'&&h.querySelector('[data-act="savecond"]'))||h.querySelector('[data-k="load"]')||h.querySelector('[data-act="savecond"]');if(t)t.focus()}
function rcClearDraft(rid){const r=rvById(rid),d=r&&r.drafts&&r.drafts.cond;if(!d||d.value==null||d.value==='')return false;rvDraftPush(rid,'cond','',d.rev||0);return true}
function rvDraftLater(rid,kind,value){if(kind==='cond'&&RV.cconf[rid]){rcKeep(rid);return}
 /* 조건 저장 응답을 기다리는 동안에는 조건 초안을 따로 보내지 않는다: 거절(409)되면 충돌 카드가 입력을 보관하고, 저장되면 초안이 정리된다 */
 if(kind==='cond'&&RV.csave[rid]){clearTimeout(RV.dtimer[dk(rid,kind)]);RV.dstate[dk(rid,kind)]='local';rvDraftPaint(rid);return}
 clearTimeout(RV.dtimer[dk(rid,kind)]);RV.dstate[dk(rid,kind)]='local';rvDraftPaint(rid);clearTimeout(RV.dtimer[dk(rid,kind)]);   /* 위의 다시 그리기가 입력칸을 바꾸며 change를 일으켜 이 함수가 겹쳐 불릴 수 있다: 그때 건 예약을 지우고 하나만 남긴다(남은 예약이 나중에 옛 값을 보냈다) */
 RV.dtimer[dk(rid,kind)]=setTimeout(()=>rvDraftPush(rid,kind,value),700)}
/* 검토별 조건 저장이 거절(409)됐을 때의 내 입력. 사용자 범위·프로젝트·대상·검토가 같을 때만 이 브라우저에서 복원한다.
   복원은 읽기만 한다: 조건·초안을 서버에 보내지 않고 계산하지 않는다. 고르기 전에는 이 검토의 조건 초안 자동 저장도 멈춘다 */
function rvForm(host){const g=k=>{const q=host.querySelector('[data-k="'+k+'"]');return q?q.value:''};return{mat:g('mat'),E:g('E'),nu:g('nu'),load:g('load'),face:g('face')||'edge.x1'}}
function rcServer(r){const c=r&&r.conditions;return c&&c.params?{form:rvCondVals({review_id:'',conditions:c}),rev:c.rev==null?null:c.rev}:{form:null,rev:null}}
function rcKeep(rid){const c=RV.cconf[rid],ok=lsPut('rcconf',rid,c?{mine:c.mine,form:RV.cdraft[rid]||c.mine,rev:c.rev,server:c.server}:null);if(c)c.kept=!!ok}
function rcSet(rid,mine){const s=rcServer(rvById(rid)),old=RV.cconf[rid],c={mine:mine||(old&&old.mine),server:s.form,rev:s.rev,base:W.T.revision};
 if(old&&old.rev!==s.rev)c.seen={server:old.server,rev:old.rev};else if(old&&old.seen)c.seen=old.seen;if(old&&old.restored)c.restored=true;
 RV.cconf[rid]=c;if(!RV.cdraft[rid])RV.cdraft[rid]=c.mine;clearTimeout(RV.dtimer[dk(rid,'cond')]);delete RV.dtimer[dk(rid,'cond')];rcKeep(rid)}
function rcDrop(rid){delete RV.cconf[rid];rcKeep(rid)}
function rcRestore(){if(RV.rcDone)return;RV.rcDone=1;for(const r of(W.T.reviews||[])){const rid=r.review_id,k=lsGet('rcconf',rid);if(!k||!k.mine||RV.cconf[rid])continue;
  const s=rcServer(r),c={mine:k.mine,server:s.form,rev:s.rev,base:W.T.revision,restored:true,kept:true};if(k.rev!==s.rev)c.seen={server:k.server||null,rev:k.rev==null?null:k.rev};
  RV.cconf[rid]=c;RV.cdraft[rid]=k.form||k.mine;RV.dseen[dk(rid,'cond')]=1;RV.drev[dk(rid,'cond')]=((r.drafts||{}).cond||{rev:0}).rev;RV.tab[rid]='cond'}}
function rcCard(rid){const c=RV.cconf[rid];if(!c)return '';const rv=v=>v==null?'개정 기록 없음':'개정 '+v,sd=f=>f?condDesc(f):'저장된 조건 없음',row=(k,v)=>'<div class="grcrow"><span>'+esc(k)+'</span><b>'+esc(v)+'</b></div>',D=[];
 if(c.restored)D.push('새로고침 전에 저장하지 못한 입력을 이 브라우저에서 복원했습니다. 복원하면서 서버에 저장하거나 계산하지 않았습니다.');
 if(c.seen)D.push('이전에 본 서버 값('+rv(c.seen.rev)+', 과거 값): '+sd(c.seen.server));
 D.push('다른 곳에서 먼저 이 검토의 조건을 바꿔 내 입력을 저장하지 않았습니다. 입력은 지워지지 않았습니다.','‘내 값으로 다시 저장’은 현재 입력을 위 서버 개정 기준으로 보냅니다. 그 사이 또 바뀌면 덮어쓰지 않고 새 값을 먼저 보여 드립니다. ‘서버 값 사용’은 서버에 쓰지 않고 입력칸만 서버 값으로 바꿉니다. 고르기 전에는 이 검토의 계산을 시작하지 않습니다.');
 if(c.kept)D.push('이 입력은 이 브라우저에 임시 보관되어 새로고침 뒤에도 남습니다(서버에는 저장되지 않았습니다).');
 return '<div class="gunsup grcconf" role="alert" data-rev="'+esc(c.rev==null?'':c.rev)+'"><b class="grct">조건이 다른 곳에서 바뀌었습니다</b>'+row('저장하지 못한 값',condDesc(c.mine))+row('현재 입력',condDesc(RV.cdraft[rid]||c.mine))+row('서버 최신 값 · '+rv(c.rev),sd(c.server))
  +(RV.cmsg&&RV.cmsg[rid]?'<div class="note grcmsg">'+esc(RV.cmsg[rid])+'</div>':'')
  +(c.kept?'':'<div class="note grcwarn">이 브라우저에 임시 보관하지 못했습니다(브라우저 저장소를 쓸 수 없거나 계정을 확인하지 못함). 현재 입력은 이 화면에만 있습니다. 새로고침하거나 창을 닫으면 사라집니다.</div>')
  +'<div class="row grcbtn"><button type="button" data-act="ccmine">내 값으로 다시 저장</button><button type="button" data-act="ccserver">서버 값 사용</button></div>'
  +'<details class="grcmore"'+(RV.copen&&RV.copen[rid]?' open':'')+'><summary>자세히 보기</summary>'+D.map(t=>'<div class="note">'+esc(t)+'</div>').join('')+'</details></div>'}
/* 충돌이 생기거나 서버 개정이 바뀔 때 한 번, 카드 윗부분과 두 버튼이 보이도록 그 창(또는 고정 영역)의 스크롤을 옮긴다. 입력 중에는 반복해서 움직이지 않는다 */
function rcReveal(host,rid){const cc=host.querySelector('.grcconf'),K=RV.cshown||(RV.cshown={}),id=(host.id||'w')+':'+rid;if(!cc){delete K[id];return}const k=cc.dataset.rev+'|'+(RV.cmsg&&RV.cmsg[rid]||'');if(K[id]===k)return;K[id]=k;
 requestAnimationFrame(()=>{const c2=host.querySelector('.grcconf');if(!c2)return;c2.scrollIntoView({block:'start'});const row=c2.querySelector('.grcbtn');if(row&&row.getBoundingClientRect().bottom>innerHeight)row.scrollIntoView({block:'end'})})}
function rvDraftReconcile(){rcRestore();for(const r of(W.T.reviews||[])){const rid=r.review_id,ds=r.drafts||{};
  for(const kind of['chat','cond']){const key=dk(rid,kind),sv=ds[kind]||{rev:0,value:null};if(RV.dseen[key]){if(kind==='cond'&&!RV.dpend[key]&&!RV.dtimer[key]&&!RV.csave[rid]){const od=RV.odraft[rid];   /* 따로 보여 주는 초안은 서버의 최신 상태를 따라간다. 내 편집이 없을 때만 새로 생긴 오래된 초안을 알린다 */
     if(od){if(sv.rev>od.rev){if(sv.value==null||sv.value==='')delete RV.odraft[rid];else RV.odraft[rid]=sv;if(RV.oview[rid]){if(RV.odraft[rid]){RV.oview[rid]='view';RV.omsg[rid]='그사이 초안이 바뀌었습니다. 아래 최신 초안을 다시 확인하세요.'}else delete RV.oview[rid]}}}   /* 화면이 가진 목록이 더 오래됐으면(응답으로 먼저 안 경우) 되돌리지 않는다 */
     else if(!RV.cdraft[rid]&&!RV.dconf[key]&&!RV.cconf[rid]&&rcStale(r,sv))RV.odraft[rid]=sv}continue}RV.dseen[key]=1;RV.drev[key]=sv.rev;
   const loc=kind==='chat'?getDraft(rid):(RV.cdraft[rid]?JSON.stringify(RV.cdraft[rid]):''),srv=sv.value==null?'':(kind==='chat'?sv.value:JSON.stringify(sv.value));
   if(srv&&!loc&&kind==='cond'&&rcStale(r,sv)){RV.odraft[rid]=sv}   /* 저장된 조건이 이 초안보다 새롭다(또는 관계를 모른다): 편집기에는 저장 조건을 두고 초안은 따로 보여 준다 */
   else if(srv&&!loc){if(kind==='chat')setDraft(rid,srv);else{RV.cdraft[rid]=sv.value;RV.cbase[rid]=sv.cond_rev}RV.dstate[key]='server';RV.note[rid]='서버에 임시 저장된 '+(kind==='chat'?'질문':'조건')+'을 불러왔습니다.'}
   else if(srv&&loc&&srv!==loc){RV.dconf[key]={server:sv,local:kind==='chat'?loc:RV.cdraft[rid]};RV.dstate[key]='conflict'}
   else if(loc&&!srv){RV.dstate[key]='local';rvDraftPush(rid,kind,kind==='chat'?loc:RV.cdraft[rid])}
   else if(srv)RV.dstate[key]='server'}}}
/* 저장된 조건보다 오래된(또는 개정 관계를 모르는) 서버 조건 초안. 편집기에 넣지 않고 따로 보여 주며, 사용자가 고르기 전에는 아무것도 쓰지 않는다 */
function rcParamsForm(c){if(!c)return{mat:'',E:'',nu:'',load:'',face:'edge.x1'};const mat=c.E_MPa!=null&&c.E_MPa!==''?'custom':(c.material||'');return{mat,E:c.E_MPa==null?'':c.E_MPa,nu:c.nu==null?'':c.nu,load:c.load_n==null?'':c.load_n,face:c.load_face||'edge.x1'}}
function rcNum(v){if(v==null)return '';const s=String(v).trim();return s!==''&&isFinite(+s)?+s:s}
function rcNorm(f){f=f||{};const cu=f.mat==='custom';return{mat:f.mat||'',E:cu?rcNum(f.E):'',nu:cu?rcNum(f.nu):'',load:rcNum(f.load),face:f.face||'edge.x1'}}   /* '3050'과 3050.0처럼 표기만 다른 값은 같은 값으로 본다 */
const RCF=[['mat','재료'],['E','탄성계수 E (MPa)'],['nu','푸아송비 ν'],['load','하중 (N)'],['face','하중 면']];
function rcCondRev(rid){const r=rvById(rid);return (r&&r.conditions&&r.conditions.rev)||0}
function rcStale(r,sv){return !!sv&&sv.value!=null&&sv.value!==''&&typeof sv.value==='object'&&(sv.cond_rev==null||sv.cond_rev<((r.conditions||{}).rev||0))}
/* 초안이 시작한 조건(base_params)을 알면 초안이 바꾼 칸만, 모르면 저장 조건과 다른 칸을 가져온다. 재료·E·ν는 한 묶음 */
function rcODraftPlan(r,od){const sf=rcParamsForm(r&&r.conditions&&r.conditions.params),S=rcNorm(sf),D=rcNorm(od.value),known=od.cond_rev!=null&&od.base_params!=null,B=known?rcNorm(rcParamsForm(od.base_params)):S;
 let ch=RCF.map(x=>x[0]).filter(k=>D[k]!==B[k]);if(ch.some(k=>k==='mat'||k==='E'||k==='nu'))ch=[...new Set(ch.concat(['mat','E','nu']))];
 const merged={...sf};for(const k of ch)merged[k]=od.value[k]==null?'':od.value[k];const M=rcNorm(merged);return{S,D,known,ch,merged,take:RCF.map(x=>x[0]).filter(k=>M[k]!==S[k]),same:JSON.stringify(M)===JSON.stringify(S)}}   /* take: 불러오면 입력칸에서 실제로 바뀌는 칸 */
function rcODraft(r){const rid=r.review_id,od=RV.odraft[rid];if(!od||RV.cconf[rid]||RV.dconf[dk(rid,'cond')])return '';const P=rcODraftPlan(r,od),st=RV.oview[rid]||'',cr=(r.conditions||{}).rev||0,old=od.cond_rev!=null&&od.cond_rev<cr;
 const fv=(k,v)=>esc(k==='mat'?(CMAT[v]||'미선택'):k==='face'?(FACES[v]||v):(v===''||v==null?'(없음)':String(v))),nm=k=>(RCF.find(x=>x[0]===k)||[])[1];
 let h='<div class="gunsup grodraft" role="status" data-drev="'+od.rev+'"><b class="grct">'+(old?'이전 개정의 미저장 초안이 있습니다':'미저장 초안이 있습니다')+'</b><div class="note">입력칸에는 저장된 조건을 표시했습니다. 초안은 서버에 그대로 있고, 고르기 전에는 아무것도 바뀌지 않습니다.</div>'+(RV.omsg[rid]?'<div class="note grcmsg" role="alert">'+esc(RV.omsg[rid])+'</div>':'');
 if(!st)return h+'<div class="row grcbtn"><button type="button" data-act="odview" aria-expanded="false">초안 보기</button></div></div>';
 h+=RCF.map(([k,t])=>{const d=P.S[k]!==P.D[k];if((k==='E'||k==='nu')&&P.S.mat!=='custom'&&P.D.mat!=='custom')return '';const tk=P.take.includes(k);return '<div class="grcrow grorow" data-f="'+k+'" data-diff="'+(d?1:0)+'" data-take="'+(tk?1:0)+'"><span>'+t+(d?' · 다름':'')+(tk?' · 불러올 칸':'')+'</span><b>저장 조건 '+fv(k,P.S[k])+' / 초안 '+fv(k,P.D[k])+'</b></div>'}).join('');
 h+='<div class="note">'+(old?'이 초안은 조건 개정 '+od.cond_rev+'에서 쓴 것이고 지금 저장된 조건은 개정 '+cr+'입니다. 그 뒤에 다른 조건이 바뀌었을 수 있습니다. ':'')+(P.same?'초안이 바꾼 값은 저장된 조건과 같습니다. 불러올 것이 없습니다.':P.known?'불러오면 초안이 바꾼 칸만 입력칸에 가져옵니다: '+esc(P.take.map(nm).join(', '))+'.':'이 초안이 시작한 조건 값의 기록이 없어 초안이 무엇을 바꿨는지 가릴 수 없습니다. 불러오면 저장 조건과 다른 칸을 모두 입력칸에 가져옵니다: '+esc(P.take.map(nm).join(', '))+'.')+' 불러오기만으로는 조건 저장도 계산도 하지 않습니다.</div>';
 if(st==='load?')return h+'<div class="note" role="alert">편집 중인 입력('+esc(condDesc(RV.cdraft[rid]||P.merged))+')을 초안 값으로 덮습니다.</div><div class="row grcbtn"><button type="button" data-act="odloadok">덮고 불러오기</button><button type="button" data-act="odcancel">취소</button></div></div>';
 if(st==='drop?')return h+'<div class="note" role="alert">이 검토의 조건 초안(초안 개정 '+od.rev+') 하나를 서버에서 지웁니다. 같은 계정으로 연 다른 창과 기기에서도 이 초안이 사라집니다. 저장된 조건, 질문 초안, 계산 결과는 바뀌지 않습니다.</div><div class="row grcbtn"><button type="button" data-act="oddropok" data-drev="'+od.rev+'">이 초안 지우기</button><button type="button" data-act="odcancel">취소</button></div></div>';
 return h+'<div class="row grcbtn">'+(P.same?'':'<button type="button" data-act="odload">초안 불러오기</button>')+'<button type="button" data-act="oddrop">초안 버리기</button><button type="button" data-act="odcancel">닫기</button></div></div>'}
function rvDiff(run,r){const c=r.conditions;if(!c||!run.inputs)return[];const i=run.inputs,im=i.material||{},d=[];if(im.name!==c.material.name||im.E_MPa!==c.material.E_MPa||im.nu!==c.material.nu)d.push('재료');if(i.load_n!==c.load_n)d.push('하중');if(i.load_face!==c.load_face)d.push('하중 면');return d}
function rvCondVals(r){const d=RV.cdraft[r.review_id];if(d)return d;const c=r.conditions&&r.conditions.params;if(!c)return{mat:'',E:'',nu:'',load:'',face:'edge.x1'};const P=W.T.material_props||{};let mat=c.E_MPa!=null&&c.E_MPa!==''?'custom':(c.material||'');return{mat,E:c.E_MPa==null?'':c.E_MPa,nu:c.nu==null?'':c.nu,load:c.load_n,face:c.load_face||'edge.x1'}}
const RVTABS=[['chat','대화'],['cond','조건'],['hyp','가설·근거'],['res','결과']];
function rvDraftText(rid,kind){const st=RV.dstate[dk(rid,kind)]||'local',what=kind==='chat'?'작성 중인 질문':'저장하지 않은 조건';
 return{st,t:{server:what+'은 서버에 임시 저장되었습니다. 다른 기기에서도 이어 쓸 수 있습니다.',saving:what+'을 서버에 저장하는 중입니다. 지금은 이 브라우저에 임시 저장되어 있습니다.',local:what+'은 이 브라우저에만 임시 저장되어 있습니다. 서버 저장이 확인되면 다른 기기에서도 이어집니다.',held:what+'은 이 화면에만 있습니다. 서버에 다른 미저장 초안이 있어 그 위에 임시 저장하지 않았습니다. 위에서 그 초안을 불러오거나 버리면 다시 임시 저장됩니다.',conflict:'다른 곳에서 바꾼 '+(kind==='chat'?'질문':'조건')+' 초안이 있습니다. 위에서 고르세요.'}[st]||''}}
function rvDraftNote(rid,kind){const d=rvDraftText(rid,kind);return '<div class="note grdraftnote" data-rid="'+esc(rid)+'" data-kind="'+kind+'" data-dstate="'+esc(d.st)+'">'+esc(d.t)+'</div>'}
/* 본문을 다시 그려야 하는 초안 상태: 초안 충돌, 따로 보이는 초안(개정), 그리고 그 초안이 있을 때 내 편집이 생겼는지(카드의 안내가 달라진다) */
const rvCSig=rid=>['chat','cond'].map(k=>RV.dconf[dk(rid,k)]?'!':'').join('')+(RV.odraft[rid]?'o'+RV.odraft[rid].rev+(RV.cdraft[rid]?'e':''):'');
function rvDraftPaint(rid){const had=RV.sig[rid+':c']||'',now=rvCSig(rid);
 document.querySelectorAll('.grdraftnote[data-rid="'+rid+'"]').forEach(n=>{const d=rvDraftText(rid,n.dataset.kind);n.dataset.dstate=d.st;n.textContent=d.t});
 if(had!==now){RV.sig[rid+':c']=now;RV.sig[rid]='';RV.sig._m='';paintRev();paintMobileDetail()}}
function rvDiffParts(a,b){a=String(a),b=String(b);let i=0;while(i<a.length&&i<b.length&&a[i]===b[i])i++;let j=0;while(j<a.length-i&&j<b.length-i&&a[a.length-1-j]===b[b.length-1-j])j++;return{same_head:a.slice(0,i),a:a.slice(i,a.length-j),b:b.slice(i,b.length-j),same_tail:j?a.slice(a.length-j):''}}
function rvDraftConf(rid,kind){const key=dk(rid,kind),cf=RV.dconf[key];if(!cf)return '';const show=v=>esc(v==null||v===''?'없음(비어 있음)':typeof v==='string'?v:(kind==='cond'&&typeof v==='object'?condDesc(v):JSON.stringify(v))),txt=v=>typeof v==='string'?v:JSON.stringify(v==null?'':v);
 let cmp='';if((RV.dcmp||(RV.dcmp={}))[key]){const d=rvDiffParts(txt(cf.local),txt(cf.server.value));cmp='<div class="note grcmp" data-cmp="1">같은 앞부분: '+esc(d.same_head||'(없음)')+'<br>이 기기에서만 다른 부분: <b>'+esc(d.a||'(없음)')+'</b><br>서버에서만 다른 부분: <b>'+esc(d.b||'(없음)')+'</b>'+(d.same_tail?'<br>같은 끝부분: '+esc(d.same_tail):'')+'</div>'}
 return '<div class="gunsup grdconf" role="alert"><b>다른 곳에서 먼저 수정했습니다</b><div class="note">이 기기에서 쓴 내용: '+show(cf.local)+'</div><div class="note">서버 내용: '+show(cf.server.value)+'</div>'+cmp+(cf.pending?'<div class="note" role="status">내 내용을 저장하는 중…</div>':'')+'<div class="row"><button type="button" data-act="draftserver" data-kind="'+kind+'"'+(cf.pending?' disabled':'')+'>서버 내용 사용</button><button type="button" data-act="draftlocal" data-kind="'+kind+'"'+(cf.pending?' disabled':'')+'>내 내용으로 저장</button><button type="button" data-act="draftcmp" data-kind="'+kind+'">두 내용 비교</button></div></div>'}
/* ---------- MP-22 공유 재료: 조건 적용 범위 · 공유 설정 보조창(미리보기 → 취소/적용) ---------- */
const SD={open:false,mode:'create',rid:'',sid:'',sel:{},mat:'steel',name:'공유 재료',pv:null,err:'',stale:false,busy:false,done:''};
const sharedOf=r=>{const l=r&&r.cond_link;return l&&l.shared_id?((W.T.shared_conditions||{})[l.shared_id]||null):null};
function rvScope(r){const sc=sharedOf(r),nr=r.needs_recalc,ov=!!(r.cond_link&&r.cond_link.override);
 let h='<div class="grscope" data-scope="'+(sc?(ov?'own':'shared'):'solo')+'"><b>조건 적용 범위</b> ';
 h+=sc?(ov?'<span class="gscopechip" data-chip="own">이 검토만 정한 재료</span>':'<span class="gscopechip" data-chip="shared">공유 재료 · '+esc(sc.name)+' r'+esc(sc.rev)+'</span>'):'<span class="gscopechip" data-chip="solo">독립 조건</span>';
 if(nr)h+=' <span class="gstalechip" data-recalc="1">다시 계산 필요</span><div class="note grrecalc">'+esc(nr.reason)+' 이전 결과는 그대로 남고 \'이전 조건\'으로 표시됩니다. 계산은 자동으로 시작하지 않습니다.</div>';
 h+='<div class="note">공유하는 것은 재료뿐입니다. 하중·힘을 가할 면은 이 검토만의 값입니다.'+(sc&&!ov?' 이 검토는 공유 재료를 따르므로 재료 칸은 잠겨 있습니다.':'')+'</div><div class="row">';
 if(sc&&!ov)h+='<button type="button" data-act="scopeown">이 검토만 바꾸기</button>';
 if(sc&&ov)h+='<button type="button" data-act="scopeshared">공유 재료 사용</button>';
 h+='<button type="button" data-act="sharedopen">공유 설정</button></div></div>';return h}
const sdEligible=()=>(W.T.reviews||[]).filter(r=>r.valid&&r.conditions&&!(r.cond_link&&r.cond_link.shared_id));
function sdOpen(mode,r){SD.open=true;SD.mode=mode;SD.rid=r.review_id;SD.pv=null;SD.err='';SD.stale=false;SD.busy=false;SD.done='';
 const sc=sharedOf(r);SD.sid=sc?sc.id:'';SD.mat=sc?(sc.value.material||'steel'):(r.conditions&&r.conditions.params&&r.conditions.params.material)||'steel';SD.name='공유 재료';SD.sel={};
 if(mode==='create'){for(const x of sdEligible())SD.sel[x.review_id]=true}
 if(mode==='own')SD.mat=(r.conditions&&r.conditions.params&&r.conditions.params.material)||SD.mat;
 paintSD()}
function sdClose(){SD.open=false;paintSD();const b=document.querySelector('[data-act=sharedopen]');if(b)try{b.focus()}catch(e){}}
function sdTitle(){return {create:'재료 공유 만들기',edit:'공유 재료 바꾸기',own:'이 검토만 재료 바꾸기',back:'공유 재료 사용으로 되돌리기'}[SD.mode]}
function sdImpactHtml(pv){const im=pv.impact,aff=im.affected||[],rel=im.relink||[],un=im.unaffected||[];
 const chip=x=>'<span class="gscopechip">'+esc(x.badge||'')+'</span>';
 let h='<div class="gshpv" id="gshpv" data-nochange="'+(pv.no_change?'1':'0')+'"><b>변경 내용</b>';
 if(pv.no_change)h+='<div class="note gshnochange" role="status"><b>변경 없음</b> — 이 재료는 이미 같아서 저장하지 않고 다시 계산 표시도 만들지 않습니다.</div>';
 h+='<div class="gshgrp" data-g="affected"><div class="note">영향 받는 검토 '+aff.length+'개</div>'+aff.map(a=>'<div class="gshrow" data-rid="'+esc(a.review_id)+'" data-kind="affected" data-changes="'+(a.changes?1:0)+'">'+chip(a)+' <b>'+esc(a.name||'')+'</b> · 재료 '+esc(a.material_before||'')+(a.changes?' → <b>'+esc(a.material_after||'')+'</b>':' (바뀌지 않음)')+'<div class="note">'+(a.changes?'다시 계산이 필요해집니다. ':'')+'계산 결과 '+esc(a.done_runs)+'건은 그대로 남고 \'이전 조건\'으로 표시됩니다.'+(a.running?' 지금 계산 중인 실행은 옛 조건의 결과로 끝납니다.':'')+' 하중·면은 바뀌지 않습니다.</div></div>').join('')+'</div>';
 if(rel.length)h+='<div class="gshgrp" data-g="relink"><div class="note">건너뜀 '+rel.length+'개</div>'+rel.map(a=>'<div class="gshrow" data-rid="'+esc(a.review_id)+'" data-kind="relink">'+chip(a)+' <b>'+esc(a.name||'')+'</b><div class="note">'+esc(a.reason)+'</div></div>').join('')+'</div>';
 if(un.length)h+='<div class="gshgrp" data-g="unaffected"><div class="note">바뀌지 않는 검토 '+un.length+'개</div>'+un.map(a=>'<div class="gshrow" data-rid="'+esc(a.review_id)+'" data-kind="unaffected">'+chip(a)+' <b>'+esc(a.name||'')+'</b><div class="note">'+esc(a.reason)+'</div></div>').join('')+'</div>';
 return h+'<div class="note">적용해도 계산이나 AI 호출은 시작하지 않습니다. 취소하면 아무것도 저장하지 않습니다.</div></div>'}
function paintSD(){let d=document.getElementById('gshdlg');if(!SD.open){if(d)d.remove();return}
 if(!d){d=document.createElement('div');d.id='gshdlg';d.setAttribute('role','dialog');d.setAttribute('aria-modal','true');d.setAttribute('aria-label','공유 설정');document.body.appendChild(d);d.addEventListener('click',sdClick);d.addEventListener('change',sdChange);d.addEventListener('input',sdChange);d.addEventListener('keydown',ev=>{if(ev.key==='Escape')sdClose()})}
 const m=SD.mode,r=rvById(SD.rid),sc=SD.sid?(W.T.shared_conditions||{})[SD.sid]:null;
 let b='<div class="gshbox"><div class="gshhead"><h3>'+esc(sdTitle())+'</h3></div><div class="gshbody">';
 b+='<div class="note">공유하는 것은 재료뿐입니다. 하중·힘을 가할 면은 검토마다 따로 정합니다.</div>';
 if(m==='back'){b+='<div class="note">이 검토를 다시 공유 재료 <b>'+esc(sc?sc.name:'')+'</b>(r'+esc(sc?sc.rev:'')+')로 되돌립니다.</div>'}
 else b+='<label>재료 <select id="gshmat" aria-label="공유할 재료">'+Object.keys(CMAT).filter(k=>k!=='custom').map(k=>'<option value="'+k+'"'+(SD.mat===k?' selected':'')+'>'+CMAT[k]+'</option>').join('')+'</select></label>';
 if(m==='create'){b+='<label>이름 <input id="gshname" maxlength="60" value="'+esc(SD.name)+'" aria-label="공유 이름"></label><div class="gshlist" role="group" aria-label="함께 따를 검토">'+sdEligible().map(x=>'<label class="gshcheck"><input type="checkbox" data-rid="'+esc(x.review_id)+'"'+(SD.sel[x.review_id]?' checked':'')+'> <span class="gscopechip">'+esc(x.badge)+'</span> '+esc(x.name)+'</label>').join('')+'</div>';
  if(sdEligible().length<2)b+='<div class="note">공유하려면 조건이 있고 다른 공유에 속하지 않은 검토가 둘 이상 필요합니다.</div>'}
 if(m==='edit'&&sc){b+='<div class="note">따르는 검토: '+(W.T.reviews||[]).filter(x=>x.cond_link&&x.cond_link.shared_id===sc.id).map(x=>esc(x.badge)+(x.cond_link.override?'(이 검토만)':'')).join(' · ')+' · 지금 재료 '+esc(CMAT[sc.value.material]||sc.value.material)+' · r'+esc(sc.rev)+'</div>'}
 if(SD.err)b+='<div class="gunsup gsherr" role="alert" id="gsherr">'+esc(SD.err)+(SD.stale?' <button type="button" data-sd="refresh">최신 내용 확인</button>':'')+'</div>';
 if(SD.pv)b+=sdImpactHtml(SD.pv);
 b+='</div><div class="gshfoot"><button type="button" data-sd="cancel">취소</button><button type="button" data-sd="preview"'+(SD.busy?' disabled':'')+'>변경 내용 확인</button>';
 if(SD.pv&&!SD.pv.no_change&&!SD.stale)b+='<button type="button" data-sd="apply" class="gshapply"'+(SD.busy?' disabled':'')+'>'+({create:'공유 만들기',edit:'재료 변경 적용',own:'이 검토만 적용',back:'공유 재료로 되돌리기'}[m])+'</button>';
 b+='</div></div>';d.innerHTML=b}
function sdChange(ev){const n=ev.target;if(!n)return;let dirty=false;
 if(n.id==='gshmat'){SD.mat=n.value;dirty=true}
 if(n.id==='gshname'){SD.name=n.value;return}
 if(n.dataset&&n.dataset.rid&&n.type==='checkbox'){SD.sel[n.dataset.rid]=n.checked;dirty=true}
 if(dirty){SD.pv=null;SD.err='';SD.stale=false;paintSD()}}
function sdReq(dry){const P={material:SD.mat},m=SD.mode;
 if(m==='create')return dry?{action:'shared_create_preview',review_ids:Object.keys(SD.sel).filter(k=>SD.sel[k]),params:P}:{action:'shared_create',name:SD.name,review_ids:Object.keys(SD.sel).filter(k=>SD.sel[k]),params:P,plan_fp:SD.pv.plan_fp};
 if(m==='edit')return dry?{action:'shared_preview',shared_id:SD.sid,params:P}:{action:'shared_apply',shared_id:SD.sid,shared_rev:SD.pv.shared.rev,params:P,plan_fp:SD.pv.plan_fp};
 return {action:'shared_scope',review_id:SD.rid,mode:m==='own'?'own':'shared',params:m==='own'?P:{},dry_run:!!dry}}
async function sdPreview(){SD.busy=true;SD.err='';paintSD();const x=await rpost(sdReq(true));SD.busy=false;
 if(!x.ok){SD.pv=null;SD.err=x.j.error||'변경 내용을 확인하지 못했습니다';SD.stale=!!(x.j.shared_conflict||x.j.plan_changed);paintSD();return}
 const j=x.j;if(j.impact&&!j.impact.affected){const one=j.impact;j.impact={affected:[one],relink:[],unaffected:[]};j.no_change=!one.changes;j.plan_fp=''}
 SD.pv=j;paintSD()}
async function sdApply(){if(!SD.pv||SD.busy)return;SD.busy=true;paintSD();const x=await rpost(sdReq(false));SD.busy=false;
 if(!x.ok){SD.err=x.j.error||'적용하지 못했습니다';SD.stale=!!(x.j.shared_conflict||x.j.plan_changed);if(SD.stale)SD.err='다른 곳에서 조건을 바꿨습니다. 최신 내용을 확인해 주세요.';paintSD();return}
 const aff=((x.j.impact&&x.j.impact.affected)||(x.j.impact?[x.j.impact]:[])).filter(a=>a.changes);
 for(const a of aff)RV.note[a.review_id]='재료를 바꿨습니다. 다시 계산이 필요합니다. 계산은 시작하지 않았습니다.';
 W.sharedMsg=aff.length?'적용했습니다 — '+aff.map(a=>a.badge).join('·')+'만 다시 계산이 필요합니다. 계산은 시작하지 않았습니다.':'변경 없음';
 await reload();for(const r of (W.T.reviews||[])){RV.sig[r.review_id]=''}RV.sig._m='';paintRev();paintMobileDetail();
 SD.open=false;paintSD()}
async function sdClick(ev){const t=ev.target.closest('button[data-sd]');if(!t)return;const a=t.dataset.sd;
 if(a==='cancel'){sdClose();return}
 if(a==='preview'){await sdPreview();return}
 if(a==='apply'){await sdApply();return}
 if(a==='refresh'){await reload();SD.stale=false;SD.err='';await sdPreview();return}}
function rvRunCond(run){const c=runCond(run),v=(k,x)=>'<span data-f="'+k+'"'+(x==null?' class="gstalechip"':'')+'>'+esc(x==null?RUN_NA:x)+'</span>';
 return '<div class="grruncond" data-run="'+esc(run.run_id)+'"><b>이 결과를 계산한 조건</b> <span class="note">계산을 시작할 때의 값입니다. 지금 조건 메뉴에 입력된 값과 다를 수 있습니다.</span><div>재료 '+v('mat',c.mat)+' · 하중 '+v('load',c.load)+' · 힘을 가한 면 '+v('face',c.face)+'</div></div>'}
function rvBody(r){const sel=r.selection,sv=SV(),runs=rvRuns(r),last=runs[runs.length-1],cv=rvCondVals(r),hold=RV.hold[r.review_id]||0,inFlight=runs.some(x=>x.state==='running'||x.state==='cancel_requested'),tab=RV.tab[r.review_id]||'chat';
 const kindL=sel.kind==='point'?'면 위의 점':(sel.kind==='face'?'면':'부품');
 const sec=(k,inner)=>'<div class="grsec grpane" role="tabpanel" data-tab="'+k+'"'+(tab===k?'':' hidden')+'>'+inner+'</div>';
 let h='<div class="note grloc">선택한 부위: <b>'+esc(sel.part_name)+'</b> · '+kindL+(sel.face?' · '+esc(FACES[sel.face]||sel.face):'')+' · 단위 '+esc(sel.unit_status==='declared'?'mm(원본 단위 확인)':(sel.unit_status==='assumed'?'확인 필요(가정값)':(sel.unit_status||'확인 필요')))+(sel.anchor?'<br>점 좌표(파일 좌표) '+sel.anchor.cad_xyz.map(v=>fmt(v,2)).join(', '):'')+'</div>';
 if(!r.valid)h+='<div class="gunsup grinvalid" role="alert"><b>재연결 필요</b> — '+esc(r.valid_note)+'</div>';
 if(r.parent_id){const pr=rvById(r.parent_id);h+='<div class="note grparent">대안 검토 — 원 검토 '+esc(pr?pr.badge+' '+pr.name:r.parent_id)+'와 같은 위치·조건으로 시작했습니다. 대화와 가설은 비어 있고, 결과는 가져오지 않았습니다.</div>'}
 h+='<div class="grtabs" role="tablist" aria-label="검토 메뉴">'+RVTABS.map(t=>'<button type="button" role="tab" data-act="tab" data-tab="'+t[0]+'" aria-selected="'+(tab===t[0])+'">'+t[1]+'</button>').join('')+'</div>';
 let c=rvDraftConf(r.review_id,'chat')+'<b>대화</b> <span class="note">이 대화는 검토 '+esc(r.badge)+'의 부위와 조건을 기준으로 합니다.</span><div class="grthread" role="log" aria-live="polite">'+((r.thread||[]).map(m=>'<div class="'+(m.role==='user'?'u':'a')+'" data-role="'+m.role+'">'+esc(m.text)+(m.stale_input?' <span class="gstalechip">답하는 동안 조건이 바뀜</span>':'')+'</div>').join('')||'')+(hold?'<div class="note grwait" role="status">답을 기다리는 중입니다. 다른 창을 써도 이 창으로 돌아옵니다.</div>':'')+'</div>'
  +'<form class="grchat" onsubmit="return false"><label class="note" for="grq-'+esc(r.review_id)+'">이 부위에 대해 궁금한 내용을 입력하세요.</label><textarea class="grin" id="grq-'+esc(r.review_id)+'" data-k="chat" rows="2" maxlength="500" aria-label="'+esc(r.badge)+' 검토에 질문하기">'+esc(getDraft(r.review_id))+'</textarea>'+rvDraftNote(r.review_id,'chat')+'<div class="row"><button type="button" data-act="send">질문 보내기</button></div></form>';
 if(RV.err[r.review_id])c+='<div class="note grmsg" role="status">'+esc(RV.err[r.review_id])+'</div>';
 const shLock=!!(r.cond_link&&r.cond_link.shared_id&&!r.cond_link.override&&sharedOf(r));
 let q='<b>계산 조건</b>'+(RV.cconf[r.review_id]?rcCard(r.review_id):'')+rvDraftConf(r.review_id,'cond')+rcODraft(r)+rvScope(r);
 if(!sv.supported)q+='<div class="note grunsup">이 형상은 현재 계산을 지원하지 않습니다. 부위 선택, 대화, 가설·근거는 이용할 수 있습니다. <span class="note">('+esc(sv.detail||'')+')</span></div>';
 else q+='<div class="kv"><label>재료 <select data-k="mat" aria-label="이 검토의 재료"'+(shLock?' disabled title="공유 재료를 따릅니다"':'')+'><option value="">재료 선택</option>'+Object.keys(CMAT).map(k=>'<option value="'+k+'"'+(cv.mat===k?' selected':'')+'>'+CMAT[k]+'</option>').join('')+'</select></label>'
  +(cv.mat==='custom'?'<label>E (MPa) <input data-k="E" type="number" step="any" value="'+esc(cv.E)+'"></label><label>ν <input data-k="nu" type="number" step="any" value="'+esc(cv.nu)+'"></label>':'')
  +'<label>하중 (N) <input data-k="load" type="number" min="1" step="any" value="'+esc(cv.load)+'" aria-label="이 검토의 하중 N"></label>'
  +'<label>힘을 가할 면 <select data-k="face" aria-label="힘을 가할 면">'+['edge.x0','edge.x1','edge.y0','edge.y1'].map(k=>'<option value="'+k+'"'+(cv.face===k?' selected':'')+'>'+FACES[k]+'</option>').join('')+'</select></label>'
  +(!RV.cconf[r.review_id]&&RV.cdraft[r.review_id]?'<div class="note grdirty" role="status">저장하지 않은 변경이 있습니다.'+(RV.odraft[r.review_id]?' 서버에 다른 미저장 초안이 있어 이 입력은 그 위에 임시 저장하지 않았습니다. 지금은 이 화면에만 있습니다.':'')+'</div>':'')
  +'<div class="row"><button type="button" data-act="savecond"'+(RV.cconf[r.review_id]?' disabled title="위에서 먼저 고르세요"':'')+'>조건 저장</button><button type="button" data-act="calc"'+(inFlight||!r.valid||RV.cconf[r.review_id]?' disabled':'')+'>계산 시작</button>'+(inFlight?'<button type="button" data-act="cancel">계산 취소</button>':'')+'</div></div>';
 if(RV.note[r.review_id])q+='<div class="note grmsg grok" role="status">'+esc(RV.note[r.review_id])+'</div>';
 if(RV.err[r.review_id])q+='<div class="note grmsg" role="status">'+esc(RV.err[r.review_id])+'</div>';
 let o='<b>계산 결과</b>';
 if(last){const same=last.fingerprint&&last.fingerprint===r.current_fingerprint;o+='<div class="grrun" data-run="'+esc(last.run_id)+'" data-state="'+esc(last.state)+'"><b>'+esc(RUNL[last.state]||last.state)+'</b>'+(last.state==='done'?(fileBad(last)?' · <span class="gfilebad" data-filestate="'+esc(last.file_state)+'">결과 파일을 확인할 수 없습니다 · 수치는 표시하지 않습니다</span>':' · 계산 영역 전체의 최대 상당 응력 '+fmt(last.summary&&last.summary.vm_max_MPa,2)+' MPa (선택한 지점의 값이 아닙니다)')+(last.reused_from?' · 같은 입력의 기존 결과를 다시 사용했습니다(새 계산 아님)':'')+(last.recovered?' · 저장된 결과를 복구했습니다(추가 계산 없음)':'')+' · <span class="'+(same?'':'gstalechip')+'">'+(same?'현재 조건과 같은 입력':'이전 조건의 결과')+'</span> <button type="button" data-act="show" data-res="'+esc(last.result_id)+'">색으로 보기</button>':(last.reason?' · '+esc(last.reason):''))+(last.state==='cancelled'?(last.late_result_discarded?' · 늦게 끝난 결과는 쓰지 않았습니다':' · 엔진 중단 확인됨'):'')+'</div>'+(last.state==='done'||last.inputs?rvRunCond(last):'')}
 else o+='<div class="note">아직 계산한 결과가 없습니다.</div>';
 const hs=r.hypotheses||[];
 let y='<b>가설</b> <span class="note">가설을 근거와 비교해 검토 결론을 정리하세요. 판정은 사용자가 하며 시스템은 원인을 확정하지 않습니다.</span>'
  +hs.map(q=>{const n=k=>q.evidence.filter(e=>e.role===k).length;return '<div class="grhyp" data-hyp="'+esc(q.id)+'" data-status="'+esc(q.status)+'"><div><b>'+esc(q.claim)+'</b></div>'+(q.test?'<div class="note">확인 방법: '+esc(q.test)+'</div>':'')
   +'<label>검토 결론 <select data-k="hstatus" aria-label="가설 검토 결론">'+Object.keys(HYPL).map(k=>'<option value="'+k+'"'+(q.status===k?' selected':'')+'>'+HYPL[k]+'</option>').join('')+'</select></label>'
   +'<div class="note">근거: 지지 '+n('support')+' · 반대 '+n('oppose')+' · 추가 확인 '+n('insufficient')+' · 참고 '+n('reference')+(q.history.length?' · 결론 이력 '+q.history.length+'건':'')+'</div>'
   +'<ul class="grev">'+q.evidence.map(e=>'<li data-role="'+e.role+'"><span class="tag">'+ROLEL[e.role]+'·'+(KINDL[e.kind]||'출처 확인 필요')+((e.kind==='calc'&&e.result_id)?'':' · 확인 전')+'</span> '+esc(e.text)+(e.result_id?' <span class="note">(계산 결과 연결)</span>':'')+'</li>').join('')+'</ul>'
   +'<div class="row"><select data-k="erole" aria-label="근거 역할">'+Object.keys(ROLEL).map(k=>'<option value="'+k+'">'+ROLEL[k]+'</option>').join('')+'</select><select data-k="ekind" aria-label="근거 종류">'+Object.keys(KINDL).map(k=>'<option value="'+k+'">'+KINDL[k]+'</option>').join('')+'</select>'
   +'<select data-k="eres" aria-label="계산 결과 연결(종류가 계산일 때)"><option value="">계산 결과 연결</option>'+doneRuns().map(x=>{const rr=rvById(x.review_id),d=rvDiff(x,r);return '<option value="'+esc(x.result_id)+'">'+(rr?esc(rr.badge)+' · ':'')+esc(x.result_id)+(d.length?' · 현재 조건과 다름: '+d.join('·'):'')+'</option>'}).join('')+'</select></div>'
   +'<div class="row"><input data-k="etext" aria-label="근거 설명" placeholder="근거 설명"><button type="button" data-act="addev">근거 추가</button></div></div>'}).join('')
  +'<div class="row"><input data-k="hclaim" aria-label="새 가설" placeholder="예: 구멍 가장자리에서 응력이 집중된다"><input data-k="htest" aria-label="확인 방법(선택)" placeholder="확인 방법(선택)"><button type="button" data-act="addhyp">가설 추가</button></div>';
 const det='<details class="grdet"><summary>상세 정보</summary><div class="note">검토 번호 '+esc(r.review_id)+' · 위치 참조 '+esc(sel.ref_id)+'<br>원본 지문(SHA-256) '+esc((sel.geometry_sha256||'').slice(0,16))+' · 단위 상태 '+esc(sel.unit_status||'?')+'<br>작업 기록 버전 '+esc(r.rev)+(last?'<br>실행 '+esc(last.run_id)+(last.result_id?' · 결과 '+esc(last.result_id):''):'')+'</div></details>';
 return h+sec('chat',c)+sec('cond',q)+sec('res',o)+sec('hyp',y)+det}
function rvRender(host,r){const act=document.activeElement;let keep=null;const ka=act&&host.contains(act)&&act.dataset&&(['savecond','ccmine','ccserver'].includes(act.dataset.act)||String(act.dataset.act||'').slice(0,2)==='od')?act.dataset.act:null;   /* 다시 그려도 키보드로 서 있던 저장·카드 버튼에서 이어간다 */if(act&&host.contains(act)&&act.dataset&&act.dataset.k)keep={k:act.dataset.k,s:act.selectionStart,e:act.selectionEnd,h:(act.closest('[data-hyp]')||{dataset:{}}).dataset.hyp};
 host.querySelector('.grbody').innerHTML=rvBody(r);
 RV.sig[r.review_id+':c']=rvCSig(r.review_id);   /* 방금 그린 본문이 이미 이 상태(초안 충돌·따로 보이는 초안)를 담고 있다: 다음 입력에서 같은 이유로 다시 그리지 않는다(첫 글자 뒤 입력칸이 교체돼 3400이 4003이 됐다) */
 if(ka){const n=host.querySelector('[data-act="'+ka+'"]')||(ka.slice(0,2)==='od'?(host.querySelector('.grodraft button')||host.querySelector('[data-k="load"]')):null);if(n&&!n.disabled)n.focus()}   /* 초안 카드의 버튼이 바뀌거나 사라져도 같은 검토 안(카드의 첫 버튼, 없으면 하중 입력칸)에서 이어간다 */
 if(keep){const root=keep.h?host.querySelector('[data-hyp="'+keep.h+'"]')||host:host;let n=root.querySelector('[data-k="'+keep.k+'"]');
  /* 입력 중인 칸은 새로 만든 요소로 바꾸지 않고 쓰던 요소를 그 자리에 다시 넣는다: 값·캐럿·조합 중인 글자가 그대로다(숫자 칸은 캐럿 위치를 읽거나 되돌릴 수 없다) */
  if(n&&n!==act&&/^(INPUT|TEXTAREA)$/.test(act.tagName)&&n.tagName===act.tagName&&n.type===act.type&&!n.disabled&&!n.readOnly){n.replaceWith(act);n=act}
  if(n){n.focus();try{if(keep.s!=null)n.setSelectionRange(keep.s,keep.e)}catch(e){}}}
 {const d=host.querySelector('.grcmore');if(d)d.addEventListener('toggle',()=>{RV.copen[r.review_id]=d.open})}
 {const cc=host.querySelector('.grcconf');if(cc)cc.addEventListener('focusin',e=>{const b=e.target;if(!b.matches||cc.contains(e.relatedTarget)||!b.matches(':focus-visible'))return;   /* 키보드로 카드 안에 들어오면 무엇을 고르는지 보이도록 카드 제목부터 보여 준다. 마우스로 누를 때는 화면을 움직이지 않는다 */
   let sc=cc.parentElement;while(sc&&sc!==document.body&&!(sc.scrollHeight>sc.clientHeight+1&&/auto|scroll/.test(getComputedStyle(sc).overflowY)))sc=sc.parentElement;if(!sc||sc===document.body)return;requestAnimationFrame(()=>{if(!cc.isConnected||!cc.contains(document.activeElement))return;const cr=cc.getBoundingClientRect(),sr=sc.getBoundingClientRect();if(cr.top<sr.top&&cr.height<=sc.clientHeight)cc.scrollIntoView({block:'start'})})})}
 rcReveal(host,r.review_id)}
function rvSig(r){const dsig=['chat','cond'].map(k=>RV.dconf[dk(r.review_id,k)]?'!':'').join(',')+(RV.odraft[r.review_id]?JSON.stringify([RV.odraft[r.review_id],RV.oview[r.review_id]||'',RV.omsg[r.review_id]||'']):'')+(RV.cconf[r.review_id]?JSON.stringify([RV.cconf[r.review_id],RV.cdraft[r.review_id]]):'');const lay=rvLay().panels[r.review_id]||{};return JSON.stringify([r,rvRuns(r).map(x=>[x.run_id,x.state,x.result_id,x.fingerprint,x.late_result_discarded,runCond(x)]),RV.hold[r.review_id]||0,RV.err[r.review_id]||'',RV.note[r.review_id]||'',dsig,RV.tab[r.review_id]||'',!!RV.cdraft[r.review_id],doneRuns().length,SV().supported,rvCollapsed(r.review_id)])}
function rvCond(host){const g=k=>{const n=host.querySelector('[data-k="'+k+'"]');return n?n.value:''};const mat=g('mat'),p={load_n:g('load'),load_face:g('face')};if(mat==='custom'){p.material='steel';p.E_MPa=g('E');p.nu=g('nu')}else p.material=mat;return p}
async function rvAct(host,rid,act,t){const r=rvById(rid);if(!r)return;const g=(root,k)=>{const n=root.querySelector('[data-k="'+k+'"]');return n?n.value:''};RV.err[rid]='';RV.note[rid]='';
 if(act==='sharedopen'){sdOpen(sharedOf(r)?'edit':'create',r);return}
 if(act==='scopeown'){sdOpen('own',r);return}
 if(act==='scopeshared'){sdOpen('back',r);return}
 if(act==='ccmine'||act==='ccserver'){const c=RV.cconf[rid];if(!c||RV.busy[rid])return;RV.busy[rid]=1;const kf=!!t&&document.activeElement===t,dock=host.id==='grevdetail';   // 누른 버튼에 포커스가 있었으면 다시 그린 뒤 이어서 쓸 곳으로 돌려준다
    // 응답을 기다리는 동안의 중복 클릭은 무시한다
  const cur=()=>JSON.stringify(RV.cdraft[rid]||null),say=t=>{RV.cmsg[rid]=t;RV.err[rid]=''},again=()=>{delete RV.busy[rid];RV.sig[rid]='';RV.sig._m='';paintRev();paintMobileDetail();if(kf)rcFocus(rid,act,dock)},
   done=t=>{rcDrop(rid);delete RV.cmsg[rid];delete RV.copen[rid];RV.err[rid]='';RV.note[rid]=t};
  if(act==='ccserver'){const b0=cur(),got=await reloadSure();if(W.dead)return;   // 서버에 쓰지 않는다: 조회만 한다
   if(!got){say('서버의 최신 값을 조회하지 못했습니다. 아무것도 적용하지 않았고 현재 입력은 그대로입니다. 연결을 확인한 뒤 다시 고르세요.');again();return}
   if(rcServer(rvById(rid)).rev!==c.rev){rcSet(rid);say('서버 값이 그 사이 다시 바뀌었습니다. 위의 새 값을 확인한 뒤 다시 고르세요. 아직 아무것도 적용하지 않았습니다.');again();return}
   if(cur()!==b0){rcKeep(rid);say('확인하는 동안 입력이 바뀌어 서버 값을 적용하지 않았습니다. 입력은 그대로입니다. 다시 고르세요.');again();return}
   delete RV.cdraft[rid];const wiped=rcClearDraft(rid);done('서버 값('+(c.server?condDesc(c.server):'저장된 조건 없음')+')을 입력칸에 반영했습니다. 저장하지 못한 내 입력은 버렸습니다'+(wiped?'(서버의 임시 저장본도 비웠습니다)':'')+'. 조건을 저장하거나 계산하지 않았습니다.');again();return}
  const form=rvForm(host),sent=JSON.stringify(form);RV.cdraft[rid]=form;
  const x=await rpost({action:'review_conditions',review_id:rid,params:rvCond(host),base_revision:c.base}),later=cur()!==sent;   // later: 응답을 기다리는 동안 새로 입력했다
  if(x.ok){if(later){done('내 값('+condDesc(form)+')으로 조건을 저장했습니다. 저장하는 동안 새로 입력한 값은 저장하지 않은 변경으로 남아 있습니다. 계산은 시작하지 않았습니다.');if(((x.j||{}).conditions||{}).rev!=null)RV.cbase[rid]=x.j.conditions.rev;rvDraftLater(rid,'cond',RV.cdraft[rid])}
   else{delete RV.cdraft[rid];done('내 값으로 조건을 저장했습니다. 계산은 시작하지 않았습니다.');rcClearDraft(rid)}await reload();again();return}
  if(x.status===409){const got=await reloadSure();if(W.dead)return;if(!later)RV.cdraft[rid]=form;rcSet(rid,form);
   say(got?'그 사이 서버 값이 다시 바뀌어 저장하지 않았습니다. 위의 새 서버 값을 확인한 뒤 다시 고르세요.':'서버가 저장을 거절했지만 최신 값을 조회하지 못했습니다. 위의 서버 값은 이전에 본 값일 수 있습니다. 현재 입력은 그대로입니다.');again();return}
  say(x.j.error||'조건을 저장하지 못했습니다. 현재 입력은 그대로입니다.');again();return}
 if(act&&act.slice(0,2)==='od'){const od=RV.odraft[rid],key=dk(rid,'cond'),tid=W.T.target_id,again=()=>{RV.sig[rid]='';RV.sig._m='';paintRev();paintMobileDetail()},nav0=RV.nav||0,here=()=>!W.dead&&W.T&&W.T.target_id===tid&&rvById(rid)&&host.isConnected&&(RV.nav||0)===nav0&&(!host.dataset.review||host.dataset.review===rid);   /* 늦게 온 응답은 같은 대상·검토가 아직 화면에 있을 때만 반영한다 */
  if(!od)return;RV.omsg[rid]='';
  if(act==='odview'){RV.oview[rid]='view';again();return}
  if(act==='odcancel'){if(RV.oview[rid]==='view')delete RV.oview[rid];else RV.oview[rid]='view';again();return}
  if(act==='oddrop'){RV.oview[rid]='drop?';again();return}
  if(act==='odload'||act==='odloadok'){const P0=rcODraftPlan(rvById(rid),od),cur=RV.cdraft[rid]?JSON.stringify(rcNorm(RV.cdraft[rid])):'';
   if(act==='odload'&&cur&&cur!==JSON.stringify(P0.S)&&cur!==JSON.stringify(rcNorm(P0.merged))){RV.oview[rid]='load?';again();return}   /* 편집 중인 내용이 있으면 덮기 전에 묻는다 */
   const seen=[od.rev,rcCondRev(rid)],buf=JSON.stringify(RV.cdraft[rid]||null),got=await reloadSure();if(!here())return;const od1=RV.odraft[rid];   /* 최신 대상을 실제로 받아 화면에 반영했을 때만 이어간다. 다른 조회에 밀린 응답이나 실패는 최신으로 치지 않는다 */
   if(!got){if(RV.oview[rid])RV.oview[rid]='view';RV.omsg[rid]='최신 내용을 확인하지 못해 불러오지 않았습니다. 입력과 초안은 그대로입니다. 연결을 확인한 뒤 다시 시도하세요.';again();return}
   /* 읽기만 한다: 그사이 초안이나 저장 조건이 바뀌었으면 최신을 보여 주고 다시 고르게 한다 */
   if(!od1){RV.note[rid]='그사이 초안이 서버에서 없어졌습니다. 불러오지 않았습니다.';again();return}
   if(od1.rev!==seen[0]||rcCondRev(rid)!==seen[1]){RV.oview[rid]='view';RV.omsg[rid]='그사이 초안 또는 저장된 조건이 바뀌었습니다. 불러오지 않았습니다. 아래 최신 내용을 확인한 뒤 다시 고르세요.';again();return}
   if(JSON.stringify(RV.cdraft[rid]||null)!==buf){RV.oview[rid]='load?';RV.omsg[rid]='조회하는 동안 입력이 바뀌어 불러오지 않았습니다. 지금 입력을 초안 값으로 덮을지 다시 고르세요.';again();return}   /* 기다리는 동안 새로 입력한 값은 묻지 않고 덮지 않는다 */
   clearTimeout(RV.dtimer[key]);delete RV.dtimer[key];RV.cgen=RV.cgen||{};RV.cgen[rid]=(RV.cgen[rid]||0)+1;   /* 불러오기 전에 예약되거나 줄 서 있던 내 옛 입력의 임시 저장은 보내지 않는다: 불러온 뒤에 나가면 서버의 그 초안을 옛 입력으로 덮는다 */
   RV.cdraft[rid]=rcODraftPlan(rvById(rid),od1).merged;RV.cbase[rid]=seen[1];RV.drev[key]=od1.rev;RV.dstate[key]='server';delete RV.odraft[rid];delete RV.oview[rid];RV.tab[rid]='cond';
   RV.note[rid]='초안을 입력칸에 불러왔습니다. 아직 저장하지 않았습니다. 조건 저장과 계산은 시작하지 않았습니다.';again();return}
  if(act==='oddropok'){if(t&&t.dataset&&t.dataset.drev!==String(od.rev)){RV.oview[rid]='view';RV.omsg[rid]='그사이 초안이 바뀌었습니다. 아래 최신 초안을 다시 확인하세요.';again();return}   /* 확인 화면에서 본 초안 개정만 지운다 */let x;try{x=await rpost({action:'review_draft',review_id:rid,kind:'cond',value:'',base_draft_rev:od.rev})}catch(e){if(here()){RV.omsg[rid]='초안을 지우지 못했습니다. 연결을 확인하세요. 초안은 그대로입니다.';again()}return}
   if(!here())return;
   if(x.ok){RV.drev[key]=Math.max(RV.drev[key]||0,x.j.draft.rev);delete RV.odraft[rid];delete RV.oview[rid];RV.note[rid]='미저장 초안을 지웠습니다. 저장된 조건과 계산 결과는 그대로입니다.';await reload();if(here()){if(RV.cdraft[rid])rvDraftLater(rid,'cond',RV.cdraft[rid]);again()}return}
   if(x.status===409&&x.j.draft_conflict){const cd=x.j.current_draft||{};RV.drev[key]=Math.max(RV.drev[key]||0,cd.rev||0);   /* 보던 초안이 그사이 바뀌었다: 새 초안은 지우지 않는다 */
    if(cd.value){RV.odraft[rid]=cd;RV.oview[rid]='view';RV.omsg[rid]='그사이 초안이 바뀌어 지우지 않았습니다. 아래 최신 초안을 확인하세요.'}else{delete RV.odraft[rid];delete RV.oview[rid];RV.note[rid]='초안은 이미 서버에서 비어 있습니다.'}again();return}
   RV.omsg[rid]=x.j.error||'초안을 지우지 못했습니다. 초안은 그대로입니다.';again();return}
  return}
 if(act==='savecond'){if(RV.busy[rid])return;RV.busy[rid]=1;RV.csave[rid]=1;RV.cgen=RV.cgen||{};RV.cgen[rid]=(RV.cgen[rid]||0)+1;const kf=!!t&&document.activeElement===t,dock=host.id==='grevdetail';clearTimeout(RV.dtimer[dk(rid,'cond')]);delete RV.dtimer[dk(rid,'cond')];   /* 저장을 눌렀으면 대기 중이던 조건 초안 전송은 취소한다 */
  const mine0=rvForm(host),sent=rvCond(host),snap=JSON.stringify(rvCondVals({review_id:rid}));const x=await rpost({action:'review_conditions',review_id:rid,params:sent,base_revision:W.T.revision});if(x.status!==409)delete RV.csave[rid];if(x.ok){const now=RV.cdraft[rid]?JSON.stringify(RV.cdraft[rid]):'';/* 저장하는 동안 새로 입력한 값은 지우지 않는다 */ if(now===snap||!now){delete RV.cdraft[rid];rvDraftPush(rid,'cond','').then(ok=>{if(!ok){RV.err[rid]='조건은 저장했지만 임시 저장본을 지우지 못했습니다. 입력한 값은 그대로입니다.';paintRev()}});RV.note[rid]='조건을 저장했습니다. 계산은 시작하지 않았습니다.'}else{RV.note[rid]='조건을 저장했습니다. 저장하는 동안 새로 입력한 값은 저장하지 않은 변경으로 남아 있습니다.';if(((x.j||{}).conditions||{}).rev!=null)RV.cbase[rid]=x.j.conditions.rev;rvDraftLater(rid,'cond',RV.cdraft[rid])}}else{RV.err[rid]=x.j.error||'조건을 저장하지 못했습니다. 입력한 값은 화면에 그대로 남아 있습니다.';if(x.status!==409&&RV.cdraft[rid])rvDraftLater(rid,'cond',RV.cdraft[rid])}if(x.status===409){const got=await reloadSure();delete RV.busy[rid];if(W.dead)return;{const now=RV.cdraft[rid]?JSON.stringify(RV.cdraft[rid]):'';if(!now||now===snap)RV.cdraft[rid]=mine0}   /* 응답을 기다리는 동안 새로 입력한 값은 그대로 둔다 */
  rcSet(rid,mine0);delete RV.csave[rid];RV.err[rid]='';if(got)delete RV.cmsg[rid];else RV.cmsg[rid]='최신 서버 값을 조회하지 못했습니다. 위의 서버 값은 이전에 본 값일 수 있습니다. 현재 입력은 그대로입니다.';RV.tab[rid]='cond';RV.sig[rid]='';RV.sig._m='';paintRev();paintMobileDetail();if(kf)rcFocus(rid,'ccmine',dock);/* 키보드로 저장했다가 거절되면 고를 버튼에서 이어간다. 그 사이 사용자가 옮긴 포커스는 건드리지 않는다 */return}await reload();delete RV.busy[rid];if(kf)rcFocus(rid,'savecond',dock);return}
 if(act==='calc'){if(RV.cconf[rid]){RV.err[rid]='저장하지 못한 조건이 있습니다. 조건 탭에서 먼저 고른 뒤 계산하세요.';RV.sig[rid]='';paintRev();paintMobileDetail();return}const snap=JSON.stringify(rvCondVals({review_id:rid}));const x=await rpost({action:'review_calc',review_id:rid,request_id:'rc-'+Date.now().toString(36)+(++RV.seq),params:rvCond(host)});if(!x.ok)RV.err[rid]=x.j.error||'계산을 시작하지 못했습니다';else{const now=RV.cdraft[rid]?JSON.stringify(RV.cdraft[rid]):'';if(now===snap||!now){delete RV.cdraft[rid];rvDraftPush(rid,'cond','')}}await reload();return}
 if(act==='cancel'){const run=rvRuns(r).filter(x=>x.state==='running').pop();if(run)await rpost({action:'review_cancel',run_id:run.run_id});await reload();return}
 if(act==='show'){showResult(t.dataset.res);return}
 if(act==='send'){const ta=host.querySelector('textarea.grin'),text=ta.value.trim();if(!text)return;const reqid='rq-'+Date.now().toString(36)+(++RV.seq);ta.value='';setDraft(rid,'');clearTimeout(RV.dtimer[dk(rid,'chat')]);rvDraftPush(rid,'chat','');RV.hold[rid]=(RV.hold[rid]||0)+1;
  const pr=rpost({action:'review_chat',review_id:rid,text,request_id:reqid});setTimeout(()=>reload(),250);const x=await pr;RV.hold[rid]=Math.max(0,(RV.hold[rid]||1)-1);if(!x.ok)RV.err[rid]=x.j.error||'보내지 못했습니다';await reload();return}
 if(act==='addhyp'){const claim=g(host,'hclaim').trim();if(!claim)return;const x=await rpost({action:'review_hyp',op:'add',review_id:rid,claim,test:g(host,'htest')});if(!x.ok)RV.err[rid]=x.j.error||'';await reload();return}
 if(act==='addev'){const hy=t.closest('[data-hyp]');const kind=g(hy,'ekind'),x=await rpost({action:'review_hyp',op:'evidence',review_id:rid,hyp_id:hy.dataset.hyp,role:g(hy,'erole'),kind,text:g(hy,'etext'),result_id:g(hy,'eres')});if(!x.ok)RV.err[rid]=x.j.error||'';await reload();return}}
async function rvLayout(panels,active,optimistic=true){
 if(W.T&&optimistic){const L=W.T.layout=W.T.layout||{panels:{},active:null,rev:0};for(const k in panels)L.panels[k]=Object.assign(L.panels[k]||{},panels[k]);if(active!=null)L.active=active||null}
 const body={action:'review_layout',panels};if(active!=null)body.active=active;
 const seq=RV.lseq=(RV.lseq||0)+1;
 // 크기 조절·이동·배치를 연달아 해도 서버가 사용자 동작 순서대로 받는다.
 const save=(RV.layoutSave||Promise.resolve()).catch(()=>{}).then(()=>rpost(body));
 RV.layoutSave=save;
 RV.lpend=(RV.lpend||0)+1;let result;try{result=await save}finally{RV.lpend--}
 if(result.ok&&W.T&&seq===RV.lseq)W.T.layout=result.j.layout;
 return result
}
function rvSavePlacement(panels,active){
 rvListError('');
 const failed=()=>rvListError('창 배치를 저장하지 못했습니다. 화면의 배치는 유지됩니다. 다시 조절해 저장하세요.');
 return rvLayout(panels,active).then(result=>{if(!result.ok)failed()},failed)
}
const rvClamp=(value,min,max)=>Math.max(Math.min(min,max),Math.min(value,max));
function rvPlace(w,rid,layout=rvLay().panels[rid]||{}){
 const scene=$('gscene'),sw=scene.clientWidth,sh=scene.clientHeight;
 const sized=w.dataset.collapsed!=='true'&&Number.isFinite(layout.width)&&Number.isFinite(layout.height);
 w.dataset.sized=String(sized);
 w.style.width=sized?rvClamp(layout.width*sw,Math.min(230,sw*.46),Math.max(0,sw-4))+'px':'';
 w.style.height=sized?rvClamp(layout.height*sh,150,Math.max(0,sh-4))+'px':'';
 w.style.left=rvClamp((layout.x??.05)*sw,0,Math.max(0,sw-w.offsetWidth-4))+'px';
 w.style.top=rvClamp((layout.y??.06)*sh,0,Math.max(0,sh-w.offsetHeight-4))+'px';
}
function rvBindResize(w,rid){
 const handle=w.querySelector('.grresize'),scene=$('gscene');
 let drag=null;
 function resize(width,height){
  const sw=scene.clientWidth,sh=scene.clientHeight;
  const x=w.offsetLeft,y=w.offsetTop;
  const nextWidth=rvClamp(width,Math.min(230,sw*.46),Math.max(0,sw-x-4));
  const nextHeight=rvClamp(height,150,Math.max(0,sh-y-4));
  w.dataset.sized='true';
  w.style.width=nextWidth+'px';w.style.height=nextHeight+'px';
  return {width:nextWidth/sw,height:nextHeight/sh}
 }
 handle.addEventListener('pointerdown',event=>{
  if(event.button!==0)return;
  RV.drag=w;
  drag={id:event.pointerId,x:event.clientX,y:event.clientY,width:w.offsetWidth,height:w.offsetHeight};
  handle.setPointerCapture(event.pointerId);
 });
 handle.addEventListener('pointermove',event=>{
  if(drag?.id!==event.pointerId)return;
  const dx=event.clientX-drag.x,dy=event.clientY-drag.y;
  if(dx||dy||drag.size)drag.size=resize(drag.width+dx,drag.height+dy);
 });
 function finish(event,save){
  if(drag?.id!==event.pointerId)return;
  const size=drag.size;
  drag=null;RV.drag=null;
  if(save&&size){rvSavePlacement({[rid]:size},rid);rvMarkActive()}
  else rvPlace(w,rid);
 }
 handle.addEventListener('pointerup',event=>finish(event,true));
 handle.addEventListener('pointercancel',event=>finish(event,false));
 handle.addEventListener('lostpointercapture',event=>finish(event,false));
 handle.addEventListener('keydown',event=>{
  const step={ArrowLeft:[-16,0],ArrowRight:[16,0],ArrowUp:[0,-16],ArrowDown:[0,16]}[event.key];
  if(!step)return;
  event.preventDefault();
  const size=resize(w.offsetWidth+step[0],w.offsetHeight+step[1]);
  rvSavePlacement({[rid]:size},rid);
  rvMarkActive();
 });
}
function rvMakeWin(r){const w=document.createElement('section');w.className='grw';w.dataset.review=r.review_id;w.setAttribute('role','dialog');w.setAttribute('aria-label','검토 '+r.badge);
 w.innerHTML='<header class="grwh" tabindex="0" role="group" aria-label="검토 '+esc(r.badge)+' 창 위치: 끌거나 화살표 키로 옮깁니다"><span class="grb"></span><b class="grname"></b><span class="grstate"></span><button type="button" data-act="collapse" aria-label="창 접기·펴기"></button><button type="button" data-act="dock" aria-label="오른쪽 고정 영역으로 이동" title="오른쪽으로 이동">⇥</button><button type="button" data-act="close" aria-label="창 닫기(자료·계산은 그대로 보존)">✕</button></header><div class="grbody"></div><button type="button" class="grresize" aria-label="검토 '+esc(r.badge)+' 창 크기 조절. 끌거나 화살표 키를 사용하세요." title="창 크기 조절">◢</button>';
 w.addEventListener('pointerdown',ev=>{if(ev.target.closest('button[data-act=collapse],.grresize'))return;/* 버튼을 누르는 동안 창 크기가 바뀌지 않게 클릭 처리에 맡긴다 */if(rvLay().active!==r.review_id){rvLayout({}, r.review_id);rvMarkActive()}},true);
 const hd=w.querySelector('.grwh');let d=null;
 hd.addEventListener('pointerdown',e=>{if(e.button!==0||e.target.closest('button'))return;RV.drag=w;d={id:e.pointerId,x:e.clientX-w.offsetLeft,y:e.clientY-w.offsetTop};hd.setPointerCapture(e.pointerId)});
 hd.addEventListener('pointermove',e=>{if(d?.id!==e.pointerId)return;const sc=$('gscene');w.style.left=rvClamp(e.clientX-d.x,0,Math.max(0,sc.clientWidth-w.offsetWidth-4))+'px';w.style.top=rvClamp(e.clientY-d.y,0,Math.max(0,sc.clientHeight-w.offsetHeight-4))+'px'});
 hd.addEventListener('pointerup',e=>{if(d?.id!==e.pointerId)return;d=null;RV.drag=null;const sc=$('gscene');rvSavePlacement({[r.review_id]:{x:w.offsetLeft/sc.clientWidth,y:w.offsetTop/sc.clientHeight}},r.review_id)});
 const cancel=e=>{if(d?.id!==e.pointerId)return;d=null;RV.drag=null;rvPlace(w,r.review_id)};
 hd.addEventListener('pointercancel',cancel);hd.addEventListener('lostpointercapture',cancel);
 hd.addEventListener('keydown',e=>{const st={ArrowLeft:[-.02,0],ArrowRight:[.02,0],ArrowUp:[0,-.02],ArrowDown:[0,.02]}[e.key];if(!st)return;e.preventDefault();const L=rvLay().panels[r.review_id]||{x:.05,y:.06};const x=Math.max(0,Math.min(.9,L.x+st[0])),y=Math.max(0,Math.min(.9,L.y+st[1]));rvSavePlacement({[r.review_id]:{x,y}},r.review_id);rvMarkActive();rvPlace(w,r.review_id)});
 rvBindResize(w,r.review_id);
 rvBind(w,r.review_id);return w}
function rvBind(host,ridOf){const RID=()=>typeof ridOf==='function'?ridOf():ridOf;host.addEventListener('click',ev=>{const b=ev.target.closest('button[data-act]');if(!b)return;const rid=RID(),a=b.dataset.act;
  if(a==='collapse'){const c=!rvCollapsed(rid);rvLayout({[rid]:{collapsed:c}},rid).then(()=>paintRev());paintRev();return}
  if(a==='close'){rvLayout({[rid]:{open:false}}).then(()=>paintRev());paintRev();return}
  if(a==='float'||a==='dock'){const fl=a==='float';const bad=()=>{rvListError('표시 방식을 저장하지 못했습니다(화면에는 선택이 유지됩니다). 같은 버튼을 다시 눌러 저장을 재시도하세요.');paintRev();paintMobileDetail()};rvLayout({[rid]:fl?{floating:true,open:true}:{floating:false}},rid).then(x=>{if(x&&!x.ok)bad();else{paintRev();paintMobileDetail()}}).catch(bad);RV.sig[rid]='';RV.sig._m='';paintRev();paintMobileDetail();return}
  if(a==='draftcmp'){const key=dk(rid,b.dataset.kind);RV.dcmp=RV.dcmp||{};RV.dcmp[key]=!RV.dcmp[key];RV.sig[rid]='';RV.sig._m='';paintRev();paintMobileDetail();return}
  if(a==='draftlocal'||a==='draftserver'){const kind=b.dataset.kind,key=dk(rid,kind),cf=RV.dconf[key];if(!cf||cf.pending)return;
   /* '내 내용으로 저장'은 서버가 저장을 확인한 뒤에 안내를 닫는다: 먼저 닫으면 아직 저장되지 않았는데 끝난 것처럼 보인다. 실패하면 안내가 남아 다시 고를 수 있다 */
   if(a==='draftlocal'){const again=()=>{rvDraftPaint(rid);RV.sig[rid]='';RV.sig._m='';paintRev();paintMobileDetail()};cf.pending=1;again();
    rvDraftPush(rid,kind,kind==='chat'?getDraft(rid):RV.cdraft[rid],cf.server.rev).then(ok=>{if(RV.dconf[key]===cf){if(ok)delete RV.dconf[key];else{delete cf.pending;RV.dstate[key]='conflict'}}again()});return}
   delete RV.dconf[key];
   {RV.drev[key]=cf.server.rev;if(kind==='chat')setDraft(rid,cf.server.value||'');else RV.cdraft[rid]=cf.server.value;RV.dstate[key]='server'}
   rvDraftPaint(rid);RV.sig[rid]='';RV.sig._m='';paintRev();paintMobileDetail();return}
  if(a==='tab'){RV.tab[rid]=b.dataset.tab;host.querySelectorAll('.grpane').forEach(n=>{n.hidden=n.dataset.tab!==b.dataset.tab});host.querySelectorAll('[data-act=tab]').forEach(n=>n.setAttribute('aria-selected',String(n.dataset.tab===b.dataset.tab)));RV.sig[rid]=rvSig(rvById(rid));return}
  rvAct(host,rid,a,b)});
 host.addEventListener('change',async ev=>{const n=ev.target,rid=RID();if(!n.dataset||!rid)return;if(n.dataset.k==='hstatus'){const hy=n.closest('[data-hyp]');const x=await rpost({action:'review_hyp',op:'status',review_id:rid,hyp_id:hy.dataset.hyp,status:n.value});if(!x.ok)RV.err[rid]=x.j.error||'';await reload();return}
  if(['mat','E','nu','load','face'].includes(n.dataset.k)){if(!RV.cdraft[rid])RV.cbase[rid]=rcCondRev(rid);RV.cdraft[rid]=(()=>{const g=k=>{const q=host.querySelector('[data-k="'+k+'"]');return q?q.value:''};return{mat:g('mat'),E:g('E'),nu:g('nu'),load:g('load'),face:g('face')||'edge.x1'}})();rvDraftLater(rid,'cond',RV.cdraft[rid]);
   /* 충돌 카드가 떠 있을 때 숫자칸의 change는 카드의 '현재 입력' 줄만 제자리에서 고친다. 여기서 패널을 통째로 다시 그리면, 입력칸에 포커스를 둔 채 카드 버튼을 마우스로 누를 때
      (mousedown → 입력칸 change → 다시 그림 → 누르던 버튼이 사라짐) 첫 클릭이 사라진다. 재질 선택은 입력칸 구성이 바뀌므로 다시 그린다. */
   if(n.dataset.k==='mat'){const r=rvById(rid);if(r){RV.sig[rid]='';RV.sig._m='';paintRev();if(RV.cconf[rid])paintMobileDetail()}}
   else if(RV.cconf[rid]){document.querySelectorAll('.grcconf').forEach(cd=>{const h=cd.closest('[data-review]'),own=h?h.dataset.review===rid:host.contains(cd);const row=own&&cd.querySelectorAll('.grcrow')[1];if(row&&row.children[1])row.children[1].textContent=condDesc(RV.cdraft[rid])})}}});
 host.addEventListener('input',ev=>{const n=ev.target,rid=RID();if(!rid)return;if(n.dataset&&n.dataset.k==='chat'){setDraft(rid,n.value);rvDraftLater(rid,'chat',n.value)}if(n.dataset&&['load','E','nu'].includes(n.dataset.k)){const g=k=>{const q=host.querySelector('[data-k="'+k+'"]');return q?q.value:''};if(!RV.cdraft[rid])RV.cbase[rid]=rcCondRev(rid);RV.cdraft[rid]={mat:g('mat'),E:g('E'),nu:g('nu'),load:g('load'),face:g('face')||'edge.x1'};rvDraftLater(rid,'cond',RV.cdraft[rid])}});
 host.addEventListener('keydown',ev=>{if(ev.key==='Enter'&&!ev.shiftKey&&!ev.isComposing&&ev.target.dataset&&ev.target.dataset.k==='chat'){ev.preventDefault();rvAct(host,RID(),'send',ev.target)}})}
function paintActiveLine(){const el=document.getElementById('gactive');if(!el||!W.T)return;const a=(W.T.layout||{}).active,r=(W.T.reviews||[]).find(v=>v.review_id===a);
 el.dataset.state=!r?'none':(r.valid?'active':'broken');
 el.innerHTML=r?'활성 검토 <b>'+esc(r.badge)+'</b> · 고정된 부위 <b>'+esc(r.selection.part_name)+'</b>'+(r.valid?'':' · <span style="color:#b3261e">부위를 다시 연결해야 합니다(가까운 면에 자동으로 잇지 않습니다)</span>')+'<br>검토의 고정 부위는 장면에서 다른 곳을 눌러도, 카메라를 돌려도 바뀌지 않습니다.':'활성 검토 없음 — 부위를 고른 뒤 [이 부위 검토하기]로 만듭니다.'}
function rvMarkActive(){
 paintActiveLine();
 const active=rvLay().active;
 for(const w of document.querySelectorAll('.grw')){
  const rid=w.dataset.review,collapsed=rvCollapsed(rid),on=String(rid===active),col=String(collapsed);
  const changed=w.dataset.active!==on||w.dataset.collapsed!==col;
  w.dataset.active=on;w.dataset.collapsed=col;
  const button=w.querySelector('[data-act=collapse]');
  button.textContent=collapsed?'▢':'▁';button.title=collapsed?'펼치기':'접기';
  if(changed&&RV.drag!==w)rvPlace(w,rid);
 }
 for(const c of document.querySelectorAll('.grchip'))c.setAttribute('aria-pressed',String(c.dataset.review===active));
}
function paintWins(){const layer=$('grevlayer');if(!layer)return;const L=rvList(),lay=rvLay(),on=!rvNarrow();
 for(const w of [...layer.children])if(!on||!L.some(r=>r.review_id===w.dataset.review&&rvFloat(r.review_id)&&(lay.panels[r.review_id]||{open:true}).open!==false)){w.remove();delete RV.sig[w.dataset.review]}
 if(!on)return;
 for(const r of L){const p=lay.panels[r.review_id]||{open:true};if(p.open===false||!rvFloat(r.review_id))continue;let w=layer.querySelector('[data-review="'+r.review_id+'"]');const fresh=!w;if(fresh){w=rvMakeWin(r);layer.appendChild(w)}
  w.dataset.active=String(lay.active===r.review_id);
  w.querySelector('.grb').textContent=r.badge;w.querySelector('.grb').style.background=rvCol(r);w.style.borderColor=rvCol(r);w.querySelector('.grname').textContent=r.name;
  const runs=rvRuns(r),last=runs[runs.length-1];w.querySelector('.grstate').textContent=(RV.hold[r.review_id]?'답 대기 · ':'')+(last&&(last.state==='running'||last.state==='cancel_requested')?(RUNL[last.state]):'');
  const col=rvCollapsed(r.review_id);w.dataset.collapsed=String(col);w.querySelector('[data-act=collapse]').textContent=col?'▢':'▁';w.querySelector('[data-act=collapse]').title=col?'펼치기':'접기';
  const s=rvSig(r);if(RV.sig[r.review_id]!==s||fresh){RV.sig[r.review_id]=s;rvRender(w,r)}
  if(RV.drag!==w)rvPlace(w,r.review_id)}
 rvMarkActive()}
function paintMobileDetail(){const host=$('grevdetail');if(!host)return;const clear=()=>{host.dataset.review='';host.querySelector('.grbody').innerHTML='';host.querySelector('.grdockbar').hidden=true;RV.sig._m=''};
 const L=rvList(),r=rvById(rvLay().active)||L[0];if(!r){clear();return}
 if(host.dataset.review!==r.review_id){host.dataset.review=r.review_id;RV.sig._m='';RV.nav=(RV.nav||0)+1}   /* nav: 상세 영역이 다른 검토로 바뀐 횟수. 기다리던 응답이 그 뒤에 오면 반영하지 않는다 */
 const bar=host.querySelector('.grdockbar');bar.hidden=false;$('grdocktitle').textContent='검토 '+r.badge+' · '+r.selection.part_name;$('grfloat').hidden=rvNarrow();
 const fl=rvFloat(r.review_id),s=rvSig(r)+(fl?'|float':'|dock');
 if(RV.sig._m!==s){RV.sig._m=s;if(fl){host.querySelector('.grbody').innerHTML='<div class="grdocknote">이 검토는 장면 위 창에서 편집 중입니다. 같은 검토의 입력란을 두 곳에 두지 않습니다.<button type="button" data-act="dock">오른쪽으로 이동</button></div>';$('grfloat').hidden=true}else rvRender(host,r)}}
function rvListError(msg){RV.listError=msg||'';const e=$('greverror');if(e){e.textContent=RV.listError;e.hidden=!RV.listError;if(RV.listError&&rvNarrow())e.scrollIntoView({block:'center'})}}
async function rvCreate(body){rvListError('');try{const x=await rpost(body);if(!x.ok){rvListError(x.j.error||'검토를 만들지 못했습니다. 다시 시도하세요.');return}if(rvNarrow())$('gws').dataset.aux='rev';await reload()}catch(e){rvListError('검토 생성 결과를 확인하지 못했습니다. 연결과 검토 목록을 확인하세요.')}}
async function rvArrange(){
 /* 기존 저장 위치를 자동 변경하지 않는다. 사용자가 누른 경우 x/y만 정리하고 나머지 상태는 유지한다. */
 rvListError('');const panels={};rvList().filter(r=>rvFloat(r.review_id)).forEach((r,n)=>{panels[r.review_id]={x:.01+.325*(n%3),y:.15+.06*(Math.floor(n/3)%3)}});
 const b=$('grevarrange');if(b)b.disabled=true;
 try{const x=await rvLayout(panels,null,false);if(!x.ok)rvListError(x.j.error||'창 위치를 저장하지 못했습니다.');paintRev()}
 catch(e){rvListError('창 위치 저장 결과를 확인하지 못했습니다. 다시 열어 확인하세요.');paintRev()}
 finally{const b=$('grevarrange');if(b)b.disabled=false}
}
function rvSideBySide(a,b){
 const tile=x=>({x,y:.16,width:.47,height:.60,open:true,collapsed:false,floating:true});
 rvSavePlacement({[a]:tile(.02),[b]:tile(.51)},rvLay().active||a);
 paintRev();
}
function paintRev(){const T=W.T;if(!T||!$('grevbody'))return;rvDraftReconcile();const L=rvList(),lay=rvLay(),p=W.sel==null?null:part(W.sel),pt=RV.lastHit&&String(RV.lastHit.part)===String(W.sel);
 const a=L.find(r=>r.badge==='A'),b=L.find(r=>r.badge==='B');
 $('grevbody').innerHTML='<div class="row"><button type="button" id="grevnew"'+(p?'':' disabled')+'>'+(p?esc(pt?'이 지점 검토하기':'이 부위 검토하기'):'부위를 먼저 고르세요')+'</button>'+(!rvNarrow()&&L.some(r=>rvFloat(r.review_id))?'<button type="button" id="grevarrange" title="떠 있는 창의 위치만 정리합니다. 질문·조건과 열림·접힘 상태는 유지합니다.">창 위치 정리</button>':'')+(!rvNarrow()&&a&&b?'<button type="button" id="grevside">A·B 나란히 배치</button>':'')+'</div><div id="greverror" class="gunsup" role="alert"'+(RV.listError?'':' hidden')+'>'+esc(RV.listError||'')+'</div><details class="grhelp" id="grevhint"><summary>검토할 수 있는 범위와 한계</summary><div class="note">부품·면·면 위의 점을 검토할 수 있습니다(모서리·영역은 아직 지원하지 않습니다). 검토를 만들어도 계산은 시작하지 않으며, 만든 검토의 부위는 다른 곳을 눌러도 바뀌지 않습니다. 구멍 판 계산은 판 전체를 대상으로 하므로 결과의 최대 응력은 선택한 지점의 값이 아닙니다.</div></details>'
  +'<ul class="grlist" id="grlist">'+(L.map(r=>{const o=(lay.panels[r.review_id]||{open:true}).open!==false;return '<li data-review="'+esc(r.review_id)+'"><button type="button" class="grchip" data-review="'+esc(r.review_id)+'" aria-pressed="'+(lay.active===r.review_id)+'" style="border-color:'+rvCol(r)+'"><b style="color:'+rvCol(r)+'">'+esc(r.badge)+'</b> '+esc(r.name)+' <span class="note">'+esc(r.selection.part_name)+(rvFloat(r.review_id)?(o?' · 창':' · 창 닫힘'):'')+(r.valid?'':' · 재연결 필요')+'</span></button>'+(rvFloat(r.review_id)?'<button type="button" class="grtog" data-review="'+esc(r.review_id)+'" aria-label="'+esc(r.badge)+' 창 '+(o?'닫기':'열기')+'">'+(o?'창 닫기':'창 열기')+'</button>':'')+'<button type="button" class="grfork" data-review="'+esc(r.review_id)+'" aria-label="'+esc(r.badge)+' 위치·조건으로 대안 검토 만들기">대안 검토 만들기</button></li>'}).join('')||'<li class="note">부위를 선택해 질문과 조건을 따로 정리할 수 있습니다. 3D에서 부위를 누른 뒤 ‘이 부위 검토하기’를 누르세요.</li>')+'</ul>';
 const nb=$('grevnew');if(nb)nb.onclick=async()=>{const body={action:'review_create',part_id:W.sel};if(pt)body.point=RV.lastHit.cad;await rvCreate(body)};
 const arrange=$('grevarrange');if(arrange)arrange.onclick=rvArrange;
 const side=$('grevside');if(side)side.onclick=()=>rvSideBySide(a.review_id,b.review_id);
 for(const b of $('grevbody').querySelectorAll('.grchip'))b.onclick=()=>{const r=rvById(b.dataset.review),o=(lay.panels[r.review_id]||{open:true}).open!==false;const p=rvLayout(o||rvNarrow()?{}:{[r.review_id]:{open:true}},r.review_id);paintMobileDetail();/* 390px·PC 고정: 서버 응답을 기다리지 않고 선택한 검토를 바로 보인다(느린 응답 동안 다른 검토에 입력되는 것을 막는다) */return p.then(()=>paintRev())};
 for(const b of $('grevbody').querySelectorAll('.grtog'))b.onclick=async()=>{const id=b.dataset.review,o=(rvLay().panels[id]||{open:true}).open!==false;await rvLayout({[id]:{open:!o}});paintRev()};
 for(const b of $('grevbody').querySelectorAll('.grfork'))b.onclick=async()=>{const r=rvById(b.dataset.review);await rvCreate({action:'review_create',part_id:r.selection.part_id,parent_id:r.review_id})};
 paintWins();paintMobileDetail();rvMarkActive();
 const busy=(T.runs||[]).some(x=>x.review_id&&(x.state==='running'||x.state==='cancel_requested'));if(busy&&!RV.timer)RV.timer=setInterval(()=>reload(),1500);else if(!busy&&RV.timer){clearInterval(RV.timer);RV.timer=0}}
const rvCent={};
function rvAnchor(r){const s=r.selection;if(s.anchor)return mapP(s.anchor.cad_xyz);const k=s.part_id;if(!rvCent[k]){const a=(W.T.mesh||{})[String(k)]||[];let n=0,c=[0,0,0];for(let i=0;i+2<a.length;i+=3){c[0]+=a[i];c[1]+=a[i+1];c[2]+=a[i+2];n++}rvCent[k]=n?mapP(c.map(v=>v/n)):null}return rvCent[k]}
function rvLines(){const svg=$('grevlines'),V=W.V;if(!svg||!V||!V.ok||!W.T||rvNarrow()){if(svg&&svg.innerHTML)svg.innerHTML='';return}
 const sc=$('gscene'),W0=V.cv.clientWidth,H0=V.cv.clientHeight,m=V.vp(),lay=rvLay();let out='';
 for(const r of rvList()){const p=lay.panels[r.review_id]||{open:true};if(p.open===false&&rvFloat(r.review_id))continue;const w=document.querySelector('.grw[data-review="'+r.review_id+'"]'),a=rvAnchor(r);if(!a)continue;
  const cx=m[0]*a[0]+m[4]*a[1]+m[8]*a[2]+m[12],cy=m[1]*a[0]+m[5]*a[1]+m[9]*a[2]+m[13],cw=m[3]*a[0]+m[7]*a[1]+m[11]*a[2]+m[15];if(!(cw>0))continue;
  const x=(cx/cw+1)/2*W0,y=(1-cy/cw)/2*H0;const c=rvCol(r),on=lay.active===r.review_id;let ln='';if(w){const wx=w.offsetLeft,wy=w.offsetTop,ww=w.offsetWidth,wh=w.offsetHeight,sx=Math.max(wx,Math.min(x,wx+ww)),sy=Math.max(wy,Math.min(y,wy+Math.min(wh,34)));ln='<line x1="'+sx.toFixed(1)+'" y1="'+sy.toFixed(1)+'" x2="'+x.toFixed(1)+'" y2="'+y.toFixed(1)+'" stroke="'+c+'" stroke-width="'+(on?2.5:1.5)+'" stroke-dasharray="'+(r.valid?'':'4 3')+'"/>'}
  out+='<g data-review="'+r.review_id+'">'+ln+'<circle cx="'+x.toFixed(1)+'" cy="'+y.toFixed(1)+'" r="9" fill="'+c+'" stroke="#fff" stroke-width="2"/><text x="'+x.toFixed(1)+'" y="'+(y+4).toFixed(1)+'" text-anchor="middle" font-size="11" font-weight="700" fill="#fff">'+esc(r.badge)+'</text></g>'}
 if(out!==RV.lines){RV.lines=out;svg.innerHTML=out}}
function rvLoop(){try{rvLines()}catch(e){}requestAnimationFrame(rvLoop)}
async function workspace(){document.body.dataset.mode='gen';$('gws').hidden=false;{let s0=await scopeNow();while(s0.unknown){holdNote(true);await new Promise(r=>{const t=setTimeout(r,3000),b=document.getElementById('gholdretry');if(b)b.onclick=()=>{clearTimeout(t);r()}});s0=await scopeNow()}
  holdNote(false);if(s0.gone){lockOut('expired');return}W.scope=s0.scope||null}scopeWatch();   /* 계정을 확인하기 전에는 대상을 읽지 않는다. 404는 계정 범위를 주지 않는 실행이다 */
 const sv0=loadView(),startChat=sv0?sv0.welcome===true:Q.get('focus')==='chat';
 W.welcome=startChat;
 $('gws').dataset.aux=startChat?'chat':(sv0&&sv0.aux)||(matchMedia('(max-width:1000px)').matches?'tree':'none');
 const j=await fetch(api('/api/target?id='+encodeURIComponent(TID)+keep())).then(r=>r.json().then(x=>({ok:r.ok,x})));
 if(!j.ok){$('gwho').innerHTML='<b>대상을 열지 못했습니다</b><div class="note">'+esc(j.x.error||'')+'</div><a href="'+location.pathname+'">시작 화면으로</a>';
  /* 열지 못한 대상(없음·내 것이 아님)에는 입력·버튼을 남기지 않는다: 보낼 곳이 없는 대화·메모·조건 입력을 막는다(서버 권한 판정과는 별개의 화면 상태) */
  $('gws').dataset.notarget='1';for(const e of $('gws').querySelectorAll('input,textarea,select,button'))e.disabled=true;return}
 W.T=j.x;initForm();const V=new window.PhysViewer($('gcv'),{onPick:h=>pick(h)});W.V=V;
 if(V.ok&&W.T.parts.length){const m=build(W.T,false);W.mesh=m;V.setMeshes([m]);const bb=bboxOf(m);V.fit(bb);V.floorY=bb[1]-Math.max(2,(bb[4]-bb[1])*0.02)}
 else if(!W.T.parts.length){$('gcv').style.background='#eef3f8'}
 $('gform').onsubmit=async ev=>{ev.preventDefault();const t=$('gin').value.trim();if(!t)return;$('gsend').disabled=true;const r=await jpost({action:'chat',id:TID,part_id:W.sel,text:t,base_revision:W.T.revision});$('gsend').disabled=false;if(r.ok)$('gin').value='';await after(r)};
 $('gin').onkeydown=ev=>{if(ev.key==='Enter'&&!ev.shiftKey&&!ev.isComposing){ev.preventDefault();$('gform').requestSubmit()}};
 $('gnote').onclick=async()=>{const t=$('gin').value.trim();if(!t||W.sel==null)return;const r=await jpost({action:'note',id:TID,part_id:W.sel,text:t,base_revision:W.T.revision});if(r.ok)$('gin').value='';await after(r)};
 $('gworkdetails').onclick=()=>{W.welcome=false;paint();saveView();$('gin').focus()};
 for(const b of $('gexamples').querySelectorAll('button'))b.onclick=()=>{const input=$('gin');if(!input.value.trim())input.value=b.textContent;input.focus()};
 for(const b of $('gseg').querySelectorAll('button'))b.onclick=()=>{const a=$('gws').dataset.aux===b.dataset.aux?'none':b.dataset.aux;$('gws').dataset.aux=a;paint();saveView()};
 {const bx=$('gbox');let d=null;bx.addEventListener('pointerdown',e=>{d={x:e.clientX-bx.offsetLeft,y:e.clientY-bx.offsetTop};bx.setPointerCapture(e.pointerId)});bx.addEventListener('pointermove',e=>{if(!d)return;bx.style.left=Math.max(0,e.clientX-d.x)+'px';bx.style.top=Math.max(0,e.clientY-d.y)+'px'});bx.addEventListener('pointerup',()=>{d=null;saveView()})}
 /* 복원: 선택 부위·카메라·선택 상자 위치(열린 보조창은 위에서) */
 if(sv0){if(sv0.sel!=null&&part(sv0.sel))W.sel=Number(sv0.sel);if(sv0.cam&&V.ok){Object.assign(V.cam,sv0.cam);V.dirty=true}if(sv0.box){const bx=$('gbox');bx.style.left=sv0.box.l;bx.style.top=sv0.box.t}if(W.sel!=null&&V.ok)V.selPart=W.sel}
 rvBind($('grevdetail'),()=>$('grevdetail').dataset.review);rvLoop();matchMedia('(max-width:1000px)').addEventListener('change',()=>{RV.sig={};paintRev()});
 new ResizeObserver(()=>{if(!rvNarrow())for(const w of $('grevlayer').children)if(RV.drag!==w)rvPlace(w,w.dataset.review)}).observe($('gscene'));
 const arr=await arrival();
 if(!W.show&&sv0&&sv0.show&&runById(sv0.show))W.show=sv0.show;
 if(!W.show){const c=curRun();if(c&&!Q.get('noresult'))W.show=c.result_id}
 condRestore();paint();if(W.show)await showResult(W.show);
 if(startChat)$('gin').focus();
 setInterval(()=>{if(W.V&&W.V.cam){const k=JSON.stringify(W.V.cam);if(k!==W.camK){W.camK=k;saveView()}}},600);
 window.__gen={W,select,reload,showResult,RV,paint};}
addEventListener('DOMContentLoaded',()=>{if(TID)workspace();else if(ENTRY)entry()});
window.__genEntry=ENTRY;
})();
"""
