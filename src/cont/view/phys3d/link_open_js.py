"""Studio 보를 Physics에서 여는 확인 패널(화면 층). 주소의 ?project=&result= 가 있을 때만 나타난다.
미리보기는 서버에 아무것도 쓰지 않고, 사용자가 '확정하고 열기'를 눌러야 새 세션이 만들어진다. 계산·모형 호출은 하지 않는다.
같은 결과로 이미 확인을 끝낸 세션이 하나뿐이면 다시 묻지 않고 그 세션을 연다(새 세션을 만들지 않는다). 여럿이거나 조건이 달라졌으면 고르게 한다."""

LINK_OPEN_JS = r"""
(function(){
 const q=new URLSearchParams(location.search),pj=q.get('project'),rid=q.get('result');
 if(!pj||!rid||q.get('session'))return;
 let API='';try{API=JSON.parse(document.getElementById('cfg').textContent).api_base||''}catch(e){}
 if(API.charAt(0)!=='/')return;       // 같은 출처 통합 주소(게이트웨이)에서만 연다. 정적 검토 화면·단독 Physics 서버에서는 나타나지 않는다
 const KO={length:'길이 (mm)',width:'폭 (mm)',depth:'높이 (mm)',load_at:'하중 위치 (mm)',load_n:'하중 (N)',unit:'길이 단위',support:'지지',e_mpa:'탄성계수 E (MPa)'};
 const ST={from_studio:'Studio 기록에서',needs_confirmation:'확인 필요',missing:'값 없음'};
 const box=document.createElement('div');box.id='lkp';box.setAttribute('role','dialog');box.setAttribute('aria-label','Studio 보 열기');
 box.style.cssText='position:fixed;inset:0;z-index:60;background:rgba(20,30,40,.45);display:flex;align-items:center;justify-content:center;padding:12px';
 const card=document.createElement('div');card.style.cssText='background:#fff;color:#1d2a33;max-width:640px;width:100%;max-height:92vh;overflow:auto;border-radius:12px;padding:18px;font:14px/1.5 system-ui,sans-serif';
 box.appendChild(card);document.body.appendChild(box);
 const el=(t,txt,css)=>{const e=document.createElement(t);if(txt!=null)e.textContent=txt;if(css)e.style.cssText=css;return e};
 const post=async b=>{const r=await fetch(API+'/api/link/open',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});return r.json()};
 const back=()=>{const a=el('a','Studio로 돌아가기','display:inline-block;margin-top:10px;color:#1f6f78');a.href='/?project='+encodeURIComponent(pj);return a};
 const fail=(t,d)=>{card.textContent='';card.appendChild(el('h2','Studio 보를 열지 못했습니다','margin:0 0 8px;font-size:17px'));card.appendChild(el('p',t));if(d)card.appendChild(el('p',d,'color:#5a6670;font-size:13px'));card.appendChild(back())};
 let seed=null;
 const openS=(id,rep)=>{const u='?session='+encodeURIComponent(id)+'&project='+encodeURIComponent(pj);if(rep)location.replace(u);else location.href=u};
 const PK=['length','width','depth','load_at','load_n','e_mpa'];
 const line=p=>PK.filter(k=>p[k]!=null).map(k=>KO[k].replace(/ \(.*\)$/,'')+' '+p[k]+' '+(k==='load_n'?'N':k==='e_mpa'?'MPa':'mm')).join(' · ');
 /* 같은 결과로 이미 확인을 끝낸 세션이 여럿이거나, 그 세션에서 조건을 바꿨을 때만 묻는다. 고르기만으로는 계산·저장하지 않는다 */
 function choose(out){
  card.textContent='';card.appendChild(el('h2','이전에 확인한 조건이 있습니다','margin:0 0 4px;font-size:17px'));
  card.appendChild(el('p','프로젝트 '+pj+' · 결과 '+rid+'. 이어 열 조건을 고르세요. 여는 것만으로는 계산하지 않습니다.','margin:0 0 8px;color:#5a6670;font-size:13px'));
  const ul=el('ul',null,'list-style:none;margin:0 0 10px;padding:0;display:grid;gap:8px');ul.id='lkpresume';
  for(const s of out.resume){const li=el('li',null,'border:1px solid #dbe3e8;border-radius:8px;padding:8px');
   li.appendChild(el('div',(s.name||'검토')+(s.has_result?' · 계산 결과 있음':' · 아직 계산 전'),'font-weight:600'));li.appendChild(el('div',line(s.params),'font-size:13px;color:#33424d'));
   if(s.changed.length){const c=el('div','확인한 뒤 달라진 값: '+s.changed.map(k=>KO[k].replace(/ \(.*\)$/,'')+' → 지금 '+s.params[k]+' '+((s.units||{})[k]||'')).join(', '),'font-size:12px;color:#8a5a00');c.className='lkpchanged';li.appendChild(c)}
   if((s.unknown||[]).length){const c=el('div','확인 당시 기록이 없어 그대로인지 알 수 없는 값(지금 조건): '+s.unknown.map(k=>KO[k].replace(/ \(.*\)$/,'')+' '+s.params[k]+' '+((s.units||{})[k]||'')).join(', '),'font-size:12px;color:#8a5a00');c.className='lkpunknown';li.appendChild(c)}
   const b=el('button','이 조건으로 이어 열기','margin-top:6px;padding:7px 12px;background:#1f6f78;color:#fff;border:0;border-radius:8px;cursor:pointer');b.type='button';b.dataset.sid=s.id;b.onclick=()=>openS(s.id,false);li.appendChild(b);ul.appendChild(li)}
  card.appendChild(ul);
  const nb=el('button','Studio 값으로 새로 확인해서 열기','padding:7px 12px;background:#fff;color:#1f6f78;border:1px solid #1f6f78;border-radius:8px;cursor:pointer');nb.type='button';nb.id='lkpnew';nb.onclick=()=>render(out);card.appendChild(nb);card.appendChild(el('span','  '));card.appendChild(back());
  const f=ul.querySelector('button');if(f)f.focus()}
 function render(out){
  card.textContent='';card.appendChild(el('h2','Studio에서 만든 보 열기','margin:0 0 4px;font-size:17px'));
  const c=out.conversion;
  card.appendChild(el('p','프로젝트 '+pj+' · 결과 '+rid+(c.studio&&c.studio.latest===false?' · 같은 보에 더 새 버전이 있습니다(이 버전 그대로 엽니다)':''),'margin:0 0 8px;color:#5a6670;font-size:13px'));
  if(c.status==='rejected')return fail(c.reason||'열 수 없는 결과입니다','값을 바꿔 맞추지 않았고 세션도 만들지 않았습니다.');
  const inputs=c.inputs,order=['length','width','depth','load_at','load_n','unit','support','e_mpa'],ctrl={};
  const known=order.filter(k=>inputs[k]&&inputs[k].status==='from_studio'),ask=order.filter(k=>inputs[k]&&inputs[k].status!=='from_studio');
  const miss=ask.filter(k=>inputs[k].status==='missing');
  /* 한 칸 화면: 남은 것이 탄성계수 E(값 없음)와 서버가 지원 값으로 돌려준 지지 확정뿐이면, 지지는 체크 없이 문구로 보이고 확정 버튼이 E와 함께 확인한다 */
  const one=ask.length===2&&ask.includes('support')&&ask.includes('e_mpa')&&inputs.support.status==='needs_confirmation'&&!!inputs.support.value&&inputs.e_mpa.status==='missing';
  card.appendChild(el('p',one?'보가 얼마나 휘는지 계산하려면 재료의 탄성계수가 필요합니다. 지지는 아래에 표시된 조건으로 계산합니다. 이 단계에서는 계산하지 않습니다.':miss.length===1&&miss[0]==='e_mpa'?'보가 얼마나 휘는지 계산하려면 재료의 탄성계수가 필요합니다. 아래 항목만 확인하면 열립니다. 이 단계에서는 계산하지 않습니다.':'확인이 필요한 항목만 아래에 있습니다. 직접 확인하거나 입력해야 열립니다. 이 단계에서는 계산하지 않습니다.','margin:0 0 8px'));
  if(known.length){const sm=el('p','Studio 기록에서: '+known.map(k=>KO[k].replace(/ \(.*\)$/,'')+' '+(inputs[k].value==null?'':String(inputs[k].value)+(inputs[k].unit?' '+inputs[k].unit:''))).join(' · '),'margin:0 0 8px;color:#33424d');sm.id='lkpknown';card.appendChild(sm)}   /* 이미 확정된 값은 한 줄로만 */
  const tb=el('table',null,'width:100%;border-collapse:collapse');
  for(const k of ask){const it=inputs[k];if(!it)continue;const tr=el('tr',null,'border-top:1px solid #e3e8ec');tr.dataset.k=k;tr.dataset.status=it.status;
   tr.appendChild(el('th',KO[k],'text-align:left;padding:6px 4px;font-weight:600;vertical-align:top;width:34%'));
   const td=el('td',null,'padding:6px 4px');
   if(one&&k==='support'){tr.firstChild.textContent='계산에 적용할 지지';td.appendChild(el('span',inputs.support.value+'(왼쪽 핀·오른쪽 롤러)'))}
   else if(it.status==='from_studio'){td.appendChild(el('span',(it.value==null?'':String(it.value)+(it.unit?' '+it.unit:''))+'  ('+ST.from_studio+')'))}
   else if(k==='unit'||k==='support'){const lab=el('label');const cb=document.createElement('input');cb.type='checkbox';ctrl[k]={cb};lab.appendChild(cb);lab.appendChild(document.createTextNode(' '+(k==='unit'?'길이 단위는 mm입니다':(it.value||'양 끝 핀·롤러 단순 지지')+'로 확인합니다')));td.appendChild(lab);td.appendChild(el('div',it.reason||'','color:#8a5a00;font-size:12px'))}
   else{const inp=document.createElement('input');inp.type='text';inp.inputMode='decimal';inp.style.cssText='width:9em;padding:4px';if(it.value!=null)inp.value=String(it.value);inp.setAttribute('aria-label',KO[k]);ctrl[k]={inp,orig:it.value};td.appendChild(inp);
    if(it.value!=null){const lab=el('label',null,'margin-left:8px');const cb=document.createElement('input');cb.type='checkbox';ctrl[k].cb=cb;lab.appendChild(cb);lab.appendChild(document.createTextNode(' 이 값으로 확인'));td.appendChild(lab)}
    td.appendChild(el('div',(ST[it.status]||it.status)+(it.reason?' — '+it.reason:''),'color:#8a5a00;font-size:12px'))}
   tr.appendChild(td);tb.appendChild(tr)}
  card.appendChild(tb);
  const msg=el('p','','margin:8px 0;color:#9b2c2c;min-height:1.3em');card.appendChild(msg);
  if(one)card.appendChild(el('p','표시된 지지와 입력한 탄성계수를 확정합니다. 계산은 다음 화면에서 시작할 수 있습니다.','margin:0 0 8px;color:#33424d'));
  const go=el('button',one?'이 조건으로 확정하고 Physics 열기':'확정하고 Physics에서 열기','padding:9px 14px;background:#1f6f78;color:#fff;border:0;border-radius:8px;cursor:pointer');go.type='button';
  go.onclick=async()=>{const set={},confirm=[];msg.textContent='';
   for(const k in ctrl){const x=ctrl[k];
    if(x.inp){const t=x.inp.value.trim();if(t===''){if(inputs[k].status!=='from_studio'){msg.textContent=KO[k]+' 값을 입력하세요.';return}continue}const n=Number(t);if(!isFinite(n)){msg.textContent=KO[k]+': 숫자를 입력하세요.';return}
      if(x.orig==null||n!==x.orig)set[k]=n;if(x.orig!=null&&!x.cb.checked&&n===x.orig){msg.textContent=KO[k]+' 값을 확인(체크)하세요.';return}if(x.orig!=null)confirm.push(k)}
    else if(x.cb){if(!x.cb.checked){msg.textContent=KO[k]+' 항목을 확인(체크)하세요.';return}confirm.push(k)}}
   if(one)confirm.push('support');
   go.disabled=true;let r;try{r=await post({mode:'start',project:pj,seed,set,confirm})}catch(e){go.disabled=false;msg.textContent='서버에 연결하지 못했습니다.';return}
   if(r.opened&&r.session){location.href='?session='+encodeURIComponent(r.session.id)+'&project='+encodeURIComponent(pj)}
   else{go.disabled=false;msg.textContent=r.change_error||(r.conversion&&r.conversion.reason)||'열지 못했습니다.'}};
  card.appendChild(go);card.appendChild(el('span','  '));card.appendChild(back());
  if(one){const ei=card.querySelector('input[type=text]');if(ei)ei.focus()}}
 (async()=>{card.appendChild(el('p','Studio 기록을 읽는 중…'));
  try{const sr=await fetch('/api/result/'+encodeURIComponent(rid)+'/physics_seed?project='+encodeURIComponent(pj));
   if(!sr.ok){return fail('Studio에서 이 결과를 읽지 못했습니다('+sr.status+').','프로젝트 '+pj+' 에 결과 '+rid+' 가 있는지 확인하세요.')}
   seed=await sr.json();const out=await post({mode:'preview',project:pj,seed});const rs=q.get('new')==='1'?[]:((out&&out.resume)||[]);   /* 주소에 new=1: 이어 열지 않고 새로 확인한다(같은 보로 검토를 하나 더 만들 때) */
   if(out.conversion&&out.conversion.status!=='rejected'&&rs.length===1&&!rs[0].changed.length&&!(rs[0].unknown||[]).length){card.textContent='';card.appendChild(el('p','이전에 확인한 조건으로 이어 엽니다…'));return openS(rs[0].id,true)}   /* 확인을 끝낸 세션이 하나뿐이고 Studio 값 그대로면 다시 묻지 않는다(뒤로 가면 Studio) */
   if(out.conversion&&out.conversion.status!=='rejected'&&rs.length)return choose(out);
   render(out)}catch(e){fail('Studio 기록을 읽지 못했습니다.',String(e&&e.message||e))}})();
})();
"""


