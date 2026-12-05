"""공통 결과 목록(읽기 전용 어댑터).

이미지·장면·구조(대화 결과), S8 열전도 계산 기록, FAB 고정 스냅샷을 **기존 저장소에서 읽어** 한 목록으로 합친다.
- 원본 파일을 복사하거나 새 저장 정본을 만들지 않는다. 목록 항목은 기존 저장소의 ID를 가리키는 참조(ref)와 상태만 가진다.
- 읽기 전용이다: S8 엔진·LLM·이미지 생성기를 부르지 않고 계산을 새로 하지 않는다(파일 읽기와 해시 대조만 한다).
- 종류와 출처를 구분한다: 생성 이미지 · 설명용 장면 · 구조 정의 · 열전도 계산(엔진) · 고정 스냅샷. 의미가 다른 결과를 같은 '실제 계산 결과'로 섞지 않는다.
- 프로젝트 범위: 호출한 세션의 프로젝트 폴더만 읽는다(다른 프로젝트·다른 사용자의 폴더는 열지 않는다).
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from cont.dialogue import s8_link
from cont.fab import s8_pin

KINDS = ("image", "scene", "structure", "s8_run", "pin")
LABEL = {"image": "생성 이미지", "scene": "설명용 장면", "structure": "구조 정의", "s8_run": "열전도 계산(엔진)", "pin": "고정 스냅샷"}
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
            "_t": _mtime(sess._file_of(r)),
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
                    "open": {"api": "/api/s8/run/" + rid}, "_t": t})
    return out


def _pin_items(sess: Any) -> list[dict[str, Any]]:
    out = []
    root = sess.root
    if root is None:
        return out
    d = Path(root) / s8_pin.PIN_DIR
    try:
        names = sorted(f for f in os.listdir(d) if _PIN_FILE.match(f))
    except OSError:
        return out
    for fn in names:
        pid = fn[:-5]
        if not s8_pin.is_s8_pin(root, pid):
            continue                                                   # 다른 종류의 고정(Physics)은 이 어댑터의 범위 밖: 읽지 않고 건너뛴다
        got = s8_pin.read_s8_pin(root, sess.project_id, pid)
        t = _mtime(d / fn)
        if not got.get("loadable"):
            out.append({"ref": {"project_id": sess.project_id, "kind": "pin", "id": pid, "revision": None}, "kind": "pin", "kind_label": LABEL["pin"], "title": pid,
                        "status": got.get("status") or "unreadable", "reason": got.get("reason"), "calculated": False, "open": None, "_t": t})
            continue
        out.append({"ref": {"project_id": sess.project_id, "kind": "pin", "id": pid, "revision": got.get("revision")}, "kind": "pin", "kind_label": LABEL["pin"],
                    "title": got["board"]["title"], "status": "ok", "calculated": True, "source_record_id": got.get("record_id"), "sha256": got.get("sha256"),
                    "open": {"api": "/api/fab/pin/" + pid}, "_t": t})
    return out


def unified(sess: Any, kinds: list[str] | None = None, offset: int = 0, limit: int = 24) -> dict[str, Any]:
    """프로젝트의 모든 결과를 최신 순(저장 파일의 수정 시각)으로. kinds로 종류를 거르고 offset·limit으로 쪽을 나눈다."""
    want = [k for k in (kinds or KINDS) if k in KINDS]
    items: list[dict[str, Any]] = []
    if any(k in want for k in ("image", "scene", "structure")):
        items.extend(i for i in _chat_items(sess) if i["kind"] in want)
    if "s8_run" in want:
        items.extend(_s8_items(sess))
    if "pin" in want:
        items.extend(_pin_items(sess))
    items.sort(key=lambda i: (i["_t"], i["ref"]["id"]), reverse=True)
    offset, limit = max(0, int(offset)), min(max(1, int(limit)), PAGE_MAX)
    page = items[offset:offset + limit]
    for i in page:
        i.pop("_t", None)
    counts: dict[str, int] = {}
    for i in items:
        counts[i["kind"]] = counts.get(i["kind"], 0) + 1
    return {"project": sess.project_id, "total": len(items), "offset": offset, "counts": counts, "kinds": want, "results": page,
            "read_only": True, "note": "목록 조회는 계산·모델 호출을 하지 않습니다. 각 항목은 기존 저장소의 ID를 가리키며 이 목록에 사본을 두지 않습니다."}
