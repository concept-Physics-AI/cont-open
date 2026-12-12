"""S8 열전도 결과를 FAB 보드에 올리는 고정 참조(pin). Physics 결과용 `cont.view.phys3d.pinned_ref`와 같은 규칙을 S8 저장 기록에 적용한다.

- 고정 = 그 시점의 S8 저장 기록 **본문 사본**(입력 조건·결과 좌표·값·배포본·해시·실행 이력)을 프로젝트 폴더 `fab_pins/pin-<해시24>.json`에 내용 주소로 쓴다.
  한 번 쓰면 바꾸지 않는다(같은 내용이면 같은 ID, 다른 내용이 같은 이름이면 거절). 이후 S8 기록이 바뀌거나 새 개정이 생겨도 고정 본문이 그대로 열린다.
- 읽기는 ID로만 한다(경로 인자 없음). 스키마·해시·결과 값 해시가 맞지 않으면 "불러올 수 없음"이며 값을 돌려주지 않는다(최신 결과로 바꿔치지 않는다).
- 읽기·화면 그리기는 엔진을 부르지 않고 계산하지 않으며 어떤 것도 쓰지 않는다. 쓰는 곳은 `pin_s8` 한 곳이다.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

SCHEMA = "cont.fab.pinned_s8/1"
PIN_DIR = "fab_pins"
_PIN_ID = re.compile(r"^pin-[0-9a-f]{24}$")
UNLOADABLE = "불러올 수 없음"


def _digest(o: Any) -> str:
    return hashlib.sha256(json.dumps(o, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _bad(status: str, reason: str, **kw: Any) -> dict[str, Any]:
    return {"status": status, "loadable": False, "label": f"{UNLOADABLE}: {reason}", "reason": reason, **kw}


def _dir(root: Path | str | None) -> Path | None:
    return Path(root) / PIN_DIR if root is not None else None


def is_s8_pin(root: Path | str | None, pin_id: str) -> bool:
    """고정 파일의 스키마가 S8 고정인지(파일을 읽기만 한다). Physics 고정과 갈라 읽는 데 쓴다."""
    d = _dir(root)
    if d is None or not _PIN_ID.match(str(pin_id)):
        return False
    p = d / (pin_id + ".json")
    try:
        return p.is_file() and not p.is_symlink() and json.loads(p.read_text(encoding="utf-8")).get("body", {}).get("schema") == SCHEMA
    except (OSError, ValueError, AttributeError):
        return False


def pin_s8(root: Path | str | None, project_id: str, record_id: str, store: Any) -> dict[str, Any]:
    """저장된 S8 결과(성공한 것)를 고정 참조로 쓴다. store는 `S8Store`. 성공하지 않았거나 읽을 수 없으면 쓰지 않는다."""
    d = _dir(root)
    if d is None:
        return _bad("no_storage", "저장 폴더가 없는 임시 세션에서는 고정할 수 없습니다")
    st, rec, why = store.read(record_id)
    if rec is None or st != "ok":
        return _bad(st, why or "엔진 결과를 읽지 못했습니다")
    if rec.get("status") != "succeeded" or not rec.get("values"):
        return _bad("not_succeeded", "성공한 계산 결과만 고정할 수 있습니다")
    body = {"schema": SCHEMA, "kind": "s8_run", "project_id": project_id, "record_id": record_id, "revision": rec.get("revision"),
            "source_record_sha256": _digest(rec), "record": rec}
    sha = _digest(body)
    pid = "pin-" + sha[:24]
    path = d / (pid + ".json")
    doc = {"body": body, "sha256": sha}
    d.mkdir(parents=True, exist_ok=True)
    if path.exists():
        got = read_s8_pin(root, project_id, pid)
        if got.get("loadable") and got.get("sha256") == sha:
            return {**got, "created": False}
        return _bad("conflict", "같은 이름의 다른 고정 기록이 있어 쓰지 않았습니다")
    fd, tmp = tempfile.mkstemp(prefix=".pin.", suffix=".tmp", dir=str(d))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    out = read_s8_pin(root, project_id, pid)
    return {**out, "created": True}


def read_s8_pin(root: Path | str | None, project_id: str, pin_id: str, revision: int | None = None) -> dict[str, Any]:
    d = _dir(root)
    if d is None or not isinstance(pin_id, str) or not _PIN_ID.match(pin_id):
        return _bad("bad_ref", "고정 참조 ID가 올바르지 않습니다")
    p = d / (pin_id + ".json")
    if not p.is_file() or p.is_symlink():
        return _bad("missing", "고정 기록이 없습니다")
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
        body, sha = doc["body"], doc["sha256"]
    except (OSError, ValueError, KeyError, TypeError):
        return _bad("unreadable", "고정 기록을 읽을 수 없습니다")
    if not isinstance(body, dict) or body.get("schema") != SCHEMA:
        return _bad("unsupported_schema", "S8 고정 기록이 아닙니다")
    if _digest(body) != sha or "pin-" + sha[:24] != pin_id:
        return _bad("hash_mismatch", "고정 기록이 자기 해시와 맞지 않습니다(바뀐 파일). 정상 결과로 표시하지 않습니다")
    rec = body.get("record") or {}
    if _digest({"coords": rec.get("coords"), "values": rec.get("values")}) != rec.get("display_sha256"):
        return _bad("hash_mismatch", "고정된 결과 값이 기록된 해시와 맞지 않습니다. 정상 결과로 표시하지 않습니다")
    if body.get("project_id") != project_id:
        return _bad("rejected", "이 프로젝트의 고정 기록이 아닙니다")
    if revision is not None and revision != body.get("revision"):
        return _bad("revision_mismatch", "요청한 개정과 고정된 개정이 다릅니다")
    return {"status": "ok", "loadable": True, "label": "고정 참조 · 당시 결과 본문 사본", "pin_id": pin_id, "sha256": sha, "revision": body.get("revision"),
            "record_id": body.get("record_id"), "record": rec, "restorable_from": "embedded_body",
            "board": {"kind": "result", "ref_id": pin_id, "version": body.get("revision"), "title": f"열전도 계산 {body.get('record_id')} · 개정 {body.get('revision')}"}}


def _fmt(x: Any) -> str:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return str(x)
    return f"{v:.6g}"


def render_html(got: dict[str, Any], back_url: str = "") -> str:
    """고정된 본문 사본만으로 그리는 읽기 전용 화면: 그래프·입력 조건·근거. 엔진 호출·계산 없음."""
    e = html.escape
    if not got.get("loadable"):
        return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>고정 결과</title></head>'
                f'<body style="font:16px/1.6 system-ui;max-width:640px;margin:8vh auto;padding:0 16px"><h1 style="font-size:20px">{e(UNLOADABLE)}</h1><p>{e(str(got.get("reason") or ""))}</p>'
                f'<p>값을 보여 주지 않으며 최신 결과로 대신하지 않습니다.</p>{f"<p><a href={chr(34)}{e(back_url)}{chr(34)}>FAB 내 작업으로</a></p>" if back_url else ""}</body></html>')
    r = got["record"]
    c, v = r["coords"], r["values"]
    W, H, l, rr_, t, bm = 620, 270, 62, 16, 14, 44
    x0, x1, y0, y1 = min(c), max(c), min(v), max(v)
    dy = (y1 - y0) or 1.0
    X = lambda x: l + (x - x0) / ((x1 - x0) or 1.0) * (W - l - rr_)
    Y = lambda y: t + (1 - (y - y0) / dy) * (H - t - bm)
    pts = " ".join(f"{X(a):.1f},{Y(b):.1f}" for a, b in zip(c, v))
    ifc = ""
    ifrows = ""
    for i in range(1, len(c)):
        if c[i] == c[i - 1]:
            ifc = f'<line x1="{X(c[i]):.1f}" x2="{X(c[i]):.1f}" y1="{t}" y2="{H - bm}" stroke="#9aa6b0" stroke-dasharray="4 3"/><text x="{X(c[i]):.1f}" y="{t + 11}" font-size="11" fill="#5a6670" text-anchor="middle">계면</text>'
            ifrows = (f"<tr><th>계면 윗층 쪽 온도</th><td>{_fmt(v[i - 1])} {e(str(r.get('unit') or ''))}</td></tr><tr><th>계면 아랫층 쪽 온도</th><td>{_fmt(v[i])} {e(str(r.get('unit') or ''))}</td></tr>"
                      f"<tr><th>계면 온도차</th><td>{_fmt(v[i - 1] - v[i])} {e(str(r.get('unit') or ''))}</td></tr>")
            break
    ticks = "".join(f'<line x1="{l}" x2="{W - rr_}" y1="{Y(y0 + dy * f):.1f}" y2="{Y(y0 + dy * f):.1f}" stroke="#e3e8ec"/><text x="{l - 6}" y="{Y(y0 + dy * f) + 4:.1f}" font-size="11" text-anchor="end" fill="#3b4650">{_fmt(y0 + dy * f)}</text>' for f in (0, .5, 1))
    xt = "".join(f'<text x="{X(x0 + (x1 - x0) * f):.1f}" y="{H - bm + 16}" font-size="11" text-anchor="middle" fill="#3b4650">{_fmt(x0 + (x1 - x0) * f)}</text>' for f in (0, .5, 1))
    svg = (f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="온도 분포" style="width:100%;max-width:640px;height:auto">{ticks}{ifc}<polyline points="{pts}" fill="none" stroke="#1f6f78" stroke-width="2"/>{xt}'
           f'<text x="{(l + W - rr_) / 2}" y="{H - 6}" font-size="12" text-anchor="middle" fill="#3b4650">위치 x ({e(str(r.get("coord_unit") or ""))})</text></svg>')
    inp = r.get("input") or {}
    rows = "".join(f"<tr><th>{e(str(k))}</th><td>{e(json.dumps(val, ensure_ascii=False) if isinstance(val, (dict, list)) else str(val))}</td></tr>" for k, val in inp.items())
    return ('<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>고정된 열전도 결과</title>'
            '<style>body{font:16px/1.6 system-ui,"Noto Sans KR",sans-serif;color:#1d2a33;background:#f6f8f9;margin:0}main{max-width:760px;margin:0 auto;padding:20px}table{border-collapse:collapse;width:100%;background:#fff;table-layout:fixed}'
            'th,td{border:1px solid #dbe3e8;padding:6px 10px;text-align:left;font-size:14px;vertical-align:top;overflow-wrap:anywhere;word-break:break-word}svg{max-width:100%;height:auto}th{background:#eef3f5;width:38%}.tag{display:inline-block;background:#e4f0ee;color:#1f6f78;border-radius:999px;padding:2px 10px;font-size:13px;margin-right:6px}'
            '.m{color:#5a6670;font-size:14px}h2{font-size:16px;margin:22px 0 6px}a{color:#1f6f78}</style></head><body><main>'
            f'<h1 style="font-size:22px;margin:0 0 6px">열전도 계산 {e(str(got["record_id"]))} · 개정 {e(str(got["revision"]))}</h1>'
            '<p><span class="tag">FAB에 고정된 결과</span><span class="tag">본문 사본에서 열었습니다</span></p>'
            '<p class="m">고정 당시의 입력 조건·결과·근거를 그대로 보여 줍니다. 이 화면은 엔진을 다시 호출하지 않았고 계산하지 않았습니다. 이후 새 계산이 있어도 이 고정 내용은 바뀌지 않습니다.</p>'
            f'{svg}<h2>결과</h2><table><tr><th>온도 범위</th><td>{_fmt(y0)} ~ {_fmt(y1)} {e(str(r.get("unit") or ""))}</td></tr>{ifrows}<tr><th>점 개수</th><td>{len(v)}</td></tr>'
            '<tr><th>범위</th><td>두 층·계면 열저항의 1차원 정상 열전도 결과이며 부품 전체의 3D 온도장이 아닙니다</td></tr></table>'
            f'<h2>입력 조건</h2><table>{rows}</table>'
            f'<h2>근거</h2><table><tr><th>엔진 배포본</th><td>{e(str(r.get("release") or ""))}</td></tr><tr><th>실행 번호(run_id)</th><td>{e(str(r.get("run_id") or ""))}</td></tr>'
            f'<tr><th>code_sha256</th><td>{e(str(r.get("code_sha256") or ""))}</td></tr><tr><th>input_sha256</th><td>{e(str(r.get("input_sha256") or ""))}</td></tr>'
            f'<tr><th>산출물 sha256</th><td>{e(str((r.get("artifact") or {}).get("sha256") or ""))}</td></tr><tr><th>결과 값 sha256</th><td>{e(str(r.get("display_sha256") or ""))}</td></tr>'
            f'<tr><th>실행 시각</th><td>{e(str(r.get("created_at") or ""))} → {e(str(r.get("finished_at") or ""))}</td></tr><tr><th>고정 기록 sha256</th><td>{e(str(got.get("sha256") or ""))}</td></tr>'
            '<tr><th>검증 상태</th><td>제조 현장 검증 아님 · 학습 모델 아님 · 사람 승인 필요</td></tr></table>'
            f'{f"<p><a href={chr(34)}{e(back_url)}{chr(34)}>FAB 내 작업으로 돌아가기</a></p>" if back_url else ""}</main></body></html>')


from cont.dialogue import results_index as _ri  # noqa: E402  (3층 목록 읽기에 이 모듈을 등록한다)
_ri.register_backend("s8_pin", __import__(__name__, fromlist=["x"]))
