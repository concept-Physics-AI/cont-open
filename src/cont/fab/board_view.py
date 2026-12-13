"""FAB 내 작업 화면과 항목 상태 확인. 보드 파일(board.py)은 참조만 저장하므로, 화면에서는 현재 프로젝트의 결과를 조회해 상태를 붙인다."""
from __future__ import annotations

import re
import json
from typing import Any
from urllib.parse import quote

from .board import Board

CSS = """*{box-sizing:border-box}body{margin:0;font:14px/1.55 system-ui,'Noto Sans KR',sans-serif;color:#1f2933}header{padding:12px 18px;border-bottom:1px solid #dde2e7}
h1{font-size:17px;margin:0}header p{margin:2px 0 0;color:#5b6773;font-size:13px}main{max-width:760px;margin:0 auto;padding:16px 18px}
.it{display:grid;grid-template-columns:1fr auto;gap:8px;border:1px solid #dde2e7;border-radius:12px;padding:10px 12px;margin-bottom:10px}
.it h2{font-size:14px;margin:0}.meta{color:#5b6773;font-size:12.5px}.tag{display:inline-block;border:1px solid #c5ccd3;border-radius:999px;padding:0 8px;font-size:12px;margin-right:4px}
.tag.new{border-color:#b45309;color:#b45309}.pvw{display:block;max-width:100%;max-height:150px;border:1px solid #eef0f3;border-radius:8px;margin:0 0 6px;background:#f5f6f8}.nopv{font-size:12.5px;color:#5b6773;margin:0 0 6px}.tag.bad{border-color:#b91c1c;color:#b91c1c}
button,a.b{font:inherit;border:1px solid #c5ccd3;background:#fff;border-radius:8px;padding:5px 10px;min-height:34px;cursor:pointer;text-decoration:none;color:inherit;display:inline-block}
button:focus-visible,a.b:focus-visible{outline:3px solid #2a6df4}.acts{display:flex;flex-wrap:wrap;gap:6px;align-items:flex-start;justify-content:flex-end}
#msg{min-height:22px;color:#b91c1c;margin:8px 0}.empty{color:#5b6773;border:1px dashed #c5ccd3;border-radius:12px;padding:22px;text-align:center}
@media(max-width:560px){.it{grid-template-columns:1fr}.acts{justify-content:flex-start}}"""

