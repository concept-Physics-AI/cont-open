"""Physics 화면 개편(시안 P01·P02·P03) 화면 층. 계산·저장·서버 호출은 하지 않는다(app_js의 기존 경로만 쓴다).

- 모드(구조/물리/차이)는 기존 보기 탭(실물/해석)을 누르는 것과 같다. 계산 입력을 바꾸지 않는다.
- 관측과 예측 패널: 관측은 아직 화면에 연결되지 않았다(연결 전). 차이 목록은 `window.__physUi.setDifferences()`로만 채운다.
- 숨은 물리 후보는 '가설'이며 확률·원인 확정을 쓰지 않는다.
- 변경안(P03): 미리보기는 화면 안에서만 계산한다(원본·계산 불변). 적용은 기존 대화 전송 경로(서버 검증·sendGate)를 그대로 쓴다.
"""

REDESIGN_JS = r"""
(function(){'use strict';
const $=id=>document.getElementById(id);
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const P=()=>window.__phys;
const UI={diffs:[],selDiff:null,plan:null,pending:null};

/* ---------- 접기/펼치기(왼쪽 조건 · 오른쪽 AI) ---------- */
function fold(which,open){const m=$('mainGrid');m.dataset[which]=open?'open':'closed';
 const btn=$(which==='rail'?'railtoggle':'aitoggle');btn.setAttribute('aria-expanded',String(open));
 btn.textContent=which==='rail'?(open?'조건 접기':'조건 펼치기'):(open?'AI 접기':'AI 펼치기');
 btn.title=open?'접기':'펼치기';
 const P0=P();if(P0&&P0.V1){requestAnimationFrame(()=>{P0.V1.dirty=true;P0.V2&&(P0.V2.dirty=true)});setTimeout(()=>{P0.V1.dirty=true},260)}}
function wireFold(){$('railtoggle').onclick=()=>fold('rail',$('mainGrid').dataset.rail!=='open');$('aitoggle').onclick=()=>fold('ai',$('mainGrid').dataset.ai!=='open')}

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
 $('planprev').innerHTML='<b>미리보기</b> — 아직 적용하지 않았습니다(원본·계산 그대로)<br>'+esc(t)+'<br><span class="note">결과 변화는 적용 후 다시 계산한 값으로만 보입니다.</span>';
 $('planapply').disabled=false}
function clearPlan(){UI.plan=null;$('planin').value='';$('planapply').disabled=true;paintPlan()}
function applyPlan(){const r=planRef(),k=r&&PLAN[r.type],pl=UI.plan;if(!k||!pl)return;
 const now=planSnap(r);
 if(!now||now.type!==pl.snap.type||now.id!==pl.snap.id||now.cur!==pl.snap.cur||now.at!==pl.snap.at){UI.plan=null;$('planapply').disabled=true;$('planprev').textContent='미리본 뒤에 선택이나 현재 값이 바뀌어 적용하지 않았습니다. 변경안을 다시 확인하세요.';return}
 const n0=document.querySelectorAll('#msgs .m').length,u0=document.querySelectorAll('#msgs .m.u').length,at0=now.at;
 $('chatin').value=k.cmd(fmtN(pl.v));$('chatform').requestSubmit();
 setTimeout(()=>{const u1=document.querySelectorAll('#msgs .m.u').length;
  if(u1>u0){UI.pending={at0,type:now.type,id:now.id,before:pl.snap.cur,after:pl.v,unit:k.unit};markRecalc(true,'변경을 요청했습니다. 결과가 아직 이전 조건 기준입니다 — 재계산 필요');UI.plan=null;$('planapply').disabled=true}
  else{$('planprev').textContent='보내지지 않아 적용하지 않았습니다(서버 연결·진행 중 요청을 확인하세요). 변경안은 그대로 둡니다.'}},120)}
function markRecalc(on,msg){const e=$('plannote');e.hidden=!on;e.textContent=on?msg:'';e.dataset.state=on?'need':'';document.body.dataset.recalc=on?'need':''}
function watchRecalc(){setInterval(()=>{const S=P()&&P().S;if(!S||!UI.pending)return;
 if((S.dataAt||'')!==UI.pending.at0){const pd=UI.pending;UI.pending=null;markRecalc(true,'반영됨: 새 계산 결과로 바뀌었습니다.');$('plannote').dataset.state='done';setTimeout(()=>{if(!UI.pending)markRecalc(false)},6000);paintPlan()}
 else{const last=document.querySelector('#msgs .m:last-child');if(last&&last.classList.contains('e')){UI.pending=null;markRecalc(true,'적용되지 않았습니다(요청이 거절되거나 실패). 원본은 그대로입니다.');$('plannote').dataset.state='fail'}}},400)}
function wirePlan(){$('planin').oninput=previewPlan;$('planin').onkeydown=ev=>{if(ev.key==='Enter'){ev.preventDefault();if(!$('planapply').disabled)applyPlan();else previewPlan()}};
 $('planapply').onclick=applyPlan;$('plancancel').onclick=clearPlan;
 const poll=()=>{paintPlan()};setInterval(poll,300);watchRecalc()}

function init(){wireFold();wireMode();wireObs();wireHyp();wireAdd();wirePlan();paintDiffs();paintMode();
 window.__physUi={UI,setMode,fold,openObs,previewPlan,applyPlan,
  setDifferences(list){UI.diffs=Array.isArray(list)?list.slice():[];UI.selDiff=null;$('hypPanel').hidden=true;paintDiffs()}}}
addEventListener('DOMContentLoaded',init);
})();
"""
