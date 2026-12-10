"""Studio의 '엔진 계산' 패널(개발용 연결): 조건 입력 → 입력 검사 → 계산 실행 → 결과·상태 표시 → 저장된 결과 열기 → 다시 계산.

저장된 결과를 여는 동작은 엔진을 부르지 않고, '다시 계산'만 새 키·새 개정으로 엔진을 부른다. 화면은 두 경우를 이름으로 구분해 적는다.
"""
S8_SIDE = """<button type="button" class="chip" id="s8b" aria-haspopup="dialog">열전도 계산</button>"""

S8_HTML = """<div class="ov" id="s8" role="dialog" aria-modal="true" aria-labelledby="s8t" hidden><div class="box" style="width:min(860px,100%)"><header><h2 id="s8t">열전도 계산</h2><button type="button" id="s8x" aria-label="닫기">닫기</button></header>
<div class="pane"><div id="s8c" class="s8c" role="status"></div><p class="s8sc" id="s8sc"></p>
<form id="s8f" class="s8f" autocomplete="off"><fieldset><legend>경계 조건·면적 (SI 단위)</legend>
<label>면적 (m²)<input id="s8_area" inputmode="decimal"></label><label>윗면 열유속 (W/m²)<input id="s8_flux" inputmode="decimal"></label>
<label>아랫면 온도 (K)<input id="s8_tb" inputmode="decimal"></label><label>계면 열저항 R″ (m²·K/W)<input id="s8_r" inputmode="decimal"></label></fieldset>
<fieldset><legend>층 A (윗층)</legend><label>재료<select id="s8_ma"></select></label><label>두께 (m)<input id="s8_ta" inputmode="decimal"></label><label>열전도율 k (W/(m·K))<input id="s8_ka" inputmode="decimal"></label></fieldset>
<fieldset><legend>층 B (아랫층)</legend><label>재료<select id="s8_mb"></select></label><label>두께 (m)<input id="s8_tbk" inputmode="decimal"></label><label>열전도율 k (W/(m·K))<input id="s8_kb" inputmode="decimal"></label></fieldset></form>
<div class="s8a"><button type="button" id="s8ex">예시 값 채우기</button><button type="button" id="s8ck">입력 검사</button><button type="button" id="s8go" class="pri">계산 실행</button><span id="s8m" role="status"></span></div>
<h3>결과</h3><div id="s8r"><p class="s8n">아직 결과가 없습니다. 조건을 입력하고 계산을 실행하거나, 아래 저장된 결과를 여세요.</p></div>
<h3>이 프로젝트에 저장된 엔진 결과</h3><div id="s8l" class="s8l"></div></div></div></div>"""

S8_CSS = """
.s8c{padding:8px 10px;border:1px solid var(--line,#d9dee3);border-radius:8px;background:#f6f8f9;margin-bottom:8px;font-size:.92rem}.s8c.bad{background:#fdf1ef;border-color:#e3b3ab}
.s8sc{margin:4px 0 10px;color:#4a5560;font-size:.9rem}.s8f{display:grid;grid-template-columns:1fr;gap:10px}@media(min-width:760px){.s8f{grid-template-columns:repeat(3,minmax(0,1fr))}}.s8f fieldset{border:1px solid var(--line,#d9dee3);border-radius:8px;padding:8px 10px;display:grid;gap:6px}
.s8f label{display:grid;gap:2px;font-size:.88rem}.s8f input,.s8f select{padding:6px 8px;border:1px solid #b9c2ca;border-radius:6px;font:inherit}.s8a{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:10px 0}.s8a #s8m{flex:1 1 220px;font-size:.9rem}
.s8k{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}.s8k .tag{padding:2px 8px;border-radius:999px;background:#e8eef2;font-size:.82rem}.s8k .tag.ok{background:#e1f1e5}.s8k .tag.bad{background:#f8dcd8}.s8k .tag.new{background:#fff1d0}
.s8t{width:100%;border-collapse:collapse;font-size:.88rem;margin:6px 0}.s8t td,.s8t th{border-bottom:1px solid #e3e8ec;padding:3px 6px;text-align:left}.s8l .it{display:flex;gap:8px;align-items:center;justify-content:space-between;border-bottom:1px solid #e3e8ec;padding:6px 0;flex-wrap:wrap}
.s8svg{width:100%;height:auto;background:#fbfcfd;border:1px solid #e3e8ec;border-radius:8px}.s8n{color:#4a5560}
"""

