"""CAD 조건 입력 폼(화면 층): 현재 세션의 CAD(서버 보관 STEP)를 자동으로 연결하고, 사용자는 JSON·산출물 ID를 입력하지 않고 해석 종류·단위가 있는 조건·면 선택을 고른다.

- 서버 쪽 `context(sid)`는 세션이 참조하는 STEP 산출물과 그 바이트에서 읽은 면 목록만 돌려준다(읽기만, 계산하지 않음). 형상 커널 검사는 아니다(텍스트 엔티티 목록).
- 확인은 기존 `/api/cad/request/check`를 그대로 쓴다. 이 화면은 조건 카드(JSON)를 만들어 보낼 뿐이며, 수치·단위 판정과 지원 범위 판정은 서버가 한다.
- 열 전용은 구조 물성·구속 입력과 구속 검증이 '해당 없음'이다. 열탄성만 구조 입력과 구속 검증 전 상태를 보인다.
"""
from __future__ import annotations

from typing import Any


def context(sid: str) -> dict[str, Any]:
    """{project_id, session_id, steps:[{artifact_id, sha256, cad_version, geometry_revision, faces:[…], solids, closed, status}], current}. 읽기만 한다."""
    from cont.service import cad_request
    from cont.view.phys3d import session, step_store
    st = session.read_state(sid)
    if st is None:
        return {"session_id": sid, "project_id": None, "steps": [], "current": None, "error": "세션을 읽을 수 없습니다"}
    link = st.get("link") if isinstance(st.get("link"), dict) else {}
    steps: list[dict[str, Any]] = []
    for r in st.get("step_refs") or []:
        aid = r.get("artifact_id") if isinstance(r, dict) else None
        item: dict[str, Any] = {"artifact_id": aid, "cad_version": (r or {}).get("cad_version") if isinstance(r, dict) else None}
        try:
            a = step_store.get(aid)
            inv = cad_request.inventory_from_step(a["raw"], a["sha256"], a.get("cad_version"))
            item.update(status="ok", sha256=a["sha256"], geometry_revision=inv["geometry_revision"], faces=inv["faces"], solids=inv["solids"], closed=inv["closed"])
        except step_store.StepArtifactError as e:
            item.update(status="missing" if "없습니다" in str(e) else "hash_mismatch", reason=str(e), faces=[])
        steps.append(item)
    cur = next((s for s in reversed(steps) if s["status"] == "ok"), None)
    return {"session_id": sid, "project_id": link.get("project_id"), "steps": steps, "current": cur["artifact_id"] if cur else None,
            "note": "서버가 보관한 STEP 산출물의 텍스트 엔티티에서 읽은 목록입니다. 형상 커널 검사(수밀·위상)는 아닙니다.", "read_only": True}


