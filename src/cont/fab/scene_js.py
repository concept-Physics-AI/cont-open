"""FAB 새 본문(U3) 첫 묶음: 원본 자산 목록 · 큰 배치 장면 · 속성 영역.

- 원본 자산(탐색에서 온 참조 이미지)과 배치된 블록을 구분해 보인다. 목록에서 자산을 고르면 큰 장면에 '배치 미리보기'가 뜨고,
  [적용]을 눌러야 작업 화면에 놓이며 [취소]하면 아무것도 바뀌지 않는다. 드래그 없이 버튼만으로 된다.
- 속성 영역은 고른 블록의 종류·크기·순서·고정 상태·프로젝트 참조를 보이고 크기·순서·삭제를 버튼으로 바꾼다.
- 저장·다시 열기는 기존 작업 파일(cont-fab-workspace@1)을 그대로 쓴다. 새 서버·큐·저장소는 없다.
- 참조 이미지는 GPT가 만든 이미지이며 ConT 계산 결과가 아니다. 배치는 화면 구성이며 물리 계산을 하지 않는다.
"""
from __future__ import annotations

SCENE_CSS = """
.sc{display:grid;grid-template-columns:240px minmax(0,1fr) 280px;gap:16px;align-items:start;margin:0 0 16px}
.sc>section,.sc>aside{background:#fff;border:1px solid #E2E7E7;border-radius:16px;padding:14px;min-width:0}.sc h2{margin-top:0}
.sc .src{display:flex;flex-direction:column;gap:6px;max-height:420px;overflow:auto}
.sc .src button{display:flex;gap:8px;align-items:center;text-align:left;border:1px solid #E2E7E7;border-radius:12px;background:#fff;padding:6px 8px;min-height:48px}
.sc .src button[aria-pressed=true]{border-color:#397F83;background:#E4F0F0}.sc .src img{width:40px;height:40px;border-radius:8px;object-fit:cover;flex:none;background:#EEF2F2}
.sc .stage{min-height:300px;border:1px dashed #C9D2D2;border-radius:14px;background:#F3F5F5;display:flex;align-items:center;justify-content:center;padding:12px;text-align:center;color:#596674}
.sc .stage img{max-width:100%;max-height:360px;border-radius:10px}.sc .stage[data-mode=preview]{border-style:solid;border-color:#397F83}
.sc .acts{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}.sc .acts button{height:44px;padding:0 18px;border-radius:10px;border:1px solid #182C40;background:#fff}
.sc .acts .pri{background:#397F83;border-color:#397F83;color:#fff;font-weight:600}.sc .acts button[disabled]{opacity:.5;cursor:not-allowed}
.sc dl{display:grid;grid-template-columns:auto 1fr;gap:4px 10px;font-size:13.5px;margin:6px 0}.sc dt{color:#596674}.sc dd{margin:0;overflow-wrap:anywhere}
.sc .pbtn{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}.sc .pbtn button{height:40px;padding:0 12px;border-radius:10px;border:1px solid #182C40;background:#fff}
.blk.sel{outline:2px solid #397F83}
@media (max-width:1100px){.sc{grid-template-columns:1fr}}
"""

SCENE_HTML = """<div class="sc" id="fscene" aria-label="배치 장면">
<section aria-labelledby="sc-h1"><h2 id="sc-h1">원본 자산 <small class="sm" id="sc-n"></small></h2><div class="src" id="sc-src" role="list"></div></section>
<section aria-labelledby="sc-h2"><h2 id="sc-h2">배치 장면</h2><div class="stage" id="sc-stage" data-mode="empty" role="img" aria-label="배치 미리보기"></div>
<div class="acts"><button type="button" id="sc-apply" class="pri" disabled>적용</button><button type="button" id="sc-cancel" disabled>취소</button><span class="sm" id="sc-msg" role="status"></span></div>
<p class="sm">참조 이미지는 GPT가 만든 이미지이며 ConT 계산 결과가 아닙니다. 배치는 화면 구성이고 물리 계산을 하지 않습니다.</p></section>
<aside aria-labelledby="sc-h3"><h2 id="sc-h3">속성</h2><div id="sc-prop"></div></aside></div>
"""

