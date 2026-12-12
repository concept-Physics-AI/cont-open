"""화면 맨 위의 Studio · Physics · FAB 전환 틀.

세 제품은 서버가 따로 돌아도 같은 틀을 달고 나온다. 이름과 주소는 config/products.yaml이 정하고,
주소는 환경 변수로 바꿀 수 있다. 주소를 모르는 제품은 눌러도 이동하지 않고 그렇다고 알린다.
"""
from __future__ import annotations

import html
import os
from functools import lru_cache
from typing import Any, Mapping

import yaml

from cont.tolerance import CONFIG_DIR

HEIGHT = 56
SWITCHER_CSS = f""":root{{--psw:{HEIGHT}px}}body{{padding-top:var(--psw)}}
.psw{{position:fixed;left:0;right:0;top:0;z-index:40;height:var(--psw);display:flex;align-items:center;gap:6px;padding:0 14px;background:#fff;color:#182433;border-bottom:1px solid #DCE2E8;font-family:'Noto Sans KR','Apple SD Gothic Neo','Malgun Gothic',system-ui,sans-serif}}
.psw .psn{{font-size:20px;font-weight:800;margin-right:var(--s3,16px);white-space:nowrap;color:#182433;text-decoration:none;height:auto;padding:0;border:0}}.psw nav{{display:flex;gap:4px}}
.psw a,.psw span.tab{{display:flex;align-items:center;height:44px;padding:0 14px;border-radius:0;font-size:16px;color:#536170;text-decoration:none;white-space:nowrap;border-bottom:3px solid transparent}}
html[data-cont-locked] .psw #cont-project,html[data-cont-locked] .psw #cont-target{{display:none!important}}.psw a:hover{{background:#F1F5F5}}.psw [aria-current=page]{{border-bottom-color:#137C78;color:#137C78;font-weight:700}}.psw span.tab{{color:#7B8794;cursor:default}}
.psw .psr{{margin-left:auto;display:flex;align-items:center;gap:6px;min-width:0;white-space:nowrap}}
.psw .psp{{font-size:12.5px;color:#596674;border:1px solid #E2E7E7;border-radius:12px;padding:1px 10px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:22em}}
.psw .psp[data-s=ok]{{border-color:#397F83;color:#2F6F73}}.psw .psp[data-s=bad]{{border-color:#B3261E;color:#B3261E}}
.psw details.psd{{position:relative;flex:none}}.psw details.psd>summary{{cursor:pointer;font-size:12.5px;color:#596674;list-style:none;padding:2px 8px;border-radius:12px}}.psw details.psd>summary::-webkit-details-marker{{display:none}}
.psw details.psd>summary#cont-project{{border:1px solid #E1E6E9;max-width:16em;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#172F3E}}.psw details.psd>summary#cont-project::after{{content:" \\25BE"}}
.psw details.psd>summary#cont-am-s{{border:1px solid #E1E6E9}}.psw details.psd label{{display:block;font-size:12px;color:#52616C;margin:2px 0}}.psw details.psd select{{width:100%;min-height:36px;font:inherit}}.psw details.psd form button{{width:100%;min-height:36px;font:inherit}}.psw details.psx{{margin-top:8px;border-top:1px solid #E1E6E9;padding-top:6px}}.psw details.psx>summary{{padding:2px 0}}
.psw details.psd>div{{position:absolute;right:0;top:34px;width:min(320px,86vw);background:#fff;border:1px solid #E2E7E7;border-radius:10px;box-shadow:0 8px 24px rgba(24,44,64,.14);padding:8px 12px;font-size:12.5px;color:#596674;white-space:normal}}
.psw a:focus-visible,.psw summary:focus-visible{{outline:2px solid #397F83;outline-offset:1px}}
.fab,.app.app{{height:calc(100dvh - var(--psw))}}.top{{top:var(--psw)!important}}
#cont-pfull{{display:block;color:#172F3E;font-weight:700;overflow-wrap:anywhere;margin:2px 0 6px}}#cont-pfull:empty{{display:none}}
/* 좁은 화면: 계정과 공간 탭은 누를 폭을 지키고(계정은 줄어들지 않는다), 남는 폭만큼 프로젝트 이름을 줄인다. 전체 이름은 프로젝트 메뉴 안에서 읽는다 */
@media(max-width:760px){{.psw{{padding:0 8px;gap:4px}}.psw #cont-target{{display:none}}.psw .psn{{font-size:17px;margin-right:2px;flex:none}}.psw nav{{gap:0;flex:none}}.psw a,.psw span.tab{{padding:0 8px;font-size:15px}}
.psw .psr{{flex:1 1 0;justify-content:flex-end;gap:4px}}.psw details#cont-pm{{flex:0 1 auto;min-width:44px}}.psw details#cont-am{{flex:none}}
.psw details.psd>summary{{box-sizing:border-box;height:44px;line-height:42px;padding:0 8px}}.psw details.psd>summary#cont-project{{max-width:100%}}
.psw details.psd>div{{position:fixed;left:8px;right:8px;top:calc(var(--psw) - 2px);width:auto;max-height:calc(100vh - var(--psw) - 12px);overflow:auto}}}}
@media(max-width:400px){{.psw a,.psw span.tab{{padding:0 6px}}}}"""

