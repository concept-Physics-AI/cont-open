"""ConT 공통 화면 틀(U0): 디자인 토큰과 새 시작 화면.

Studio·Physics·FAB은 `switcher.py`의 같은 상단 틀(이 토큰을 쓴다)을 달고, 일반 진입 주소(`/`)는 이 시작 화면을 연다.
시작 화면은 새 서비스를 만들지 않는다: 프로젝트 목록(`/api/projects`)과 질문 초안(`/api/draft`)은 Studio의 기존 기능이고,
질문은 초안으로 저장한 뒤 Studio가 `?draft=`로 열어 입력칸에 채운다. 시안의 예시 이미지는 쓰지 않고 글 카드로 대신한다(의도적 조정).
옛 진입(`/`이 Studio를 바로 여는 방식)은 환경 변수 CONT_START_UI=legacy 로 되돌릴 수 있고, Studio는 항상 `/studio`에서 열린다.
"""
from __future__ import annotations

import html

TOKENS_CSS = (":root{--bg:#F6F7F9;--surface:#FFFFFF;--ink:#182433;--ink2:#536170;--line:#DCE2E8;--accent:#137C78;--warn:#9A5B00;--bad:#B42318;"
              "--s1:4px;--s2:8px;--s3:16px;--s4:24px;--s5:32px;--r:10px;--hdr:56px}"
              "body{font-family:'Noto Sans KR','Apple SD Gothic Neo','Malgun Gothic',system-ui,sans-serif}")

EXAMPLES = ("뜨겁지 않은 손잡이를 만들고 싶어요", "덜 처지는 선반을 만들고 싶어요", "시원한 장치 상자를 만들고 싶어요", "부드럽게 닫히는 뚜껑을 만들고 싶어요")

_CSS = TOKENS_CSS + """
*{box-sizing:border-box}html,body{margin:0}body{background:var(--bg);color:var(--ink);font-size:16px;line-height:1.5}
.shell{display:grid;grid-template-columns:240px 1fr;min-height:calc(100dvh - var(--psw,56px))}
.rail{background:var(--surface);border-right:1px solid var(--line);padding:var(--s3);display:flex;flex-direction:column;gap:var(--s2);min-width:0}
.rail button,.rail a{display:flex;align-items:center;min-height:44px;padding:0 var(--s3);border:0;border-radius:var(--r);background:transparent;color:var(--ink);font:inherit;text-decoration:none;cursor:pointer;text-align:left}
.rail .new{background:#E4F3F2;color:var(--accent);font-weight:700}.rail h2{font-size:14px;color:var(--ink2);margin:var(--s3) var(--s3) 0;font-weight:600}
.rail ul{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:2px}.rail li a{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;display:block;line-height:44px}
.main{padding:var(--s5) var(--s4);display:flex;flex-direction:column;align-items:center;gap:var(--s4);min-width:0}
.main h1{font-size:28px;margin:var(--s5) 0 0;text-align:center;font-weight:700}
.ask{width:min(820px,100%);display:flex;align-items:flex-end;gap:var(--s2);background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:var(--s2) var(--s2) var(--s2) var(--s3)}
.ask textarea{flex:1;border:0;outline:0;resize:none;font:inherit;min-height:48px;max-height:160px;background:transparent;color:var(--ink)}
.ask:focus-within{border-color:var(--accent);box-shadow:0 0 0 2px #CFE8E6}
.ask button{min-height:44px;min-width:44px;border-radius:10px;border:1px solid var(--line);background:var(--surface);font:inherit;cursor:pointer;color:var(--ink)}
.ask #send{background:var(--ink);color:#fff;border-color:var(--ink);padding:0 var(--s3)}.ask #send:disabled{opacity:.5;cursor:default}
.kinds{color:var(--ink2);font-size:14px;margin:0}
#msg{width:min(820px,100%);font-size:14px;color:var(--ink2);min-height:21px}#msg[data-k=bad]{color:var(--bad)}#msg button{min-height:36px;margin-left:var(--s2);font:inherit}
.cards{width:min(1020px,100%);display:grid;grid-template-columns:repeat(4,1fr);gap:var(--s3)}
.card{min-height:96px;background:var(--surface);border:1px solid var(--line);border-radius:var(--r);padding:var(--s3);font:inherit;font-weight:600;color:var(--ink);text-align:left;cursor:pointer}
.card:hover{border-color:var(--accent)}.hint{color:var(--ink2);font-size:14px;margin:0;text-align:center}
.spaces{width:min(1020px,100%);display:grid;grid-template-columns:repeat(3,1fr);gap:var(--s3)}
.space{background:var(--surface);border:1px solid var(--line);border-radius:var(--r);padding:var(--s3);display:flex;flex-direction:column;gap:var(--s2)}
.space b{font-size:18px}.space span{color:var(--ink2);font-size:14px}.space a{margin-top:auto;display:inline-flex;align-items:center;min-height:44px;color:var(--accent);font-weight:700;text-decoration:none}
a:focus-visible,button:focus-visible,textarea:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
@media(max-width:760px){.shell{grid-template-columns:1fr}.rail{border-right:0;border-bottom:1px solid var(--line);flex-direction:row;flex-wrap:wrap;align-items:center}.rail h2,.rail ul{display:none}
.rail #railtog{display:flex!important}.rail.open h2,.rail.open ul{display:block;width:100%}.main{padding:var(--s3)}.main h1{font-size:22px;margin-top:var(--s3)}.cards,.spaces{grid-template-columns:1fr}}
@media(prefers-reduced-motion:reduce){*{scroll-behavior:auto;transition:none!important}}
"""

