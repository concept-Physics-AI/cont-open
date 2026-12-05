"""Physics 결과를 FAB 보드에 올리는 '고정 참조(pinned reference)' 기록 (공유 상태 연결 U4의 서버 쪽 준비).

기록은 지문(해시)만이 아니라 **그 시점의 결과 본문 사본**을 함께 담는다. 그래서 원본 Physics 산출물이 바뀌거나 지워져도 고정 시점의 값을 되살릴 수 있고,
기록 파일이 바뀌거나 본문 사본이 맞지 않으면 "불러올 수 없음"으로 알린다(지문만으로 복원 가능하다고 주장하지 않는다).

위치·모양
- Studio 프로젝트 폴더의 `fab_pins/pin-<해시24>.json`. 내용 주소(content-addressed)이고 한 번 쓰면 바꾸지 않는다(같은 내용을 다시 쓰면 그대로 두고, 다른 내용이 같은 이름이면 거절한다).
- 파일 = `{"schema", "body": 기록, "sha256": 기록 본문의 sha256}`. pin ID = `"pin-" + sha256[:24]`.
- 기존 `fab_board.json`은 바꾸지 않는다. 보드 항목은 기존 모양 그대로 `kind="result"`, `ref_id=<pin ID>`(보드 ref_id 형식 `[A-Za-z0-9._-]{1,80}`에 맞음), `pinned_version=<Physics 세션 revision>`(1 이상 정수)이다.
- 읽기는 ID·개정·해시로만 한다(경로 인자 없음). 쓰기는 이 모듈의 `pin_result` 한 곳이다. 계산·모형 호출·보드 쓰기를 하지 않는다(보드에 올리는 것은 호출한 쪽이 `board_entry`로 `Board.add`를 부른다).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from cont.view.phys3d import fem_store, ref_reader as rr

PIN_SCHEMA = "cont.fab.pinned_result/1"
PIN_DIR = "fab_pins"
PIN_PREFIX = "pin-"
_PIN_ID = re.compile(r"^pin-[0-9a-f]{24}$")
_ROLES = ("current", "current_prior", "prev", "compare")
UNLOADABLE = "불러올 수 없음"


def _digest(o: Any) -> str:
    return hashlib.sha256(json.dumps(o, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _bad(status: str, reason: str, **kw: Any) -> dict[str, Any]:
    return {"status": status, "loadable": False, "label": f"{UNLOADABLE}: {reason}", "reason": reason, **kw}


def _dir_for(project_id: str) -> tuple[Path | None, dict[str, Any] | None]:
    proj, err = rr._project_dir(project_id)
    if err is not None:
        return None, err
    p, why = rr._resolve(rr._studio_root(), *proj, PIN_DIR)
    if p is None:
        return None, rr._out(rr.REJECTED if why == "rejected" else rr.MISSING, reason="고정 참조 폴더 경로를 열 수 없습니다")
    return p, None


def pin_result(project_id: str, session_id: str, *, role: str = "current", revision: int | None = None, session_sha256: str | None = None,
               pinned_at: str | None = None) -> dict[str, Any]:
    """Physics 세션의 결과(기본 current)를 고정 참조 기록으로 쓴다. 세션이 그 프로젝트에 연결돼 있고(`link.project_id`), 개정·해시가 맞고, 산출물이 읽혀야 한다.
    pinned_at은 호출한 쪽이 주는 시각 문자열(주지 않으면 기록에 넣지 않아 같은 입력이 같은 pin ID가 된다)."""
    if role not in _ROLES:
        return _bad(rr.BAD_REF, "결과 역할이 올바르지 않습니다")
    sess = rr.read_session(session_id, revision=revision, sha256=session_sha256)
    if sess["status"] not in (rr.OK,):
        return _bad(sess["status"], "세션을 요청한 개정·해시로 읽지 못했습니다: " + str(sess.get("reason")))
    link = sess.get("link") or {}
    if link.get("project_id") != project_id:
        return _bad(rr.REJECTED, "이 세션은 그 프로젝트에 연결되어 있지 않습니다(다른 프로젝트의 결과는 올리지 않습니다)")
    ptr = (sess.get("result_refs") or {}).get(role)
    if not isinstance(ptr, dict) or not ptr.get("run_id"):
        return _bad(rr.MISSING, f"세션에 {role} 결과가 없습니다")
    st, bundle = fem_store.read({"run_id": ptr["run_id"], "sha256": ptr.get("sha256")})
    if st != "ok" or bundle is None:
        return _bad(st, "Physics 결과 산출물을 읽지 못했습니다")
    d, err = _dir_for(project_id)
    if d is None:
        return _bad(err["status"], str(err.get("reason")))
    rec = {"schema": PIN_SCHEMA, "project_id": project_id,
           "source": {"kind": "phys3d_result", "session_id": session_id, "session_revision": sess["revision"], "session_sha256": sess["session_sha256"], "role": role,
                      "run_id": bundle["run_id"], "result_id": bundle["result_id"], "artifact_sha256": hashlib.sha256(fem_store._raw(bundle).encode()).hexdigest(),
                      "payload_sha256": bundle["payload_sha256"], "cad_version": bundle.get("cad_version"), "calculated_at": bundle.get("calculated_at")},
           "studio": {k: link.get(k) for k in ("studio_result", "world", "target") if link.get(k) is not None},
           "conditions": bundle.get("conditions"), "solver": bundle.get("solver"), "units": bundle.get("units"), "headline": bundle.get("headline"),
           "validation": {"manufacturing_validated": False, "trained_model": False, "human_approval_required": True},
           "body": bundle, "restorable_from": "embedded_body"}
    if pinned_at:
        rec["pinned_at"] = str(pinned_at)
    sha = _digest(rec)
    pid = PIN_PREFIX + sha[:24]
    raw = json.dumps({"schema": PIN_SCHEMA, "body": rec, "sha256": sha}, ensure_ascii=False).encode("utf-8")
    path = d / (pid + ".json")
    if path.exists() or os.path.islink(path):
        if os.path.islink(path) or hashlib.sha256(path.read_bytes()).hexdigest() != hashlib.sha256(raw).hexdigest():
            return _bad(rr.HASH_MISMATCH, "같은 이름의 고정 기록이 이미 있고 내용이 다릅니다(덮어쓰지 않았습니다)")
    else:
        d.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f".{pid}.", suffix=".tmp", dir=str(d))
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    got = read_pin(project_id, pid)                                   # 쓴 파일을 다시 읽어 확인한 뒤에만 참조로 내준다
    if got["status"] != rr.OK:
        return _bad(got["status"], "고정 기록을 쓴 뒤 다시 읽지 못했습니다: " + str(got.get("reason")))
    return {"status": rr.OK, "loadable": True, "pin_id": pid, "sha256": sha, "project_id": project_id, "revision": sess["revision"], "result_id": bundle["result_id"],
            "board": board_entry({"pin_id": pid, "revision": sess["revision"], "headline": bundle.get("headline"), "result_id": bundle["result_id"]})}


def board_entry(pin: dict[str, Any]) -> dict[str, Any]:
    """기존 `fab.board.Board.add(kind, ref_id, version, title, expected_revision)`에 그대로 넘길 인자(보드 형식은 바뀌지 않는다)."""
    title = f"Physics 보 결과 {pin.get('result_id', '')[:8]} (개정 {pin['revision']})"
    return {"kind": "result", "ref_id": pin["pin_id"], "version": pin["revision"], "title": title}


def read_pin(project_id: str, pin_id: str, *, revision: int | None = None, sha256: str | None = None) -> dict[str, Any]:
    """고정 참조를 (프로젝트 ID, pin ID)로 읽는다. 개정 = 고정한 Physics 세션 revision, 해시 = 기록 본문 sha256.
    상태: ok · missing · hash_mismatch(파일·본문 사본이 맞지 않음 / 요청 해시·개정이 다름) · unreadable · unsupported_schema · bad_ref · rejected. ok가 아니면 `loadable`=False이고 본문을 돌려주지 않는다."""
    if not isinstance(project_id, str) or not rr._PROJECT.match(project_id) or not isinstance(pin_id, str) or not _PIN_ID.match(pin_id) or rr._bad_rev(revision) or rr._bad_sha(sha256):
        return _bad(rr.BAD_REF, "프로젝트 ID·pin ID·개정·해시의 형식이 맞지 않습니다")
    d, err = _dir_for(project_id)
    if d is None:
        return _bad(err["status"], str(err.get("reason")))
    p, why = rr._resolve(rr._studio_root(), *rr._project_dir(project_id)[0], PIN_DIR, pin_id + ".json")
    if p is None:
        return _bad(rr.REJECTED if why == "rejected" else rr.MISSING, "고정 기록 경로를 열 수 없습니다")
    raw = rr._read_bytes(p)
    if raw is None:
        return _bad(rr.MISSING if not p.exists() else rr.UNREADABLE, "고정 기록 파일이 없거나 읽을 수 없습니다")
    return verify_pin_bytes(raw, project_id, pin_id, revision=revision, sha256=sha256)


def verify_pin_bytes(raw: bytes, project_id: str, pin_id: str, *, revision: int | None = None, sha256: str | None = None) -> dict[str, Any]:
    """고정 기록 파일의 바이트를 검증한다(스키마·자기 해시·ID·프로젝트·본문 사본 해시). Studio 저장 루트 환경변수에 기대지 않아 호출한 쪽이 이미 권한 확인한 폴더의 파일을 읽을 때 쓴다."""
    try:
        doc = json.loads(raw.decode("utf-8"))
        rec, sha = doc["body"], doc["sha256"]
        if not isinstance(rec, dict) or not isinstance(sha, str):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return _bad(rr.UNREADABLE, "고정 기록의 형식이 깨졌습니다")
    if doc.get("schema") != PIN_SCHEMA or rec.get("schema") != PIN_SCHEMA:
        return _bad(rr.UNSUPPORTED, f"알 수 없는 고정 기록 형식입니다: {doc.get('schema')!r}")
    if _digest(rec) != sha or pin_id != PIN_PREFIX + sha[:24]:
        return _bad(rr.HASH_MISMATCH, "고정 기록이 자기 해시나 ID와 맞지 않습니다(바뀐 파일)")
    if rec.get("project_id") != project_id:
        return _bad(rr.HASH_MISMATCH, "고정 기록의 프로젝트가 요청한 프로젝트와 다릅니다")
    body, src = rec.get("body"), rec.get("source")
    if not isinstance(body, dict) or not isinstance(src, dict):
        return _bad(rr.UNREADABLE, "고정 기록에 결과 본문 사본이 없습니다")
    if (hashlib.sha256(fem_store._raw(body).encode()).hexdigest() != src.get("artifact_sha256")
            or hashlib.sha256(fem_store._raw(body.get("payload")).encode()).hexdigest() != body.get("payload_sha256") or body.get("payload_sha256") != src.get("payload_sha256")):
        return _bad(rr.HASH_MISMATCH, "결과 본문 사본이 고정 당시의 산출물 해시와 맞지 않습니다(사본이 바뀜)")
    if sha256 is not None and sha256 != sha:
        return _bad(rr.HASH_MISMATCH, "요청한 해시가 고정 기록의 해시와 다릅니다", expected_sha256=sha256)
    if revision is not None and revision != src.get("session_revision"):
        return _bad(rr.HASH_MISMATCH, f"요청한 개정 {revision}이 고정한 개정 {src.get('session_revision')}과 다릅니다")
    return {"status": rr.OK, "loadable": True, "pin_id": pin_id, "sha256": sha, "project_id": project_id, "revision": src.get("session_revision"), "source": dict(src),
            "studio": rec.get("studio"), "conditions": rec.get("conditions"), "headline": rec.get("headline"), "validation": rec.get("validation"),
            "payload": body["payload"], "pinned_at": rec.get("pinned_at"), "restorable_from": "embedded_body"}


def read_pin_in(root: Any, project_id: str, pin_id: str, *, revision: int | None = None, sha256: str | None = None) -> dict[str, Any]:
    """호출한 쪽이 권한을 확인한 프로젝트 폴더(root)의 고정 기록을 읽는다. 환경 변수의 Studio 저장 루트를 쓰지 않는다. 링크·폴더 밖 경로는 열지 않는다."""
    if root is None or not isinstance(pin_id, str) or not _PIN_ID.match(pin_id) or not isinstance(project_id, str) or not rr._PROJECT.match(project_id):
        return _bad(rr.BAD_REF, "프로젝트 ID·pin ID의 형식이 맞지 않거나 프로젝트 폴더가 없습니다")
    p = Path(root) / PIN_DIR / (pin_id + ".json")
    try:
        if p.is_symlink() or not p.is_file():
            return _bad(rr.MISSING, "고정 기록 파일이 없습니다")
        raw = p.read_bytes()
    except OSError:
        return _bad(rr.UNREADABLE, "고정 기록 파일을 읽을 수 없습니다")
    return verify_pin_bytes(raw, project_id, pin_id, revision=revision, sha256=sha256)


def read_board_pin(project_id: str, item_id: str, *, revision: int | None = None, sha256: str | None = None) -> dict[str, Any]:
    """보드 항목(`fb-…`)을 읽고 그것이 가리키는 고정 참조까지 읽는다. 항목의 pinned_version이 고정 개정과 같아야 ok다.
    pin이 아닌 항목(Studio 결과·자산)은 status `not_a_pin`을 돌려준다(이 모듈의 대상이 아니다)."""
    it = rr.read_board_item(project_id, item_id, revision=revision, sha256=sha256)
    if it["status"] not in (rr.OK,):
        return _bad(it["status"], "보드 항목을 읽지 못했습니다: " + str(it.get("reason")), board=it)
    item = it["item"]
    if item.get("kind") != "result" or not str(item.get("ref_id", "")).startswith(PIN_PREFIX):
        return {"status": "not_a_pin", "loadable": False, "label": "고정 참조가 아닌 보드 항목입니다", "item": item}
    got = read_pin(project_id, item["ref_id"], revision=item.get("pinned_version"))
    got["item"] = item
    return got


def render_html(got: dict[str, Any], back_url: str = "", studio_url: str = "") -> str:
    """고정된 Physics 결과를 읽기 전용으로 보여 주는 화면: 고정 본문 사본의 값·단위·조건·근거만 쓴다. 계산·엔진 호출 없음, 최신 세션 값으로 바꾸지 않는다."""
    import html as _h
    e = _h.escape
    head = ('<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>고정된 Physics 결과</title>'
            '<style>body{font:16px/1.6 system-ui,"Noto Sans KR",sans-serif;color:#1d2a33;background:#fff;margin:0}main{max-width:760px;margin:0 auto;padding:20px}table{border-collapse:collapse;width:100%}'
            'th,td{border:1px solid #dbe3e8;padding:6px 10px;text-align:left;font-size:14px;vertical-align:top;overflow-wrap:anywhere;word-break:break-word}th{background:#f3f6f8;width:34%}'
            '.tag{display:inline-block;border:1px solid #1f6f78;color:#1f6f78;border-radius:10px;padding:0 8px;font-size:13px;margin-right:6px}.m{color:#5a6670;font-size:14px}h2{font-size:16px;margin:22px 0 6px}a{color:#1f6f78}'
            'details summary{cursor:pointer;min-height:44px;display:flex;align-items:center}</style></head><body><main>')
    back = f'<p><a href="{e(back_url)}">FAB 내 작업으로 돌아가기</a></p>' if back_url else ""
    if not got.get("loadable"):
        return head + f'<h1 style="font-size:20px">고정 결과를 열 수 없습니다</h1><p>{e(str(got.get("reason") or got.get("status") or ""))}</p><p>값을 보여 주지 않으며 최신 결과로 대신하지 않습니다.</p>{back}</main></body></html>'
    p, src, studio = got.get("payload") or {}, got.get("source") or {}, got.get("studio") or {}
    units = p.get("units") if isinstance(p.get("units"), dict) else {}
    defl = ((p.get("results") or {}).get("deflection") or {})

    def row(k: str, v: Any) -> str:
        return f"<tr><th>{e(k)}</th><td>{e('기록 없음' if v is None or v == '' else str(v))}</td></tr>"
    res = "".join([row("요약", got.get("headline")), row("최대 처짐", (f"{defl['max_mm']:.6g} {units.get('deflection', 'mm')}" if isinstance(defl.get("max_mm"), (int, float)) else None)),
                   row("최대 처짐 위치", (f"{defl['max_at_x_mm']:.6g} {units.get('length', 'mm')}" if isinstance(defl.get("max_at_x_mm"), (int, float)) else None))])
    cond = "".join(row(str(k), v) for k, v in (got.get("conditions") or {}).items())
    unit_line = ", ".join(f"{k} {v}" for k, v in units.items()) or "기록 없음"
    sr = studio.get("studio_result") or {}
    back_studio = f'<p><a href="{e(studio_url)}">원본 구조 결과 열기(Studio)</a> <span class="m">· 이 화면은 고정된 계산 결과이고 위 링크는 원본 형상입니다</span></p>' if studio_url else ""
    ev = (row("고정 ID", got.get("pin_id")) + row("고정 기록 sha256", got.get("sha256")) + row("프로젝트", got.get("project_id")) + row("세션 / 개정", f"{src.get('session_id')} / {src.get('session_revision')}")
          + row("실행 번호(run_id)", src.get("run_id")) + row("결과 ID", src.get("result_id")) + row("결과 본문 sha256", src.get("artifact_sha256")) + row("결과 값 sha256", src.get("payload_sha256"))
          + row("원본 구조 결과", f"{sr.get('id')} 개정 {sr.get('version')}" if sr else None) + row("고정한 시각", got.get("pinned_at")))
    return (head + f'<h1 style="font-size:22px;margin:0 0 6px">고정된 {e(str(p.get("kind") or "Physics"))} 결과 · 개정 {e(str(got.get("revision")))}</h1>'
            '<p><span class="tag">읽기 전용</span><span class="tag">고정 당시 본문 사본</span></p>'
            '<p class="m">고정한 순간의 값·단위·조건을 그대로 보여 줍니다. 이 화면은 계산하지 않았고, 이후 바뀐 세션의 값으로 대신하지 않습니다. 새 검토로 이어가려면 Physics에서 복제하세요.</p>'
            f'<h2>결과</h2><table>{res}</table><h2>조건</h2><table>{cond}</table><p class="m">단위: {e(unit_line)}</p>{back_studio}'
            f'<details><summary>근거와 식별자(ID·해시 전체)</summary><table>{ev}<tr><th>검증 상태</th><td>제조 현장 검증 아님 · 학습 모델 아님 · 사람 승인 필요</td></tr></table></details>{back}</main></body></html>')