FAB_PIN_JS = r"""
(function(){
 const q=new URLSearchParams(location.search);let API='';try{API=JSON.parse(document.getElementById('cfg').textContent).api_base||''}catch(e){}
 if(API.charAt(0)!=='/')return;      // 같은 출처 통합 주소에서만(보드는 Studio 서버가 가진다)
 const btn=document.createElement('button');btn.type='button';btn.id='fabpin';btn.textContent='FAB에 담기';
 btn.style.cssText='position:fixed;left:12px;bottom:12px;z-index:40;padding:8px 12px;background:#1f6f78;color:#fff;border:0;border-radius:8px;cursor:pointer;display:none';
 const note=document.createElement('div');note.id='fabpinnote';note.setAttribute('role','status');note.style.cssText='position:fixed;left:12px;bottom:54px;z-index:40;max-width:340px;background:#fff;border:1px solid #c9d3da;border-radius:8px;padding:8px 10px;font:13px/1.4 system-ui,sans-serif;display:none';
 document.body.appendChild(btn);document.body.appendChild(note);
 const sid=()=>new URLSearchParams(location.search).get('session');
 const say=(t,bad,href)=>{note.textContent='';note.style.display='block';note.style.color=bad?'#9b2c2c':'#1d2a33';note.appendChild(document.createTextNode(t));if(href){const a=document.createElement('a');a.id='fabpinopen';a.href=href;a.textContent=' FAB에서 보기';a.style.color='#1f6f78';a.style.fontWeight='600';note.appendChild(a)}};
 /* 방금 고정한(또는 이미 담겨 있는) 이 결과의 고정본: 같은 세션 개정·같은 결과 ID인 보드 항목의 사람용 화면 주소 */
 const pinOf=(bv,rev,rid)=>{const it=((bv&&bv.items)||[]).filter(x=>x.pin&&x.open_url&&x.current_version===rev&&(!rid||x.pin_result_id===rid)).pop();return it?it.open_url:''};
 setInterval(()=>{btn.style.display=sid()?'block':'none'},700);
 btn.onclick=async()=>{const id=sid();if(!id)return;btn.disabled=true;
  try{const sr=await fetch(API+'/api/session?id='+encodeURIComponent(id));const sb=await sr.json();if(!sr.ok){say(sb.error||'세션을 읽지 못했습니다.',true);return}
   const st=sb.state||{},pj=(st.link||{}).project_id;if(!pj){say('이 세션은 Studio 프로젝트에 연결돼 있지 않아 담을 수 없습니다.',true);return}
   if(!((st.result_refs||{}).current)){say('아직 계산한 결과가 없어 담을 수 없습니다. 먼저 계산하세요.',true);return}
   const bv=await (await fetch('/api/fab/board?project='+encodeURIComponent(pj))).json();const rid=(st.result_refs.current||{}).result_id;
   const had=pinOf(bv,sb.revision,rid);if(had){say('이 결과(세션 개정 '+sb.revision+')는 이미 FAB에 담겨 있습니다. 다시 담지 않았습니다.',false,had);return}   /* 같은 결과는 기존 고정본을 연다(쓰기 없음) */
   const r=await fetch('/api/fab/board',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({project:pj,op:'pin_session',session_id:id,session_revision:sb.revision,expected_revision:bv.revision})});
   const j=await r.json();if(!r.ok){say((j.error||'담지 못했습니다.')+(r.status===409?' 다른 창에서 보드가 바뀌었습니다. 다시 시도하세요.':''),true);return}
   say('이 시점의 결과(세션 개정 '+sb.revision+')를 FAB에 고정해 담았습니다.',false,pinOf(j,sb.revision,rid)||'/fab?project='+encodeURIComponent(pj))}
  catch(e){say('서버에 연결하지 못했습니다.',true)}finally{btn.disabled=false}};
})();
"""
