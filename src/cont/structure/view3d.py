"""보 3D 보기 화면(한 파일 HTML): 같은 계산 결과를 3D(회전·선택)와 처짐 그래프로 함께 보여준다.

- 렌더러 사실: 이 화면의 3D는 3D 메시를 Canvas 2D로 투영해 그리는 자체 소프트웨어 렌더러다. WebGL이 아니고 CAD 형상도 아니다.
  외부 라이브러리·AI 모형을 쓰지 않는다. 전체 렌더러 교체는 이 화면의 선행 조건이 아니다.
- 표시 상태(회전·확대·맞춤·변형 배율·색 층·선택·비교 보기)를 바꿔도 구조 version과 계산 결과는 바뀌지 않는다.
- 계산 변위(`dy_mm`, 실제 mm)와 표시 배율은 분리한다. 배율은 표시 전용이며 화면에 숫자로 적는다.
- 색은 서로 독립인 층으로 합성한다: (1) 재질 층(부품 종류별 색) (2) 물리량 층(처짐 크기, 공통 색 범위) (3) 선택 층(주황 윤곽).
- 물리량 색 범위는 보여 주는 결과 전체의 공통 최솟값·최댓값이다(비교 화면에서 각자 최대로 정규화하지 않는다). 범례에 숫자와 단위를 적는다.
- 계산이 없는 상태는 0 처짐으로 칠하지 않고 '계산 없음'으로 표시한다.
- 이전 version을 함께 주면 정적 조건 비교(시간에 따른 진동이 아님)다. 그래프는 공통 물리 x 범위(mm)를 쓰고, 정규화 x/L는 별도 모드로만 제공한다.
"""
from __future__ import annotations

import json
from typing import Any

MAX_AUTO_K = 200.0
TARGET_PX_FRAC = 40.0      # 자동 표시 배율: 최대 처짐을 보 높이 대비 보기 좋은 정도(mm)로 키운다. 표시용


def scene_peak(scene: dict[str, Any] | None) -> float | None:
    """계산이 있는 장면의 실제 최대 변위 크기(mm). 계산이 없으면 None(0이 아니다)."""
    if not scene or not scene.get("deformed"):
        return None
    return max((abs(v) for v in scene["mesh"]["dy_mm"]), default=0.0)


def shared_range(*scenes: dict[str, Any] | None) -> dict[str, Any] | None:
    """보여 줄 결과들의 공통 처짐 크기 색 범위(mm). 계산이 있는 장면만 센다. 하나도 없으면 None."""
    vals: list[float] = []
    for sc in scenes:
        if sc and sc.get("deformed"):
            vals += [abs(v) for v in sc["mesh"]["dy_mm"]]
    if not vals:
        return None
    lo, hi = min(vals), max(vals)
    return {"min": lo, "max": hi, "unit": "mm", "quantity": "처짐 크기 |dy|"}


def norm_value(v: float, rng: dict[str, Any]) -> float:
    """공통 범위에서 0~1 위치. 범위 폭이 0이면 0.5(색으로 구분할 것이 없다)."""
    span = rng["max"] - rng["min"]
    return 0.5 if span <= 0 else max(0.0, min(1.0, (abs(v) - rng["min"]) / span))


