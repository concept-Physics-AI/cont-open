"""FAB '물리 둘러보기' 화면: 등록된 이미지(분야 6·현상 24·프로젝트 8·안내 4)를 검색·거르기·확대해서 본다.

- 카드는 WebP 카드(/api/asset/<id>/card)만 불러오고 화면에 보일 때 늦게(lazy) 받는다. 확대에서만 원본 PNG를 받는다. 42장을 한꺼번에 내려받지 않는다.
- 이미지의 출신(GPT가 만든 참조 이미지)과 할 수 있는 일을 카드마다 밝힌다. 이미지가 스스로 회전·계산하지는 않으며, 연결된 도구가 있는 카드만 그 도구로 이어 준다.
- 산업 선택 없이 검색·분류만 쓴다.
"""
from __future__ import annotations

EXPLORE_CSS = """
:root{--bg:#F7F9F9;--panel:#fff;--ink:#17212B;--sub:#596674;--line:#DDE4E6;--sig:#0F766E;--me:#E6F4F1;--warn:#B45309}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,"Malgun Gothic","Apple SD Gothic Neo",sans-serif}
main.fx{max-width:1180px;margin:0 auto;padding:12px 16px 48px}
.fx h1{font-size:20px;margin:6px 0 2px}.fx .lead{margin:0 0 12px;color:var(--sub)}
.tabs{display:flex;gap:6px;margin:4px 0 12px}.tabs button{font:inherit;height:40px;padding:0 16px;border:1px solid var(--line);border-radius:20px;background:#fff;cursor:pointer}.tabs [aria-selected=true]{background:var(--ink);border-color:var(--ink);color:#fff;font-weight:600}
.tools{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:12px}
.tools input[type=search]{flex:1;min-width:200px;height:42px;font:inherit;padding:0 14px;border:1px solid var(--line);border-radius:10px;background:#fff}
.chips{display:flex;flex-wrap:wrap;gap:6px}.chips button{font:inherit;font-size:14px;height:36px;padding:0 12px;border:1px solid var(--line);border-radius:18px;background:#fff;cursor:pointer}.chips [aria-pressed=true]{border-color:var(--sig);background:var(--me);color:var(--sig);font-weight:600}
.sec{margin:22px 0 8px;font-size:16px}.sec small{color:var(--sub);font-weight:400;margin-left:8px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:14px}.grid.sm{grid-template-columns:repeat(auto-fill,minmax(150px,1fr))}
.cd{display:flex;flex-direction:column;text-align:left;border:1px solid var(--line);border-radius:14px;background:var(--panel);padding:0;overflow:hidden;cursor:pointer;font:inherit;color:inherit}
.cd:hover{border-color:var(--sig)}.cd:focus-visible,.chips button:focus-visible,.tabs button:focus-visible{outline:2px solid var(--sig);outline-offset:2px}
.cd .im{aspect-ratio:3/2;background:#EEF2F3;display:flex;align-items:center;justify-content:center;font-size:13px;color:var(--sub)}.cd .im img{width:100%;height:100%;object-fit:cover;display:block}
.cd.d .im{aspect-ratio:1;background:repeating-conic-gradient(#F1F4F5 0 25%,#fff 0 50%) 0 0/16px 16px}.cd.d .im img{object-fit:contain}
.cd .tx{padding:8px 12px 12px}.cd b{display:block;font-size:15px}.cd span{display:block;font-size:13px;color:var(--sub);line-height:1.4;margin-top:2px}
.cd .badge{display:inline-block;margin-top:6px;font-size:12px;border:1px solid var(--line);border-radius:10px;padding:0 8px;color:var(--sub)}.cd .badge.tl{border-color:var(--sig);color:var(--sig)}.cd .badge.bad{border-color:var(--warn);color:var(--warn)}
.none{padding:32px 8px;color:var(--sub)}
dialog{border:0;border-radius:16px;padding:0;max-width:min(1100px,96vw);width:96vw;max-height:94vh;box-shadow:0 20px 60px rgba(0,0,0,.35)}dialog::backdrop{background:rgba(15,23,32,.6)}
dialog .hd{display:flex;gap:8px;align-items:center;padding:10px 14px;border-bottom:1px solid var(--line)}dialog .hd h2{font-size:17px;margin:0;flex:1}
dialog button,dialog a.btn{font:inherit;font-size:14px;min-height:38px;padding:0 14px;border:1px solid var(--line);border-radius:10px;background:#fff;color:var(--ink);text-decoration:none;display:inline-flex;align-items:center;cursor:pointer}
dialog a.btn.pri,dialog button.pri{background:var(--sig);border-color:var(--sig);color:#fff}
.zv{height:62vh;overflow:auto;background:#EEF2F3;text-align:center}.zv img{display:block;margin:0 auto;max-width:100%;max-height:100%;object-fit:contain}.zv.full img{max-width:none;max-height:none;object-fit:none}
.zv.dd{background:repeating-conic-gradient(#F1F4F5 0 25%,#fff 0 50%) 0 0/16px 16px}
.inf{padding:10px 16px 14px;font-size:14px}.inf p{margin:4px 0}.inf .row{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}.src{color:var(--sub)}
"""