# 같은 프로젝트·대상·결과 문맥을 메뉴 이동에 실어 보낸다(화면 안 내용은 바꾸지 않는다). 주소의 project·session·result·target·revision만 옮기고, 비밀·대화 내용은 다루지 않는다.
SWITCHER_JS = r"""<script>(function(){var bar=document.querySelector('.psw');if(!bar)return;
var K=['project','session','result','target','revision','trev','tres','tfp'],OV={};
function ss(k){try{return sessionStorage.getItem(k)||''}catch(e){return ''}}
function ctx(){var q=new URLSearchParams(location.search),st={},u={},pj=ss('cont.project');try{st=JSON.parse(sessionStorage.getItem('cont.ctx')||'{}')||{}}catch(e){st={}}
 K.forEach(function(k){var v=q.get(k);if(v)u[k]=v});var base=u.project||pj;if(st.project&&base&&st.project!==base)st={};   // 다른 프로젝트로 바뀌면 이전 문맥을 버린다
 var o=Object.assign({},st,u);if(!o.project&&pj)o.project=pj;try{sessionStorage.setItem('cont.ctx',JSON.stringify(o))}catch(e){}return o}
function links(){var c=ctx();bar.querySelectorAll('nav a[href]').forEach(function(a){var h=a.dataset.h0;if(h==null){h=a.getAttribute('href');a.dataset.h0=h}if(!h||h==='#')return;var m=/^([^?#]*)(?:\?([^#]*))?(#.*)?$/.exec(h),p=new URLSearchParams(m[2]||'');Object.keys(c).forEach(function(k){if(!p.has(k))p.set(k,c[k])});var s=p.toString();a.setAttribute('href',m[1]+(s?'?'+s:'')+(m[3]||''))})}
var CT={static:['서버 미연결(정적 화면)',''],server_reachable:['서버 연결됨 · 세션 미선택','ok'],session_bound:['세션 연결됨','ok'],server:['서버 연결됨','ok'],ok:['서버 연결됨','ok'],offline:['서버 미연결(정적 화면)',''],fail:['서버 응답 없음','bad'],init:['연결 확인 중','']};
function conn(){if(OV.conn&&CT[OV.conn])return OV.conn;var d=document.body&&document.body.dataset.connstate;if(d&&CT[d])return d;var e=document.getElementById('sstate');if(e&&e.dataset.s&&CT[e.dataset.s])return e.dataset.s;return bar.dataset.conn&&CT[bar.dataset.conn]?bar.dataset.conn:'static'}
var PN={};   // 주소가 가리키는 프로젝트의 이름을 서버 목록에서 한 번 확인한다(프로젝트 ID별)
function pname(c){if(OV.project)return OV.project;if(!c.project||ss('cont.project')===c.project)return ss('cont.project_name');   // 기억해 둔 이름은 같은 프로젝트 ID일 때만 쓴다(다른 프로젝트의 이름을 헤더에 붙이지 않는다)
 if(PN[c.project]===undefined&&CT[conn()][1]==='ok'){PN[c.project]='';var id=c.project;fetch('/api/projects',{cache:'no-store'}).then(function(r){return r.ok?r.json():null}).then(function(j){var m=((j&&j.projects)||[]).filter(function(x){return x&&x.id===id})[0];if(m&&m.name){PN[id]=m.name;paint()}}).catch(function(){})}
 return PN[c.project]||''}
function paint(){var c=ctx(),pn=pname(c),t=OV.target||c.target||ss('cont.target'),r=c.result,pe=document.getElementById('cont-project'),te=document.getElementById('cont-target'),ce=document.getElementById('cont-conn');
 var cs=CT[conn()],rcv=!!c.project&&cs[1]!=='ok';   // 서버가 열지 않은 상태에서 주소·문맥으로만 받은 프로젝트는 '전달받은 참조'로 따로 적는다(서버에서 연 프로젝트가 아니다)
 var pf=document.getElementById('cont-pfull');if(pf)pf.textContent=(pn||c.project)?(rcv?'전달받은 참조: ':'프로젝트: ')+(pn||c.project):'';   // 상단에서 줄인 이름을 메뉴 안에서 전부 읽는다
 if(pe){pe.textContent=rcv?'참조: '+(pn||c.project):(pn||c.project||'프로젝트');pe.title=rcv?'전달받은 참조(서버에서 열지 않음)':'';pe.dataset.k=rcv?'received':(c.project?'opened':'none')}
 if(te){te.textContent='대상: '+(t||'없음')+(r?' · 결과 '+r.slice(0,8):'');te.hidden=!t}
 if(ce){var s=CT[conn()];ce.textContent=s[0];ce.dataset.s=s[1];ce.hidden=(s[1]==='ok')}links()}   // 정상 연결은 숨기고 문제가 있을 때만 알린다

/* 이 기기에서 미저장 입력 지우기(공용 PC용 선택): 지금 로그인한 계정이 '지금 열어 둔 프로젝트'에서 남긴 브라우저 임시 보관분만 지운다
   (조건 충돌 입력·검토별 조건 충돌 입력·검토 대화 초안·화면 상태). 같은 계정의 다른 프로젝트, 다른 계정, 사용자 범위가 없던 예전 보관분, 서버에 저장된 것은 건드리지 않는다.
   계정을 확인하지 못했거나, 이 화면을 열 때의 계정과 지금 로그인한 계정이 다르면 아무것도 지우지 않고 -1을 돌려준다 */
var S0=null;
function getScope(){return fetch('/__scope',{cache:'no-store'}).then(function(r){return r.ok?r.json():null}).then(function(j){var s=j&&j.scope;return /^([0-9a-f]{16}|local)$/.test(s||'')?s:null}).catch(function(){return null})}
function scope0(){return S0||(S0=getScope())}
function wipeProject(){return ctx().project||new URLSearchParams(location.search).get('project')||''}
function wipeMine(){var pj=wipeProject();return Promise.all([scope0(),getScope()]).then(function(a){var s=a[1];if(!s||!pj||!a[0]||a[0]!==s)return -1;   // 이 화면을 열 때의 계정도, 지금 계정도 확인돼야 하고 둘이 같아야 한다
 var n=0,ks=[],own=['cont.gen.rdraft.'+s+'.','cont.gen.vstate.'+s+'.','cont.gen.rcconf.'+s+'.'];for(var i=0;i<localStorage.length;i++)ks.push(localStorage.key(i));
 ks.forEach(function(k){var mine=own.some(function(p){return k.indexOf(p)===0})||k.indexOf('cont.gen.condconf.')===0;if(!mine)return;
  try{var o=JSON.parse(localStorage.getItem(k)||'null');mine=!!o&&o.scope===s&&o.project===pj}catch(e){mine=false}
  if(mine){localStorage.removeItem(k);n++}});
 try{var bc=new BroadcastChannel('cont.gen');bc.postMessage({wipe:1,scope:s,project:pj});bc.close()}catch(e){}   // 같은 계정으로 열어 둔 다른 탭이 늦게 저장해 되살리지 않도록 알린다
 return n}).catch(function(){return -1})}
(function(){if(location.protocol!=='https:')return;var am=document.getElementById('cont-am'),sl=document.getElementById('cont-aslot');if(!am||!sl||sl.querySelector('form'))return;
 scope0();var f=document.createElement('form');f.method='post';f.action='/logout';f.id='lo';var b=document.createElement('button');b.type='submit';b.id='lob';b.textContent='로그아웃';f.appendChild(b);sl.appendChild(f);
 var w=document.createElement('button');w.type='button';w.id='lowipe';w.textContent='이 기기에서 이 프로젝트의 미저장 입력 지우고 로그아웃';w.style.cssText='width:100%;min-height:36px;font:inherit;margin-top:6px';
 var nt=document.createElement('div');nt.id='lowipenote';nt.setAttribute('role','status');nt.style.cssText='font-size:12px;color:#52616C;margin-top:4px;max-width:260px';var NT0='공용 PC에서 쓰세요. 이 브라우저에 남은 사본만 지웁니다. 서버에 임시 저장된 초안·조건은 지워지지 않아 다시 로그인하면 나옵니다. 다른 프로젝트의 입력은 그대로 둡니다.';nt.textContent=NT0;
 am.addEventListener('toggle',function(){var has=!!wipeProject();w.disabled=!has;nt.textContent=has?NT0:'프로젝트를 연 화면에서 쓸 수 있습니다.'});
 w.onclick=function(){if(!confirm('이 브라우저에 남아 있는, 지금 연 프로젝트의 내 미저장 입력을 지우고 로그아웃합니다.\n서버에 저장된 내용과 다른 프로젝트의 입력은 지워지지 않습니다. 지운 입력은 되돌릴 수 없습니다.'))return;w.disabled=true;
  wipeMine().then(function(n){if(n<0){w.disabled=false;nt.textContent='지금 로그인한 계정을 확인하지 못했거나 이 화면을 연 계정과 달라, 지우지 않았고 로그아웃도 하지 않았습니다. 화면을 새로 연 뒤 다시 시도하세요.';return}f.submit()})};
 sl.appendChild(w);sl.appendChild(nt);am.hidden=false})();   // 초대 로그인 앞단 뒤(HTTPS)에서만 계정 메뉴를 보인다
window.__contMenu={set:function(o){for(var k in o)OV[k]=o[k];paint()},wipeMine:wipeMine,scope0:scope0};
bar.addEventListener('click',links,true);bar.addEventListener('focusin',links);
paint();if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',paint);setInterval(paint,500)})();</script>"""