JS = r"""
const PJ=new URLSearchParams(location.search).get('project')||'';const $=id=>document.getElementById(id);let REV=0;
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const U=p=>p+(p.includes('?')?'&':'?')+'project='+encodeURIComponent(PJ);
async function load(keep){const r=await fetch(U('/api/fab/board'));const j=await r.json();if(!r.ok){$('list').innerHTML='';$('msg').textContent=j.error||'보드를 불러오지 못했습니다';return}
 REV=j.revision;if(!keep)$('msg').textContent='';const L=j.items;
 if(!L.length){$('list').innerHTML='<div class="empty">담긴 항목이 없습니다. 결과 화면의 “FAB 내 작업에 추가”로 담을 수 있습니다.</div>';return}
 $('list').innerHTML=L.map((it,i)=>{const tags=[];
  tags.push(`<span class="tag">${it.kind==='asset'?'자산':'결과'}</span>`);if(it.pinned_version)tags.push(`<span class="tag">version ${it.pinned_version} 고정</span>`);
  if(it.state==='missing')tags.push('<span class="tag bad">원본을 찾을 수 없음</span>');else if(it.state&&it.state!=='ok'&&it.state!=='unchecked')tags.push(`<span class="tag bad">파일 상태: ${esc(it.state)}</span>`);
  if(it.pin)tags.push(it.state==='ok'?'<span class="tag">고정 참조</span>':`<span class="tag bad">${esc(it.pin_label||'불러올 수 없음')}</span>`);
  if(it.newer)tags.push(`<span class="tag new">이전 결과 · 새 version ${it.newer.version} 있음</span>`);else if(it.stale)tags.push('<span class="tag new">이전 결과 · 현재 구조·조건과 맞지 않음</span>');
  const pv=it.pin?'':it.preview?`<img class="pvw" src="${esc(it.preview)}" alt="${esc(it.title)} 미리보기" loading="lazy">`:(it.kind==='result'&&it.open_url?'<div class="nopv">그림 미리보기 없음 · 열기에서 3D·장면으로 확인합니다</div>':'');
  const src=it.pin&&it.pin_text?`<div class="meta">${esc(it.pin_text)}</div>`:it.pin?`<div class="meta">${it.state==='ok'?`고정 당시 결과 ${esc(String(it.pin_result_id||'').slice(0,8))} · Physics 세션 개정 ${esc(it.current_version)} · 본문 사본에서 읽음(원본이 바뀌어도 그대로)`:'고정 기록을 읽지 못해 값을 보여 주지 않습니다'}</div>`:it.kind==='result'?`<div class="meta">대상 ${esc(it.target||it.ref_id)} · 개정 version ${esc(it.pinned_version||'?')}${it.current_version&&it.current_version!==it.pinned_version?` (지금 최신 ${esc(it.current_version)})`:''}</div>`:'';
  return `<div class="it" data-id="${esc(it.item_id)}"><div>${pv}<h2>${esc(it.title)}</h2><div class="meta">${tags.join('')}</div>${src}</div><div class="acts">
  ${it.open_url?`<a class="b" href="${esc(it.open_url)}">${it.pin?'고정 내용 보기':'열기'}</a>`:''}
  ${it.studio_url?`<a class="b" href="${esc(it.studio_url)}">Studio에서 이 보 보기</a>`:''}
  ${it.newer?`<button data-a="repin" data-i="${i}">새 version으로 바꾸기</button>`:''}
  <button data-a="up" data-i="${i}" ${i===0?'disabled':''} aria-label="위로">↑</button><button data-a="down" data-i="${i}" ${i===L.length-1?'disabled':''} aria-label="아래로">↓</button>
  <button data-a="rm" data-i="${i}">보드에서 빼기</button></div></div>`}).join('');window.ITEMS=L}
async function op(body){const r=await fetch('/api/fab/board',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.assign({project:PJ,expected_revision:REV},body))});
 const j=await r.json();$('msg').textContent='';if(r.status===409){await load(true);$('msg').textContent=j.error+' 목록을 새로 불러왔습니다. 바뀐 내용을 확인한 뒤 다시 시도하세요.';return}if(!r.ok){$('msg').textContent=j.error||'실패했습니다';return}await load()}
$('list').addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;const i=+b.dataset.i,it=window.ITEMS[i];
 if(b.dataset.a==='rm')op({op:'remove',item_id:it.item_id});else if(b.dataset.a==='up')op({op:'move',item_id:it.item_id,to_index:i-1});
 else if(b.dataset.a==='down')op({op:'move',item_id:it.item_id,to_index:i+1});else if(b.dataset.a==='repin')op({op:'repin',item_id:it.item_id,ref_id:it.newer.id,version:it.newer.version})});
load();
"""


def with_project(url: str, project: str | None) -> str:
    """결과 열기 주소에 프로젝트를 붙이는 하나뿐인 함수. 프로젝트가 없는 주소는 기본 프로젝트로 열리므로 항상 명시한다."""
    if not project:
        return url
    return url + ("&" if "?" in url else "?") + "project=" + quote(project, safe="")


def open_url(ref_id: str, rec: dict[str, Any] | None, project: str | None = None) -> str:
    if rec is None:
        return ""
    if ref_id.startswith("str-"):
        u = f"/api/structure/{quote(ref_id)}/view3d" if rec.get("structure_kind") == "beam" else f"/api/structure/{quote(ref_id)}/view.svg"
    elif ref_id.startswith("scn-"):
        u = f"/api/scene/{quote(ref_id)}/view"
    elif ref_id.startswith("img-"):
        u = f"/api/image/{quote(ref_id)}"
    else:
        return ""
    return with_project(u, project)


def check_lineage(sess: Any):
    """repin 검사 함수: 새 결과가 이 프로젝트에서 기존 항목과 같은 계보(root)이고 version이 그 결과의 실제 version일 때만 통과."""
    def check(item: dict[str, Any], ref_id: str, version: int) -> None:
        from .board import BoardError
        vs = sess.versions(item["ref_id"]) or []
        hit = next((v for v in vs if v["id"] == ref_id), None)
        if hit is None:
            raise BoardError("같은 대상의 결과 계보에 없는 결과로는 바꿀 수 없습니다")
        if hit.get("version") != version:
            raise BoardError("결과의 version이 맞지 않습니다")
    return check