EXPLORE_JS = r"""
const $=id=>document.getElementById(id);let ALL=[],CONN=[],F={q:"",kind:"",field:""};
const KIND={explore_field:"분야",phenomenon:"현상",project:"프로젝트",guide:"안내"},TOOL={"structure.pipe":"관 구조 단면","structure.cup":"컵 구조 단면","structure.beam":"보 구조 단면","calc.beam_deflection":"보 처짐 계산"};
function el(t,c,x){const e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e}
function norm(s){return String(s||"").toLowerCase().replace(/\s+/g,"")}
function hit(a){if(F.kind&&a.kind!==F.kind)return false;if(F.field&&a.field!==F.field)return false;if(!F.q)return true;const q=norm(F.q);return norm([a.title,a.description,a.usage,a.field,a.original_id].join(" ")).includes(q)}
function card(a){const b=el("button","cd"+(a.kind==="guide"?" d":""));b.type="button";b.setAttribute("aria-label",a.original_id+" "+a.title+" 크게 보기");
 const im=el("div","im");if(a.file==="ok"){const i=document.createElement("img");i.loading="lazy";i.decoding="async";i.alt="";i.src=a.urls.card;im.appendChild(i)}else im.textContent=a.file==="missing"?"파일 없음":"파일이 바뀜";
 const tx=el("div","tx");tx.appendChild(el("b",null,a.title));if(a.kind!=="guide")tx.appendChild(el("span",null,a.description));
 if(a.file!=="ok")tx.appendChild(el("span","badge bad",a.file==="missing"?"파일 없음":"파일이 바뀜"));
 else if(a.actions.tools.length)tx.appendChild(el("span","badge tl","연결된 도구 있음"));
 b.append(im,tx);b.onclick=()=>zoom(a,b);return b}
function section(title,note,items,small){const s=el("h2","sec",title);if(note)s.appendChild(el("small",null,note));const g=el("div","grid"+(small?" sm":""));for(const a of items)g.appendChild(card(a));return[s,g]}
function render(){const box=$("res");box.textContent="";const hs=ALL.filter(hit);$("cnt").textContent=hs.length+" / "+ALL.length+"장";
 if(!hs.length){box.appendChild(el("p","none","찾는 카드가 없습니다. 검색어를 바꾸거나 거르기를 풀어 보세요."));return}
 const filtered=F.q||F.kind||F.field;
 if(filtered){const g=el("div","grid");for(const a of hs)g.appendChild(card(a));box.appendChild(g);return}
 const by=k=>hs.filter(a=>a.kind===k);
 box.append(...section("분야 둘러보기","대표 카드 "+by("explore_field").length+"장",by("explore_field")));
 box.append(...section("현상별 상세","분야마다 4장씩",by("phenomenon")));
 box.append(...section("새 프로젝트 시작 제안","",by("project")));
 box.append(...section("처음 쓰는 분 안내","",by("guide"),true))}
function chips(id,items,key){const box=$(id);box.textContent="";for(const [v,l] of items){const b=el("button",null,l);b.type="button";b.setAttribute("aria-pressed",String(F[key]===v));b.onclick=()=>{F[key]=v;chips(id,items,key);render()};box.appendChild(b)}}
let cur=null;
function zoom(a,opener){cur=a;const d=$("dl");$("dt").textContent=a.original_id+" · "+a.title;const zv=$("zv");zv.className="zv"+(a.transparent?" dd":"");zv.textContent="";
 if(a.file==="ok"){const i=document.createElement("img");i.alt=a.title+": "+a.description;i.src=a.urls.original;zv.appendChild(i)}else zv.appendChild(el("p","none",a.file==="missing"?"이미지 파일이 없습니다.":"이미지 파일이 등록 때와 달라 보여 드리지 않습니다."));
 $("fit").textContent="원본 크기로";$("fit").onclick=()=>{const f=zv.classList.toggle("full");$("fit").textContent=f?"화면에 맞추기":"원본 크기로"};
 $("dn").href=a.urls.original;$("dn").setAttribute("download",a.original_id+"_"+a.package_version+".png");$("dn").hidden=a.file!=="ok";
 const inf=$("inf");inf.textContent="";inf.appendChild(el("p",null,a.description));inf.appendChild(el("p","src","출처: GPT가 만든 참조 이미지("+a.package+" "+a.package_version+"). ConT가 직접 생성한 결과가 아니며, 이 이미지 자체는 회전·계산되지 않습니다."));
 const row=el("div","row");const t=a.actions.tools;
 if(t.length){const m={"A02":"수축부가 있는 관 단면을 보여줘","B01":"컵 단면을 보여줘","B10":"보 단면을 보여줘"}[a.original_id]||"";const l=el("a","btn pri","Studio에서 이어서 만들기");l.href="/?say="+encodeURIComponent(m);row.appendChild(l);inf.appendChild(el("p",null,"연결된 도구: "+t.map(x=>TOOL[x]||x).join(", ")+". 이미지와 별개로 Studio의 구조 명세에서 만들어집니다."))}
 else inf.appendChild(el("p",null,"이 카드는 설명·확대·내 작업 담기만 됩니다."+(a.original_id==="A03"?" 외팔보라서 지금 계산기(양 끝 단순 지지 보)와 연결되지 않습니다.":"")));
 inf.appendChild(row);d.dataset.opener=opener?"1":"";d.showModal();$("dx").focus()}
async function init(){let j;try{j=await (await fetch("/api/assets")).json()}catch(e){$("res").textContent="이미지 목록을 불러오지 못했습니다.";return}
 ALL=j.assets||[];CONN=j.connected||[];
 if(!ALL.length){$("res").appendChild(el("p","none","등록된 이미지가 없습니다. 서버를 --assets 폴더와 함께 켜고 이미지 패키지를 가져오세요(python -m cont.assets.importer)."));$("cnt").textContent="0장";return}
 const fields=[...new Set(ALL.filter(a=>a.kind!=="guide").map(a=>a.field))];
 chips("kc",[["","전체"],["explore_field","분야"],["phenomenon","현상"],["project","프로젝트"],["guide","안내"]],"kind");chips("fc",[["","모든 분야"],...fields.map(f=>[f,f])],"field");render()}
$("q").addEventListener("input",e=>{F.q=e.target.value;render()});$("dx").onclick=()=>$("dl").close();
$("dl").addEventListener("click",e=>{if(e.target===$("dl"))$("dl").close()});
init();
"""

