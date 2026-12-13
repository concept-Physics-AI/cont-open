"""검토 화면 앱 로직: 계약 데이터 → 메시·필드 텍스처·범례·그래프·시간 조작. 렌더러는 PhysViewer."""

APP_JS = r"""
(function(){
window.__reqlog=[];window.__execId=null;{const f0=window.fetch.bind(window);window.fetch=function(u,o){o=Object.assign({},o||{});const h=Object.assign({},o.headers||{});if(window.__execId)h['X-Exec-Id']=window.__execId;o.headers=h;window.__reqlog.push({n:window.__reqlog.length+1,at:new Date().toISOString(),method:o.method||'GET',url:String(u).slice(0,160),exec:window.__execId||null});return f0(u,o)}}
const CFG=(()=>{try{return JSON.parse(document.getElementById('cfg').textContent)||{}}catch(e){return{}}})();
const API_BASE=String(CFG.api_base||'').replace(/\/+$/,'');
const apiUrl=p=>API_BASE+p;{const e=document.getElementById('ri_base');if(e)e.textContent=API_BASE||'같은 출처(기본)'}   // API 기준 주소는 서버가 페이지 생성 때 주입한다(비어 있으면 같은 출처, 요청 문자열이 이전과 같다)
function connLost(){if(!API_BASE)return;document.body.classList.add('noconn');window.__conn='lost';const b=document.getElementById('connreq');if(b){b.hidden=false}
 document.querySelectorAll('#chatsend,#chatin,#cases button,#condBox input,#condBox select,#condBox button').forEach(e=>{e.disabled=true});
 const r=document.getElementById('ready');if(r){r.hidden=false;r.textContent='서버에 연결할 수 없습니다(연결 필요)'}}
const $=id=>document.getElementById(id),V=window.PhysVec,esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const S={kind:'beam',tab:'struct',data:null,prev:null,dataB:null,sel:-1,probe:null,frame:0,playing:false,speed:'fit',auto:true,scale:1,explode:0,clip:{on:false,axis:2,pos:0,flip:false},shadow:true,edges:true,t01:1,busy:0,B:{material:'aluminum'}};
const P={beam:{load_n:1000,length:400,width:20,depth:30,load_at:200,e_mpa:200000},heat:{material:'steel',t_init:200,t_edge:20,duration:60,lx:100,ly:60,thickness:10,nx:31,steps:60}};
let V1=null,V2=null,lastSolveMs=0,timer=null;
const RUN={state:'idle',err:null};   // 계산 상태(대기·실행·완료·실패·취소) — 저장 상태(SV.state)와 분리
const fmt=(v,n)=>{let t=Number(v).toPrecision(n||4);if(/e/.test(t))return t.replace(/e\+?(-?)0*(\d+)/,'e$1$2');return t.indexOf('.')>=0?t.replace(/0+$/,'').replace(/\.$/,''):t};
function setStatus(t,kind){const e=$('status');e.textContent=t;e.className='status '+(kind||'')}
const SEQ={},ABT={};
async function solve(kind,params,chan){chan=chan||'main';const my=(SEQ[chan]||0)+1;SEQ[chan]=my;if(ABT[chan])ABT[chan].abort();const ac=new AbortController();ABT[chan]=ac;
 const q=new URLSearchParams();for(const k in params)q.set(k,params[k]);const t0=performance.now();
 S.busy++;RUN.state='running';RUN.err=null;setStatus('계산 중… 이전 결과는 그대로 보입니다(화면은 계속 조작할 수 있습니다)','busy');if(chan==='main'&&S.data)$('evidfor').textContent='· 재계산 중 — 아래는 이전 조건의 결과';
 try{const r=await fetch(apiUrl('/api/'+kind+'?'+q.toString()),{signal:ac.signal});const j=await r.json();lastSolveMs=performance.now()-t0;
  if(my!==SEQ[chan]){const e=new Error('오래된 응답');e.stale=true;throw e}   // 늦게 온 응답은 현재 대상을 덮지 않는다
  if(!r.ok)throw new Error(j.error||'계산하지 못했습니다');if(j.kind!==kind){const e=new Error('다른 대상의 응답');e.stale=true;throw e}RUN.state='done';return j}
 catch(e){if(e.name==='AbortError'){e.stale=true;RUN.state='canceled'}else if(!e.stale){RUN.state='failed';RUN.err=e.message}throw e}
 finally{S.busy--;if(!S.busy)setStatus('')}}
// ---------- 메시 ----------
function interp(xs,ys,x){if(x<=xs[0])return ys[0];if(x>=xs[xs.length-1])return ys[ys.length-1];let lo=0,hi=xs.length-1;while(hi-lo>1){const m=(lo+hi)>>1;if(xs[m]<=x)lo=m;else hi=m}
 const i0=Math.max(0,lo-1),i3=Math.min(xs.length-1,hi+1),h=xs[hi]-xs[lo],t=(x-xs[lo])/h,m1=(ys[hi]-ys[i0])/(xs[hi]-xs[i0]),m2=(ys[i3]-ys[lo])/(xs[i3]-xs[lo]);
 const t2=t*t,t3=t2*t;return(2*t3-3*t2+1)*ys[lo]+(t3-2*t2+t)*h*m1+(-2*t3+3*t2)*ys[hi]+(t3-t2)*h*m2}
function curveOf(){const d=S.data.results.deflection;let ys=d.y_mm;if(S.prev&&S.t01<1&&S.prev.kind==='beam'){const p=S.prev.results.deflection;const px=p.x_mm,py=p.y_mm;ys=d.x_mm.map((x,i)=>{const L0=S.prev.geometry.size_mm.length,L1=S.data.geometry.size_mm.length;const a=interp(px,py,x*L0/L1);return a+(d.y_mm[i]-a)*S.t01})}return{xs:d.x_mm,ys}}
function sharedMax(){let m=S.data.results.deflection.max_mm;if(S.prev&&S.prev.kind==='beam')m=Math.max(m,S.prev.results.deflection.max_mm);return m}
function autoScale(){const g=S.data.geometry.size_mm,mx=sharedMax();if(S.prev&&S.prev.kind==='beam'){const pm=S.prev.results.deflection.max_mm,cm=S.data.results.deflection.max_mm;return Math.max(1,Math.min(400,Math.min(Math.round(0.06*g.length/Math.max(pm,1e-9)),Math.round(0.2*g.length/Math.max(cm,pm,1e-9)))))}return Math.max(1,Math.min(400,Math.round(0.06*g.length/Math.max(mx,1e-9))))}
function buildBeam(scale,undeformed){const g=S.data.geometry,L=g.size_mm.length,w=g.size_mm.width,d=g.size_mm.depth,cv=curveOf(),N=160,xs=[],ys=[],sl=[];
 for(let i=0;i<=N;i++){const x=L*i/N;xs.push(x);ys.push(undeformed?0:-interp(cv.xs,cv.ys,x)*scale)}
 for(let i=0;i<=N;i++){const a=ys[Math.max(0,i-1)],b=ys[Math.min(N,i+1)];sl.push((b-a)/(xs[Math.min(N,i+1)]-xs[Math.max(0,i-1)]))}
 const m=new window.PhysMesh(),T=(p0,p1,p2,n0,n1,n2,part,mat)=>{const ps=[p0,p1,p2],ns=[n0,n1,n2];for(let k=0;k<3;k++){m.pos.push(...ps[k]);m.nrm.push(...ns[k]);m.snrm.push(...ns[k]);m.misc.push(part,mat,0,0)}};
 const nT=i=>{const l=Math.hypot(sl[i],1);return[-sl[i]/l,1/l,0]},nB=i=>{const l=Math.hypot(sl[i],1);return[sl[i]/l,-1/l,0]};
 for(let i=0;i<N;i++){const x0=xs[i],x1=xs[i+1],y0=ys[i],y1=ys[i+1],t0=d/2+y0,t1=d/2+y1,b0=-d/2+y0,b1=-d/2+y1;
  T([x0,t0,-w/2],[x0,t0,w/2],[x1,t1,w/2],nT(i),nT(i),nT(i+1),0,0);T([x0,t0,-w/2],[x1,t1,w/2],[x1,t1,-w/2],nT(i),nT(i+1),nT(i+1),0,0);
  T([x0,b0,w/2],[x0,b0,-w/2],[x1,b1,-w/2],nB(i),nB(i),nB(i+1),0,0);T([x0,b0,w/2],[x1,b1,-w/2],[x1,b1,w/2],nB(i),nB(i+1),nB(i+1),0,0);
  const f=[0,0,1];T([x0,b0,w/2],[x1,b1,w/2],[x1,t1,w/2],f,f,f,0,0);T([x0,b0,w/2],[x1,t1,w/2],[x0,t0,w/2],f,f,f,0,0);
  const k=[0,0,-1];T([x1,b1,-w/2],[x0,b0,-w/2],[x0,t0,-w/2],k,k,k,0,0);T([x1,b1,-w/2],[x0,t0,-w/2],[x1,t1,-w/2],k,k,k,0,0)}
 {const e0=ys[0],e1=ys[N];const a=[-1,0,0],b=[1,0,0];T([0,-d/2+e0,w/2],[0,d/2+e0,w/2],[0,d/2+e0,-w/2],a,a,a,0,0);T([0,-d/2+e0,w/2],[0,d/2+e0,-w/2],[0,-d/2+e0,-w/2],a,a,a,0,0);
  T([L,-d/2+e1,-w/2],[L,d/2+e1,-w/2],[L,d/2+e1,w/2],b,b,b,0,0);T([L,-d/2+e1,-w/2],[L,d/2+e1,w/2],[L,-d/2+e1,w/2],b,b,b,0,0)}
 // 지지·하중: 기존 장면 메시(부품 ID 1..)를 그대로 쓰고, 하중 표시는 하중점 변위만큼 내려간다(강체 이동). 분해는 표시용 이동이다.
 const gm=g.mesh,parts=g.parts;
 for(let t=0;t<gm.face_part.length;t++){const pid=gm.face_part[t];if(pid===0)continue;const pk=parts[pid].kind,off=undeformed?0:1;
  const ps=[0,1,2].map(k=>{const v=gm.indices[3*t+k];const yy=gm.positions[3*v+1]+(pk==='load'?gm.dy_mm[v]*scale*off:0)+(pk==='support'?-S.explode*d*0.9:pk==='load'?S.explode*d*0.9:0);return[gm.positions[3*v],yy,gm.positions[3*v+2]]});
  const n=V.norm(V.cross(V.sub(ps[1],ps[0]),V.sub(ps[2],ps[0])));T(ps[0],ps[1],ps[2],n,n,n,pid,pk==='support'?1:2)}
 {const lp=parts.findIndex(q=>q&&q.kind==='load');S.loadDy=0;if(lp>0){let dyL=0;for(let t=0;t<gm.face_part.length;t++)if(gm.face_part[t]===lp){dyL=gm.dy_mm[gm.indices[3*t]]*scale*(undeformed?0:1);break}S.loadDy=dyL;
  const xc=parts[lp].at_mm,tipY=d/2+dyL,h=d*0.55,r=d*0.42,K=16,tp=[xc,tipY,0];for(let i=0;i<K;i++){const a0=2*Math.PI*i/K,a1=2*Math.PI*(i+1)/K,p0=[xc+r*Math.cos(a0),tipY+h,r*Math.sin(a0)],p1=[xc+r*Math.cos(a1),tipY+h,r*Math.sin(a1)],n=V.norm(V.cross(V.sub(p1,tp),V.sub(p0,tp))),up=[0,1,0];T(tp,p1,p0,n,n,n,lp,2);T([xc,tipY+h,0],p0,p1,up,up,up,lp,2)}}}
 if(S.marker){const x=S.data.results.deflection.max_at_x_mm,yy=undeformed?0:-interp(cv.xs,cv.ys,x)*scale;m.box(x-1.2,x+1.2,yy-d/2-2.5,yy+d/2+2.5,-w/2-2.5,w/2+2.5,90,2)}
 m.finish();return m}
function partName(p){if(!p)return'';if(p.kind==='load'){const L=S.data.geometry.size_mm.length;return Math.abs((p.at_mm||0)-L/2)<L*0.02?'중앙 하중':'하중'}if(p.kind==='support')return p.id==='support.left'?'왼쪽 지지(핀)':'오른쪽 지지(롤러)';return'보 1'}
function partDetail(p){const n=partName(p);return p.kind==='load'?n+' ↓ '+fmt(p.magnitude_N,6)+' N · 위치 x='+fmt(p.at_mm,4)+' mm':n}
const EDGE={1:'긴 변 A (z=0)',2:'짧은 변 B (x=길이)',3:'긴 변 C (z=폭)',4:'짧은 변 D (x=0)'};
function cadParts(mesh,m){/* CAD 솔리드에서 만든 표시 메시를 그대로 올린다. 부품 번호: 위 10 · 아래 11 · 옆면 12 · 구멍 벽 20+N · 필렛/모따기/포켓/단차 100~(면 이름은 S.partRef) */
 const ids={};S.partRef={};let nx=100;
 for(const f of mesh.faces){const r=f.ref;let part;if(r==='top')part=10;else if(r==='bottom')part=11;else if(/^hole\.(\d+)\.wall$/.test(r))part=20+(+/^hole\.(\d+)/.exec(r)[1]);else if(/^edge\./.test(r)||r==='face'||r==='cylinder')part=12;else{if(!(r in ids)){ids[r]=nx++;S.partRef[ids[r]]=r}part=ids[r]}
  for(let i=0;i<f.idx.length;i+=3){const a=f.idx[i],b=f.idx[i+1],c=f.idx[i+2],P=f.pos,N=f.nrm,pt=k=>[P[3*k],P[3*k+1],P[3*k+2]],nn=k=>[N[3*k],N[3*k+1],N[3*k+2]];
   m.tri(pt(a),pt(b),pt(c),nn(a),part,3,nn(a))}}}
function buildPlate(dat){const g=(dat||S.data).geometry.size_mm,m=new window.PhysMesh(),w=Math.max(3,Math.min(g.lx,g.ly)*0.045),th=g.thickness;
 if(S.cadMesh&&!dat)cadParts(S.cadMesh,m);else m.box(0,g.lx,0,th,0,g.ly,0,0);
 // 고정 온도 경계: 네 변에 붙은 청록 띠(표시용 막대, 계산 영역이 아님). 선택하면 경계 조건 근거와 연결된다
 m.box(-w,g.lx+w,0,th,-w,0,1,2);m.box(g.lx,g.lx+w,0,th,0,g.ly,2,2);m.box(-w,g.lx+w,0,th,g.ly,g.ly+w,3,2);m.box(-w,0,0,th,0,g.ly,4,2);
 if(S.marker)m.box(g.lx/2-1.2,g.lx/2+1.2,th,th+14,g.ly/2-1.2,g.ly/2+1.2,90,2);
 return m.finish()}
function bboxOf(m){const b=[1e9,1e9,1e9,-1e9,-1e9,-1e9];for(let i=0;i<m.pos.length;i+=3)for(let k=0;k<3;k++){b[k]=Math.min(b[k],m.pos[i+k]);b[3+k]=Math.max(b[3+k],m.pos[i+k])}return b}
// ---------- 필드 텍스처·범례 ----------
function u8(vals,lo,hi){const o=new Uint8Array(vals.length),r=(hi-lo)||1;for(let i=0;i<vals.length;i++)o[i]=Math.max(0,Math.min(255,Math.round((vals[i]-lo)/r*255)));return o}
function loadN(d){const p=d&&d.geometry&&d.geometry.parts?d.geometry.parts.find(q=>q&&q.kind==='load'):null;return p?p.magnitude_N:null}
function legendRange(){if(S.kind==='beam')return{lo:0,hi:sharedMax(),unit:'mm',name:'처짐 크기 |변위|',ramp:'viridis',note:(S.prev&&S.prev.kind==='beam'?(loadN(S.data)!=null&&loadN(S.prev)!=null?'현재 '+fmt(loadN(S.data),6)+' N · 비교 '+fmt(loadN(S.prev),6)+' N · ':'')+'공통 범위(자동으로 줄이지 않음)':'현재 결과 범위')+' · 실제 계산 변위'};
 const a=S.data.results.temperature;let lo=a.min,hi=a.max;if(S.dataB&&S.tab==='compare'){lo=Math.min(lo,S.dataB.results.temperature.min);hi=Math.max(hi,S.dataB.results.temperature.max)}
 return{lo,hi,unit:'°C',name:'온도',ramp:'inferno',note:(S.dataB&&S.tab==='compare'?'A·B 공통 범위':'전체 시간 범위(재생 중 고정)')+' · 계산 프레임 값'}}
function applyField(v,data,frame){const R=legendRange();v.setRamp(R.ramp);
 if(S.kind==='beam'){const g=data.geometry.size_mm,cv=curveOf(),n=161,vals=[];for(let i=0;i<n;i++)vals.push(Math.abs(interp(cv.xs,cv.ys,g.length*i/(n-1))));v.setField(u8(vals,R.lo,R.hi),n,1,S.tab!=='struct');v.fdom=[0.5/n,0.5,(n-1)/n/g.length,0]}
 else{const t=data.results.temperature,nx=t.nx,ny=t.ny;v.setField(u8(t.frames[frame],R.lo,R.hi),nx,ny,S.tab!=='struct');v.fdom=[0.5/nx,0.5/ny,(nx-1)/nx/data.geometry.size_mm.lx,(ny-1)/ny/data.geometry.size_mm.ly]}}
function paintLegend(){const R=legendRange(),on=S.tab!=='struct';$('legend').hidden=!on;$('vp').classList.toggle('hasleg',on);if(V1)V1.dirty=true;if(!on)return;$('lgbar').style.background=window.PhysRampCss(R.ramp);
 $('lghi').textContent=fmt(R.hi,4)+' '+R.unit;$('lglo').textContent=fmt(R.lo,4)+' '+R.unit;$('lgmid').textContent=fmt((R.hi+R.lo)/2,4);$('lgname').textContent=R.name;$('lgnote').textContent=(S.cadMesh&&S.kind==='heat')?'구멍이 있는 현재 형상에는 계산 결과를 입히지 않았습니다(이 범례는 구멍 없는 이전 형상 결과)':R.note}
// ---------- 장면 갱신 ----------
function rebuild(keepCam){if(!S.data)return;const v=V1;let m,m0=null;
 if(S.kind==='beam'){S.scaleNote=null;if(S.auto){const ns=autoScale();if(S.lastScale&&S.lastScale!==ns)S.scaleNote='자동 배율이 ×'+S.lastScale+'에서 ×'+ns+'로 바뀌었습니다(표시 전용)';S.scale=ns}S.lastScale=S.scale;m=buildBeam(S.scale,false);m0=S.tab==='compare'?buildBeam(1,true):null;$('scaleval').textContent='×'+fmt(S.scale,3);$('scaleinfo').textContent='표시 확대 배율 ×'+fmt(S.scale,3)+' · 실제 최대 처짐 '+fmt(S.data.results.deflection.max_mm,4)+' mm(표시 전용 배율, 계산값 아님)'+(S.prev?' · 이전 결과 기준 같은 배율·범례로 비교':'')}
 else m=buildPlate();
 v.setMeshes([m]);v.setGhost(m0,[0.25,0.45,0.55],0.18);if(S.kind==='heat'&&CH.cmp&&(S.cadPrev||S.cadMesh))showPrev();const bb=bboxOf(m);if(!keepCam||!v.bb)v.fit(bb);else{v.bb=bb;v.floorY=bb[1]-Math.max(2,(bb[4]-bb[1])*0.02)}
 v.shadow=S.shadow;v.edges=S.edges;v.selPart=S.sel;syncClip();applyField(v,S.data,S.frame);
 if(S.kind==='heat'){V2&&applyBviewer()}
 paintLegend();paintGraphs();paintInfo()}
function applyBviewer(){const b=S.dataB;if(!b||S.tab!=='compare'){return}const m=buildPlate(b);V2.setMeshes([m]);V2.bb=bboxOf(m);V2.floorY=V1.floorY;V2.cam=Object.assign({},V1.cam);V2.shadow=S.shadow;V2.edges=S.edges;V2.clip=V1.clip;V2.selPart=S.sel;
 const sv=S.data;applyField(V2,b,S.frame);V2.dirty=true}
function syncClip(){const v=V1,bb=v.bb||[0,0,0,1,1,1];S.clip.on=S.clip.on||false;const lo=bb[S.clip.axis],hi=bb[3+S.clip.axis];v.clip.on=S.clip.on;v.clip.axis=S.clip.axis;v.clip.flip=S.clip.flip;v.clip.pos=lo+(hi-lo)*S.clip.pos;if(V2){V2.clip=v.clip;V2.dirty=true}v.dirty=true;
 $('clipinfo').textContent=S.clip.on?('단면 '+'xyz'[S.clip.axis]+' = '+fmt(v.clip.pos,4)+' mm'):'단면 끔'}
function syncPlay(){const d=S.data;$('timebar').hidden=!(S.kind==='heat'&&d&&d.time&&d.time.times.length>1);$('beamplay').hidden=!(S.kind==='beam'&&S.prev)}
function paintDefChip(){const d=S.data,c=$('defchip');if(!d){c.textContent='';return}
 if(S.kind==='beam'){const mx=d.results.deflection.max_mm;c.textContent='변형 표시 배율 ×'+fmt(S.scale,3)+' · 실제 최대 처짐 '+fmt(mx,4)+' mm'+(S.scale===1?'':' (배율은 표시 전용)')+(S.scaleNote?' · '+S.scaleNote:'')}
 else c.textContent='열 해석 · 변형 없음 · 형상은 실제 치수 그대로';
 $('condsum').textContent=S.kind==='beam'?('('+P.beam.load_n+' N · 길이 '+P.beam.length+' mm · 바꾸면 다시 계산)'):('('+((window.MATS||{})[P.heat.material]||{}).label+' · 가장자리 '+P.heat.t_edge+' °C · 바꾸면 다시 계산)')}
function paintLink(){let ls=$('linkstate');if(!ls){ls=document.createElement('div');ls.id='linkstate';ls.className='note';const t=$('target');if(t&&t.after)t.after(ls);else return}try{const q=new URLSearchParams(location.search),rs=q.get('result'),ss=q.get('session');let pj=q.get('project');const K=paintLink.K||(paintLink.K={});
 if(!pj&&ss){if(K.sid!==ss){K.sid=ss;K.st='checking';K.pj=null;fetch(apiUrl('/api/session?id='+encodeURIComponent(ss))).then(r=>r.ok?r.json():Promise.reject(new Error('x'))).then(j=>{if(K.sid!==ss)return;K.pj=(((j.state||{}).link||{}).project_id)||null;K.st=K.pj?'ok':'none'}).catch(()=>{if(K.sid===ss)K.st='fail'}).then(()=>{if(K.sid===ss)paintLink()})}
  if(K.st==='checking'||K.st==='fail'){ls.textContent=K.st==='checking'?'프로젝트 연결 확인 중':'프로젝트 연결을 확인할 수 없습니다. 연결을 확인한 뒤 다시 열어 주세요';ls.dataset.k=K.st;return}pj=K.pj}   /* 서버 세션에 저장된 연결을 쓴다. 확인하지 못하면 프로젝트를 추정하지 않는다 */
 ls.textContent=pj&&(rs||ss)?'프로젝트 '+pj+'에 연결된 대상'+(rs?' · 결과 '+rs.slice(0,8):''):'기본 장면 · 프로젝트에 연결되지 않음(Studio에서 만든 보를 열면 연결됩니다)';ls.dataset.k=pj&&(rs||ss)?'linked':'default'}catch(e){}}
function paintInfo(){const d=S.data,pv=d.provenance;paintLink();paintRate();syncPlay();paintDefChip();paintBPrior();$('target').textContent=(S.kind==='beam'?'보 1':'판 A')+(S.fromSaved?' · 저장된 결과':'');$('chipA').textContent=S.kind==='beam'?'보 1':'판 A';$('ri_target').textContent=d.target_id+' · version '+d.version;
 $('prov').innerHTML='<div><b>계산 방식</b> '+esc(pv.method)+'</div><div><b>출처</b> '+esc(pv.source)+'</div><div><b>지원 범위</b> '+esc(pv.support_scope)+'</div><div><b>메시</b> '+esc(pv.mesh)+'</div>';
 if(S.kind==='beam'){const r=d.results.deflection;$('numbers').innerHTML='<div>최대 처짐 <b>'+fmt(r.max_mm,5)+' mm</b> (x = '+fmt(r.max_at_x_mm,4)+' mm)</div><div>하중 '+d.geometry.parts[d.geometry.parts.length-1].magnitude_N+' N · 지지 핀/롤러 · E '+fmt(r.inputs.E,6)+' MPa</div>'+(S.prev?'<div>이전 최대 처짐 '+fmt(S.prev.results.deflection.max_mm,5)+' mm → 현재 '+fmt(r.max_mm,5)+' mm</div>':'')}
 else{const t=d.results.temperature,tm=d.time.times[S.frame];$('numbers').innerHTML='<div>시각 <b>'+fmt(tm,5)+' s</b> (프레임 '+S.frame+' / '+(d.time.times.length-1)+') · 보간 '+(d.time.interpolation==='none'?'없음(가장 가까운 계산 프레임)':d.time.interpolation)+'</div><div>범위 '+fmt(t.min,5)+' ~ '+fmt(t.max,5)+' °C · 격자 '+t.nx+'×'+t.ny+' · 재질 '+esc(d.geometry.material_label)+'</div>'+(t.quality&&!t.quality.resolution_ok?'<div style="color:#b45309">⚠ 이 격자·재질에서는 열이 스며든 폭이 격자 간격의 2배 미만인 구간이 있어 오차가 큽니다(약 '+fmt(t.quality.resolved_from_s,3)+' s 이전 구간은 오차가 큼). 격자 수를 늘려 수렴을 확인하세요.</div>':'')}}
// ---------- 그래프(SVG) ----------
function svgChart(o){const W=o.w||560,H=o.h||190,m={l:48,r:12,t:16,b:30},iw=W-m.l-m.r,ih=H-m.t-m.b;const X=x=>m.l+(x-o.x0)/(o.x1-o.x0)*iw,Y=y=>m.t+(1-(y-o.y0)/(o.y1-o.y0))*ih;let s='<svg viewBox="0 0 '+W+' '+H+'" role="img" aria-label="'+esc(o.title)+'">';
 for(let i=0;i<=4;i++){const yy=o.y0+(o.y1-o.y0)*i/4,xx=o.x0+(o.x1-o.x0)*i/4;s+='<line x1="'+m.l+'" x2="'+(W-m.r)+'" y1="'+Y(yy)+'" y2="'+Y(yy)+'" class="gl"/><text x="'+(m.l-6)+'" y="'+(Y(yy)+4)+'" class="ax" text-anchor="end">'+fmt(yy,3)+'</text><text x="'+X(xx)+'" y="'+(H-12)+'" class="ax" text-anchor="middle">'+fmt(xx,3)+'</text>'}
 s+='<text x="'+(m.l+iw/2)+'" y="'+(H-1)+'" class="axl" text-anchor="middle">'+esc(o.xl)+'</text><text x="11" y="'+(m.t+ih/2)+'" class="axl" transform="rotate(-90 11 '+(m.t+ih/2)+')" text-anchor="middle">'+esc(o.yl)+'</text>';
 for(const c of o.series){s+='<polyline fill="none" stroke="'+c.color+'" stroke-width="'+(c.w||2)+'"'+(c.dash?' stroke-dasharray="5 4"':'')+' points="'+c.xs.map((x,i)=>X(x).toFixed(1)+','+Y(c.ys[i]).toFixed(1)).join(' ')+'"/>'}
 for(const k of o.marks||[]){s+='<line x1="'+X(k.x)+'" x2="'+X(k.x)+'" y1="'+m.t+'" y2="'+(m.t+ih)+'" stroke="'+k.color+'" stroke-dasharray="3 3"/>';if(k.label)s+='<text x="'+(X(k.x)+4)+'" y="'+(m.t+11)+'" class="ax" fill="'+k.color+'">'+esc(k.label)+'</text>'}
 return s+'</svg>'}
function paintGraphs(){const d=S.data;if(S.kind==='beam'){const r=d.results.deflection,cv=curveOf(),L=d.geometry.size_mm.length;const sr=[{xs:cv.xs,ys:cv.ys,color:'#14a3a3',w:2.5}];let xmax=L,ymax=sharedMax();
  if(S.prev){const p=S.prev.results.deflection,Lp=S.prev.geometry.size_mm.length;sr.unshift({xs:p.x_mm,ys:p.y_mm,color:'#8794a3',dash:1});xmax=Math.max(L,Lp)}
  $('g1').innerHTML=svgChart({title:'처짐 곡선',w:620,h:200,x0:0,x1:xmax,y0:ymax*1.08,y1:-ymax*0.02,xl:'보 길이 방향 x (mm, 공통 물리 좌표)',yl:'아래쪽 처짐 (mm)',series:sr,marks:[{x:r.max_at_x_mm,color:'#d9822b',label:'최대 '+fmt(r.max_mm,4)+' mm'}].concat(S.probe!=null?[{x:S.probe,color:'#17304f',label:'x='+fmt(S.probe,3)}]:[])});
  $('g1t').textContent='처짐 곡선 (실선: 현재, 점선: 이전 계산) · 해석해 값, 표시 배율과 무관';$('g2').innerHTML='';$('g2t').textContent=''}
 else{const t=d.results.temperature,times=d.time.times,pr=S.probe||{ix:Math.round(t.nx/2),iy:Math.round(t.ny/2)};const idx=(f,ix,iy)=>t.frames[f][iy*t.nx+ix];
  const ys=times.map((_,f)=>idx(f,pr.ix,pr.iy)),sr=[{xs:times,ys,color:'#d9822b',w:2.5}];
  if(S.dataB&&S.tab==='compare'){const tb=S.dataB.results.temperature;sr.push({xs:S.dataB.time.times,ys:S.dataB.time.times.map((_,f)=>tb.frames[f][pr.iy*tb.nx+pr.ix]),color:'#14a3a3',w:2.5,dash:1})}
  $('g1').innerHTML=svgChart({title:'온도-시간',w:620,h:200,x0:0,x1:times[times.length-1],y0:t.min-(t.max-t.min)*0.04,y1:t.max+(t.max-t.min)*0.04,xl:'시간 (s)',yl:'온도 (°C)',series:sr,marks:[{x:times[S.frame],color:'#17304f',label:'t='+fmt(times[S.frame],4)+' s'}]});
  $('g1t').textContent='선택한 점 ('+fmt(t.x_mm[pr.ix],3)+', '+fmt(t.y_mm[pr.iy],3)+') mm의 온도 변화'+(S.dataB&&S.tab==='compare'?' · 실선 A, 점선 B':'')+' · 현재 시각 표시선이 3D와 같은 프레임';
  const xs=t.x_mm,pf=xs.map((_,ix)=>idx(S.frame,ix,pr.iy)),sr2=[{xs,ys:pf,color:'#d9822b',w:2.5}];if(S.dataB&&S.tab==='compare'){const tb=S.dataB.results.temperature;sr2.push({xs:tb.x_mm,ys:tb.x_mm.map((_,ix)=>tb.frames[S.frame][pr.iy*tb.nx+ix]),color:'#14a3a3',dash:1,w:2.5})}
  $('g2').innerHTML=svgChart({title:'온도 분포',w:620,h:200,x0:0,x1:xs[xs.length-1],y0:t.min-(t.max-t.min)*0.04,y1:t.max+(t.max-t.min)*0.04,xl:'x (mm)',yl:'온도 (°C)',series:sr2});$('g2t').textContent='같은 시각(t='+fmt(times[S.frame],4)+' s)의 y='+fmt(t.y_mm[pr.iy],3)+' mm 선 위 온도 분포'}}
// ---------- 상호작용 ----------
function onPick(hit,e){onPick0(hit);if(hit&&hit.part!==90&&S.sel>=0&&selRef()&&e){const r=$('vp').getBoundingClientRect();pdShow({x:e.clientX-r.left,y:e.clientY-r.top})}}
function onPick0(hit){if(hit&&hit.part===90)return;if(!hit){pdHide();S.sel=-1;S.probe=null;V1.selPart=-1;V1.dirty=true;paintGraphs();$('tip').hidden=true;paintSel();return}if(S.kind==='heat'&&hit.part>=1&&hit.part<=4){S.sel=hit.part;S.probe=null;V1.selPart=hit.part;V1.dirty=true;paintGraphs();$('sel').textContent=EDGE[hit.part]+' · 고정 온도';paintSel();return}if(false){S.sel=-1;S.probe=null;V1.selPart=-1;V1.dirty=true;paintGraphs();$('tip').hidden=true;return}S.sel=hit.part;V1.selPart=hit.part;V1.dirty=true;
 if(S.kind==='beam'){if(hit.part===0)S.probe=Math.max(0,Math.min(S.data.geometry.size_mm.length,hit.p[0]))}else{const t=S.data.results.temperature,g=S.data.geometry.size_mm;S.probe={ix:Math.max(0,Math.min(t.nx-1,Math.round(hit.p[0]/g.lx*(t.nx-1)))),iy:Math.max(0,Math.min(t.ny-1,Math.round(hit.p[2]/g.ly*(t.ny-1))))}}
 paintGraphs();$('sel').textContent=S.kind==='beam'?(S.data.geometry.parts[hit.part]||{}).label||'':'판 전체(단일 재질)';paintSel()}
function onHover(hit,e){pdHover(hit);const tip=$('tip');if(!hit){tip.hidden=true;return}if(hit.part===90){const r0=$('vp').getBoundingClientRect();tip.textContent='관심 위치 표식 — 열원·하중·경계 조건이 아닙니다(질문한 위치 표시)';tip.style.left=Math.min(r0.width-260,e.clientX-r0.left+14)+'px';tip.style.top=(e.clientY-r0.top+14)+'px';tip.hidden=false;return}let t='';if(S.kind==='heat'&&hit.part>=1&&hit.part<=4)t=EDGE[hit.part]+' · '+P.heat.t_edge+' °C로 고정(계산의 경계 조건)';else
 if(S.kind==='beam'){const p=S.data.geometry.parts[hit.part];t=p?(p.kind==='load'?partDetail(p):partName(p)):'';if(hit.part===0){const r=S.data.results.deflection;t+=' · x='+fmt(hit.p[0],4)+' mm · 처짐 '+fmt(interp(r.x_mm,r.y_mm,hit.p[0]),4)+' mm(해석해, 표본 사이는 보간)'}}
 else{const d=S.data,tr=d.results.temperature,g=d.geometry.size_mm,ix=Math.max(0,Math.min(tr.nx-1,Math.round(hit.p[0]/g.lx*(tr.nx-1)))),iy=Math.max(0,Math.min(tr.ny-1,Math.round(hit.p[2]/g.ly*(tr.ny-1))));t='온도 '+fmt(tr.frames[S.frame][iy*tr.nx+ix],5)+' °C · ('+fmt(tr.x_mm[ix],3)+', '+fmt(tr.y_mm[iy],3)+') mm · t='+fmt(d.time.times[S.frame],4)+' s(가장 가까운 계산 절점)'}
 const r=$('vp').getBoundingClientRect();tip.textContent=t;tip.style.left=Math.min(r.width-260,e.clientX-r.left+14)+'px';tip.style.top=(e.clientY-r.top+14)+'px';tip.hidden=false}
function setTab(t){S.tab=t;for(const b of document.querySelectorAll('#tabs button'))b.setAttribute('aria-pressed',String(b.dataset.tab===t));
 if(t==='section'){S.clip.on=true}else if(S.tab!=='section'){S.clip.on=$('clipon').checked&&t!=='struct'?S.clip.on:(t==='section')}
 if(t!=='section'&&!$('clipon').checked)S.clip.on=false;if(t==='section'){$('clipon').checked=true}
 layout();if(S.kind==='heat'&&t==='compare'&&!S.dataB&&!S.fromSaved)loadB();rebuild(true);
 /* 배치가 자리 잡은 다음 프레임에 화면에 맞춘다. 다만 예약한 뒤(이 호출이 끝난 뒤) 카메라가 정해졌으면(사용자 조작·저장 화면 복원) 늦게 온 맞춤이 그 카메라를 덮지 않는다. 프레임이 느린 화면에서 정해 둔 카메라가 바뀐 채 저장되던 경로 */
 let c0=null;Promise.resolve().then(()=>{c0=JSON.stringify(V1.cam)});requestAnimationFrame(()=>{if(c0!==null&&JSON.stringify(V1.cam)!==c0)return;V1.fit(V1.bb);if(V2){V2.cam=Object.assign({},V1.cam);V2.dirty=true}})}
function layout(){const two=S.kind==='heat'&&S.tab==='compare';$('vp').classList.toggle('two',two);$('cv2wrap').hidden=!two;if(two&&!V2){V2=new window.PhysViewer($('cv2'),{onCamera:()=>{}});applyLookSet()}
 if(V1)V1.o.onCamera=()=>{if(V2&&two){V2.cam=Object.assign({},V1.cam);V2.dirty=true}};requestAnimationFrame(()=>{V1&&(V1.dirty=true);V2&&(V2.dirty=true)})}
async function loadB(){try{const p=Object.assign({},P.heat,{material:S.B.material});const d=await solve('heat',p,'B');S.dataB=d;S.dataBAt=new Date().toISOString();S.dataBCond=p;S.bPrior=null;rebuild(true);paintBPrior();return true}catch(e){if(!e.stale){setStatus(e.message,'err');if(S.dataB){S.bPrior=bPriorNow();paintBPrior()}}return false}}
function setFrame(f,fromPlay){const n=S.data.time.times.length-1;S.frame=Math.max(0,Math.min(n,f));$('seek').value=S.frame;$('tread').textContent='t = '+fmt(S.data.time.times[S.frame],5)+' s · 프레임 '+S.frame+' / '+n;
 applyField(V1,S.data,S.frame);V1.dirty=true;if(V2&&S.dataB&&S.tab==='compare'){applyField(V2,S.dataB,Math.min(S.frame,S.dataB.time.times.length-1));V2.dirty=true}paintInfo();paintGraphs()}
function rateNow(){const T=S.data.time.times,tEnd=T[T.length-1];return S.speed==='fit'?tEnd/8:+S.speed}
function paintRate(){if(S.kind!=='heat'||!S.data)return;const T=S.data.time.times,tEnd=T[T.length-1],r=rateNow();$('rate').textContent=S.speed==='fit'?'전체 '+fmt(tEnd,4)+' s 구간을 8초에 재생 = 실제 시간의 '+fmt(r,3)+'배':'실제 시간의 '+fmt(r,3)+'배 재생(전체 '+fmt(tEnd/r,3)+' s 소요)'}
function play(on){S.playing=on;$('play').textContent=on?'정지':'재생';$('play').setAttribute('aria-pressed',String(on));if(timer)cancelAnimationFrame(timer);if(!on)return;let last=performance.now();const T0=S.data.time.times;let tp=T0[S.frame];
 const step=now=>{const T=S.data.time.times,tEnd=T[T.length-1];tp+=(now-last)/1000*rateNow();last=now;if(tp>tEnd)tp=0;let f=S.frame;while(f<T.length-1&&T[f+1]<=tp)f++;while(f>0&&T[f]>tp)f--;if(f!==S.frame)setFrame(f,true);if(S.playing)timer=requestAnimationFrame(step)};timer=requestAnimationFrame(step)}
function playBeam(){if(!S.prev){setStatus('이전 계산이 없습니다. 하중을 바꿔 한 번 더 계산하면 전환을 볼 수 있습니다.','err');return}S.t01=0;let t0=performance.now();const step=now=>{S.t01=Math.min(1,(now-t0)/2500);$('t01').value=S.t01;rebuild(true);if(S.t01<1)requestAnimationFrame(step)};requestAnimationFrame(step)}
function fillConditions(){const c=S.kind==='beam'?[['load_n','하중 (N)',100,5000,50],['length','길이 (mm)',100,1000,10],['width','폭 (mm)',5,100,1],['depth','높이 (mm)',5,100,1],['load_at','하중 위치 (mm)',0,1000,10],['e_mpa','탄성계수 E (MPa)',1000,400000,1000]]:
  [['t_init','초기 온도 (°C)',20,800,5],['t_edge','가장자리 온도 (°C)',-20,400,5],['duration','계산 시간 (s)',5,600,5],['lx','판 길이 (mm)',20,300,5],['ly','판 폭 (mm)',20,300,5],['thickness','두께 (mm, 표시용)',2,60,1],['nx','격자 수(길이 방향)',11,41,2]];
 let h='';if(S.kind==='heat'){h+='<label>재질 (열확산계수 α)<select id="c_material">'+Object.entries(window.MATS).map(([k,v])=>'<option value="'+k+'"'+(P.heat.material===k?' selected':'')+'>'+v.label+' · '+v.alpha+' m²/s</option>').join('')+'</select></label>'}
 for(const[k,l,lo,hi,st]of c)h+='<label>'+l+'<span class="row"><input type="range" id="r_'+k+'" min="'+lo+'" max="'+hi+'" step="'+st+'" value="'+P[S.kind][k]+'"><input type="number" id="c_'+k+'" min="'+lo+'" max="'+hi+'" step="'+st+'" value="'+P[S.kind][k]+'"'+(S.kind==='beam'?' aria-describedby="e_'+k+'"':'')+'></span>'+(S.kind==='beam'?'<span class="cerr" id="e_'+k+'" role="alert" style="color:#9b2c2c;font-size:12px"></span>':'')+'</label>';
 S.draft={};if(S.kind==='beam')h+='<div id="condact" class="note" role="status" hidden style="margin-top:8px"></div>';$('cond').innerHTML=h;for(const[k]of c){const r=$('r_'+k),n=$('c_'+k);r.oninput=()=>{n.value=r.value;chg(k,+r.value)};n.onchange=()=>{r.value=n.value;chg(k,+n.value)}}
 const m=$('c_material');if(m)m.onchange=()=>chg('material',m.value)}
function commitConditions(patch,origin,opt){const k=S.kind;Object.assign(P[k],patch);if(k==='beam'&&patch.length!==undefined&&P.beam.load_at>patch.length)P.beam.load_at=patch.length/2;S.lastChange={origin,kind:k,patch:Object.assign({},patch),n:((S.lastChange&&S.lastChange.n)||0)+1};
 if(!(opt&&opt.noRecalc)){clearTimeout(chg.t);chg.t=setTimeout(recalc,200)}}
function chg(k,v){if(S.kind==='beam'){draftSet(k,v);return}commitConditions({[k]:v},'panel')}
/* 보 조건 입력은 초안이다: 값을 입력하고 Tab·패널 이동·Esc를 해도 적용된 조건(P.beam)·저장본·결과는 그대로이고 계산·저장은 0이다.
   '조건 적용'을 눌러야 조건만 저장하고(계산 0), 계산은 별도 버튼에서만 시작한다. 열(heat)은 기존 동작을 유지한다(영향 범위로 따로 검토). */
const BEAM_FIELDS=['load_n','length','width','depth','load_at','e_mpa'];
function draftN(){return Object.keys(S.draft||{}).length}
function paintCondBadge(n){const sm=$('condBox')&&$('condBox').querySelector('summary');if(!sm)return;let b=$('condbadge');if(!b){b=document.createElement('span');b.id='condbadge';b.className='note';b.style.marginLeft='6px';sm.appendChild(b)}b.textContent=n?'(적용 전 '+n+'개)':''}   /* 패널을 접어도 적용 전 값이 있다는 표시가 남는다 */
function paintCondAct(){paintCondBadge(S.kind==='beam'?draftN():0);const e=$('condact');if(!e)return;const n=draftN(),stale=S.kind==='beam'&&!n&&!!S.data&&S.data.kind==='beam'&&!S.noResult&&!condEq(S.dataCond,P.beam);
 if(S.kind!=='beam'||(!n&&!stale)){e.hidden=true;e.textContent='';return}e.hidden=false;e.textContent='';
 const t=document.createElement('span'),b=document.createElement('button');b.type='button';
 if(n){t.textContent='변경한 값 '+n+'개는 아직 적용 전입니다. 계산·저장·대화에는 적용된 조건만 쓰입니다. ';b.id='condapply';b.textContent='조건 적용';b.onclick=applyDraft}
 else{t.textContent='지금 결과는 이전 조건의 결과입니다. 적용한 조건으로는 아직 계산하지 않았습니다. ';b.id='condcalc';b.textContent='적용한 조건으로 계산';b.onclick=()=>{if(window.__reviewRun&&window.__reviewRun.managed()){window.__reviewRun.trigger();return}recalc()}}
 e.appendChild(t);e.appendChild(b)}
function draftSet(k,v){S.draft=S.draft||{};if(String(v)===String(P.beam[k]))delete S.draft[k];else S.draft[k]=v;const x=$('e_'+k);if(x)x.textContent='';paintCondAct()}
function applyDraft(){const d=S.draft||{},bad=[];for(const k of Object.keys(d)){const n=$('c_'+k),v=d[k],lo=n?+n.min:-Infinity,hi=n?+n.max:Infinity,x=$('e_'+k);let m='';
  if(n&&n.value.trim()==='')m='값을 입력하세요.';else if(!Number.isFinite(v))m='숫자를 입력하세요.';else if(v<lo||v>hi)m='범위는 '+lo+' 이상 '+hi+' 이하입니다.';
  if(x)x.textContent=m;if(m)bad.push(k)}
 if(bad.length){const n=$('c_'+bad[0]);if(n)n.focus();return}
 if(!draftN())return;commitConditions(d,'panel',{noRecalc:true});S.draft={};
 for(const k of BEAM_FIELDS){const r=$('r_'+k),n=$('c_'+k);if(n&&P.beam[k]!==undefined){n.value=P.beam[k];if(r)r.value=P.beam[k]}}
 saveSession();paintCondAct()}
function applyData(nd,pc){const k0=nd.kind;S.fromSaved=false;S.validity=null;S.unavail=[];S.noResult=null;S.resultRefs={};S.recomputedFrom=S.recomputedFrom||null;const sameRes=k0==='beam'&&!!(S.data&&S.data.kind==='beam'&&S.data.result_ref&&nd.result_ref&&S.data.result_ref.result_id&&S.data.result_ref.result_id===nd.result_ref.result_id);   // 같은 조건 재계산(result_id 동일)은 current의 실행만 바꾸고 이전 결과(prev)는 덮지 않는다
if(k0==='beam'&&!sameRes){S.prevAt=S.dataAt||null;S.prevCond=S.dataCond||null}S.dataAt=new Date().toISOString();S.dataCond=pc||Object.assign({},P[k0]);$('tip').hidden=true;if(k0==='beam'){if(!sameRes)S.prev=S.data&&S.data.kind==='beam'?S.data:null;S.t01=1}S.data=nd;
 if(k0==='heat'){S.frame=Math.min(S.frame,nd.time.times.length-1);$('seek').max=nd.time.times.length-1;S.dataB=null;S.bPrior=null;S.bLoad=S.tab==='compare'?loadB():null}
 S.probe=k0==='heat'?null:S.probe;rebuild(true);if(k0==='heat')setFrame(S.frame);paintEvidence();paintSel();setStatus('');paintCondAct()}
function bPriorNow(){const c=S.dataBCond||{},h=Object.assign({},P.heat||{},{material:S.B.material});const diff=Object.keys(c).filter(k=>String(c[k])!==String(h[k]));return diff.length?{diff}:null}
function paintBPrior(){const e=$('bprior');if(!e)return;const b=S.bPrior;if(!b||!b.diff||!b.diff.length||!S.dataB){e.hidden=true;e.textContent='';return}e.hidden=false;e.textContent='B는 이전 조건의 결과입니다(다른 입력: '+b.diff.join(', ')+'). 새 조건으로는 계산되지 않았습니다.'}
async function recalc(){const k0=S.kind,g0=SV.gen,pc=Object.assign({},P[k0]),ex='recalc-'+Date.now().toString(36);window.__execId=ex;const pbd=k0==='heat'&&S.dataB&&S.dataB.result_ref?S.dataB:null;try{const nd=await solve(k0,P[k0]);if(k0!==S.kind||(g0<SV.swGen))return;applyData(nd,pc);   /* 계산 중에 다른 프로젝트로 이동했으면 이 결과는 버린다(새 프로젝트 화면·저장본에 쓰지 않는다) */
 if(S.bLoad){const bl=S.bLoad;S.bLoad=null;const ok=await bl;if(k0!==S.kind||(g0<SV.swGen))return;
  if(!ok&&!S.dataB&&pbd){S.dataB=pbd;S.bPrior=bPriorNow();rebuild(true);paintBPrior();S.compareNote='비교 대상(B) 재계산에 실패했습니다. 화면과 저장본의 B는 마지막으로 성공한 결과입니다(원래 조건·결과 ID 그대로).'+(S.bPrior?' 새 입력 조건으로 계산한 결과가 아닙니다.':'');setStatus(S.compareNote,'err')}}
 saveSession()}catch(e){if(!e.stale&&!(g0<SV.swGen)){setStatus(e.message,'err');if(S.data&&k0===S.kind)$('evidfor').textContent='· 계산 실패 — 아래는 이전 조건의 결과';saveSession()}}finally{if(window.__execId===ex)window.__execId=null}}
async function setKind(k,opt){const old=S.kind;if(old==='heat'&&k!=='heat'&&(CH.holes.length||CH.features.length)){CH.stash={holes:CH.holes,prev:CH.prev,features:CH.features,prevF:CH.prevF,selRef:selRefId(),tab:S.tab,cmp:CH.cmp}}S.kind=k;showReady('prep');for(const b of document.querySelectorAll('#cases button'))b.setAttribute('aria-pressed',String(b.dataset.kind===k));play(false);S.prev=null;S.cadMesh=null;S.cadPrev=null;CH.holes=[];CH.prev=[];CH.features=[];CH.prevF=[];const kept=(k==='heat'&&CH.stash)?CH.stash:null;if(kept){CH.holes=kept.holes;CH.prev=kept.prev;CH.features=kept.features;CH.prevF=kept.prevF;CH.stash=null}S.probe=null;S.sel=-1;S.marker=false;S.dataB=null;S.bPrior=null;S.t01=1;$('tip').hidden=true;if(k!=='heat')CH.hole=null;$('sel').textContent='없음';if(V1){V1.selPart=-1}
 $('tabs').innerHTML='<span class="grp" title="실물 형상을 볼지, 해석 결과를 입힐지">'+'<button data-tab="struct">실물</button><button data-tab="field">'+(k==='beam'?'해석':'온도 해석')+'</button></span><span class="grp" title="내부를 잘라 봅니다(화면 표현)"><button data-tab="section">단면</button></span><span class="grp" title="'+(k==='beam'?'변형 전후를 겹쳐 비교':'재질 A와 B를 나란히 비교')+'"><button data-tab="compare">'+(k==='beam'?'변형 전후':'비교 A/B')+'</button></span>';
 for(const b of document.querySelectorAll('#tabs button'))b.onclick=()=>setTab(b.dataset.tab);
 $('timebar').hidden=true;$('beamplay').hidden=true;$('exprow').hidden=k!=='beam';$('scalerow').hidden=k!=='beam';
 fillAxis();fillConditions();S.tab='field';if(opt&&opt.none){S.data=null;S.dataB=null;S.fromSaved=false;S.noResult={why:opt.why||''};showNone(opt.why,opt.fem,opt.lead,!!opt.first);return}try{if(opt&&opt.data){S.data=opt.data;S.dataAt=opt.at||null;S.dataCond=opt.cond||null;S.fromSaved=true;S.noResult=null}else{S.dataCond=Object.assign({},P[k]);S.data=await solve(k,P[k]);S.dataAt=new Date().toISOString();S.fromSaved=false;S.noResult=null;S.resultRefs={}}}catch(e){if(e.stale)return;showReady('err',e.message);return}if(k!==S.kind)return;if(k==='heat'){$('seek').max=S.data.time.times.length-1;S.frame=Math.min(S.frame,S.data.time.times.length-1)}
 S.clip={on:false,axis:k==='beam'?2:0,pos:0.5,flip:false};$('clipon').checked=false;$('axis').value=String(S.clip.axis);$('cpos').value=0.5;layout();setTab('field');V1.fit(V1.bb);V1.preset('iso');if(k==='heat')setFrame(S.frame);setStatus('');paintEvidence();paintSel();paintSugg();showReady('ok');if(kept){addMsg('a','판 작업(구멍 '+CH.holes.length+'개'+(CH.features.length?' · 형상 연산 '+CH.features.length+'개':'')+')을 그대로 유지했습니다. 보기만 바꾼 것이라 작업·선택·비교 화면·대화는 지워지지 않습니다.');if(kept.tab&&kept.tab!=='field')setTab(kept.tab);try{await loadCad()}catch(e){}if(kept.selRef)reselect(kept.selRef);if(kept.cmp){CH.cmp=true;showPrev()}}}
/* window.__phys.ready의 정의: '결과가 화면에 표시되어 쓸 수 있는 상태'(장면 준비 + 현재 결과 표시). 결과가 없는 정상 세션(입력만 복원)은 ready=false로 남고,
   이는 의도다(재계산 버튼을 보여 주며 기다린다). 장면 자체의 준비는 sceneReady(결과 유무와 무관), 결과 상태는 resultState('shown'|'none'|'error'|'prep')로 따로 읽는다. */
function setReadyState(scene,res,shown){if(!window.__phys)return;window.__phys.sceneReady=scene;window.__phys.resultState=res;window.__phys.ready=shown}
function showNone(msg,fem,lead,first){   /* first: 이 세션에서 한 번도 계산한 적이 없다(첫 실행은 '계산', 그 밖에는 '다시 계산') */const e=$('ready');setReadyState(true,'none',false);e.hidden=false;e.innerHTML='<div>'+(lead?esc(lead):'입력은 복원했지만 '+(S.kind==='heat'?'열 해석':'보')+' 저장 결과가 없습니다.')+(fem?'<br><small>FEM 결과 '+(+fem)+'건은 따로 보존되어 있습니다(FEM 목록에서 확인).</small>':'')+'<br><small>'+esc(msg||'')+'</small></div><button id="recalcnow" type="button">'+(first?'계산':'다시 계산')+'</button>';$('recalcnow').onclick=()=>{if(window.__reviewRun&&window.__reviewRun.managed()){window.__reviewRun.trigger();return}recalcFromNone()}}
async function recalcFromNone(){const k=S.kind,from=S.recomputedFrom,ex='recalc-'+Date.now().toString(36);window.__execId=ex;try{if(k==='heat'&&(CH.holes.length||CH.features.length))CH.stash={holes:CH.holes,prev:CH.prev,features:CH.features,prevF:CH.prevF,selRef:null,tab:'field',cmp:false};S.produced=from?'recomputed':'calculated';await setKind(k);if(S.data){S.recomputedFrom=from;saveSession()}}finally{if(window.__execId===ex)window.__execId=null}}
function showReady(st,msg){const e=$('ready');setReadyState(st==='ok','ok'===st?'shown':st==='prep'?'prep':'error',st==='ok');if(st==='ok'){e.hidden=true;return}e.hidden=false;if(window.__conn==='lost'){e.textContent='서버에 연결할 수 없습니다(연결 필요)';return}e.innerHTML=st==='prep'?'<div>장면을 준비하는 중입니다…</div>':'<div>장면을 만들지 못했습니다.<br><small>'+esc(msg||'')+'</small></div><button id="retry">다시 시도</button>';const b=$('retry');if(b)b.onclick=()=>setKind(S.kind)}
function fillAxis(){const a=S.kind==='beam'?['길이 방향 (x)','높이 방향 (y)','폭 방향 (z)']:['길이 방향 (x)','두께 방향 (y)','폭 방향 (z)'];$('axis').innerHTML=a.map((t,i)=>'<option value="'+i+'">'+t+'</option>').join('')}

// ---------- 대화·선택·근거 ----------
const CH={hist:[],msgs:0,pending:null,seq:0,src:{beam:{},heat:{}},holes:[],prev:[],features:[],prevF:[],log:[],sid:null,rev:null,stale:false,fem:{saved:null,pending:null,results:[]},femCls:[],femCard:{},femHide:{},cmp:false,rseq:0,gver:null,link:null};
S.cadMesh=null;
const SUGG={beam:['양 끝을 받치고 가운데에 1000N을 걸어줘','어디가 가장 많이 휘나요?','높이를 늘리면 얼마나 좋아지나요?'],heat:['가장자리를 20도로 유지해줘','왜 가운데가 늦게 식나요?','알루미늄과 비교해줘']};
function suggFor(){const r=selRef();if(S.kind==='beam'&&S.prev)return['이전과 비교해줘',(r&&r.type==='load'?'이 하중을':'하중을')+' 반으로 줄여줘','하중 변화가 처짐에 미친 영향을 설명해줘'];if(S.kind==='beam'){if(r&&r.type==='load')return['이 하중을 반으로 줄여줘','어디가 가장 많이 휘나요?','내부를 잘라서 보여줘'];if(r&&r.type==='body')return['높이를 늘리면 얼마나 좋아지나요?','어디가 가장 많이 휘나요?','내부를 잘라서 보여줘'];if(r&&r.type==='support')return['가운데에 1000N을 걸어줘','어디가 가장 많이 휘나요?','높이를 늘리면 얼마나 좋아지나요?']}
 else{if(r&&r.type==='hole')return['이 구멍 지름을 12mm로 바꿔줘','이전 형상과 비교해줘','왜 가운데가 늦게 식나요?'];if(r&&r.type==='edge')return['가장자리를 20도로 유지해줘','왜 가운데가 늦게 식나요?','알루미늄과 비교해줘'];if(CH.holes.length)return['이전 형상과 비교해줘','왜 가운데가 늦게 식나요?','알루미늄과 비교해줘']}
 return SUGG[S.kind]}
const MSG={follow:true};   // 대화 읽기 위치: 사용자가 위로 올려 읽는 중이면 새 응답이 위치를 옮기지 않는다
function stickMsgs(){const m=$('msgs');m.scrollTop=1e9;MSG.follow=true;const n=$('newmsg');if(n)n.hidden=true}
function addMsg(cls,text,small,nolog){if(!nolog&&text){CH.log.push({cls,text,small:small||''});if(CH.log.length>200)CH.log.shift()}const d=document.createElement('div');d.className='m '+cls;d.textContent=text;if(small){const sm=document.createElement('small');sm.textContent=small;d.appendChild(sm)}$('msgs').appendChild(d);if(MSG.follow||cls==='u')stickMsgs();else $('newmsg').hidden=false;return d}
function paintSugg(){$('sugg').innerHTML='';for(const t of suggFor().slice(0,3)){const b=document.createElement('button');b.type='button';b.textContent=t;b.onclick=()=>send(t);$('sugg').appendChild(b)}}
function selRef(){if(S.sel<0||!S.data)return S.kind==='heat'&&S.probe?{type:'point',label:'선택한 위치'}:null;
 if(S.kind==='beam'){const p=S.data.geometry.parts[S.sel];if(!p)return null;const ty=p.kind==='load'?'load':p.kind==='support'?'support':'body';return{type:ty,id:p.id||'',label:partName(p)}}
 if(S.partRef&&S.partRef[S.sel]){const r=S.partRef[S.sel],mm=/^(fillet|chamfer)\.(\d+)\.(.+)$/.exec(r);return mm?{type:'feature',op:mm[1],index:+mm[2],ref:r,label:(mm[1]==='fillet'?'필렛 ':'모따기 ')+mm[2]+' ('+mm[3]+')'}:{type:'feature',op:r.split('.')[0],ref:r,label:r.replace(/\./g,' ')}}if(S.sel>=20&&S.sel<100)return{type:'hole',index:S.sel-20,label:'구멍 '+(S.sel-20)+' 벽'};if(S.sel===10||S.sel===11)return{type:'face',id:S.sel===10?'top':'bottom',label:S.sel===10?'판 윗면':'판 아랫면'};if(S.sel>=1&&S.sel<=4)return{type:'edge',id:'edge.'+S.sel,label:EDGE[S.sel]};return S.probe?{type:'point',label:'선택한 위치'}:{type:'plate',label:'판 전체'}}
function stableSel(){if(S.sel<0||!S.data||S.kind!=='beam')return null;const p=S.data.geometry.parts[S.sel];return p?p.id:null}
const VB={same_input:'같은 입력 조건으로 계산됨',prior_conditions:'이전 조건 기준',unknown:'입력 조건 확인 필요'},VA={applicable:'현재 CAD에 적용 가능',not_applicable_shape:'현재 CAD에 적용 불가: 구멍·형상 연산이 이 열 계산에 반영되지 않음(재계산으로 해결되지 않음)',unknown:'현재 CAD 적용 여부 확인 필요'},VF={valid:'현재 형상·조건의 결과',older_run:'이전 실행',stale_conditions:'이전 조건 기준',stale_geometry:'이전 형상 기준',unavailable:'결과 파일을 읽지 못함',unknown:'적용 여부 확인 필요'};
function validityHtml(){const v=S.validity,r=v&&v.result,o=[];   // 서버가 판정한 유효성(restore_check.validity)과 사용할 수 없는 결과(unavailable)를 그대로 보여 준다. 화면이 판정하지 않는다
 if(r&&r.applicability){const a=r.applicability,ib=VB[r.input_basis];if(ib)o.push('<div class="vl"><b>입력</b> '+esc(ib)+' · <b>현재 CAD</b> '+esc(VA[a.state]||a.state)+'</div>');for(const m of r.messages||[])o.push('<div class="vl note">'+esc(m)+'</div>')}
 for(const f of (v&&v.fem)||[]){o.push('<div class="vl"><b>FEM '+esc(String(f.run_id||'').slice(0,8))+'</b> '+esc(VF[f.state]||f.state||'')+'</div>');for(const m of f.messages||[])o.push('<div class="vl note">'+esc(m)+'</div>')}
 for(const x of S.stepChk||[])o.push('<div class="vl"><b>STEP 산출물 '+esc(x.artifact_id)+'</b> · '+(x.status==='ok'?'<a href="'+esc(apiUrl('/api/cad/step?id='+encodeURIComponent(x.artifact_id)))+'" download="part.step">받기</a> (sha256 '+esc(String(x.sha256||'').slice(0,12))+', 보관된 파일과 일치)':'사용할 수 없음: '+esc(x.status==='missing'?'파일이 없습니다':'해시가 보관 당시와 다릅니다')+' (자동으로 다시 내보내지 않았습니다)')+'</div>');
 for(const u of S.unavail||[])o.push('<div class="vl"><b>사용할 수 없는 결과: '+esc(u.name||u.role)+'</b> · '+esc(u.reason||'')+(u.still_possible&&u.still_possible.length?' · 가능한 후속 작업: '+esc(u.still_possible.join(' · ')):'')+'</div>');
 return o.join('')}
function paintResBar(){const e=$('resbar'),vh=validityHtml();if(!S.fromSaved&&!vh){e.hidden=true;e.innerHTML='';return}e.hidden=false;e.innerHTML=(S.fromSaved?'저장된 결과 · 계산 시각 '+esc(S.dataAt||'기록 없음')+(S.restoredNote?' · '+esc(S.restoredNote):'')+' <button type=\"button\" id=\"recalcbtn\">재계산</button>':'')+vh;const b=$('recalcbtn');if(b)b.onclick=()=>{if(window.__reviewRun&&window.__reviewRun.managed()){window.__reviewRun.trigger();return}recalc()}}
function savedKeep(){return null}
function condEq(a,b){a=a||{};b=b||{};return Object.keys(a).every(x=>String(a[x])===String(b[x]))}
/* 서버가 계산해 산출물로 기록한 결과의 참조만 저장한다(결과 값은 보내지 않는다). 현재 조건과 다른 결과(재계산 중)는 참조에서 뺀다. */
function refsNow(){const k=S.kind,o={},d=S.data;if(!d||S.noResult)return o;
 if(d.result_ref)o[condEq(S.dataCond,P[k])?'current':'current_prior']=d.result_ref;   // 조건이 바뀐 뒤 계산이 끝나지 않은 마지막 유효 결과는 '이전 조건의 결과'로 따로 보낸다(서버는 current로 승인하지 않는다)

 if(k==='beam'&&S.prev&&S.prev.result_ref)o.prev=S.prev.result_ref;
 if(k==='heat'&&S.dataB&&S.dataB.result_ref)o.compare=S.dataB.result_ref;return o}
function currentPending(){return !!(S.data&&!S.noResult&&S.kind&&!(S.data.result_ref&&condEq(S.dataCond,P[S.kind])))}
function resultNow(){return null}
function savedBeam(st){const sr=st.saved_result;return st.kind==='beam'&&sr&&sr.kind==='beam'&&sr.payload&&sr.payload.results&&sr.payload.geometry?sr:null}
function savedHeat(st){const sr=st.saved_result;return st.kind==='heat'&&sr&&sr.kind==='heat'&&sr.payload&&sr.payload.results&&sr.payload.results.temperature&&sr.payload.time?sr:null}
function savedAny(st){return savedBeam(st)||savedHeat(st)}
function priorNote(sr){const p=sr&&sr.prior_conditions;return p&&p.diff_keys&&p.diff_keys.length?'이전 조건의 결과입니다(현재 입력과 다른 값: '+p.diff_keys.join(', ')+'). 현재 입력 조건으로 계산하지 않았습니다':null}
async function restoreSavedHeat(st){const sr=savedHeat(st);if(!sr)return false;const v=st.view||{};S.restoredNote=priorNote(sr);S.compareNote=null;
 S.dataB=sr.compare&&sr.compare.payload&&sr.compare.payload.results?sr.compare.payload:null;S.dataBAt=sr.compare?sr.compare.computed_at||null:null;S.dataBCond=sr.compare?sr.compare.conditions||null:null;{const bm=v.b_material||(sr.compare&&sr.compare.conditions&&sr.compare.conditions.material);if(bm&&window.MATS&&window.MATS[bm]){S.B.material=bm;$('bmat').value=bm}}S.bPrior=(sr.compare&&sr.compare.prior_conditions)?{diff:sr.compare.prior_conditions.diff_keys||[],restored:true}:null;
 if(v.tab==='compare'&&!S.dataB){S.compareNote='저장 때는 A/B 비교 화면이었지만 비교 대상(B) 결과가 저장돼 있지 않아 A만 보는 화면으로 바꿨습니다. 색 범위가 저장 때와 달라질 수 있습니다. B는 자동으로 다시 계산하지 않았습니다.';S.tab='field'}
 else if(v.tab)S.tab=v.tab;
 const n=S.data.time.times.length;S.frame=Math.max(0,Math.min(v.frame||0,n-1));$('seek').max=n-1;
 rebuild(true);paintEvidence();setFrame(S.frame);
 const rg=(v.scale&&v.scale.range)||null;if(rg){const c=legendRange();if(c&&(Math.abs(c.lo-rg.lo)>1e-9*Math.max(1,Math.abs(rg.lo))||Math.abs(c.hi-rg.hi)>1e-9*Math.max(1,Math.abs(rg.hi))))S.compareNote=(S.compareNote?S.compareNote+' ':'')+'색 범위가 저장 때('+fmt(rg.lo,5)+'~'+fmt(rg.hi,5)+' °C)와 달라졌습니다('+fmt(c.lo,5)+'~'+fmt(c.hi,5)+' °C).'}
 return true}
async function restoreSaved(st){if(st.kind==='heat')return restoreSavedHeat(st);const sr=savedBeam(st);if(!sr)return false;const v=st.view||{},sc=v.scale||{};S.restoredNote=priorNote(sr);S.compareNote=null;
 S.prev=sr.prev&&sr.prev.payload&&sr.prev.payload.results?sr.prev.payload:null;S.t01=1;
 if(v.had_prev&&!S.prev)S.compareNote='저장 때는 이전 결과와 함께 비교하는 범위였지만 비교 대상 결과가 저장돼 있지 않아 현재 결과만 보는 범위로 바꿨습니다(변형 배율·색 범위가 저장 때와 다릅니다).';
 if(sc.auto===false&&sc.value){S.auto=false;S.scale=sc.value;$('scale').value=Math.log(S.scale)}else S.auto=true;
 fillConditions();rebuild(true);paintEvidence();
 if(sc.range_max!=null&&Math.abs(sharedMax()-sc.range_max)>1e-9*Math.max(1,Math.abs(sc.range_max))&&!S.compareNote)S.compareNote='색 범위 최댓값이 저장 때('+fmt(sc.range_max,5)+' mm)와 달라졌습니다('+fmt(sharedMax(),5)+' mm).';
 return true}
function restoreSel(st){const id=st.view&&st.view.sel_stable;if(!id||!S.data||S.kind!=='beam')return;const i=S.data.geometry.parts.findIndex(p=>p&&p.id===id);if(i>=0){S.sel=i;V1.selPart=i;V1.dirty=true}else addMsg('a','저장 때 선택했던 대상('+id+')이 지금 형상에 없어 선택을 해제했습니다.');paintSel()}
function selDetail(r){if(!r)return'없음';if(S.kind==='beam'&&S.data){const p=S.data.geometry.parts[S.sel];if(p)return partDetail(p)}return r.label||''}
function paintSel(){if(PD.open){selRef()?pdSync():pdHide(true)}paintSelCore();paintSugg();const r=selRef();$('sel').textContent=selDetail(r);$('intarget').innerHTML=r?'<b>'+esc(r.label||r.type)+'</b> 선택됨 <button type=\"button\" id=\"selclear\" title=\"선택 해제(Esc)\">해제</button>':'선택 없음 · 전체 대상';const c=$('selclear');if(c)c.onclick=clearSel}
function clearSel(){pdHide();S.sel=-1;S.probe=null;if(V1){V1.selPart=-1;V1.dirty=true}$('tip').hidden=true;$('sel').textContent='없음';paintGraphs();paintSel()}
function paintSelCore(){const r=selRef(),e=$('selbar');if(!r){e.innerHTML='';markEv();return}
 const b=(lab,say,fill)=>'<button type=\"button\" data-'+(say?'say':'fill')+'=\"'+esc(say||fill)+'\">'+lab+'</button>';let h='',pb=P.beam,ph=P.heat;
 if(r.type==='load'){h='선택: <b>'+esc(r.label)+'</b>'+' '+b('힘(N) 변경','','이 하중을 ')+b('위치(mm) 이동','','하중 위치를 ')}
 else if(r.type==='support')h='선택: <b>'+esc(r.label)+'</b> · <span class="note">단순지지만 지원합니다(위치·형식 변경은 아직 안 됩니다)</span>';
 else if(r.type==='body')h=b('치수 변경','','높이를 ')+b('재료 변경','','재질을 ')+b('단면 보기','내부를 잘라서 보여줘');
 else if(r.type==='hole'){const H=CH.holes[r.index-1];h='선택: <b>'+esc(r.label)+'</b>'+(H?' · 지름 '+H.d+' mm · 중심 ('+H.x+', '+H.y+') mm '+b('지름 변경','','이 구멍 지름을 '):'')}
 else if(r.type==='feature')h='선택: <b>'+esc(r.label)+'</b> · CAD 이력의 '+r.op+' 연산 '+(r.op==='fillet'?b('반지름 변경','','이 필렛 반지름을 '):r.op==='chamfer'?b('거리 변경','','이 모따기 거리를 '):'');
 else if(r.type==='face')h='선택: <b>'+esc(r.label)+'</b> · CAD 면 참조 '+esc(r.id);
 else if(r.type==='edge')h='선택: <b>'+esc(r.label)+'</b> · '+ph.t_edge+' °C 고정 '+b('온도 변경','','가장자리를 ');
 else if(r.type==='point')h='선택: <b>위치 값</b> '+b('왜 늦게 식나요?','왜 이 위치가 늦게 식나요?');
 else h='선택: <b>판 전체</b> · '+(window.MATS[ph.material]||{}).label+' '+b('재질 변경','','재질을 ')+b('크기 변경','','판 크기를 ');
 e.innerHTML=h;for(const x of e.querySelectorAll('button')){x.onclick=()=>{if(x.dataset.say)send(x.dataset.say);else{const i=$('chatin');i.value=x.dataset.fill;i.focus()}}}markEv()}
function markEv(){const r=selRef();for(const e of document.querySelectorAll('#evidbody .hl[data-hl=cond]'))e.classList.toggle('on',!!r&&(r.type==='load'||r.type==='support'||r.type==='edge'))}
function paintEvidence(){const d=S.data;if(!d||!d.evidence)return;const e=d.evidence,src=CH.src[S.kind]||{};
 $('evidfor').textContent='· '+(S.kind==='beam'?'보 1':'판 A')+(S.fromSaved?' · 저장된 결과':' · 현재 조건의 결과');paintResBar();
 const st=e.status||{},keys=Object.keys(st),imp=k=>/현실|지원/.test(k)||/실패|미지원|못 함|미수행|미적용|오차가 큼/.test(st[k]),lim=keys.filter(imp),rest=keys.filter(k=>!imp(k));
 const chips=ks=>'<div class=\"stat\">'+ks.map(k=>'<span title=\"'+esc(st[k])+'\"><b>'+esc(k)+'</b> '+esc(st[k])+'</span>').join('')+'</div>';
 $('evidbody').innerHTML='<div class=\"ev\"><div class=\"hl\" data-hl=\"result\" title=\"눌러 장면에서 위치 보기\"><b>결과</b>'+esc(e.result)+'</div><div class=\"hl\" data-hl=\"cond\" title=\"눌러 장면의 하중·경계 선택\"><b>조건</b>'+esc(e.conditions)+'</div><div><b>방법</b>'+esc(e.method)+'</div><div><b>주의사항</b>'+esc(e.check)+'</div></div>'
  +lim.map(k=>'<div class=\"'+(/^지원/.test(st[k])?'lim ok':'lim')+'\"><b>'+esc(k)+'</b> '+esc(st[k])+'</div>').join('')+(rest.length?'<details class=\"badges\"><summary>검증 기록 세부 ('+rest.length+')</summary>'+chips(rest)+'</details>':'');
 const inp=(e.detail||{}).inputs||{},rows=Object.keys(inp).map(k=>'<div>'+esc(k)+' = <b>'+esc(inp[k])+'</b>'+(src[k]?' <span class=\"note\">· '+esc(src[k])+'</span>':'')+'</div>').join('');
 $('evidmore').innerHTML='<div class=\"note\">입력값(단위는 이름에 표시)</div>'+rows+'<div class=\"note\">지원 범위: '+esc((e.detail||{}).scope||(d.provenance&&d.provenance.support_scope)||'')+'</div>'+(e.detail&&e.detail.quality?'<div class=\"note\">내부 단계 '+e.detail.quality.internal_steps+' · 해상 판단: '+(e.detail.quality.resolution_ok?'격자 충분(수렴 값은 /api/heat/verify)':'격자 거침')+'</div>':'');
 for(const x of document.querySelectorAll('#evidbody .hl'))x.onclick=()=>{if(x.dataset.hl==='result'){S.marker=true;rebuild(true)}else{const i=S.kind==='beam'?S.data.geometry.parts.findIndex(p=>p&&p.kind==='load'):1;if(i>=0){S.sel=i;V1.selPart=i;V1.dirty=true;paintSel()}}};markEv()}
function selRefId(){return (S.partRef&&S.partRef[S.sel])||(S.sel>=20&&S.sel<100?'hole.'+(S.sel-20)+'.wall':null)}
function reselect(ref){const hm=/^hole\.(\d+)\.wall$/.exec(ref||'');const nid=hm?String(20+(+hm[1])):Object.keys(S.partRef||{}).find(k=>S.partRef[k]===ref);if(nid&&V1){S.sel=+nid;V1.selPart=+nid;V1.dirty=true;paintSel();return true}return false}
async function send(text){text=(text||'').trim();if(!text)return;if(window.__sendGate&&window.__sendGate(text))return;if($('chatsend').disabled){addMsg('e','앞선 요청을 처리하는 중입니다. 끝나면 다시 보내 주세요.');return}const rid=window.__nextRid||('rq-'+Date.now().toString(36)+'-'+Math.random().toString(36).slice(2,6));window.__nextRid=null;addMsg('u',text);$('chatin').value='';const k0=S.kind,my=++CH.seq;PD.restored=false;$('chatsend').disabled=true;if(PD.el)$('pdgo').disabled=true;/* 보낼 대상·선택은 누른 순간의 것으로 고정한다: 아래 저장 대기 중에 선택이 바뀌어도 이미 보낸 요청의 대상은 바뀌지 않는다 */const tgt0=selRefId(),tgtName=tgt0?pdName():'',sel0=selRef();await saveFlush();const hm0=/^hole\.(\d+)\.wall$/.exec(tgt0||''),hg=hm0&&k0==='heat'?CH.holes[+hm0[1]-1]:null,req={request_id:rid,session:CH.sid||PD.sid,client:PD.sid,seq:++CH.rseq,base_version:CH.gver||null,init:!CH.gver&&!CH.sid,target:tgt0,target_geo:hg?{d:hg.d,x:hg.x,y:hg.y}:null};
 const state={kind:k0,params:Object.assign({},P[k0]),sources:CH.src[k0]||{},selection:sel0,pending:CH.pending,holes:S.kind==='heat'?CH.holes:[],features:S.kind==='heat'?CH.features:[],prev_holes:CH.prev,prev_features:CH.prevF,fem_saved:CH.fem.saved,fem_pending:CH.fem.pending,fem_results:CH.fem.results,recent:CH.log.slice(-9,-1).map(m=>({role:m.cls==='u'?'user':'assistant',text:String(m.text).slice(0,160)})),history:CH.hist};
 try{chatEvt(rid,'sent');const r=await fetch(apiUrl('/api/chat'),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text,state,req})});const j=await r.json();noteRuns(j.runs);if(my!==CH.seq){chatEvt(rid,'stale');return}
  if(!r.ok){chatEvt(rid,'rejected',{status:r.status,echo:j.request_id,why:j.error||'',base_revision:j.base_revision});if(r.status===409){await chatConflict(j,text,{id:tgt0,name:tgtName});return}addMsg('e',(tgtName?'['+tgtName+'] ':'')+(j.error||'요청을 처리하지 못했습니다'));pdSay(j.error||'요청을 처리하지 못했습니다',true,{id:tgt0,name:tgtName});return}if(j.geom_version)CH.gver=j.geom_version;chatEvt(rid,'reply',{echo:j.request_id,ok:!!j.ok});const txt=j.reply,sc=pdScopeText(j);if(tgt0&&j.ok)j.reply='['+tgtName+(sc?' · '+sc:'')+'] '+txt;await applyChat(j);chatEvt(rid,j.ok?'applied':'rejected',{echo:j.request_id,ok:!!j.ok,why:j.ok?'':String(txt||''),status:200,result_id:j.payload&&j.payload.result_ref?j.payload.result_ref.result_id:null,geom_version:j.geom_version||null,has_payload:!!j.payload,kind:j.kind||null});pdSay(txt,!j.ok,{id:tgt0,name:tgtName,scope:sc})}
 catch(e){chatEvt(rid,'failed',{why:String(e&&e.message||e)});addMsg('e','대화 서버에 연결하지 못했습니다: '+e.message)}finally{if(my===CH.seq){$('chatsend').disabled=false;if(PD.el)$('pdgo').disabled=false}}}
/* 낡은 창의 변경 요청이 409로 거절됐을 때: 요청은 적용하지 않고(자동 재전송 없음) 입력한 문장을 그대로 두며, 서버의 최신 리비전·형상·수치·선택을 다시 읽어 화면을 맞춘다.
   이 창에 저장 안 된 변경이 있으면 덮어쓰지 않도록 기존 충돌 선택 화면을 쓴다. 최신 상태를 읽지 못하면 최신인 것처럼 보이지 않고 충돌 상태와 다시 읽기 버튼을 남긴다. */
async function chatConflict(j,text,own){const why=j.error||'다른 창에서 먼저 바뀌어 이 요청은 적용하지 않았습니다.',tag=own&&own.name?'['+own.name+'] ':'';
 $('chatin').value=text;if(PD.el&&PD.open)$('pdin').value=text;
 const note='[미적용] '+why+' 입력한 문장은 그대로 두었습니다. 자동으로 다시 보내지 않습니다.';
 if(SV.dirty||SV.busy||!CH.sid){pdSay('적용하지 않았습니다(충돌).',true,own);addMsg('e',tag+note);if(CH.sid)await onConflict(j);else{CH.stale=true;saveState('충돌 · 저장된 최신 상태가 없습니다','conflict')}return}
 const sync=async()=>{let ok=false;try{const r=await fetch(apiUrl('/api/session?id='+encodeURIComponent(CH.sid))),q=await r.json();ok=r.ok&&q&&q.state&&q.revision!=null}catch(e){}
  if(ok){await restoreSession(CH.sid);CH.stale=false;$('chatin').value=text;const rv=CH.rev;addMsg('e',tag+note+' 서버의 최신 상태(리비전 '+rv+')를 다시 불러와 화면을 맞췄습니다. 내용을 확인한 뒤 다시 보내 주세요.');pdSay('적용하지 않았습니다. 최신 상태로 맞췄습니다.',true,own);return true}
  CH.stale=true;saveState('충돌 · 최신 상태를 읽지 못했습니다','conflict');return false};
 if(!await sync()){pdSay('적용하지 않았습니다(충돌). 최신 상태를 읽지 못했습니다.',true,own);const d=addMsg('e',tag+note+' 최신 상태를 읽지 못해 이 화면이 최신이 아닐 수 있습니다.');const b=document.createElement('button');b.type='button';b.id='conf_retry';b.textContent='최신 상태 다시 읽기';b.onclick=async()=>{b.disabled=true;if(await sync())d.querySelectorAll('button').forEach(x=>x.remove());else b.disabled=false};d.appendChild(b)}}
/* 대화 요청의 진행 단계를 화면 층에 알린다(요청 ID로 짝지음). 판정은 하지 않는다: sent·reply·applied·rejected·failed·stale */
function chatEvt(rid,phase,d){try{document.dispatchEvent(new CustomEvent('phys-chat',{detail:Object.assign({rid,phase},d||{})}))}catch(e){}}
function noteRuns(rs){if(!Array.isArray(rs)||!rs.length)return;CH.runIds=(CH.runIds||[]).concat(rs.map(x=>x.run_id).filter(Boolean)).slice(-400)}
async function saveFlush(){/* 대화 요청 전에 이 창의 직접 편집(슬라이더 등)을 한 번 저장해 서버가 확인한 기준 버전을 받는다(저장 중이면 끝날 때까지, 최대 3초) */if(CH.stale)return;if(SV.dirty&&!SV.busy)saveSession();for(let i=0;i<60&&SV.busy;i++)await new Promise(r=>setTimeout(r,50))}
const SV={swGen:0,againGen:0,busy:false,again:false,fail:0,dirty:false,state:'idle',gen:0,nav:0,req:0,done:0,other:{}};   // state: idle|saving|saved|failed|conflict (단일 저장 상태)
function saveState(t,k){SV.state=k||'idle';const e=$('sessid');e.textContent=t;e.dataset.state=k||'';const sb=$('savebar');if(!sb)return;sb.hidden=k!=='failed';sb.innerHTML='';if(k==='failed'){const mg=$('mainGrid'),at=$('aitoggle');if(mg&&at&&mg.dataset.aux==='none')at.click()}   // 저장 실패·충돌 안내는 대화 패널에 있어, 그때는 패널을 연다
if(k==='failed'){const m=document.createElement('span');m.textContent='저장되지 않은 변경이 이 창에 남아 있습니다.';const b=document.createElement('button');b.type='button';b.id='saveretry';b.textContent='다시 저장';b.onclick=()=>saveSession();sb.appendChild(m);sb.appendChild(b)}}
function saveSession(){if(CH.stale)return;SV.dirty=true;if(SV.busy){SV.again=true;SV.againGen=SV.gen;return}SV.busy=true;saveNow().finally(()=>{SV.busy=false;if(SV.again){SV.again=false;if(!(SV.againGen<SV.swGen))saveSession()}})}   /* 대기 중이던 '한 번 더 저장'은 요청한 세션에만 유효하다: 다른 프로젝트로 전환한 뒤에 풀려 그 프로젝트를 쓰지 않는다(같은 세션의 복원은 해당 없음) */
addEventListener('beforeunload',ev=>{if(SV.dirty){ev.preventDefault();ev.returnValue=''}});
function analyticNow(){const d=S.data;if(!d||!d.results)return null;const pm=d.provenance&&d.provenance.method;
 if(S.kind==='beam'&&d.results.deflection)return{kind:'beam',target_id:d.target_id,version:d.version,values:{max_mm:d.results.deflection.max_mm,max_at_x_mm:d.results.deflection.max_at_x_mm},units:{max_mm:'mm',max_at_x_mm:'mm'},method:pm};
 if(S.kind==='heat'&&d.results.temperature)return{kind:'heat',target_id:d.target_id,version:d.version,values:{t_min_C:d.results.temperature.min,t_max_C:d.results.temperature.max},units:{t_min_C:'°C',t_max_C:'°C'},method:pm};return null}
function anText(a){return Object.keys(a.values||{}).map(k=>k+' = '+fmt(a.values[k],6)+' '+((a.units||{})[k]||'')).join(', ')}
async function saveNow(){const sid0=CH.sid,gen0=SV.gen,kind0=S.kind,rid=++SV.req;try{saveState('저장 중…','saving');const st={kind:S.kind,params:P,sources:CH.src,holes:CH.holes,features:CH.features,prev_holes:CH.prev,prev_features:CH.prevF,pending:CH.pending,history:CH.hist,messages:CH.log,run_ids:CH.runIds||[],step_refs:CH.steps||[],link:CH.link||undefined,fem:CH.fem,analytic:S.kind==='heat'?analyticNow():null,
 view:{look:Object.assign({},VIEWSET),b_material:S.kind==='heat'?S.B.material:null,tab:S.tab,pdlg:!!PD.open,sel_ref:(S.partRef&&S.partRef[S.sel])||(S.sel>=20&&S.sel<100?'hole.'+(S.sel-20)+'.wall':null),cam:V1&&V1.cam,frame:S.frame,sel_stable:stableSel(),had_prev:!!S.prev,scale:S.kind==='beam'&&S.data?{auto:!!S.auto,value:S.scale,range_max:sharedMax()}:(S.kind==='heat'&&S.data&&S.data.results&&S.data.results.temperature?{range:(()=>{const r=legendRange();return{lo:r.lo,hi:r.hi}})(),policy:S.dataB&&S.tab==='compare'?'A·B 공통':'전체 시간 범위 고정'}:null)},result_refs:Object.assign({},S.resultRefs||{},refsNow())};
 const r=await fetch(apiUrl('/api/session'),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:CH.sid,base_revision:CH.rev,state:st})});const j=await r.json().catch(()=>({}));
 if(gen0!==SV.gen){if(r.ok&&sid0)SV.other[sid0]=j.revision;return}if(rid<SV.done)return;if(r.status===409){await onConflict(j);return}
 if(r.ok){SV.done=rid;if(S.kind!==kind0)SV.again=true;CH.sid=j.id;if(j.geom_version&&S.kind===kind0)CH.gver=j.geom_version;   /* 저장 중에 사용자가 보/열을 바꿨다: 응답(개정·세션 ID)은 그대로 반영하고, 지금 화면은 한 번 더 저장해 '저장됨'이 다른 화면의 것이 되지 않게 한다 */
  if(!(j.revision<CH.rev))CH.rev=j.revision;SV.fail=0;if(!SV.again)SV.dirty=false;history.replaceState(null,'','?session='+j.id);$('ri_sid').textContent=j.id;if(currentPending()){if(S.busy||RUN.state==='running'){SV.dirty=true;saveState('입력은 저장됨 · 결과 계산 중(완료되면 저장)','saving')}else{SV.dirty=false;saveState('저장됨 · 입력은 새 조건, 결과는 이전 조건의 것(재계산 전)','saved')}}else if(!SV.again&&!SV.dirty)saveState('저장됨','saved')}else{throw new Error(j.error||('서버 응답 '+r.status))}}
 catch(e){if(gen0!==SV.gen)return;SV.fail++;saveState('저장 실패 · 변경은 이 창에만 있습니다 ','failed');if(SV.fail===1)addMsg('e','저장하지 못했습니다: '+e.message+' 이 창의 변경은 그대로 보존되어 있습니다. 「다시 저장」을 누르거나 다음 변경 때 다시 시도합니다.')}}
function diffText(lat){const lines=[],k=S.kind,a=(P[k]||{}),b=((lat.params||{})[k])||{};for(const key of Object.keys(a)){if(b[key]!==undefined&&String(a[key])!==String(b[key]))lines.push(key+': 이 창 '+a[key]+' / 최신 '+b[key])}
 if(JSON.stringify(CH.holes)!==JSON.stringify(lat.holes||[]))lines.push('구멍: 이 창 '+CH.holes.length+'개 / 최신 '+(lat.holes||[]).length+'개');if(JSON.stringify(CH.features)!==JSON.stringify(lat.features||[]))lines.push('형상 연산: 이 창 '+CH.features.length+'개 / 최신 '+(lat.features||[]).length+'개');
 const lm=(lat.messages||[]).length;if(lm!==CH.log.length)lines.push('대화: 이 창 '+CH.log.length+'줄 / 최신 '+lm+'줄');const lf=((lat.fem||{}).results||[]).length;if(lf!==CH.fem.results.length)lines.push('FEM 결과: 이 창 '+CH.fem.results.length+'건 / 최신 '+lf+'건');
 return lines.length?lines.join('\n'):'눈에 띄는 조건 차이는 없지만 저장된 시점이 다릅니다.'}
async function onConflict(j){CH.stale=true;saveState('다른 창에서 변경됨 · 확인 필요','conflict');{const mg=$('mainGrid'),at=$('aitoggle');if(mg&&at&&mg.dataset.aux==='none')at.click()}   // 충돌 안내·선택은 대화 패널에 있어 그때는 패널을 연다
 let lat=null;try{const r=await fetch(apiUrl('/api/session?id='+encodeURIComponent(CH.sid)));const q=await r.json();if(r.ok)lat=q}catch(e){}
 const d=addMsg('e',(j.error||'다른 창에서 변경했습니다.')+'\n이 창과 저장된 최신 내용의 차이:\n'+(lat?diffText(lat.state):'(최신 내용을 읽지 못했습니다)')+'\n자동으로 덮어쓰지 않았습니다. 아래에서 고르세요.');
 const mk=(id,t,fn)=>{const b=document.createElement('button');b.type='button';b.id=id;b.textContent=t;b.onclick=()=>{d.querySelectorAll('button').forEach(x=>x.disabled=true);fn()};d.appendChild(b)};
 mk('conf_load','최신 내용 불러오기(이 창의 저장 안 된 변경은 버림)',()=>restoreSession(CH.sid));
 if(lat)mk('conf_apply','내 변경을 최신 위에 다시 적용(최신 저장본을 이 창 내용으로 바꿈)',()=>{CH.rev=lat.revision;CH.stale=false;saveSession()})}
/* ---------- 세션 복원: 단계 함수(순서 고정) ----------
   ① 요청·세션 소유권  ② 저장 결과 조회·검증 반영  ③ 장면·viewport  ④ 선택·비교·색 범위·배율·재생 위치·카메라  ⑤ 최종 공통 상태에서 안내
   복원 중 새 복원이 시작되면(다른 프로젝트로 이동 포함) 이전 응답은 SV.gen으로 폐기한다. 복원 단계는 계산을 호출하지 않는다. */
function rsLive(R){return R.g===SV.gen&&R.nav===SV.nav}   // gen: 새 복원·프로젝트 이동 / nav: 사용자가 보·열 버튼으로 직접 전환(저장 응답 처리에는 쓰지 않는다)
function rsFrames(n){return new Promise(res=>{let i=0,done=false;const fin=()=>{if(!done){done=true;res()}},f=()=>{if(++i>=n)fin();else requestAnimationFrame(f)};requestAnimationFrame(f);setTimeout(fin,400)})}
function camWatch(){const w={moved:false,cam:null},cv=V1&&V1.cv,snap=()=>setTimeout(()=>{if(V1)w.cam={az:V1.cam.az,el:V1.cam.el,dist:V1.cam.dist,fov:V1.cam.fov,t:V1.cam.t.slice()}},0),on=(e)=>{if(e.type==='pointermove'&&!e.buttons)return;w.moved=true;snap()},ev=['pointerdown','pointermove','pointerup','wheel','keydown'];if(cv)for(const t of ev)cv.addEventListener(t,on,{passive:true});return{moved:()=>w.moved,cam:()=>w.cam,stop(){if(cv)for(const t of ev)cv.removeEventListener(t,on)}}}   // 복원 중 사용자가 돌리거나 확대한 마지막 카메라를 기억한다
function camValid(c){return !!c&&['az','el','dist','fov'].every(k=>Number.isFinite(c[k]))&&c.dist>0&&Array.isArray(c.t)&&c.t.length===3&&c.t.every(Number.isFinite)}
async function rsOwn(R){   // ① 요청·세션 소유권: 응답이 아직 이 복원의 것일 때만 화면 상태(세션 ID·개정·대화·FEM 목록)를 가져온다
 const r=await fetch(apiUrl('/api/session?id='+encodeURIComponent(R.id)));const j=await r.json();if(!r.ok)throw new Error(j.error);if(!rsLive(R))return false;
 const st=j.state;R.st=st;R.rc=st.restore_check||{};
 CH.sid=R.id;CH.rev=j.revision||0;CH.gver=j.geom_version||null;CH.link=st.link||null;CH.stale=false;SV.dirty=false;CH.log=[];$('msgs').innerHTML='';for(const m of st.messages||[])addMsg(m.cls,m.text,m.small,false);
 CH.steps=(st.step_refs||[]).map(x=>({artifact_id:x.artifact_id,sha256:x.sha256||null}));CH.runIds=(st.runs||[]).map(x=>x.run_id).filter(Boolean);CH.fem=st.fem||{saved:null,pending:null,results:[]};CH.femCls=R.rc.fem||[];CH.femCard={};CH.femHide={};for(const c of CH.femCls)if(c.card)CH.femCard[c.run_id]=c.card;paintFem();
 return true}
function rsResult(R){   // ② 저장 결과 조회·검증 결과 반영(입력값·결과 참조·실행 표식). 계산 없음
 const st=R.st,rs=R.rc.results||{},sb=savedAny(st);R.rs=rs;R.sb=sb;
 for(const k of ['beam','heat'])if(st.params&&st.params[k])P[k]=Object.assign(P[k]||{},st.params[k]);
 if(sb&&sb.ref){sb.payload.result_ref=sb.ref;if(sb.prev&&sb.prev.ref&&sb.prev.payload)sb.prev.payload.result_ref=sb.prev.ref;if(sb.compare&&sb.compare.ref&&sb.compare.payload)sb.compare.payload.result_ref=sb.compare.ref}
 S.resultMeta=null;S.resultRefs={};S.recomputedFrom=null;window.__execId='restore-'+Date.now().toString(36);S.restoreExec=window.__execId;
 if(sb){S.resultMeta={result_id:sb.result_id||null,run_id:sb.run_id||null,sha256:sb.sha256||null,calculated_at:sb.computed_at||null,state:rs.state||'legacy_inline'};
  for(const role of ['prev','compare']){const q=(st.result_refs||{})[role],i=(rs.roles||{})[role];if(q&&i&&i.status!=='ok')S.resultRefs[role]=q}
  S.prevAt=sb.prev?sb.prev.computed_at||null:null;S.prevCond=sb.prev?sb.prev.conditions||null:null}}
async function rsScene(R){   // ③ 장면·viewport: 저장 결과(또는 결과 없음)로 장면을 세우고 입력 상태·형상·보기 모드를 복원
 const st=R.st,sb=R.sb,rs=R.rs;
 if(sb)await setKind(st.kind,{data:sb.payload,at:sb.computed_at,cond:sb.conditions||null});
 else{await setKind(st.kind,{none:true,why:(rs.messages||[])[0]||'저장된 계산 결과가 없습니다.',fem:(R.rc.fem||[]).length||((st.fem||{}).results||[]).length,first:!((st.result_refs||{}).current)&&!((R.rc.fem||[]).length||((st.fem||{}).results||[]).length)});S.resultRefs=st.result_refs||{};S.recomputedFrom=((st.result_refs||{}).current||{}).run_id||null}
 if(!rsLive(R)||S.kind!==st.kind)return false;
 CH.src=st.sources||CH.src;CH.holes=st.holes||[];CH.features=st.features||[];CH.prev=st.prev_holes||[];CH.prevF=st.prev_features||[];CH.pending=st.pending||null;CH.hist=st.history||[];
 if(st.kind==='heat'&&(CH.holes.length||CH.features.length)&&!S.noResult)await loadCad();
 if(!rsLive(R)||S.kind!==st.kind)return false;
 if(st.view&&st.view.look)applyLookSet(st.view.look);return true}
async function rsView(R){   // ④ 결과 표시 상태(비교 대상·배율·색 범위·재생 위치) → 선택 → 보기 탭. 카메라는 rsCamera가 마지막에
 const st=R.st,v=st.view||{},rc=R.rc;
 R.shown=S.noResult?false:await restoreSaved(st);if(!rsLive(R))return false;
 S.stepChk=rc.steps||[];S.validity=rc.validity||null;S.unavail=(rc.results&&rc.results.unavailable)||[];paintResBar();
 if(!S.noResult){restoreSel(st);if(v.tab)setTab(st.kind==='heat'&&v.tab==='compare'&&!S.dataB?'field':v.tab);
  const ref=v.sel_ref;if(ref&&rc.selection==='유효'&&S.partRef&&S.sel<0){reselect(ref);if(v.pdlg&&S.sel>=0)pdShow()}}   // 판: 구멍 등 안정 참조로 선택(보는 restoreSel이 처리)
 return true}
async function rsCamera(R){   // ④(마지막) 카메라: 앞 단계가 예약한 맞춤(fit)이 끝난 뒤 한 번만 적용. 사용자가 그 사이 돌리거나 확대했으면 그 조작이 우선
 const cm=R.st.view&&R.st.view.cam;S.camRestore=null;if(!V1||S.noResult)return rsLive(R);
 if(window.__restoreGate)await window.__restoreGate;   // 시험용 지점: 복원이 카메라 단계 앞에서 멈춰 사용자의 조작을 기다리게 한다(제품 동작에는 영향 없음)
 await rsFrames(3);if(!rsLive(R))return false;
 if(R.cw.moved()){const uc=R.cw.cam();if(camValid(uc)){Object.assign(V1.cam,uc);if(V2)V2.cam=Object.assign({},V1.cam);V1.dirty=true}S.camRestore='user';return true}   // 복원이 끝나기 전에 사용자가 조작했으면 저장된 카메라가 아니라 사용자의 마지막 카메라를 둔다
 if(camValid(cm)){Object.assign(V1.cam,{az:cm.az,el:cm.el,dist:cm.dist,fov:cm.fov,t:cm.t.slice()});if(V2)V2.cam=Object.assign({},V1.cam);V1.dirty=true;S.camRestore='saved'}
 else{V1.fit(V1.bb);V1.preset('iso');if(V2)V2.cam=Object.assign({},V1.cam);V1.dirty=true;S.camRestore='default-fit'}
 return true}
function rsNotice(R){   // ⑤ 안내: 위 단계가 끝난 최종 상태(S·CH)에서만 만든다
 const st=R.st,rc=R.rc,rs=R.rs,id=R.id,an=st.analytic,savedShown=R.shown;
 if(an)addMsg('a','저장된 결과(저장 시점): '+anText(an)+'. '+(rc.results&&rc.results.state&&rc.results.state.indexOf('ok')===0?'아래 화면은 이 저장된 결과를 그대로 표시한 것입니다(다시 계산하지 않았습니다).':'이 값은 저장 때의 기록이며, 지금 화면에서 다시 계산한 값이 아닙니다.'));
 for(const m of rc.messages||[])addMsg('a',m);{const vv=rc.validity||{},rr=vv.result||{};for(const m of rr.messages||[])addMsg('a','[결과 유효성] '+m);for(const f of vv.fem||[])for(const m of f.messages||[])addMsg('a','[FEM 유효성] '+m)}for(const m of (rs.messages||[]))if(!S.noResult||m!==(rs.messages||[])[0])addMsg('a',m);
 let cmpTxt='';if(an&&!S.fromSaved&&!S.noResult){const now=analyticNow();if(now&&now.kind===an.kind){const diff=Object.keys(an.values||{}).filter(k=>Math.abs((now.values[k]||0)-an.values[k])>1e-9*Math.max(1,Math.abs(an.values[k])));cmpTxt=diff.length?' 해석식 화면을 다시 계산한 값이 저장 때와 다릅니다('+diff.join(', ')+': '+diff.map(k=>fmt(an.values[k],6)+' → '+fmt(now.values[k],6)).join(', ')+'). 다시 계산한 값을 과거 저장 결과로 보지 마세요.':' 해석식 화면을 다시 계산한 값은 저장 때 값과 같습니다.'}}
 const nf=(CH.femCls||[]).length,sel=selRef(),kn=st.kind==='beam'?'보':st.kind==='heat'?'판':'형상';
 const ri=$('ri_restore');if(ri)ri.textContent='세션 '+id.slice(0,8)+' · 형상 '+(rc.shape||'해당 없음')+(rc.version?' · 버전 '+rc.version+(rc.version_match===true?'(저장 때와 같음)':rc.version_match===false?'(저장 때와 다름)':''):'')+(rc.engine?' · CAD '+rc.engine.name+' '+(rc.engine.version||''):'')+((((rc.results||{}).unavailable)||[]).length?' · 사용할 수 없는 결과: '+rc.results.unavailable.map(i=>i.name).join(', '):'');PD.restored=true;PD.own=null;if(PD.el)pdSync();
 addMsg('a','저장한 '+kn+(sel?(kn==='보'?'와 ':'과 ')+sel.label+' 선택을 ':(kn==='보'?'를 ':'을 '))+'복원했습니다. '+(savedShown?'저장된 계산 결과를 표시합니다.':S.noResult?'입력은 복원했지만 저장 결과가 없습니다. 자동으로 다시 계산하지 않았습니다(재계산 0).':'저장된 결과를 화면에 표시하지 못했습니다(자동으로 다시 계산하지 않았습니다. 재계산 0).')+(nf?' FEM 결과 '+nf+'건은 저장된 산출물을 그대로 표시했습니다.':'')+(S.compareNote?' '+S.compareNote:'')+(S.camRestore==='default-fit'?' 저장된 카메라가 없어 기본 시점(전체 맞춤)으로 표시했습니다.':'')+cmpTxt);
 S.compareNote=null}
async function restoreSession(id){const g=++SV.gen;if(id!==CH.sid)SV.swGen=g;CH.stash=null;try{history.replaceState(null,'','?session='+id);$('ri_sid').textContent=id}catch(e){}
 const R={id,g,nav:SV.nav,cw:camWatch()};
 try{if(!await rsOwn(R))return false;rsResult(R);if(!await rsScene(R))return false;if(!await rsView(R))return false;if(!await rsCamera(R))return false;rsNotice(R);return rsLive(R)}   // true는 끝까지 반영됐고 그 사이 다른 복원이 끼어들지 않았을 때만
 catch(e){if(rsLive(R))addMsg('e','세션을 복원하지 못했습니다: '+e.message);return false}finally{R.cw.stop();if(R.g===SV.gen&&window.__execId===S.restoreExec)window.__execId=null}}
// ---------- FEM 저장 결과 표시 ----------
function paintFem(){const box=$('femres');if(!box)return;box.innerHTML='';const L=(CH.femCls||[]).filter(c=>!CH.femHide[c.run_id]);box.hidden=!L.length;if(!L.length)return;
 const el=(t,c,x)=>{const e=document.createElement(t);if(c)e.className=c;if(x!==undefined)e.textContent=x;return e};
 for(const c of L){const card=c.card||CH.femCard[c.run_id]||null,d=el('div','femitem '+c.relation);d.dataset.run=c.run_id;d.dataset.rel=c.relation;d.dataset.file=c.file_status;d.dataset.mode=c.calc_mode;d.dataset.produced=c.produced||'';
  d.appendChild(el('div','femhead',c.relation_label+' · '+c.kind_label+' · '+(c.produced==='recomputed'?'재계산 결과(저장 결과가 아님)':'저장된 계산 결과')));
  if(c.relation==='prev_conditions')d.appendChild(el('div','femwarn','현재 조건과 다른, 이전 조건의 결과입니다. 현재 조건의 결과가 아닙니다.'));
  if(c.relation==='prev_geometry')d.appendChild(el('div','femwarn','현재 형상과 다른 이전 형상('+c.cad_version+')의 결과입니다. 현재 형상의 결과가 아닙니다.'));
  if(c.calc_mode==='exploratory')d.appendChild(el('div','femwarn','탐색 계산: 사용자가 확정하지 않은 가정('+((c.assumptions||[]).map(a=>a.key).join(', ')||'없음')+')을 포함합니다. 저장하거나 다시 열어도 확정 결과가 되지 않습니다.'));
  if(c.file_status==='ok'&&card){d.appendChild(el('div','',card.result));d.appendChild(el('div','',card.conditions));d.appendChild(el('div','femnote',card.method))}
  else if(c.file_status==='missing'||c.file_status==='hash_mismatch'||c.file_status==='unreadable'){d.appendChild(el('div','femwarn',c.file_status==='missing'?'결과 파일이 없습니다. 저장 때 요약만 남아 있습니다: '+(c.headline||''):'결과 파일이 저장 때와 달라(또는 읽을 수 없어) 쓰지 않았습니다. 저장 때 요약: '+(c.headline||'')))}
  else if(card){d.appendChild(el('div','',card.result));d.appendChild(el('div','',card.conditions))}
  else d.appendChild(el('div','',c.headline||''));
  const sv=(c.solver||{}),tl=(sv.tools||{});d.appendChild(el('div','femmeta','형상 '+c.cad_version+' · 계산기 '+(sv.method||'')+' '+Object.keys(tl).map(k=>k+' '+tl[k]).join(' ')+(sv.mesh&&sv.mesh.tets?' · 격자 '+sv.mesh.tets+' 사면체':'')+(c.fields?(c.fields.status==='ok'?' · 격자·결과 필드 저장·검증됨(절점 '+c.fields.nodes+' · 사면체 '+c.fields.tets+') · 3D 표시 미연결':c.fields.status==='not_stored'?' · 격자·결과 필드 저장 안 됨(이전 형식)':' · 격자·결과 필드 무결성 실패: 쓰지 않음'):'')+' · 단위 '+Object.keys(c.units||{}).map(k=>k+' '+c.units[k]).join(', ')+' · 검증: '+((c.validation||{}).status||'')+' · 결과 ID '+c.result_id+' · 산출물 '+String(c.sha256||'').slice(0,12)+(c.recomputed_from?' · '+String(c.recomputed_from).slice(0,8)+'에서 재계산':'')));
  const bar=el('div','fembar');
  if(c.can_recompute){const b=el('button','','다시 계산(저장 결과는 그대로 둠)');b.type='button';b.className='femre';b.onclick=()=>femRecompute(c.run_id,b);bar.appendChild(b)}else bar.appendChild(el('span','femnote','현재 형상이 달라 이 조건으로 다시 계산할 수 없습니다. 현재 형상에서 조건을 새로 정해 주세요.'));
  if(c.file_status!=='ok'){const b=el('button','','다시 계산하지 않고 닫기');b.type='button';b.className='femclose';b.onclick=()=>{CH.femHide[c.run_id]=true;paintFem()};bar.appendChild(b)}
  d.appendChild(bar);box.appendChild(d)}}
async function femRecompute(run_id,btn){if(btn)btn.disabled=true;try{const r=await fetch(apiUrl('/api/fem/recompute'),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({run_id,results:CH.fem.results,saved:CH.fem.saved,state:{kind:S.kind,params:P[S.kind],holes:CH.holes,features:CH.features}})});const j=await r.json();if(!r.ok)throw new Error(j.error||('서버 응답 '+r.status));
  CH.fem.results=j.results;CH.femCls=j.classified;for(const c of j.classified)if(c.card)CH.femCard[c.run_id]=c.card;paintFem();addMsg('a','저장된 조건 묶음으로 다시 계산했습니다. 새 결과는 「재계산 결과」로 따로 기록했고 이전 결과는 그대로 둡니다'+(j.pointer.calc_mode==='exploratory'?'(탐색 계산은 다시 계산해도 확정 결과가 되지 않습니다).':'.'));saveSession()}
 catch(e){addMsg('e','다시 계산하지 못했습니다: '+e.message+' (기존 결과는 바뀌지 않았습니다)');if(btn)btn.disabled=false}}
/* 공유 상태 계약(읽기 전용 보기). 이름·의미·갱신 시점은 docs/physics_viewer.md '공유 상태 계약' 절. 화면은 이 값을 읽고, 각자 따로 복사해 두지 않는다. */
function contract(){const d=S.data,sr=selRefId(),sel=selRef();return{
 work:{session:CH.sid,result:(S.noResult?{state:'none'}:(S.data&&S.data.result_ref?{result_id:S.data.result_ref.result_id,run_id:S.data.result_ref.run_id,sha256:S.data.result_ref.sha256,calculated_at:S.data.result_ref.calculated_at,state:S.fromSaved?'restored':'calculated'}:(S.resultMeta||null))),kind:S.kind,target:d?d.target_id:null,cad_version:d?d.version:null,compare_b:{shown:!!(S.kind==='heat'&&S.dataB),prior_conditions:S.bPrior?S.bPrior.diff:null},cond_version:CH.fem.saved?CH.fem.saved.cad_version+':'+JSON.stringify(CH.fem.saved.conditions||{}):null},
 selection:{id:sr||(sel&&(sel.id||sel.type))||null,label:sel?sel.label:null,ref:sr},
 save:{state:SV.state,dirty:SV.dirty,revision:CH.rev,stale:CH.stale},
 compute:{state:RUN.state,error:RUN.err,busy:S.busy},
 results:(CH.femCls||[]).map(c=>({run_id:c.run_id,relation:c.relation,mode:c.calc_mode,file:c.file_status,produced:c.produced,fields:c.fields?c.fields.status:null})),
 view:{look:Object.assign({},VIEWSET),tab:S.tab,clip:Object.assign({},S.clip),compare:!!CH.cmp,cam:V1&&V1.cam?Object.assign({},V1.cam):null,cam_restore:S.camRestore||null,frame:S.frame}}}
function setEngine(full,real,tag){$('engine').textContent=full;$('engmode').dataset.tag=tag||'';$('engmode').textContent=tag||(real===undefined?'확인 불가':real===null?'확인 중':real?'AI 해석':'테스트 모드');$('engmode').title=real===undefined?'AI 모델 연결 상태를 확인하지 못했습니다':real===null?'AI 모델 연결 상태를 확인하고 있습니다':real?'실제 AI 모델이 해석합니다':'규칙 해석 · AI 모델 미호출'}
function holesQ(h){return h.map(x=>x.d+':'+x.x+':'+x.y).join(',')}
function geomQS(h,f){const q=P.heat;return new URLSearchParams({kind:'plate',lx:q.lx,ly:q.ly,thickness:q.thickness,holes:holesQ(h),features:JSON.stringify(f||[])})}
const VIEWSET={look:'default',dmode:'analysis',light:'studio'};
function applyLookSet(v){Object.assign(VIEWSET,v||{});const L=window.LOOKS;if(!L||!V1)return;V1.setLook(Object.assign({id:VIEWSET.look},L.looks[VIEWSET.look]||L.looks.default));V1.setLight(L.lights[VIEWSET.light]||L.lights.studio);V1.setDisplay(VIEWSET.dmode);
 for(const[id,k]of[['lookSel','look'],['dmodeSel','dmode'],['lightSel','light']]){const e=$(id);if(e)e.value=VIEWSET[k]}if(V2){V2.setLook(Object.assign({id:VIEWSET.look},L.looks[VIEWSET.look]||L.looks.default));V2.setLight(L.lights[VIEWSET.light]||L.lights.studio);V2.setDisplay(VIEWSET.dmode)}}
function initLookUi(){window.LOOKS=JSON.parse($('looks').textContent);const L=window.LOOKS;for(const[id,t,k]of[['lookSel','looks','look'],['dmodeSel','displays','dmode'],['lightSel','lights','light']]){const e=$(id);e.innerHTML=Object.entries(L[t]).map(([n,v])=>'<option value="'+n+'">'+v.label+'</option>').join('');e.onchange=()=>{applyLookSet({[k]:e.value});saveSession()}}applyLookSet()}
const JOB={seq:0,cur:null,where:null};
function whereTxt(w){if(!w)return '알 수 없음';const e=w.engine?(' · '+w.engine.name+(w.engine.version?' '+w.engine.version:'')):'';return (w.where==='remote'?'원격 CAD 계산 환경('+(w.host||'?')+')':w.where==='local-process'?'이 PC의 별도 작업 프로세스':'이 PC')+e}
function jobBar(st,txt,retry){const b=$('jobbar');if(!b)return;b.hidden=false;b.dataset.state=st;b.innerHTML='';const t=document.createElement('span');t.textContent=txt;b.appendChild(t);
 if(st==='running'){const c=document.createElement('button');c.textContent='취소';c.onclick=()=>cancelJob();b.appendChild(c)}
 if(retry){const c=document.createElement('button');c.textContent='다시 시도';c.onclick=()=>loadCad();b.appendChild(c)}}
async function cancelJob(){JOB.seq++;const id=JOB.cur;if(id)try{await fetch(apiUrl('/api/cadjob/'+id+'/cancel'),{method:'POST'})}catch(e){}jobBar('canceled','CAD 계산을 취소했습니다. 화면은 마지막 유효 형상 그대로입니다.',true)}
function cadSpec(h,f){const q=P.heat;return{kind:'plate',dims:{lx:q.lx,ly:q.ly,thickness:q.thickness},holes:h,features:f||[],mesh:'standard',step:false}}
async function cadJob(spec,seq){const r=await fetch(apiUrl('/api/cadjob'),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({spec,seq})});const j0=await r.json();if(!r.ok)throw new Error(j0.error||r.status);JOB.cur=j0.id;
 for(;;){if(seq!==JOB.seq){fetch(apiUrl('/api/cadjob/'+j0.id+'/cancel'),{method:'POST'}).catch(()=>{});return null}
  await new Promise(z=>setTimeout(z,120));const rr=await fetch(apiUrl('/api/cadjob/'+j0.id));const s=await rr.json();if(!rr.ok)throw new Error(s.error||rr.status);
  if(seq!==JOB.seq)return null;
  if(s.status==='done')return s.result;if(s.status==='failed')throw new Error(s.error||'CAD 계산 실패');if(s.status==='canceled')return null;
  jobBar('running','CAD 계산 중: '+s.stage+' ('+Math.round(100*s.progress)+'%) · 작업 '+s.id)}}
async function loadCad(){const q=P.heat,qs=geomQS(CH.holes,CH.features);
 try{const seq=++JOB.seq,rj=await cadJob(cadSpec(CH.holes,CH.features),seq);if(!rj)return;const j=rj.mesh;JOB.where=rj.computed_on;const oldRef=S.sel>=100&&S.partRef?S.partRef[S.sel]:null;S.cadMesh=(CH.holes.length||CH.features.length)?j:null;S.cadPrev=null;
  if(S.sel>=20&&S.sel<100&&S.sel-20>CH.holes.length){S.sel=-1;V1.selPart=-1;paintSel();addMsg('a','편집으로 이전에 선택한 구멍 면이 사라졌습니다. 장면에서 구멍 벽을 다시 선택해 주세요.')}
  if((CH.holes.length||CH.features.length)&&(JSON.stringify(CH.prev)!==JSON.stringify(CH.holes)||JSON.stringify(CH.prevF)!==JSON.stringify(CH.features))){const r2=await cadJob(cadSpec(CH.prev,CH.prevF),seq);if(!r2)return;S.cadPrev=r2.mesh}
  rebuild(true);
  if(oldRef){const nid=Object.keys(S.partRef||{}).find(k=>S.partRef[k]===oldRef);if(nid){S.sel=+nid;V1.selPart=+nid;V1.dirty=true}else{S.sel=-1;V1.selPart=-1;addMsg('a','편집 뒤 선택했던 면('+oldRef+')이 사라졌거나 대응을 확신할 수 없습니다. 대상을 다시 선택해 주세요.')}paintSel()}
  paintLegend();jobBar('done','CAD 형상 반영 완료 · 형상 '+j.version+' · 계산 위치 '+whereTxt(JOB.where))}catch(e){jobBar('failed','CAD 계산 실패: '+e.message+' (마지막 유효 형상을 유지합니다)',true);addMsg('e','CAD 메시를 불러오지 못했습니다: '+e.message)}}
function showPrev(){if(!S.cadPrev&&!S.cadMesh){return}const m=new window.PhysMesh();if(S.cadPrev)cadParts(S.cadPrev,m);else{const g=S.data.geometry.size_mm;m.box(0,g.lx,0,g.thickness,0,g.ly,0,0)}V1.setGhost(m.finish(),[0.85,0.45,0.2],0.35)}
function showStep(st){CH.steps=CH.steps||[];if(st.artifact_id&&!CH.steps.some(x=>x.artifact_id===st.artifact_id))CH.steps.push({artifact_id:st.artifact_id,sha256:st.sha256||null});const a=document.createElement('a');a.href=st.url;a.textContent='STEP 파일 받기 (산출물 '+(st.artifact_id||'')+' · sha256 '+st.sha256.slice(0,12)+')';a.download='part.step';const d=addMsg('a','');d.appendChild(a)}
async function applyChat(j){addMsg(j.ok?'a':'e',j.reply,(j.engine.label||'')+(j.engine.fallback?' · '+j.engine.fallback:''));{const en=j.engine||{},sub=!!en.substituted,fail=!!en.failed&&!sub;setEngine(sub?'규칙 응답으로 대체됨(AI 출력을 읽지 못해 규칙이 짚은 동작을 확인 후 실행)':fail?'실제 AI: 이번 응답 실패(결과로 쓰지 않음)':en.mode==='llm'?'실제 AI 해석':'테스트 모드 · AI 모델 미호출',en.mode==='llm'&&!fail,sub?'규칙 응답으로 대체됨':fail?'AI 응답 실패':null)}CH.pending=j.pending||null;if(!j.ok)return;if(j.change_record){CH.hist.push(j.change_record);if(CH.hist.length>5)CH.hist.shift()}if(j.holes!==undefined)CH.holes=j.holes||[];if(j.prev_holes!==undefined)CH.prev=j.prev_holes||[];if(j.features!==undefined)CH.features=j.features||[];if(j.prev_features!==undefined)CH.prevF=j.prev_features||[];
 if(j.step){showStep(j.step)}
 if(j.kind!==S.kind){P[j.kind]=Object.assign({},P[j.kind],j.params);CH.src[j.kind]=j.sources;await setKind(j.kind)}
 else if(j.payload){commitConditions(j.params,'chat',{noRecalc:true});CH.src[S.kind]=j.sources;fillConditions();applyData(j.payload)}
 else{CH.src[S.kind]=j.sources||CH.src[S.kind];if(j.evidence){S.data.evidence=j.evidence;paintEvidence()}}
 const u=j.ui||{};if(u.fem_state){CH.fem={saved:u.fem_state.fem_saved||null,pending:u.fem_state.fem_pending||null,results:u.fem_state.fem_results||[]};if(u.fem&&u.fem.session_record&&CH.fem.results[0])CH.femCard[CH.fem.results[0].run_id]=u.fem;CH.femCls=u.fem_results||[];paintFem()}if(u.compare_geometry)CH.cmp=true;if(u.geometry_changed)CH.cmp=false;if(u.look)applyLookSet(u.look);if(S.kind==='heat'&&(u.geometry_changed||((CH.holes.length||CH.features.length)&&!S.cadMesh)))await loadCad();if(u.compare_geometry)showPrev();if(u.graphs)$('graphsBox').open=true;
 if(u.b_material){S.B.material=u.b_material;$('bmat').value=u.b_material}
 if(u.view){if(S.kind==='heat'&&u.view==='compare'&&!S.dataB){setTab('compare');await loadB()}else setTab(u.view)}
 if((u.asks||[]).length){S.marker=true;rebuild(true);if(S.kind==='beam'&&S.data.results.deflection)S.probe=S.data.results.deflection.max_at_x_mm;paintGraphs()}
 if(S.data&&S.sel>=0)paintSel();   // 편집 응답으로 구멍 값이 바뀌면 선택 정보 줄도 확정된 값으로 다시 그린다(이전 값이 남지 않게)
 if(MSG.follow)stickMsgs();saveSession()}
function updateLoadTag(){const e=$('loadtag');if(!e)return;const lp=S.kind==='beam'&&S.data&&V1&&V1.ok?S.data.geometry.parts.find(q=>q&&q.kind==='load'):null;if(!lp){e.hidden=true;return}
 const m=V1.vp(),x=lp.at_mm,y=75+8+(S.loadDy||0),z=0,cx=m[0]*x+m[4]*y+m[8]*z+m[12],cy=m[1]*x+m[5]*y+m[9]*z+m[13],cw=m[3]*x+m[7]*y+m[11]*z+m[15];if(!(cw>0)){e.hidden=true;return}
 const W=V1.cv.clientWidth,H=V1.cv.clientHeight;e.hidden=false;e.textContent='↓ '+fmt(lp.magnitude_N,6)+' N';e.style.left=Math.round((cx/cw+1)/2*W)+'px';e.style.top=Math.round((1-cy/cw)/2*H)+'px'}
function tagLoop(){try{updateLoadTag()}catch(e){}requestAnimationFrame(tagLoop)}
// ---------- 부위 대화: 선택한 부위 옆의 작은 대화상자(새 상시 패널이 아님). 말은 기존 대화 경로(send)로 처리하고 긴 설명은 오른쪽 대화 기록에 남는다 ----------
const PD={sid:'w'+Math.random().toString(36).slice(2,10),restored:false,el:null,draft:'',open:false,at:null,hov:-1};
function pdName(){const r=selRef();return r?(r.label||r.type):''}
function pdBuild(){if(PD.el)return PD.el;const e=document.createElement('div');e.id='pdlg';e.setAttribute('role','dialog');e.setAttribute('aria-label','선택한 부위에게 말하기');e.hidden=true;
 e.innerHTML='<div class="pdh"><b id="pdn"></b><span id="pds" class="pds"></span><button type="button" id="pdx" aria-label="부위 대화 닫기(Esc)">×</button></div><div id="pdr" class="pdr" aria-live="polite"></div><form id="pdf"><input id="pdin" maxlength="500" autocomplete="off" placeholder="" aria-label="선택한 부위에게 말하기"><button type="submit" id="pdgo">보내기</button></form><div id="pdhelp" class="pdhelp"></div>';
 $('vp').appendChild(e);PD.el=e;$('pdx').onclick=()=>pdHide();$('pdf').onsubmit=ev=>{ev.preventDefault();const v=$('pdin').value.trim();if(!v||!selRef())return;if(window.__sendGate&&window.__sendGate(v)){pdSay('지금은 보낼 수 없습니다. 입력한 내용은 그대로 둡니다.',true);return}if($('chatsend').disabled){pdSay('앞선 요청을 처리하는 중입니다. 끝나면 다시 보내 주세요(입력한 내용은 그대로 둡니다).',true);return}PD.draft='';$('pdin').value='';pdSay('보내는 중… 대상: '+pdName());send(v)};
 $('pdin').oninput=()=>{PD.draft=$('pdin').value};$('pdin').onkeydown=ev=>{if(ev.key==='Escape'){ev.stopPropagation();pdHide()}};e.addEventListener('pointerdown',ev=>ev.stopPropagation());return e}
const PDHINT={load:{ph:'예: 800N으로 / x=150mm로',help:'하중: 힘(N)과 위치(mm)를 바꿀 수 있습니다'},
 support:{ph:'예: 이 지지점은 무슨 역할이야?',help:'지지점: 현재 단순지지만 지원합니다(위치·형식 변경은 아직 안 됩니다)'},
 hole:{ph:'예: 지름 14mm / 중심 x=40, y=30',help:'구멍: 지름과 중심 좌표(mm)를 바꿀 수 있습니다'},
 body:{ph:'예: 높이 40mm / 알루미늄으로',help:'부품: 치수·재질을 바꾸거나 설명을 물을 수 있습니다'},
 feature:{ph:'예: 반지름을 3mm로',help:'CAD 연산: 반지름·거리를 바꿀 수 있습니다'},
 face:{ph:'예: 이 면은 무엇인가요?',help:'CAD 면: 지금은 설명만 물을 수 있습니다'},
 edge:{ph:'예: 가장자리를 30도로',help:'가장자리: 고정 온도를 바꿀 수 있습니다'},
 point:{ph:'예: 왜 이 위치가 늦게 식나요?',help:'위치 값: 이유를 물을 수 있습니다'},
 plate:{ph:'예: 알루미늄으로 / 판 크기 120mm',help:'판 전체: 재질·크기를 바꿀 수 있습니다'}};
function pdHint(){const r=selRef();return r?(PDHINT[r.type]||PDHINT.plate):null}
const PDSCOPE={whole:'판 전체',part:'선택 부위'};   // A가 응답에 scope_label을 주면 그것을 우선 사용한다(서버 계약 필드). 없으면 scope(whole|part)로 표시
function pdScopeText(j){if(!j||!j.ok)return '';return j.scope_label||PDSCOPE[j.scope]||''}
function pdSync(){if(!PD.el)return;$('pdn').textContent=pdName();{const h=pdHint();if(h){$('pdin').placeholder=h.ph;$('pdhelp').textContent=h.help}}const o=PD.own,rid=selRefId(),mine=!!(o&&(o.id?o.id===rid:(!rid&&o.name&&o.name===pdName()))),r=$('pdr');$('pds').textContent=mine&&o.scope?'적용 범위: '+o.scope:mine&&o.bad?'적용 범위: 적용 안 됨(거절된 요청)':'적용 범위: '+pdLastScope();
 if(mine&&o.text){const t=String(o.text);r.textContent=t.length>140?t.slice(0,140)+'… (전체는 오른쪽 대화 기록)':t;r.className='pdr'+(o.bad?' bad':'')}else{r.textContent='';r.className='pdr'}}
function pdLastScope(){if(!PD.restored)return '답변 후 표시';const h=CH.hist.length?CH.hist[CH.hist.length-1]:null;return h&&h.applies_to?h.applies_to+' (마지막으로 확정된 실행)':'기록 없음(저장본에 정보가 없습니다)'}
function pdSay(t,bad,own){PD.own=Object.assign({id:selRefId(),name:pdName()},own||{},{text:t,bad:!!bad});pdSync()}   // 답변은 보낸 대상에 묶어 두고, 다른 부위가 선택돼 있으면 그 상자에는 보이지 않는다(오른쪽 대화 기록에는 대상 이름과 함께 남는다)
function pdPlace(){const e=PD.el,vp=$('vp').getBoundingClientRect();if(vp.width<=600){e.style.left='';e.style.top='';e.classList.add('pdb');return}e.classList.remove('pdb');const w=e.offsetWidth||260,h=e.offsetHeight||110,a=PD.at||{x:vp.width/2,y:vp.height/2};e.style.left=Math.max(6,Math.min(vp.width-w-6,a.x+16))+'px';e.style.top=Math.max(6,Math.min(vp.height-h-6,a.y+16))+'px'}
function pdShow(at){if(!selRef()||!S.data)return pdHide(true);pdBuild();if(at)PD.at=at;$('pdin').value=PD.draft;PD.el.hidden=false;PD.open=true;pdSync();pdPlace()}
function pdHover(hit){if(!V1||S.sel>=0)return;const p=hit&&hit.part!==90&&hit.part>=1?hit.part:-1;if(p===PD.hov)return;PD.hov=p;V1.selPart=p;V1.dirty=true}   // 선택이 없을 때만 가볍게 강조(이름은 기존 말풍선)
function pdHide(noSave){if(!PD.el)return;if(!noSave)PD.draft=$('pdin').value;PD.el.hidden=true;PD.open=false}   // 닫아도 초안·대화·진행 중 작업은 그대로
function boot(){window.MATS=JSON.parse($('mats').textContent);{const m=$('msgs');m.addEventListener('scroll',()=>{MSG.follow=m.scrollHeight-m.scrollTop-m.clientHeight<48;if(MSG.follow)$('newmsg').hidden=true});$('newmsg').onclick=stickMsgs}V1=new window.PhysViewer($('cv'),{onPick,onHover,measure:true});initLookUi();window.__phys={PD,onPick,selRef,restoreSession,sharedMax,commitConditions,S,get V1(){return V1},get V2(){return V2},solveMs:()=>lastSolveMs,VIEWSET,applyLookSet,CH,JOB,loadCad,setKind,cancelJob,saveSession,paintFem,femRecompute,RUN,SV,contract};
 if(!V1.ok){$('nogl').hidden=false;return}tagLoop();$('glinfo').textContent=V1.glInfo();
 for(const b of document.querySelectorAll('#cases button'))b.onclick=()=>{SV.nav++;setKind(b.dataset.kind)};
 addEventListener('keydown',ev=>{if(ev.key==='Escape'){if(PD.open){pdHide();return}if(S.sel>=0&&S.data)clearSel()}});$('camSel').onchange=()=>V1.preset($('camSel').value);
 $('play').onclick=()=>play(!S.playing);$('seek').oninput=()=>{play(false);setFrame(+$('seek').value)};$('speed').onchange=()=>{S.speed=$('speed').value==='fit'?'fit':+$('speed').value;paintRate()};
 $('clipon').onchange=()=>{S.clip.on=$('clipon').checked;syncClip()};$('axis').onchange=()=>{S.clip.axis=+$('axis').value;syncClip()};$('cpos').oninput=()=>{S.clip.pos=+$('cpos').value;syncClip()};$('cflip').onchange=()=>{S.clip.flip=$('cflip').checked;syncClip()};
 $('shadow').onchange=()=>{S.shadow=$('shadow').checked;V1.shadow=S.shadow;V1.dirty=true;if(V2){V2.shadow=S.shadow;V2.dirty=true}};$('edges').onchange=()=>{S.edges=$('edges').checked;V1.edges=S.edges;V1.dirty=true;if(V2){V2.edges=S.edges;V2.dirty=true}};
 $('scale').oninput=()=>{S.auto=false;S.scale=Math.round(Math.exp(+$('scale').value));rebuild(true)};$('scaleauto').onclick=()=>{S.auto=true;rebuild(true)};$('scale1').onclick=()=>{S.auto=false;S.scale=1;$('scale').value=0;rebuild(true)};
 $('explode').oninput=()=>{S.explode=+$('explode').value;rebuild(true)};$('t01').oninput=()=>{S.t01=+$('t01').value;rebuild(true)};$('beamplayb').onclick=playBeam;
 $('bmat').onchange=()=>{S.B.material=$('bmat').value;loadB()};$('bmat').innerHTML=Object.entries(window.MATS).map(([k,v])=>'<option value="'+k+'"'+(k==='aluminum'?' selected':'')+'>'+v.label+'</option>').join('');
 $('shot').onclick=()=>{const a=document.createElement('a');a.href=V1.shot();a.download='physics_view.png';a.click()};
 addEventListener('resize',()=>{V1.dirty=true;V2&&(V2.dirty=true)});
 $('chatform').onsubmit=ev=>{ev.preventDefault();send($('chatin').value)};$('chatin').onkeydown=ev=>{if(ev.key==='Enter'&&!ev.shiftKey&&!ev.isComposing){ev.preventDefault();$('chatform').requestSubmit()}};setEngine('AI 연결 확인 중',null);fetch(apiUrl('/api/info')).then(r=>{if(API_BASE&&!r.ok)throw new Error('info '+r.status);return r.json()}).then(j=>{if(j.llm_provider)setEngine('실제 AI: '+j.llm_provider,true);else setEngine('테스트 모드 · AI 모델 미호출',false);$('ri_sha').textContent=String(j.sha||j.git_sha||j.code_sha||j.commit||'확인 불가').slice(0,12);$('ri_start').textContent=j.started_utc||j.started_at||j.started||'';window.__conn='ok';const ss=String(CFG.screen_sha||'확인 불가'),vs=String(j.code_sha||j.sha||j.git_sha||'확인 불가');$('ri_screen').textContent=ss.slice(0,12);$('ri_cmp').textContent=ss==='확인 불가'||vs==='확인 불가'?'':(ss===vs?'(서버와 같음)':'(서버와 다름)')}).catch(()=>{setEngine('AI 연결 확인 불가');$('ri_sha').textContent='확인 불가';$('ri_screen').textContent=String(CFG.screen_sha||'확인 불가').slice(0,12);connLost()});
 addMsg('a','말로 조건을 바꾸거나 질문하세요. 3D에서 대상을 클릭하면 그 대상에 대해 말할 수 있고, 숫자는 항상 계산 결과에서 가져옵니다.');
 const sid=new URLSearchParams(location.search).get('session');if(sid){addMsg('a','');$('msgs').innerHTML='';restoreSession(sid)}else{const q=new URLSearchParams(location.search);if(q.get('project')&&q.get('result'))setKind('beam',{none:true,lead:'Studio에서 가져올 보를 위에서 확인하는 중입니다. 열기·확인만으로는 계산하지 않습니다.',first:true,why:'계산은 조건을 확인한 뒤 "계산"을 눌렀을 때만 합니다.'});else if(!window.__genEntry&&!new URLSearchParams(location.search).get('target'))setKind('beam')}}
addEventListener('DOMContentLoaded',boot);
})();
"""
