"""ConT 공통 화면 틀(U0): 디자인 토큰과 새 시작 화면.

Studio·Physics·FAB은 `switcher.py`의 같은 상단 틀(이 토큰을 쓴다)을 달고, 일반 진입 주소(`/`)는 이 시작 화면을 연다.
시작 화면은 Studio의 기존 프로젝트·자료·초안 API를 사용한다.
질문과 선택한 자료는 초안으로 저장한 뒤 Studio가 `?draft=`로 열어 입력칸에 채운다.
옛 진입(`/`이 Studio를 바로 여는 방식)은 환경 변수 CONT_START_UI=legacy 로 되돌릴 수 있고, Studio는 항상 `/studio`에서 열린다.
"""
from __future__ import annotations

import html

from cont.dialogue.drafts import MAX_REFS, MAX_TEXT
from cont.dialogue.materials import IMAGE_EXT, MAX_IMAGE_BYTES, MAX_TEXT_BYTES, TEXT_EXT

TOKENS_CSS = (":root{--bg:#F6F7F9;--surface:#FFFFFF;--ink:#182433;--ink2:#536170;--line:#DCE2E8;--accent:#137C78;--warn:#9A5B00;--bad:#B42318;"
              "--s1:4px;--s2:8px;--s3:16px;--s4:24px;--s5:32px;--r:10px;--hdr:56px}"
              "body{font-family:'Noto Sans KR','Apple SD Gothic Neo','Malgun Gothic',system-ui,sans-serif}")

EXAMPLE_TITLES = ("뜨겁지 않은 손잡이", "덜 처지는 선반", "시원한 장치 상자", "부드럽게 닫히는 뚜껑")
EXAMPLES = ("뜨겁지 않은 손잡이를 만들고 싶어요", "덜 처지는 선반을 만들고 싶어요", "시원한 장치 상자를 만들고 싶어요", "부드럽게 닫히는 뚜껑을 만들고 싶어요")

