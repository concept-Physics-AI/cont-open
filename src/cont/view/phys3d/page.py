"""검토 화면 HTML(한 파일). 밝은 배경·남색 구조·청록 강조. Studio·FAB·프로젝트에 연결하지 않는다."""
from __future__ import annotations

import json

from cont.view.phys3d.app_js import APP_JS
from cont.view.phys3d.data import MATERIALS
from cont.view.phys3d.renderer_js import RENDERER_JS

CSS = """
:root{--ink:#17304f;--sub:#53657a;--line:#d5dde6;--bg:#f3f6f9;--card:#fff;--teal:#14a3a3;--amber:#d9822b}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 Pretendard,'Noto Sans KR','Malgun Gothic',system-ui,sans-serif}
header{display:flex;align-items:center;gap:16px;padding:10px 18px;background:#fff;border-bottom:1px solid var(--line)}header h1{font-size:16px;margin:0;font-weight:700}header .sp{flex:1}
.pill{font-size:12px;color:var(--sub);border:1px solid var(--line);border-radius:999px;padding:2px 10px}
button,select,input{font:inherit;color:inherit}button{background:#fff;border:1px solid var(--line);border-radius:8px;padding:5px 13px;cursor:pointer}
button:hover{border-color:var(--teal)}button[aria-pressed=true]{background:var(--ink);color:#fff;border-color:var(--ink)}button:focus-visible,input:focus-visible,select:focus-visible,canvas:focus-visible{outline:2px solid var(--teal);outline-offset:2px}
.main{display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:14px;padding:14px 18px;max-width:1800px;margin:0 auto}
.col{min-width:0;display:flex;flex-direction:column;gap:10px}.bar{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.bar .sp{flex:1}
#vp{position:relative;display:grid;grid-template-columns:1fr;gap:8px;height:clamp(420px,58vh,760px)}#vp.two{grid-template-columns:1fr 1fr}
.cvw{position:relative;min-width:0;border-radius:12px;overflow:hidden;border:1px solid var(--line);background:#edf1f5}canvas{width:100%;height:100%;display:block;touch-action:none;cursor:grab}canvas:active{cursor:grabbing}
.chip{position:absolute;left:12px;top:10px;background:rgba(255,255,255,.88);border:1px solid var(--line);border-radius:8px;padding:3px 10px;font-size:12px;color:var(--sub);pointer-events:none}
#legend{position:absolute;right:10px;top:10px;bottom:10px;width:104px;z-index:4;display:flex;flex-direction:row;gap:8px;background:rgba(255,255,255,.9);border:1px solid var(--line);border-radius:10px;padding:8px;pointer-events:none}
#legend[hidden]{display:none}#lgbar{width:16px;border-radius:4px;border:1px solid var(--line)}.lgl{display:flex;flex-direction:column;justify-content:space-between;font-size:12px;font-variant-numeric:tabular-nums;white-space:nowrap}
.lgt{position:absolute;left:8px;bottom:8px;right:auto;font-size:11px;color:var(--sub);max-width:92px;line-height:1.3;display:none}
#tip{position:absolute;z-index:5;background:#17304f;color:#fff;border-radius:6px;padding:4px 9px;font-size:12px;pointer-events:none;max-width:320px}#tip[hidden]{display:none}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px}.card h2{font-size:13px;margin:0 0 8px;color:var(--sub);font-weight:600}
label{display:flex;flex-direction:column;gap:2px;margin:6px 0;font-size:13px}label.i{flex-direction:row;align-items:center;gap:8px}.row{display:flex;gap:8px;align-items:center}.row input[type=range]{flex:1;min-width:0}.row input[type=number]{width:84px}
select,input[type=number]{border:1px solid var(--line);border-radius:6px;padding:3px 6px;background:#fff}
.graphs{display:grid;grid-template-columns:1fr 1fr;gap:10px}.graphs .card{padding:8px 10px}.graphs svg{width:100%;height:auto;display:block}.cap{font-size:12px;color:var(--sub);margin-top:2px}
.gl{stroke:#e5eaf0}.ax{font-size:10px;fill:#53657a}.axl{font-size:11px;fill:#53657a}
.status{font-size:12px;color:var(--sub)}.status.busy{color:var(--teal)}.status.err{color:#b3261e}
#timebar,#beamplayrow{display:flex;align-items:center;gap:10px;flex-wrap:wrap}#seek,#t01{flex:1;min-width:140px}#tread{font-variant-numeric:tabular-nums;font-size:13px;min-width:170px}
.note{font-size:12px;color:var(--sub)}#nogl{padding:20px}[hidden]{display:none!important}.ready{position:absolute;inset:0;z-index:6;display:flex;flex-direction:column;gap:10px;align-items:center;justify-content:center;background:rgba(244,247,250,.92);text-align:center;color:var(--ink,#0f2a4a)}.ready small{color:#b45309}.kv div{margin:2px 0;font-size:13px}.kv b{font-weight:600}
@media(max-width:1000px){.main{grid-template-columns:1fr}.graphs{grid-template-columns:1fr}#vp.two{grid-template-columns:1fr}}
@media(prefers-reduced-motion:reduce){*{scroll-behavior:auto}}
"""

