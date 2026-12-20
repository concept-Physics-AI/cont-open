"""Physics 새 본문(U2) 화면 층: 대상 트리 · 결과 이력 · 전후 비교 · Studio 복귀.

계산·저장·서버 호출은 하지 않는다. 기존 상태(window.__phys.S)와 기존 선택·전환 재생 기능만 쓴다.
- 대상 트리: 지금 열린 대상(보/판)과 그 부품(지지·하중 등)을 보여 주고, 누르면 3D에서 같은 부품을 선택한다(기존 onPick).
- 결과 이력: 현재 계산과 직전 계산의 수치를 나란히 보여 준다. 두 값은 서버 계산 결과이며 이 화면이 만든 숫자가 아니다.
- 전후 비교: 직전 계산이 있을 때만 켜진다. '전환 재생'은 기존 beamplay 버튼과 같다.
- Studio 복귀: 주소의 ?project= 가 있으면 같은 프로젝트의 Studio로 돌아가는 링크를 둔다(자동 이동 없음).
"""

TREE_JS = r"""
(function(){'use strict';
const $=id=>document.getElementById(id);
const esc=s=>String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const P=()=>window.__phys;
const q=new URLSearchParams(location.search),PJ=q.get('project'),SES=q.get('session');
const FAB={on:q.get('from')==='fab'&&!!q.get('fab_block'),block:q.get('fab_block')||'',base:Number(q.get('fab_base')),load:Number(q.get('fab_load')),ret:(function(){const r=q.get('ret')||'/fab/';return /^\/[A-Za-z0-9_\-\/.]*$/.test(r)&&r.indexOf('//')<0?r:'/fab/'})()};
function loadNow(){const d=P()&&P().S&&P().S.data;return loadOf(d)}
function condSha(){const d=P()&&P().S&&P().S.data;return d&&d.results&&d.results.deflection&&d.results.deflection.fingerprint||''}   // 계산 입력 지문(FAB이 같은 입력으로 다시 계산해 대조한다)
function fabHref(){const u=new URLSearchParams();if(PJ)u.set('project',PJ);u.set('block',FAB.block);u.set('from','physics');u.set('base',String(FAB.base));u.set('load',String(loadNow()));u.set('fp',condSha());const rid=P()&&P().S&&P().S.data&&P().S.data.result_ref&&P().S.data.result_ref.result_id;if(rid)u.set('result',rid);return FAB.ret+'?'+u.toString()}
let fabStarted=false;
async function fabStart(){if(fabStarted||!FAB.on||SES)return;const A=P();if(!A||!A.S||!A.S.data||A.S.kind!=='beam')return;fabStarted=true;{const t=$('railtoggle');if(t&&t.getAttribute('aria-pressed')!=='true')t.click()}   // FAB에서 왔으면 돌아가는 길이 있는 조건 창을 연다
 const setLoad=v=>{const e=$('c_load_n');if(!e)return false;e.value=String(v);const r=$('r_load_n');if(r)r.value=String(v);A.commitConditions({load_n:Number(v)},'panel');return true};   /* FAB이 가져온 값은 사용자 입력 초안이 아니라 프로그램의 적용이다 */
 const wait=async(fn)=>{for(let i=0;i<300;i++){if(fn())return true;await new Promise(r=>setTimeout(r,100))}return false};
 if(FAB.base>0&&loadOf(A.S.data)!==FAB.base){setLoad(FAB.base);await wait(()=>loadOf(A.S.data)===FAB.base)}
 if(FAB.load>0&&loadOf(A.S.data)!==FAB.load){setLoad(FAB.load);await wait(()=>loadOf(A.S.data)===FAB.load)}
 last='';paint()}
const KIND={beam:'보 3D 해석',heat:'열판 해석'};
const PARTK={beam:'보',support:'지지',load:'하중',plate:'판'};
function box(){let b=$('ptree');if(b)return b;const rb=$('lefttree')||$('railbody');if(!rb)return null;
 b=document.createElement('section');b.className='card';b.id='ptree';b.setAttribute('aria-label','대상 트리와 결과 비교');
 rb.insertBefore(b,rb.firstChild);return b}
function fmt(v,n){return typeof v==='number'&&isFinite(v)?String(Math.round(v*Math.pow(10,n))/Math.pow(10,n)):'—'}
function loadOf(d){const p=d&&d.geometry&&d.geometry.parts?d.geometry.parts.find(x=>x&&x.kind==='load'):null;return p?p.magnitude_N:null}
function maxOf(d){return d&&d.results&&d.results.deflection?d.results.deflection.max_mm:null}
function sig(){const S=P()&&P().S;if(!S||!S.data)return'none';return[S.kind,S.sel,maxOf(S.data),loadOf(S.data),S.prev?maxOf(S.prev)+'/'+loadOf(S.prev):'-',S.data.geometry&&S.data.geometry.parts?S.data.geometry.parts.length:0,S.fromSaved?1:0].join('|')}
function pick(i){const A=P();if(!A||!A.S||!A.S.data)return;const g=A.S.data.geometry,L=g&&g.size_mm?g.size_mm.length:0;A.onPick({part:i,p:[L/2,0,0]})}
function paint(){const b=box(),A=P();if(!b||!A||!A.S)return;const S=A.S,d=S.data;if(d)fabStart();
 let h='<h2>대상 트리 <span class="note">'+(PJ?'프로젝트 '+esc(PJ):'프로젝트 연결 없음')+'</span></h2>';
 if(!d){h+='<p class="note">열린 대상이 없습니다. 위의 사례에서 고르거나 Studio에서 보를 열어 주세요.</p>';b.innerHTML=h;return}
 const parts=(d.geometry&&d.geometry.parts)||[];
 h+='<ul class="tree" role="tree" style="list-style:none;margin:0;padding:0">';
 h+='<li role="treeitem" aria-expanded="true"><b>'+esc(KIND[S.kind]||S.kind)+'</b>'+(d.geometry&&d.geometry.size_mm?' <span class="note">길이 '+fmt(d.geometry.size_mm.length,1)+' mm</span>':'')+'<ul role="group" style="list-style:none;margin:2px 0 0;padding-left:12px">';
 parts.forEach((p,i)=>{if(!p||i===0&&parts.length===1)return;const on=S.sel===i;
  h+='<li role="none"><button type="button" role="treeitem" data-part="'+i+'" aria-selected="'+on+'" style="min-height:32px;width:100%;text-align:left;'+(on?'font-weight:700;background:#e4f1f2;':'')+'">'+esc((PARTK[p.kind]||p.kind||'부품')+' · '+(p.label||p.id||('부품 '+i)))+'</button></li>'});
 h+='</ul></li></ul>';
 const cur={m:maxOf(d),n:loadOf(d)},prv=S.prev&&S.kind==='beam'?{m:maxOf(S.prev),n:loadOf(S.prev)}:null;
 h+='<h3 style="margin:10px 0 4px;font-size:13px">결과 이력 · 전후 비교 <span class="tag">계산 결과</span></h3>';
 if(S.kind!=='beam'){h+='<p class="note">전후 비교는 보 3D 해석에서 쓸 수 있습니다. 이 해석에서는 연결 전입니다.</p>'}
 else if(!prv){h+='<p class="note">현재 결과만 있습니다. 하중 등 조건을 바꿔 다시 계산하면 이전 결과와 나란히 비교합니다.</p><div>현재 · 최대 처짐 <b>'+fmt(cur.m,4)+' mm</b> · 하중 '+fmt(cur.n,1)+' N</div>'}
 else{const dm=(typeof cur.m==='number'&&typeof prv.m==='number')?cur.m-prv.m:null;
  h+='<table style="width:100%;border-collapse:collapse;font-size:13px"><tr><th></th><th>하중 (N)</th><th>최대 처짐 (mm)</th></tr>'
   +'<tr><td>이전</td><td>'+fmt(prv.n,1)+'</td><td>'+fmt(prv.m,4)+'</td></tr><tr><td><b>현재</b></td><td><b>'+fmt(cur.n,1)+'</b></td><td><b>'+fmt(cur.m,4)+'</b></td></tr>'
   +'<tr><td>차이</td><td>'+(typeof cur.n==='number'&&typeof prv.n==='number'?fmt(cur.n-prv.n,1):'—')+'</td><td>'+(dm==null?'—':(dm>=0?'+':'')+fmt(dm,4))+'</td></tr></table>'
   +'<div class="row" style="margin-top:6px"><button type="button" id="ptplay">이전→현재 전환 재생</button></div>'}
 h+='<p class="note" style="margin-top:8px">3D 변형은 <b>계산 기반 결과</b>이며 실제 CAD 파일이 아닙니다. 부품 도해는 설명용 시각화입니다.</p>';
 if(FAB.on){const ch=(typeof FAB.base==='number'&&FAB.base>0&&loadOf(d)!==FAB.base);h+='<div id="pt_fabbox" style="margin:10px 0 0;padding:8px;border:1px solid #397F83;border-radius:10px"><b>FAB에서 가져온 대상</b> <span class="note">블록 '+esc(FAB.block)+' · 시작 하중 '+fmt(FAB.base,1)+' N</span><div class="note">조건을 바꿔 계산한 뒤 돌아가면 FAB이 같은 블록에 변경안으로 받습니다. 적용·거절은 FAB에서 합니다.</div><a id="pt_fab" href="'+fabHref()+'">FAB으로 돌아가기 ('+(ch?'하중 '+fmt(loadOf(d),1)+' N 결과 참조 전달':'아직 바뀐 조건 없음')+')</a></div>'}
 if(PJ)h+='<p style="margin:8px 0 0"><a id="pt_back" href="/studio?project='+encodeURIComponent(PJ)+'">Studio로 돌아가기</a> <span class="note">같은 프로젝트의 대화로 이동합니다</span></p>';
 b.innerHTML=h;
 for(const bt of b.querySelectorAll('button[data-part]'))bt.onclick=()=>pick(Number(bt.dataset.part));
 {const mg=$('mainGrid'),tt=$('treetoggle');if(FAB.on&&mg&&!mg.dataset.tree){mg.dataset.tree='open';if(tt)tt.setAttribute('aria-expanded','true')}}   // FAB에서 온 대상과 돌아가기는 트리에 있어, 그 경우에만 트리를 연다
 {const fa=$('pt_fab');if(fa)fa.addEventListener('click',()=>{fa.setAttribute('href',fabHref())},true)}   // 누르는 순간의 하중·결과 지문으로 돌아간다(그리기 직전 값이 아니라)
 const pl=$('ptplay');if(pl)pl.onclick=()=>{const o=$('beamplayb');if(o)o.click()}}
let last='';
function tick(){const s=sig();if(s!==last){last=s;paint()}}
document.addEventListener('DOMContentLoaded',()=>{paint();setInterval(tick,500)});
window.__physTree={paint,pick};
})();
"""
