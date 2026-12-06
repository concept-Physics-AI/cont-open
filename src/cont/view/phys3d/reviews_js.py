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
 let project=null,list=[],busy=false,scope='unknown',loaded=false;   // scope: unknown(서버 세션 확인 전) | managed(프로젝트 검토) | standalone(확인된 독립 화면) | error(확인 실패). 알 수 없는 상태를 독립 화면으로 취급하지 않는다
 window.__reviewRun={managed:()=>true,scope:()=>'unknown',reason:()=>'loading',available:()=>false,trigger:()=>{const n=document.getElementById('revnote');if(n){n.parentNode.style.display='flex';n.textContent='검토 정보를 확인하는 중입니다. 잠시 뒤 다시 눌러 주세요.'}return false},run:()=>false};   // 준비 전 클릭도 직접 계산으로 내려가지 않는다
 const bar=el('nav',null,'display:none;gap:6px;align-items:center;padding:6px 12px;border-bottom:1px solid #d7dde2;overflow-x:auto;white-space:nowrap');bar.id='revbar';bar.setAttribute('aria-label','검토');
 const tabs=el('span',null,'display:inline-flex;gap:4px');tabs.id='revtabs';tabs.setAttribute('role','tablist');
 const note=el('span',null,'font-size:12px;color:#51606b;margin-left:6px');note.id='revnote';note.setAttribute('role','status');note.setAttribute('aria-live','polite');
 const mk=(id,t)=>{const b=el('button',t);b.type='button';b.id=id;return b};
 const bNew=mk('revnew','＋ 새 검토(복제)'),bRen=mk('revren','이름 바꾸기'),bCmp=mk('revcmp','비교'),bRun=mk('revrun','실행'),bChk=mk('cadchk','입력 확인'),bHis=mk('revhist','이력'),bCan=mk('revcancel','실행 취소 요청');bCan.style.display='none';
 const bMore=mk('revmore','더 보기');bMore.style.display='none';bMore.setAttribute('aria-expanded','false');bMore.setAttribute('aria-controls','revren');   // 390px에서만 보임: 이름 바꾸기·비교·입력 확인·물리 추가·화면 저장을 접는다
 const setMore=on=>{document.body.classList.toggle('rmore',on);bMore.setAttribute('aria-expanded',on?'true':'false')};
 bMore.onclick=()=>setMore(!document.body.classList.contains('rmore'));
 document.addEventListener('keydown',e=>{if(e.key==='Escape'&&document.body.classList.contains('rmore')&&getComputedStyle(bMore).display!=='none'){setMore(false);bMore.focus()}});
 bar.append(tabs,bNew,bRun,bHis,bMore,bRen,bCmp,bChk,bCan,note);
 const panel=el('div',null,'display:none;padding:10px 12px;border-bottom:1px solid #d7dde2;background:#fafbfc');panel.id='revpanel';
 const main=$('mainGrid');if(!main||!main.parentNode)return;main.parentNode.insertBefore(panel,main);main.parentNode.insertBefore(bar,panel);
 const say=t=>{note.textContent=t||''};
 const active=()=>list.find(r=>r.session_id===sid)||null;
 const RUNTXT={queued:'⏳ 대기 중(앞선 계산이 끝나면 시작)',cancelled:'⚠ 취소됨(엔진 시작 전)',history_trimmed:'이력 정리됨',running:'⏳ 실행 중',done:'✓ 실행 완료',late:'⚠ 이전 조건의 결과 도착(이력)',failed:'✕ 실행 실패',interrupted:'✕ 중단됨(이어지지 않음)',cancelled_late:'⚠ 취소 뒤 결과 도착(이력)'};
 const label=r=>r.name+(r.validity==='stale'?' · 오래됨':'')+(r.has_result?'':' · 결과 없음')+(r.run&&RUNTXT[r.run.state]?' · '+RUNTXT[r.run.state]:'');
 const sel=el('select');sel.id='revsel';sel.setAttribute('aria-label','검토 선택');sel.style.cssText='display:none;min-height:44px;max-width:100%';
 bar.insertBefore(sel,bNew);sel.onchange=()=>{const r=list.find(x=>x.review_id===sel.value);if(r)go(r)};
 const css=el('style','@media (max-width:480px){body:not(.rmore) #revren,body:not(.rmore) #revcmp,body:not(.rmore) #cadchk,body:not(.rmore) #addchips,body:not(.rmore) #shot{display:none!important}#revmore{display:inline-block!important}#fabpin{left:auto!important;right:8px!important;bottom:8px!important;min-height:44px}#revsw{display:flex!important}#revtabs{display:none!important}#revsel{display:inline-block!important}#revbar{flex-wrap:wrap}#revbar button{min-height:44px}.revside{display:none}.revside.on{display:block}}');document.head.appendChild(css);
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
  const a=active(),run=a&&a.run&&(a.run.state==='running'||a.run.state==='queued');bRen.disabled=!a;bHis.disabled=!a;bNew.disabled=!a||list.length>=12;bCmp.disabled=list.length<2;bRun.disabled=!a||run||(a.kind!=='beam'&&a.kind!=='heat');bCan.style.display=run?'':'none';bCan.disabled=!!(a&&a.run&&a.run.cancel_requested);bar.style.display='flex'}
 const stateOf=()=>{const m={};for(const r of list)m[r.review_id]=r.run&&r.run.state;return m};
 function dirtyNow(){const P=window.__phys,c=P&&P.contract?P.contract():null;return !!(c&&(c.save.dirty||c.save.state==='saving'||c.compute.busy>0||c.compute.state==='running'))}
 const shown={},tried={};// shown: 검토별로 화면이 이미 보여 주는 실행 ID, tried: 자동 불러오기를 이미 시도한 실행 ID
 let loadingNow=false;   // 결과 불러오기는 한 번에 하나만(자동·단추가 겹쳐 서로의 복원을 밀어내지 않게)
 async function loadResult(b,runId){const P=window.__phys;if(!(P&&P.restoreSession)){location.reload();return false}
  if(loadingNow)return false;loadingNow=true;
  let ok=false;try{ok=(await P.restoreSession(sid))===true}catch(e){ok=false}finally{loadingNow=false}
  if(ok&&P.S&&P.S.data){const a=active();if(a)shown[a.review_id]=runId||(a.run&&a.run.run_id)||null;if(b)b.remove();const old=$('revload');if(old)old.remove();say('이 검토의 새 결과를 불러왔습니다.');return true}
  if(b)b.disabled=false;say('결과를 불러오지 못했습니다. 입력은 그대로 두었습니다.');return false}
 function offerLoad(a){if($('revload'))return;const rid=a.run.run_id;const b=mk('revload','결과 불러오기');b.onclick=async()=>{if(dirtyNow()){say('입력 중이거나 저장 중인 내용이 있어 불러오지 않았습니다. 저장이 끝난 뒤 다시 눌러 주세요.');return}b.disabled=true;await loadResult(b,rid)};note.after(b)}
 async function reload(){const r=await get('/api/reviews?project='+encodeURIComponent(project));if(!r.ok){say(r.j.error||'검토 목록을 읽지 못했습니다');return}
  const first=!loaded;list=r.j.reviews||[];loaded=true;paint();
  if(first){for(const x of list)shown[x.review_id]=(x.run&&x.run.state==='done')?x.run.run_id:null}   // 처음 열 때 화면은 이미 현재 결과를 복원했다
  const a=active();if(!a||!a.run)return;
  if(a.run.state==='done'&&a.run.run_id&&shown[a.review_id]!==a.run.run_id&&!tried[a.run.run_id]){   // 상태 전환을 보지 못해도(첫 조회가 이미 완료) 아직 보여 주지 않은 완료 결과면 불러온다
   if(!dirtyNow()&&!loadingNow){tried[a.run.run_id]=true;if(!(await loadResult(null,a.run.run_id)))offerLoad(a)}   // 작성 중인 내용이 없을 때만 바로 불러온다
   else if(dirtyNow()){say('실행이 끝났습니다. 입력 중이거나 저장 중인 내용이 있어 자동으로 바꾸지 않았습니다. 아래 단추로 불러옵니다.');offerLoad(a)}}
  else if(a.run.state!=='done'&&a.run.state!=='running'&&a.run.state!=='queued'&&!tried['s'+a.run.run_id]){tried['s'+a.run.run_id]=true;say('이 검토의 실행이 끝났습니다('+(RUNTXT[a.run.state]||a.run.state)+').')}}
 let tick=0;setInterval(()=>{tick+=1;const act=list.some(r=>r.run&&(r.run.state==='running'||r.run.state==='queued'));if(project&&!document.hidden&&(act?tick%1===0:tick%3===0))reload().catch(()=>{})},800);
 async function settle(){// 이 검토의 계산·저장이 끝난 뒤에만 이동한다
  const P=window.__phys;if(!P||!P.contract)return true;
  for(let i=0;i<300;i++){const c=P.contract();if(!(c.compute.state==='running'||c.compute.busy>0||c.save.state==='saving'||c.save.dirty)){if(c.save.state==='failed'||c.save.stale){say('이 검토의 저장이 끝나지 않아 이동하지 않았습니다.');return false}return true}
   if(i===0)say('이 검토의 계산·저장이 끝나면 이동합니다…');await new Promise(r=>setTimeout(r,100))}
  say('계산·저장이 끝나지 않아 이동하지 않았습니다. 끝난 뒤 다시 눌러 주세요.');return false}
 async function go(r){if(r.session_id===sid||busy)return;busy=true;try{if(!(await settle()))return;location.href='?session='+encodeURIComponent(r.session_id)+'&project='+encodeURIComponent(project)}finally{busy=false}}
 bChk.onclick=()=>{if(window.__cadForm&&window.__cadForm.ready)window.__cadForm.open();else say('이 세션에는 CAD 입력 확인을 쓸 수 없습니다(연결된 프로젝트 필요).')};
 bRun.onclick=async()=>{const a=active();if(!a||busy)return;busy=true;bRun.disabled=true;say('이 검토의 조건을 저장한 뒤 서버에서 실행합니다…');
  try{if(!(await settle()))return;const id='run'+Date.now().toString(36)+Math.random().toString(36).slice(2,8);
   const o=await post({op:'run',project,review_id:a.review_id,request_id:id});if(!o.ok){say(o.j.error||'실행을 시작하지 못했습니다');return}
   say('서버에서 실행 중입니다. 기다리지 않고 다른 검토로 옮겨도 됩니다. 결과는 이 검토에만 기록됩니다.');await reload()}finally{busy=false;paint()}};
 const isRun=a=>!!(a&&a.run&&(a.run.state==='running'||a.run.state==='queued'));
 // managed: 이 화면이 프로젝트 안의 검토로 열려 있으면 모든 재계산은 서버 실행 하나로만 간다(직접 계산으로 내려가지 않는다). reason: 지금 접수할 수 없는 이유.
 const reasonNow=()=>{if(scope==='unknown')return 'loading';if(scope==='error')return 'error';const a=active();if(!a)return loaded?'unregistered':'loading';if(a.kind!=='beam'&&a.kind!=='heat')return 'unsupported';if(isRun(a)||busy)return 'busy';return ''};
 const REASONTXT={unregistered:'이 세션은 아직 이 프로젝트의 검토로 등록되지 않아 서버에서 실행할 수 없습니다. Studio나 Physics 열기 화면에서 검토로 열어 주세요. 계산하지 않았습니다.',error:'이 화면이 프로젝트 검토인지 확인하지 못해 계산하지 않았습니다. 새로고침한 뒤 다시 시도해 주세요.',loading:'검토 정보를 불러오는 중입니다. 잠시 뒤 다시 눌러 주세요.',unsupported:'이 검토 종류는 서버 실행을 지원하지 않습니다.',busy:'이 검토는 이미 실행 중이거나 접수 중입니다. 끝난 뒤 다시 실행할 수 있습니다.'};
 window.__reviewRun={managed:()=>scope!=='standalone',scope:()=>scope,reason:reasonNow,available:()=>scope==='managed'&&reasonNow()==='',run:()=>bRun.onclick(),
  trigger:()=>{const r=reasonNow();if(r){bar.style.display='flex';say(REASONTXT[r]);return false}bRun.onclick();return true}};
 bCan.onclick=async()=>{const a=active();if(!a||!a.run||!a.run.run_id)return;const o=await post({op:'cancel',project,run_id:a.run.run_id});say(o.ok?(o.j.note||'취소를 요청했습니다'):(o.j.error||'취소하지 못했습니다'));await reload()};
 bNew.onclick=async()=>{const a=active();if(!a||busy)return;busy=true;bNew.disabled=true;say('복제하는 중(계산하지 않습니다)…');
  try{if(!(await settle()))return;const o=await post({op:'clone',project,review_id:a.review_id,name:(a.name+' 복제').slice(0,60)});
   if(!o.ok){say(o.j.error||'복제하지 못했습니다');return}location.href='?session='+encodeURIComponent(o.j.review.session_id)+'&project='+encodeURIComponent(project)}finally{busy=false;paint()}};
 bRen.onclick=()=>{const a=active();if(!a)return;panel.style.display='block';panel.textContent='';
  const i=el('input',null,'min-width:200px');i.id='revname';i.value=a.name;i.maxLength=60;i.setAttribute('aria-label','검토 이름');
  const s=mk('revnamesave','저장');const x=mk('revnameclose','닫기');
  s.onclick=async()=>{const o=await post({op:'rename',project,review_id:a.review_id,name:i.value});if(!o.ok){say(o.j.error||'바꾸지 못했습니다');return}panel.style.display='none';say('이름을 바꿨습니다');await reload()};
  x.onclick=()=>{panel.style.display='none'};panel.append(i,el('span',' '),s,el('span',' '),x);i.focus()};

 // 실행 이력: 이 검토의 과거 실행을 최신 순으로 읽는다. 열기는 저장된 결과를 읽기만 하며 현재 결과를 바꾸거나 계산하지 않는다.
 const HSTATE={done:'✓ 완료(현재 결과로 반영됨)',late:'⚠ 이전 조건의 결과(이력에만)',cancelled_late:'⚠ 취소 요청 뒤 도착(이력에만)',cancelled:'⚠ 취소됨',failed:'✕ 실패',interrupted:'✕ 중단됨(이어지지 않음)',queued:'⏳ 대기 중',running:'⏳ 실행 중',history_trimmed:'이력 정리됨'};
 const condText=p=>{try{return Object.entries(p||{}).filter(([k,v])=>typeof v!=='object').slice(0,8).map(([k,v])=>k+'='+v).join(', ')||'조건 기록 없음'}catch(e){return '조건 기록 없음'}};
 bHis.onclick=async()=>{const a=active();if(!a)return;panel.style.display='block';panel.textContent='';
  const x=mk('revhistclose','닫기');x.onclick=()=>{panel.style.display='none'};
  const r=await get('/api/reviews?project='+encodeURIComponent(project)+'&history='+encodeURIComponent(a.review_id));
  panel.append(el('b','실행 이력 · '+a.name),el('span',' '),x);
  if(!r.ok){panel.appendChild(el('p',r.j.error||'이력을 읽지 못했습니다'));return}
  const runs=r.j.runs||[];if(!runs.length){panel.appendChild(el('p','아직 실행한 기록이 없습니다. 위의 ‘실행’으로 이 검토의 조건을 계산할 수 있습니다.'));return}
  const ul=el('ul',null,'list-style:none;margin:6px 0 0;padding:0;display:grid;gap:6px');ul.id='revhistlist';
  for(const h of runs){const li=el('li',null,'border:1px solid #d7dde2;border-radius:8px;padding:6px 8px');li.dataset.runId=h.run_id;
   li.append(el('div',(HSTATE[h.state]||h.state)+' · '+(h.started_at||'시각 기록 없음'),'font-weight:700'));
   li.append(el('div','조건 개정 '+(h.base_revision==null?'기록 없음':h.base_revision)+' · '+condText(h.params),'font-size:12px;color:#51606b'));
   if(h.reason)li.append(el('div',h.reason,'font-size:12px'));
   if(h.ledger_error)li.append(el('div','원장 기록은 아직 완료되지 않았습니다(결과 상태는 위와 같음)','font-size:12px;color:#b45309'));
   if(h.result_ref&&h.result_ref.run_id){const ob=el('button','결과 보기(읽기 전용)');ob.type='button';ob.style.minHeight='44px';
    ob.onclick=async()=>{ob.disabled=true;const o=await get('/api/reviews?project='+encodeURIComponent(project)+'&history='+encodeURIComponent(a.review_id)+'&hist_run='+encodeURIComponent(h.run_id));ob.disabled=false;
     let box=li.querySelector('.histres');if(box)box.remove();box=el('div',null,'margin-top:6px;border-top:1px dashed #d7dde2;padding-top:6px');box.className='histres';li.appendChild(box);
     if(!o.ok){box.textContent=o.j.error||'결과를 읽지 못했습니다';return}
     const res=o.j.result||{};
     if(res.status!=='ok'){box.textContent='이 결과를 열 수 없습니다('+({missing:'파일 없음',hash_mismatch:'저장 내용이 기록된 해시와 다름',unreadable:'읽을 수 없음',none:res.reason||'결과 없음'}[res.status]||res.status)+'). 자동으로 다시 계산하지 않았습니다.';return}
     const sm=res.summary||{};const u=(res.units||{});
     box.append(el('div',(typeof sm.max_deflection_mm==='number'?'최대 처짐 '+sm.max_deflection_mm.toPrecision(6)+' mm':(res.headline||'저장된 결과')),'font-weight:700'),
      el('div',(o.j.current_result?'지금 이 검토의 현재 결과입니다':'지금의 현재 결과가 아닙니다(이력 보기)')+' · 계산 시각 '+(res.calculated_at||'기록 없음'),'font-size:12px'),
      el('div','조건: '+condText(res.conditions),'font-size:12px;color:#51606b'));
     const det=el('details');det.appendChild(el('summary','근거(실행 ID·해시)'));det.appendChild(el('div','실행 '+res.run_id+' · 산출물 해시 '+res.sha256,'font-size:12px;word-break:break-all'));box.appendChild(det);box.appendChild(el('p',o.j.note||'','margin:4px 0 0;font-size:12px;color:#51606b'))};
    li.appendChild(ob)}
   ul.appendChild(li)}
  panel.appendChild(ul)};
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
 (async()=>{try{const s=await get('/api/session?id='+encodeURIComponent(sid)+'&for=reviews');if(!s.ok||!s.j||!s.j.state){scope='error';return}project=(s.j.state.link&&s.j.state.link.project_id)||null;if(!project){scope='standalone';return}scope='managed';await reload()}catch(e){if(scope==='unknown')scope='error'}})();
})();
"""
