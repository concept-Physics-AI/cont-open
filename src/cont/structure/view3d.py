"""보 3D 보기 화면(한 파일 HTML): 같은 계산 결과를 3D(회전·선택)와 처짐 그래프로 함께 보여준다.

- 3D는 이 저장소의 자체 소프트웨어 투영(캔버스)이다. 외부 라이브러리·AI 모형을 쓰지 않으며 CAD 형상이 아니다.
- 화면에서 바꾸는 것(회전·확대·변형 배율·색 층·선택)은 표시 상태다. 구조 version과 계산 결과는 바뀌지 않는다.
- 변형 배율은 표시용이다. 실제 계산값(mm)은 따로 적는다. 물리량 색(처짐 크기)은 부품 색과 별도 층이며 선택 윤곽은 주황색 선이다.
- 이전 version을 함께 주면 같은 축 범위에서 겹쳐 그린다. 이것은 정적 조건 비교이며 시간에 따른 진동이 아니다.
"""
from __future__ import annotations

import json
from typing import Any

CSS = """*{box-sizing:border-box}body{margin:0;font:14px/1.5 system-ui,'Noto Sans KR',sans-serif;color:#1f2933;background:#fff}
header{padding:12px 18px;border-bottom:1px solid #dde2e7}h1{font-size:17px;margin:0}header p{margin:2px 0 0;color:#5b6773;font-size:13px}
.wrap{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(0,1fr);gap:16px;padding:16px 18px}.wrap>*{min-width:0}
@media(max-width:820px){.wrap{grid-template-columns:minmax(0,1fr)}}
#cv{width:100%;max-width:100%;aspect-ratio:3/2;border:1px solid #dde2e7;border-radius:12px;background:#f7f9fb;touch-action:none;cursor:grab;display:block}
#cv:focus-visible{outline:3px solid #2a6df4;outline-offset:2px}
.bar{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0;align-items:center}
button,label.t{font:inherit;border:1px solid #c5ccd3;background:#fff;border-radius:8px;padding:6px 10px;cursor:pointer;min-height:36px}
button:focus-visible{outline:3px solid #2a6df4}input[type=range]{vertical-align:middle}
.card{border:1px solid #dde2e7;border-radius:12px;padding:12px 14px;margin-bottom:12px}.card h2{font-size:14px;margin:0 0 6px}
table{border-collapse:collapse;width:100%;font-size:13px;table-layout:fixed}td,th{padding:3px 6px;border-bottom:1px solid #eef1f4;text-align:left;overflow-wrap:anywhere;vertical-align:top}td:first-child{width:42%;color:#5b6773}td.n{font-variant-numeric:tabular-nums}
.note{color:#5b6773;font-size:12.5px}.sel{color:#b45309;font-weight:600}.leg{height:10px;border-radius:5px;background:linear-gradient(90deg,#dbe7f5,#1f3a5f)}
svg text{font:11px system-ui,sans-serif;fill:#5b6773}"""

