"""Studio·Physics·FAB가 함께 쓸 결과 확대 보기와 공통 화면 토큰 (표준 라이브러리 화면 조각).

확대해서 여는 항목 종류(`kind`)는 이미지(`image`)와 3D·4D 장면(`scene`: 같은 장면 보기를 틀 안에서 연다)이다. 그래프는 같은 방식으로 이어 붙인다.
아직 지원하지 않는 종류는 눌러지는 버튼을 만들지 않고 "아직 지원하지 않는 형식"이라고 알린다.
기본 테마는 밝은 화면 하나다(OS 다크 모드가 다른 디자인을 만들지 않는다).
"""
from __future__ import annotations

TOKENS = {"bg": "#FAFAF7", "panel": "#FFFFFF", "ink": "#182C40", "sub": "#596674", "line": "#E2E7E7", "sig": "#397F83", "hyp": "#A96F4F", "bad": "#B3261E", "me": "#E6F1F1"}

CSS = """
:root{--bg:#FAFAF7;--panel:#FFFFFF;--ink:#182C40;--sub:#596674;--line:#E2E7E7;--sig:#397F83;--hyp:#A96F4F;--bad:#B3261E;--me:#E6F1F1;color-scheme:light}
*{box-sizing:border-box}
[hidden]{display:none!important}
button,.btn{font:inherit;min-height:40px;border:1px solid var(--line);border-radius:8px;padding:0 14px;background:var(--panel);color:var(--ink);cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:6px;text-decoration:none}
button.pri{background:var(--sig);border-color:var(--sig);color:#fff}button:disabled{opacity:.5;cursor:default}
button:hover:not(:disabled),.btn:hover{border-color:var(--sig)}
:focus-visible{outline:2px solid var(--sig);outline-offset:2px}
.badge{display:inline-block;font-size:12.5px;line-height:20px;padding:0 8px;border-radius:10px;border:1px solid var(--line);color:var(--sub);background:var(--panel)}
.badge.real{border-color:var(--sig);color:var(--sig)}.badge.fake{border-color:var(--hyp);color:#7A4A30}
.ov{position:fixed;inset:0;z-index:60;background:rgba(24,44,64,.45);display:flex;align-items:center;justify-content:center;padding:20px}
.ov[hidden]{display:none}
.box{background:var(--panel);border-radius:12px;border:1px solid var(--line);width:min(1100px,100%);max-height:100%;display:flex;flex-direction:column;overflow:hidden}
.box>header{display:flex;align-items:center;gap:8px;padding:10px 14px;border-bottom:1px solid var(--line)}
.box>header h2{font-size:16px;margin:0;flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.vtabs{display:flex;flex-wrap:wrap;gap:6px;align-items:center;padding:8px 14px 0}.vtabs button{border-radius:999px;min-height:40px}.vtabs button[aria-selected=true]{background:var(--me);border-color:var(--sig);color:var(--sig);font-weight:600}.vtabs button:disabled{opacity:1;color:#7B8794;background:var(--bg)}.vtr{font-size:13px;color:var(--sub)}
.vstage{flex:1;min-height:240px;overflow:auto;background:#EFF1EE;display:flex;padding:12px}
.vstage img{margin:auto;display:block;max-width:none;background:#fff}
.vstage.fit img{max-width:100%;max-height:calc(100dvh - 340px);object-fit:contain}
.vtools{display:flex;flex-wrap:wrap;gap:8px;padding:10px 14px;border-top:1px solid var(--line);align-items:center}
.vtools .sp{flex:1}
.vmore{position:relative}.vmore summary{list-style:none;cursor:pointer;min-height:44px;display:inline-flex;align-items:center;padding:0 12px;border:1px solid var(--line);border-radius:8px}.vmore summary::-webkit-details-marker{display:none}
.vmore:not([open]) .vmenu{display:none}   /* 닫힌 메뉴는 도킹 모드에서도 보이지 않게 한다 */
.vmenu{position:absolute;right:0;bottom:calc(100% + 4px);z-index:5;background:#fff;border:1px solid var(--line);border-radius:10px;padding:6px;display:flex;flex-direction:column;gap:4px;min-width:180px}.vmenu>*{min-height:44px;text-align:left}
.vcalc{margin:0 14px 8px;padding:8px 12px;border:1px solid var(--line,#d5dbd7);border-radius:8px;background:#f3f8f6;font-size:14px;line-height:1.5}.vcalc b{font-weight:600}
.vinfo{padding:0 14px 12px;font-size:13.5px;color:var(--sub);overflow:auto;max-height:30dvh}
.vinfo summary{cursor:pointer;min-height:32px;line-height:32px;color:var(--ink)}.vinfo dl{margin:4px 0;display:grid;grid-template-columns:max-content 1fr;gap:2px 12px}.vinfo dd{margin:0;overflow-wrap:anywhere}
.vframe{width:100%;height:min(70dvh,640px);border:0;background:#fff;border-radius:8px}
.vnone{margin:auto;color:var(--sub);text-align:center;padding:30px}
.ov.dock{position:static;z-index:auto;background:none;padding:0;display:flex;flex:0 1 36%;min-width:340px;max-width:560px;border-left:1px solid var(--line)}
.ov.dock .box{width:100%;max-height:none;height:100%;border:0;border-radius:0}.ov.dock .vstage.fit img{max-height:calc(100dvh - var(--psw,0px) - 300px)}
.ov.dock.empty{display:none}.ov.dock.empty .vtabs,.ov.dock.empty .vtools,.ov.dock.empty .vinfo,.ov.dock.empty .vcalc{display:none}.ov.dock.empty .vstage{align-items:center;justify-content:center}
@media(max-width:600px){.ov{padding:0}.box{width:100%;height:100%;border-radius:0;border:0;max-height:none}.vstage.fit img{max-height:calc(100dvh - 300px)}}
"""

