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
<section id="gws" hidden aria-label="범용 작업 공간">
 <div class="gcol" id="gcolL"><div class="gcard" id="gtree"><h3>대상 트리</h3><div id="gtreebody"></div></div><div class="gcard gruns"><h3>실행 이력</h3><ol id="gruns" style="margin:0;padding-left:18px"></ol><div class="note" id="grunsnote"></div></div></div>
 <div id="gscene"><canvas id="gcv" aria-label="3D 보기: 끌어서 회전, 휠로 확대, 클릭으로 부위 선택" tabindex="0"></canvas><div id="gbox" hidden role="group" aria-label="선택한 부위 상자(끌어서 위치만 옮길 수 있음)"></div></div>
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
const W={T:null,sel:null,V:null,mesh:null,seq:0,calcMsg:''};
const MAT={steel:'강재',aluminum:'알루미늄',copper:'구리',silicon:'실리콘',unset:'미지정'};
function mapP(p){return[p[0],p[2],-p[1]]}   // CAD(Z 위) → 화면(Y 위), 회전이라 감김은 유지된다
function build(T){const m=new window.PhysMesh();for(const p of T.parts){const a=T.mesh[String(p.id)]||[];for(let i=0;i+8<a.length;i+=9){const P=[mapP([a[i],a[i+1],a[i+2]]),mapP([a[i+3],a[i+4],a[i+5]]),mapP([a[i+6],a[i+7],a[i+8]])];
  const u=window.PhysVec.sub(P[1],P[0]),v=window.PhysVec.sub(P[2],P[0]),n=window.PhysVec.norm(window.PhysVec.cross(u,v));m.tri(P[0],P[1],P[2],n,Number(p.id),3,n)}}return m.finish()}