_CSS = TOKENS_CSS + """
*{box-sizing:border-box}html,body{margin:0}body{background:var(--bg);color:var(--ink);font-size:16px;line-height:1.5}
.shell{display:grid;grid-template-columns:220px minmax(0,1fr);min-height:calc(100dvh - var(--psw,56px))}
.rail{background:var(--surface);border-right:1px solid var(--line);padding:var(--s3);display:flex;flex-direction:column;gap:var(--s2);min-width:0}
.rail button,.rail a{display:flex;align-items:center;min-height:44px;padding:0 var(--s3);border:0;border-radius:var(--r);background:transparent;color:var(--ink);font:inherit;text-decoration:none;cursor:pointer;text-align:left}
.rail .new{background:#E4F3F2;color:var(--accent);font-weight:700}.rail h2{font-size:14px;color:var(--ink2);margin:var(--s3) var(--s3) 0;font-weight:600}
.rail ul{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:2px}.rail li a{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;display:block;line-height:44px}
.main{padding:clamp(40px,10vh,96px) var(--s4) var(--s5);display:flex;flex-direction:column;align-items:center;gap:var(--s4);min-width:0;background:var(--surface)}
.main h1{font-size:clamp(25px,3vw,38px);letter-spacing:-.035em;margin:0;text-align:center;font-weight:750;text-wrap:balance;word-break:keep-all}
.composer{width:min(820px,100%);display:grid;gap:var(--s2)}
.ask{display:grid;grid-template-columns:auto auto;align-items:end;gap:var(--s2);background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:var(--s2)}
.ask textarea{grid-column:1/-1;grid-row:1;width:100%;border:0;outline:0;resize:vertical;font:inherit;min-height:84px;max-height:220px;padding:10px 8px;background:transparent;color:var(--ink)}
.ask:focus-within{border-color:var(--accent);box-shadow:0 0 0 2px #CFE8E6}
.ask[data-drop=true]{border-color:var(--accent);background:#EFF8F7}
.ask button,.project-dialog button,.attached button{min-height:44px;min-width:44px;border-radius:10px;border:1px solid var(--line);background:var(--surface);font:inherit;cursor:pointer;color:var(--ink);padding:0 10px}
.ask #attach{justify-self:start}.ask #send{justify-self:end;background:var(--accent);color:#fff;border-color:var(--accent);font-weight:700;padding:0 var(--s3);white-space:nowrap}.ask #send:disabled{opacity:.5;cursor:default}
.kinds,.hint{color:var(--ink2);font-size:14px;margin:0;text-align:center}
#msg,#files-status{font-size:14px;color:var(--ink2);overflow-wrap:anywhere}
#msg[data-k=bad],#files-status [data-k=bad],#project-error{color:var(--bad)}
#msg:empty,#files-status:empty,.attached:empty,#files-summary:empty{display:none}
#files-summary,.unlink-note{font-size:14px;color:var(--ink2);margin:0}.attached:empty+.unlink-note{display:none}
details.more{font-size:14px;color:var(--ink2)}details.more summary,details.examples summary{cursor:pointer;min-height:44px;display:inline-flex;align-items:center;gap:6px;color:var(--ink2);font-size:14px}
details.more summary::before,details.examples summary::before{content:'\\25B8'}details[open].more>summary::before,details[open].examples>summary::before{content:'\\25BE'}details.more summary,details.examples summary{list-style:none}
details.more ul{margin:4px 0;padding-left:18px}details.more p{margin:4px 0;word-break:keep-all}details.more [data-k=bad]{color:var(--bad)}
details.examples{width:min(820px,100%)}details.examples .hint{margin-top:var(--s2)}
#msg button{min-height:44px;margin-left:var(--s2);font:inherit}
#files-status,.attached{list-style:none;margin:0;padding:0}
.attached{display:flex;flex-wrap:wrap;gap:6px}.attached li{display:flex;align-items:center;gap:6px;border-radius:var(--r);background:#EFF8F7;padding:3px 4px 3px 10px;max-width:100%;overflow-wrap:anywhere;font-size:14px}
.attached button{min-height:32px;min-width:32px;padding:0;flex:none}
.cards{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:var(--s2)}
.card{min-height:72px;background:#F8FAFA;border:1px solid var(--line);border-radius:var(--r);padding:var(--s3);font:inherit;font-weight:600;color:var(--ink);text-align:left;word-break:keep-all;cursor:pointer}
.card:hover{border-color:var(--accent)}
.project-dialog{width:min(420px,calc(100vw - 32px));border:1px solid var(--line);border-radius:14px;padding:20px;color:var(--ink)}
.project-dialog::backdrop{background:#18243370}.project-dialog h2{margin:0 0 12px;font-size:20px}
.project-dialog label{display:block;color:var(--ink2);font-size:14px}.project-dialog input{margin:4px 0 8px;width:100%;min-height:44px;font:inherit;padding:8px;border:1px solid var(--line);border-radius:8px}
.project-actions{display:flex;justify-content:flex-end;flex-wrap:wrap;gap:8px}
a:focus-visible,button:focus-visible,textarea:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.ask textarea:focus-visible{outline:0}
@media(max-width:760px){.shell{grid-template-columns:1fr}.rail{border-right:0;border-bottom:1px solid var(--line);flex-direction:row;flex-wrap:wrap;align-items:center}.rail h2,.rail ul{display:none}
.rail #railtog{display:flex!important}.rail.open h2,.rail.open ul{display:block;width:100%}.main{padding:32px var(--s3)}.cards{grid-template-columns:repeat(2,minmax(0,1fr))}
.ask #send{padding:0 12px}}
@media(prefers-reduced-motion:reduce){*{scroll-behavior:auto;transition:none!important}}
"""