CAD_FORM_JS = r"""
(function(){'use strict';
 const q=new URLSearchParams(location.search),sid=q.get('session');if(!sid)return;
 let API='';try{API=JSON.parse(document.getElementById('cfg').textContent).api_base||''}catch(e){}
 const el=(t,txt,css)=>{const e=document.createElement(t);if(txt!=null)e.textContent=txt;if(css)e.style.cssText=css;return e};
 const rail=document.getElementById('railbody'),cond=document.getElementById('condBox');if(!rail||!cond)return;
 const box=el('details');box.className='card fold';box.id='cadBox';const sum=el('summary','CAD 입력 확인 ');sum.append(el('span','(계산하지 않습니다)')); sum.lastChild.className='note';box.appendChild(sum);
 const body=el('div',null,'display:grid;gap:8px;padding:6px 0');body.id='cadform';box.appendChild(body);cond.after(box);
 let ctx=null,project=null,pending=false,rows={bd:[],cs:[]};
 const U={k:['W/mK'],temp:['degC','K'],h:['W/m2K'],flux:['W/m2','kW/m2'],E:['GPa','MPa','Pa'],alpha:['1e-6/K','1/K'],len:['mm','m','um']};
 const fld=(lab,node)=>{const l=el('label',lab+' ');l.style.cssText='display:flex;gap:6px;align-items:center;flex-wrap:wrap';l.appendChild(node);return l};
 const sel=(opts,id,val)=>{const s=el('select');if(id)s.id=id;for(const [v,t] of opts){const o=el('option',t);o.value=v;s.appendChild(o)}if(val!=null)s.value=val;s.style.minHeight='36px';return s};
 const num=(id,ph,w)=>{const i=el('input');i.type='text';i.inputMode='decimal';if(id)i.id=id;i.placeholder=ph||'';i.style.cssText='min-height:36px;width:'+(w||'90px');return i};
 const unitSel=(k,id)=>sel(U[k].map(u=>[u,u]),id);
 const faces=()=>{const s=(ctx&&ctx.steps||[]).find(x=>x.artifact_id===($('cadstepsel')||{}).value);return s&&s.faces?s.faces:[]};
 function $(i){return document.getElementById(i)}
 function faceSel(blank){const f=faces();if(!f.length){const i=num(null,'면 태그(예: #12)','110px');i.setAttribute('aria-label','면');return i}const s=sel((blank?[['','— 면을 다시 선택하세요 —']]:[]).concat(f.map(x=>[x,x])));s.setAttribute('aria-label','면 선택');if(blank)s.value='';return s}
 function build(){body.textContent='';
  const steps=(ctx&&ctx.steps||[]).filter(s=>s.status==='ok');
  const top=el('div');
  if(steps.length){const s=sel(steps.map(x=>[x.artifact_id,'CAD '+(x.cad_version||'')+' · '+x.artifact_id]),'cadstepsel',ctx.current);s.setAttribute('aria-label','CAD 선택');
   const chg=el('span','현재 세션의 CAD로 자동 선택됨','color:#51606b;font-size:12px');chg.id='cadstepnote';s.onchange=()=>{chg.textContent='선택을 바꿨습니다: '+s.value+' (면 목록을 다시 읽었습니다)';buildRows()};
   top.append(fld('현재 CAD',s),chg)}
  else top.append(el('p','이 세션에 서버가 보관한 STEP이 없습니다. 면 선택과 형상 검증은 할 수 없고, 면은 태그로 직접 적어야 합니다.','margin:0;color:#8a4b00'));
  const an=sel([['thermal','열 전용'],['thermoelastic','열탄성(열→구조)']],'cadanalysis','thermal');an.onchange=paintAn;
  const k=num('cadk','열전도율');const kS=el('input');kS.id='cadksrc';kS.placeholder='출처(필수)';kS.style.minHeight='36px';const kC=el('input');kC.type='checkbox';kC.id='cadkok';
  const thermal=el('div',null,'display:grid;gap:6px');thermal.id='cadthermal';
  thermal.append(el('b','열 조건'),fld('열전도율',k),fld('',unitSel('k','cadkunit')),fld('출처',kS),fld('내가 확정한 값',kC));
  const bd=el('div');bd.id='cadbd';const addB=el('button','＋ 열 경계 추가');addB.type='button';addB.id='cadaddbd';addB.onclick=()=>addBd();
  const ack=el('input');ack.type='checkbox';ack.id='cadack';
  thermal.append(bd,addB,fld('경계를 지정하지 않은 면은 단열로 계산되는 것을 확인했습니다',ack));
  const st=el('div',null,'display:grid;gap:6px');st.id='cadstruct';
  const E=num('cadE','탄성계수'),nu=num('cadnu','푸아송비',' 70px'),al=num('cadal','열팽창계수'),rt=num('cadrt','기준온도'),sSrc=el('input'),sOk=el('input');sSrc.id='cadssrc';sSrc.placeholder='출처(필수)';sSrc.style.minHeight='36px';sOk.type='checkbox';sOk.id='cadsok';
  st.append(el('b','구조 조건(열탄성만)'),fld('E',E),fld('',unitSel('E','cadEunit')),fld('ν',nu),fld('α',al),fld('',unitSel('alpha','cadalunit')),fld('무응력 기준온도',rt),fld('',unitSel('temp','cadrtunit')),fld('출처',sSrc),fld('내가 확정한 값',sOk));
  const cs=el('div');cs.id='cadcs';const addC=el('button','＋ 구속 추가');addC.type='button';addC.id='cadaddcs';addC.onclick=()=>addCs();
  st.append(cs,addC,el('p','하중 입력은 아직 이 폼에 없습니다(하중 없는 열팽창만).','margin:0;color:#51606b;font-size:12px'));
  const go=el('button','확인(계산하지 않음)');go.type='button';go.id='cadgo';go.onclick=check;
  const out=el('div',null,'margin-top:6px');out.id='cadout';out.setAttribute('role','status');out.setAttribute('aria-live','polite');
  const adv=el('details');adv.id='cadadv';adv.append(el('summary','고급(개발자): 요청 JSON'));const ta=el('textarea',null,'width:100%;min-height:90px;font:12px monospace');ta.id='cadcard';ta.setAttribute('aria-label','CAD 해석 요청 카드(JSON)');
  const st2=el('input');st2.id='cadstep';st2.placeholder='STEP 산출물 ID(비우면 위의 현재 CAD)';st2.style.cssText='min-width:240px;min-height:32px';
  const gj=el('button','JSON으로 확인');gj.type='button';gj.id='cadgojson';gj.onclick=()=>run(null);adv.append(ta,el('br'),st2,el('span',' '),gj);
  body.append(top,fld('해석 종류',an),thermal,st,go,out,adv);rows={bd:[],cs:[]};addBd();addCs();paintAn()}
 function paintAn(){const t=$('cadanalysis').value==='thermoelastic';$('cadstruct').style.display=t?'grid':'none'}
 const faceOf=r=>{const f=r.querySelector('[aria-label=면],[aria-label="면 선택"]');return f?f.value:''};   // 전송값은 항상 지금 화면의 요소에서 읽는다(교체된 이전 요소를 가리키지 않는다)
 function buildRows(){for(const r of rows.bd.concat(rows.cs)){const f=r.querySelector('[aria-label=면],[aria-label="면 선택"]');if(f){const n=faceSel(true);f.replaceWith(n);   // CAD가 바뀌면 이전 면 선택을 승계하지 않는다: 같은 #태그라도 다른 형상의 면일 수 있다
   r.querySelector('.rowerr').textContent='CAD가 바뀌어 면 선택을 비웠습니다. 다시 선택해 주세요';r.style.borderLeftColor='#b45309'}}}
 function addBd(){const r=el('div',null,'display:flex;gap:6px;flex-wrap:wrap;align-items:center;border-left:3px solid transparent;padding-left:6px');r.dataset.row='bd';
  const f=faceSel(),kd=sel([['temperature','지정온도'],['convection','대류'],['inward_flux','유입 열유속']]);kd.setAttribute('aria-label','경계 종류');
  const v1=num(null,'값','80px'),u1=unitSel('temp'),v2=num(null,'주위온도','80px'),u2=unitSel('temp'),del=el('button','삭제');del.type='button';
  const msg=el('span',null,'color:#b42318;font-size:12px');msg.className='rowerr';
  const set=()=>{const c=kd.value;v1.placeholder=c==='convection'?'대류계수 h':c==='temperature'?'온도':'열유속';u1.replaceChildren(...(c==='convection'?U.h:c==='temperature'?U.temp:U.flux).map(u=>{const o=el('option',u);o.value=u;return o}));v2.style.display=u2.style.display=c==='convection'?'':'none'};
  kd.onchange=set;set();del.onclick=()=>{rows.bd=rows.bd.filter(x=>x!==r);r.remove()};r.append(f,kd,v1,u1,v2,u2,del,msg);r._g=()=>({tag:faceOf(r),kind:kd.value,v:v1.value,u:u1.value,a:v2.value,au:u2.value});rows.bd.push(r);$('cadbd').appendChild(r)}
 function addCs(){const r=el('div',null,'display:flex;gap:6px;flex-wrap:wrap;align-items:center;border-left:3px solid transparent;padding-left:6px');r.dataset.row='cs';
  const f=faceSel(),c=sel([['0','x 방향'],['1','y 방향'],['2','z 방향']]);c.setAttribute('aria-label','구속 방향');const v=num(null,'변위(기본 0)','90px'),u=unitSel('len'),del=el('button','삭제');del.type='button';const msg=el('span',null,'color:#b42318;font-size:12px');msg.className='rowerr';
  del.onclick=()=>{rows.cs=rows.cs.filter(x=>x!==r);r.remove()};r.append(f,c,v,u,del,msg);r._g=()=>({tag:faceOf(r),c:+c.value,v:v.value,u:u.value});rows.cs.push(r);$('cadcs').appendChild(r)}
 const n=(s)=>{const t=String(s).trim().replace(',','.');return t===''?NaN:Number(t)};
 const prop=(v,u,src,ok)=>{const p={value:n(v),unit:u};if(src)p.source=src;if(ok)p.confirmed_by='user';return p};
 function card(){const an=$('cadanalysis').value,st=(ctx&&ctx.steps||[]).find(x=>x.artifact_id===($('cadstepsel')||{}).value);
  const c={analysis:an,project_id:project,caller_ref:project+'/'+sid,geometry_revision:st?st.geometry_revision:'unknown',problem_revision:'form-'+Date.now().toString(36),idempotency_key:'form-'+Date.now().toString(36)+Math.random().toString(36).slice(2,8),mode:'steady',interface:{type:'perfect_contact'},acknowledged_defaults:$('cadack').checked?['adiabatic_unspecified']:[]};
  const k=prop($('cadk').value,$('cadkunit').value,$('cadksrc').value,$('cadkok').checked);
  c.thermal={material:{k},boundaries:rows.bd.map(r=>{const g=r._g();if(g.kind==='convection')return{tag:g.tag,kind:g.kind,h:n(g.v),h_unit:g.u,ambient:n(g.a),ambient_unit:g.au};return{tag:g.tag,kind:g.kind,value:n(g.v),unit:g.u}})};
  if(an==='thermoelastic'){c.coupling='one_way';c.structural={material:{E:prop($('cadE').value,$('cadEunit').value,$('cadssrc').value,$('cadsok').checked),nu:{value:n($('cadnu').value),source:$('cadssrc').value,confirmed_by:$('cadsok').checked?'user':''},alpha:prop($('cadal').value,$('cadalunit').value,$('cadssrc').value,$('cadsok').checked)},
   reference_temperature:{value:n($('cadrt').value),unit:$('cadrtunit').value},constraints:rows.cs.map(r=>{const g=r._g();const o={tag:g.tag,component:g.c};if(g.v.trim()!==''){o.value=n(g.v);o.unit=g.u}return o}),loads:[]}}
  return c}
 function mark(errs){for(const r of rows.bd.concat(rows.cs)){r.style.borderLeftColor='transparent';r.querySelector('.rowerr').textContent=''}
  for(const e of errs||[]){const m=/^(thermal\.boundaries|structural\.constraints)\[(\d+)\]/.exec(e.field||'');if(!m)continue;const r=(m[1]==='thermal.boundaries'?rows.bd:rows.cs)[+m[2]];if(r){r.style.borderLeftColor='#b42318';r.querySelector('.rowerr').textContent=e.message||e.code}}}
 async function check(){run(card())}
 async function run(c){const out=$('cadout');if(pending)return;pending=true;$('cadgo').disabled=true;$('cadgojson').disabled=true;out.textContent='확인하는 중(계산하지 않습니다)…';
  try{let card_=c,stepId=(ctx&&ctx.current)?($('cadstepsel')||{}).value:null;if(!card_){try{card_=JSON.parse($('cadcard').value)}catch(e){out.textContent='카드가 올바른 JSON이 아닙니다. 계산하지 않았습니다.';return}stepId=$('cadstep').value.trim()||null}
   else $('cadcard').value=JSON.stringify(card_,null,1);
   const b={card:card_};if(stepId)b.step_artifact_id=stepId;
   let r,j={};try{r=await fetch(API+'/api/cad/request/check',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});try{j=await r.json()}catch(e){}}catch(e){out.textContent='서버에 연결하지 못했습니다. 입력은 그대로 두었습니다. 다시 눌러 주세요(계산하지 않았습니다).';return}
   if(!r.ok&&!j.errors){out.textContent=(j.error||'확인하지 못했습니다')+' (입력은 그대로 두었습니다. 계산하지 않았습니다)';return}
   render(j,card_)}finally{pending=false;$('cadgo').disabled=false;$('cadgojson').disabled=false}}
 function render(j,card_){const out=$('cadout');out.textContent='';const an=card_&&card_.analysis,thermalOnly=an==='thermal',inv=j.inventory,errs=j.errors||[];mark(errs);
  const terr=errs.filter(e=>/^thermal/.test(e.field||'')),serr=errs.filter(e=>/^structural/.test(e.field||''));
  const rows_=[['요청 형식과 단위',errs.length?'✕ 필드 오류 '+errs.length+'건: '+errs.map(e=>(e.field||'')+' '+(e.message||'')).join(' / '):'✓ 형식과 단위 변환 통과'],
   ['자료·개정·면 선택',inv?((j.unsupported||[]).some(m=>/면|선택|태그|#/.test(m))?'✕ 서버가 읽은 면 목록과 맞지 않는 선택이 있음(해당 행에 표시)':'✓ 서버가 보관한 STEP에서 읽은 목록 기준(솔리드 '+inv.solids+'개, 면 '+inv.faces+'개)'):'… 서버가 확인한 형상 목록 없음: 면 선택을 검증하지 못했습니다'],
   ['형상 커널 검증','… 미연결: STEP 안의 텍스트 목록만 읽었고 수밀·위상 유효성은 확인하지 않았습니다'],
   ['열 경계 확인',terr.length?'✕ 열 경계 오류 '+terr.length+'건':((j.unsupported||[]).some(m=>/Neumann|지정온도·대류/.test(m))?'✕ 지정온도·대류 경계가 없습니다':'✓ 열 경계 입력 확인(지정하지 않은 면은 단열)')],
   ['구조 구속 충분성',thermalOnly?'해당 없음: 열 전용 해석은 구조 구속 검증 대상이 아닙니다':'… 엔진의 구속 검증 전: 구속 개수나 방향으로 안정한 구조라고 판단하지 않습니다'],
   ['엔진 제공',(j.engine&&j.engine.provided)?'✓ 승인된 엔진이 연결됨':'✕ 승인된 실제 엔진이 연결되지 않았습니다'],
   ['실행 가능',j.runnable?'✓ 실행할 수 있습니다':'✕ 실행할 수 없습니다'+((j.needs_confirmation||[]).length||(j.unsupported||[]).length?' — 아래 사유를 먼저 해결하세요':'')]];
  const tb=el('table',null,'border-collapse:collapse;width:100%');for(const [k,v] of rows_){const tr=el('tr');tr.append(el('th',k,'text-align:left;border:1px solid #d7dde2;padding:4px 8px;width:30%'),el('td',v,'border:1px solid #d7dde2;padding:4px 8px'));tb.appendChild(tr)}
  const badge=el('p',{ready:'요청 형식 정상(계산 아님)',needs_confirmation:'확인이 더 필요합니다',unsupported:'지원하지 않는 요청입니다'}[j.status]||String(j.status));badge.id='cadstatus';
  out.append(badge,tb);for(const [t,l] of [['지원 밖',j.unsupported],['확인 필요',j.needs_confirmation]])if(l&&l.length){const u=el('ul');u.setAttribute('aria-label',t);for(const m of l)u.appendChild(el('li',m));out.appendChild(el('b',t));out.appendChild(u)}}
 window.__cadForm={open:()=>{const tb=document.querySelector('#auxSeg button[data-aux="cond"]');if(tb&&tb.getAttribute('aria-pressed')!=='true')tb.click();box.open=true;box.scrollIntoView({block:'nearest'});const f=$('cadanalysis');if(f)f.focus()},ready:false};
 (async()=>{try{const s=await fetch(API+'/api/session?id='+encodeURIComponent(sid));const j=await s.json();project=j.state&&j.state.link&&j.state.link.project_id;if(!project)return;
  const r=await fetch(API+'/api/cad/request/context?session='+encodeURIComponent(sid));ctx=await r.json();build();window.__cadForm.ready=true;box.hidden=false}catch(e){}})();
 box.hidden=true;
})();
"""
