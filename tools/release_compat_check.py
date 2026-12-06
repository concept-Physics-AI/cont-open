"""배포 전 호환 점검: 같은 사용자 데이터 복사본을 [옛 코드 → 새 코드 → 새 코드로 저장 → 옛 코드 → 새 코드] 순서로 열어 본다.

- 운영 데이터 원본이 아니라 **읽기 전용 백업에서 만든 쓰기 가능한 시험 복사본**에서만 돌린다(--data). 원본 경로를 넣으면 거절한다.
- 각 단계에서 프로젝트 목록·프로젝트별 대화 수·결과 수·검토 기록 수의 지문을 읽어 비교한다.
  1) 옛 코드가 연 지문 = 새 코드가 연 지문(새 코드가 옛 데이터를 그대로 읽는가)
  2) 새 코드로 자료 올리기 + 질문(시험용 응답 echo, 실제 모델 호출 없음) 저장
  3) 옛 코드가 그 데이터를 다시 열 수 있는가(새 코드가 저장한 대화·결과가 옛 코드에서 읽히는가), 새 대화 수 포함
  4) 새 코드로 다시 열기(복귀 뒤 재전환)
- 결과는 JSON으로 출력하고, 어긋남이 있으면 종료 코드 1. 비밀값·대화 본문은 출력하지 않는다(개수·ID 앞자리만).
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

FORBIDDEN_PARTS = ("/opt/cont-gateway/state",)
MARKER = "COMPAT_TEST_COPY"      # 시험 복사본 만들 때 복사 스크립트가 넣는 표식. 없으면 거절(경로 이름 검사만으로는 원본 보호를 입증하지 못한다)


def tree_manifest(root: Path) -> dict[str, str]:
    """폴더 전체의 상대경로 → SHA-256. 검사 전후 비교용(원본·백업 불변 확인)."""
    import hashlib
    out: dict[str, str] = {}
    for f in sorted(root.rglob("*")):
        if f.is_file() and not f.is_symlink():
            h = hashlib.sha256()
            with f.open("rb") as fh:
                for b in iter(lambda: fh.read(1 << 20), b""):
                    h.update(b)
            out[str(f.relative_to(root))] = h.hexdigest()
    return out


def free_port() -> int:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def call(base: str, method: str, path: str, body: Any = None, raw: bytes | None = None, ctype: str = "application/json") -> tuple[int, Any]:
    data = raw if raw is not None else (json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None)
    req = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": ctype} if data is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            b = r.read()
            return r.status, (json.loads(b) if "json" in r.headers.get("Content-Type", "") else b)
    except urllib.error.HTTPError as e:
        b = e.read()
        try:
            return e.code, json.loads(b)
        except ValueError:
            return e.code, b


class Gateway:
    def __init__(self, py: str, src: Path, root: Path, phys: Path, assets: Path):
        self.port = free_port()
        env = dict(os.environ, PYTHONPATH=str(src), PYTHONIOENCODING="utf-8", CONT_START_UI=os.environ.get("CONT_START_UI", "new"))
        cmd = [py, "-m", "cont.runtime_gateway", "--root", str(root), "--assets", str(assets), "--physics-data", str(phys), "--port", str(self.port),
               "--public-base", f"http://127.0.0.1:{self.port}", "--llm", "echo"]
        self.p = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(src.parent))
        self.base = f"http://127.0.0.1:{self.port}"
        for _ in range(60):
            time.sleep(0.5)
            try:
                if call(self.base, "GET", "/healthz")[0] == 200:
                    return
            except OSError:
                pass
            if self.p.poll() is not None:
                break
        err = self.p.stderr.read().decode("utf-8", "replace")[-400:] if self.p.stderr else ""
        raise RuntimeError("게이트웨이가 뜨지 않았습니다: " + err)

    def stop(self) -> None:
        self.p.terminate()
        try:
            self.p.wait(10)
        except subprocess.TimeoutExpired:
            self.p.kill()


def fingerprint(base: str) -> dict[str, Any]:
    code, pj = call(base, "GET", "/api/projects")
    if code != 200:
        return {"error": f"/api/projects {code}"}
    out = {}
    for p in pj["projects"]:
        c, st = call(base, "GET", "/api/state?project=" + p["id"])
        if c != 200:
            out[p["id"]] = {"error": f"state {c}"}
            continue
        out[p["id"]] = {"turns": st.get("turns_total", len(st.get("turns", []))), "results": st.get("results_total"), "points": st.get("points_total")}
    return {"default": pj.get("default"), "projects": out}


def wait_idle(base: str, project: str, n: int, secs: int = 60) -> bool:
    t0 = time.time()
    while time.time() - t0 < secs:
        c, st = call(base, "GET", "/api/state?project=" + project)
        if c == 200 and st.get("turns_total", len(st.get("turns", []))) >= n and not (st.get("jobs") or {}).get("active"):
            return True
        time.sleep(0.5)
    return False


def check_user(py: str, old: Path, new: Path, user_dir: Path, assets: Path) -> dict[str, Any]:
    root, phys = user_dir / "studio", user_dir / "physics"
    rep: dict[str, Any] = {"user": user_dir.name[:8], "steps": {}}
    seq = [("old_reads", old), ("new_reads_old_data", new)]
    fps: dict[str, Any] = {}
    for name, src in seq:
        g = Gateway(py, src, root, phys, assets)
        try:
            fps[name] = fingerprint(g.base)
        finally:
            g.stop()
        rep["steps"][name] = fps[name]
    rep["new_reads_same_as_old"] = fps["old_reads"] == fps["new_reads_old_data"]
    g = Gateway(py, new, root, phys, assets)                                   # 새 코드로 저장: 자료 올리기 + 자료를 참조한 질문
    try:
        pid = fps["new_reads_old_data"]["default"]
        before = fps["new_reads_old_data"]["projects"].get(pid, {}).get("turns", 0)
        c, up = call(g.base, "POST", f"/api/material?project={pid}&name=compat.txt", raw="호환 점검 자료\n하중 100 N\n".encode("utf-8"), ctype="application/octet-stream")
        rep["upload"] = c
        c, dr = call(g.base, "POST", "/api/draft", {"project": pid, "text": "호환 점검 질문", "refs": [{"kind": "material", "id": up["material"]["id"]}]}) if c in (200, 201) else (0, {})
        rep["draft"] = c
        c, tj = call(g.base, "POST", "/api/turn", {"project": pid, "text": "호환 점검 질문", "request_id": "c" * 16, "draft_id": dr.get("draft_id")}) if c == 201 else (0, {})
        rep["turn_accepted"] = c in (200, 202)
        rep["turn_done"] = wait_idle(g.base, pid, before + 1) if rep["turn_accepted"] else False
        fps["new_saved"] = fingerprint(g.base)
    finally:
        g.stop()
    rep["steps"]["new_saved"] = fps["new_saved"]
    g = Gateway(py, old, root, phys, assets)                                   # 옛 코드로 되돌림: 새 코드가 저장한 것을 읽을 수 있는가
    try:
        fps["old_after_new"] = fingerprint(g.base)
        c, st = call(g.base, "GET", "/api/state?project=" + pid)
        rep["old_state_http"] = c
        c2, dd = call(g.base, "GET", "/api/draft/" + str(dr.get("draft_id")) + "?project=" + pid) if dr.get("draft_id") else (0, {})
        rep["old_reads_new_draft_http"] = c2          # 패치 없는 bf09c65는 kind=material 초안을 422로 거절한다. 복귀판(패치 적용)은 200이어야 한다
        rep["old_draft_text_kept"] = bool(c2 == 200 and dd.get("text") == "호환 점검 질문")
        rep["old_draft_refs"] = [r.get("status") for r in dd.get("refs", [])] if c2 == 200 else None   # 자료 본문을 못 읽으므로 missing(=보낼 수 없음, 질문 글은 보존)이어야 한다
        dpath = list((root / "drafts").glob("*.json")) if (root / "drafts").is_dir() else []
        rep["draft_file_untouched_by_old"] = bool(dpath) and all(json.loads(x.read_text(encoding="utf-8")).get("refs") for x in dpath)
    finally:
        g.stop()
    rep["steps"]["old_after_new"] = fps["old_after_new"]
    rep["old_sees_new_turn"] = fps["old_after_new"] == fps["new_saved"]
    g = Gateway(py, new, root, phys, assets)                                   # 다시 새 코드로
    try:
        fps["new_again"] = fingerprint(g.base)
        c, ms = call(g.base, "GET", "/api/materials?project=" + pid)
        rep["materials_still_listed"] = bool(c == 200 and any(m["name"] == "compat.txt" for m in ms["materials"]))
    finally:
        g.stop()
    rep["new_again_same"] = fps["new_again"] == fps["new_saved"]
    rep["ok"] = bool(rep["new_reads_same_as_old"] and rep["upload"] in (200, 201) and rep["turn_done"] and rep["old_state_http"] == 200 and rep["old_sees_new_turn"]
                     and rep["materials_still_listed"] and rep["new_again_same"])
    return rep


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--old-src", required=True, help="옛 릴리스의 src 폴더(PYTHONPATH)")
    ap.add_argument("--new-src", required=True, help="새 후보의 src 폴더")
    ap.add_argument("--data", required=True, help="백업에서 만든 시험 복사본의 data 폴더(users/<uid>/ 포함). 원본 경로는 거절")
    ap.add_argument("--assets", required=True)
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--users", type=int, default=0, help="앞에서 N명만(0=전부)")
    ap.add_argument("--protect", action="append", default=[], help="검사 전후로 SHA-256 목록이 같아야 하는 폴더(운영 백업 등). 여러 번 지정 가능")
    ap.add_argument("--require-draft-compat", action="store_true", help="옛 코드가 새 초안을 읽지 못하면(422) 실패로 본다(복귀판 검사용)")
    a = ap.parse_args(argv)
    data = Path(a.data).resolve()
    if any(str(data).startswith(x) for x in FORBIDDEN_PARTS):
        print(json.dumps({"error": "운영 데이터 원본 경로입니다. 읽기 전용 백업에서 만든 시험 복사본을 쓰세요"}, ensure_ascii=False))
        return 2
    if not (data / MARKER).is_file():
        print(json.dumps({"error": f"{MARKER} 표식이 없는 폴더입니다. 시험 복사본 생성 스크립트로 만든 복사본만 쓸 수 있습니다"}, ensure_ascii=False))
        return 2
    prot = {p: tree_manifest(Path(p)) for p in a.protect}
    users = sorted((data / "users").glob("u-*"))
    users = users[:a.users] if a.users else users
    reps = [check_user(a.python, Path(a.old_src).resolve(), Path(a.new_src).resolve(), u, Path(a.assets).resolve()) for u in users]
    after = {p: tree_manifest(Path(p)) for p in a.protect}
    unchanged = {p: prot[p] == after[p] for p in a.protect}
    if a.require_draft_compat:
        for r in reps:
            r["ok"] = bool(r["ok"] and r.get("old_reads_new_draft_http") == 200 and r.get("old_draft_text_kept") and r.get("draft_file_untouched_by_old"))
    summary = {"protected_unchanged": unchanged, "protected_files": {p: len(v) for p, v in prot.items()}, "users": len(reps), "ok": sum(1 for r in reps if r["ok"]), "failed": [r["user"] for r in reps if not r["ok"]] + ([] if all(unchanged.values()) else ["보호 폴더 변경됨"]),
               "old_cannot_read_material_draft": sum(1 for r in reps if r.get("old_reads_new_draft_http") not in (200, 0))}
    print(json.dumps({"summary": summary, "users": reps}, ensure_ascii=False, indent=1))
    return 0 if not summary["failed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