HTML = """
<div class="ov" id="vw" role="dialog" aria-modal="true" aria-labelledby="vwt" hidden>
 <div class="box"><header><h2 id="vwt">결과 보기</h2><span id="vwb"></span><button id="vwx" type="button" aria-label="닫기">닫기</button></header>
  <div class="vtabs" role="tablist" aria-label="보기 방식"><button type="button" role="tab" id="vtb1" aria-selected="true">이미지</button><button type="button" role="tab" id="vtb2" aria-selected="false" disabled>그래프</button><button type="button" role="tab" id="vtb3" aria-selected="false" disabled>3D</button><span id="vtbr" class="vtr"></span></div>
  <div class="vstage fit" id="vws" tabindex="0" aria-label="결과 확대 영역"></div>
  <div class="vcalc" id="vwcalc" role="status" hidden></div>
  <div class="vtools" id="vwtl">
   <button type="button" id="vwp" aria-label="이전 결과">이전</button><button type="button" id="vwn" aria-label="다음 결과">다음</button>
   <button type="button" id="vwf">맞춤</button><button type="button" id="vwm" aria-label="축소">−</button><button type="button" id="vwa" aria-label="확대">+</button>
   <span class="sp"></span><span id="vwmsg" class="badge" role="status" hidden></span><a class="btn" id="vwo" hidden>Physics에서 편집</a><details class="vmore" id="vwmore"><summary aria-label="더 보기 메뉴">더 보기</summary><div class="vmenu" role="group" aria-label="더 보기"><button type="button" id="vwv" hidden>이 보기 저장</button><button type="button" id="vwc" hidden>이전 버전과 비교</button><button type="button" id="vwk">검토 기록 저장</button><a class="btn" id="vwd" download>원본 받기</a></div></details>
  </div>
  <details class="vinfo" id="vwi"><summary>실행 정보</summary><dl id="vwdl"></dl></details>
 </div>
</div>
"""

