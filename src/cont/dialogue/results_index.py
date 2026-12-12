"""공통 결과 목록(읽기 전용 어댑터).

이미지·장면·구조(대화 결과), S8 열전도 계산 기록, FAB 고정 스냅샷을 **기존 저장소에서 읽어** 한 목록으로 합친다.
- 원본 파일을 복사하거나 새 저장 정본을 만들지 않는다. 목록 항목은 기존 저장소의 ID를 가리키는 참조(ref)와 상태만 가진다.
- 읽기 전용이다: S8 엔진·LLM·이미지 생성기를 부르지 않고 계산을 새로 하지 않는다(파일 읽기와 해시 대조만 한다).
- 종류와 출처를 구분한다: 생성 이미지 · 설명용 장면 · 구조 정의 · 열전도 계산(엔진) · 고정 스냅샷. 의미가 다른 결과를 같은 '실제 계산 결과'로 섞지 않는다.
- 프로젝트 범위: 호출한 세션의 프로젝트 폴더만 읽는다(다른 프로젝트·다른 사용자의 폴더는 열지 않는다).
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from cont.dialogue import s8_link


_BACKENDS: dict[str, Any] = {}


def register_backend(name: str, mod: Any) -> None:
    """고정 기록을 읽는 4층 모듈(s8_pin·pinned_ref)이 자신을 등록한다. 3층은 4층을 가져오지 않는다(ARCHITECTURE.md 층 구조)."""
    _BACKENDS[name] = mod


def _b(name: str) -> Any:
    m = _BACKENDS.get(name)
    if m is None:
        raise RuntimeError(f"고정 기록 읽기 모듈 '{name}'이(가) 등록되지 않았습니다 (해당 모듈을 먼저 가져와야 합니다)")
    return m


KINDS = ("image", "scene", "structure", "s8_run", "pin", "physics_pin")
LABEL = {"image": "생성 이미지", "scene": "설명용 장면", "structure": "구조 정의", "s8_run": "열전도 계산(엔진)", "pin": "고정 스냅샷", "physics_pin": "고정 Physics 결과"}
PAGE_MAX = 100
_PIN_FILE = re.compile(r"^pin-[0-9a-f]{24}\.json$")


def _mtime(p: Path | None) -> float:
    try:
        return p.stat().st_mtime if p is not None else 0.0
    except OSError:
        return 0.0


def _chat_items(sess: Any) -> list[dict[str, Any]]:
    out = []
    recs = sess._all_results()
    recs.extend(sess._recovered({r["id"] for r in recs}))
    heads = set(sess._heads(recs).values())
    for r in recs:
        kind = r["kind"]
        st = sess._status(r)
        item = {
            "ref": {"project_id": sess.project_id, "kind": kind, "id": r["id"], "revision": r.get("version")},
            "kind": kind, "kind_label": LABEL[kind], "title": r.get("name") or r.get("prompt") or r["id"],
            "status": st, "latest": r["id"] in heads, "recovered": bool(r.get("recovered")),
            "calculated": False,           # 이미지·장면·구조 정의는 계산 결과가 아니다(구조 안의 계산 표시는 해당 결과 상세에서 본다)
            "open": {"api": {"image": "/api/image/", "scene": "/api/scene/", "structure": "/api/structure/"}[kind] + r["id"]},
            "_t": _mtime(sess._file_of(r)), "_p": sess._file_of(r),
        }
        out.append(item)
    return out


def _s8_items(sess: Any) -> list[dict[str, Any]]:
    out = []
    if sess.root is None:
        return out
    store = s8_link.S8Store(sess.root, sess.project_id)         # 읽기만 한다(디렉터리를 만들지 않는다)
    d = store.dir
    for rid in store._ids():
        st, body, why = store.read(rid)
        t = _mtime(d / (rid + ".json") if d is not None else None)
        if body is None:
            out.append({"ref": {"project_id": sess.project_id, "kind": "s8_run", "id": rid, "revision": None}, "kind": "s8_run", "kind_label": LABEL["s8_run"],
                        "title": rid, "status": st, "reason": why, "calculated": False, "open": None, "_t": t})
            continue
        status = body.get("status")
        out.append({"ref": {"project_id": sess.project_id, "kind": "s8_run", "id": rid, "revision": body.get("revision")}, "kind": "s8_run", "kind_label": LABEL["s8_run"],
                    "title": "열전도 계산 " + rid, "status": "ok" if status == "succeeded" else (status or "unknown"),
                    "calculated": status == "succeeded", "run_id": body.get("run_id"), "release": body.get("release"),
                    "open": {"api": "/api/s8/run/" + rid}, "_t": t, "_p": d / (rid + ".json") if d is not None else None})
    return out


def _physics_pin_item(sess: Any, d: Path, fn: str, pid: str) -> dict[str, Any] | None:
    """Physics 고정 기록을 읽어 목록 항목으로. 다른 스키마의 파일은 None(건너뜀). 열기는 /api/fab/pin/<id>가 아니라 Physics 고정 전용 경로."""
    pinned_ref = _b("pinned_ref")
    p = d / fn
    try:
        if p.is_symlink() or not p.is_file():
            return None
        raw = p.read_bytes()
        doc = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or doc.get("schema") != pinned_ref.PIN_SCHEMA:
        return None
    t = _mtime(p)
    got = pinned_ref.verify_pin_bytes(raw, sess.project_id, pid)
    base = {"kind": "physics_pin", "kind_label": LABEL["physics_pin"], "_t": t}
    if not got.get("loadable"):
        return {**base, "ref": {"project_id": sess.project_id, "kind": "physics_pin", "id": pid, "revision": None}, "title": pid,
                "status": got.get("status") or "unreadable", "reason": got.get("reason"), "calculated": False, "open": None}
    src = got.get("source") or {}
    head = got.get("headline")
    return {**base, "ref": {"project_id": sess.project_id, "kind": "physics_pin", "id": pid, "revision": got.get("revision")},
            "title": pinned_ref.board_entry({"pin_id": pid, "revision": got["revision"], "result_id": str(src.get("result_id") or "")})["title"],
            "status": "ok", "calculated": True, "headline": head if isinstance(head, (str, int, float)) else None, "source_run_id": src.get("run_id"),
            "sha256": got.get("sha256"), "open": {"api": "/api/fab/pin/" + pid}}


def _pin_items(sess: Any) -> list[dict[str, Any]]:
    out = []
    root = sess.root
    if root is None:
        return out
    d = Path(root) / _b("s8_pin").PIN_DIR
    try:
        names = sorted(f for f in os.listdir(d) if _PIN_FILE.match(f))
    except OSError:
        return out
    for fn in names:
        pid = fn[:-5]
        if not _b("s8_pin").is_s8_pin(root, pid):
            item = _physics_pin_item(sess, d, fn, pid)                 # S8 고정이 아니면 Physics 고정인지 확인한다(읽기와 해시 대조만)
            if item is not None:
                out.append(item)
            continue
        got = _b("s8_pin").read_s8_pin(root, sess.project_id, pid)
        t = _mtime(d / fn)
        if not got.get("loadable"):
            out.append({"ref": {"project_id": sess.project_id, "kind": "pin", "id": pid, "revision": None}, "kind": "pin", "kind_label": LABEL["pin"], "title": pid,
                        "status": got.get("status") or "unreadable", "reason": got.get("reason"), "calculated": False, "open": None, "_t": t})
            continue
        out.append({"ref": {"project_id": sess.project_id, "kind": "pin", "id": pid, "revision": got.get("revision")}, "kind": "pin", "kind_label": LABEL["pin"],
                    "title": got["board"]["title"], "status": "ok", "calculated": True, "source_record_id": got.get("record_id"), "sha256": got.get("sha256"),
                    "open": {"api": "/api/fab/pin/" + pid}, "_t": t})
    return out


def collect(sess: Any, kinds: list[str] | None = None, keep_private: bool = False) -> list[dict[str, Any]]:
    """종류별로 모은 전체 항목(쪽 나누기 없음, 최신 순). `_t`(저장 파일 수정 시각)는 지운다. 초안 참조 검사처럼 ID를 정확히 대조할 때 쓴다."""
    want = [k for k in (kinds or KINDS) if k in KINDS]
    items: list[dict[str, Any]] = []
    if any(k in want for k in ("image", "scene", "structure")):
        items.extend(i for i in _chat_items(sess) if i["kind"] in want)
    if "s8_run" in want:
        items.extend(_s8_items(sess))
    if "pin" in want or "physics_pin" in want:
        items.extend(i for i in _pin_items(sess) if i["kind"] in want)
    items.sort(key=lambda i: (i["_t"], i["ref"]["id"]), reverse=True)
    for i in items:
        i.pop("_t", None)
        if not keep_private:
            i.pop("_p", None)
    return items


def resolve_ref(sess: Any, ref: dict[str, Any]) -> str:
    """결과 참조 {kind, id, revision}의 현재 상태. 이 프로젝트 폴더에서만 찾는다.
    ok · missing · changed(저장 기록이 바뀜 또는 요청한 개정과 다름) · ambiguous(kind 없이 ID만 줬는데 종류가 둘 이상) · 그 밖의 저장 상태(failed 등)."""
    kind, rid, rev = ref.get("kind"), ref.get("id"), ref.get("revision")
    if kind in KINDS:
        hits = [i for i in collect(sess, [kind]) if i["ref"]["id"] == rid]
    elif kind == "result":                                   # 옛 FAB 참조(종류 없음): 정확히 하나로 정해질 때만 인정한다
        hits = [i for i in collect(sess) if i["ref"]["id"] == rid]
        if len({i["kind"] for i in hits}) > 1:
            return "ambiguous"
    else:
        return "missing"
    if not hits:
        return "missing"
    it = hits[0]
    st = it["status"]
    if st in ("changed", "tampered", "hash_mismatch"):
        return "changed"
    if st != "ok":
        return str(st)
    cur = it["ref"].get("revision")
    if rev is not None and cur is not None and rev != cur:
        return "changed"
    return "ok"


def unified(sess: Any, kinds: list[str] | None = None, offset: int = 0, limit: int = 24) -> dict[str, Any]:
    """프로젝트의 모든 결과를 최신 순(저장 파일의 수정 시각)으로. kinds로 종류를 거르고 offset·limit으로 쪽을 나눈다."""
    want = [k for k in (kinds or KINDS) if k in KINDS]
    items: list[dict[str, Any]] = []
    if any(k in want for k in ("image", "scene", "structure")):
        items.extend(i for i in _chat_items(sess) if i["kind"] in want)
    if "s8_run" in want:
        items.extend(_s8_items(sess))
    if "pin" in want or "physics_pin" in want:
        items.extend(i for i in _pin_items(sess) if i["kind"] in want)
    items.sort(key=lambda i: (i["_t"], i["ref"]["id"]), reverse=True)
    offset, limit = max(0, int(offset)), min(max(1, int(limit)), PAGE_MAX)
    page = items[offset:offset + limit]
    for i in page:
        i.pop("_t", None)
        i.pop("_p", None)
    counts: dict[str, int] = {}
    for i in items:
        counts[i["kind"]] = counts.get(i["kind"], 0) + 1
    return {"project": sess.project_id, "total": len(items), "offset": offset, "counts": counts, "kinds": want, "results": page,
            "read_only": True, "note": "목록 조회는 계산·모델 호출을 하지 않습니다. 각 항목은 기존 저장소의 ID를 가리키며 이 목록에 사본을 두지 않습니다."}


def ref_identity(sess: Any, ref: dict[str, Any]) -> dict[str, Any]:
    """초안 참조를 작업에 고정할 때 쓰는 신원: {kind, id, revision, status, digest}. digest는 저장 파일 바이트의 SHA-256(고정 스냅샷은 검증한 본문 해시).
    종류 없는 옛 참조(result)는 정확히 하나로 정해질 때만 실제 종류로 풀어 고정한다. 읽기와 해시 대조만 하며 모델·계산을 부르지 않는다."""
    import hashlib
    status = resolve_ref(sess, ref)
    out = {"kind": ref.get("kind"), "id": ref.get("id"), "revision": ref.get("revision"), "status": status, "digest": None}
    if status != "ok":
        return out
    hits = [i for i in collect(sess, [ref["kind"]] if ref.get("kind") in KINDS else None, keep_private=True) if i["ref"]["id"] == ref.get("id")]
    if not hits:
        return {**out, "status": "missing"}
    it = hits[0]
    out["kind"], out["revision"] = it["kind"], it["ref"].get("revision")
    out["title"], out["kind_label"] = it.get("title"), it.get("kind_label")
    if isinstance(it.get("sha256"), str):
        out["digest"] = it["sha256"]
    elif it.get("_p") is not None:
        try:
            out["digest"] = hashlib.sha256(Path(it["_p"]).read_bytes()).hexdigest()
        except OSError:
            out["status"] = "missing"
    return out


def omit_kind(msg: str) -> str:
    """생략 사유 문장을 하나의 종류로 나눈다: char_limit(글자 한도로 줄 제외) · array_values(긴 배열의 개별 값) · array_items(항목 일부만) · string(긴 문장 일부) · depth(깊이·줄 수 한도). 사용자 화면·모델 문맥·실행 기록이 같은 분류를 쓴다."""
    if "글자 한도로 제외" in msg:
        return "char_limit"
    if "개별 값 생략" in msg:
        return "array_values"
    if "앞 5개만" in msg:
        return "array_items"
    if "깊이 또는 줄 수" in msg:
        return "depth"
    return "string"


def omission_summary(c: dict[str, Any]) -> str:
    """ref_content 결과의 생략 상태를 한 문장으로(모델 문맥용). 생략이 없으면 빈 문자열이다."""
    kinds = c.get("omitted_kinds") or []
    if not kinds:
        return ""
    names = {"char_limit": "글자 한도로 뒤쪽 줄 제외", "array_values": "긴 숫자 배열의 개별 값 제외(위치·시각별 값은 없음)", "array_items": "목록 항목 일부만", "string": "긴 문장 일부만", "depth": "깊은 구조·줄 수 한도로 일부 제외"}
    return " · ".join(names[k] for k in kinds if k in names)


CONTENT_REF_MAX = 3000          # 자료 하나가 문맥에 차지하는 글자 상한(넘으면 어디까지 줬는지 표시한다)
SUMMARY_VERSION = "ref-summary-v2"   # 요약 방식이 바뀌면 올린다. 실행 기록에 남겨 어떤 요약으로 답했는지 추적한다
ARRAY_FULL_MAX = 64             # 이 개수 이하의 숫자 배열은 값을 모두 준다(특정 위치·시각 질의에 답하려면 대응이 필요하다)
_ESSENTIAL = ("headline", "unit", "coord_unit", "status", "release", "validation", "limits", "method", "assumptions")
_SKIP = ("sha256", "digest", "code_sha", "token", "secret")
# 우선 보존할 필드(앞쪽일수록 먼저). 조건 → 단위 → 핵심 결과 → 시간/위치 → 방법/한계 순.
_PRIORITY = ("headline", "input", "conditions", "unit", "coord_unit", "status", "values", "payload", "time", "times",
             "coords", "release", "run_id", "validation", "limits", "method", "assumptions", "warnings")


def _prio(k: Any) -> tuple[int, str]:
    ks = str(k).lower()
    for i, p in enumerate(_PRIORITY):
        if ks == p or ks.startswith(p):
            return (i, ks)
    return (len(_PRIORITY), ks)


def _num(x: Any) -> str:
    return f"{x:.6g}"


def _summ(o: Any, out: list[str], path: str = "", depth: int = 0, omit: list[str] | None = None) -> None:
    """자료 본문을 '경로: 값' 줄로 펼친다(우선순위 필드 먼저). 짧은 숫자 배열은 모든 값을, 긴 배열은 개수·범위·처음·끝 값과
    '개별 값 미제공'을 적는다. 깊이·항목 생략은 omit에 남긴다. 읽기만 한다."""
    omit = omit if omit is not None else []
    if depth > 4 or len(out) > 400:
        omit.append(f"{path}: 깊이 또는 줄 수 한도로 생략")
        return
    if isinstance(o, dict):
        for k in sorted(o, key=_prio):
            if any(s in str(k).lower() for s in _SKIP):
                continue
            _summ(o[k], out, f"{path}.{k}" if path else str(k), depth + 1, omit)
    elif isinstance(o, (list, tuple)):
        nums = [x for x in o if isinstance(x, (int, float)) and not isinstance(x, bool)]
        if o and len(nums) == len(o):
            if len(o) <= ARRAY_FULL_MAX:
                out.append(f"{path}: 숫자 {len(o)}개, 값 [" + ", ".join(_num(x) for x in o) + "] (순서는 같은 자료의 시간·좌표 배열과 대응)")
            else:
                out.append(f"{path}: 숫자 {len(o)}개, 최소 {_num(min(o))}, 최대 {_num(max(o))}, 처음 {_num(o[0])}, 끝 {_num(o[-1])} (개별 위치·시각의 값은 제공하지 않음)")
                omit.append(f"{path}: 숫자 {len(o)}개 중 개별 값 생략")
        else:
            out.append(f"{path}: 항목 {len(o)}개")
            for i, v in enumerate(list(o)[:5]):
                _summ(v, out, f"{path}[{i}]", depth + 1, omit)
            if len(o) > 5:
                omit.append(f"{path}: 항목 {len(o)}개 중 앞 5개만")
    elif isinstance(o, str):
        out.append(f"{path}: " + (o if len(o) <= 200 else o[:200] + f"…(글자 {len(o)}개 중 200개만)"))
        if len(o) > 200:
            omit.append(f"{path}: 글자 {len(o)}개 중 200개만")
    elif o is not None:
        out.append(f"{path}: {o}")


def ref_content(sess: Any, ref: dict[str, Any]) -> dict[str, Any]:
    """검증을 통과한 자료 하나의 실제 내용(조건·결과값·단위·한계)을 문맥용 글로 돌려준다.
    {text, truncated, source, content_sha, summary_version, omitted, total_chars}. content_sha는 요약에 쓴 본문(정규화 JSON)의 SHA-256이다.
    이 서버의 프로젝트 폴더에서만 읽고 모델·계산을 부르지 않는다. 읽지 못하면 text는 비고 reason을 준다(내용을 읽은 것처럼 쓰지 않는다)."""
    import hashlib
    import json as _json
    kind, rid = ref.get("kind"), ref.get("id")
    body: Any = None
    source = ""
    bound: str | None = None       # 요약에 쓴 바이트(또는 검증을 통과한 본문)의 해시. 접수 때 고정한 digest와 같아야 한다(같은 읽기에서 나온 값)
    bound_how = "record_immutable"  # 이미지·장면·구조는 대화 기록(불변 턴 데이터)에서 읽는다: 파일 해시가 아니라 기록 자체를 쓴다
    try:
        if kind == "s8_run":
            d_ = s8_link.S8Store(sess.root, sess.project_id).dir
            p_ = (d_ / (rid + ".json")) if d_ is not None and isinstance(rid, str) and s8_link.RID.match(rid) else None
            if p_ is None or p_.is_symlink() or not p_.is_file():
                st, rec, why = "missing", None, "그 엔진 결과가 이 프로젝트에 없습니다"
            else:
                raw_ = p_.read_bytes()                              # 바이트를 한 번만 읽고 해시와 본문을 같은 바이트에서 만든다
                st, rec, why = s8_link.parse_record(raw_)
                bound, bound_how = hashlib.sha256(raw_).hexdigest(), "file_bytes_sha256"
            body, source = ({k: rec.get(k) for k in ("status", "release", "input", "unit", "coord_unit", "coords", "values", "validation", "run_id")} if rec else None), "S8 열전도 계산 기록"
        elif kind == "pin":
            got = _b("s8_pin").read_s8_pin(sess.root, sess.project_id, rid)
            rec = got.get("record") if got.get("loadable") else None
            body, source = ({k: rec.get(k) for k in ("input", "unit", "coord_unit", "coords", "values", "validation", "release")} if rec else None), "S8 고정 스냅샷(당시 본문 사본)"
            if rec:
                bound, bound_how = got.get("sha256"), "verified_body_sha256"
        elif kind == "physics_pin":
            got = _b("pinned_ref").read_pin_in(sess.root, sess.project_id, rid)
            body, source = ({"headline": got.get("headline"), "conditions": got.get("conditions"), "payload": got.get("payload"), "validation": got.get("validation")} if got.get("loadable") else None), "Physics 고정 결과(당시 본문 사본)"
            if got.get("loadable"):
                bound, bound_how = got.get("sha256"), "verified_body_sha256"
        elif kind in ("image", "scene", "structure"):
            r = sess.result(rid)
            body, source = ({k: v for k, v in r.items() if k not in ("file", "path", "b64", "svg", "png", "data")} if r else None), {"image": "생성 이미지 기록", "scene": "설명용 장면 기록", "structure": "구조 정의 기록"}[kind]
    except Exception as e:                                         # 읽기 실패는 정상 내용으로 쓰지 않는다
        return {"text": "", "truncated": False, "source": source, "reason": type(e).__name__}
    if body is None:
        return {"text": "", "truncated": False, "source": source, "reason": "내용을 읽지 못했습니다"}
    try:
        csha = hashlib.sha256(_json.dumps(body, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        csha = None
    lines: list[str] = []
    omit: list[str] = []
    if isinstance(body, dict):                                     # 단위·상태·검증·방법 같은 짧은 핵심 필드는 긴 입력보다 먼저 자리를 잡는다
        parts: dict[Any, list[str]] = {}
        for k in sorted(body, key=_prio):
            if any(x in str(k).lower() for x in _SKIP):
                continue
            seg: list[str] = []
            _summ(body[k], seg, str(k), 1, omit)
            parts[k] = seg
        ess = [k for k in parts if str(k).lower() in _ESSENTIAL]
        rest = [k for k in parts if k not in ess]
        big = [k for k in rest if sum(len(x) for x in parts[k]) > CONTENT_REF_MAX // 3]       # 한 필드가 예산의 1/3을 넘으면 뒤로 보낸다(짧은 핵심 결과가 밀리지 않게)
        for k in ess + [k for k in rest if k not in big] + big:
            lines.extend(parts[k])
    else:
        _summ(body, lines, omit=omit)
    kept: list[str] = []
    used = 0
    for ln in lines:                                               # 줄 단위로만 자른다(값 중간에서 끊지 않는다). 우선순위가 높은 줄이 앞에 있다
        if used + len(ln) + 1 > CONTENT_REF_MAX and kept:
            break
        kept.append(ln)
        used += len(ln) + 1
    cut_lines = len(lines) - len(kept)
    if cut_lines:
        omit.append(f"뒤쪽 {cut_lines}줄이 글자 한도로 제외됨(제외된 첫 줄: {lines[len(kept)].split(':', 1)[0]})")
    total = sum(len(x) + 1 for x in lines)
    omit = omit[:40]
    kinds = sorted({omit_kind(m) for m in omit})
    return {"text": "\n".join(kept), "truncated": bool(omit), "omitted_kinds": kinds, "source": source, "total_chars": total,
            "content_sha": csha, "summary_version": SUMMARY_VERSION, "omitted": omit,
            "bound_digest": bound, "bound_how": bound_how}


def asset_identity(reg: Any, aid: Any) -> dict[str, Any]:
    """자산 참조의 신원 {kind, id, revision, status, digest, title}. 파일 해시를 등록 기록과 다시 대조해 ok일 때만 digest를 준다.
    해시를 기록하지 않았거나(unchecked) 파일이 바뀌었으면 ok가 아니다(검증 안 된 자산을 고정본으로 통과시키지 않는다). 읽기만 하며 계산하지 않는다."""
    out: dict[str, Any] = {"kind": "asset", "id": aid, "revision": None, "status": "missing", "digest": None}
    if reg is None or not isinstance(aid, str) or aid not in reg.assets:
        return out
    a = reg.assets[aid]
    try:
        f = reg.status(aid).get("file")
    except Exception:
        f = "missing"
    out["title"] = getattr(a, "name", None) or getattr(a, "title", None) or aid
    if f == "ok" and a.sha256:
        return {**out, "status": "ok", "digest": a.sha256}
    return {**out, "status": "changed" if f == "changed" else ("unverified" if f == "unchecked" else "missing")}
