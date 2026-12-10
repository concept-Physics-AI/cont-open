"""검토 창이 장면의 주요 부위(구멍·하중 면·고정 면)를 얼마나 가리는지 실제 브라우저에서 잰다.

가림 판정은 사각형 계산이 아니라 `document.elementFromPoint`로 한다. 즉 사용자가 그 지점을 눌렀을 때
장면 캔버스가 아닌 다른 요소(검토 창·경고·하단 메뉴)가 받으면 가려진 것이다.
부위의 화면 영역은 부위 메쉬의 삼각형을 현재 카메라로 투영해 마스크로 만든다(합집합 마스크 포함).
"""
from __future__ import annotations

PROBE_JS = """(names)=>{
const G=window.__gen,W=G.W,V=W.V,sc=document.getElementById('gscene');
const sr=sc.getBoundingClientRect(),cv=V.cv,cw=cv.clientWidth,ch=cv.clientHeight,m=V.vp();
const refs=W.T.solver.refs,idOf={};for(const k in refs)idOf[refs[k]]=k;
const mapP=p=>[p[0],p[2],-p[1]];
function px(a){const cx=m[0]*a[0]+m[4]*a[1]+m[8]*a[2]+m[12],cy=m[1]*a[0]+m[5]*a[1]+m[9]*a[2]+m[13],w=m[3]*a[0]+m[7]*a[1]+m[11]*a[2]+m[15];if(!(w>0))return null;return[(cx/w+1)/2*cw,(1-cy/w)/2*ch]}
function mask(ids){const c=document.createElement('canvas');c.width=Math.max(1,Math.round(cw));c.height=Math.max(1,Math.round(ch));const x=c.getContext('2d');x.fillStyle='#000';
 for(const id of ids){const a=W.T.mesh[String(id)]||[];for(let i=0;i+8<a.length;i+=9){const P=[0,3,6].map(o=>px(mapP([a[i+o],a[i+o+1],a[i+o+2]])));if(P.some(q=>!q))continue;x.beginPath();x.moveTo(P[0][0],P[0][1]);x.lineTo(P[1][0],P[1][1]);x.lineTo(P[2][0],P[2][1]);x.closePath();x.fill();x.lineWidth=1;x.stroke()}}
 return x.getImageData(0,0,c.width,c.height)}
const loadName=(W.T.conditions&&W.T.conditions.load_face)||(W.form&&W.form.face)||'edge.x1';
const fixName=loadName==='edge.x1'?'edge.x0':loadName==='edge.x0'?'edge.x1':loadName==='edge.y1'?'edge.y0':loadName==='edge.y0'?'edge.y1':'bottom';
const roles={hole:['hole.1'],load:[loadName],fixed:[fixName]};
const allIds=W.T.parts.map(p=>p.id);
const idsOf=ns=>ns.map(n=>idOf[n]).filter(v=>v!==undefined);
const M={hole:mask(idsOf(roles.hole)),load:mask(idsOf(roles.load)),fixed:mask(idsOf(roles.fixed)),model:mask(allIds)};
const step=4;
function sample(img,list){let n=0,occ=0,off=0;const by={};
 for(let y=0;y<img.height;y+=step)for(let x=0;x<img.width;x+=step){const hit=list.some(mm=>mm.data[(y*mm.width+x)*4+3]>0);if(!hit)continue;n++;
  const X=sr.left+x,Y=sr.top+y;if(X<0||Y<0||X>=innerWidth||Y>=innerHeight){off++;continue}
  const e=document.elementFromPoint(X,Y);if(!e||e===cv||e===sc||e.closest('#grevlines')||e.closest('#grevlayer')&&!e.closest('.grw'))continue;
  occ++;const k=(e.closest('.grw')?'검토 창':e.closest('#gseg')?'하단 메뉴':e.closest('#gstale')?'오래된 결과 안내':e.closest('[role=alert]')?'경고':e.id?('#'+e.id):e.tagName.toLowerCase());by[k]=(by[k]||0)+1}
 return{n,occluded:occ,offscreen:off,ratio:n?occ/n:0,visible_ratio:n?(n-occ-off)/n:0,by}}
const wins=[...document.querySelectorAll('.grw')].map(w=>{const b=w.getBoundingClientRect();return{id:w.dataset.review,active:w.dataset.active==='true',collapsed:w.dataset.collapsed==='true',x:Math.round(b.left-sr.left),y:Math.round(b.top-sr.top),w:Math.round(b.width),h:Math.round(b.height)}});
const un={width:M.hole.width,height:M.hole.height,data:new Uint8ClampedArray(M.hole.data.length)};
for(let i=3;i<un.data.length;i+=4)un.data[i]=Math.max(M.hole.data[i],M.load.data[i],M.fixed.data[i]);
const AR=(()=>{const SWc=Math.max(1,Math.round(sr.width)),SHc=Math.max(1,Math.round(sr.height)),c=document.createElement('canvas');c.width=SWc;c.height=SHc;const x=c.getContext('2d');x.fillStyle='#000';const per={};
 for(const [n,q] of [['검토 창','.grw'],['선택 부위 상자','#gbox'],['범례','#glegend'],['오래된 결과 안내','#gstale'],['하단 메뉴','#gseg'],['경고','#gsherr,#greverror,#gcondsaveerror']])for(const e of document.querySelectorAll(q)){if(e.hidden)continue;const cs=getComputedStyle(e);if(cs.display==='none'||cs.visibility==='hidden')continue;const b=e.getBoundingClientRect(),x0=Math.max(0,b.left-sr.left),y0=Math.max(0,b.top-sr.top),x1=Math.min(SWc,b.right-sr.left),y1=Math.min(SHc,b.bottom-sr.top);if(x1>x0&&y1>y0){x.fillRect(x0,y0,x1-x0,y1-y0);per[n]=(per[n]||0)+(x1-x0)*(y1-y0)}}
 const d=x.getImageData(0,0,SWc,SHc).data,vy0=Math.max(0,-sr.top),vy1=Math.min(SHc,innerHeight-sr.top);let u=0,uv=0;for(let yy=0;yy<SHc;yy++)for(let xx=0;xx<SWc;xx++)if(d[(yy*SWc+xx)*4+3]>0){u++;if(yy>=vy0&&yy<vy1)uv++}
 const vis=Math.max(1,(vy1-vy0)*SWc),by={};for(const k in per)by[k]=+(per[k]/(SWc*SHc)).toFixed(4);return{union_ratio:+(u/(SWc*SHc)).toFixed(4),visible_part_ratio:+(uv/vis).toFixed(4),scene_visible_in_viewport:+(vis/(SWc*SHc)).toFixed(3),by}})();
return{area:AR,viewport:[innerWidth,innerHeight],scene:[Math.round(sr.left),Math.round(sr.top),Math.round(sr.width),Math.round(sr.height)],
 roles:{load:loadName,fixed:fixName},
 hole:sample(M.hole,[M.hole]),load:sample(M.load,[M.load]),fixed:sample(M.fixed,[M.fixed]),
 union:sample(M.hole,[M.hole,M.load,M.fixed]),model:sample(M.model,[M.model]),windows:wins}}"""


def measure(pg):
    return pg.evaluate(PROBE_JS, None)