_JS = r"""<script>(function(){'use strict';
var $=function(i){return document.getElementById(i)},KEY='cont.start.q',busy=false;
function msg(t,k,btn){var m=$('msg');m.textContent=t||'';m.dataset.k=k||'';if(btn){m.appendChild(btn)}}
function sget(){try{return sessionStorage.getItem(KEY)||''}catch(e){return ''}}function sset(v){try{sessionStorage.setItem(KEY,v)}catch(e){}}
var q=$('q');q.value=sget();                                   // 새로고침·뒤로가기에서도 쓰던 질문을 잃지 않는다
q.addEventListener('input',function(){sset(q.value);$('send').disabled=!q.value.trim()});$('send').disabled=!q.value.trim();
var PJ=null,PROJECTS=[];
function openList(ps){var ul=$('recent');ul.textContent='';if(!ps.length){var li=document.createElement('li');li.textContent='저장된 작업이 없습니다.';li.style.cssText='padding:8px 16px;color:#536170;font-size:14px';ul.appendChild(li);return}
 ps.slice(0,8).forEach(function(p){var li=document.createElement('li'),a=document.createElement('a');a.href='/studio?project='+encodeURIComponent(p.id);a.textContent=p.name||p.id;a.title=p.name||p.id;li.appendChild(a);ul.appendChild(li)})}
fetch('/api/projects').then(function(r){if(!r.ok)throw new Error(r.status);return r.json()}).then(function(j){PROJECTS=j.projects||[];PJ=j.default||(PROJECTS[0]&&PROJECTS[0].id)||null;openList(PROJECTS);
 var pn=$('pname');if(pn){var cur=PROJECTS.filter(function(p){return p.id===PJ})[0];pn.textContent=cur?(cur.name||cur.id):'프로젝트 없음'}})
 .catch(function(){openList([]);$('recent').firstChild.textContent='작업 목록을 읽지 못했습니다. 질문은 그대로 두었습니다.';PJ=null});
document.querySelectorAll('.card').forEach(function(c){c.onclick=function(){q.value=c.dataset.t;sset(q.value);$('send').disabled=false;q.focus()}});   // 예시는 입력칸에 채울 뿐 전송하지 않는다
$('newtask').onclick=function(){q.value='';sset('');$('send').disabled=true;q.focus();msg('')};
var tog=$('railtog');if(tog)tog.onclick=function(){var r=document.querySelector('.rail');r.classList.toggle('open');tog.setAttribute('aria-expanded',r.classList.contains('open')?'true':'false')};
function go(url){location.href=url}
async function send(){if(busy)return;var t=q.value.trim();if(!t)return;busy=true;$('send').disabled=true;msg('질문을 저장하는 중…');
 try{if(!PJ)throw new Error('프로젝트를 확인하지 못했습니다');var r=await fetch('/api/draft',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({project:PJ,text:t,refs:[]})}),j={};try{j=await r.json()}catch(e){}
  if(!r.ok||!j.draft_id)throw new Error(j.error||('저장하지 못했습니다('+r.status+')'));
  go('/studio?project='+encodeURIComponent(PJ)+'&draft='+encodeURIComponent(j.draft_id))}                    // 전송·생성·계산은 하지 않는다. Studio가 초안을 입력칸에 채운다
 catch(e){var b=document.createElement('button');b.type='button';b.textContent='저장 없이 Studio로 이동';b.onclick=function(){go('/studio'+(PJ?'?project='+encodeURIComponent(PJ):''))};
  msg('질문을 넘기지 못했습니다: '+e.message+'. 입력한 질문은 그대로 있습니다.','bad',b);busy=false;$('send').disabled=!q.value.trim()}}
$('send').onclick=send;q.addEventListener('keydown',function(e){if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();send()}});
window.addEventListener('pageshow',function(){busy=false;$('send').disabled=!q.value.trim()});
})();</script>"""