S8_JS = r"""
(function(){
const S8={cfg:null,cur:null,timer:null,input:null,mine:{}};
const E=ConT.esc,Q=id=>document.getElementById(id);
const FIELDS={area_m2:"s8_area",flux_w_m2:"s8_flux",t_bottom_k:"s8_tb",r_area:"s8_r"};
const STATUS={queued:"요청 접수",running:"계산 중",succeeded:"계산 완료",failed:"실패",cancelled:"취소됨",interrupted:"중단됨(서버가 다시 시작되어 이어지지 않음)"};
const fmt=v=>typeof v==="number"?(Math.abs(v)>=1e4||(Math.abs(v)<1e-2&&v!==0)?v.toExponential(4):String(+v.toPrecision(7))):String(v);
async function api(method,path,body){const r=await fetch(U(path),{method,headers:body?{"Content-Type":"application/json"}:{},body:body?JSON.stringify(Object.assign({project:PJ},body)):undefined});let j={};try{j=await r.json()}catch(e){}return{status:r.status,body:j}}
function readInput(){const o={},bad=[];for(const[k,id]of Object.entries(FIELDS)){const t=Q(id).value.trim();const v=t===""?NaN:Number(t);if(!Number.isFinite(v))bad.push(id);o[k]=v}
 const L=[["s8_ma","s8_ta","s8_ka"],["s8_mb","s8_tbk","s8_kb"]].map(([m,t,k])=>{const tv=Q(t).value.trim()===""?NaN:Number(Q(t).value),kv=Q(k).value.trim()===""?NaN:Number(Q(k).value);if(!Number.isFinite(tv))bad.push(t);if(!Number.isFinite(kv))bad.push(k);return{material_id:Q(m).value,thickness_m:tv,k:kv}});
 o.layers=L;return{input:o,bad}}
function fillInput(inp){if(!inp)return;for(const[k,id]of Object.entries(FIELDS))Q(id).value=inp[k]==null?"":inp[k];[["s8_ma","s8_ta","s8_ka"],["s8_mb","s8_tbk","s8_kb"]].forEach(([m,t,k],i)=>{const l=(inp.layers||[])[i];if(!l)return;Q(m).value=l.material_id;Q(t).value=l.thickness_m;Q(k).value=l.k})}
function msg(t,bad){const m=Q("s8m");m.textContent=t||"";m.style.color=bad?"#a3392c":""}
function chart(b){const c=b.coords,v=b.values,W=620,H=270,l=62,r=16,t=14,bm=44,x0=Math.min(...c),x1=Math.max(...c),y0=Math.min(...v),y1=Math.max(...v),dy=(y1-y0)||1,X=x=>l+(x-x0)/((x1-x0)||1)*(W-l-r),Y=y=>t+(1-(y-y0)/dy)*(H-t-bm);
 const pts=c.map((x,i)=>X(x).toFixed(1)+","+Y(v[i]).toFixed(1)).join(" ");let ifc="";for(let i=1;i<c.length;i++)if(c[i]===c[i-1]){ifc=`<line x1="${X(c[i]).toFixed(1)}" x2="${X(c[i]).toFixed(1)}" y1="${t}" y2="${H-bm}" stroke="#9aa6b0" stroke-dasharray="4 3"/><text x="${X(c[i]).toFixed(1)}" y="${t+11}" font-size="11" fill="#5a6670" text-anchor="middle">계면</text>`;break}
 const ticks=[0,.5,1].map(f=>{const y=y0+dy*f;return`<line x1="${l}" x2="${W-r}" y1="${Y(y).toFixed(1)}" y2="${Y(y).toFixed(1)}" stroke="#e3e8ec"/><text x="${l-6}" y="${(Y(y)+4).toFixed(1)}" font-size="11" text-anchor="end" fill="#3b4650">${fmt(y)}</text>`}).join("");
 const xt=[0,.5,1].map(f=>{const x=x0+(x1-x0)*f;return`<text x="${X(x).toFixed(1)}" y="${H-bm+16}" font-size="11" text-anchor="middle" fill="#3b4650">${fmt(x)}</text>`}).join("");
 return`<svg class="s8svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="온도 분포: ${E(b.coord_unit||"")} 위치에 따른 ${E(b.unit||"")}">${ticks}${ifc}<polyline points="${pts}" fill="none" stroke="#1f6f78" stroke-width="2"/>${xt}<text x="${(l+W-r)/2}" y="${H-6}" font-size="12" text-anchor="middle" fill="#3b4650">위치 x (${E(b.coord_unit||"")})</text><text x="14" y="${(t+H-bm)/2}" font-size="12" fill="#3b4650" transform="rotate(-90 14 ${(t+H-bm)/2})" text-anchor="middle">온도 T (${E(b.unit||"")})</text></svg>`}
function ifrows(b){const c=b.coords,v=b.values;for(let i=1;i<c.length;i++)if(c[i]===c[i-1])return`<tr><th>계면 윗층 쪽 온도</th><td>${fmt(v[i-1])} ${E(b.unit)}</td></tr><tr><th>계면 아랫층 쪽 온도</th><td>${fmt(v[i])} ${E(b.unit)}</td></tr><tr><th>계면 온도차</th><td>${fmt(v[i-1]-v[i])} ${E(b.unit)} (계면 열저항 때문에 생기는 불연속)</td></tr>`;return""}
function show(b){S8.cur=b;const live=b.source==="live_run"||!!S8.mine[b.record_id],st=b.status,tags=[];
 tags.push(`<span class="tag ${st==="succeeded"?"ok":(st==="failed"||st==="interrupted"?"bad":"")}">${E(STATUS[st]||st)}</span>`);
 tags.push(`<span class="tag">${live?"방금 실행한 결과(엔진 호출)":"저장된 결과(엔진을 호출하지 않고 열었음)"}</span>`);
 if(b.superseded)tags.push('<span class="tag new">이전 개정 · 현재 결과 아님</span>');if(b.rerun_of)tags.push(`<span class="tag">다시 계산 · 기준 ${E(b.rerun_of)}</span>`);
 let h=`<div class="s8k">${tags.join("")}</div><table class="s8t"><tr><th>대상·개정</th><td>${E(b.record_id)} · 개정 ${E(b.revision)}</td></tr><tr><th>실행 시각</th><td>${E(b.created_at||"")}${b.finished_at?" → "+E(b.finished_at):""}</td></tr></table>`;
 if(st==="succeeded"){const v=b.values,mn=Math.min(...v),mx=Math.max(...v);h+=chart(b)+`<table class="s8t"><tr><th>온도 범위</th><td>${fmt(mn)} ~ ${fmt(mx)} ${E(b.unit)}</td></tr>${ifrows(b)}<tr><th>점 개수</th><td>${v.length}</td></tr><tr><th>범위</th><td>두 층·계면 열저항의 1차원 정상 열전도 결과이며 부품 전체의 3D 온도장이 아닙니다</td></tr><tr><th>불확실도</th><td>${E((b.summary||{}).uncertainty||"")}</td></tr></table>`}
 else if(st==="failed"){h+=`<p class="s8n">실패 이유: <b>${E(b.reason||"")}</b>${b.error&&b.error.message?" · "+E(b.error.message):""}. 이 실행은 정상 결과로 표시하지 않습니다. 이전에 성공한 결과는 아래 목록에 그대로 있습니다.</p>`}
 else if(st==="interrupted")h+='<p class="s8n">서버가 다시 시작되어 이 실행의 결과를 받지 못했습니다. 필요하면 “다시 계산”을 선택하세요.</p>';
 h+=`<details><summary>입력·근거</summary><table class="s8t"><tr><th>엔진·배포본</th><td>개발용 연결 · 사용 배포본 ${E(b.release||"")}</td></tr><tr><th>실행 ID(run_id)</th><td>${E(b.run_id||"")}</td></tr><tr><th>코드 해시(code_sha256)</th><td>${E(b.code_sha256||"")}</td></tr><tr><th>입력 해시(input_sha256)</th><td>${E(b.input_sha256||"")}</td></tr><tr><th>산출물 sha256</th><td>${E((b.artifact||{}).sha256||"")}</td></tr><tr><th>caller_ref</th><td>${E(b.caller_ref||"")}</td></tr><tr><th>idempotency_key</th><td>${E(b.idempotency_key||"")}</td></tr></table></details>`;
 h+=`<div class="s8a">${["queued","running"].includes(st)?'<button type="button" id="s8cx">취소</button>':""}<button type="button" id="s8re">다시 계산(새 요청)</button>${st==="succeeded"?`<button type="button" id="s8pin" class="pri" title="이 결과의 입력 조건·그래프·근거를 FAB 내 작업에 고정합니다(엔진을 다시 부르지 않습니다)">FAB에 고정</button><a id="s8fab" href="${U("/fab/board")}" target="_blank" rel="noopener">FAB 내 작업 보기</a>`:""}</div>`;
 Q("s8r").innerHTML=h;const re=Q("s8re");if(re)re.onclick=()=>run(b.record_id);const pn=Q("s8pin");if(pn)pn.onclick=()=>pinFab(b.record_id);const cx=Q("s8cx");if(cx)cx.onclick=async()=>{const r=await api("POST","/api/s8/run/"+b.record_id+"/cancel",{});msg(r.status===200?"취소를 요청했습니다.":(r.body.error||"취소하지 못했습니다."),r.status!==200)};
 if(b.input)S8.input=b.input;fillInput(b.input)}
async function pinFab(id){const g=await api("GET","/api/fab/board");if(g.status!==200){msg(g.body.error||"FAB 내 작업을 읽지 못했습니다",true);return}
 const r=await api("POST","/api/fab/board",{op:"pin_s8",record_id:id,expected_revision:g.body.revision});
 msg(r.status===200?"FAB 내 작업에 고정했습니다. 고정한 내용은 이후 새 계산이 있어도 바뀌지 않습니다.":(r.body.error||"고정하지 못했습니다"),r.status!==200)}
async function openRec(id){const r=await api("GET","/api/s8/run/"+id);if(r.status!==200){Q("s8r").innerHTML=`<p class="s8n">${E(r.body.error||"읽지 못했습니다")}</p>`;return}show(r.body);if(["queued","running"].includes(r.body.status))poll(id)}
function poll(id){clearTimeout(S8.timer);S8.timer=setTimeout(async()=>{if(!Q("s8").hidden){await openRec(id);await list()}},700)}
async function list(){const r=await api("GET","/api/s8/runs");const box=Q("s8l");if(r.status!==200){box.innerHTML=`<p class="s8n">${E(r.body.error||"목록을 불러오지 못했습니다")}</p>`;return}
 const L=r.body.runs;if(!L.length){box.innerHTML='<p class="s8n">저장된 엔진 결과가 없습니다.</p>';return}
 box.innerHTML=L.map(x=>x.state!=="ok"?`<div class="it"><span>${E(x.record_id)} · <b>불러올 수 없음</b> (${E(x.reason||x.state)})</span></div>`:`<div class="it"><span><b>${E(x.record_id)}</b> · 개정 ${E(x.revision)} · ${E(STATUS[x.status]||x.status)}${x.t_range?" · "+fmt(x.t_range[0])+"~"+fmt(x.t_range[1])+" "+E(x.unit||""):""}${x.superseded?" · 이전 개정":""}</span><button type="button" data-o="${E(x.record_id)}">열기(저장된 결과)</button></div>`).join("");
 box.querySelectorAll("button[data-o]").forEach(b=>b.onclick=()=>openRec(b.dataset.o))}
async function check(){const{input,bad}=readInput();if(bad.length){msg("빈 칸이나 숫자가 아닌 값이 있습니다. 모든 값을 입력해 주세요.",true);return false}
 const r=await api("POST","/api/s8/check",{input});if(r.status!==200){msg(r.body.error||"검사하지 못했습니다.",true);return false}
 const b=r.body;if(b.ok){msg("입력 검사 통과 · 배포본 "+b.release+" (계산은 아직 실행하지 않았습니다)");return true}
 msg(b.stage==="cont_input"?(b.reasons||[]).join(" / "):("엔진이 거부했습니다: "+((b.error||{}).code||"")+" "+((b.error||{}).message||"")+JSON.stringify(((b.error||{}).detail||{}).issues||"")),true);return false}
async function run(rerunOf){const{input,bad}=readInput();if(bad.length){msg("빈 칸이나 숫자가 아닌 값이 있습니다. 모든 값을 입력해 주세요.",true);return}
 msg("계산을 요청하는 중…");const r=await api("POST","/api/s8/run",{input,rerun_of:rerunOf||undefined});
 if(r.status===202)S8.mine[r.body.record_id]=1;
 if(r.status!==202){msg((r.body.error||"요청하지 못했습니다")+(r.body.detail&&r.body.detail.reasons?" · "+r.body.detail.reasons.join(" / "):""),true);return}
 msg((rerunOf?"다시 계산을 요청했습니다":"계산을 요청했습니다")+" · "+r.body.record_id+" (개정 "+r.body.revision+")");await openRec(r.body.record_id);await list()}
async function config(){const r=await api("GET","/api/s8/config");const c=Q("s8c");if(r.status!==200){c.className="s8c bad";c.textContent="엔진 연결 정보를 읽지 못했습니다.";return}S8.cfg=r.body;
 c.className="s8c"+(r.body.configured?"":" bad");c.innerHTML=E(r.body.label)+" · "+(r.body.configured?"엔진 주소 설정됨":"<b>엔진 주소가 설정되지 않아 계산을 실행할 수 없습니다.</b> 저장된 결과는 열 수 있습니다.");Q("s8sc").textContent=r.body.scope+" · 지원 밖 입력은 엔진이 실행 전에 거부하며 그 이유를 이 화면에 표시합니다.";
 for(const id of["s8_ma","s8_mb"]){Q(id).innerHTML=r.body.materials.map(m=>`<option>${E(m)}</option>`).join("")}Q("s8_mb").selectedIndex=Math.min(1,r.body.materials.length-1);
 Q("s8go").disabled=Q("s8ck").disabled=!r.body.configured||!r.body.storage}
Q("s8b").onclick=async e=>{ConT.modal.open(Q("s8"),e.currentTarget);await config();await list()};Q("s8x").onclick=()=>{clearTimeout(S8.timer);ConT.modal.close(Q("s8"))};
window.__s8open=async(id,from_el)=>{ConT.modal.open(Q("s8"),from_el||Q("s8b"));await config();await list();await openRec(id)};
Q("s8ex").onclick=()=>{fillInput({area_m2:1e-4,flux_w_m2:1e5,t_bottom_k:280,r_area:1e-5,layers:[{material_id:"Al6061-T6",thickness_m:5e-4,k:153.17},{material_id:"SS304",thickness_m:5e-4,k:14.91}]});msg("예시 값을 채웠습니다. 값과 단위를 확인한 뒤 실행하세요(예시 값은 사용자가 확인한 입력이 아닙니다).")};
Q("s8ck").onclick=check;Q("s8go").onclick=()=>run(null);
})();
"""
