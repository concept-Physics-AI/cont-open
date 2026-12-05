"""검토 탭 줄(화면 층). 열린 세션이 Studio 프로젝트에 연결돼 있을 때만 나타난다. 계산·모형 호출을 하지 않는다(서버 /api/reviews의 읽기·복제·이름 바꾸기만 쓴다).

- 기본 화면은 그대로: 큰 장면 하나 + 보조 패널 하나. 여러 검토는 탭으로 바꿔 연다(검토마다 세션이 따로라 조건·대화·결과·선택이 섞이지 않는다).
- 전환 중에 이 검토의 계산·저장이 진행 중이면 끝나서 이 검토 세션에 저장된 뒤에만 이동한다(늦게 도착한 응답이 다른 검토 화면을 덮을 수 없다). 기다리다 시간이 지나면 이동하지 않고 알린다.
- 비교는 사용자가 누를 때만, 두 검토를 골라 저장된 값을 나란히 보여 준다. 같은 형상 개정·단위·대상일 때만 차이를 보이고 아니면 이유를 적는다. 3D 장면을 둘 동시에 그리는 분할은 아직 없다.
"""

REVIEWS_JS = r"""
(function(){'use strict';
 const q=new URLSearchParams(location.search),sid=q.get('session');if(!sid)return;
 let API='';try{API=JSON.parse(document.getElementById('cfg').textContent).api_base||''}catch(e){}
 const $=id=>document.getElementById(id);
 const el=(t,txt,css)=>{const e=document.createElement(t);if(txt!=null)e.textContent=txt;if(css)e.style.cssText=css;return e};
 const get=async u=>{const r=await fetch(API+u);let j={};try{j=await r.json()}catch(e){}return{ok:r.ok,j}};
 const post=async b=>{const r=await fetch(API+'/api/reviews',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});let j={};try{j=await r.json()}catch(e){}return{ok:r.ok,j}};
 let project=null,list=[],busy=false;
 const bar=el('nav',null,'display:none;gap:6px;align-items:center;padding:6px 12px;border-bottom:1px solid #d7dde2;overflow-x:auto;white-space:nowrap');bar.id='revbar';bar.setAttribute('aria-label','검토');
 const tabs=el('span',null,'display:inline-flex;gap:4px');tabs.id='revtabs';tabs.setAttribute('role','tablist');
 const note=el('span',null,'font-size:12px;color:#51606b;margin-left:6px');note.id='revnote';note.setAttribute('role','status');note.setAttribute('aria-live','polite');
 const mk=(id,t)=>{const b=el('button',t);b.type='button';b.id=id;return b};
 const bNew=mk('revnew','＋ 새 검토(복제)'),bRen=mk('revren','이름 바꾸기'),bCmp=mk('revcmp','비교'),bRun=mk('revrun','실행'),bChk=mk('cadchk','입력 확인'),bCan=mk('revcancel','실행 취소 요청');bCan.style.display='none';
 bar.append(tabs,bNew,bRen,bCmp,bRun,bChk,bCan,note);
 const panel=el('div',null,'display:none;padding:10px 12px;border-bottom:1px solid #d7dde2;background:#fafbfc');panel.id='revpanel';
 const main=$('mainGrid');if(!main||!main.parentNode)return;main.parentNode.insertBefore(panel,main);main.parentNode.insertBefore(bar,panel);
 const say=t=>{note.textContent=t||''};
 const active=()=>list.find(r=>r.session_id===sid)||null;
 const RUNTXT={queued:'⏳ 대기 중(앞선 계산이 끝나면 시작)',cancelled:'⚠ 취소됨(엔진 시작 전)',history_trimmed:'이력 정리됨',running:'⏳ 실행 중',done:'✓ 실행 완료',late:'⚠ 이전 조건의 결과 도착(이력)',failed:'✕ 실행 실패',interrupted:'✕ 중단됨(서버 재시작)',cancelled_late:'⚠ 취소 뒤 결과 도착(이력)'};
 const label=r=>r.name+(r.validity==='stale'?' · 오래됨':'')+(r.has_result?'':' · 결과 없음')+(r.run&&RUNTXT[r.run.state]?' · '+RUNTXT[r.run.state]:'');
 const sel=el('select');sel.id='revsel';sel.setAttribute('aria-label','검토 선택');sel.style.cssText='display:none;min-height:44px;max-width:100%';
 bar.insertBefore(sel,bNew);sel.onchange=()=>{const r=list.find(x=>x.review_id===sel.value);if(r)go(r)};
 const css=el('style','@media (max-width:480px){#revsw{display:flex!important}#revtabs{display:none!important}#revsel{display:inline-block!important}#revbar{flex-wrap:wrap}#revbar button{min-height:44px}.revside{display:none}.revside.on{display:block}}');document.head.appendChild(css);
 function paintSel(){sel.textContent='';for(const r of list){const o=el('option',label(r));o.value=r.review_id;if(r.session_id===sid)o.selected=true;sel.appendChild(o)}}
 tabs.addEventListener('keydown',e=>{const t=[...tabs.querySelectorAll('[role=tab]')],i=t.indexOf(document.activeElement);if(i<0)return;let n=-1;
  if(e.key==='ArrowRight')n=(i+1)%t.length;else if(e.key==='ArrowLeft')n=(i-1+t.length)%t.length;else if(e.key==='Home')n=0;else if(e.key==='End')n=t.length-1;
  if(n>=0){e.preventDefault();t.forEach((x,k)=>x.tabIndex=k===n?0:-1);t[n].focus()}});
 function paintTab(b,r){b.textContent=label(r);b.setAttribute('aria-selected',String(r.session_id===sid));b.style.fontWeight=r.session_id===sid?'700':'';b.style.borderColor=r.session_id===sid?'#1f6f78':'';
   if(r.validity==='stale')b.dataset.stale='1';else delete b.dataset.stale;
   b.title=(r.cloned_from?'복제한 검토(원본 '+r.cloned_from.review_id+')':'')+(r.validity==='stale'?' 조건이 바뀌어 결과가 현재 조건의 결과가 아닙니다. 자동으로 다시 계산하지 않습니다.':'');b.onclick=()=>go(r)}
 function paint(){// 필요한 탭 노드만 갱신한다(방향키로 옮긴 포커스·열린 선택칸·작성 중 패널을 깨지 않는다)
  const have={};for(const t of [...tabs.querySelectorAll('[role=tab]')])have[t.dataset.reviewId]=t;const ids=new Set(list.map(r=>r.review_id));
  for(const k of Object.keys(have))if(!ids.has(k))have[k].remove();
  const focused=document.activeElement&&document.activeElement.dataset?document.activeElement.dataset.reviewId:null;
  list.forEach((r,i)=>{let b=have[r.review_id];if(!b){b=el('button','');b.type='button';b.setAttribute('role','tab');b.dataset.reviewId=r.review_id;have[r.review_id]=b}
   paintTab(b,r);if(tabs.children[i]!==b)tabs.insertBefore(b,tabs.children[i]||null);
   b.tabIndex=(focused?r.review_id===focused:r.session_id===sid)?0:-1});
  if(document.activeElement!==sel)paintSel()
  const a=active(),run=a&&a.run&&(a.run.state==='running'||a.run.state==='queued');bRen.disabled=!a;bNew.disabled=!a||list.length>=12;bCmp.disabled=list.length<2;bRun.disabled=!a||run||(a.kind!=='beam'&&a.kind!=='heat');bCan.style.display=run?'':'none';bCan.disabled=!!(a&&a.run&&a.run.cancel_requested);bar.style.display='flex'}
 const stateOf=()=>{const m={};for(const r of list)m[r.review_id]=r.run&&r.run.state;return m};
 function dirtyNow(){const P=window.__phys,c=P&&P.contract?P.contract():null;return !!(c&&(c.save.dirty||c.save.state==='saving'||c.compute.busy>0||c.compute.state==='running'))}
 async function loadResult(b){const P=window.__phys;if(!(P&&P.restoreSession)){location.reload();return}
  try{await P.restoreSession(sid);if(b)b.remove();say('이 검토의 새 결과를 불러왔습니다.')}catch(e){if(b)b.disabled=false;say('결과를 불러오지 못했습니다. 입력은 그대로 두었습니다.')}}
 async function reload(){const r=await get('/api/reviews?project='+encodeURIComponent(project));if(!r.ok){say(r.j.error||'검토 목록을 읽지 못했습니다');return}
  const before=stateOf();list=r.j.reviews||[];paint();
  const a=active(),wasActive=a&&(before[a.review_id]==='running'||before[a.review_id]==='queued');
  if(a&&wasActive&&a.run&&a.run.state!=='running'&&a.run.state!=='queued'){
   if(a.run.state==='done'){if(!dirtyNow()){await loadResult(null)}   // 작성 중인 내용이 없을 때만 바로 불러온다
    else if(!$('revload')){say('실행이 끝났습니다. 입력 중이거나 저장 중인 내용이 있어 자동으로 바꾸지 않았습니다. 아래 단추로 불러옵니다.');const b=mk('revload','결과 불러오기');b.onclick=async()=>{if(dirtyNow()){say('입력 중이거나 저장 중인 내용이 있어 불러오지 않았습니다. 저장이 끝난 뒤 다시 눌러 주세요.');return}b.disabled=true;await loadResult(b)};note.after(b)}}
   else say('이 검토의 실행이 끝났습니다('+(RUNTXT[a.run.state]||a.run.state)+').')}}
 let tick=0;setInterval(()=>{tick+=1;const act=list.some(r=>r.run&&(r.run.state==='running'||r.run.state==='queued'));if(project&&!document.hidden&&(act?tick%1===0:tick%3===0))reload().catch(()=>{})},800);
 async function settle(){// 이 검토의 계산·저장이 끝난 뒤에만 이동한다
  const P=window.__phys;if(!P||!P.contract)return true;
  for(let i=0;i<300;i++){const c=P.contract();if(!(c.compute.state==='running'||c.compute.busy>0||c.save.state==='saving'||c.save.dirty)){if(c.save.state==='failed'||c.save.stale){say('이 검토의 저장이 끝나지 않아 이동하지 않았습니다.');return false}return true}
   if(i===0)say('이 검토의 계산·저장이 끝나면 이동합니다…');await new Promise(r=>setTimeout(r,100))}
  say('계산·저장이 끝나지 않아 이동하지 않았습니다. 끝난 뒤 다시 눌러 주세요.');return false}
 async function go(r){if(r.session_id===sid||busy)return;busy=true;try{if(!(await settle()))return;location.href='?session='+encodeURIComponent(r.session_id)+'&project='+encodeURIComponent(project)}finally{busy=false}}
 const STAGE=(ok,t)=>({ok,t});
 bChk.onclick=()=>{panel.style.display='block';panel.textContent='';
  const ta=el('textarea',null,'width:100%;min-height:120px;font:12px monospace');ta.id='cadcard';ta.setAttribute('aria-label','CAD 해석 요청 카드(JSON)');ta.placeholder='조건 카드(JSON): analysis, thermal, structural …';
  const st=el('input',null,'min-width:260px');st.id='cadstep';st.setAttribute('aria-label','보관된 STEP 산출물 ID');st.placeholder='보관된 STEP 산출물 ID(step-…, 없으면 형상 검증 불가)';
  const go3=mk('cadgo','확인(계산하지 않음)'),x=mk('cadclose','닫기'),out=el('div',null,'margin-top:8px');out.id='cadout';out.setAttribute('role','status');
  x.onclick=()=>{panel.style.display='none'};
  go3.onclick=async()=>{out.textContent='';let card;try{card=JSON.parse(ta.value)}catch(e){out.textContent='카드가 올바른 JSON이 아닙니다. 계산하지 않았습니다.';return}
   const body={card};if(st.value.trim())body.step_artifact_id=st.value.trim();
   const r=await fetch(API+'/api/cad/request/check',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});let j={};try{j=await r.json()}catch(e){}
   if(!r.ok&&!j.errors){out.textContent=(j.error||'확인하지 못했습니다')+' (계산하지 않았습니다)';return}
   const inv=j.inventory,errs=j.errors||[];
   const rows=[['요청 형식',errs.length?'✕ 필드 오류 '+errs.length+'건: '+errs.map(e=>(e.field||'')+' '+(e.message||'')).join(' / '):'✓ 형식과 단위 변환 통과'],
    ['자료·개정·선택',inv?((j.unsupported||[]).some(m=>/면|선택|태그|#/.test(m))?'✕ 서버가 읽은 면 목록과 맞지 않는 선택이 있음':'✓ 서버가 보관한 STEP에서 읽은 목록 기준(솔리드 '+inv.solids+'개, 면 '+inv.faces+'개)'):'… 서버가 확인한 형상 목록 없음: 면 선택을 검증하지 못했습니다'],
    ['형상 커널 검증','… 미검증: STEP 안의 텍스트 목록만 읽었고 수밀·위상 유효성은 확인하지 않았습니다'],
    ['경계조건 충분성','… 엔진의 구속 검증 전: 구속 개수나 방향으로 안정한 구조라고 판단하지 않습니다'],
    ['엔진 제공',(j.engine&&j.engine.provided)?'✓ 승인된 엔진이 연결됨':'✕ 승인된 실제 엔진이 연결되지 않았습니다'],
    ['실행 가능',j.runnable?'✓ 실행할 수 있습니다':'✕ 실행할 수 없습니다'+((j.needs_confirmation||[]).length||(j.unsupported||[]).length?' — 아래 사유를 먼저 해결하세요':'')]];
   const tb=el('table',null,'border-collapse:collapse;width:100%');for(const [k,v] of rows){const tr=el('tr');tr.append(el('th',k,'text-align:left;border:1px solid #d7dde2;padding:4px 8px;width:26%'),el('td',v,'border:1px solid #d7dde2;padding:4px 8px'));tb.appendChild(tr)}
   const badge=el('p',{ready:'요청 형식 정상(계산 아님)',needs_confirmation:'확인이 더 필요합니다',unsupported:'지원하지 않는 요청입니다'}[j.status]||String(j.status));badge.id='cadstatus';
   out.append(badge,tb);for(const [t,l] of [['지원 밖',j.unsupported],['확인 필요',j.needs_confirmation]])if(l&&l.length){const u=el('ul');u.setAttribute('aria-label',t);for(const m of l)u.appendChild(el('li',m));out.appendChild(el('b',t));out.appendChild(u)}};
  panel.append(ta,el('br'),st,el('span',' '),go3,el('span',' '),x,out)};
 bRun.onclick=async()=>{const a=active();if(!a||busy)return;busy=true;bRun.disabled=true;say('이 검토의 조건을 저장한 뒤 서버에서 실행합니다…');
  try{if(!(await settle()))return;const id='run'+Date.now().toString(36)+Math.random().toString(36).slice(2,8);
   const o=await post({op:'run',project,review_id:a.review_id,request_id:id});if(!o.ok){say(o.j.error||'실행을 시작하지 못했습니다');return}
   say('서버에서 실행 중입니다. 기다리지 않고 다른 검토로 옮겨도 됩니다. 결과는 이 검토에만 기록됩니다.');await reload()}finally{busy=false;paint()}};
 window.__reviewRun={available:()=>{const a=active();return !!(project&&a&&(a.kind==='beam'||a.kind==='heat')&&!(a.run&&(a.run.state==='running'||a.run.state==='queued')))},run:()=>bRun.onclick()};
 bCan.onclick=async()=>{const a=active();if(!a||!a.run||!a.run.run_id)return;const o=await post({op:'cancel',project,run_id:a.run.run_id});say(o.ok?(o.j.note||'취소를 요청했습니다'):(o.j.error||'취소하지 못했습니다'));await reload()};
 bNew.onclick=async()=>{const a=active();if(!a||busy)return;busy=true;bNew.disabled=true;say('복제하는 중(계산하지 않습니다)…');
  try{if(!(await settle()))return;const o=await post({op:'clone',project,review_id:a.review_id,name:(a.name+' 복제').slice(0,60)});
   if(!o.ok){say(o.j.error||'복제하지 못했습니다');return}location.href='?session='+encodeURIComponent(o.j.review.session_id)+'&project='+encodeURIComponent(project)}finally{busy=false;paint()}};
 bRen.onclick=()=>{const a=active();if(!a)return;panel.style.display='block';panel.textContent='';
  const i=el('input',null,'min-width:200px');i.id='revname';i.value=a.name;i.maxLength=60;i.setAttribute('aria-label','검토 이름');
  const s=mk('revnamesave','저장');const x=mk('revnameclose','닫기');
  s.onclick=async()=>{const o=await post({op:'rename',project,review_id:a.review_id,name:i.value});if(!o.ok){say(o.j.error||'바꾸지 못했습니다');return}panel.style.display='none';say('이름을 바꿨습니다');await reload()};
  x.onclick=()=>{panel.style.display='none'};panel.append(i,el('span',' '),s,el('span',' '),x);i.focus()};
 bCmp.onclick=()=>{panel.style.display='block';panel.textContent='';
  const mkSel=(id,lab,def)=>{const l=el('label',lab+' ');const s=el('select');s.id=id;for(const r of list){const o=el('option',r.name);o.value=r.review_id;s.appendChild(o)}s.value=def;l.appendChild(s);return l};
  const a=active()||list[0],other=list.find(r=>r.review_id!==a.review_id);
  const sa=mkSel('revA','A',a.review_id),sb=mkSel('revB','B',other.review_id);
  const go2=mk('revdo','나란히 보기'),x=mk('revcmpclose','닫기');const out=el('div',null,'margin-top:8px');out.id='revout';
  go2.onclick=async()=>{out.textContent='';const A=$('revA').value,B=$('revB').value;if(A===B){out.textContent='서로 다른 두 검토를 골라 주세요.';return}
   const r=await get('/api/reviews?project='+encodeURIComponent(project)+'&a='+encodeURIComponent(A)+'&b='+encodeURIComponent(B));if(!r.ok){out.textContent=r.j.error||'비교하지 못했습니다';return}
   const c=r.j,g=el('div',null,'display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:10px');
   for(const [lab,s] of [['A',c.a],['B',c.b]]){const card=el('section',null,'border:1px solid #d7dde2;border-radius:8px;padding:8px;background:#fff');card.dataset.side=lab;
    const row=(k,v)=>{const p=el('div');p.appendChild(el('span',k+' ','color:#51606b'));p.appendChild(el('b',v==null||v===''?'기록 없음':String(v)));card.appendChild(p)};
    card.className='revside'+(lab==='A'?' on':'');card.appendChild(el('h3',lab+' · '+s.name,'margin:0 0 4px;font-size:14px'));
    row('Studio 형상',(s.geometry?s.geometry.id+' v'+s.geometry.version:null));row('대상',s.target_id);row('세션 개정',s.revision);row('실행 ID',s.run_id);
    row('최대 처짐',typeof s.max_deflection_mm==='number'?s.max_deflection_mm.toPrecision(6)+' mm':null);row('결과 상태',s.validity==='valid'?'현재 조건의 결과':s.validity==='stale'?'오래됨(이전 조건)':(s.result_status||'결과 없음'));g.appendChild(card)}
   out.appendChild(g);
   const sw=el('div',null,'display:none;gap:6px;margin-top:6px');sw.id='revsw';sw.className='revsw';
   for(const lab of ['A','B']){const bt=el('button','보기: '+lab);bt.type='button';bt.style.minHeight='44px';bt.onclick=()=>{g.querySelectorAll('.revside').forEach(c=>c.classList.toggle('on',c.dataset.side===lab))};sw.appendChild(bt)}
   out.insertBefore(sw,g);
   const v=el('div',null,'margin:8px 0 0');v.id='revdiff';
   if(c.comparable){const d=c.difference;v.append(el('p','B − A 최대 처짐: '+d.b_minus_a.toPrecision(6)+' '+d.unit+' (A '+(+d.a).toPrecision(6)+' → B '+(+d.b).toPrecision(6)+')','margin:0 0 4px;font-weight:700'),el('p',d.basis,'margin:0 0 6px;color:#51606b'));
    if(c.geometry_changed)v.appendChild(el('p','형상 개정: A v'+c.geometry.a.version+' → B v'+c.geometry.b.version,'margin:0 0 4px'));
    const ch=c.changed_conditions||[];v.id='revdiff';const h=el('b','바뀐 조건 '+ch.length+'건');h.id='revchg';v.appendChild(h);
    if(ch.length){const u=el('ul',null,'margin:4px 0');for(const k of ch)u.appendChild(el('li',k.key+': '+JSON.stringify(k.a)+' → '+JSON.stringify(k.b)));u.setAttribute('aria-label','바뀐 조건');v.appendChild(u)}
    v.appendChild(el('p',(c.field_difference&&c.field_difference.reason)||'','margin:4px 0 0;color:#51606b'))}
   else v.textContent='차이를 계산하지 않았습니다: '+c.why_not.join(' · ');out.appendChild(v)};
  x.onclick=()=>{panel.style.display='none'};panel.append(sa,el('span',' '),sb,el('span',' '),go2,el('span',' '),x,out)};
 (async()=>{try{const s=await get('/api/session?id='+encodeURIComponent(sid));project=s.ok&&s.j.state&&s.j.state.link&&s.j.state.link.project_id;if(!project)return;await reload()}catch(e){}})();
})();
"""