JS = """
window.ConT=window.ConT||{};
(function(C){
 const $=id=>document.getElementById(id);
 const esc=x=>String(x).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
 C.esc=esc;
 // 결과 기록(/api/results의 한 항목) → 확대 보기 항목. Studio·Physics가 같은 결과 ID·version을 같은 방식으로 연다.
 const num=id=>String(parseInt((String(id).match(/^(?:img|scn|str)-([0-9]+)-/)||[0,0])[1],10));
 const badge=r=>r.real?'<span class="badge real">실제 생성</span>':'<span class="badge fake">가짜 자리표시 그림(실제 이미지 아님)</span>';
 const sbadge=()=>'<span class="badge fake">설명용 장면(계산·측정 결과 아님)</span>';
 const pj=(r,sep)=>r.project?sep+"project="+encodeURIComponent(r.project):"";
 const ver=r=>(r.version>1?"version "+r.version+" (부모 "+r.parent+")":"version 1(원본)")+(r.recovered?" · 복구됨(기록 없이 파일만 남아 되살림)":"");
 const KB={image:"설명 이미지",structure:"구조 단면",scene:"3D 장면",calc:"계산 결과"};C.kindLabel=r=>r.kind==="structure"&&r.calc?"구조 단면 · 계산 결과 포함":KB[r.kind]||r.kind;
 const stbadge=r=>r.stale?'<span class="badge fake">이전 버전(현재 구조와 다름)</span>':'<span class="badge">구조 단면 · 코드가 그림</span>';
 const pnum=p=>p===null||p===undefined?"-":(p>=1000?p:Number(p).toPrecision(5).replace(/[.]?0+$/,""));
 function structInfo(r){const rows=[["결과 ID",r.id],["프로젝트",r.project||""],["대상 ID",r.target_id],["version",ver(r)],["현재 상태",r.stale?"이전 버전 — 같은 대상의 더 새 version이 있음(보존됨)":"최신 version"],["파일 상태",r.status||"확인 전"],["구분","구조 단면(2D). 생성 모델이 그린 이미지가 아님"],["이름",r.name],["변경",r.change_note||""],
  ["치수",r.dimension_status==="illustrative"?"설명용 기본값":r.dimension_status==="user_input"?"사용자 입력값":r.dimension_status==="partial_user_input"?"일부만 사용자 입력(나머지는 설명용 기본값)":r.dimension_status],["구조 version",r.structure_version],["WorldSpec version",r.world_version],["그린 코드",r.renderer],["생성 모델","사용 안 함"]];
  for(const [k,v] of Object.entries(r.params||{}))if(v!==null)rows.push(["매개변수 "+k,pnum(v)]);
  if(r.calc)rows.push(["계산 결과","최대 처짐 "+pnum(r.calc.max_deflection_mm)+" mm (위치 "+pnum(r.calc.max_at_x_mm)+" mm) · 출처 "+r.calc.source],["계산 조건","하중(N) "+pnum(r.calc.inputs.P)+" · 탄성계수(MPa) "+pnum(r.calc.inputs.E)+((r.calc.assumptions||[]).length?" · 기본 가정 있음":"")]);
  rows.push(["파일 해시(sha256)",r.sha256]);return rows}
 function item(r){if(r.kind==="structure")return{kind:"structure",latest:r.latest,rid:r.id,parent:r.parent,project:r.project,src:"/api/structure/"+r.id+"/view.svg"+pj(r,"?"),title:r.name+" · 구조 단면"+(r.version>1?" v"+r.version:""),badge:stbadge(r),alt:r.name+" 구조 단면",filename:r.id+".svg",calc:r.calc||null,info:structInfo(r)};
  if(r.kind==="scene")return{kind:"scene",latest:r.latest,rid:r.id,project:r.project,src:"/api/scene/"+r.id+"/view?embed=1"+pj(r,"&"),title:"장면 "+num(r.id),badge:sbadge(r),alt:r.name+" 3D·4D 장면",
  info:[["결과 ID",r.id],["프로젝트",r.project||""],["version",ver(r)],["파일 상태",r.status||"확인 전"],["구분","설명용 3D·4D 장면 (CAD 편집 아님)"],["이름",r.name],["명세 version",r.spec_version],["치수",r.dimension_status==="illustrative"?"설명용 값":r.dimension_status],["할 수 있는 조작",(r.capabilities||[]).join(", ")],["파일 해시(sha256)",r.sha256]]};
  return{kind:"image",rid:r.id,project:r.project,src:"/api/image/"+r.id+pj(r,"?"),title:"이미지 "+num(r.id),badge:badge(r),alt:r.prompt,filename:r.id+".png",
  info:[["결과 ID",r.id],["프로젝트",r.project||""],["version",ver(r)],["파일 상태",r.status||"확인 전"],["구분",r.real?"실제 생성":"가짜 자리표시 그림(실제 이미지 아님)"],["모델",r.model],["seed",r.seed],["크기",r.width+"×"+r.height],["해시(sha256)",r.sha256],["요청 묘사",r.prompt]]}}
 const thumb=r=>r.kind==="scene"?"/api/scene/"+r.id+"/thumb.svg"+pj(r,"?"):r.kind==="structure"?"/api/structure/"+r.id+"/thumb.svg"+pj(r,"?"):"/api/image/"+r.id+pj(r,"?");
 C.result={num,badge,sbadge,item,thumb,pj,stbadge};
 const stack=[];                                   // 열린 창 순서. Esc는 맨 위 창만 닫고, 닫으면 연 단추로 포커스를 돌려준다
 function focusables(el){return [...el.querySelectorAll('button:not([disabled]),a[href],summary,[tabindex="0"],input,textarea')].filter(e=>!e.closest("[hidden]")&&e.offsetParent!==null)}
 C.modal={
  open(el,opener){el.hidden=false;stack.push({el,opener});document.body.style.overflow="hidden";const f=focusables(el);(f.find(e=>e.dataset.first!==undefined)||f[0]||el).focus()},
  close(el){const i=stack.findIndex(s=>s.el===el);if(i<0)return;const [s]=stack.splice(i,1);el.hidden=true;if(!stack.length)document.body.style.overflow="";if(s.opener&&document.contains(s.opener))s.opener.focus()},
  top(){return stack.length?stack[stack.length-1].el:null}};
 document.addEventListener("keydown",e=>{const el=C.modal.top();if(!el)return;
  if(e.key==="Escape"){const mo=el.querySelector("#vwmore");if(mo&&mo.open){e.preventDefault();mo.open=false;mo.querySelector("summary").focus();return}e.preventDefault();C.modal.close(el);return}
  if(e.key==="Tab"){const f=focusables(el);if(!f.length)return;const a=f[0],b=f[f.length-1];
   if(e.shiftKey&&document.activeElement===a){e.preventDefault();b.focus()}else if(!e.shiftKey&&document.activeElement===b){e.preventDefault();a.focus()}}
  if(el.id==="vw"&&!/INPUT|TEXTAREA/.test(document.activeElement.tagName)){
   if(e.key==="ArrowLeft")go(-1);else if(e.key==="ArrowRight")go(1);else if(e.key==="+"||e.key==="=")zoom(1.25);else if(e.key==="-")zoom(0.8);else if(e.key==="0")fit()}});
 let items=[],idx=0,sc=1,base=0;
 const stage=()=>$("vws");
 function fit(){sc=1;stage().classList.add("fit");const im=stage().querySelector("img");if(im)im.style.width=""}
 function zoom(k){const st=stage(),im=st.querySelector("img");if(!im)return;
  if(st.classList.contains("fit")){const w=im.clientWidth||im.naturalWidth;st.classList.remove("fit");base=w;sc=1}
  sc=Math.max(.25,Math.min(8,sc*k));im.style.width=(base*sc)+"px"}
 function calcStrip(it){const el=$("vwcalc");const c=it.calc;if(!c){el.hidden=true;el.textContent="";return}el.textContent="";const a=(t,b)=>{const e=document.createElement(b?"b":"span");e.textContent=t;el.appendChild(e)};a("계산 결과(해석해) ");a("최대 처짐 "+pnum(c.max_deflection_mm)+" mm",1);a(" · 위치 "+pnum(c.max_at_x_mm)+" mm · 하중(N) "+pnum(c.inputs.P)+" · 탄성계수(MPa) "+pnum(c.inputs.E)+". ");if((c.assumptions||[]).length)a("탄성계수는 재질 기본 가정값이며 시험값이 아닙니다. ");a("그림의 변형은 보기 좋게 확대한 것입니다.");el.hidden=false}
 function tabs(it,supported,isScene){const a=$("vtb1"),g=$("vtb2"),d=$("vtb3");a.setAttribute("aria-selected",String(supported));d.setAttribute("aria-selected",String(isScene));g.setAttribute("aria-selected","false");
  a.disabled=!supported;d.disabled=!isScene;g.disabled=true;g.title="그래프 보기는 아직 연결되지 않았습니다";
  $("vtbr").textContent=isScene?"3D·4D 장면으로 열려 있습니다. 이미지·그래프 보기는 이 결과에 연결되어 있지 않습니다.":supported?"그래프는 아직 연결되지 않았고, 이 결과는 3D 장면이 아닙니다.":""}
 function show(){const it=items[idx];calcStrip(it);const st=stage();st.style.flexDirection="";st.classList.add("fit");sc=1;st.textContent="";
  $("vwt").textContent=it.title||"결과";$("vwb").innerHTML=it.badge||"";
  const supported=it.kind==="image"||it.kind==="structure",isScene=it.kind==="scene",isStruct=it.kind==="structure";
  for(const id of ["vwf","vwm","vwa","vwd"])$(id).hidden=!supported;
  $("vwo").hidden=!it.open;if(it.open)$("vwo").href=it.open;$("vwv").hidden=!isScene;$("vwc").hidden=!(isStruct&&it.parent);$("vwk").hidden=!it.rid;msg("");
  tabs(it,supported,isScene);
  $("vwp").hidden=$("vwn").hidden=items.length<2;$("vwp").disabled=idx===0;$("vwn").disabled=idx===items.length-1;
  if(supported){const im=new Image();im.alt=it.alt||it.title||"결과 이미지";im.src=it.src;im.onerror=()=>{st.innerHTML='<div class="vnone">이 결과를 불러오지 못했습니다. 파일이 없거나 기록된 해시와 달라 내주지 않았을 수 있습니다.</div>';$("vwd").hidden=true};st.appendChild(im);$("vwd").href=it.src;$("vwd").setAttribute("download",it.filename||"result.png")}
  else if(isScene){st.classList.remove("fit");const fr=document.createElement("iframe");fr.className="vframe";fr.title=it.alt||it.title||"3D·4D 장면";fr.src=it.src;
   fr.addEventListener("load",()=>{try{fr.contentWindow.focus()}catch(e){}});st.appendChild(fr)}
  else st.innerHTML='<div class="vnone">이 형식('+esc(it.kind)+')은 확대 보기에서 아직 지원하지 않습니다.</div>';
  $("vwdl").innerHTML=(it.info||[]).map(r=>"<dt>"+esc(r[0])+"</dt><dd>"+esc(r[1])+"</dd>").join("");$("vwi").hidden=!(it.info&&it.info.length)}
 async function compare(){const it=items[idx],st=stage();let j;try{const r=await fetch("/api/structure/"+it.rid+"/compare"+pj({project:it.project},"?"));j=await r.json();if(!r.ok){msg(j.error||"비교하지 못했습니다");return}}catch(e){msg("비교하지 못했습니다");return}
  st.classList.remove("fit");st.textContent="";st.style.flexDirection="column";const w=document.createElement("div");w.style.cssText="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px;width:100%;align-items:start";
  const col=(rec,t)=>{const d=document.createElement("figure");d.style.cssText="margin:0";const im=new Image();im.alt=t;im.src="/api/structure/"+rec.id+"/view.svg"+pj({project:it.project},"?");im.style.cssText="width:100%;max-width:100%;background:#fff";const c=document.createElement("figcaption");c.textContent=t;d.appendChild(im);d.appendChild(c);return d};
  w.appendChild(col(j.a,"이전 version "+j.a.version));w.appendChild(col(j.b,"이 version "+j.b.version));st.appendChild(w);
  const ch=document.createElement("div");ch.style.cssText="width:100%;margin-top:10px;font-size:14px";ch.textContent=j.changes.length?"바뀐 값: "+j.changes.map(c=>c.label+" "+pnum(c.before)+" → "+pnum(c.after)).join(" · "):"치수는 같고 계산 결과만 다릅니다";st.appendChild(ch);
  $("vwf").hidden=$("vwm").hidden=$("vwa").hidden=true;msg("두 version은 모두 보존되어 있습니다")}
 function notify(){if(C.viewer.onselect)C.viewer.onselect(items[idx]||null,idx)}   // 카드 클릭·이전/다음·모달·도킹 어디서 열든 같은 선택 처리
 function go(d){const n=idx+d;if(n<0||n>=items.length)return;idx=n;show();notify()}
 const msg=t=>{const m=$("vwmsg");m.textContent=t;m.hidden=!t};
 function askState(){return new Promise(res=>{const f=stage().querySelector("iframe");if(!f){res(null);return}const id=String(Math.random());
  const h=e=>{if(e.origin===location.origin&&e.data&&e.data.cont==="view-state"&&e.data.id===id){window.removeEventListener("message",h);res(e.data.state)}};
  window.addEventListener("message",h);f.contentWindow.postMessage({cont:"get-view",id},location.origin);setTimeout(()=>{window.removeEventListener("message",h);res(null)},2000)})}
 async function post(url,body){const r=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});let j={};try{j=await r.json()}catch(e){}return{ok:r.ok,j}}
 async function saveView(){const it=items[idx];if(it.kind!=="scene")return;const s=await askState();if(!s){msg("보기 상태를 읽지 못했습니다");return}
  const o=await post("/api/scene/"+it.rid+"/version",{project:it.project,label:"보기 저장",expect_latest:it.latest?it.rid:undefined,view:{azimuth:s.azimuth,elevation:s.elevation,distance:s.distance}});
  msg(o.ok?(o.j.created?"version "+o.j.result.version+"으로 저장했습니다(원본 유지)":"같은 보기가 이미 version "+o.j.result.version+"에 있습니다"):(o.j.error||"저장하지 못했습니다"));if(o.ok&&o.j.created)document.dispatchEvent(new CustomEvent("cont:results-changed"))}
 async function savePoint(){const it=items[idx];let s=null;if(it.kind==="scene")s=await askState();
  const body={project:it.project,label:"",selection:{result_id:it.rid,parts:s?s.parts:[]}};if(s){body.camera={azimuth:s.azimuth,elevation:s.elevation,distance:s.distance};body.playback_t=s.playback_t}
  const o=await post("/api/point",body);msg(o.ok?"검토 기록 "+o.j.point.id+"을 저장했습니다":(o.j.error||"저장하지 못했습니다"));if(o.ok)document.dispatchEvent(new CustomEvent("cont:results-changed"))}
 C.viewer={open(list,index,opener,restore){items=list;idx=Math.max(0,Math.min(index||0,list.length-1));show();
  if(restore){const f=stage().querySelector("iframe");if(f)f.addEventListener("load",()=>f.contentWindow.postMessage({cont:"set-view",state:restore},location.origin))}
  notify();
  if(C.viewer.docked){const v=$("vw");v.hidden=false;v.classList.remove("empty");return}
  C.modal.open($("vw"),opener||document.activeElement)},docked:false,onselect:null,onclear:null,current(){return items&&items[idx]||null},
  empty(msg){const v=$("vw");v.hidden=false;v.classList.add("empty");items=[];idx=0;const st=stage();st.textContent="";const d=document.createElement("div");d.className="vnone";d.textContent=msg||"결과를 고르면 여기에 크게 표시됩니다";st.appendChild(d);$("vwt").textContent="큰 미리보기"},
  close(){if(C.viewer.docked){C.viewer.empty();if(C.viewer.onclear)C.viewer.onclear();return}C.modal.close($("vw"))}};
 window.addEventListener("message",e=>{if(e.origin===location.origin&&e.data&&e.data.cont==="close-viewer"&&C.modal.top()===$("vw"))C.modal.close($("vw"))});
 document.addEventListener("DOMContentLoaded",()=>{$("vwx").onclick=()=>C.viewer.close();$("vwf").onclick=fit;$("vwm").onclick=()=>zoom(.8);$("vwa").onclick=()=>zoom(1.25);$("vwv").onclick=saveView;$("vwc").onclick=compare;$("vwk").onclick=savePoint;$("vwp").onclick=()=>go(-1);$("vwn").onclick=()=>go(1);
  $("vwmore").addEventListener("keydown",e=>{const m=e.currentTarget;if(e.key==="Escape"&&m.open){e.preventDefault();e.stopPropagation();m.open=false;m.querySelector("summary").focus()}});   // 도킹 모드(모달 아님)에서도 Esc로 메뉴만 닫고 초점을 돌려 준다
  $("vw").addEventListener("mousedown",e=>{if(e.target===$("vw")&&!C.viewer.docked)C.modal.close($("vw"))})});
})(window.ConT);
"""