_JS = r"""<script>(() => {
'use strict';
const $ = id => document.getElementById(id);
const KEY = 'cont.start.q', q = $('q'), ask = $('ask'), picker = $('pick-files'), dialog = $('project-dialog');
const maxRefs = Number(picker.dataset.maxRefs);
const attachments = new Map();
let projects = [], project = null, busy = false, examplesByUser = false, handed = false;
function stored(key){try{return sessionStorage.getItem(key)||''}catch(e){return ''}}
function remember(key,value){try{sessionStorage.setItem(key,value)}catch(e){}}
function controls(){
  $('send').disabled = busy || (!q.value.trim() && !attachments.size);
  $('attach').disabled = busy || !project || attachments.size >= maxRefs;
  $('newtask').disabled = $('project-create').disabled = busy;
  if(!examplesByUser) $('examples').open = !(q.value.trim() || attachments.size); // 쓰기 시작하면 예시를 접는다. 직접 여닫은 뒤에는 건드리지 않는다.
}
function msg(text='', bad=false, button=null){
  const el = $('msg');
  el.textContent = text;
  el.dataset.k = bad ? 'bad' : '';
  if(button) el.append(button);
}
const SHORT = {unsupported_format:'지원하지 않는 형식', too_large:'크기 초과'};
function fileStatus(text, bad=false){ // 등록하지 못한 파일만 짧게 바로 보여 준다
  const item = document.createElement('li');
  item.textContent = text;
  if(bad) item.dataset.k = 'bad';
  $('files-status').append(item);
  return item;
}
function fileLog(text, bad=false){ // 파일별 전체 내역은 '자세히 보기'에 둔다
  const item = document.createElement('li');
  item.textContent = text;
  if(bad) item.dataset.k = 'bad';
  $('files-log').append(item);
}
function fileFail(name, reason, detail){
  fileStatus(name+' · '+reason, true);
  fileLog(name+': '+(detail||reason), true);
}
function paintFiles(){
  const list = $('attached');
  list.replaceChildren();
  for(const file of attachments.values()){
    const item = document.createElement('li'), name = document.createElement('span'), remove = document.createElement('button');
    name.textContent = file.name;
    remove.type = 'button';
    remove.textContent = '×';
    remove.setAttribute('aria-label', file.name+' 이 질문에서 연결 해제');
    remove.title = '이 질문에서 연결 해제(프로젝트 자료에는 남습니다)';
    remove.onclick = () => {if(!busy){attachments.delete(file.id);paintFiles();controls();$('attach').focus()}};
    item.append(name,remove);
    list.append(item);
  }
}
// 기존 앞단의 계정 범위를 사용한다. 자료 추가 중 계정이 바뀌면 다음 파일을 보내지 않는다.
async function readScope(){
  try{
    const response = await fetch('/__scope',{cache:'no-store'});
    if(!response.ok) return null;
    const {scope} = await response.json();
    return /^(local|[0-9a-f]{16})$/.test(scope||'') ? scope : null;
  }catch(e){return null}
}
const initialScope = readScope();
async function checkScope(){
  const expected = await initialScope;
  if(!expected || expected !== await readScope()) throw new Error('현재 계정을 확인할 수 없습니다. 새로고침 후 다시 시도하세요.');
}
async function jsonRequest(path,options){
  const response = await fetch(path,options);
  const payload = await response.json().catch(()=>({}));
  if(!response.ok) throw Object.assign(new Error(payload.error || '서버 요청에 실패했습니다 ('+response.status+')'),{code:payload.code||''});
  return payload;
}
const post = data => ({method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
function paintRecent(error=''){
  const list = $('recent');
  list.replaceChildren();
  if(error || !projects.length){
    const li = document.createElement('li');
    li.textContent = error || '저장된 작업이 없습니다.';
    list.append(li);
    return;
  }
  // 서버 목록은 만든 순서(오래된 것부터)다. 지금 프로젝트를 맨 위에, 나머지는 최근에 만든 것부터 보여 준다(마지막 사용 시각은 아직 기록하지 않는다).
  const order = new Map(projects.map((p,i)=>[p.id,i]));
  const recent = [...projects].sort((a,b)=>((project&&b.id===project.id)-(project&&a.id===project.id)) || String(b.created||'').localeCompare(String(a.created||'')) || order.get(b.id)-order.get(a.id));
  for(const p of recent.slice(0,8)){
    const li = document.createElement('li'), a = document.createElement('a');
    a.href = '/studio?project='+encodeURIComponent(p.id);
    a.textContent = p.name||p.id;
    a.title = a.textContent;
    if(project && p.id === project.id) a.setAttribute('aria-current','true');
    li.append(a);
    list.append(li);
  }
}
function setProject(p){
  project = p || null;
  if(project){
    remember('cont.project',project.id);
    remember('cont.project_name',project.name||project.id);
    window.__contMenu?.set({project:project.name||project.id});
  }
  paintRecent();
  controls();
}
const projectReady = jsonRequest('/api/projects').then(data=>{
  projects = data.projects||[];
  setProject(projects.find(p=>p.id===stored('cont.project'))||projects.find(p=>p.id===data.default)||projects[0]);
}).catch(()=>paintRecent('작업 목록을 읽지 못했습니다. 질문은 그대로 두었습니다.'));
q.value = stored(KEY);
q.addEventListener('input',()=>{remember(KEY,q.value);controls()});
document.querySelectorAll('.card').forEach(card=>{
  card.onclick=()=>{q.value=card.dataset.t;remember(KEY,q.value);controls();q.focus()};
});
controls();
$('examples').querySelector('summary').addEventListener('click',()=>{examplesByUser = true});
$('railtog').onclick = () => {
  const open = document.querySelector('.rail').classList.toggle('open');
  $('railtog').setAttribute('aria-expanded',String(open));
};
$('newtask').onclick = () => {
  $('project-name').value = '';
  $('project-error').textContent = '';
  dialog.showModal();
};
$('project-cancel').onclick = () => {if(!busy) dialog.close()};
dialog.addEventListener('cancel',event=>{if(busy)event.preventDefault()});
$('project-form').onsubmit = async event => {
  event.preventDefault();
  const name = $('project-name').value.trim();
  if(busy || !name) return;
  busy = true;
  controls();
  $('project-error').textContent = '';
  try{
    await projectReady;
    await checkScope();
    const data = await jsonRequest('/api/project',post({name}));
    if(!data.new_project?.id) throw new Error('새 프로젝트를 확인하지 못했습니다.');
    projects = [data.new_project,...projects.filter(p=>p.id!==data.new_project.id)];
    attachments.clear();
    paintFiles();
    $('files-status').replaceChildren();
    $('files-log').replaceChildren();
    $('files-summary').textContent = '';
    setProject(data.new_project);
    dialog.close();
    msg('프로젝트를 만들었습니다. 이 프로젝트에 질문과 자료를 연결할 수 있습니다.');
    q.focus();
  }catch(e){$('project-error').textContent=e.message}
  finally{busy=false;controls()}
};
// 파일 선택기로 올린 뒤에는 키보드 조작을 이어갈 수 있게 포커스를 '자료 추가'로 되돌린다(올리는 동안 버튼이 꺼지며 포커스를 잃는다).
// 버튼을 더 쓸 수 없으면(연결 개수 한도 등) 질문 입력칸으로 옮긴다. 사용자가 그사이 다른 곳을 골랐으면 그대로 둔다. 끌어 놓기는 포커스를 건드리지 않는다.
function focusBack(fromPicker){
  if(!fromPicker) return;
  const at = document.activeElement, attach = $('attach');
  if(at && at !== document.body && at !== attach && !at.disabled) return;
  (attach.disabled ? q : attach).focus();
}
async function upload(files, fromPicker=false){
  if(busy || !files.length){focusBack(fromPicker);return}
  const id = project?.id, summary = $('files-summary');
  msg();
  $('files-status').replaceChildren();
  $('files-log').replaceChildren();
  summary.textContent = '';
  if(!id){fileStatus('자료를 넣을 프로젝트를 확인해 주세요.',true);focusBack(fromPicker);return}
  busy=true;
  controls();
  let saved = 0, existing = 0, failed = 0;
  try{
    for(const file of files){
      if(file.size>Number(picker.dataset.maxBytes)){
        failed++;
        fileFail(file.name, SHORT.too_large, '최대 '+Math.round(Number(picker.dataset.maxBytes)/1048576)+'MB까지 올릴 수 있습니다.');
        continue;
      }
      if(attachments.size >= maxRefs){
        failed++;
        fileFail(file.name, '연결 개수 초과', '한 질문에 자료를 '+maxRefs+'개까지 연결할 수 있습니다.');
        continue;
      }
      await checkScope();
      summary.textContent = file.name+' 올리는 중…';
      try{
        const url='/api/material?name='+encodeURIComponent(file.name)+'&project='+encodeURIComponent(id);
        const data=await jsonRequest(url,{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file});
        if(!data.material?.id) throw new Error('등록된 자료를 확인하지 못했습니다.');
        attachments.set(data.material.id,data.material);
        paintFiles();
        if(data.created) saved++; else existing++;
        fileLog(file.name+': '+(data.created?'프로젝트에 저장했습니다.':'프로젝트에 이미 있는 자료를 연결했습니다.'));
      }catch(e){failed++;fileFail(file.name, SHORT[e.code]||'등록 실패', e.message)}
    }
  }catch(e){failed++;fileStatus(e.message,true);fileLog(e.message,true)}
  finally{
    const parts = [];
    if(saved) parts.push('파일 '+saved+'개 저장됨');
    if(existing) parts.push('이미 있던 자료 '+existing+'개 연결됨');
    if(failed) parts.push(failed+'개는 올리지 못함');
    summary.textContent = parts.join(' · ');
    busy=false;
    controls();
    focusBack(fromPicker);
  }
}
$('attach').onclick=()=>picker.click();
picker.onchange=()=>{
  const files=[...picker.files];
  picker.value='';
  upload(files, true);
};
picker.oncancel=()=>focusBack(true); // 선택을 취소해도 원래 버튼에서 이어간다
ask.ondragover=event=>{
  if(!event.dataTransfer?.types.includes('Files')) return;
  event.preventDefault();
  ask.dataset.drop='true';
};
ask.ondragleave=event=>{if(!ask.contains(event.relatedTarget)) delete ask.dataset.drop};
ask.ondrop=event=>{
  delete ask.dataset.drop;
  if(!event.dataTransfer?.files.length) return;
  event.preventDefault();
  upload([...event.dataTransfer.files]);
};
function studioUrl(id,draft){
  return '/studio'+(id?'?project='+encodeURIComponent(id):'')+(draft?'&draft='+encodeURIComponent(draft):'');
}
async function send(){
  const question=q.value.trim();
  if(busy || (!question && !attachments.size)) return;
  busy=true;
  controls();
  msg('질문과 연결 자료를 저장하는 중…');
  try{
    await projectReady;
    if(!project) throw new Error('프로젝트를 확인하지 못했습니다');
    const id=project.id,refs=[...attachments.keys()].map(id=>({kind:'material',id}));
    if(refs.length) await checkScope();
    const data=await jsonRequest('/api/draft',post({project:id,text:question || '이 자료를 함께 살펴보고 싶어요.',refs}));
    if(!data.draft_id) throw new Error('저장된 초안을 확인하지 못했습니다');
    remember(KEY,''); // 넘긴 질문은 이제 Studio 초안에 있다. 시작 화면에 남겨 두면 다른 프로젝트의 질문칸에 다시 채워진다.
    handed=true;
    location.href=studioUrl(id,data.draft_id); // Studio에서 보내기를 눌러야 모델이 실행된다.
  }catch(e){
    const button=document.createElement('button');
    button.type='button';
    button.textContent='저장 없이 Studio로 이동';
    button.onclick=()=>{location.href=studioUrl(project?.id)};
    msg('질문을 넘기지 못했습니다: '+e.message+'. 입력한 질문과 연결 자료는 그대로 있습니다.',true,button);
    busy=false;
    controls();
  }
}
$('send').onclick=send;
q.addEventListener('keydown',event=>{
  if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();send()}
});
window.addEventListener('pageshow',event=>{
  if(!event.persisted) return;
  busy=false;
  if(handed){ // 뒤로 가기로 돌아온 화면: 이미 넘긴 질문과 연결 자료를 다시 보내지 않게 비운다(자료는 프로젝트에 남아 있다).
    handed=false;
    q.value=stored(KEY);
    attachments.clear();
    paintFiles();
    msg();
  }
  controls();
});
})();</script>"""