HTML = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ConT Physics · 고급 물리 뷰어(검토 화면)</title><style>""" + CSS + """</style></head><body>
<header><h1>ConT Physics · 고급 물리 뷰어</h1><span class="pill">검토 화면 · 독립 실행</span>
<span id="cases" role="group" aria-label="사례"><button data-kind="beam" aria-pressed="true">보 3D</button> <button data-kind="heat" aria-pressed="false">열전달 4D</button></span>
<span class="sp"></span><span id="status" class="status" role="status" aria-live="polite"></span><button id="shot">화면 저장(PNG)</button></header>
<div class="main"><div class="col">
 <div class="bar"><span id="tabs" role="group" aria-label="표현"></span><span class="sp"></span><span role="group" aria-label="카메라">
  <button data-cam="iso">등각</button><button data-cam="front">정면</button><button data-cam="top">위</button><button data-cam="side">측면</button><button data-cam="end">끝면</button><button data-cam="fit" id="fitbtn">맞춤</button></span></div>
 <div id="vp"><div id="legend"><div id="lgbar"></div><div class="lgl"><span id="lghi"></span><span id="lgmid"></span><span id="lglo"></span></div></div><div class="cvw"><div id="ready" class="ready">장면을 준비하는 중입니다…</div><canvas id="cv" aria-label="3D 보기: 끌어서 회전, 휠로 확대, Shift 끌기로 이동, 클릭으로 선택"></canvas><div class="chip" id="chipA">A</div>
  <div id="tip" hidden></div></div>
  <div class="cvw" id="cv2wrap" hidden><canvas id="cv2" aria-label="비교 B 3D 보기"></canvas><div class="chip">B · 비교 재질 <select id="bmat" aria-label="비교 재질"></select></div></div></div>
 <div class="note" id="lgcap"><b id="lgname"></b> · <span id="lgnote"></span></div>
 <div id="timebar" class="card" hidden><button id="play" aria-pressed="false">재생</button><input id="seek" type="range" min="0" max="60" value="0" aria-label="시간 이동"><span id="tread"></span>
  <label class="i">재생 <select id="speed"><option value="fit" selected>전체 구간 8초</option><option value="1">실제 시간 ×1</option><option value="5">실제 시간 ×5</option><option value="20">실제 시간 ×20</option></select></label><span id="rate" class="note"></span>
  <span class="note">재생은 계산기가 낸 시각별 프레임입니다. 프레임 사이는 보간하지 않습니다.</span></div>
 <div id="beamplay" class="card" hidden><span id="beamplayrow"><button id="beamplayb">설명용 재생</button></span> <span class="note">정적 해석입니다. 이전 하중 → 현재 하중 전환은 설명용 재생이며 진동·시간 응답이 아닙니다(물리 시간 없음).</span>
  <input id="t01" type="range" min="0" max="1" step="0.01" value="1" aria-label="이전→현재 전환 위치"></div>
 <div class="graphs"><div class="card"><div id="g1"></div><div class="cap" id="g1t"></div></div><div class="card"><div id="g2"></div><div class="cap" id="g2t"></div></div></div>
</div>
<aside class="col">
 <div class="card"><h2>현재 대상</h2><div class="kv"><div id="target"></div><div>선택 부품 <b id="sel">없음</b></div><div id="numbers"></div></div></div>
 <div class="card"><h2>조건 (바꾸면 다시 계산)</h2><div id="cond"></div></div>
 <div class="card"><h2>표시 설정 (계산값은 바뀌지 않음)</h2>
  <div id="scalerow"><label>변형 표시 확대 배율 <span class="row"><input id="scale" type="range" min="0" max="6" step="0.05" value="4.5"><b id="scaleval"></b></span></label><div class="row"><button id="scaleauto">자동</button><button id="scale1">×1 (실제)</button></div><div class="note" id="scaleinfo"></div></div>
  <div id="exprow"><label>부품 분해(표시용) <input id="explode" type="range" min="0" max="1.5" step="0.05" value="0"></label></div>
  <label class="i"><input type="checkbox" id="clipon"> 단면 사용</label><label>단면 축 <select id="axis"></select></label><label>단면 위치 <input id="cpos" type="range" min="0" max="1" step="0.005" value="0.5"></label><label class="i"><input type="checkbox" id="cflip"> 반대쪽 제거</label><div class="note" id="clipinfo"></div>
  <label class="i"><input type="checkbox" id="shadow" checked> 그림자</label><label class="i"><input type="checkbox" id="edges" checked> 모서리선</label></div>
 <div class="card"><h2>계산 방식·지원 범위</h2><div class="kv" id="prov"></div><div class="note">GL: <span id="glinfo"></span></div></div>
</aside></div>
<div id="nogl" hidden>이 브라우저에서는 WebGL을 쓸 수 없어 3D를 그리지 못합니다.</div>
<script type="application/json" id="mats">__MATS__</script>
<script>""" + RENDERER_JS + APP_JS + """
document.addEventListener('DOMContentLoaded',()=>{document.getElementById('fitbtn').onclick=()=>window.__phys.V1.fit(window.__phys.V1.bb);});
</script></body></html>"""


def page() -> str:
    return HTML.replace("__MATS__", json.dumps(MATERIALS, ensure_ascii=False))