CSS = """*{box-sizing:border-box}body{margin:0;font:14px/1.5 system-ui,'Noto Sans KR',sans-serif;color:#1f2933;background:#fff;overflow-x:hidden}
header{padding:12px 18px;border-bottom:1px solid #dde2e7}h1{font-size:17px;margin:0}header p{margin:2px 0 0;color:#5b6773;font-size:13px}
.wrap{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(0,1fr);gap:16px;padding:16px 18px}.wrap>*{min-width:0}
@media(max-width:820px){.wrap{grid-template-columns:minmax(0,1fr);padding:12px}}
.cvbox{position:relative;margin-bottom:8px}.cvbox h3{font-size:13px;margin:0 0 4px}
canvas.cv{width:100%;max-width:100%;aspect-ratio:3/2;border:1px solid #dde2e7;border-radius:12px;background:#f7f9fb;touch-action:none;cursor:grab;display:block}
canvas.cv:focus-visible{outline:3px solid #2a6df4;outline-offset:2px}
.nocalc{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);background:#fff;border:1px dashed #8a94a0;border-radius:8px;padding:4px 10px;font-size:13px;color:#5b6773}
.bar{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0;align-items:center}
button,label.t{font:inherit;border:1px solid #c5ccd3;background:#fff;border-radius:8px;padding:6px 10px;cursor:pointer;min-height:36px}
button[aria-pressed=true]{background:#e8f0fe;border-color:#2a6df4}
button:focus-visible{outline:3px solid #2a6df4}input[type=range]{vertical-align:middle;max-width:100%}
.card{border:1px solid #dde2e7;border-radius:12px;padding:12px 14px;margin-bottom:12px}.card h2{font-size:14px;margin:0 0 6px}
table{border-collapse:collapse;width:100%;font-size:13px;table-layout:fixed}td,th{padding:3px 6px;border-bottom:1px solid #eef1f4;text-align:left;overflow-wrap:anywhere;vertical-align:top}td:first-child{width:42%;color:#5b6773}td.n{font-variant-numeric:tabular-nums}
.note{color:#5b6773;font-size:12.5px;overflow-wrap:anywhere}.sel{color:#b45309;font-weight:600}
.leg{height:10px;border-radius:5px;background:linear-gradient(90deg,rgb(219,231,245),rgb(31,58,95))}.legn{display:flex;justify-content:space-between;font-size:12.5px;font-variant-numeric:tabular-nums}
.legbox{border:1px solid #eef1f4;border-radius:8px;padding:6px 10px;margin:6px 0}
.nocalc-leg{display:inline-block;width:14px;height:10px;background:repeating-linear-gradient(45deg,#c9ced4,#c9ced4 3px,#eef1f4 3px,#eef1f4 6px);border:1px solid #8a94a0;vertical-align:middle}
.symleg{display:flex;flex-wrap:wrap;gap:12px;font-size:12.5px;color:#5b6773;margin:4px 0}.symleg span{display:inline-flex;align-items:center;gap:4px}
details.run{margin-bottom:12px;border:1px solid #dde2e7;border-radius:12px;padding:8px 14px}details.run summary{cursor:pointer;font-weight:600;font-size:14px}
svg text{font:11px system-ui,sans-serif;fill:#5b6773}svg .ttl{fill:#1f2933;font-weight:600}svg{max-width:100%;height:auto;display:block}"""