def mt_text_kb() -> int:
    return MAX_TEXT_BYTES // 1024


def start_html() -> str:
    """시작 화면 본문(상단 틀은 with_switcher가 단다)."""
    e = html.escape
    cards = "".join(f'<button type="button" class="card" data-t="{e(t)}" title="{e(t)}">{e(k)}</button>' for k, t in zip(EXAMPLE_TITLES, EXAMPLES))
    kb, mb = mt_text_kb(), MAX_IMAGE_BYTES // (1024 * 1024)
    formats = (f'지원 형식: 텍스트({", ".join(TEXT_EXT)}) {kb}KB까지, 사진({", ".join(IMAGE_EXT)}) {mb}MB까지. 사진은 보관·참조용입니다. '
               'STEP 형상과 영상은 이 화면에서 받지 않습니다. STEP 형상은 Physics에서 올립니다.')
    return ("<!doctype html><html lang=\"ko\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>ConT</title>"
            f"<style>{_CSS}</style></head><body>"
            '<div class="shell"><aside class="rail" aria-label="작업"><button type="button" id="newtask" class="new">새 프로젝트</button>'
            '<button type="button" id="railtog" aria-expanded="false" aria-controls="recent" style="display:none">최근 작업</button><h2>최근 작업</h2><ul id="recent"><li style="padding:8px 16px;color:#536170;font-size:14px">불러오는 중…</li></ul></aside>'
            '<main class="main"><h1>무엇을 만들거나 알아보고 싶으신가요?</h1>'
            '<div class="composer"><div class="ask" id="ask">'
            f'<textarea id="q" rows="3" aria-label="질문" maxlength="{MAX_TEXT}" placeholder="생각을 적거나, 자료를 보여주세요."></textarea>'   # 보이는 순서(질문 → 자료 추가 → 이어가기)와 Tab 순서를 맞춘다
            '<button type="button" id="attach" aria-describedby="file-guide" disabled>자료 추가</button>'
            f'<input type="file" id="pick-files" hidden multiple accept="{",".join(TEXT_EXT + IMAGE_EXT)}" data-max-refs="{MAX_REFS}" data-max-bytes="{MAX_IMAGE_BYTES}">'
            '<button type="button" id="send" disabled>Studio에서 이어가기</button></div>'
            '<p id="file-guide" class="kinds">텍스트·사진 파일을 놓거나 선택하세요. 사진은 보관·참조용입니다.</p>'
            '<ul id="attached" class="attached" aria-label="질문에 연결한 자료"></ul>'
            '<p class="unlink-note">×는 이 질문에서만 연결을 해제합니다. 프로젝트 자료에는 그대로 남습니다.</p>'
            '<p id="files-summary" role="status" aria-live="polite"></p>'
            '<ul id="files-status" aria-live="polite" aria-label="등록하지 못한 파일"></ul>'
            f'<details class="more" id="files-more"><summary>지원 형식·등록 내역 자세히 보기</summary><ul id="files-log" aria-label="파일별 등록 내역"></ul><p>{e(formats)}</p></details>'
            '<div id="msg" role="status" aria-live="polite"></div></div>'
            f'<details class="examples" id="examples" open><summary>예시</summary><div class="cards" role="group" aria-label="예시">{cards}</div>'
            '<p class="hint">예시를 고르면 요청 문장이 입력칸에 들어갑니다. 고쳐 쓰거나 원하는 일을 자유롭게 적어 주세요.</p></details></main></div>'
            '<dialog id="project-dialog" class="project-dialog" aria-labelledby="project-title">'
            '<form id="project-form"><h2 id="project-title">새 프로젝트</h2>'
            '<label for="project-name">프로젝트 이름</label><input id="project-name" required maxlength="80" autofocus>'
            '<p id="project-error" role="alert"></p><div class="project-actions">'
            '<button type="button" id="project-cancel">취소</button><button type="submit" id="project-create">만들기</button>'
            '</div></form></dialog>'
            f"{_JS}</body></html>")