def start_html() -> str:
    """시작 화면 본문(상단 틀은 with_switcher가 단다)."""
    e = html.escape
    cards = "".join(f'<button type="button" class="card" data-t="{e(t)}">{e(t)}</button>' for t in EXAMPLES)
    return ("<!doctype html><html lang=\"ko\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>ConT</title>"
            f"<style>{_CSS}</style></head><body>"
            '<div class="shell"><aside class="rail" aria-label="작업"><button type="button" id="newtask" class="new">＋ 새 작업</button>'
            '<button type="button" id="railtog" aria-expanded="false" aria-controls="recent" style="display:none">최근 작업</button><h2>최근 작업</h2><ul id="recent"><li style="padding:8px 16px;color:#536170;font-size:14px">불러오는 중…</li></ul></aside>'
            '<main class="main"><h1>무엇을 만들거나 알아보고 싶으신가요?</h1>'
            '<div class="ask"><textarea id="q" rows="1" aria-label="질문" maxlength="2000" placeholder="생각을 적거나, 자료를 보여주세요."></textarea>'
            '<button type="button" id="send" aria-label="질문 보내기">보내기</button></div>'
            '<p class="kinds">텍스트 · 사진 · CAD · 영상 — 자료는 Studio의 자료함에서 질문에 연결합니다.</p><div id="msg" role="status" aria-live="polite"></div>'
            f'<div class="cards" role="group" aria-label="예시">{cards}</div><p class="hint">예시는 입력칸을 채우기만 합니다. 원하는 이야기를 자유롭게 적어 주세요.</p>'
            '<div class="spaces"><div class="space"><b>Studio</b><span>대화하며 이해하고 결과물을 만드는 곳</span><a href="/studio">Studio 열기</a></div>'
            '<div class="space"><b>Physics</b><span>대상·조건을 조절하며 물리적 변화를 탐구하는 곳. 저장된 검토는 Studio 결과에서 이어집니다.</span><a href="/physics">Physics 열기</a></div>'
            '<div class="space"><b>FAB</b><span>필요한 표현과 도구를 골라 내 작업 화면을 구성하는 곳</span><a href="/fab">FAB 열기</a></div></div></main></div>'
            f"{_JS}</body></html>")
