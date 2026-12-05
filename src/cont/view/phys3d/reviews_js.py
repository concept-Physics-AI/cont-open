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
 const bNew=mk('revnew','＋ 새 검토(복제)'),bRen=mk('revren','이름 바꾸기'),bCmp=mk('revcmp','비교');
 bar.append(tabs,bNew,bRen,bCmp,note);
 const panel=el('div',null,'display:none;padding:10px 12px;border-bottom:1px solid #d7dde2;background:#fafbfc');panel.id='revpanel';
 const main=$('mainGrid');if(!main||!main.parentNode)return;main.parentNode.insertBefore(panel,main);main.parentNode.insertBefore(bar,panel);
 const say=t=>{note.textContent=t||''};
 const active=()=>list.find(r=>r.session_id===sid)||null;
 const label=r=>r.name+(r.validity==='stale'?' · 오래됨':'')+(r.has_result?'':' · 결과 없음');
 function paint(){tabs.textContent='';
  for(const r of list){const b=el('button',label(r));b.type='button';b.setAttribute('role','tab');b.dataset.reviewId=r.review_id;b.setAttribute('aria-selected',String(r.session_id===sid));
   if(r.session_id===sid){b.style.fontWeight='700';b.style.borderColor='#1f6f78'}if(r.validity==='stale')b.dataset.stale='1';
   b.title=(r.cloned_from?'복제한 검토(원본 '+r.cloned_from.review_id+')':'')+(r.validity==='stale'?' 조건이 바뀌어 결과가 현재 조건의 결과가 아닙니다. 자동으로 다시 계산하지 않습니다.':'');
   b.onclick=()=>go(r);tabs.appendChild(b)}
  const a=active();bRen.disabled=!a;bNew.disabled=!a||list.length>=12;bCmp.disabled=list.length<2;bar.style.display='flex'}
 async function reload(){const r=await get('/api/reviews?project='+encodeURIComponent(project));if(!r.ok){say(r.j.error||'검토 목록을 읽지 못했습니다');return}list=r.j.reviews||[];paint()}
 async function settle(){// 이 검토의 계산·저장이 끝난 뒤에만 이동한다
  const P=window.__phys;if(!P||!P.contract)return true;
  for(let i=0;i<300;i++){const c=P.contract();if(!(c.compute.state==='running'||c.compute.busy>0||c.save.state==='saving'||c.save.dirty)){if(c.save.state==='failed'||c.save.stale){say('이 검토의 저장이 끝나지 않아 이동하지 않았습니다.');return false}return true}
   if(i===0)say('이 검토의 계산·저장이 끝나면 이동합니다…');await new Promise(r=>setTimeout(r,100))}
  say('계산·저장이 끝나지 않아 이동하지 않았습니다. 끝난 뒤 다시 눌러 주세요.');return false}
 async function go(r){if(r.session_id===sid||busy)return;busy=true;try{if(!(await settle()))return;location.href='?session='+encodeURIComponent(r.session_id)+'&project='+encodeURIComponent(project)}finally{busy=false}}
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
    card.appendChild(el('h3',lab+' · '+s.name,'margin:0 0 4px;font-size:14px'));
    row('Studio 형상',(s.geometry?s.geometry.id+' v'+s.geometry.version:null));row('대상',s.target_id);row('세션 개정',s.revision);row('실행 ID',s.run_id);
    row('최대 처짐',typeof s.max_deflection_mm==='number'?s.max_deflection_mm.toPrecision(6)+' mm':null);row('결과 상태',s.validity==='valid'?'현재 조건의 결과':s.validity==='stale'?'오래됨(이전 조건)':(s.result_status||'결과 없음'));g.appendChild(card)}
   out.appendChild(g);
   const v=el('p',null,'margin:8px 0 0');v.id='revdiff';
   if(c.comparable)v.textContent='B − A 최대 처짐: '+c.difference.b_minus_a.toPrecision(6)+' '+c.difference.unit+' · '+c.difference.basis;
   else v.textContent='차이를 계산하지 않았습니다: '+c.why_not.join(' · ');out.appendChild(v)};
  x.onclick=()=>{panel.style.display='none'};panel.append(sa,el('span',' '),sb,el('span',' '),go2,el('span',' '),x,out)};
 (async()=>{try{const s=await get('/api/session?id='+encodeURIComponent(sid));project=s.ok&&s.j.state&&s.j.state.link&&s.j.state.link.project_id;if(!project)return;await reload()}catch(e){}})();
})();
"""