JS = r"""
const S=DATA.scene,B=DATA.before,BS=DATA.before_scene,RNG=DATA.range,$=id=>document.getElementById(id);
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const fmt3=v=>String(Number(v.toPrecision(3)));const fmt=v=>{const a=Math.abs(v);return (a>=1e7||(a<1e-4&&v!==0))?v.toExponential(3):String(Number(v.toPrecision(6)))};
// ---- 색 층: 재질 / 물리량 / 선택은 서로 독립이다 ----
const LAYERS={
 material:{COL:{solid:[31,58,95],support:[120,128,138],load:[15,138,132]},color(kind){return this.COL[kind]}},
 quantity:{LO:[219,231,245],HI:[31,58,95],NONE:[201,206,212],
  color(t){return this.LO.map((a,i)=>a+(this.HI[i]-a)*t)},
  t(v){const sp=RNG?RNG.max-RNG.min:0;return sp<=0?0.5:Math.max(0,Math.min(1,(Math.abs(v)-RNG.min)/sp))}},
 selection:{stroke:'#f59e0b',width:1.6}};
const state={yaw:-0.7,pitch:0.35,zoom:1,k:DATA.auto_k,selected:-1,qty:false,rest:true,cmp:DATA.compare_open&&!!BS,xmode:'mm',base:1,fitW:0,fitH:0};
const PRE={base:[-0.7,0.35],front:[0,0],top:[0,1.5],side:[-1.5708,0],end:[-1.5708,0]};
function mk(sc){return {sc,P:sc.mesh.positions,I:sc.mesh.indices,FP:sc.mesh.face_part,DY:sc.mesh.dy_mm,NV:sc.mesh.positions.length/3,NF:sc.mesh.indices.length/3}}
const views=[{m:mk(S),cv:$('cv'),polys:[],name:'cur'}];if(BS)views.push({m:mk(BS),cv:$('cv0'),polys:[],name:'prev'});
const LMAX=Math.max(S.size_mm.length,BS?BS.size_mm.length:0),XC=LMAX/2;     // 공통 물리 x 범위: 비교하는 보들은 같은 mm 눈금에 놓인다
function rot(x,y,z){const cyw=Math.cos(state.yaw),syw=Math.sin(state.yaw),cp=Math.cos(state.pitch),sp=Math.sin(state.pitch);
 let X=cyw*x+syw*z,Z=-syw*x+cyw*z;let Y=cp*y-sp*Z;Z=sp*y+cp*Z;return [X,Y,Z]}
// 맞춤: 현재 카메라에서 보(변형 후)·지지·하중(·변형 전 윤곽)의 투영 경계 상자를 캔버스 안에 여백을 두고 넣는다. 유한한 최소 크기와 확대 상한이 있다.
const FIT={margin:0.08,minExtentFrac:0.06,maxMagnify:14};
function active(){return state.cmp?views:[views[0]]}
function fit(){const cv=views[0].cv,w=cv.clientWidth||600,h=cv.clientHeight||400;let x0=1e18,x1=-1e18,y0=1e18,y1=-1e18;
 for(const v of active()){const m=v.m,sc=m.sc,d=sc.size_mm;
  const add=(x,y,z)=>{const q=rot(x-XC,y,z);x0=Math.min(x0,q[0]);x1=Math.max(x1,q[0]);y0=Math.min(y0,q[1]);y1=Math.max(y1,q[1])};
  for(let i=0;i<m.NV;i++)add(m.P[3*i],m.P[3*i+1]+m.DY[i]*state.k,m.P[3*i+2]);
  if(state.rest)for(const x of [0,d.length])for(const y of [-d.depth/2,d.depth/2])for(const z of [-d.width/2,d.width/2])add(x,y,z)}
 const ext=Math.max(LMAX*FIT.minExtentFrac,1e-6),bw=Math.max(x1-x0,ext),bh=Math.max(y1-y0,ext);
 const base=Math.min(w/(LMAX*1.25),h/(LMAX*0.75));
 const s=Math.min(w*(1-2*FIT.margin)/bw,h*(1-2*FIT.margin)/bh,base*FIT.maxMagnify);
 state.base=s;state.zoom=1;state.cx=(x0+x1)/2;state.cy=(y0+y1)/2}
function drawView(v){
 const cv=v.cv,cx=cv.getContext('2d'),r=cv.getBoundingClientRect(),dpr=window.devicePixelRatio||1;cv.width=Math.max(1,r.width*dpr);cv.height=Math.max(1,r.height*dpr);cx.setTransform(dpr,0,0,dpr,0,0);
 const w=r.width,h=r.height,sc=state.base*state.zoom,m=v.m,S0=m.sc,L=S0.size_mm.length,Wd=S0.size_mm.width,Dp=S0.size_mm.depth;
 const ox=w/2-state.cx*sc,oy=h/2+state.cy*sc;cx.clearRect(0,0,w,h);
 const proj=(x,y,z)=>{const q=rot(x-XC,y,z);return [ox+q[0]*sc,oy-q[1]*sc,q[2]]};
 const V=new Array(m.NV);for(let i=0;i<m.NV;i++)V[i]=proj(m.P[3*i],m.P[3*i+1]+m.DY[i]*state.k,m.P[3*i+2]);
 const faces=[];for(let f=0;f<m.NF;f++){const a=V[m.I[3*f]],b=V[m.I[3*f+1]],c=V[m.I[3*f+2]];faces.push({f,z:(a[2]+b[2]+c[2])/3,a,b,c})}
 faces.sort((p,q)=>q.z-p.z);v.polys=[];
 for(const F of faces){const {a,b,c,f}=F,p=m.FP[f];
  const ux=b[0]-a[0],uy=b[1]-a[1],uz=(b[2]-a[2])*sc,vx=c[0]-a[0],vy=c[1]-a[1],vz=(c[2]-a[2])*sc;
  const nx=uy*vz-uz*vy,ny=uz*vx-ux*vz,nz=ux*vy-uy*vx,nl=Math.hypot(nx,ny,nz)||1;
  const sh=0.42+0.58*Math.abs((nx*-0.35+ny*-0.55+nz*0.75)/nl/0.98);
  let base=LAYERS.material.color(S0.parts[p].kind);                                    // 1) 재질 층
  if(state.qty&&p===0){                                                                  // 2) 물리량 층: 계산이 있을 때만 값으로 칠한다
   if(S0.deformed&&RNG){const mean=(m.DY[m.I[3*f]]+m.DY[m.I[3*f+1]]+m.DY[m.I[3*f+2]])/3;base=LAYERS.quantity.color(LAYERS.quantity.t(mean))}
   else base=LAYERS.quantity.NONE}
  cx.fillStyle='rgb('+base.map(q=>Math.round(q*sh)).join(',')+')';
  cx.beginPath();cx.moveTo(a[0],a[1]);cx.lineTo(b[0],b[1]);cx.lineTo(c[0],c[1]);cx.closePath();cx.fill();cx.strokeStyle=cx.fillStyle;cx.lineWidth=0.6;cx.stroke();
  v.polys.push({a,b,c,p})}
 if(state.selected>=0){cx.strokeStyle=LAYERS.selection.stroke;cx.lineWidth=LAYERS.selection.width;                     // 3) 선택 층
  for(const q of v.polys)if(q.p===state.selected){cx.beginPath();cx.moveTo(q.a[0],q.a[1]);cx.lineTo(q.b[0],q.b[1]);cx.lineTo(q.c[0],q.c[1]);cx.closePath();cx.stroke()}}
 if(state.rest){cx.save();cx.strokeStyle='rgba(31,41,51,.55)';cx.setLineDash([5,4]);cx.lineWidth=1;
  const e=[];for(const x of [0,L])for(const y of [-Dp/2,Dp/2])for(const z of [-Wd/2,Wd/2])e.push(proj(x,y,z));
  for(const [i,j] of [[0,1],[2,3],[4,5],[6,7],[0,2],[1,3],[4,6],[5,7],[0,4],[1,5],[2,6],[3,7]]){cx.beginPath();cx.moveTo(e[i][0],e[i][1]);cx.lineTo(e[j][0],e[j][1]);cx.stroke()}cx.restore()}
 cx.font='12px system-ui,sans-serif';cx.textAlign='center';cx.fillStyle='#1f2933';
 const sl=[];S0.parts.forEach((pt,pi)=>{if(pt.kind==='load'){let best=null;for(let f=0;f<m.NF;f++)if(m.FP[f]===pi){for(let j=0;j<3;j++){const q=V[m.I[3*f+j]];if(!best||q[1]<best[1])best=q}}
   if(best)cx.fillText(pt.magnitude_N!=null?fmt(pt.magnitude_N)+' N ↓':'하중(크기 없음)',Math.max(24,Math.min(w-24,best[0])),Math.max(12,best[1]-5))}
  else if(pt.kind==='support'){const q=proj(pt.at_mm,-Dp/2-30,0);sl.push({x:Math.max(18,Math.min(w-18,q[0])),y:Math.min(h-4,q[1]),t:pt.support_kind==='roller'?'롤러':pt.support_kind==='pin'?'핀':'고정'})}});
 for(let i=0;i<sl.length;i++){if(sl[i].skip)continue;let t=sl[i].t;for(let j=i+1;j<sl.length;j++)if(Math.abs(sl[j].x-sl[i].x)<30&&Math.abs(sl[j].y-sl[i].y)<14){t+='/'+sl[j].t;sl[j].skip=true}cx.fillText(t,sl[i].x,sl[i].y)}   // 끝면 시점에서 겹치는 지지 이름은 합친다
 v.cv.nextElementSibling&&v.cv.nextElementSibling.classList.contains('nocalc')&&(v.cv.nextElementSibling.hidden=!(state.qty&&!S0.deformed))}
function draw(){for(const v of views)if(v.cv.offsetParent!==null||v===views[0])drawView(v);info();legend()}
function info(){const sp=state.selected>=0?S.parts[state.selected]:null;
 $('sel').innerHTML=sp?'<span class="sel">선택: '+esc(sp.label)+'</span> <span class="note">('+esc(sp.id)+')</span>':'<span class="note">부품을 클릭하면 선택됩니다. Esc로 해제.</span>';
 $('kv').innerHTML=S.deformed?'×'+state.k.toFixed(0)+' <span class="note">(표시 전용 배율. 계산된 최대 처짐은 '+fmt(S.calc_ref.max_deflection_mm)+' mm 그대로)</span>':'변형 없음(계산 없음)'}
function legend(){const L=$('leg');L.hidden=!state.qty;if(!state.qty)return;
 const any=S.deformed||(BS&&BS.deformed);let h='';
 if(any&&RNG){h+='<div class="note">색 = '+esc(RNG.quantity)+' ('+RNG.unit+'), '+(state.cmp?'비교하는 두 결과의 공통 범위':'이 결과 기준 범위')+'</div><div class="leg"></div><div class="legn"><span>'+fmt(RNG.min)+' '+RNG.unit+'</span><span>'+fmt((RNG.min+RNG.max)/2)+' '+RNG.unit+'</span><span>'+fmt(RNG.max)+' '+RNG.unit+'</span></div>'}
 if(!S.deformed||(state.cmp&&BS&&!BS.deformed))h+='<div class="note"><span class="nocalc-leg"></span> 회색 사선 = 계산 없음(0 처짐이 아님)</div>';
 L.querySelector('div').innerHTML=h}
function inTri(px,py,t){const [a,b,c]=[t.a,t.b,t.c],d=(b[1]-c[1])*(a[0]-c[0])+(c[0]-b[0])*(a[1]-c[1]);if(!d)return false;
 const u=((b[1]-c[1])*(px-c[0])+(c[0]-b[0])*(py-c[1]))/d,vv=((c[1]-a[1])*(px-c[0])+(a[0]-c[0])*(py-c[1]))/d;return u>=0&&vv>=0&&u+vv<=1}
let drag=null,moved=0;
for(const v of views){const cv=v.cv;
 cv.addEventListener('pointerdown',e=>{drag=[e.clientX,e.clientY];moved=0;cv.setPointerCapture(e.pointerId);cv.style.cursor='grabbing'});
 cv.addEventListener('pointermove',e=>{if(!drag)return;const dx=e.clientX-drag[0],dy=e.clientY-drag[1];moved+=Math.abs(dx)+Math.abs(dy);drag=[e.clientX,e.clientY];state.yaw+=dx*0.008;state.pitch=Math.max(-1.5,Math.min(1.5,state.pitch+dy*0.008));draw()});
 cv.addEventListener('pointerup',e=>{cv.style.cursor='grab';if(moved<4){const r=cv.getBoundingClientRect(),px=e.clientX-r.left,py=e.clientY-r.top;state.selected=-1;
  for(let i=v.polys.length-1;i>=0;i--){if(inTri(px,py,v.polys[i])){state.selected=v.polys[i].p;break}}draw()}drag=null});
 cv.addEventListener('wheel',e=>{e.preventDefault();state.zoom=Math.max(.4,Math.min(6,state.zoom*(e.deltaY<0?1.1:.9)));draw()},{passive:false});
 cv.addEventListener('keydown',e=>{const s=.1,k=e.key;
  if(k==='ArrowLeft')state.yaw-=s;else if(k==='ArrowRight')state.yaw+=s;else if(k==='ArrowUp')state.pitch=Math.min(1.5,state.pitch+s);else if(k==='ArrowDown')state.pitch=Math.max(-1.5,state.pitch-s);
  else if(k==='+'||k==='=')state.zoom=Math.min(6,state.zoom*1.1);else if(k==='-')state.zoom=Math.max(.4,state.zoom*.9);else if(k==='f'||k==='F')fit();else if(k==='Escape')state.selected=-1;else return;e.preventDefault();draw()})}
document.querySelectorAll('[data-cam]').forEach(b=>b.onclick=()=>{[state.yaw,state.pitch]=PRE[b.dataset.cam];fit();draw();views[0].cv.focus()});
$('fit').onclick=()=>{fit();draw();views[0].cv.focus()};
$('kr').oninput=e=>{state.k=+e.target.value;draw()};$('cl').onchange=e=>{state.qty=e.target.checked;draw()};$('rs').onchange=e=>{state.rest=e.target.checked;fit();draw()};
function setCmp(on){state.cmp=on&&!!BS;if(BS){$('box0').hidden=!state.cmp;$('cmp').setAttribute('aria-pressed',state.cmp);$('cmpnote').hidden=!state.cmp;if(state.cmp&&$('cl'))$('cl').checked=state.qty=true}fit();draw();graph()}
if($('cmp'))$('cmp').onclick=()=>setCmp(!state.cmp);
document.querySelectorAll('[data-xm]').forEach(b=>b.onclick=()=>{state.xmode=b.dataset.xm;graph()});
// ---- 그래프: 제목·단위는 곡선 영역 밖(위·왼쪽·아래 여백), 범례는 SVG 아래 HTML ----
function graph(){const c=S.curve;if(!c){$('g').innerHTML='<p class="note">계산 결과가 없어 그래프를 그리지 않습니다(계산 없음): '+esc(S.reason||'')+'</p>';return}
 const w=360,h=240,m={l:58,r:12,t:30,b:46},pw=w-m.l-m.r,ph=h-m.t-m.b;
 const cur=[{c,L:S.size_mm.length,dash:'',col:'#1f3a5f',lab:'현재'+(S.calc_ref?' (P='+fmt(S.calc_ref.inputs.P)+' N)':'')}];
 if(B&&B.curve)cur.unshift({c:B.curve,L:BS.size_mm.length,dash:'5 4',col:'#8a94a0',lab:'이전'+(B.calc_ref?' (P='+fmt(B.calc_ref.inputs.P)+' N)':'')});
 const norm=state.xmode==='norm',xmax=norm?1:LMAX,xs=q=>norm?q.c.x_mm.map(x=>x/q.L):q.c.x_mm;
 const ymax=Math.max(...cur.flatMap(q=>q.c.y_mm.map(Math.abs)))||1e-9;
 const X=x=>m.l+pw*x/xmax,Y=y=>m.t+ph*(y/ymax);
 let s='<svg viewBox="0 0 '+w+' '+h+'" width="100%" role="img" aria-label="처짐 곡선(아래로 처짐이 양수, 단위 mm)"><text class="ttl" x="'+m.l+'" y="16">처짐 곡선 (아래로 처짐 +)</text><rect x="'+m.l+'" y="'+m.t+'" width="'+pw+'" height="'+ph+'" fill="none" stroke="#dde2e7"/>';
 for(const q of cur){const px=xs(q);s+='<polyline fill="none" stroke="'+q.col+'" stroke-width="2" stroke-dasharray="'+q.dash+'" points="'+px.map((x,i)=>X(x).toFixed(1)+','+Y(q.c.y_mm[i]).toFixed(1)).join(' ')+'"/>'}
 s+='<text x="'+m.l+'" y="'+(m.t+ph+14)+'">0</text><text x="'+(m.l+pw)+'" y="'+(m.t+ph+14)+'" text-anchor="end">'+(norm?'1':fmt(xmax))+'</text>';
 s+='<text x="'+(m.l+pw/2)+'" y="'+(h-8)+'" text-anchor="middle">'+(norm?'정규화 위치 x/L (무차원)':'물리 위치 x (mm), 공통 범위 0–'+fmt(LMAX))+'</text>';
 s+='<text x="'+(m.l-4)+'" y="'+(m.t+4)+'" text-anchor="end">0</text><text x="'+(m.l-4)+'" y="'+(m.t+ph+4)+'" text-anchor="end">'+fmt3(ymax)+'</text><text x="'+(m.l-4)+'" y="'+(m.t+ph/2+4)+'" text-anchor="end">'+fmt3(ymax/2)+'</text>';
 s+='<text x="'+(m.l-4)+'" y="'+(m.t-8)+'" text-anchor="end">mm</text></svg>';
 const lg='<div class="note">'+cur.map(q=>'<span style="color:'+q.col+'">'+(q.dash?'┄':'━')+' '+esc(q.lab)+'</span>').join(' &nbsp; ')+'</div>';
 const mode=BS?'<div class="note">'+(norm?'정규화 x/L 모드: 길이가 달라도 0–1로 맞춘 모양 비교이며 물리 길이 비교가 아닙니다.':'공통 물리 x 범위(mm) 모드: 길이가 다르면 그대로 다르게 보입니다.')+'</div>':'';
 $('g').innerHTML=s+lg+mode}
function facts(){const r=S.calc_ref,d=S.size_mm;
 const sup=S.parts.filter(p=>p.kind==='support').map(p=>(p.support_kind==='roller'?'롤러':p.support_kind==='pin'?'핀':'고정단')+' x='+fmt(p.at_mm)+' mm').join(', ');
 $('tgt').innerHTML='<tr><td>대상</td><td>'+esc(S.parts[0].label)+' (보)</td></tr><tr><td>크기</td><td class="n">길이 '+fmt(d.length)+' × 폭 '+fmt(d.width)+' × 깊이 '+fmt(d.depth)+' mm</td></tr><tr><td>지지</td><td>'+esc(sup)+'</td></tr>';
 if(DATA.changes&&DATA.changes.length){$('chl').innerHTML=DATA.changes.map(c=>'<tr><td>'+esc(c.label||c.name||'')+'</td><td>'+esc(c.before)+' → '+esc(c.after)+'</td></tr>').join('')}else $('ch').hidden=true;
 let t='';
 if(r){t+='<tr><td>최대 처짐(계산값)</td><td class="n">'+r.max_deflection_mm.toFixed(6)+' mm</td></tr><tr><td>최대 처짐 위치</td><td class="n">x = '+fmt(r.max_at_x_mm)+' mm</td></tr><tr><td>하중 P / 탄성계수 E</td><td class="n">'+fmt(r.inputs.P)+' N / '+fmt(r.inputs.E)+' MPa</td></tr>'}
 else t+='<tr><td>계산</td><td>계산 없음: '+esc(S.reason||'')+'</td></tr>';
 if(B&&B.calc_ref)t+='<tr><td>이전 최대 처짐</td><td class="n">'+B.calc_ref.max_deflection_mm.toFixed(6)+' mm</td></tr>';
 t+='<tr><td>변형 표시</td><td id="kv"></td></tr>';$('f').innerHTML=t;
 let run='<tr><td>구조 version</td><td>'+esc(S.structure_version)+'</td></tr>';
 if(r)run+='<tr><td>계산 방법</td><td>'+esc(r.source)+'</td></tr><tr><td>입력 지문</td><td>'+esc(r.inputs_fingerprint)+'</td></tr>';
 run+='<tr><td>부품 ID</td><td>'+S.parts.map(p=>esc(p.id)).join(', ')+'</td></tr><tr><td>렌더러</td><td>3D 메시를 Canvas 2D로 투영하는 소프트웨어 렌더러(WebGL 아님, CAD 아님)</td></tr>';
 $('runt').innerHTML=run}
facts();setCmp(state.cmp);new ResizeObserver(()=>{fit();draw()}).observe(views[0].cv);
"""


