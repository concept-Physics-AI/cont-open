"""검토 화면 HTML(한 파일). 밝은 배경·남색 구조·청록 강조. Studio·FAB·프로젝트에 연결하지 않는다."""
from __future__ import annotations

import json
import os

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
.main{display:grid;grid-template-columns:minmax(0,1fr) clamp(340px,30%,460px);gap:14px;padding:14px 18px;max-width:1800px;margin:0 auto}
.col{min-width:0;display:flex;flex-direction:column;gap:10px}.bar{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.bar .sp{flex:1}
#vp{position:relative;display:grid;grid-template-columns:1fr;gap:8px;height:clamp(460px,66vh,820px);min-height:0}#vp.two{grid-template-columns:1fr 1fr}
.cvw{position:relative;min-width:0;border-radius:12px;overflow:hidden;border:1px solid var(--line);background:#edf1f5}canvas{width:100%;height:100%;display:block;touch-action:none;cursor:grab}canvas:active{cursor:grabbing}
.jobbar{display:flex;gap:8px;align-items:center;font-size:12px;padding:4px 8px;margin:4px 0;border:1px solid var(--line);border-radius:8px;background:#f6f8fb}.jobbar[data-state=failed]{border-color:#c0392b;color:#8e2418}.jobbar[data-state=canceled]{border-color:#c98a00}.jobbar button{font-size:12px;padding:1px 8px}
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
.note{font-size:12px;color:var(--sub)}#nogl{padding:20px}
#vp.two #legend{right:calc(50% - 52px);z-index:7}.stat{display:flex;flex-wrap:wrap;gap:4px;margin-bottom:6px}.stat span{font-size:11px;background:#eef3f8;border:1px solid var(--line);border-radius:6px;padding:1px 6px;color:var(--sub)}.stat b{color:var(--ink);font-weight:600;margin-right:3px}.side{align-self:start}.side>*{flex-shrink:0}
.chat{display:flex;flex-direction:column;gap:8px}.msgs{display:flex;flex-direction:column;gap:8px;max-height:36vh;min-height:120px;overflow:auto;padding-right:2px}
.m{border-radius:10px;padding:7px 10px;font-size:13px;white-space:pre-wrap;max-width:94%}.m.u{align-self:flex-end;background:var(--ink);color:#fff}.m.a{align-self:flex-start;background:#eef3f8;border:1px solid var(--line)}.m.e{background:#fdecea;border-color:#f3c5c0}.m small{display:block;color:var(--sub);margin-top:3px}.m.u small{color:#cfe0f2}
.chatform{display:flex;gap:6px}.chatform input{flex:1;min-width:0;border:1px solid var(--line);border-radius:8px;padding:7px 10px}.chatform button{background:var(--teal);color:#fff;border-color:var(--teal)}
.sugg{display:flex;flex-wrap:wrap;gap:6px}.sugg button{font-size:12px;padding:3px 9px;border-radius:999px;color:var(--sub)}
.selbar{font-size:12px;color:var(--sub);display:flex;flex-wrap:wrap;gap:6px;align-items:center;min-height:24px}.selbar b{color:var(--ink)}.selbar button{font-size:12px;padding:2px 8px}
.femres{display:grid;gap:8px;margin-bottom:8px}.femitem{border:1px solid var(--line);border-radius:8px;padding:6px 8px;font-size:12px;display:grid;gap:3px}.femitem.prev_conditions,.femitem.prev_geometry,.femitem.previous{background:#f6f8fb;color:var(--sub)}.femhead{font-weight:600}.femwarn{color:#b45309}.femmeta,.femnote{color:var(--sub);font-size:11px}.fembar{display:flex;gap:6px;flex-wrap:wrap}.m.e button{margin:4px 4px 0 0;font-size:12px}.ev{display:grid;gap:6px}.ev div{font-size:13px;display:grid;grid-template-columns:76px 1fr;gap:6px}.ev b{color:var(--sub);font-weight:600}.ev .hl{cursor:pointer;border-radius:6px;padding:2px 4px}.ev .hl:hover,.ev .hl.on{background:#e6f6f6}
details.fold>summary,details.more>summary{cursor:pointer;font-weight:600;color:var(--sub);font-size:13px}details.fold{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:8px 12px}details.fold .graphs{margin-top:8px}
details.card.fold h2{margin-top:12px}
[hidden]{display:none!important}.ready{position:absolute;inset:0;z-index:6;display:flex;flex-direction:column;gap:10px;align-items:center;justify-content:center;background:rgba(244,247,250,.92);text-align:center;color:var(--ink,#0f2a4a)}.ready small{color:#b45309}.kv div{margin:2px 0;font-size:13px}.kv b{font-weight:600}
#tabs{display:inline-flex;gap:10px;flex-wrap:wrap}#tabs .grp{display:inline-flex;gap:2px;padding-left:10px;border-left:2px solid var(--line)}#tabs .grp:first-child{border-left:0;padding-left:0}#tabs .grp button{border-radius:0}#tabs .grp button:first-child{border-radius:8px 0 0 8px}#tabs .grp button:last-child{border-radius:0 8px 8px 0}#tabs .grp button:only-child{border-radius:8px}
.camlab{display:inline-flex;margin:0}.defchip{left:12px;top:auto;bottom:10px;background:rgba(255,255,255,.94);color:var(--ink);font-variant-numeric:tabular-nums}
.priorchip{border-color:#b45309;color:#7c2d12;white-space:normal;max-width:calc(100% - 24px);pointer-events:auto}
.chatform{align-items:flex-end}.inwrap{flex:1;min-width:0;display:flex;flex-direction:column;gap:3px}.intarget{font-size:12px;color:var(--sub)}.intarget b{color:var(--ink)}
.chatform textarea{width:100%;resize:vertical;min-height:44px;max-height:160px;border:1px solid var(--line);border-radius:8px;padding:7px 10px;font:inherit}
.lim{border-left:3px solid var(--amber);padding-left:8px;font-size:12px;color:#8a4b0d;margin:4px 0}details.badges>summary{cursor:pointer;font-size:12px;color:var(--sub)}
h2 #sessid{position:static;display:inline-block;margin:0 6px 0 4px;pointer-events:auto}
#vp.hasleg:not(.two) .cvw{margin-right:122px}.loadtag{transform:translate(-50%,-100%);pointer-events:none;font-weight:700;color:var(--ink);background:rgba(255,255,255,.92);z-index:3}
.resbar{font-size:12px;background:#eef3f8;border:1px solid var(--line);border-radius:8px;padding:4px 8px;margin-bottom:6px}.resbar button{font-size:12px;padding:1px 8px}.small{font-size:11px}.lim.ok{border-left-color:var(--line);color:var(--sub)}
.side .chat{min-height:0}.detail{display:flex;flex-direction:column;gap:10px;min-width:0}@media(min-width:1001px) and (min-height:620px){body{height:100vh;display:flex;flex-direction:column;overflow:hidden}.main{flex:1 1 auto;min-height:0;width:100%;overflow:hidden;align-items:stretch}.col:not(.side){overflow:auto;min-height:0}.side{display:flex;flex-direction:column;gap:10px;min-height:0;overflow:hidden;align-self:stretch}.side .chat{flex:11 1 0;min-height:220px;overflow:hidden}.msgs{flex:1 1 0;min-height:60px;max-height:none;overflow:auto}.detail{flex:9 1 0;min-height:0;overflow:auto;padding-right:2px}}@media(max-width:1000px),(max-height:619px){.msgs{max-height:34vh}}
@media(max-width:1000px){.main{grid-template-columns:1fr}.graphs{grid-template-columns:1fr}#vp.two{grid-template-columns:1fr}}
#sessid:empty,#engmode:empty,.pill:empty{display:none}#newmsg{align-self:flex-end;font-size:12px;padding:2px 10px;border-color:var(--teal);color:var(--teal)}
#pdlg{position:absolute;z-index:6;width:260px;max-width:calc(100% - 12px);background:#fff;border:1px solid var(--teal);border-radius:10px;box-shadow:0 6px 20px rgba(0,0,0,.22);padding:6px 8px;display:grid;gap:4px;font-size:12px}#pdlg[hidden]{display:none}#pdlg .pdhelp{font-size:11.5px;color:var(--mut,#53657a)}#pdlg .pdh{display:flex;justify-content:space-between;align-items:center}#pdlg .pds{margin-left:6px;margin-right:auto;font-size:11px;color:var(--mut,#666)}#pdlg .pdr{min-height:0;color:var(--ink);max-height:3.2em;overflow:hidden}#pdlg .pdr.bad{color:#a33}#pdlg form{display:flex;gap:4px}#pdlg input{flex:1;min-width:0}#pdlg.pdb{position:fixed;left:6px;right:6px;bottom:6px;top:auto;width:auto;max-width:none}
body.noconn #condBox,body.noconn #cases,body.noconn #chatform{opacity:.5;pointer-events:none}
@media(prefers-reduced-motion:reduce){*{scroll-behavior:auto}}
"""

HTML = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ConT Physics</title><style>""" + CSS + """</style></head><body>
<header><h1>ConT Physics</h1>
<span id="cases" role="group" aria-label="사례"><button data-kind="beam" aria-pressed="true">보 3D</button> <button data-kind="heat" aria-pressed="false">열전달 4D</button></span>
<span class="sp"></span><span id="status" class="status" role="status" aria-live="polite"></span><button id="shot">화면 저장(PNG)</button></header>
<div id="connreq" class="jobbar" data-state="failed" role="alert" hidden>서버에 연결할 수 없습니다(연결 필요). 계산·편집은 서버가 연결된 뒤에만 쓸 수 있습니다. <button type="button" onclick="location.reload()">다시 확인</button></div>
<div class="main"><div class="col">
 <div class="bar"><span id="tabs" role="group" aria-label="표현"></span><span class="sp"></span><span role="group" aria-label="카메라"><label class="i camlab">시점 <select id="camSel" aria-label="시점 선택"><option value="iso">등각</option><option value="front">정면</option><option value="top">위</option><option value="side">측면</option><option value="end">끝면</option></select></label> <button id="fitbtn" type="button" title="대상 전체가 보이도록 맞춤">맞춤</button></span></div>
 <div id="vp"><div id="legend"><div id="lgbar"></div><div class="lgl"><span id="lghi"></span><span id="lgmid"></span><span id="lglo"></span></div></div><div class="cvw"><div id="ready" class="ready">장면을 준비하는 중입니다…</div><canvas id="cv" aria-label="3D 보기: 끌어서 회전, 휠로 확대, Shift 끌기로 이동, 클릭으로 선택"></canvas><div class="chip" id="chipA">A</div><div class="chip defchip" id="defchip" role="status"></div><div class="chip loadtag" id="loadtag" hidden></div>
  <div id="tip" hidden></div></div>
  <div class="cvw" id="cv2wrap" hidden><canvas id="cv2" aria-label="비교 B 3D 보기"></canvas><div class="chip">B · 비교 재질 <select id="bmat" aria-label="비교 재질"></select></div><div class="chip defchip priorchip" id="bprior" role="status" hidden></div></div></div>
 <div class="note" id="lgcap"><b id="lgname"></b> · <span id="lgnote"></span></div>
 <div id="timebar" class="card" hidden><button id="play" aria-pressed="false">재생</button><input id="seek" type="range" min="0" max="60" value="0" aria-label="시간 이동"><span id="tread"></span>
  <label class="i">재생 <select id="speed"><option value="fit" selected>전체 구간 8초</option><option value="1">실제 시간 ×1</option><option value="5">실제 시간 ×5</option><option value="20">실제 시간 ×20</option></select></label><span id="rate" class="note"></span>
  <span class="note">재생은 계산기가 낸 시각별 프레임입니다. 프레임 사이는 보간하지 않습니다.</span></div>
 <div id="beamplay" class="card" hidden><span id="beamplayrow"><button id="beamplayb">설명용 재생</button></span> <span class="note">정적 해석입니다. 이전 하중 → 현재 하중 전환은 설명용 재생이며 진동·시간 응답이 아닙니다(물리 시간 없음).</span>
  <input id="t01" type="range" min="0" max="1" step="0.01" value="1" aria-label="이전→현재 전환 위치"></div>
 <details id="graphsBox" class="fold"><summary>그래프·수치 <span class="note">(요청하거나 근거를 확인할 때 펼칩니다)</span></summary><div class="graphs"><div class="card"><div id="g1"></div><div class="cap" id="g1t"></div></div><div class="card"><div id="g2"></div><div class="cap" id="g2t"></div></div></div></details>
</div>
<aside class="col side">
 <section class="card chat" aria-label="ConT와 탐구하기"><h2>ConT와 탐구하기 <span id="sessid" class="chip" title="이 대화·형상·보기 상태는 자동 저장되며 주소의 ?session= 으로 복원됩니다"></span><span id="engmode" class="pill"></span></h2><div id="jobbar" class="jobbar" role="status" aria-live="polite" hidden></div>
  <div id="savebar" class="selbar" role="status" aria-live="polite" hidden></div>
  <div id="selbar" class="selbar" aria-live="polite"></div>
  <div id="msgs" class="msgs" role="log" aria-live="polite" tabindex="0" aria-label="대화 기록"></div><button id="newmsg" type="button" hidden>새 응답 보기 ↓</button>
  <div id="sugg" class="sugg"></div>
  <form id="chatform" class="chatform"><div class="inwrap"><div id="intarget" class="intarget" aria-live="polite"></div><textarea id="chatin" rows="2" maxlength="500" autocomplete="off" placeholder="예: 이 하중을 반으로 줄여줘" aria-label="ConT에게 말하기"></textarea><div class="note small" id="inhelp">Enter 전송 · Shift+Enter 줄바꿈</div></div><button id="chatsend" type="submit">보내기</button></form>
 </section>
 <div class="detail" id="detail">
 <section class="card" id="evid" aria-label="해석 근거"><h2>해석 근거 <span class="note" id="evidfor"></span></h2><div id="resbar" class="resbar" role="status" hidden></div><div id="femres" class="femres" hidden></div><div id="evidbody"></div>
  <details class="more"><summary>상세 근거(입력값·계산 방식·출처)</summary><div id="evidmore" class="kv"></div><div class="kv" id="prov"></div></details></section>
 <details class="card fold" id="condBox"><summary>계산 조건 <span class="note" id="condsum">(바꾸면 다시 계산합니다)</span></summary>
  <div class="kv"><div id="target"></div><div>선택 부품 <b id="sel">없음</b></div><div id="numbers"></div></div>
  <div id="cond"></div></details>
 <details class="card fold" id="viewBox"><summary>화면 표현 <span class="note">(계산값은 바뀌지 않습니다)</span></summary>
  <div id="scalerow"><label>변형 표시 확대 배율 <span class="row"><input id="scale" type="range" min="0" max="6" step="0.05" value="4.5"><b id="scaleval"></b></span></label><div class="row"><button id="scaleauto">자동</button><button id="scale1">×1 (실제)</button></div><div class="note" id="scaleinfo"></div></div>
  <div id="exprow"><label>부품 분해(표시용) <input id="explode" type="range" min="0" max="1.5" step="0.05" value="0"></label></div>
  <label class="i">외형 <select id="lookSel" aria-label="화면 외형(계산 재질과 별개)"></select></label><label class="i">표시 <select id="dmodeSel" aria-label="표시 방식"></select></label><label class="i">조명 <select id="lightSel" aria-label="조명"></select></label>
  <label class="i"><input type="checkbox" id="clipon"> 단면 사용</label><label>단면 축 <select id="axis"></select></label><label>단면 위치 <input id="cpos" type="range" min="0" max="1" step="0.005" value="0.5"></label><label class="i"><input type="checkbox" id="cflip"> 반대쪽 제거</label><div class="note" id="clipinfo"></div>
  <label class="i"><input type="checkbox" id="shadow" checked> 그림자</label><label class="i"><input type="checkbox" id="edges" checked> 모서리선</label></details>
 <details class="card fold" id="runinfo"><summary>개발 정보 <span class="note">(코드 버전·AI 해석 방식·그래픽)</span></summary>
  <div class="kv"><div>대상 <b id="ri_target"></b></div><div>저장 번호 <b id="ri_sid">아직 없음</b></div><div>복원 정보 <b id="ri_restore">없음</b></div><div>실행 SHA(서버) <b id="ri_sha">확인 중</b></div><div>화면 SHA <b id="ri_screen">확인 중</b> <span id="ri_cmp" class="note"></span></div><div>API 기준 주소 <b id="ri_base"></b></div><div>시작 <b id="ri_start"></b></div><div>대화 해석 <b id="engine"></b></div><div>화면 구분 <b>검토 화면 · 독립 실행</b></div><div class="note">GL: <span id="glinfo"></span></div></div></details>
</div></aside></div>
<div id="nogl" hidden>이 브라우저에서는 WebGL을 쓸 수 없어 3D를 그리지 못합니다.</div>
<script type="application/json" id="cfg">__CFG__</script>
<script type="application/json" id="mats">__MATS__</script>
<script type="application/json" id="looks">__LOOKS__</script>
<script>""" + RENDERER_JS + APP_JS + """
document.addEventListener('DOMContentLoaded',()=>{document.getElementById('fitbtn').onclick=()=>window.__phys.V1.fit(window.__phys.V1.bb);});
</script></body></html>"""


def api_base() -> str:
    """API 기준 주소(환경 변수 CONT_API_BASE). 비어 있으면 같은 출처로 요청한다. 키·비밀은 여기에 넣지 않는다."""
    return os.environ.get("CONT_API_BASE", "").strip().rstrip("/")


def page(api_base_value: str | None = None, screen_sha: str | None = None) -> str:
    from cont.buildinfo import git_sha
    from cont.view.phys3d import look
    cfg = {"api_base": api_base() if api_base_value is None else api_base_value.strip().rstrip("/"),
           "screen_sha": git_sha() if screen_sha is None else screen_sha}
    cfg_json = json.dumps(cfg, ensure_ascii=True).replace("<", "\\u003c")
    return (HTML.replace("__CFG__", cfg_json).replace("__MATS__", json.dumps(MATERIALS, ensure_ascii=False))
            .replace("__LOOKS__", json.dumps(look.public(), ensure_ascii=False)))