@lru_cache(maxsize=1)
def _products() -> list[dict[str, Any]]:
    with open(CONFIG_DIR / "products.yaml", encoding="utf-8") as f:
        items = (yaml.safe_load(f) or {}).get("products") or []
    for p in items:
        if not (p.get("key") and p.get("name") and p.get("role")):
            raise ValueError(f"product needs key, name and role: {p!r}")
    if [p["key"] for p in items] != ["studio", "physics", "fab"]:
        raise ValueError("products.yaml must list studio, physics, fab in this order")
    return items


def product_urls() -> dict[str, str]:
    """제품 키 → 주소. 환경 변수가 있으면 그것을, 없으면 설정 파일의 기본값을 쓴다."""
    u = {p["key"]: os.environ.get(p.get("url_env", ""), p.get("default_url", "")) or "" for p in _products()}
    h = os.environ.get("CONT_HOME_URL", "")
    return dict(u, home=h) if h else u               # home: ConT 로고가 여는 시작 화면(없으면 로고는 링크 없음)


def switcher_html(current: str, urls: Mapping[str, str] | None = None, conn: str = "") -> str:
    items = _products()
    if current not in {p["key"] for p in items}:
        raise KeyError(f"unknown product {current!r}")
    urls = dict(product_urls(), **(urls or {}))
    e = html.escape
    tabs, role = [], ""
    for p in items:
        if p["key"] == current:
            tabs.append(f'<a aria-current="page" href="{e(urls[p["key"]] or "#")}">{e(p["name"])}</a>')
            role = p["role"]
        elif urls.get(p["key"]):
            tabs.append(f'<a href="{e(urls[p["key"]])}" title="{e(p["role"])}">{e(p["name"])}</a>')
        else:
            tabs.append(f'<span class="tab" title="{e(p["name"])}의 주소가 정해지지 않았습니다">{e(p["name"])}</span>')
    hu = urls.get("home")
    home = f'<a class="psn" href="{e(hu)}" aria-label="ConT 시작 화면">ConT</a>' if hu else '<span class="psn">ConT</span>'
    cd = f' data-conn="{e(conn)}"' if conn else ""
    chips = ('<span class="psr" id="cont-ctx"><span class="psp" id="cont-target" hidden>대상: 없음</span>'
             '<span class="psp" id="cont-conn" role="status" hidden>서버 미연결(정적 화면)</span>'
             f'<details class="psd" id="cont-pm"><summary id="cont-project">프로젝트</summary><div><span id="cont-pfull"></span><div id="cont-pslot"></div><span id="cont-pinfo"></span>'
             f'<details class="psx"><summary>개발 정보</summary>이 화면: {e(role)}<br>상단 메뉴는 Studio·Physics·FAB이 같은 모듈에서 만듭니다. 프로젝트·대상·결과 문맥은 주소의 project·session·result·target·revision으로 옮깁니다.</details></div></details>'
             '<details class="psd" id="cont-am" hidden><summary id="cont-am-s">계정</summary><div id="cont-aslot"></div></details></span>')
    return f'<div class="psw" role="banner"{cd}>{home}<nav aria-label="제품 전환">{"".join(tabs)}</nav>{chips}</div>'


def with_switcher(page: str, current: str, urls: Mapping[str, str] | None = None, conn: str = "") -> str:
    """완성된 HTML 한 장에 전환 틀을 단다 (CSS는 첫 <style> 끝에, 막대는 <body> 바로 뒤에)."""
    if "</style>" not in page or "<body>" not in page:
        raise ValueError("page needs a <style> block and a <body> tag")
    return page.replace("</style>", SWITCHER_CSS + "</style>", 1).replace("<body>", "<body>\n" + switcher_html(current, urls, conn) + SWITCHER_JS, 1)
