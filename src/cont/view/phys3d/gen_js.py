"""Physics 범용 작업 공간 화면: 진입 선택(새 작업·CAD 가져오기·기존 작업·예제)과 공통 본문(대상 트리·큰 장면·선택 위치의 조건·대화·근거·실행 이력).

- 기본 진입은 어떤 대상도 열지 않는다. 보 해석은 '예제'를 골랐을 때(?example=beam) 기존 화면 그대로 열린다.
- 계산 엔진이 없는 대상은 열기·부위 선택·대화·재료 연결·메모·저장이 되고, 계산만 '계산 미지원'으로 막힌다. 보 모델로 바꿔 계산하지 않는다.
- 이 화면은 물리 수치를 만들지 않는다. 표시하는 수치는 서버가 형상에서 잰 값(크기·면적·부피)이다.
"""

GEN_CSS = r"""
body[data-mode=entry] .main,body[data-mode=gen] .main,body[data-mode=entry] #cases,body[data-mode=gen] #cases,body[data-mode] #addchips,body[data-mode=entry] #shot,body[data-mode=gen] #shot{display:none!important}
body:not([data-mode]) #gentry,body:not([data-mode]) #gws{display:none}
#gentry{padding:18px;display:grid;gap:14px;max-width:980px;margin:0 auto}#gentry h2{margin:0;font-size:18px}
#entrygrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}
.ent{border:1px solid var(--line);border-radius:12px;background:#fff;padding:12px;display:grid;gap:8px;align-content:start}.ent h3{margin:0;font-size:15px}.ent button,.ent input,.ent label.btn{min-height:44px}.ent .note{margin:0}
label.btn{display:inline-flex;align-items:center;justify-content:center;border:1px solid var(--teal);color:var(--teal);border-radius:8px;padding:0 12px;cursor:pointer;background:#fff}
#oldlist{list-style:none;margin:0;padding:0;display:grid;gap:6px}#oldlist button{width:100%;text-align:left;min-height:44px}
#gws{display:grid;grid-template-columns:230px minmax(0,1fr) 340px;gap:10px;padding:10px;height:calc(100vh - 66px);min-height:520px}
#gws .gcol{min-height:0;overflow:auto;display:grid;gap:10px;align-content:start}
#gscene{position:relative;min-height:0;border:1px solid var(--line);border-radius:12px;overflow:hidden;background:#e9eef3}#gcv{width:100%;height:100%;display:block;touch-action:none}
#gbox{position:absolute;left:12px;top:12px;z-index:3;background:#fff;border:1px solid var(--teal);border-radius:10px;padding:6px 10px;font-size:12.5px;max-width:260px;cursor:grab;box-shadow:0 4px 14px rgba(24,44,64,.18);touch-action:none}#gbox b{display:block}
#gws .tree{list-style:none;margin:0;padding:0;display:grid;gap:2px}#gws .tree button{width:100%;text-align:left;min-height:36px}#gws .tree button[aria-selected=true]{font-weight:700;background:#e4f1f2}
#gws .gcard{border:1px solid var(--line);border-radius:12px;background:#fff;padding:10px;display:grid;gap:6px;font-size:13px}#gws .gcard h3{margin:0;font-size:14px}#gws .gcard .tag{justify-self:start}
#gmsgs{display:grid;gap:6px;max-height:220px;overflow:auto}#gmsgs .u{justify-self:end;background:#e4f1f2;border-radius:10px;padding:4px 8px}#gmsgs .a{background:#f3f5f8;border-radius:10px;padding:4px 8px}
.gunsup{border-left:3px solid #b3261e;background:#fff3f1;padding:6px 8px;border-radius:4px}
#gws .kv{display:grid;gap:6px}#gws label{display:grid;gap:2px;font-size:12.5px}#gws .row{display:flex;gap:6px;flex-wrap:wrap}#gws .row>*{min-height:40px}
#garrive{margin:8px 10px 0;padding:8px 10px;border-radius:8px;border-left:4px solid #397F83;background:#f1f8f8;font-size:13px}#garrive[data-state=stale],#garrive[data-state=missing]{border-color:#b3261e;background:#fff3f1}
#glegend{position:absolute;right:10px;bottom:10px;z-index:3;background:rgba(255,255,255,.94);border:1px solid var(--line);border-radius:8px;padding:6px 8px;font-size:12px;max-width:210px}
#glegend .gbar{height:10px;border-radius:5px;background:linear-gradient(90deg,#440154,#3b528b,#21918c,#5ec962,#fde725);margin:4px 0 2px}#glegend .gbarl{display:flex;justify-content:space-between}
.gstalechip{background:#fdeceb;color:#b3261e;border-radius:8px;padding:0 6px}
#gstale{position:absolute;left:10px;bottom:10px;z-index:3;background:#fff3f1;border:1px solid #b3261e;color:#7a1a14;border-radius:8px;padding:6px 8px;font-size:12px;max-width:min(60%,420px)}
.gcmp{width:100%;border-collapse:collapse;font-size:12px}.gcmp th,.gcmp td{border-bottom:1px solid var(--line);padding:3px 4px;text-align:right}.gcmp th:first-child,.gcmp th[scope=row]{text-align:left;font-weight:600}
.grunshow{min-height:32px;margin-left:4px}
#gseg{display:none}
@media(max-width:1000px){#gws{grid-template-columns:1fr;height:auto}#gscene{order:-1;height:clamp(260px,44vh,420px)}body[data-mode=gen] #gseg{display:inline-flex;position:fixed;left:0;right:0;bottom:0;z-index:30;background:#fff;border-top:1px solid var(--line);padding:6px;gap:6px;justify-content:center}#gseg button{min-height:44px;flex:1}
 #gws[data-aux=none] .gcol{display:none}#gws[data-aux=tree] #gcolR,#gws[data-aux=cond] #gcolL,#gws[data-aux=chat] #gcolL,#gws[data-aux=evid] #gcolL{display:none}
 #gws[data-aux=cond] .gchat,#gws[data-aux=cond] .gevid,#gws[data-aux=chat] .gcond,#gws[data-aux=chat] .gevid,#gws[data-aux=evid] .gcond,#gws[data-aux=evid] .gchat{display:none}#gws{padding-bottom:70px}}
"""