SCENE_JS = r"""
(function(){
var W=window.__ws;if(!W)return;try{W.physicsApi=String(JSON.parse(document.getElementById('ws-data').textContent).physics_api||'')}catch(e){}
var $=function(s){return document.querySelector(s)};
function esc(t){return String(t==null?'':t).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}
var pick='',sel='';
function pj(){try{return new URLSearchParams(location.search).get('project')||sessionStorage.getItem('cont.project')||''}catch(e){return ''}}
function assets(){return W.assets().filter(function(a){return a.kind==='phenomenon'||a.kind==='explore_field'})}
function placedCount(id){return W.state().blocks.filter(function(b){return b.kind==='asset'&&b.ref===id}).length}
function drawSrc(){var L=assets();$('#sc-n').textContent=L.length?L.length+'개':'';
 $('#sc-src').innerHTML=L.length?L.map(function(a){return '<button type="button" role="listitem" data-sc-pick="'+esc(a.id)+'" aria-pressed="'+(pick===a.id)+'">'+(a.img?'<img src="'+a.img+'" alt="">':'<img alt="">')+'<span>'+esc(a.title)+'<small class="sm"> · 놓은 수 '+placedCount(a.id)+'</small></span></button>'}).join(''):'<p class="sm">등록된 원본 자산이 없습니다. 탐색 화면에서 자산 폴더를 확인하세요.</p>'}
function drawStage(){var st=$('#sc-stage'),a=pick&&W.assets().filter(function(x){return x.id===pick})[0];
 if(!a){st.dataset.mode='empty';st.innerHTML='왼쪽 목록에서 원본 자산을 고르면 여기에 배치 미리보기가 뜹니다.'}
 else{st.dataset.mode='preview';st.innerHTML=(a.img?'<img src="'+a.img+'" alt="'+esc(a.title)+' 배치 미리보기">':'<span>'+esc(a.title)+' (이미지 파일 없음)</span>')}
 $('#sc-apply').disabled=!a;$('#sc-cancel').disabled=!a}
function drawProp(){var b=W.state().blocks.filter(function(x){return x.id===sel})[0],P=$('#sc-prop');
 if(!b){P.innerHTML='<p class="sm">작업 화면의 블록을 누르면 속성이 여기에 나옵니다. 지금은 고른 블록이 없습니다.</p>';return}
 var kind=b.kind==='asset'?'배치된 참조 이미지(원본 자산에서 놓음)':'배치된 FAB 결과(고정 버전)';
 var pin=b.kind==='item'?((b.pin&&b.pin.fp)?('지문 '+esc(b.pin.fp)):'지문 없음'):'해당 없음(이미지)';
 var p=pj();
 P.innerHTML='<dl><dt>이름</dt><dd>'+esc(b.title||b.ref)+'</dd><dt>종류</dt><dd data-k="kind">'+kind+'</dd><dt>크기</dt><dd data-k="size">'+esc(b.size)+'</dd><dt>순서</dt><dd data-k="order">'+(Number(b.order)+1)+'</dd><dt>고정</dt><dd>'+pin+'</dd><dt>프로젝트</dt><dd data-k="pj">'+(p?esc(p):'열린 프로젝트 없음')+'</dd></dl>'
 +'<div class="pbtn"><button type="button" data-pp="size:S">작게</button><button type="button" data-pp="size:M">보통</button><button type="button" data-pp="size:L">크게</button><button type="button" data-pp="mv:-1">앞으로</button><button type="button" data-pp="mv:1">뒤로</button><button type="button" data-pp="rm">장면에서 빼기</button></div>'
 +reviewHtml(b)
 +(p?'<p class="sm"><a id="sc-studio" href="/studio?project='+encodeURIComponent(p)+'">Studio로 돌아가기</a></p>':'')
 +'<p class="sm">원본 자산은 그대로 남고, 장면에서 빼도 원본은 지워지지 않습니다.</p>'}
var REQ={};
function reviewHtml(b){var r=b.review||{},cur=(b.params&&b.params.load_n)||1000,q=REQ[b.id]||null,h='<h3 class="sm" style="margin:12px 0 4px">물리 검토 — 보 처짐</h3>';
 h+='<p class="sm">이 블록을 하중이 걸리는 보로 보고 처짐을 확인합니다. 이미지는 실제 부품 모델이 아니며, 포트·방향·단위 연결은 아직 없습니다(단위는 N·mm 고정).</p>';
 h+='<label class="sm" for="rv-cur">현재 하중 (N)</label><input id="rv-cur" type="number" min="1" step="any" value="'+esc(cur)+'" disabled style="width:100%;height:40px">';
 h+='<label class="sm" for="rv-new">변경안 하중 (N)</label><input id="rv-new" type="number" min="1" step="any" value="'+esc(q?q.to:(Number(cur)*2))+'" style="width:100%;height:40px">';
 h+='<div class="pbtn"><button type="button" id="rv-ask">물리 검토 요청</button></div><p class="sm" id="rv-msg" role="status">'+esc(REQ.msg||'')+'</p>';
 if(q&&q.ok){h+='<table class="sm" id="rv-res" style="width:100%"><tr><th></th><th>하중 (N)</th><th>최대 처짐 (mm)</th></tr><tr><td>현재</td><td>'+esc(q.from)+'</td><td>'+esc(q.fromMax)+'</td></tr><tr><td>변경안</td><td>'+esc(q.to)+'</td><td>'+esc(q.toMax)+'</td></tr></table>'
  +'<p class="sm">결과 참조: 계산 지문 '+esc(q.fp0)+' → '+esc(q.fp1)+' (Physics 보 계산, 이 화면에서 만든 값이 아님)</p>'
  +'<ul class="ctxl" id="rv-cs"><li>하중 '+esc(q.from)+' N → '+esc(q.to)+' N</li></ul><div class="pbtn"><button type="button" id="rv-apply" class="pri">변경안 적용</button><button type="button" id="rv-reject">거절</button></div>'}
 if(r.state)h+='<p class="sm" id="rv-state" data-state="'+esc(r.state)+'">지난 검토: '+(r.state==='applied'?'적용함':'거절함')+' · 하중 '+esc(r.from)+' → '+esc(r.to)+' N · 지문 '+esc(r.fp1)+'</p>';
 return h}
function beam(n){var base=(window.__ws.physicsApi||'/physics-api');return fetch(base+'/api/beam?load_n='+encodeURIComponent(n),{cache:'no-store'}).then(function(r){return r.json().then(function(j){if(!r.ok)throw new Error(j.error||'계산하지 못했습니다');return j})})}
function ask(){var b=W.state().blocks.filter(function(x){return x.id===sel})[0];if(!b)return;var cur=Number((b.params&&b.params.load_n)||1000),to=Number($('#rv-new').value);
 if(!(to>0)){REQ.msg='변경안 하중은 0보다 커야 합니다.';drawProp();return}
 REQ.msg='Physics 보 계산을 요청하는 중…';drawProp();
 Promise.all([beam(cur),beam(to)]).then(function(a){REQ[b.id]={ok:true,from:cur,to:to,fromMax:Number(a[0].results.deflection.max_mm.toFixed(4)),toMax:Number(a[1].results.deflection.max_mm.toFixed(4)),fp0:a[0].results.deflection.fingerprint,fp1:a[1].results.deflection.fingerprint};REQ.msg='검토 결과가 왔습니다. 변경안을 적용하거나 거절하세요.';drawProp()})
 .catch(function(e){REQ[b.id]=null;REQ.msg='검토하지 못했습니다: '+e.message+' (적용하지 않았습니다)';drawProp()})}
function decide(ok){var q=REQ[sel];if(!q||!q.ok)return;W.mutate(function(S){S.blocks.forEach(function(b){if(b.id!==sel)return;b.review={state:ok?'applied':'rejected',from:q.from,to:q.to,fp0:q.fp0,fp1:q.fp1};if(ok){b.params=Object.assign({},b.params,{load_n:q.to})}})});REQ[sel]=null;REQ.msg=ok?'변경안을 이 블록에만 적용했습니다. [저장]을 눌러야 남습니다.':'변경안을 거절했습니다. 블록은 바뀌지 않았습니다.';drawAll()}
function mark(){document.querySelectorAll('#cv .blk').forEach(function(e){e.classList.toggle('sel',e.dataset.id===sel)})}
function drawAll(){drawSrc();drawStage();drawProp();mark()}
W.onDraw(drawAll);
document.addEventListener('click',function(e){var t=e.target.closest('button');
 if(t&&t.dataset.scPick){pick=pick===t.dataset.scPick?'':t.dataset.scPick;$('#sc-msg').textContent='';drawSrc();drawStage();return}
 if(t&&t.id==='sc-cancel'){pick='';$('#sc-msg').textContent='취소했습니다. 작업 화면은 바뀌지 않았습니다.';drawSrc();drawStage();return}
 if(t&&t.id==='sc-apply'){if(!pick)return;var id=pick;pick='';W.place('asset:'+id);var bl=W.state().blocks;sel=bl[bl.length-1].id;$('#sc-msg').textContent='장면에 놓았습니다. [저장]을 눌러야 다시 열 때 남습니다.';drawAll();return}
 if(t&&t.id==='rv-ask'){ask();return}
 if(t&&t.id==='rv-apply'){decide(true);return}
 if(t&&t.id==='rv-reject'){decide(false);return}
 if(t&&t.dataset.pp){var v=t.dataset.pp.split(':');
  if(v[0]==='size')W.mutate(function(S){S.blocks.forEach(function(b){if(b.id===sel)b.size=v[1]})});
  else if(v[0]==='mv'){W.mutate(function(S){var tab=(S.blocks.filter(function(b){return b.id===sel})[0]||{}).tab,vis=S.blocks.filter(function(b){return (b.tab||'structure')===tab}).sort(function(a,b){return a.order-b.order}),i=vis.map(function(b){return b.id}).indexOf(sel),j=i+Number(v[1]);if(i<0||j<0||j>=vis.length)return;var o=vis[i].order;vis[i].order=vis[j].order;vis[j].order=o})}
  else if(v[0]==='rm'){W.mutate(function(S){S.blocks=S.blocks.filter(function(b){return b.id!==sel})});sel=''}
  drawAll();return}
 var blk=e.target.closest&&e.target.closest('#cv .blk');if(blk&&!(t&&t.closest('.bh'))){sel=blk.dataset.id;drawProp();mark()}});
drawAll();
})();
"""
