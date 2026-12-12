"""Physics 화면 개편(시안 P01·P02·P03) 화면 층. 계산·저장·서버 호출은 하지 않는다(app_js의 기존 경로만 쓴다).

- 모드(구조/물리/차이)는 기존 보기 탭(실물/해석)을 누르는 것과 같다. 계산 입력을 바꾸지 않는다.
- 관측과 예측 패널: 관측은 아직 화면에 연결되지 않았다(연결 전). 차이 목록은 `window.__physUi.setDifferences()`로만 채운다.
- 숨은 물리 후보는 '가설'이며 확률·원인 확정을 쓰지 않는다.
- 변경안(P03): 미리보기는 화면 안에서만 계산한다(원본·계산 불변). 요청은 기존 대화 전송 경로(서버 검증·sendGate)를 그대로 쓰고, 진행은 요청 ID로 짝지은 단계(접수·반영·계산 중·완료·거절·실패)로만 보인다.
"""

REDESIGN_JS = r"""
(function(){'use strict';
const $=id=>document.getElementById(id);
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const P=()=>window.__phys;
const UI={diffs:[],selDiff:null,plan:null,req:null};

/* ---------- 접기/펼치기(왼쪽 조건 · 오른쪽 AI) ---------- */
function aux(which){const m=$('mainGrid');const cur=m.dataset.aux;const next=(which===cur)?'none':which;m.dataset.aux=next;
 for(const b of document.querySelectorAll('#auxSeg button')){const on=b.dataset.aux===next;b.setAttribute('aria-pressed',String(on));b.setAttribute('aria-expanded',String(on))}
 if(next!=='none'&&window.matchMedia('(max-width:1000px)').matches){const el=$(next==='cond'?'rail':'aiside');el&&el.scrollIntoView({block:'nearest'})}
 const P0=P();if(P0&&P0.V1){requestAnimationFrame(()=>{P0.V1.dirty=true;P0.V2&&(P0.V2.dirty=true)});setTimeout(()=>{P0.V1.dirty=true},260)}}
function wireFold(){for(const b of document.querySelectorAll('#auxSeg button'))b.onclick=()=>aux(b.dataset.aux);
 const mark=(id,tab)=>{const e=$(id),b=document.querySelector('#auxSeg button[data-aux="'+tab+'"]');if(!e||!b)return;const f=()=>{if(e.hidden)b.removeAttribute('data-alert');else b.setAttribute('data-alert','1')};f();new MutationObserver(f).observe(e,{attributes:true,attributeFilter:['hidden']})};
 mark('savebar','chat');mark('resbar','evid')}

/* ---------- 모드: 구조 / 물리 / 차이 ---------- */
function tabBtn(t){return document.querySelector('#tabs button[data-tab="'+t+'"]')}
function paintMode(){const S=P()&&P().S;if(!S)return;const diff=$('stage').dataset.diff==='1';
 const cur=diff?'diff':(S.tab==='struct'?'struct':'phys');
 for(const b of document.querySelectorAll('#modeSeg button'))b.setAttribute('aria-pressed',String(b.dataset.mode===cur));
 $('diffchip').hidden=!diff}
function setMode(m){const S=P()&&P().S;if(!S||!S.data)return;
 if(m==='struct'){$('stage').dataset.diff='0';const b=tabBtn('struct');b&&b.click()}
 else if(m==='phys'){$('stage').dataset.diff='0';const b=tabBtn('field');b&&b.click()}
 else{$('stage').dataset.diff='1';if(S.tab==='struct'){const b=tabBtn('field');b&&b.click()}openObs(true)}
 paintMode()}
function wireMode(){for(const b of document.querySelectorAll('#modeSeg button'))b.onclick=()=>setMode(b.dataset.mode);
 new MutationObserver(paintMode).observe($('tabs'),{subtree:true,attributes:true,attributeFilter:['aria-pressed']})}

/* ---------- 관측과 예측 패널 ---------- */
function openObs(on){const d=$('obsPanel');d.open=!!on;$('cmpbtn').setAttribute('aria-expanded',String(!!on));$('obsbtn').setAttribute('aria-expanded',String(!!on))}
function wireObs(){const d=$('obsPanel');d.addEventListener('toggle',()=>{$('cmpbtn').setAttribute('aria-expanded',String(d.open));$('obsbtn').setAttribute('aria-expanded',String(d.open))});
 $('obsbtn').onclick=()=>{openObs(true);d.scrollIntoView({block:'nearest'});$('obsconnect').focus()};
 $('cmpbtn').onclick=()=>openObs(!d.open)}
function paintDiffs(){const L=$('difflist');
 if(!UI.diffs.length){L.innerHTML='<p class="note" id="diffempty">연결된 관측이 없어 고를 차이가 없습니다. 관측이 연결되면 차이 지점이 여기에 나타납니다. 예측 곡선은 아래 \'예측 그래프·수치\'에서 봅니다.</p>';$('hypbtn').disabled=true;return}
 L.innerHTML=UI.diffs.map(d=>'<button type="button" class="diffitem" data-id="'+esc(d.id)+'" aria-pressed="'+String(UI.selDiff===d.id)+'"><b>'+esc(d.label)+'</b> <span>'+esc(d.where||'')+'</span> <span class="val">관측−예측 '+esc(d.signed)+' '+esc(d.unit||'')+'</span>'+(d.synthetic?' <span class="tag">합성 데이터</span>':'')+'</button>').join('');
 for(const b of L.querySelectorAll('button'))b.onclick=()=>selectDiff(b.dataset.id);
 $('hypbtn').disabled=UI.selDiff==null}
function selectDiff(id){UI.selDiff=UI.selDiff===id?null:id;$('hypPanel').hidden=true;paintDiffs()}
const HYP={beam:[['하중의 크기나 위치가 입력과 다름','실제 하중 조건을 다시 확인하고, 같은 위치에서 하중만 바꿔 관측과 맞는지 비교'],['지지 조건이 단순지지와 다름','지지부 고정 정도를 바꾼 계산과 비교'],['재료 탄성계수 편차','같은 부재의 물성 시험값으로 다시 계산'],['측정 쪽 원인(센서 위치·보정·단위)','센서 위치·보정 기록을 확인하고 다른 센서와 대조']],
 heat:[['표면 열전달 조건이 입력과 다름','경계 조건을 바꾼 계산과 관측 곡선을 비교'],['결합부·접촉부의 열 저항 차이','접촉 조건을 바꾼 계산과 비교'],['재료 물성 편차','같은 재료의 물성 시험값으로 다시 계산'],['측정 쪽 원인(센서 위치·지연·보정)','센서 위치·시간 지연 기록을 확인하고 다른 센서와 대조']]};
function showHyp(){const S=P().S,d=UI.diffs.find(x=>x.id===UI.selDiff);if(!d)return;
 const list=HYP[S.kind==='beam'?'beam':'heat'];
 $('hypsrc').textContent='선택한 차이: '+d.label+(d.where?' · '+d.where:'')+' (관측−예측 '+d.signed+' '+(d.unit||'')+')'+(d.synthetic?' — 합성 데이터로 만든 테스트용 응답입니다.':'');
 $('hyplist').innerHTML=list.map((h,i)=>'<li><span class="tag hyp">가설 '+(i+1)+'</span> <b>'+esc(h[0])+'</b><div class="note">확인 방법: '+esc(h[1])+'</div></li>').join('');
 $('hypPanel').hidden=false}
function wireHyp(){$('hypbtn').onclick=showHyp;$('hypclose').onclick=()=>{$('hypPanel').hidden=true;$('hypbtn').focus()}}

/* ---------- + 물리 ---------- */
function wireAdd(){const b=$('addphysb'),m=$('addphys');
 const set=o=>{m.hidden=!o;b.setAttribute('aria-expanded',String(o))};
 b.onclick=()=>set(m.hidden);
 for(const x of m.querySelectorAll('button[data-kind]'))x.onclick=()=>{const c=document.querySelector('#cases button[data-kind="'+x.dataset.kind+'"]');c&&c.click();set(false);b.focus()};
 addEventListener('keydown',ev=>{if(ev.key==='Escape'&&!m.hidden){set(false);b.focus()}});
 document.addEventListener('click',ev=>{if(!m.hidden&&!m.contains(ev.target)&&ev.target!==b)set(false)})}

/* ---------- P03 변경안 ---------- */
const PLAN={load:{unit:'N',cmd:v=>v+'N으로',cur:(S,r)=>{const p=S.data.geometry.parts[S.sel];return p&&typeof p.magnitude_N==='number'?p.magnitude_N:null},nm:'하중 크기'},
 hole:{unit:'mm',cmd:v=>'지름 '+v+'mm',cur:(S,r)=>{const h=P().CH.holes[r.index-1];return h&&typeof h.d==='number'?h.d:null},nm:'구멍 지름'},
 feature:{unit:'mm',cmd:v=>'반지름을 '+v+'mm로',cur:()=>null,nm:'CAD 연산 값'},
 edge:{unit:'°C',cmd:v=>'가장자리를 '+v+'도로',cur:()=>null,nm:'가장자리 고정 온도'}};
function planRef(){const p=P();if(!p||!p.S.data)return null;try{return p.selRef()}catch(e){return null}}
function fmtN(x){return x==null?'—':String(Math.round(x*1000)/1000)}
function planSnap(r){const S=P().S,k=r&&PLAN[r.type];if(!k)return null;return{type:r.type,id:r.id||r.ref||String(r.index||''),cur:k.cur(S,r),at:S.dataAt||''}}
function paintPlan(){const r=planRef(),box=$('planBox');
 if(!r||r.type==='plate'||r.type==='point'){box.hidden=true;UI.plan=null;return}
 box.hidden=false;const k=PLAN[r.type];$('plantarget').textContent=r.label||'';
 if(!k){$('plancur').textContent='—';$('planin').disabled=true;$('planunit').textContent='';$('planapply').disabled=true;
  $('planprev').textContent='이 대상은 변경안 상자에서 아직 만들 수 없습니다(연결 전). 선택 팝업이나 대화로 요청하세요. 요청은 서버에서 한 번 더 검증됩니다.';return}
 const snap=planSnap(r);$('planin').disabled=false;$('planunit').textContent=k.unit;
 $('plancur').textContent=snap.cur==null?'조건 패널에서 확인':fmtN(snap.cur)+' '+k.unit;
 if(!UI.plan||UI.plan.snap.type!==snap.type||UI.plan.snap.id!==snap.id){UI.plan=null;$('planin').value='';$('planprev').textContent='변경안을 입력하면 현재 값과 나란히 보여 줍니다. 미리보기는 원본과 계산을 바꾸지 않습니다.';$('planapply').disabled=true}}
function previewPlan(){const r=planRef(),k=r&&PLAN[r.type];if(!k)return;const raw=$('planin').value.trim(),v=Number(raw);
 if(raw===''||!isFinite(v)){UI.plan=null;$('planapply').disabled=true;$('planprev').textContent='숫자를 입력하세요.';return}
 const snap=planSnap(r);UI.plan={snap,v};
 let t='현재 '+(snap.cur==null?'(조건 패널 참고)':fmtN(snap.cur)+' '+k.unit)+'  →  변경안 '+fmtN(v)+' '+k.unit;
 if(snap.cur!=null&&snap.cur!==0)t+=' · 현재의 '+fmtN(v/snap.cur)+'배';
 $('planprev').innerHTML='<b>미리보기</b> — 아직 요청하지 않았습니다(원본·계산 그대로)<br>'+esc(t)+'<br><span class="note">결과 변화는 요청이 서버에서 처리되고 계산이 끝난 값으로만 보입니다.</span>';
 $('planapply').disabled=false}
function clearPlan(){UI.plan=null;$('planin').value='';$('planapply').disabled=true;paintPlan()}
function reqActive(){const q=UI.req;return !!q&&(q.phase==='accepted'||q.phase==='reflected'||q.phase==='calc')}
/* 변경 요청은 요청 ID로 짝지은 단계로만 보인다: 요청 접수 → 변경 반영 → 계산 중 → 계산 완료 / 거절·실패.
   말풍선 수, 화면 새로고침 시각, 다른 계산(슬라이더 등)의 결과로는 완료로 올리지 않는다. */
function curOf(q){const r=planRef();if(!r||r.type!==q.type)return{ok:false};const sn=planSnap(r);return{ok:sn&&sn.id===q.id,cur:sn&&sn.cur}}
function paintReq(){const q=UI.req,ol=$('planstages'),n=$('plannote');
 if(!q){ol.hidden=true;n.hidden=true;n.textContent='';n.dataset.state='';document.body.dataset.recalc='';return}
 ol.hidden=false;ol.dataset.phase=q.phase;const order=['accepted','reflected','calc','done'];const at=order.indexOf(q.phase);
 for(const li of ol.querySelectorAll('li')){const k=li.dataset.s;const cur=(k===q.phase)||(k==='rejected'&&(q.phase==='failed'||q.phase==='stale'||q.phase==='unconfirmed'));
  li.setAttribute('aria-current',cur?'step':'false');li.classList.toggle('past',at>=0&&order.indexOf(k)>=0&&order.indexOf(k)<at)}
 n.hidden=false;n.textContent=q.msg||'';n.dataset.state=q.phase==='done'?'done':reqActive()?'need':'fail';
 document.body.dataset.recalc=reqActive()?'need':''}
function setReq(patch){if(!UI.req)return;Object.assign(UI.req,patch);paintReq()}
function onChat(ev){const d=ev.detail,q=UI.req;if(!q||d.rid!==q.rid||!reqActive())return;   // 다른 요청·다른 창의 사건은 이 변경 요청을 끝내지 않는다
 if(d.phase==='sent'){setReq({phase:'accepted',msg:'요청을 보냈습니다. 서버 응답을 기다리는 중 — 현재 결과는 요청 전 값('+fmtN(q.before)+' '+q.unit+') 기준입니다.'})}
 else if(d.phase==='reply'&&d.ok){setReq({phase:'reflected',msg:'서버가 변경을 받아들였습니다. 화면과 계산 결과를 맞추는 중입니다.'})}
 else if(d.phase==='stale'){setReq({phase:'stale',msg:'다른 요청이 먼저 이 창의 대화를 이어받아 이 요청의 결과는 확인하지 못했습니다(완료로 보지 않음). 현재 값과 결과 표시를 확인하고 다시 요청하세요.'});$('planapply').disabled=!UI.plan}
 else if(d.phase==='failed'){setReq({phase:'failed',msg:'요청을 끝까지 확인하지 못했습니다: '+(d.why||'연결 오류')+'. 변경이 서버에 반영됐는지는 확인되지 않았습니다 — 조건과 결과를 확인하세요. 변경안은 그대로 둡니다.'});$('planapply').disabled=!UI.plan}
 else if(d.phase==='rejected'){const c=curOf(q);setReq({phase:'rejected',msg:'거절·실패: '+(d.status===409?'다른 창이나 이전 요청과 충돌해 적용하지 않았습니다. ':'')+(d.why?d.why+' ':'')+'요청은 적용하지 않았고 '+(c.ok?'현재 값은 '+fmtN(c.cur)+' '+q.unit+'입니다. ':'')+'변경안은 그대로 둡니다.'});$('planapply').disabled=!UI.plan}
 else if(d.phase==='applied'){
  if(d.echo!==q.rid){setReq({phase:'unconfirmed',msg:'서버가 이 요청의 ID를 확인해 주지 않아 완료로 보지 않습니다. 조건과 결과를 직접 확인하세요.'});$('planapply').disabled=!UI.plan;return}
  q.res={result_id:d.result_id,geom_version:d.geom_version,has_payload:d.has_payload};
  q.until=Date.now()+30000;if(!verifyReq())setReq({phase:'calc',msg:'변경은 반영됐습니다. 새 조건의 계산 결과를 기다리는 중 — 확인되기 전까지 화면의 결과는 이 요청의 결과로 보지 않습니다.'})}}
/* 완료 조건: 이 요청의 응답이 가져온 결과 ID가 지금 표시된 결과의 ID와 같고, 대상·기준 리비전·값이 이 요청과 같을 때만 */
function verifyReq(){const q=UI.req,p=P();if(!q||!q.res||!p)return false;const S=p.S,rr=S.data&&S.data.result_ref,r=q.res;const c=curOf(q);
 const resOk=!!(rr&&rr.result_id)&&!!r.has_payload&&!!r.result_id&&rr.result_id===r.result_id;   /* 응답이 결과를 싣지 않았거나 결과 ID가 없으면 '이전과 다른 결과'로 대신 확인하지 않는다 */
 const revOk=!!r.geom_version&&p.CH.gver===r.geom_version;   /* 응답에 기준 개정이 없으면 일치로 보지 않는다 */
 const valOk=c.ok&&c.cur===q.after;
 if(resOk&&revOk&&valOk&&!S.busy){setReq({phase:'done',msg:'계산 완료: '+q.nm+' '+fmtN(q.before)+' → '+fmtN(q.after)+' '+q.unit+' · 결과 '+String(rr.result_id).slice(0,10)+' · 기준 '+String(r.geom_version).slice(0,8)+' (이 요청의 결과와 일치)'});UI.plan=null;$('planin').value='';$('planapply').disabled=true;paintPlan();return true}
 return false}
function checkReq(){const q=UI.req;if(!q||q.phase!=='calc'||!q.res)return;if(verifyReq())return;
 if(Date.now()>q.until){setReq({phase:'unconfirmed',msg:'계산 결과가 이 요청과 일치하는지 확인하지 못했습니다(대상·값·결과 ID 불일치 또는 결과 없음). 완료로 보지 않습니다. 조건과 결과를 확인하세요.'});$('planapply').disabled=!UI.plan}}
function applyPlan(){const r=planRef(),k=r&&PLAN[r.type],pl=UI.plan;if(!k||!pl||reqActive())return;
 const now=planSnap(r);
 if(!now||now.type!==pl.snap.type||now.id!==pl.snap.id||now.cur!==pl.snap.cur||now.at!==pl.snap.at){UI.plan=null;$('planapply').disabled=true;$('planprev').textContent='미리본 뒤에 선택이나 현재 값이 바뀌어 요청하지 않았습니다. 변경안을 다시 확인하세요.';return}
 const rid='plan-'+Date.now().toString(36)+'-'+Math.random().toString(36).slice(2,6),rr0=P().S.data&&P().S.data.result_ref;
 UI.req={rid,phase:'accepted',type:now.type,id:now.id,nm:k.nm,before:pl.snap.cur,after:pl.v,unit:k.unit,result0:rr0&&rr0.result_id||null,msg:'요청을 보내는 중입니다.',res:null};
 $('planapply').disabled=true;window.__nextRid=rid;$('chatin').value=k.cmd(fmtN(pl.v));$('chatform').requestSubmit();
 if(window.__nextRid===rid){window.__nextRid=null;UI.req=null;paintReq();$('planapply').disabled=false;$('planprev').textContent='보내지지 않았습니다(진행 중인 요청이 있거나 서버 연결을 확인하세요). 변경안은 그대로 둡니다.';return}
 paintReq()}
function wirePlan(){$('planin').oninput=previewPlan;$('planin').onkeydown=ev=>{if(ev.key==='Enter'){ev.preventDefault();if(!$('planapply').disabled)applyPlan();else previewPlan()}};
 $('planapply').onclick=applyPlan;$('plancancel').onclick=clearPlan;document.addEventListener('phys-chat',onChat);
 const poll=()=>{paintPlan();checkReq()};setInterval(poll,300)}

/* ---------- 작업 헤더(대상·개정·결과 상태 한 줄, 주 동작 하나, 더보기) ----------
   주 동작은 기존 단추(조건 적용·적용한 조건으로 계산·계산·FAB에 담기)를 그대로 누르는 것이다. 새 저장·계산 경로를 만들지 않는다. */
const KINDN={beam:'보 3D 해석',heat:'열판 해석'};
function headNow(){const p=P();if(!p||!p.S)return null;const S=p.S,d=S.data,k=KINDN[S.kind]||'물리 검토';
 const ap=$('condapply'),cc=$('condcalc'),rc=$('recalcnow'),pin=$('fabpin'),pn=($('fabpinnote')||{}).textContent||'';
 let meta=[],prim=null;
 if(p.CH&&p.CH.rev)meta.push('세션 개정 '+p.CH.rev);
 if(!d)meta.push('결과 없음');
 else if(cc)meta.push('이전 조건의 결과');
 else meta.push('최신 결과');
 const n=Object.keys(S.draft||{}).length;if(n)meta.push('적용 전 '+n+'개');
 if(ap)prim={t:'조건 적용',el:ap};else if(cc)prim={t:'적용한 조건으로 계산',el:cc};
 else if(!d&&rc&&!rc.disabled)prim={t:'계산',el:rc};
 else if(d&&pin&&!/담았습니다|담겨 있습니다/.test(pn))prim={t:'FAB에 담기',el:pin};
 return{title:k,meta:meta.join(' · '),prim}}
function paintHead(){const h=headNow();if(!h)return;const t=$('wh_title'),m=$('wh_meta'),b=$('wh_primary');
 if(t.textContent!==h.title)t.textContent=h.title;if(m.textContent!==h.meta)m.textContent=h.meta;
 if(!h.prim){b.hidden=true;b.__el=null;return}b.hidden=false;b.__el=h.prim.el;if(b.textContent!==h.prim.t)b.textContent=h.prim.t}
function wireHead(){const b=$('wh_primary');b.onclick=()=>{const el=b.__el;if(el&&document.contains(el))el.click()};
 const tt=$('treetoggle');tt.onclick=()=>{const m=$('mainGrid'),on=m.dataset.tree!=='open';m.dataset.tree=on?'open':'';tt.setAttribute('aria-expanded',String(on))};
 const mo=$('whmore');addEventListener('keydown',ev=>{if(ev.key==='Escape'&&mo.open){mo.open=false;mo.querySelector('summary').focus()}});
 document.addEventListener('click',ev=>{if(mo.open&&!mo.contains(ev.target))mo.open=false});
 setInterval(paintHead,300);paintHead()}

function init(){wireFold();wireMode();wireObs();wireHyp();wireAdd();wirePlan();wireHead();paintDiffs();paintMode();
 window.__physUi={UI,setMode,aux,openObs,previewPlan,applyPlan,reqActive,
  setDifferences(list){UI.diffs=Array.isArray(list)?list.slice():[];UI.selDiff=null;$('hypPanel').hidden=true;paintDiffs()}}}
addEventListener('DOMContentLoaded',init);
})();
"""