GEN_HTML = r"""
<section id="gentry" hidden aria-label="작업 시작">
 <h2>무엇을 열까요?</h2>
 <p class="note" style="margin:0">대상을 고르면 큰 장면에서 부위를 선택하고, 그 부위에 대해 조건·대화·근거를 한 곳에서 다룹니다. 계산 엔진이 없는 대상은 계산만 "계산 미지원"으로 표시됩니다.</p>
 <div id="entrygrid">
  <div class="ent" id="ent_new"><h3>새 작업</h3><input id="ent_name" type="text" maxlength="80" placeholder="작업 이름" aria-label="새 작업 이름"><button id="ent_create" type="button">만들기</button><p class="note">빈 작업 공간을 만들고 이름을 붙여 저장합니다. 나중에 CAD를 연결할 수 있습니다.</p></div>
  <div class="ent" id="ent_cad"><h3>CAD 가져오기</h3><label class="btn" for="ent_file">STEP · STL 파일 선택</label><input id="ent_file" type="file" accept=".step,.stp,.stl" hidden><div class="note" id="ent_cadmsg">파일을 읽어 부품·면으로 나눕니다. 읽기만 하며 계산하지 않습니다.</div></div>
  <div class="ent" id="ent_old"><h3>기존 작업</h3><ul id="oldlist"><li class="note">목록을 불러오는 중…</li></ul></div>
  <div class="ent" id="ent_ex"><h3>예제</h3><button id="ent_beam" type="button">보 처짐(양 끝 단순 지지) — 계산 지원</button><p class="note">기존 보 계산 화면입니다. 하중을 바꿔 다시 계산할 수 있습니다.</p></div>
 </div>
</section>
<div id="garrive" hidden role="status" aria-live="polite"></div>
<section id="gws" hidden aria-label="범용 작업 공간">
 <div class="gcol" id="gcolL"><div class="gcard" id="gtree"><h3>대상 트리</h3><div id="gtreebody"></div></div><div class="gcard gruns"><h3>실행 이력</h3><ol id="gruns" style="margin:0;padding-left:18px"></ol><div class="note" id="grunsnote"></div></div></div>
 <div id="gscene"><canvas id="gcv" aria-label="3D 보기: 끌어서 회전, 휠로 확대, 클릭으로 부위 선택" tabindex="0"></canvas><div id="gbox" hidden role="group" aria-label="선택한 부위 상자(끌어서 위치만 옮길 수 있음)"></div><div id="glegend" hidden aria-live="polite"></div><div id="gstale" hidden role="status"></div></div>
 <div class="gcol" id="gcolR"><div class="gcard" id="gwho" aria-live="polite"></div>
  <div class="gcard gcond" id="gcond" data-panel="cond"><h3>조건</h3><div id="gcondbody"></div></div>
  <div class="gcard gchat" id="gchat" data-panel="chat"><h3>대화 <span class="note" id="gchatfor"></span></h3><div id="gmsgs" role="log" aria-live="polite"></div><form id="gform" style="display:grid;gap:6px"><textarea id="gin" rows="2" maxlength="500" aria-label="선택한 부위에 대해 말하기"></textarea><button id="gsend" type="submit">보내기</button></form><div class="row"><button id="gnote" type="button">메모로 저장</button></div></div>
  <div class="gcard gevid" id="gevid" data-panel="evid"><h3>근거</h3><div id="gevidbody"></div></div>
 </div>
</section>
<div id="gseg" role="group" aria-label="보조 패널"><button type="button" data-aux="tree" aria-pressed="false">대상</button><button type="button" data-aux="cond" aria-pressed="false">조건</button><button type="button" data-aux="chat" aria-pressed="false">대화</button><button type="button" data-aux="evid" aria-pressed="false">근거</button></div>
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
async function jpost(b){const r=await fetch(api('/api/target'),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});const j=await r.json().catch(()=>({error:'응답을 읽지 못했습니다'}));return{ok:r.ok,status:r.status,j}}
function fmt(v,n){return typeof v==='number'&&isFinite(v)?String(Math.round(v*Math.pow(10,n))/Math.pow(10,n)):'—'}
/* ---------- 진입 선택 ---------- */
async function entry(){document.body.dataset.mode='entry';$('gentry').hidden=false;
 $('ent_create').onclick=async()=>{const r=await jpost({action:'create',name:$('ent_name').value});if(r.ok)go('target='+r.j.target_id);else $('ent_name').setAttribute('aria-invalid','true')};
 $('ent_beam').onclick=()=>go('example=beam');
 $('ent_file').onchange=async ev=>{const f=ev.target.files[0];if(!f)return;const m=$('ent_cadmsg');m.textContent='읽는 중… ('+f.name+')';
  const buf=new Uint8Array(await f.arrayBuffer());let s='';for(let i=0;i<buf.length;i+=0x8000)s+=String.fromCharCode.apply(null,buf.subarray(i,i+0x8000));
  const r=await jpost({action:'import',filename:f.name,b64:btoa(s)});
  if(r.ok){m.textContent='읽었습니다: 부위 '+r.j.parts.length+'개';go('target='+r.j.target_id)}else{m.textContent='읽지 못했습니다: '+(r.j.error||r.status)}};
 try{const [a,b]=await Promise.all([fetch(api('/api/targets')).then(r=>r.json()),fetch(api('/api/sessions')).then(r=>r.json()).catch(()=>({sessions:[]}))]);
  const ul=$('oldlist');ul.innerHTML='';
  for(const t of a.targets||[]){const li=document.createElement('li'),bt=document.createElement('button');bt.type='button';bt.dataset.target=t.target_id;bt.textContent=t.name+' · '+(t.kind==='cad'?'CAD '+t.parts+'부위':'빈 작업')+' · 개정 '+t.revision+' · 계산 '+t.calc;bt.onclick=()=>go('target='+t.target_id);li.appendChild(bt);ul.appendChild(li)}
  for(const s of (b.sessions||[]).slice(0,8)){const li=document.createElement('li'),bt=document.createElement('button');bt.type='button';bt.dataset.session=s.id;bt.textContent='해석 세션 '+(s.title||s.id)+' · '+(s.kind||'')+' · 계산 지원';bt.onclick=()=>go('session='+encodeURIComponent(s.id));li.appendChild(bt);ul.appendChild(li)}
  if(!ul.children.length)ul.innerHTML='<li class="note">저장된 작업이 없습니다. 새 작업이나 CAD 가져오기로 시작하세요.</li>'}catch(e){$('oldlist').innerHTML='<li class="note">목록을 불러오지 못했습니다(서버 연결 확인).</li>'}}
/* ---------- 범용 본문 ---------- */
const W={T:null,sel:null,V:null,mesh:null,seq:0,calcMsg:'',show:null,field:null,form:null,arrive:null,saveT:0};
const MAT={steel:'강재',aluminum:'알루미늄',copper:'구리',silicon:'실리콘',unset:'미지정'};
const CMAT={steel:'강재',aluminum:'알루미늄',copper:'구리',custom:'직접 입력(E·ν)'};
const FACES={'edge.x0':'끝면 x0','edge.x1':'끝면 x1','edge.y0':'끝면 y0','edge.y1':'끝면 y1',top:'윗면',bottom:'아랫면'};
const VKEY='cont.gen.view.'+TID;
function mapP(p){return[p[0],p[2],-p[1]]}   // CAD(Z 위) → 화면(Y 위), 회전이라 감김은 유지된다
function build(T,asField){const m=new window.PhysMesh();for(const p of T.parts){const a=T.mesh[String(p.id)]||[];for(let i=0;i+8<a.length;i+=9){const P=[mapP([a[i],a[i+1],a[i+2]]),mapP([a[i+3],a[i+4],a[i+5]]),mapP([a[i+6],a[i+7],a[i+8]])];
  const u=window.PhysVec.sub(P[1],P[0]),v=window.PhysVec.sub(P[2],P[0]),n=window.PhysVec.norm(window.PhysVec.cross(u,v));m.tri(P[0],P[1],P[2],n,Number(p.id),asField?0:3,n)}}return m.finish()}
function bboxOf(m){const b=[1e9,1e9,1e9,-1e9,-1e9,-1e9];for(let i=0;i<m.pos.length;i+=3)for(let k=0;k<3;k++){b[k]=Math.min(b[k],m.pos[i+k]);b[3+k]=Math.max(b[3+k],m.pos[i+k])}return b}
const part=id=>W.T.parts.find(p=>String(p.id)===String(id));
const SV=()=>(W.T&&W.T.solver)||{};
const faceOf=id=>(SV().refs||{})[String(id)]||'';
const doneRuns=()=>(W.T.runs||[]).filter(r=>r.state==='done');
const runById=rid=>doneRuns().find(r=>r.result_id===rid)||null;
function pick(hit){const id=hit&&hit.part>0?hit.part:null;select(id)}
function select(id){W.sel=id==null?null:Number(id);if(W.V){W.V.selPart=W.sel==null?-1:W.sel;W.V.dirty=true}paint();saveView()}
/* 폼 상태: 저장된 조건에서 시작하고, 고치면 서버에 조건만 저장한다(계산은 '계산' 버튼) */
function matKeyOf(c){if(!c)return 'steel';const E=c.material&&c.material.E_MPa,nu=c.material&&c.material.nu,P=W.T.material_props||{};for(const k of Object.keys(P))if(P[k][1]===E&&P[k][2]===nu&&P[k][0]===c.material.name)return k;return 'custom'}
function initForm(){const c=W.T.conditions;W.form=c?{mat:matKeyOf(c),E:c.material.E_MPa,nu:c.material.nu,load:c.load_n,face:c.load_face}:{mat:'',E:200000,nu:0.3,load:5000,face:'edge.x1'}}
function formParams(){const f=W.form;const p={material:f.mat==='custom'?'steel':f.mat,load_n:f.load,load_face:f.face};if(f.mat==='custom'){p.E_MPa=f.E;p.nu=f.nu}return p}
function formKey(){const f=W.form,P=W.T.material_props||{};let E,nu,nm;if(f.mat==='custom'){E=Number(f.E);nu=Number(f.nu);nm='사용자 입력'}else if(P[f.mat]){nm=P[f.mat][0];E=P[f.mat][1];nu=P[f.mat][2]}else return '';return[nm,E,nu,Number(f.load),f.face].join('|')}
function runKey(r){const i=r.inputs;return[i.material.name,i.material.E_MPa,i.material.nu,i.load_n,i.load_face].join('|')}
const isCurrent=r=>!!r&&r.fingerprint===W.T.current_fingerprint&&runKey(r)===formKey();
function curRun(){const rs=doneRuns().filter(isCurrent);return rs.length?rs[rs.length-1]:null}
async function saveForm(){if(!SV().supported||!W.form.mat)return;clearTimeout(W.saveT);W.saveT=setTimeout(async()=>{const r=await jpost({action:'conditions',id:W.T.target_id,part_id:W.sel,params:formParams()});if(r.ok){W.T=Object.assign(W.T,{conditions:r.j.conditions,current_fingerprint:r.j.current_fingerprint,revision:r.j.revision,materials:r.j.materials});syncCtx();paintResult()}else if(r.j&&r.j.error){W.calcMsg=r.j.error;paintResult()}},350)}
/* 화면 상태 저장·복원(이 브라우저에 저장: 선택 부위·카메라·열린 보조창·선택 상자 위치·보고 있는 결과) */
function saveView(){try{const V=W.V,bx=$('gbox');localStorage.setItem(VKEY,JSON.stringify({sel:W.sel,aux:$('gws').dataset.aux,show:W.show,cam:V&&V.cam?{az:V.cam.az,el:V.cam.el,dist:V.cam.dist,t:V.cam.t}:null,box:bx&&bx.style.left?{l:bx.style.left,t:bx.style.top}:null}))}catch(e){}}
function loadView(){try{return JSON.parse(localStorage.getItem(VKEY)||'null')}catch(e){return null}}
/* 다른 작업 공간(Studio·FAB)으로 가는 메뉴가 같은 대상·결과·개정·입력 지문을 싣도록 문맥을 맞춘다 */
function syncCtx(){try{const T=W.T;let o={};try{o=JSON.parse(sessionStorage.getItem('cont.ctx')||'{}')||{}}catch(e){}
 const r=curRun();o.target=T.target_id;o.trev=String(T.revision);if(r){o.tres=r.result_id;o.tfp=r.fingerprint}else{delete o.tres;delete o.tfp}
 sessionStorage.setItem('cont.ctx',JSON.stringify(o))}catch(e){}}
function paint(){const T=W.T;if(!T)return;const p=W.sel==null?null:part(W.sel),tag=T.target_id+(p?' · 부위 '+p.id:''),fr=p?faceOf(p.id):'';
 document.title='ConT Physics · '+T.name;
 $('gwho').dataset.target=T.target_id;$('gwho').dataset.part=p?p.id:'';
 $('gwho').innerHTML='<b>'+esc(T.name)+'</b> <span class="tag">'+esc(T.kind==='cad'?'CAD':'빈 작업')+'</span> <span class="tag">개정 '+T.revision+'</span><div id="gtarget">선택: <b id="gselname">'+(p?esc(p.name):'없음')+'</b> <span class="note">'+esc(tag)+(fr?' · '+esc(FACES[fr]||fr):'')+'</span></div>'+(PJ?'<div><a id="gback" href="/studio?project='+encodeURIComponent(PJ)+'">Studio로 돌아가기</a></div>':'');
 let h='<h3 style="margin:0 0 4px;font-size:13px">'+esc(T.name)+'</h3>';
 if(!T.parts.length)h+='<p class="note">부위가 없습니다. 이 작업에는 아직 CAD가 연결되지 않았습니다. 아래 조건 칸에서 CAD를 붙일 수 있고, 메모와 대화는 지금도 쓸 수 있습니다.</p>';
 h+='<ul class="tree" role="tree">'+T.parts.map(q=>'<li role="none"><button type="button" role="treeitem" data-part="'+q.id+'" aria-selected="'+(String(W.sel)===String(q.id))+'">'+esc(q.name)+' <span class="note">'+esc(faceOf(q.id)?(FACES[faceOf(q.id)]||faceOf(q.id)):(q.kind==='body'?'부품':'면'))+'</span></button></li>').join('')+'</ul>';
 $('gtreebody').innerHTML=h;for(const b of $('gtreebody').querySelectorAll('button[data-part]'))b.onclick=()=>select(b.dataset.part);
 paintCond(p);paintChat(p);paintEvid(p);paintRuns();paintResult();
 const bx=$('gbox');bx.hidden=!p;if(p){const raw=p.bbox==null,bb=raw?p.raw.bbox:p.bbox;bx.innerHTML='<b>'+esc(p.name)+'</b>'+fmt(bb[3]-bb[0],1)+' × '+fmt(bb[4]-bb[1],1)+' × '+fmt(bb[5]-bb[2],1)+(raw?' (단위 확인 전·파일 단위)':' mm')+'<br><span class="note">끌어서 위치만 옮깁니다(값·선택은 그대로)</span>'}
 const seg=$('gws').dataset.aux;for(const b of $('gseg').querySelectorAll('button'))b.setAttribute('aria-pressed',String(b.dataset.aux===seg));syncCtx()}
function paintCond(p){const T=W.T,sv=SV(),u=T.source&&T.source.unit;let c='';
 if(T.kind==='blank')c+='<div class="gunsup" id="gattachbox" style="border-color:#397F83;background:#f1f8f8"><b>CAD가 아직 없습니다</b> — 이 작업에 CAD를 붙이면 부위를 고르고 계산 범위를 확인할 수 있습니다.<div class="row"><label class="btn" for="gattach">CAD 붙이기 (STEP·STL)</label><input id="gattach" type="file" accept=".step,.stp,.stl" hidden></div><div class="note" id="gattachmsg" role="status"></div></div>';
 if(u&&u.status==='unconfirmed')c+='<div class="gunsup" id="gunitbox" role="alert"><b>길이 단위 확인 필요</b> — '+esc(u.basis)+'. 확인하기 전에는 치수·면적·부피를 실제 값으로 보이지 않고 계산하지 않습니다.<div class="row"><label>파일의 길이 단위 <select id="gunit" aria-label="파일의 길이 단위"><option value="mm">mm</option><option value="cm">cm</option><option value="m">m</option><option value="inch">inch</option></select></label><button type="button" id="gunitok">단위 확인</button></div></div>';
 else if(u)c+='<div class="note" id="gunitnote">길이 단위: <b>'+esc(u.value)+'</b> — '+esc(u.basis)+'</div>';
 if(!p&&T.kind==='cad')c+='<p class="note">3D에서 부위를 클릭하거나 트리에서 고르세요. 선택한 부위의 조건·대화·근거가 여기에 모입니다.</p>';
 if(p){const raw=p.bbox==null,bb=raw?p.raw.bbox:p.bbox,sz=[0,1,2].map(i=>bb[i+3]-bb[i]),ar=raw?p.raw.area:p.area_mm2,vo=raw?p.raw.volume:p.volume_mm3,un=raw?'(파일 단위, mm 아님)':'mm';
  c+='<div class="kv"><div>부위 <b>'+esc(p.name)+'</b>'+(faceOf(p.id)?' <span class="tag">'+esc(FACES[faceOf(p.id)]||faceOf(p.id))+'</span>':'')+'</div><div>크기(경계 상자) <b>'+sz.map(v=>fmt(v,2)).join(' × ')+' '+un+'</b></div><div>표면적 <b>'+fmt(ar,1)+' '+(raw?'(파일 단위²)':'mm²')+'</b></div><div>부피 <b>'+(vo==null?'—(면)':fmt(vo,1)+' '+(raw?'(파일 단위³)':'mm³'))+'</b></div></div>'}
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
 +'<div id="gcalcmsg" class="note" role="status">'+esc(W.calcMsg||'')+'</div></form>'}
function bindForm(p){const f=W.form,T=W.T;
 $('gmat').onchange=async()=>{f.mat=$('gmat').value;if(f.mat==='steel'||f.mat==='aluminum'||f.mat==='copper'){const P=T.material_props[f.mat];f.E=P[1];f.nu=P[2];if(p){const r=await jpost({action:'material',id:T.target_id,part_id:p.id,material:f.mat});if(r.ok){T.materials=r.j.materials;T.revision=r.j.revision}}}paintCond(p);saveForm()};
 if($('gE'))$('gE').onchange=()=>{f.E=Number($('gE').value);saveForm();paintResult()};if($('gnu'))$('gnu').onchange=()=>{f.nu=Number($('gnu').value);saveForm();paintResult()};
 $('gload').oninput=()=>{f.load=Number($('gload').value);paintResult()};$('gload').onchange=()=>{f.load=Number($('gload').value);saveForm();paintResult()};
 $('gface').onchange=()=>{f.face=$('gface').value;saveForm();paintResult()};
 $('gsetface').onclick=()=>{if(p&&/^edge\./.test(faceOf(p.id))){f.face=faceOf(p.id);$('gface').value=f.face;saveForm();paintResult()}};
 $('gcalc').onclick=async()=>{const m=$('gcalcmsg');if(!f.mat){m.textContent='재료를 먼저 고르세요. 재료 없이 계산하지 않습니다.';return}m.textContent='계산 중… (몇 초 걸립니다)';$('gcalc').disabled=true;
  const r=await jpost({action:'calc',id:T.target_id,part_id:W.sel,params:formParams(),base_revision:T.revision});$('gcalc').disabled=false;
  if(r.ok&&r.j.supported){W.calcMsg=(r.j.reused?'같은 입력의 결과가 이미 있어 그 결과를 보여 줍니다: ':'계산했습니다: ')+r.j.result_id;W.show=r.j.result_id;await reload();showResult(r.j.result_id)}
  else{W.calcMsg=(r.j.error||r.j.reason||'계산하지 못했습니다');if(r.status===409&&r.j.conflict)W.calcMsg='다른 곳에서 먼저 바뀌었습니다. 최신 내용을 불러왔습니다.';await reload()}}}
async function fileB64(f){const buf=new Uint8Array(await f.arrayBuffer());let s='';for(let i=0;i<buf.length;i+=0x8000)s+=String.fromCharCode.apply(null,buf.subarray(i,i+0x8000));return btoa(s)}
function paintChat(p){const T=W.T;
 $('gchatfor').textContent=p?'· '+p.name+' ('+T.target_id+')':'· 대상 전체';
 $('gmsgs').innerHTML=(T.chat||[]).map(m=>'<div class="'+(m.role==='user'?'u':'a')+'" data-part="'+esc(m.part_id==null?'':m.part_id)+'">'+(m.part_id!=null&&m.part_id!==''?'<span class="note">['+esc((part(m.part_id)||{}).name||m.part_id)+'] </span>':'')+esc(m.text)+'</div>').join('')||'<div class="note">아직 대화가 없습니다.</div>';
 $('gin').placeholder=p?'예: 이 부위의 크기를 알려줘':'부위를 고르면 그 부위에 대해 말할 수 있습니다';}
function paintEvid(p){const T=W.T,s=T.source,o=s&&s.original,u=s&&s.unit;
 $('gevidbody').innerHTML='<div class="kv"><div>대상 <b>'+esc(T.target_id)+'</b></div><div>선택 부위 <b>'+(p?esc(p.id+' · '+p.name+(p.key?' · 식별 '+p.key:'')):'없음')+'</b></div><div>저장 개정 <b>'+T.revision+'</b></div>'
  +(s?'<div>원본 파일 <b>'+esc(s.filename)+'</b> ('+esc(s.format)+', '+s.bytes+' B)</div><div>파일 지문 sha256 <b style="word-break:break-all">'+esc(s.sha256)+'</b></div>'+(o?'<div>보관된 원본 <b>'+esc(o.artifact_id)+'</b> · 가져온 개정 '+o.linked.revision_at_import+' · <a id="goriglink" href="'+api('/api/target/original?id='+encodeURIComponent(T.target_id))+'" download>원본 내려받기</a></div>':'')+'<div>읽은 방식 <b>'+esc(s.reader||'')+'</b></div><div>단위 <b>'+esc(u?(u.status==='unconfirmed'?'미확정':u.value+' ('+(u.status==='declared'?'파일에 선언됨':'사용자 확인')+')'):'')+'</b></div>':'<div>원본 파일 <b>없음</b></div>')
  +'<div>수치의 출처 <b>형상에서 잰 값</b>(크기·면적·부피)'+(doneRuns().length?'과 <b>계산기 출력</b>(아래 결과). 계산 기반 값이며 실측으로 검증된 값이 아닙니다.':'. 응력·온도·변위 등 물리 해석 값은 이 대상에 아직 없습니다.')+'</div></div>'
  +((T.notes||[]).filter(n=>p&&String(n.part_id)===String(p.id)).map(n=>'<div class="note">메모 '+esc(n.at)+' · '+esc(n.text)+'</div>').join(''))
  +'<div id="gresultbox"></div><div id="gcompare"></div>'}
function paintRuns(){const R=W.T.runs||[];$('gruns').innerHTML=R.map(r=>{const d=r.state==='done';return '<li data-run="'+esc(r.run_id||'')+'">'+esc((r.at||'').slice(11))+' · '+(r.part_id!=null?'부위 '+esc(r.part_id):'대상')+' · <b>'+esc(d?'계산 완료':(r.reason||r.state))+'</b>'+(d?' · '+esc(r.inputs.material.name)+' '+fmt(r.inputs.load_n,0)+' N '+esc(FACES[r.inputs.load_face]||'')+' · 최대 '+fmt(r.summary.vm_max_MPa,1)+' MPa <button type="button" class="grunshow" data-res="'+esc(r.result_id)+'">보기</button>':'')+'</li>'}).join('')||'<li class="note" style="list-style:none;margin-left:-18px">계산 이력 없음</li>';
 for(const b of $('gruns').querySelectorAll('.grunshow'))b.onclick=()=>showResult(b.dataset.res);
 $('grunsnote').textContent='대화 '+((W.T.chat||[]).length)+'건 · 메모 '+((W.T.notes||[]).length)+'건 저장됨'}
/* 결과: 같은 중앙 장면에 색으로 입히고, 요약·조건·비교는 근거 칸에 둔다 */
async function showResult(rid){const run=runById(rid);if(!run)return;W.show=rid;
 const j=await fetch(api('/api/target/result?id='+encodeURIComponent(W.T.target_id)+'&result='+encodeURIComponent(rid))).then(r=>r.json()).catch(()=>null);
 if(!j||!j.field){W.field=null;paintResult();return}W.field={rid,f:j.field};applyField();paintResult();saveView()}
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
 if(lg){lg.hidden=!(run&&W.field);if(run&&W.field){const hi=W.cmpHi||W.field.f.hi;lg.innerHTML='<b>상당(von Mises) 응력</b> '+(stale?'<span class="gstalechip">이전 조건</span>':'')+'<div class="gbar"></div><div class="gbarl"><span>0</span><span>'+fmt(hi,1)+' MPa</span></div><div class="note">위에서 본 판 표면의 계산 기반 복원 응력</div>'}}
 if(!box)return;
 if(!run){box.innerHTML=doneRuns().length?'<div class="note">이력의 [보기]로 결과를 장면에 색으로 봅니다.</div>':'';paintCompare();return}
 const s=run.summary,i=run.inputs,rf=run.reference||{};
 box.innerHTML='<div class="kv" id="gresult" data-result="'+esc(run.result_id)+'" data-fp="'+esc(run.fingerprint)+'" data-state="'+(stale?'stale':'current')+'"><h4 style="margin:6px 0 0;font-size:13px">결과 '+esc(run.result_id)+(stale?' <span class="tag" style="background:#fdeceb;color:#b3261e">이전 조건</span>':' <span class="tag">현재 조건</span>')+'</h4>'
  +'<div>조건 <b>'+esc(i.material.name)+' (E '+fmt(i.material.E_MPa,0)+' MPa, ν '+i.material.nu+') · '+fmt(i.load_n,0)+' N · '+esc(FACES[i.load_face])+' 당김 / '+esc(FACES[i.fixed_face])+' 고정</b></div>'
  +'<div>최대 상당 응력 <b id="gvm">'+fmt(s.vm_max_MPa,2)+' MPa</b> · 판 공칭 응력 '+fmt(s.nominal_gross_stress_MPa,2)+' MPa · 비 <b>'+fmt(s.vm_max_over_nominal,2)+'</b></div>'
  +'<div>하중 끝면 평균 변위 <b>'+fmt(s.end_face_mean_ux_mm,5)+' mm</b> · 평형 잔차 '+(run.equilibrium.residual_rel).toExponential(1)+'</div>'
  +(rf.applicable?'<div>참고식(Kt 순단면) 최대 응력 '+fmt(rf.sigma_max_ref_MPa,2)+' MPa — 2차 자료 인용, 원문 대조 미수행</div>':'<div class="note">참고식 비교 불가: '+esc((rf.reasons||[]).join(', '))+'</div>')
  +'<div class="note">격자 절점 '+run.mesh.nodes+' · 요소 '+run.mesh.tets+' · 입력 지문 '+esc(run.fingerprint.slice(0,12))+' · 저장 개정 '+run.saved_at_revision+'</div><div class="note">'+esc(run.scope_note)+'</div></div>';
 paintCompare()}
function paintCompare(){const el=$('gcompare');if(!el)return;const R=doneRuns();if(R.length<2){el.innerHTML=R.length?'<div class="note">조건을 바꿔 다시 계산하면 이전 결과와 나란히 비교할 수 있습니다.</div>':'';return}
 const A=W.cmpA&&runById(W.cmpA)?W.cmpA:R[R.length-2].result_id,B=W.cmpB&&runById(W.cmpB)?W.cmpB:R[R.length-1].result_id,ra=runById(A),rb=runById(B);
 const opt=v=>R.map(r=>'<option value="'+esc(r.result_id)+'"'+(r.result_id===v?' selected':'')+'>'+esc(r.run_id+' · '+r.inputs.material.name+' · '+fmt(r.inputs.load_n,0)+' N · '+(FACES[r.inputs.load_face]||''))+'</option>').join('');
 const row=(l,a,b,f,u)=>{const d=(typeof a==='number'&&typeof b==='number'&&a!==0)?((b-a)/Math.abs(a)*100):null;return '<tr><th scope="row">'+l+'</th><td>'+f(a)+u+'</td><td>'+f(b)+u+'</td><td>'+(d==null?'—':(d>0?'+':'')+fmt(d,1)+' %')+'</td></tr>'};
 const sa=ra.summary,sb=rb.summary,ia=ra.inputs,ib=rb.inputs,t=v=>String(v),n1=v=>fmt(v,2);
 el.innerHTML='<h4 style="margin:8px 0 0;font-size:13px">결과 비교</h4><div class="row"><label>A <select id="gcmpa">'+opt(A)+'</select></label><label>B <select id="gcmpb">'+opt(B)+'</select></label></div>'
  +'<table id="gcmptable" class="gcmp"><thead><tr><th></th><th>A</th><th>B</th><th>B−A</th></tr></thead><tbody>'
  +row('재료',ia.material.name,ib.material.name,t,'')+row('하중',ia.load_n,ib.load_n,v=>fmt(v,0),' N')+row('하중 면',FACES[ia.load_face],FACES[ib.load_face],t,'')
  +row('최대 상당 응력',sa.vm_max_MPa,sb.vm_max_MPa,n1,' MPa')+row('공칭 응력',sa.nominal_gross_stress_MPa,sb.nominal_gross_stress_MPa,n1,' MPa')+row('응력 집중 비',sa.vm_max_over_nominal,sb.vm_max_over_nominal,n1,'')+row('끝면 평균 변위',sa.end_face_mean_ux_mm,sb.end_face_mean_ux_mm,v=>fmt(v,5),' mm')
  +'</tbody></table><div class="row"><button type="button" id="gshowa">A를 색으로</button><button type="button" id="gshowb">B를 색으로</button><button type="button" id="gshowab">같은 색 눈금(A↔B 번갈아)</button></div>';
 $('gcmpa').onchange=()=>{W.cmpA=$('gcmpa').value;paintCompare()};$('gcmpb').onchange=()=>{W.cmpB=$('gcmpb').value;paintCompare()};
 $('gshowa').onclick=()=>{W.cmpHi=0;showResult(A)};$('gshowb').onclick=()=>{W.cmpHi=0;showResult(B)};
 $('gshowab').onclick=()=>{W.cmpHi=Math.max(sa.vm_max_MPa,sb.vm_max_MPa);showResult(W.show===A?B:A)}}
/* Studio·FAB에서 돌아왔을 때: 넘겨 받은 ID로 같은 결과인지 확인한다 */
async function arrival(){const tres=Q.get('tres'),tfp=Q.get('tfp'),trev=Q.get('trev');if(!tres&&!tfp)return;
 const v=await fetch(api('/api/target/verify?id='+encodeURIComponent(TID)+'&result='+encodeURIComponent(tres||'')+'&fp='+encodeURIComponent(tfp||'')+'&rev='+encodeURIComponent(trev||''))).then(r=>r.json()).catch(()=>null);
 const b=$('garrive');b.hidden=false;
 if(!v||!v.found){b.dataset.state='missing';b.innerHTML='<b>돌아왔지만 결과를 찾지 못했습니다</b> — 넘겨 받은 결과 '+esc(tres||'(없음)')+'이(가) 이 대상에 없습니다. 아무 결과도 적용하지 않았습니다.'}
 else if(v.same&&v.current){b.dataset.state='same';b.innerHTML='<b>같은 결과입니다</b> — 결과 '+esc(v.result_id)+' · 입력 지문 '+esc((v.fingerprint||'').slice(0,12))+' · 넘길 때 개정 '+esc(trev||'?')+' → 지금 개정 '+v.revision_now;W.show=v.result_id;W.arrived=v.result_id}
 else{b.dataset.state='stale';b.innerHTML='<b>이전 조건의 결과입니다</b> — '+esc((v.reasons||[]).join(' / '))+' 이 결과를 현재 조건에 적용하지 않고 \'이전 조건\'으로만 보여 줍니다.';W.show=v.found&&v.same?v.result_id:null;W.arrived=v.result_id}
 try{const u=new URL(location.href);['tres','tfp','trev'].forEach(k=>u.searchParams.delete(k));history.replaceState(null,'',u.pathname+u.search)}catch(e){}
 try{let o=JSON.parse(sessionStorage.getItem('cont.ctx')||'{}')||{};delete o.tres;delete o.tfp;delete o.trev;sessionStorage.setItem('cont.ctx',JSON.stringify(o))}catch(e){}
 return v}
async function after(r){if(r.status===409&&r.j.current_revision!=null){const m=$('gcalcmsg');if(m)m.textContent='다른 곳에서 먼저 바꿨습니다. 최신 내용을 불러왔습니다.';W.calcMsg='다른 곳에서 먼저 바꿨습니다. 최신 내용을 불러왔습니다.'}await reload()}
async function reload(){const seq=++W.seq;const j=await fetch(api('/api/target?id='+encodeURIComponent(TID))).then(r=>r.json());if(seq!==W.seq)return;const keepMesh=W.T&&W.T.mesh;W.T=j;if(!W.form||!document.getElementById('gform2'))initForm();paint();if(W.show&&W.field&&W.field.rid!==W.show)W.field=null;applyField()}
async function workspace(){document.body.dataset.mode='gen';$('gws').hidden=false;const sv0=loadView();$('gws').dataset.aux=(sv0&&sv0.aux)||(matchMedia('(max-width:1000px)').matches?'tree':'none');
 const j=await fetch(api('/api/target?id='+encodeURIComponent(TID))).then(r=>r.json().then(x=>({ok:r.ok,x})));
 if(!j.ok){$('gwho').innerHTML='<b>대상을 열지 못했습니다</b><div class="note">'+esc(j.x.error||'')+'</div><a href="'+location.pathname+'">시작 화면으로</a>';return}
 W.T=j.x;initForm();const V=new window.PhysViewer($('gcv'),{onPick:h=>pick(h)});W.V=V;
 if(V.ok&&W.T.parts.length){const m=build(W.T,false);W.mesh=m;V.setMeshes([m]);const bb=bboxOf(m);V.fit(bb);V.floorY=bb[1]-Math.max(2,(bb[4]-bb[1])*0.02)}
 else if(!W.T.parts.length){$('gcv').style.background='#eef3f8'}
 $('gform').onsubmit=async ev=>{ev.preventDefault();const t=$('gin').value.trim();if(!t)return;$('gsend').disabled=true;const r=await jpost({action:'chat',id:TID,part_id:W.sel,text:t,base_revision:W.T.revision});$('gsend').disabled=false;if(r.ok)$('gin').value='';await after(r)};
 $('gin').onkeydown=ev=>{if(ev.key==='Enter'&&!ev.shiftKey&&!ev.isComposing){ev.preventDefault();$('gform').requestSubmit()}};
 $('gnote').onclick=async()=>{const t=$('gin').value.trim();if(!t||W.sel==null)return;const r=await jpost({action:'note',id:TID,part_id:W.sel,text:t,base_revision:W.T.revision});if(r.ok)$('gin').value='';await after(r)};
 for(const b of $('gseg').querySelectorAll('button'))b.onclick=()=>{const a=$('gws').dataset.aux===b.dataset.aux?'none':b.dataset.aux;$('gws').dataset.aux=a;paint();saveView()};
 {const bx=$('gbox');let d=null;bx.addEventListener('pointerdown',e=>{d={x:e.clientX-bx.offsetLeft,y:e.clientY-bx.offsetTop};bx.setPointerCapture(e.pointerId)});bx.addEventListener('pointermove',e=>{if(!d)return;bx.style.left=Math.max(0,e.clientX-d.x)+'px';bx.style.top=Math.max(0,e.clientY-d.y)+'px'});bx.addEventListener('pointerup',()=>{d=null;saveView()})}
 /* 복원: 선택 부위·카메라·선택 상자 위치(열린 보조창은 위에서) */
 if(sv0){if(sv0.sel!=null&&part(sv0.sel))W.sel=Number(sv0.sel);if(sv0.cam&&V.ok){Object.assign(V.cam,sv0.cam);V.dirty=true}if(sv0.box){const bx=$('gbox');bx.style.left=sv0.box.l;bx.style.top=sv0.box.t}if(W.sel!=null&&V.ok)V.selPart=W.sel}
 const arr=await arrival();
 if(!W.show&&sv0&&sv0.show&&runById(sv0.show))W.show=sv0.show;
 if(!W.show){const c=curRun();if(c&&!Q.get('noresult'))W.show=c.result_id}
 paint();if(W.show)await showResult(W.show);
 setInterval(()=>{if(W.V&&W.V.cam){const k=JSON.stringify(W.V.cam);if(k!==W.camK){W.camK=k;saveView()}}},600);
 window.__gen={W,select,reload,showResult};}
addEventListener('DOMContentLoaded',()=>{if(TID)workspace();else if(ENTRY)entry()});
window.__genEntry=ENTRY;
})();
"""