def page(scene: dict[str, Any], before: dict[str, Any] | None = None, changes: list[dict[str, Any]] | None = None, title: str = "", fab: dict[str, Any] | None = None, *, compare_open: bool = False) -> str:
    """scene/before: beam_scene 결과. 이전 version의 장면이 있으면 같은 그래프 축에 겹치고, '이전과 나란히 비교'로 공통 색 범위로 함께 칠한다.
    compare_open=True면 비교 보기로 시작한다(서버가 비교 화면 링크에서 쓸 수 있다)."""
    peaks = [p for p in (scene_peak(scene), scene_peak(before)) if p]
    peak = max(peaks, default=0.0)
    auto_k = min(TARGET_PX_FRAC / peak, MAX_AUTO_K) if peak > 0 else 1.0       # 표시용 배율(두 결과 공통). 계산값과 섞지 않는다
    rng = shared_range(scene, before)
    data = {"scene": scene, "before": ({"curve": before.get("curve"), "calc_ref": before.get("calc_ref")} if before else None), "before_scene": before,
            "changes": changes or [], "auto_k": round(auto_k, 1), "range": rng, "compare_open": bool(compare_open and before)}
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    kmax = max(200, int(auto_k * 2))
    fabbtn, fabjs = "", ""
    if fab:
        from cont.fab.board_view import add_script
        fabbtn = '<div class="bar"><button id="fabadd">FAB 내 작업에 추가(이 version 고정)</button><span id="fabmsg" class="note" role="status"></span></div>'
        fabjs = add_script(fab)
    expl = "정적 조건 비교입니다(시간에 따른 진동 해석이 아닙니다)." if before else "해석식(오일러-베르누이) 계산 결과를 같은 보에 표시합니다."
    cmpbtn = '<button id="cmp" aria-pressed="false">이전과 나란히 비교(공통 색 범위)</button>' if before else ""
    box0 = ('<div class="cvbox" id="box0" hidden><h3>이전 version</h3><canvas id="cv0" class="cv" tabindex="0" aria-label="이전 version 보 3D"></canvas><div class="nocalc" hidden>계산 없음</div></div>'
            if before else "")
    xm = ('<div class="bar" role="group" aria-label="그래프 가로축"><button data-xm="mm">물리 x (mm)</button><button data-xm="norm">정규화 x/L</button></div>' if before else "")
    pin = '<svg width="22" height="18" viewBox="0 0 22 18" aria-hidden="true"><path d="M11 2 L3 16 H19 Z" fill="none" stroke="#5b6773" stroke-width="2"/></svg>'
    roller = '<svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true"><path d="M11 1 L4 13 H18 Z" fill="none" stroke="#5b6773" stroke-width="2"/><circle cx="11" cy="17.5" r="3.5" fill="none" stroke="#5b6773" stroke-width="2"/></svg>'
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title or "보 3D"}</title><style>{CSS}</style></head><body>
<header><h1>{title or "보 3D 보기"}</h1><p>{expl} 3D는 렌더링용 메시를 Canvas 2D로 투영한 소프트웨어 렌더링이며 WebGL이 아니고 CAD 형상이 아닙니다.</p></header>
<div class="wrap"><section><div class="cvbox"><canvas id="cv" class="cv" tabindex="0" aria-label="보 3D. 드래그로 회전, 휠로 확대, 화살표 키로 회전, 클릭으로 부품 선택"></canvas><div class="nocalc" hidden>계산 없음</div></div>{box0}
<div id="cmpnote" class="note" hidden>두 결과는 같은 카메라·같은 확대·같은 표시 배율·같은 색 범위로 그려집니다.</div>
<div class="bar"><button data-cam="base">기본</button><button data-cam="front">정면</button><button data-cam="side">옆(끝면)</button><button data-cam="top">위</button><button id="fit">맞춤</button>{cmpbtn}
<label class="t"><input type="checkbox" id="cl"> 처짐 크기 색</label><label class="t"><input type="checkbox" id="rs" checked> 변형 전 윤곽</label>
<label class="t">표시 배율(표시용) <input id="kr" type="range" min="1" max="{kmax}" step="1" value="{round(auto_k)}"></label></div>
<div class="symleg" aria-label="지지·하중 표기"><span>{pin} 핀 지지(삼각형)</span><span>{roller} 롤러 지지(삼각형+원)</span><span>↓ 하중(화살표, 아래 방향)</span></div>
{fabbtn}<div id="leg" class="legbox" hidden><div></div></div><div id="sel" aria-live="polite"></div></section>
<aside><div class="card"><h2>대상</h2><table id="tgt"></table></div><div class="card" id="ch"><h2>바뀐 조건</h2><table id="chl"></table></div>
<div class="card"><h2>핵심 계산값</h2><table id="f"></table></div><div class="card"><h2>처짐 그래프</h2>{xm}<div id="g"></div></div>
<details class="run" id="run"><summary>실행 정보(solver·해시·내부 ID)</summary><table id="runt"></table></details></aside></div>
<script>const DATA={blob};{JS}{fabjs}</script></body></html>"""