function bboxOf(m){const b=[1e9,1e9,1e9,-1e9,-1e9,-1e9];for(let i=0;i<m.pos.length;i+=3)for(let k=0;k<3;k++){b[k]=Math.min(b[k],m.pos[i+k]);b[3+k]=Math.max(b[3+k],m.pos[i+k])}return b}
const part=id=>W.T.parts.find(p=>String(p.id)===String(id));
function pick(hit){const id=hit&&hit.part>0?hit.part:null;select(id)}
function select(id){W.sel=id==null?null:Number(id);if(W.V){W.V.selPart=W.sel==null?-1:W.sel;W.V.dirty=true}paint()}
function paint(){const T=W.T;if(!T)return;const p=W.sel==null?null:part(W.sel),tag=T.target_id+(p?' · 부위 '+p.id:'');
 document.title='ConT Physics · '+T.name;
 $('gwho').dataset.target=T.target_id;$('gwho').dataset.part=p?p.id:'';
 $('gwho').innerHTML='<b>'+esc(T.name)+'</b> <span class="tag">'+esc(T.kind==='cad'?'CAD':'빈 작업')+'</span> <span class="tag">개정 '+T.revision+'</span><div id="gtarget">선택: <b id="gselname">'+(p?esc(p.name):'없음')+'</b> <span class="note">'+esc(tag)+'</span></div>'+(PJ?'<div><a id="gback" href="/studio?project='+encodeURIComponent(PJ)+'">Studio로 돌아가기</a></div>':'');
 let h='<h3 style="margin:0 0 4px;font-size:13px">'+esc(T.name)+'</h3>';
 if(!T.parts.length)h+='<p class="note">부위가 없습니다. 이 작업에는 아직 CAD가 연결되지 않았습니다. 메모와 대화는 쓸 수 있습니다.</p>';
 h+='<ul class="tree" role="tree">'+T.parts.map(q=>'<li role="none"><button type="button" role="treeitem" data-part="'+q.id+'" aria-selected="'+(String(W.sel)===String(q.id))+'">'+esc(q.name)+' <span class="note">'+esc(q.kind==='body'?'부품':'면')+'</span></button></li>').join('')+'</ul>';
 $('gtreebody').innerHTML=h;for(const b of $('gtreebody').querySelectorAll('button[data-part]'))b.onclick=()=>select(b.dataset.part);
 /* 조건 */
 let c='';
 if(!p)c+='<p class="note">3D에서 부위를 클릭하거나 트리에서 고르세요. 선택한 부위의 조건·대화·근거가 여기에 모입니다.</p>';
 else{const f=p,sz=[0,1,2].map(i=>f.bbox[i+3]-f.bbox[i]);const mt=(T.materials||{})[String(p.id)];
  c+='<div class="kv"><div>부위 <b>'+esc(p.name)+'</b></div><div>크기(경계 상자) <b>'+sz.map(v=>fmt(v,2)).join(' × ')+' mm</b></div><div>표면적 <b>'+fmt(p.area_mm2,1)+' mm²</b></div><div>부피 <b>'+(p.volume_mm3==null?'—(면)':fmt(p.volume_mm3,1)+' mm³')+'</b></div></div>'
  +'<label>재료 연결 <select id="gmat" aria-label="이 부위의 재료"><option value="">선택</option>'+Object.keys(MAT).map(k=>'<option value="'+k+'"'+(mt&&mt.material===k?' selected':'')+'>'+MAT[k]+'</option>').join('')+'</select></label>'
  +(mt?'<div class="note">연결됨: '+esc(MAT[mt.material]||mt.material)+' — 기록만 합니다(계산에 쓰이지 않음)</div>':'')}
 c+='<div class="gunsup" id="gunsup" role="status"><b>계산 미지원</b> — '+esc(T.solver&&T.solver.detail||'')+'</div><div class="row"><button type="button" id="gcalc">이 부위 계산 요청</button></div><div id="gcalcmsg" class="note" role="status">'+esc(W.calcMsg||'')+'</div>';
 $('gcondbody').innerHTML=c;
 const sm=$('gmat');if(sm)sm.onchange=async()=>{if(!sm.value)return;const r=await jpost({action:'material',id:T.target_id,part_id:p.id,material:sm.value,base_revision:T.revision});await after(r)};
 $('gcalc').onclick=async()=>{const r=await jpost({action:'calc',id:T.target_id,part_id:p?p.id:null});W.calcMsg=(r.j.reason||'계산 미지원')+' — 이력에 남겼습니다. 보 모델로 바꿔 계산하지 않습니다.';await reload()};
 /* 대화 */
 $('gchatfor').textContent=p?'· '+p.name+' ('+T.target_id+')':'· 대상 전체';
 $('gmsgs').innerHTML=(T.chat||[]).map(m=>'<div class="'+(m.role==='user'?'u':'a')+'" data-part="'+esc(m.part_id==null?'':m.part_id)+'">'+(m.part_id!=null&&m.part_id!==''?'<span class="note">['+esc((part(m.part_id)||{}).name||m.part_id)+'] </span>':'')+esc(m.text)+'</div>').join('')||'<div class="note">아직 대화가 없습니다.</div>';
 $('gin').placeholder=p?'예: 이 부위의 크기를 알려줘':'부위를 고르면 그 부위에 대해 말할 수 있습니다';
 /* 근거 */
 const s=T.source;
 $('gevidbody').innerHTML='<div class="kv"><div>대상 <b>'+esc(T.target_id)+'</b></div><div>선택 부위 <b>'+(p?esc(p.id+' · '+p.name):'없음')+'</b></div><div>저장 개정 <b>'+T.revision+'</b></div>'
  +(s?'<div>원본 파일 <b>'+esc(s.filename)+'</b> ('+esc(s.format)+', '+s.bytes+' B)</div><div>파일 지문 sha256 <b style="word-break:break-all">'+esc(s.sha256)+'</b></div><div>읽은 방식 <b>'+esc(s.reader||'')+'</b></div><div>단위 <b>'+esc(s.unit)+'</b></div>':'<div>원본 파일 <b>없음</b></div>')
  +'<div>수치의 출처 <b>형상에서 잰 값</b>(크기·면적·부피). 응력·온도·변위 등 물리 해석 값은 없습니다.</div></div>'
  +((T.notes||[]).filter(n=>p&&String(n.part_id)===String(p.id)).map(n=>'<div class="note">메모 '+esc(n.at)+' · '+esc(n.text)+'</div>').join(''));
 /* 이력 */
 const R=T.runs||[];$('gruns').innerHTML=R.map(r=>'<li>'+esc(r.at.slice(11))+' · '+(r.part_id!=null?'부위 '+esc(r.part_id):'대상')+' · <b>'+esc(r.reason||r.state)+'</b></li>').join('')||'<li class="note" style="list-style:none;margin-left:-18px">계산 이력 없음</li>';
 $('grunsnote').textContent='대화 '+((T.chat||[]).length)+'건 · 메모 '+((T.notes||[]).length)+'건 저장됨';
 /* 선택 부위 상자(끌어도 화면 배치만 바뀐다) */
 const bx=$('gbox');bx.hidden=!p;if(p){bx.innerHTML='<b>'+esc(p.name)+'</b>'+fmt(p.bbox[3]-p.bbox[0],1)+' × '+fmt(p.bbox[4]-p.bbox[1],1)+' × '+fmt(p.bbox[5]-p.bbox[2],1)+' mm<br><span class="note">끌어서 위치만 옮깁니다(값·선택은 그대로)</span>'}
 const seg=$('gws').dataset.aux;for(const b of $('gseg').querySelectorAll('button'))b.setAttribute('aria-pressed',String(b.dataset.aux===seg))}