EXPLORE_BODY = """<main class="fx"><h1>FAB</h1><p class="lead">보고 싶은 물리 현상을 둘러보고, 마음에 드는 그림으로 작업을 시작합니다.</p>
<div class="tabs" role="tablist"><button role="tab" aria-selected="true" id="tb1">물리 둘러보기</button></div>
<div class="tools"><input id="q" type="search" placeholder="현상·분야·번호로 찾기(예: 열, 진동, B10)" aria-label="카드 검색"><span id="cnt" aria-live="polite" style="color:var(--sub);font-size:14px"></span></div>
<div class="chips" id="kc" role="group" aria-label="종류" style="margin-bottom:6px"></div><div class="chips" id="fc" role="group" aria-label="분야"></div>
<div id="res"></div></main>
<dialog id="dl" aria-labelledby="dt"><div class="hd"><h2 id="dt"></h2><button id="fit" type="button">원본 크기로</button><a class="btn" id="dn" href="#">원본 내려받기</a><button id="dx" type="button">닫기</button></div>
<div class="zv" id="zv"></div><div class="inf" id="inf"></div></dialog>"""


def explore_page() -> str:
    return ('<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ConT FAB</title>'
            f"<style>{EXPLORE_CSS}</style></head><body>{EXPLORE_BODY}<script>{EXPLORE_JS}</script></body></html>")