JS = r"""
const S=DATA.scene,B=DATA.before,$=id=>document.getElementById(id);
const cv=$('cv'),cx=cv.getContext('2d');
const P=S.mesh.positions,I=S.mesh.indices,FP=S.mesh.face_part,DY=S.mesh.dy_mm;
const L=S.size_mm.length,Wd=S.size_mm.width,Dp=S.size_mm.depth,NV=P.length/3,NF=I.length/3;
const COL={solid:[31,58,95],support:[120,128,138],load:[15,138,132]};
const kind=i=>S.parts[i].kind;
let yaw=-0.7,pitch=0.35,zoom=1,k=S.deformed?DATA.auto_k:1,selected=-1,colorLayer=false,showRest=true,polys=[];
const maxDy=Math.max(1e-12,...DY.map(Math.abs));
function fit(){zoom=1}
function rot(x,y,z){const cyw=Math.cos(yaw),syw=Math.sin(yaw),cp=Math.cos(pitch),sp=Math.sin(pitch);
 let X=cyw*x+syw*z,Z=-syw*x+cyw*z;let Y=cp*y-sp*Z;Z=sp*y+cp*Z;return [X,Y,Z]}
function draw(){
 const r=cv.getBoundingClientRect(),dpr=window.devicePixelRatio||1;cv.width=r.width*dpr;cv.height=r.height*dpr;cx.setTransform(dpr,0,0,dpr,0,0);
 const w=r.width,h=r.height,sc=zoom*Math.min(w/(L*1.25),h/(L*0.75)),ox=w/2,oy=h/2;
 cx.clearRect(0,0,w,h);
 const V=new Array(NV);for(let i=0;i<NV;i++){const x=P[3*i]-L/2,y=P[3*i+1]+(DY[i]*k),z=P[3*i+2];const q=rot(x,y,z);V[i]=[ox+q[0]*sc,oy-q[1]*sc,q[2]]}
 const faces=[];for(let f=0;f<NF;f++){const a=V[I[3*f]],b=V[I[3*f+1]],c=V[I[3*f+2]];faces.push({f,z:(a[2]+b[2]+c[2])/3,a,b,c})}
 faces.sort((p,q)=>q.z-p.z);polys=[];
 for(const F of faces){const {a,b,c,f}=F,p=FP[f];
  const ux=b[0]-a[0],uy=b[1]-a[1],uz=(b[2]-a[2])*sc,vx=c[0]-a[0],vy=c[1]-a[1],vz=(c[2]-a[2])*sc;
  let nx=uy*vz-uz*vy,ny=uz*vx-ux*vz,nz=ux*vy-uy*vx;const nl=Math.hypot(nx,ny,nz)||1;
  let sh=0.42+0.58*Math.abs((nx*-0.35+ny*-0.55+nz*0.75)/nl/0.98);
  let base=COL[kind(p)];
  if(colorLayer&&p===0){const m=Math.abs(DY[I[3*f]]+DY[I[3*f+1]]+DY[I[3*f+2]])/3/maxDy;base=[219-188*m,231-173*m,245-150*m]}
  cx.fillStyle=`rgb(${base.map(v=>Math.round(v*sh)).join(',')})`;
  cx.beginPath();cx.moveTo(a[0],a[1]);cx.lineTo(b[0],b[1]);cx.lineTo(c[0],c[1]);cx.closePath();cx.fill();
  if(p===selected){cx.strokeStyle='#f59e0b';cx.lineWidth=1.4;cx.stroke()}
  polys.push({a,b,c,p});}
 if(showRest){cx.save();cx.strokeStyle='rgba(31,41,51,.55)';cx.setLineDash([5,4]);cx.lineWidth=1;
  const e=[];for(const x of [0,L])for(const y of [-Dp/2,Dp/2])for(const z of [-Wd/2,Wd/2])e.push([x,y,z]);
  const pr=e.map(([x,y,z])=>{const q=rot(x-L/2,y,z);return [ox+q[0]*sc,oy-q[1]*sc]});
  for(const [i,j] of [[0,1],[2,3],[4,5],[6,7],[0,2],[1,3],[4,6],[5,7],[0,4],[1,5],[2,6],[3,7]]){cx.beginPath();cx.moveTo(pr[i][0],pr[i][1]);cx.lineTo(pr[j][0],pr[j][1]);cx.stroke()}cx.restore()}
 info()}
function info(){
 const sp=selected>=0?S.parts[selected]:null;
 $('sel').innerHTML=sp?`<span class="sel">선택: ${esc(sp.label)}</span> <span class="note">(${esc(sp.id)})</span>`:'<span class="note">부품을 클릭하면 선택됩니다. Esc로 해제.</span>';
 $('kv').textContent=S.deformed?`×${k.toFixed(0)} (표시용)`:'변형 없음';
}
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function inTri(px,py,t){const [a,b,c]=[t.a,t.b,t.c],d=(b[1]-c[1])*(a[0]-c[0])+(c[0]-b[0])*(a[1]-c[1]);
 const u=((b[1]-c[1])*(px-c[0])+(c[0]-b[0])*(py-c[1]))/d,v=((c[1]-a[1])*(px-c[0])+(a[0]-c[0])*(py-c[1]))/d;return u>=0&&v>=0&&u+v<=1}
let drag=null,moved=0;
cv.addEventListener('pointerdown',e=>{drag=[e.clientX,e.clientY];moved=0;cv.setPointerCapture(e.pointerId);cv.style.cursor='grabbing'});
cv.addEventListener('pointermove',e=>{if(!drag)return;const dx=e.clientX-drag[0],dy=e.clientY-drag[1];moved+=Math.abs(dx)+Math.abs(dy);drag=[e.clientX,e.clientY];yaw+=dx*0.008;pitch=Math.max(-1.5,Math.min(1.5,pitch+dy*0.008));draw()});
cv.addEventListener('pointerup',e=>{cv.style.cursor='grab';if(moved<4){const r=cv.getBoundingClientRect(),px=e.clientX-r.left,py=e.clientY-r.top;selected=-1;
 for(let i=polys.length-1;i>=0;i--){if(inTri(px,py,polys[i])){selected=polys[i].p;break}}draw()}drag=null});
cv.addEventListener('wheel',e=>{e.preventDefault();zoom=Math.max(.4,Math.min(6,zoom*(e.deltaY<0?1.1:.9)));draw()},{passive:false});
cv.addEventListener('keydown',e=>{const s=.1;
 if(e.key==='ArrowLeft')yaw-=s;else if(e.key==='ArrowRight')yaw+=s;else if(e.key==='ArrowUp')pitch=Math.min(1.5,pitch+s);else if(e.key==='ArrowDown')pitch=Math.max(-1.5,pitch-s);
 else if(e.key==='+'||e.key==='=')zoom=Math.min(6,zoom*1.1);else if(e.key==='-')zoom=Math.max(.4,zoom*.9);else if(e.key==='f'||e.key==='F')fit();else if(e.key==='Escape')selected=-1;else return;e.preventDefault();draw()});
const PRE={base:[-0.7,0.35],front:[0,0],top:[0,1.5],side:[-1.5708,0]};
document.querySelectorAll('[data-cam]').forEach(b=>b.onclick=()=>{[yaw,pitch]=PRE[b.dataset.cam];fit();draw();cv.focus()});
$('fit').onclick=()=>{fit();draw();cv.focus()};
$('kr').oninput=e=>{k=+e.target.value;draw()};$('cl').onchange=e=>{colorLayer=e.target.checked;$('leg').hidden=!colorLayer;draw()};$('rs').onchange=e=>{showRest=e.target.checked;draw()};
// 그래프: 같은 계산 곡선. 이전 version이 있으면 같은 축 범위로 겹쳐 그린다.
function graph(){const c=S.curve;if(!c){$('g').innerHTML='<p class="note">계산 결과가 없어 그래프를 그리지 않습니다: '+esc(S.reason||'')+'</p>';return}
 const w=360,h=190,m={l:44,r:10,t:10,b:30},curves=[{c,dash:'',col:'#1f3a5f',lab:'현재'}];if(B&&B.curve)curves.unshift({c:B.curve,dash:'5 4',col:'#8a94a0',lab:'이전'});
 const ymax=Math.max(...curves.flatMap(q=>q.c.y_mm.map(Math.abs)))||1e-9;
 const X=x=>m.l+(w-m.l-m.r)*x/L,Y=y=>m.t+(h-m.t-m.b)*(y/ymax);
 let s=`<svg viewBox="0 0 ${w} ${h}" width="100%" role="img" aria-label="처짐 곡선(아래로 처짐이 양수)"><rect x="${m.l}" y="${m.t}" width="${w-m.l-m.r}" height="${h-m.t-m.b}" fill="none" stroke="#dde2e7"/>`;
 for(const q of curves){s+=`<polyline fill="none" stroke="${q.col}" stroke-width="2" stroke-dasharray="${q.dash}" points="${q.c.x_mm.map((x,i)=>X(x).toFixed(1)+','+Y(q.c.y_mm[i]).toFixed(1)).join(' ')}"/>`}
 s+=`<text x="${m.l}" y="${h-8}">0</text><text x="${w-m.r}" y="${h-8}" text-anchor="end">${L} mm (보 길이)</text><text x="${m.l-4}" y="${m.t+9}" text-anchor="end">0</text><text x="${m.l-4}" y="${h-m.b}" text-anchor="end">${ymax.toPrecision(3)}</text>`;
 s+=`<text x="${m.l+4}" y="${h-m.b-4}">처짐(아래 +) mm, 두 곡선 같은 축</text></svg>`;
 $('g').innerHTML=s+'<div class="note">'+curves.map(q=>`<span style="color:${q.col}">${q.dash?'┄':'━'} ${q.lab}</span>`).join(' &nbsp; ')+'</div>'}
function facts(){const r=S.calc_ref;let t='';
 if(r){t+=`<tr><td>최대 처짐(계산값)</td><td class="n">${r.max_deflection_mm.toFixed(6)} mm</td></tr><tr><td>계산 방법</td><td>${esc(r.source)}</td></tr><tr><td>입력 지문</td><td>${esc(r.inputs_fingerprint)}</td></tr>`;
  t+=`<tr><td>하중 P / 탄성계수 E</td><td class="n">${r.inputs.P} N / ${r.inputs.E} MPa</td></tr>`}
 else t+=`<tr><td>계산</td><td>${esc(S.reason||'없음')}</td></tr>`;
 t+=`<tr><td>구조 version</td><td title="${esc(S.structure_version)}">${esc(S.structure_version.slice(0,12))}…</td></tr><tr><td>변형 표시</td><td id="kv"></td></tr>`;
 if(B&&B.calc_ref)t+=`<tr><td>이전 최대 처짐</td><td class="n">${B.calc_ref.max_deflection_mm.toFixed(6)} mm</td></tr>`;
 $('f').innerHTML=t;
 if(DATA.changes&&DATA.changes.length){$('ch').hidden=false;$('chl').innerHTML=DATA.changes.map(c=>`<tr><td>${esc(c.label||c.name||'')}</td><td>${esc(c.before)} → ${esc(c.after)}</td></tr>`).join('')}}
facts();graph();new ResizeObserver(draw).observe(cv);draw();
"""