def _s8_pin_view(root: Any, project: str, it: dict[str, Any]) -> dict[str, Any]:
    from . import s8_pin as sp
    got = sp.read_s8_pin(root, project, it["ref_id"], revision=it.get("pinned_version"))
    base = {"pin": True, "newer": None, "stale": False, "preview": "", "open_url": "", "pin_kind": "s8"}
    if not got.get("loadable"):
        return {**base, "state": str(got.get("status", "unreadable")), "pin_label": got.get("label"), "target": it["ref_id"], "current_version": it.get("pinned_version")}
    r = got["record"]
    vals = r.get("values") or []
    head = f"{min(vals):.6g} ~ {max(vals):.6g} {r.get('unit') or ''}".strip() if vals else ""
    return {**base, "state": "ok", "pin_label": "고정 참조 · 당시 결과 본문 사본", "target": got.get("record_id"), "current_version": got.get("revision"),
            "pin_text": f"열전도 계산 {got.get('record_id')} · 개정 {got.get('revision')} · {head} · 고정 당시 본문 사본에서 읽음(이후 새 계산이 있어도 그대로, 엔진을 다시 부르지 않음)",
            "pin_sha256": got.get("sha256"), "open_url": with_project("/fab/pin/" + quote(it["ref_id"]), project)}


def _studio_url(sr: Any, project: str | None) -> str:
    """고정한 Physics 결과가 온 Studio 보 결과로 돌아가는 주소(같은 프로젝트·같은 결과 ID). 형식이 맞지 않으면 만들지 않는다."""
    rid = sr.get("id") if isinstance(sr, dict) else None
    if not isinstance(rid, str) or not re.fullmatch(r"str-\d{3,}-[0-9a-f]{12}", rid):
        return ""
    return with_project("/?result=" + quote(rid), project)


def _pin_view(project: str, it: dict[str, Any], root: Any = None) -> dict[str, Any]:
    """`pin-` 항목의 표시 정보. 고정 기록은 바뀌지 않으므로 newer·stale은 없고, 새 계산을 보려면 사용자가 다시 고정한다."""
    from . import s8_pin as sp
    if root is not None and sp.is_s8_pin(root, it["ref_id"]):
        return _s8_pin_view(root, project, it)
    from cont.view.phys3d import pinned_ref as pr
    got = pr.read_pin(project, it["ref_id"], revision=it.get("pinned_version"))
    base = {"pin": True, "newer": None, "stale": False, "preview": "", "open_url": ""}
    if not got.get("loadable"):
        return {**base, "state": str(got.get("status", "unreadable")), "pin_label": got.get("label"), "target": it["ref_id"], "current_version": it.get("pinned_version")}
    src, head = got.get("source") or {}, got.get("headline")
    return {**base, "pin_summary": _pin_summary(got), "pin_title": _pin_title(got), "physics_url": _physics_url(src.get("session_id"), project), "state": "ok", "pin_label": "고정 참조 · 당시 결과 본문 사본", "target": (got.get("studio") or {}).get("target") or it["ref_id"],
            "current_version": got.get("revision"), "pin_headline": head if isinstance(head, (str, int, float)) else (head if isinstance(head, dict) else None),
            "pin_result_id": src.get("result_id"), "pin_sha256": got.get("sha256"), "pin_calculated_at": src.get("calculated_at"),
            "open_url": with_project("/fab/pin/" + quote(it["ref_id"]), project),
            "studio_url": _studio_url((got.get("studio") or {}).get("studio_result"), project)}


def _pin_summary(got: dict[str, Any]) -> dict[str, Any] | None:
    """고정본을 목록 첫 화면에서 읽을 수 있게 값·단위·개정·결과 종류를 뽑는다. 값이 없으면 None(없는 값을 만들지 않는다)."""
    p = got.get("payload") or {}
    defl = (p.get("results") or {}).get("deflection") or {}
    units = got.get("units") or (p.get("units") if isinstance(p, dict) else None) or {}
    out: dict[str, Any] = {"revision": got.get("revision"), "kind": "Physics 계산 결과"}
    if isinstance(defl.get("max_mm"), (int, float)):
        out.update(label="최대 처짐", value=defl["max_mm"], unit=(units or {}).get("deflection", "mm"))
        if isinstance(defl.get("max_at_x_mm"), (int, float)):
            out["at_mm"] = defl["max_at_x_mm"]
    elif isinstance(got.get("headline"), str) and got["headline"]:
        out["label"] = got["headline"]
    return out