async function after(r){if(r.status===409&&r.j.current_revision!=null){$('gcalcmsg')&&($('gcalcmsg').textContent='다른 곳에서 먼저 저장했습니다. 최신 내용을 불러왔습니다.')}await reload()}
async function reload(){const seq=++W.seq;const j=await fetch(api('/api/target?id='+encodeURIComponent(TID))).then(r=>r.json());if(seq!==W.seq)return;W.T=j;paint()}
async function workspace(){document.body.dataset.mode='gen';$('gws').hidden=false;$('gws').dataset.aux=matchMedia('(max-width:1000px)').matches?'tree':'none';
 const j=await fetch(api('/api/target?id='+encodeURIComponent(TID))).then(r=>r.json().then(x=>({ok:r.ok,x})));
 if(!j.ok){$('gwho').innerHTML='<b>대상을 열지 못했습니다</b><div class="note">'+esc(j.x.error||'')+'</div><a href="'+location.pathname+'">시작 화면으로</a>';return}
 W.T=j.x;const V=new window.PhysViewer($('gcv'),{onPick:h=>pick(h)});W.V=V;
 if(V.ok&&W.T.parts.length){const m=build(W.T);W.mesh=m;V.setMeshes([m]);const bb=bboxOf(m);V.fit(bb);V.floorY=bb[1]-Math.max(2,(bb[4]-bb[1])*0.02)}
 else if(!W.T.parts.length){$('gcv').style.background='#eef3f8'}
 $('gform').onsubmit=async ev=>{ev.preventDefault();const t=$('gin').value.trim();if(!t)return;$('gsend').disabled=true;const r=await jpost({action:'chat',id:TID,part_id:W.sel,text:t,base_revision:W.T.revision});$('gsend').disabled=false;if(r.ok)$('gin').value='';await after(r)};
 $('gin').onkeydown=ev=>{if(ev.key==='Enter'&&!ev.shiftKey&&!ev.isComposing){ev.preventDefault();$('gform').requestSubmit()}};
 $('gnote').onclick=async()=>{const t=$('gin').value.trim();if(!t||W.sel==null)return;const r=await jpost({action:'note',id:TID,part_id:W.sel,text:t,base_revision:W.T.revision});if(r.ok)$('gin').value='';await after(r)};
 for(const b of $('gseg').querySelectorAll('button'))b.onclick=()=>{const a=$('gws').dataset.aux===b.dataset.aux?'none':b.dataset.aux;$('gws').dataset.aux=a;paint()};
 {const bx=$('gbox');let d=null;bx.addEventListener('pointerdown',e=>{d={x:e.clientX-bx.offsetLeft,y:e.clientY-bx.offsetTop};bx.setPointerCapture(e.pointerId)});bx.addEventListener('pointermove',e=>{if(!d)return;bx.style.left=Math.max(0,e.clientX-d.x)+'px';bx.style.top=Math.max(0,e.clientY-d.y)+'px'});bx.addEventListener('pointerup',()=>{d=null})}
 window.__gen={W,select,reload};paint()}
addEventListener('DOMContentLoaded',()=>{if(TID)workspace();else if(ENTRY)entry()});
window.__genEntry=ENTRY;
})();
"""
