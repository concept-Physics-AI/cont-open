"""ConT 공개 실행용 앞단: 초대 링크 로그인 + 사용자별 작업 공간(별도 워커 프로세스) + 공개 첫 화면.

- 인터넷에서 오는 요청은 모두 이 서버를 지난다. 로그인(세션 쿠키)이 없으면 공개 첫 화면·초대 링크 입장·상태 확인만 열린다.
- 사용자마다 자기 폴더·자기 워커(= cont.runtime_gateway 한 벌: Studio·Physics·FAB)를 쓴다. 다른 사용자의 프로젝트·세션은 같은 프로세스·같은 폴더에 있지 않아 주소 조작으로 열 수 없다.
- 초대: 관리자가 서버에서 `invite`로 일회용 링크를 만든다(이메일 발송은 아직 연결하지 않았다). 링크를 열고 '입장'을 눌러야 소비된다(미리보기 로봇이 소비하지 못하게 POST).
- 로그인 유지: 초대할 때 정한 일수(기본 14일) 동안 유효한 세션. 만료·철회되면 다시 초대가 필요하다.
- 비밀값(토큰 원문)은 저장하지 않는다(SHA-256만). 사용자 데이터 폴더는 저장소 밖 --data 아래에 둔다.
- 이 서버는 loopback에만 바인딩한다. 외부 HTTPS는 앞에 두는 터널·프록시가 맡는다(`--public-base`는 그 HTTPS 주소).
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import http.client
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

MAX_BODY = 8_000_000
HOP = {"connection", "keep-alive", "transfer-encoding", "proxy-authenticate", "proxy-authorization", "te", "trailer", "upgrade"}
COOKIE = "cont_session"
UID_RE = re.compile(r"^u-[0-9a-f]{16}$")


def _h(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _now() -> float:
    return time.time()


# ---------------------------------------------------------------- 사용자·초대·세션 저장
class AuthStore:
    """auth.json 하나. 토큰 원문은 저장하지 않는다.

    변경은 모두 `_tx()` 안에서 한다: 스레드 잠금 + **파일 잠금(auth.lock, 프로세스 간)** 아래에서 읽기→수정→저장 전체를 한 번에 하므로
    웹 서버와 별도 CLI(초대·철회·시험 계정 정리)가 동시에 고쳐도 서로의 기록을 덮어쓰지 않는다. 저장은 고유 임시파일을 쓰고 fsync 뒤 원자적 교체한다."""

    def __init__(self, data: Path):
        self.path = Path(data) / "auth.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock_path = self.path.with_suffix(".lock")
        self._lock = threading.Lock()

    @contextlib.contextmanager
    def _tx(self):
        with self._lock:
            with open(self.lock_path, "a+b") as lf:
                if os.name == "nt":
                    import msvcrt
                    lf.seek(0)
                    msvcrt.locking(lf.fileno(), msvcrt.LK_LOCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lf, fcntl.LOCK_EX)
                try:
                    d = self._read()
                    yield d
                finally:
                    if os.name == "nt":
                        import msvcrt
                        lf.seek(0)
                        msvcrt.locking(lf.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(lf, fcntl.LOCK_UN)

    def _read(self) -> dict[str, Any]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"users": {}, "invites": {}, "sessions": {}}

    def _write(self, d: dict[str, Any]) -> None:
        fd, tmp = tempfile.mkstemp(prefix="auth.", suffix=".tmp", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(json.dumps(d, ensure_ascii=False, indent=1))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def invite(self, email: str, days: float = 14, valid_hours: float = 72) -> str:
        """일회용 초대 토큰(원문은 이 호출의 반환값으로만 나간다). days=입장 뒤 로그인 유지 일수, valid_hours=초대 링크 유효 시간."""
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email or ""):
            raise ValueError("이메일 형식이 맞지 않습니다")
        tok = secrets.token_urlsafe(32)
        with self._tx() as d:
            d["invites"][_h(tok)] = {"email": email.lower(), "exp": _now() + valid_hours * 3600, "session_days": days, "used": False, "created": _now()}
            d.get("requests", {}).pop(email.lower(), None)
            self._write(d)
        return tok

    def peek(self, tok: str) -> dict[str, Any] | None:
        inv = self._read()["invites"].get(_h(tok or ""))
        if not inv or inv["used"] or inv["exp"] < _now():
            return None
        return {"email": inv["email"]}

    def inspect(self, tok: str) -> str:
        """초대 상태: ok · used · expired · revoked · unknown. 이메일 등 내용은 돌려주지 않는다."""
        inv = self._read()["invites"].get(_h(tok or ""))
        if not inv:
            return "unknown"
        if inv.get("revoked"):
            return "revoked"
        if inv["used"]:
            return "used"
        return "expired" if inv["exp"] < _now() else "ok"

    def request_access(self, email: str, max_pending: int = 200) -> bool:
        """새 초대 링크 요청을 기록한다(자동 메일 발송은 없음). 같은 이메일의 대기 요청은 하나만 둔다. 이메일이 아니면 False."""
        if not re.fullmatch(r"[^@\s]{1,64}@[^@\s]{1,200}\.[^@\s]{1,20}", email or ""):
            return False
        with self._tx() as d:
            reqs = d.setdefault("requests", {})
            em = email.lower()
            if em not in reqs and len(reqs) >= max_pending:
                return True                              # 한도에 닿아도 같은 응답을 준다(상태를 알려 주지 않음)
            reqs.setdefault(em, {"at": _now()})
            self._write(d)
        return True

    def pending_requests(self) -> list[dict[str, Any]]:
        return [{"email": e, "at": v["at"]} for e, v in sorted(self._read().get("requests", {}).items(), key=lambda kv: kv[1]["at"])]

    def consume(self, tok: str) -> tuple[str, str] | None:
        """초대를 소비하고 (uid, 세션 토큰)을 돌려준다. 이미 쓰였거나 만료·없으면 None. 동시에 두 번 불러도 한 번만 성공한다."""
        with self._tx() as d:
            inv = d["invites"].get(_h(tok or ""))
            if not inv or inv["used"] or inv["exp"] < _now():
                return None
            uid = next((u for u, v in d["users"].items() if v["email"] == inv["email"]), None)
            if uid is None:
                uid = "u-" + secrets.token_hex(8)
                d["users"][uid] = {"email": inv["email"], "created": _now()}
            inv["used"] = True
            st = secrets.token_urlsafe(32)
            d["sessions"][_h(st)] = {"uid": uid, "exp": _now() + inv["session_days"] * 86400}
            self._write(d)
            return uid, st

    def session_user(self, st: str | None) -> str | None:
        if not st:
            return None
        s = self._read()["sessions"].get(_h(st))
        return s["uid"] if s and s["exp"] >= _now() else None

    def logout(self, st: str | None) -> None:
        """현재 세션 하나만 끝낸다(다른 기기 세션·미사용 초대는 그대로)."""
        if not st:
            return
        with self._tx() as d:
            if d["sessions"].pop(_h(st), None) is not None:
                self._write(d)

    def revoke_user(self, email: str) -> int:
        """사용자 접근 철회: 그 이메일의 모든 세션을 끝내고 **미사용 초대도 무효로 한다**(철회 뒤 같은 링크로 다시 들어오지 못함). 끝낸 세션 수를 돌려준다."""
        with self._tx() as d:
            em = email.lower()
            uids = [u for u, v in d["users"].items() if v["email"] == em]
            n = 0
            for k in [k for k, s in d["sessions"].items() if s["uid"] in uids]:
                del d["sessions"][k]
                n += 1
            for inv in d["invites"].values():
                if inv["email"] == em and not inv["used"]:
                    inv["used"] = True
                    inv["revoked"] = True
            self._write(d)
            return n

    def users(self) -> list[dict[str, Any]]:
        d = self._read()
        return [{"uid": u, "email": v["email"]} for u, v in d["users"].items()]


# ---------------------------------------------------------------- 사용자별 워커
def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Workers:
    """사용자마다 워커 프로세스 하나. 놀고 있으면 내리고(데이터는 폴더에 남음) 다음 요청에 다시 올린다. 동시에 올릴 수 있는 수를 제한한다."""

    def __init__(self, data: Path, public_base: str, cmd: Callable[[str, int, Path, Path], list[str]], *, max_workers: int = 4, idle_s: float = 1800.0, env: dict[str, str] | None = None):
        self.data, self.public_base, self.cmd, self.max_workers, self.idle_s, self.env = Path(data), public_base, cmd, max_workers, idle_s, env or {}
        self._w: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self.min_evict_idle_s = 60.0

    def dirs(self, uid: str) -> tuple[Path, Path]:
        if not UID_RE.match(uid):
            raise ValueError("bad uid")
        base = self.data / "users" / uid
        a, b = base / "studio", base / "physics"
        a.mkdir(parents=True, exist_ok=True)
        b.mkdir(parents=True, exist_ok=True)
        return a, b

    def ensure(self, uid: str) -> int | None:
        with self._lock:
            w = self._w.get(uid)
            if w and w["proc"].poll() is None:
                w["last"] = _now()
                return w["port"]
            self._reap_locked()
            live = [k for k, v in self._w.items() if v["proc"].poll() is None]
            if len(live) >= self.max_workers and not self._evict_lru_locked():
                return None
            studio, phys = self.dirs(uid)
            port = free_port()
            log = open(self.data / "users" / uid / "worker.log", "ab")
            proc = subprocess.Popen(self.cmd(uid, port, studio, phys), stdout=log, stderr=subprocess.STDOUT, env={**os.environ, **self.env, "CONT_BEHIND_FRONT": "1"})
            self._w[uid] = {"proc": proc, "port": port, "last": _now(), "inflight": 0}
        end = _now() + 60
        while _now() < end:
            if proc.poll() is not None:
                return None
            try:
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
                c.request("GET", "/healthz", headers={"Host": f"127.0.0.1:{port}"})
                if c.getresponse().status == 200:
                    return port
            except OSError:
                time.sleep(0.4)
        return None

    def begin(self, uid: str) -> None:
        with self._lock:
            w = self._w.get(uid)
            if w:
                w["inflight"] += 1
                w["last"] = _now()

    def end(self, uid: str) -> None:
        with self._lock:
            w = self._w.get(uid)
            if w:
                w["inflight"] = max(0, w["inflight"] - 1)
                w["last"] = _now()

    def _busy(self, w: dict[str, Any]) -> bool:
        """요청 처리 중이거나, 워커가 진행 중인 작업(대화 작업·S8 계산)을 알리면 바쁘다. 확인하지 못하면 바쁜 것으로 본다."""
        if w["inflight"] > 0:
            return True
        try:
            c = http.client.HTTPConnection("127.0.0.1", w["port"], timeout=3)
            c.request("GET", "/api/activity", headers={"Host": f"127.0.0.1:{w['port']}"})
            r = c.getresponse()
            d = json.loads(r.read())
            c.close()
            return bool(d.get("jobs_active") or d.get("s8_active"))
        except (OSError, ValueError, http.client.HTTPException):
            return True

    def _stop(self, uid: str) -> None:
        w = self._w.pop(uid, None)
        if w:
            w["proc"].terminate()
            try:
                w["proc"].wait(10)
            except subprocess.TimeoutExpired:
                w["proc"].kill()

    def _reap_locked(self) -> None:
        for uid, w in list(self._w.items()):
            if w["proc"].poll() is not None:
                del self._w[uid]
            elif _now() - w["last"] > self.idle_s:
                if self._busy(w):
                    w["last"] = _now()            # 진행 중인 작업이 있으면 끊지 않는다
                else:
                    self._stop(uid)

    def _evict_lru_locked(self) -> bool:
        """자리가 없을 때, 일정 시간 쉬었고 진행 중인 일이 없는 가장 오래된 워커를 내린다(데이터는 폴더에 남는다)."""
        cands = sorted((w["last"], uid) for uid, w in self._w.items() if w["proc"].poll() is None and _now() - w["last"] > self.min_evict_idle_s)
        for _, uid in cands:
            if not self._busy(self._w[uid]):
                self._stop(uid)
                return True
        return False

    def reap(self) -> None:
        with self._lock:
            self._reap_locked()

    def stop_all(self) -> None:
        with self._lock:
            for w in self._w.values():
                w["proc"].terminate()
            for w in self._w.values():
                try:
                    w["proc"].wait(10)
                except subprocess.TimeoutExpired:
                    w["proc"].kill()
            self._w.clear()

    def live_count(self) -> int:
        with self._lock:
            return sum(1 for v in self._w.values() if v["proc"].poll() is None)


def default_cmd(a: argparse.Namespace) -> Callable[[str, int, Path, Path], list[str]]:
    def build(uid: str, port: int, studio: Path, phys: Path) -> list[str]:
        c = [sys.executable, "-m", "cont.runtime_gateway", "--root", str(studio), "--assets", a.assets, "--physics-data", str(phys), "--port", str(port), "--public-base", a.public_base]
        if a.s8_url:
            c += ["--s8-url", a.s8_url]
        if a.llm:
            c += ["--llm", a.llm]
        if getattr(a, "generator", ""):
            c += ["--generator", a.generator]
        return c
    return build


# ---------------------------------------------------------------- 공개 첫 화면
LANDING = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ConT</title><style>*{box-sizing:border-box}body{margin:0;font:16px/1.65 system-ui,'Noto Sans KR',sans-serif;color:#1d2a33;background:#f6f8f9}
header{display:flex;align-items:center;justify-content:space-between;padding:12px 20px;background:#fff;border-bottom:1px solid #dbe3e8}header b{font-size:20px;letter-spacing:.02em}
main{max-width:820px;margin:0 auto;padding:32px 20px 56px}h1{font-size:28px;line-height:1.3;margin:0 0 10px}h2{font-size:17px;margin:30px 0 8px}p{margin:6px 0}ul{margin:6px 0;padding-left:20px}
.tag{display:inline-block;background:#e4f0ee;color:#1f6f78;border-radius:999px;padding:2px 10px;font-size:13px}.box{background:#fff;border:1px solid #dbe3e8;border-radius:12px;padding:14px 18px;margin-top:10px}
.roles{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;margin-top:10px}.roles .box{margin:0}.roles h3{font-size:16px;margin:0 0 4px}
a.btn,button.btn{display:inline-block;background:#1f6f78;color:#fff;border:0;border-radius:8px;padding:11px 20px;font:inherit;font-size:16px;cursor:pointer;text-decoration:none;min-height:44px}
a.btn.ghost,button.ghost{background:#fff;color:#1f6f78;border:1px solid #1f6f78}input[type=text],input[type=email]{width:100%;font:inherit;padding:10px 12px;border:1px solid #b9c6cf;border-radius:8px;min-height:44px}
.m{color:#5a6670;font-size:14px}.note{background:#fff8e6;border:1px solid #ecd9a0;border-radius:8px;padding:8px 12px;margin:10px 0}.bad{background:#fdecec;border-color:#e5b3b3}.ok{background:#e9f6ef;border-color:#a9d8bd}
form{margin:8px 0}label{display:block;margin:10px 0 4px;font-size:14px;color:#33424d}.hero{padding:6px 0 4px}</style></head><body><header><b>ConT</b><span>__TOP__</span></header><main>
__NOTICE__<div class="hero"><h1>제조 현상을 대화로 살펴보고,<br>계산 결과를 근거와 함께 저장합니다</h1><p>프로젝트를 만들고, AI와 대화하고, 열전도 계산을 실행해 결과를 저장한 뒤 다시 열어 볼 수 있습니다.</p><p><span class="tag">초기 제한 공개 · 초대받은 분만 입장</span></p>
<p style="margin-top:18px">__START__</p></div>
<h2>세 작업 공간의 역할</h2><div class="roles"><div class="box"><h3>Studio</h3><p class="m">대화로 시작하는 작업 공간. 프로젝트 만들기, AI와 대화, 열전도 계산, 저장 결과 열기.</p></div><div class="box"><h3>Physics</h3><p class="m">같은 프로젝트의 형상·조건을 3D로 보며 다루는 작업 화면.</p></div><div class="box"><h3>FAB</h3><p class="m">참조 이미지 50종을 둘러보고 마음에 드는 결과를 내 작업에 보관.</p></div></div>
<p class="m">이 화면의 설명은 소개이며 계산 결과나 개인 작업이 아닙니다. 참조 이미지는 로그인 뒤 FAB에서 볼 수 있습니다.</p>
<h2>지금 쓸 수 있는 것</h2><div class="box"><ul><li>프로젝트를 만들고 AI와 대화하기(자체 운영 모델)</li><li>열전도 계산(두 층과 계면 열저항의 1차원 정상 열전도) 실행·결과 저장·다시 열기</li><li>참조 이미지 50종 둘러보기와 결과 보관</li></ul></div>
<h2>아직 준비 중인 것</h2><div class="box"><ul><li>이미지 새로 만들기</li><li>보 프로젝트의 세 화면 왕복(Studio → Physics → FAB), 열전도 결과의 FAB 고정 저장</li><li>이미지·문서·CSV 올리기, 3D 형상 전체 교정, 기타 모형</li></ul></div>
<p class="m" style="margin-top:22px">각자의 프로젝트와 대화는 다른 사용자에게 보이지 않습니다. 이 서비스의 대화 AI는 운영 사정으로 잠시 멈출 수 있으며, 그동안에도 로그인과 저장된 결과 보기는 계속 쓸 수 있습니다.</p></main></body></html>"""
LOGIN = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ConT 로그인</title><style>*{box-sizing:border-box}body{margin:0;font:16px/1.65 system-ui,'Noto Sans KR',sans-serif;color:#1d2a33;background:#f6f8f9}
header{display:flex;align-items:center;justify-content:space-between;padding:12px 20px;background:#fff;border-bottom:1px solid #dbe3e8}header b{font-size:20px;letter-spacing:.02em}
main{max-width:820px;margin:0 auto;padding:32px 20px 56px}h1{font-size:28px;line-height:1.3;margin:0 0 10px}h2{font-size:17px;margin:30px 0 8px}p{margin:6px 0}ul{margin:6px 0;padding-left:20px}
.tag{display:inline-block;background:#e4f0ee;color:#1f6f78;border-radius:999px;padding:2px 10px;font-size:13px}.box{background:#fff;border:1px solid #dbe3e8;border-radius:12px;padding:14px 18px;margin-top:10px}
.roles{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;margin-top:10px}.roles .box{margin:0}.roles h3{font-size:16px;margin:0 0 4px}
a.btn,button.btn{display:inline-block;background:#1f6f78;color:#fff;border:0;border-radius:8px;padding:11px 20px;font:inherit;font-size:16px;cursor:pointer;text-decoration:none;min-height:44px}
a.btn.ghost,button.ghost{background:#fff;color:#1f6f78;border:1px solid #1f6f78}input[type=text],input[type=email]{width:100%;font:inherit;padding:10px 12px;border:1px solid #b9c6cf;border-radius:8px;min-height:44px}
.m{color:#5a6670;font-size:14px}.note{background:#fff8e6;border:1px solid #ecd9a0;border-radius:8px;padding:8px 12px;margin:10px 0}.bad{background:#fdecec;border-color:#e5b3b3}.ok{background:#e9f6ef;border-color:#a9d8bd}
form{margin:8px 0}label{display:block;margin:10px 0 4px;font-size:14px;color:#33424d}.hero{padding:6px 0 4px}</style></head><body><header><a href="/" style="color:inherit;text-decoration:none"><b>ConT</b></a><span class="m">로그인</span></header><main style="max-width:520px">
<h1 style="font-size:24px">작업 공간 열기</h1>__MSG__
<form method="post" action="/login"><label for="c">받으신 초대 링크 또는 초대 코드</label><input id="c" name="code" type="text" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="https://… 또는 코드를 붙여 넣으세요" required><p style="margin-top:12px"><button class="btn" type="submit">입장하기</button></p></form>
<p class="m">처음 한 번 초대받은 이메일로 입장하면, 정해진 기간(기본 14일) 동안은 다시 입력하지 않아도 됩니다.</p>
<h2>초대 링크가 없거나 만료됐나요?</h2>
<p class="m">사용 완료·만료된 링크는 다시 쓸 수 없습니다. 이메일을 남기면 담당자가 확인해 새 링크를 비공개로 보내 드립니다(자동 메일 발송은 아직 연결되지 않아 담당자가 직접 전달합니다).</p>
<form method="post" action="/request-access"><label for="e">초대받을 이메일</label><input id="e" name="email" type="email" autocomplete="email" required><p style="margin-top:12px"><button class="btn ghost" type="submit">새 링크 요청</button></p></form>
<p class="m">로그아웃하거나 로그인 기간이 지나도 위 방법으로 다시 들어올 수 있습니다. 프로젝트와 결과는 그대로 보관됩니다.</p></main></body></html>"""
JOIN = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ConT 입장</title><style>*{box-sizing:border-box}body{margin:0;font:16px/1.65 system-ui,'Noto Sans KR',sans-serif;color:#1d2a33;background:#f6f8f9}
header{display:flex;align-items:center;justify-content:space-between;padding:12px 20px;background:#fff;border-bottom:1px solid #dbe3e8}header b{font-size:20px;letter-spacing:.02em}
main{max-width:820px;margin:0 auto;padding:32px 20px 56px}h1{font-size:28px;line-height:1.3;margin:0 0 10px}h2{font-size:17px;margin:30px 0 8px}p{margin:6px 0}ul{margin:6px 0;padding-left:20px}
.tag{display:inline-block;background:#e4f0ee;color:#1f6f78;border-radius:999px;padding:2px 10px;font-size:13px}.box{background:#fff;border:1px solid #dbe3e8;border-radius:12px;padding:14px 18px;margin-top:10px}
.roles{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;margin-top:10px}.roles .box{margin:0}.roles h3{font-size:16px;margin:0 0 4px}
a.btn,button.btn{display:inline-block;background:#1f6f78;color:#fff;border:0;border-radius:8px;padding:11px 20px;font:inherit;font-size:16px;cursor:pointer;text-decoration:none;min-height:44px}
a.btn.ghost,button.ghost{background:#fff;color:#1f6f78;border:1px solid #1f6f78}input[type=text],input[type=email]{width:100%;font:inherit;padding:10px 12px;border:1px solid #b9c6cf;border-radius:8px;min-height:44px}
.m{color:#5a6670;font-size:14px}.note{background:#fff8e6;border:1px solid #ecd9a0;border-radius:8px;padding:8px 12px;margin:10px 0}.bad{background:#fdecec;border-color:#e5b3b3}.ok{background:#e9f6ef;border-color:#a9d8bd}
form{margin:8px 0}label{display:block;margin:10px 0 4px;font-size:14px;color:#33424d}.hero{padding:6px 0 4px}</style></head><body><header><a href="/" style="color:inherit;text-decoration:none"><b>ConT</b></a><span class="m">입장</span></header><main style="max-width:520px"><h1 style="font-size:22px">ConT에 입장</h1>__MSG__ __FORM__</main></body></html>"""


def _html(tpl: str, **kw: str) -> bytes:
    for k, v in kw.items():
        tpl = tpl.replace(f"__{k}__", v)
    return tpl.encode("utf-8")


def landing(logged: bool, notice: str = "") -> bytes:
    if logged:
        top, start = '<form method="post" action="/logout" style="display:inline"><button class="btn ghost" style="padding:6px 14px;min-height:36px" type="submit">로그아웃</button></form>', '<a class="btn" href="/app">내 작업 공간 열기</a>'
    else:
        top, start = '<a class="btn" style="padding:6px 14px;min-height:36px" href="/login">로그인 / 작업 공간 열기</a>', '<a class="btn" href="/login">작업 시작</a>'
    return _html(LANDING, TOP=top, START=start, NOTICE=notice)


def login_page(msg: str = "", kind: str = "") -> bytes:
    box = f'<div class="note {kind}" role="status">{msg}</div>' if msg else ""
    return _html(LOGIN, MSG=box)


_INVITE_MSG = {"used": "이 초대 링크는 이미 사용됐습니다. 같은 브라우저라면 이미 로그인돼 있을 수 있습니다. 다른 기기에서 다시 들어오려면 새 링크가 필요합니다.",
               "expired": "이 초대 링크는 유효 기간이 지났습니다. 아래에서 새 링크를 요청하세요.",
               "revoked": "이 초대는 철회됐습니다. 필요하면 담당자에게 새 초대를 요청하세요.",
               "unknown": "초대 링크 또는 코드가 올바르지 않습니다. 전체 링크를 그대로 붙여 넣었는지 확인하세요."}


def extract_token(raw: str) -> str:
    raw = (raw or "").strip()
    m = re.search(r"[?&]token=([A-Za-z0-9_\-]{20,100})", raw)
    if m:
        return m.group(1)
    return raw if re.fullmatch(r"[A-Za-z0-9_\-]{20,100}", raw) else ""


# ---------------------------------------------------------------- 서버
def make_front(port: int, store: AuthStore, workers: Workers, public_base: str, *, secure_cookie: bool = True, legacy_admins: set[str] | None = None) -> ThreadingHTTPServer:
    legacy_admins = {e.lower() for e in (legacy_admins or set())}
    host_ok = {urlsplit(public_base).netloc, f"127.0.0.1:{port}", f"localhost:{port}"}
    tries: dict[str, list[float]] = {}

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a: Any) -> None:
            pass

        def send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8", extra: list[tuple[str, str]] | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in extra or []:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def cookie(self) -> str | None:
            for part in (self.headers.get("Cookie") or "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == COOKIE:
                    return v
            return None

        def limited(self) -> bool:
            ip = self.headers.get("X-Forwarded-For", self.client_address[0]).split(",")[0].strip()
            lst = [t for t in tries.get(ip, []) if t > _now() - 600]
            lst.append(_now())
            tries[ip] = lst
            return len(lst) > 20

        def handle_any(self) -> None:
            if self.headers.get("Host", "") not in host_ok:
                return self.send(421, b'{"error":"unexpected host"}')
            u = urlsplit(self.path)
            if self.headers.get("Transfer-Encoding"):
                return self.send(400, b'{"error":"transfer encoding unsupported"}')
            try:
                size = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return self.send(400, b'{"error":"bad length"}')
            if size < 0 or size > MAX_BODY:
                return self.send(413, b'{"error":"request too large"}')
            origin = self.headers.get("Origin")
            if self.command == "POST" and origin and urlsplit(origin).netloc != self.headers.get("Host"):
                return self.send(403, b'{"error":"cross-origin request refused"}')
            body = self.rfile.read(size) if size else b""
            st = self.cookie()
            uid = store.session_user(st)
            if u.path == "/healthz":
                return self.send(200, json.dumps({"front": "ready", "workers": workers.live_count()}).encode())
            if u.path == "/__authcheck":                           # nginx auth_request용. 과거 화면(legacy=1)은 지정한 관리자만 통과
                if not uid:
                    return self.send(401, b"")
                if parse_qs(u.query).get("legacy"):
                    email = next((x["email"] for x in store.users() if x["uid"] == uid), "")
                    return self.send(200 if email.lower() in legacy_admins else 403, b"")
                return self.send(200, b"")
            if u.path == "/__scope":                               # 브라우저 임시 보관의 사용자 범위(불투명 값). 사용자 ID·이메일은 내보내지 않고, 작업 프로세스로 넘기지 않는다
                if not uid:
                    return self.send(401, b'{"error":"login required"}')
                return self.send(200, json.dumps({"scope": _h("cont-storage-scope:" + uid)[:16]}).encode(), extra=[("Cache-Control", "no-store")])
            if u.path == "/join":
                return self.join(u, body)
            if u.path == "/login":
                return self.login(u, body, uid)
            if u.path == "/request-access" and self.command == "POST":
                if self.limited():
                    return self.send(429, _html(LOGIN, MSG='<div class="note bad" role="status">잠시 뒤 다시 시도하세요.</div>'), "text/html; charset=utf-8")
                em = (parse_qs(body.decode("utf-8", "replace")).get("email") or [""])[0].strip()
                if store.request_access(em):
                    return self.send(200, login_page("요청을 받았습니다. 담당자가 확인해 새 초대 링크를 비공개로 보내 드립니다. 링크를 받으면 아래에 붙여 넣으세요.", "ok"), "text/html; charset=utf-8")
                return self.send(200, login_page("이메일 형식이 올바르지 않습니다.", "bad"), "text/html; charset=utf-8")
            if u.path == "/logout":
                if self.command == "POST":
                    store.logout(st)
                return self.send(303, b"", extra=[("Location", "/?out=1"), ("Set-Cookie", f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax" + ("; Secure" if secure_cookie else ""))])
            if u.path in ("/", "/index.html") and not uid:
                out = parse_qs(u.query).get("out")
                note = '<div class="note ok" role="status">로그아웃했습니다. 다시 들어오려면 위의 “로그인 / 작업 공간 열기”를 누르세요.</div>' if out else ""
                return self.send(200, landing(False, note), "text/html; charset=utf-8")
            if not uid:
                if self.command == "GET" and "text/html" in (self.headers.get("Accept") or ""):
                    return self.send(303, b"", extra=[("Location", "/login?expired=1")])     # 로그인 기간이 지났거나 로그아웃한 브라우저는 입장 화면으로
                return self.send(401, json.dumps({"error": "로그인이 필요합니다. 초대 링크로 입장하세요", "login": "/login"}).encode())
            if u.path == "/app":                                   # 로그인 뒤 작업 공간(Studio)
                return self.send(303, b"", extra=[("Location", "/")])
            self.proxy(uid, body)

        def login(self, u: Any, body: bytes, uid: str | None) -> None:
            if uid:
                return self.send(303, b"", extra=[("Location", "/")])
            if self.command == "GET":
                q = parse_qs(u.query)
                msg, kind = ("로그인 기간이 지났거나 로그아웃한 상태입니다. 초대 링크로 다시 입장하세요.", "") if q.get("expired") else ("", "")
                return self.send(200, login_page(msg, kind), "text/html; charset=utf-8")
            if self.command == "POST":
                if self.limited():
                    return self.send(429, login_page("잠시 뒤 다시 시도하세요.", "bad"), "text/html; charset=utf-8")
                tok = extract_token((parse_qs(body.decode("utf-8", "replace")).get("code") or [""])[0])
                state = store.inspect(tok) if tok else "unknown"
                if state == "ok":
                    return self.send(303, b"", extra=[("Location", "/join?token=" + tok)])     # 확인 화면(입장 버튼)으로
                return self.send(200, login_page(_INVITE_MSG.get(state, _INVITE_MSG["unknown"]), "bad"), "text/html; charset=utf-8")
            return self.send(405, b'{"error":"method not allowed"}')

        def join(self, u: Any, body: bytes) -> None:
            if self.limited():
                return self.send(429, '{"error":"잠시 뒤 다시 시도하세요"}'.encode())
            tok = (parse_qs(u.query).get("token") or [""])[0]
            if self.command == "GET":
                ok = store.peek(tok)
                if not ok:
                    state = store.inspect(tok)
                    return self.send(200, _html(JOIN, MSG='<div class="note bad" role="status">' + _INVITE_MSG.get(state, _INVITE_MSG["unknown"]) + "</div>", FORM='<p><a class="btn" href="/login">입장 화면으로</a></p>'), "text/html; charset=utf-8")
                form = f'<form method="post" action="/join?token={tok}"><button class="btn" type="submit">입장</button></form>'
                return self.send(200, _html(JOIN, MSG="<p>초대받은 계정으로 들어갑니다. 로그인은 정해진 기간 유지됩니다.</p>", FORM=form), "text/html; charset=utf-8")
            if self.command == "POST":
                got = store.consume(tok)
                if not got:
                    return self.send(403, _html(JOIN, MSG='<div class="note bad" role="status">이 초대 링크는 올바르지 않거나 이미 사용·만료됐습니다.</div>', FORM='<p><a class="btn" href="/login">입장 화면으로</a></p>'), "text/html; charset=utf-8")
                _, st = got
                ck = f"{COOKIE}={st}; Path=/; HttpOnly; SameSite=Lax; Max-Age=1209600" + ("; Secure" if secure_cookie else "")
                return self.send(303, b"", extra=[("Location", "/"), ("Set-Cookie", ck)])
            return self.send(405, b'{"error":"method not allowed"}')

        def proxy(self, uid: str, body: bytes) -> None:
            wp = workers.ensure(uid)
            if wp is None:
                wait = 15
                if "text/html" in (self.headers.get("Accept") or ""):
                    page = ('<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                            f'<meta http-equiv="refresh" content="{wait}"><title>ConT 대기 중</title></head><body style="font:16px/1.6 system-ui;max-width:460px;margin:12vh auto;padding:0 20px">'
                            f'<h1 style="font-size:20px">지금은 작업 공간이 모두 사용 중입니다</h1><p>내 프로젝트와 결과는 그대로 저장돼 있습니다. {wait}초 뒤 자동으로 다시 시도합니다. 계속 안 열리면 잠시 뒤 새로고침하세요.</p></body></html>')
                    return self.send(503, page.encode("utf-8"), "text/html; charset=utf-8", [("Retry-After", str(wait))])
                return self.send(503, json.dumps({"error": f"작업 공간이 모두 사용 중입니다. {wait}초 뒤 다시 시도하세요. 저장된 작업은 그대로입니다", "retry_after_s": wait, "code": "workspace_busy"}, ensure_ascii=False).encode(), extra=[("Retry-After", str(wait))])
            workers.begin(uid)
            headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP and k.lower() != "cookie" and not k.lower().startswith("x-forwarded-")}
            c = http.client.HTTPConnection("127.0.0.1", wp, timeout=300)
            try:
                c.request(self.command, self.path, body or None, headers)
                r = c.getresponse()
                data = r.read()
                self.send_response(r.status)
                for k, v in r.getheaders():
                    if k.lower() not in HOP | {"content-length", "server", "date"}:
                        self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except (OSError, http.client.HTTPException):
                self.send(502, b'{"error":"backend unavailable"}')
            finally:
                c.close()
                workers.end(uid)

        do_GET = do_POST = handle_any

    class Srv(ThreadingHTTPServer):
        request_queue_size = 128
        daemon_threads = True
    return Srv(("127.0.0.1", port), H)


def cleanup_test(data: Path, domain: str, apply: bool, archive: str | None) -> dict[str, Any]:
    """이메일이 @domain으로 끝나는 시험 계정만 대상으로 한다(실제 사용자 계정·폴더는 건드리지 않는다). 지우기 전 폴더를 archive로 옮겨 보관할 수 있다."""
    import shutil
    store = AuthStore(data)
    d = store._read()
    dom = "@" + domain.lower().lstrip("@")
    targets = {u: v["email"] for u, v in d["users"].items() if v["email"].endswith(dom)}
    keep = [v["email"] for u, v in d["users"].items() if u not in targets]
    out: dict[str, Any] = {"apply": apply, "test_users": sorted(targets.values()), "kept_users": sorted(keep)}
    if not apply:
        return out
    for uid in targets:
        src = data / "users" / uid
        if src.exists():
            if archive:
                Path(archive).mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(Path(archive) / uid))
            else:
                shutil.rmtree(src)
    with store._tx() as d:
        for u in targets:
            d["users"].pop(u, None)
        d["sessions"] = {k: v for k, v in d["sessions"].items() if v["uid"] not in targets}
        d["invites"] = {k: v for k, v in d["invites"].items() if v["email"] not in targets.values()}
        store._write(d)
    out["removed"] = len(targets)
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    inv = sub.add_parser("invite", help="일회용 초대 링크를 만든다")
    inv.add_argument("--data", required=True); inv.add_argument("--email", required=True); inv.add_argument("--days", type=float, default=14); inv.add_argument("--valid-hours", type=float, default=72); inv.add_argument("--public-base", required=True)
    rv = sub.add_parser("revoke", help="사용자의 로그인 세션을 모두 끊는다")
    rv.add_argument("--data", required=True); rv.add_argument("--email", required=True)
    ls = sub.add_parser("users"); ls.add_argument("--data", required=True)
    rq = sub.add_parser("requests", help="로그인 화면에서 들어온 새 초대 요청 목록(이메일·시각)"); rq.add_argument("--data", required=True)
    ct = sub.add_parser("cleanup-test", help="시험 계정(이메일 도메인 지정)의 사용자와 폴더를 정리한다. --apply가 없으면 목록만 보인다")
    ct.add_argument("--data", required=True); ct.add_argument("--domain", required=True); ct.add_argument("--apply", action="store_true"); ct.add_argument("--archive", help="지우기 전 보관할 폴더")
    sv = sub.add_parser("serve")
    sv.add_argument("--data", required=True, help="사용자 폴더·auth.json 위치(저장소 밖)"); sv.add_argument("--assets", required=True); sv.add_argument("--public-base", required=True)
    sv.add_argument("--port", type=int, default=8840); sv.add_argument("--s8-url", default=""); sv.add_argument("--llm", default=""); sv.add_argument("--generator", default="")
    sv.add_argument("--legacy-admins", default="", help="과거 화면을 열 수 있는 이메일(쉼표). 비우면 아무도 못 연다")
    sv.add_argument("--max-workers", type=int, default=4); sv.add_argument("--idle-minutes", type=float, default=30); sv.add_argument("--insecure-cookie", action="store_true", help="HTTPS가 아닌 시험용")
    a = ap.parse_args(argv)
    if a.cmd == "invite":
        tok = AuthStore(Path(a.data)).invite(a.email, a.days, a.valid_hours)
        print(a.public_base.rstrip("/") + "/join?token=" + tok)
        return
    if a.cmd == "revoke":
        print(AuthStore(Path(a.data)).revoke_user(a.email), "세션 철회")
        return
    if a.cmd == "requests":
        print(json.dumps(AuthStore(Path(a.data)).pending_requests(), ensure_ascii=False, indent=1))
        return
    if a.cmd == "users":
        print(json.dumps(AuthStore(Path(a.data)).users(), ensure_ascii=False, indent=1))
        return
    if a.cmd == "cleanup-test":
        print(json.dumps(cleanup_test(Path(a.data), a.domain, a.apply, a.archive), ensure_ascii=False, indent=1))
        return
    base = a.public_base.rstrip("/")
    store = AuthStore(Path(a.data))
    w = Workers(Path(a.data), base, default_cmd(a), max_workers=a.max_workers, idle_s=a.idle_minutes * 60)
    srv = make_front(a.port, store, w, base, secure_cookie=not a.insecure_cookie, legacy_admins={e for e in a.legacy_admins.split(',') if e.strip()})
    threading.Thread(target=lambda: [(time.sleep(60), w.reap()) for _ in iter(int, 1)], daemon=True).start()
    print(json.dumps({"front": base, "port": a.port, "max_workers": a.max_workers}), flush=True)
    try:
        srv.serve_forever()
    finally:
        w.stop_all()


if __name__ == "__main__":
    main()