def _pin_title(got: dict[str, Any]) -> str:
    """고객용 제목. 내부 id·해시를 제목에 쓰지 않는다(상세 화면에서 볼 수 있다)."""
    defl = ((got.get("payload") or {}).get("results") or {}).get("deflection") or {}
    return "보 처짐 결과" if isinstance(defl.get("max_mm"), (int, float)) else "Physics 계산 결과"


def _physics_url(session_id: Any, project: str | None) -> str:
    """고정 당시의 Physics 세션을 같은 프로젝트에서 다시 여는 주소(열기만 한다: 계산·고정은 늘지 않는다). 세션 id가 형식에 맞지 않으면 빈 값."""
    import re
    if not isinstance(session_id, str) or not re.fullmatch(r"[0-9a-f]{16}", session_id):
        return ""
    return with_project("/physics?session=" + quote(session_id), project)


def view(board: Board, sess: Any) -> dict[str, Any]:
    """보드 내용에 현재 상태를 붙인다: 원본 유무·파일 상태·새 version 여부·열 주소. 보드 파일 자체는 바꾸지 않는다."""
    snap = board.snapshot()
    items = []
    for it in snap["items"]:
        out = dict(it)
        if it["kind"] == "result" and str(it["ref_id"]).startswith("pin-"):
            out.update(_pin_view(snap["project"], it, getattr(sess, "root", None)))                             # 고정 참조: 본문 사본을 읽어 상태를 붙인다(계산·모형·보드 쓰기 없음)
        elif it["kind"] == "result":
            rec = sess.result(it["ref_id"])
            vs = sess.versions(it["ref_id"]) if rec else None
            newest = vs[-1] if vs else None
            out["state"] = "missing" if rec is None else str(rec.get("status", "ok"))
            out["newer"] = {"id": newest["id"], "version": newest.get("version")} if newest and newest["id"] != it["ref_id"] else None
            out["open_url"] = open_url(it["ref_id"], rec, snap["project"])
            out["target"], out["current_version"], out["stale"] = rec.get("root"), rec.get("version"), bool(rec.get("stale"))
            out["preview"] = out["open_url"] if out["open_url"] and (it["ref_id"].startswith("img-") or (it["ref_id"].startswith("str-") and rec.get("structure_kind") != "beam")) else ""
        else:
            out["state"], out["newer"], out["open_url"] = "unchecked", None, ""        # 자산 등록부는 이 경로에 아직 연결되지 않았다
        items.append(out)
    return {"revision": snap["revision"], "project": snap["project"], "items": items}


def page() -> str:
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>FAB 내 작업</title><style>{CSS}</style></head><body>'
            '<header><h1>FAB 내 작업</h1><p>담은 결과는 고정한 version으로 열립니다. 새 version이 생겨도 자동으로 바뀌지 않고, 바꾸기를 누를 때만 바뀝니다. 빼도 원본 결과는 지워지지 않습니다. 이 목록은 프로젝트에 저장된 항목입니다. 브라우저에만 저장된 물리 둘러보기 배치는 <a href="/fab#work">FAB 내 작업 배치</a>에 그대로 있습니다.</p></header>'
            f'<main><div id="msg" role="alert"></div><div id="list"></div></main><script>{JS}</script></body></html>')


def add_script(fab: dict[str, Any]) -> str:
    """결과 보기 화면에 붙이는 'FAB 내 작업에 추가' 버튼의 동작(현재 보는 결과·version을 고정해 담는다)."""
    blob = json.dumps(fab, ensure_ascii=False).replace("</", "<\\/")
    return ("const FAB=" + blob + ";document.getElementById('fabadd').onclick=async()=>{const m=document.getElementById('fabmsg');"
            "const g=await (await fetch('/api/fab/board?project='+encodeURIComponent(FAB.project))).json();"
            "const r=await fetch('/api/fab/board',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({project:FAB.project,op:'add',kind:'result',ref_id:FAB.ref_id,version:FAB.version,title:FAB.title,expected_revision:g.revision})});"
            "const j=await r.json();m.innerHTML=r.ok?'담았습니다. <a href=\"/fab/board?project='+encodeURIComponent(FAB.project)+'\">FAB 내 작업 보기</a>':(j.error||'담지 못했습니다')};")
