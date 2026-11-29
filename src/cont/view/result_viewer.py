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
.vstage{flex:1;min-height:240px;overflow:auto;background:#EFF1EE;display:flex;padding:12px}
.vstage img{margin:auto;display:block;max-width:none;background:#fff}
.vstage.fit img{max-width:100%;max-height:calc(100dvh - 260px);object-fit:contain}
.vtools{display:flex;flex-wrap:wrap;gap:8px;padding:10px 14px;border-top:1px solid var(--line);align-items:center}
.vtools .sp{flex:1}
.vinfo{padding:0 14px 12px;font-size:13.5px;color:var(--sub);overflow:auto;max-height:30dvh}
.vinfo summary{cursor:pointer;min-height:32px;line-height:32px;color:var(--ink)}.vinfo dl{margin:4px 0;display:grid;grid-template-columns:max-content 1fr;gap:2px 12px}.vinfo dd{margin:0;overflow-wrap:anywhere}
.vframe{width:100%;height:min(70dvh,640px);border:0;background:#fff;border-radius:8px}
.vnone{margin:auto;color:var(--sub);text-align:center;padding:30px}
@media(max-width:600px){.ov{padding:0}.box{width:100%;height:100%;border-radius:0;border:0;max-height:none}.vstage.fit img{max-height:calc(100dvh - 300px)}}
"""

HTML = """
<div class="ov" id="vw" role="dialog" aria-modal="true" aria-labelledby="vwt" hidden>
 <div class="box"><header><h2 id="vwt">결과 보기</h2><span id="vwb"></span><button id="vwx" type="button" aria-label="닫기">닫기</button></header>
  <div class="vstage fit" id="vws" tabindex="0" aria-label="결과 확대 영역"></div>
  <div class="vtools" id="vwtl">
   <button type="button" id="vwp" aria-label="이전 결과">이전</button><button type="button" id="vwn" aria-label="다음 결과">다음</button>
   <button type="button" id="vwf">맞춤</button><button type="button" id="vwm" aria-label="축소">−</button><button type="button" id="vwa" aria-label="확대">+</button>
   <span class="sp"></span><a class="btn" id="vwo" hidden>Physics에서 열기</a><a class="btn" id="vwd" download>원본 받기</a>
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
 const num=id=>String(parseInt((String(id).match(/^(?:img|scn)-([0-9]+)-/)||[0,0])[1],10));
 const badge=r=>r.real?'<span class="badge real">실제 생성</span>':'<span class="badge fake">가짜 자리표시 그림(실제 이미지 아님)</span>';
 const sbadge=()=>'<span class="badge fake">설명용 장면(계산·측정 결과 아님)</span>';
 function item(r){if(r.kind==="scene")return{kind:"scene",src:"/api/scene/"+r.id+"/view?embed=1",title:"장면 "+num(r.id),badge:sbadge(r),alt:r.name+" 3D·4D 장면",
  info:[["결과 ID",r.id],["구분","설명용 3D·4D 장면 (CAD 편집 아님)"],["이름",r.name],["명세 version",r.spec_version],["치수",r.dimension_status==="illustrative"?"설명용 값":r.dimension_status],["할 수 있는 조작",(r.capabilities||[]).join(", ")],["파일 해시(sha256)",r.sha256]]};
  return{kind:"image",src:"/api/image/"+r.id,title:"이미지 "+num(r.id),badge:badge(r),alt:r.prompt,filename:r.id+".png",
  info:[["결과 ID",r.id],["구분",r.real?"실제 생성":"가짜 자리표시 그림(실제 이미지 아님)"],["모델",r.model],["seed",r.seed],["크기",r.width+"×"+r.height],["해시(sha256)",r.sha256],["요청 묘사",r.prompt]]}}
 const thumb=r=>r.kind==="scene"?"/api/scene/"+r.id+"/thumb.svg":"/api/image/"+r.id;
 C.result={num,badge,sbadge,item,thumb};
 const stack=[];                                   // 열린 창 순서. Esc는 맨 위 창만 닫고, 닫으면 연 단추로 포커스를 돌려준다
 function focusables(el){return [...el.querySelectorAll('button:not([disabled]),a[href],summary,[tabindex="0"],input,textarea')].filter(e=>!e.closest("[hidden]")&&e.offsetParent!==null)}
 C.modal={
  open(el,opener){el.hidden=false;stack.push({el,opener});document.body.style.overflow="hidden";const f=focusables(el);(f.find(e=>e.dataset.first!==undefined)||f[0]||el).focus()},
  close(el){const i=stack.findIndex(s=>s.el===el);if(i<0)return;const [s]=stack.splice(i,1);el.hidden=true;if(!stack.length)document.body.style.overflow="";if(s.opener&&document.contains(s.opener))s.opener.focus()},
  top(){return stack.length?stack[stack.length-1].el:null}};
 document.addEventListener("keydown",e=>{const el=C.modal.top();if(!el)return;
  if(e.key==="Escape"){e.preventDefault();C.modal.close(el);return}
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
 function show(){const it=items[idx];const st=stage();st.classList.add("fit");sc=1;st.textContent="";
  $("vwt").textContent=it.title||"결과";$("vwb").innerHTML=it.badge||"";
  const supported=it.kind==="image",isScene=it.kind==="scene";
  for(const id of ["vwf","vwm","vwa","vwd"])$(id).hidden=!supported;
  $("vwo").hidden=!it.open;if(it.open)$("vwo").href=it.open;
  $("vwp").hidden=$("vwn").hidden=items.length<2;$("vwp").disabled=idx===0;$("vwn").disabled=idx===items.length-1;
  if(supported){const im=new Image();im.alt=it.alt||it.title||"결과 이미지";im.src=it.src;im.onerror=()=>{st.innerHTML='<div class="vnone">이 결과를 불러오지 못했습니다. 파일이 없거나 기록된 해시와 달라 내주지 않았을 수 있습니다.</div>';$("vwd").hidden=true};st.appendChild(im);$("vwd").href=it.src;$("vwd").setAttribute("download",it.filename||"result.png")}
  else if(isScene){st.classList.remove("fit");const fr=document.createElement("iframe");fr.className="vframe";fr.title=it.alt||it.title||"3D·4D 장면";fr.src=it.src;
   fr.addEventListener("load",()=>{try{fr.contentWindow.focus()}catch(e){}});st.appendChild(fr)}
  else st.innerHTML='<div class="vnone">이 형식('+esc(it.kind)+')은 확대 보기에서 아직 지원하지 않습니다.</div>';
  $("vwdl").innerHTML=(it.info||[]).map(r=>"<dt>"+esc(r[0])+"</dt><dd>"+esc(r[1])+"</dd>").join("");$("vwi").hidden=!(it.info&&it.info.length)}
 function go(d){const n=idx+d;if(n<0||n>=items.length)return;idx=n;show()}
 C.viewer={open(list,index,opener){items=list;idx=Math.max(0,Math.min(index||0,list.length-1));show();C.modal.open($("vw"),opener||document.activeElement)},close(){C.modal.close($("vw"))}};
 window.addEventListener("message",e=>{if(e.origin===location.origin&&e.data&&e.data.cont==="close-viewer"&&C.modal.top()===$("vw"))C.modal.close($("vw"))});
 document.addEventListener("DOMContentLoaded",()=>{$("vwx").onclick=()=>C.modal.close($("vw"));$("vwf").onclick=fit;$("vwm").onclick=()=>zoom(.8);$("vwa").onclick=()=>zoom(1.25);$("vwp").onclick=()=>go(-1);$("vwn").onclick=()=>go(1);
  $("vw").addEventListener("mousedown",e=>{if(e.target===$("vw"))C.modal.close($("vw"))})});
})(window.ConT);
"""