def page(scene: dict[str, Any], before: dict[str, Any] | None = None, changes: list[dict[str, Any]] | None = None, title: str = "", fab: dict[str, Any] | None = None) -> str:
    """scene/before: beam_scene 결과. 이전 version의 장면이 있으면 같은 그래프 축에 겹친다."""
    peak = max((abs(v) for v in scene["mesh"]["dy_mm"]), default=0.0)
    auto_k = min(40.0 / peak, 200.0) if peak > 0 else 1.0       # 화면 배율(표시용). 기준 보에서 보기 좋은 정도로 자동 정하고 슬라이더로 바꾼다
    data = {"scene": scene, "before": ({"curve": before.get("curve"), "calc_ref": before.get("calc_ref")} if before else None), "changes": changes or [], "auto_k": round(auto_k, 1)}
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    kmax = max(200, int(auto_k * 2))
    fabbtn, fabjs = "", ""
    if fab:
        from cont.fab.board_view import add_script
        fabbtn = '<div class="bar"><button id="fabadd">FAB 내 작업에 추가(이 version 고정)</button><span id="fabmsg" class="note" role="status"></span></div>'
        fabjs = add_script(fab)
    expl = "정적 조건 비교입니다(시간에 따른 진동 해석이 아닙니다)." if before else "해석식(오일러-베르누이) 계산 결과를 같은 보에 표시합니다."
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title or "보 3D"}</title><style>{CSS}</style></head><body>
<header><h1>{title or "보 3D 보기"}</h1><p>{expl} 3D는 렌더링용 메시이며 CAD 형상이 아닙니다.</p></header>
<div class="wrap"><section><canvas id="cv" tabindex="0" aria-label="보 3D. 드래그로 회전, 휠로 확대, 화살표 키로 회전, 클릭으로 부품 선택"></canvas>
<div class="bar"><button data-cam="base">기본</button><button data-cam="front">정면</button><button data-cam="side">옆</button><button data-cam="top">위</button><button id="fit">맞춤</button>
<label class="t"><input type="checkbox" id="cl"> 처짐 크기 색</label><label class="t"><input type="checkbox" id="rs" checked> 변형 전 윤곽</label>
<label class="t">변형 배율(표시용) <input id="kr" type="range" min="1" max="{kmax}" step="1" value="{round(auto_k)}"></label></div>
{fabbtn}<div id="leg" hidden><div class="leg"></div><div class="note">연한 색 = 처짐 0 → 진한 색 = 최대 처짐(이 장면의 최대값 기준)</div></div><div id="sel" aria-live="polite"></div></section>
<aside><div class="card"><h2>계산 결과</h2><table id="f"></table></div><div class="card"><h2>처짐 곡선</h2><div id="g"></div></div>
<div class="card" id="ch" hidden><h2>바뀐 조건</h2><table id="chl"></table></div></aside></div>
<script>const DATA={blob};{JS}{fabjs}</script></body></html>"""
