"""인증 저장의 동시 변경: 서로 다른 **프로세스**(웹 서버와 CLI 역할)가 동시에 초대·소비·철회해도 기록이 유실되거나 중복 소비되지 않는다.
시험용 프로세스는 같은 폴더의 auth.json을 직접 연다(실제 서버·네트워크 없음)."""
import json
import subprocess
import sys
import textwrap
from pathlib import Path

SRC = str(Path(__file__).resolve().parents[1] / "src")


def _run(code: str, *args: str) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", textwrap.dedent(code), SRC, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


INVITE = """
import sys; sys.path.insert(0, sys.argv[1])
from pathlib import Path
from cont.public_front import AuthStore
st = AuthStore(Path(sys.argv[2])); n = int(sys.argv[3]); tag = sys.argv[4]
for i in range(n):
    st.invite(f"{tag}{i}@example.com")
print("ok")
"""

CONSUME = """
import sys; sys.path.insert(0, sys.argv[1])
from pathlib import Path
from cont.public_front import AuthStore
st = AuthStore(Path(sys.argv[2]))
r = st.consume(sys.argv[3])
print("won" if r else "lost")
"""


def test_parallel_processes_do_not_lose_invites(tmp_path):
    ps = [_run(INVITE, str(tmp_path), "40", f"p{k}x") for k in range(4)]
    for p in ps:
        out, err = p.communicate(timeout=120)
        assert p.returncode == 0 and out.strip() == "ok", err
    d = json.loads((tmp_path / "auth.json").read_text(encoding="utf-8"))
    assert len(d["invites"]) == 160                           # 4프로세스 × 40건이 모두 남아 있다
    assert not list(tmp_path.glob("auth.*.tmp"))              # 임시파일이 남지 않는다


def test_same_invite_consumed_once_across_processes(tmp_path):
    sys.path.insert(0, SRC)
    from cont.public_front import AuthStore
    tok = AuthStore(tmp_path).invite("once@example.com")
    ps = [_run(CONSUME, str(tmp_path), tok) for _ in range(6)]
    res = [p.communicate(timeout=60)[0].strip() for p in ps]
    assert res.count("won") == 1 and res.count("lost") == 5
    d = json.loads((tmp_path / "auth.json").read_text(encoding="utf-8"))
    assert len(d["users"]) == 1 and len(d["sessions"]) == 1


def test_invite_during_consume_keeps_both(tmp_path):
    sys.path.insert(0, SRC)
    from cont.public_front import AuthStore
    st = AuthStore(tmp_path)
    tok = st.invite("a@example.com")
    ps = [_run(INVITE, str(tmp_path), "30", "n"), _run(CONSUME, str(tmp_path), tok)]
    outs = [p.communicate(timeout=60)[0].strip() for p in ps]
    assert outs == ["ok", "won"]
    d = json.loads((tmp_path / "auth.json").read_text(encoding="utf-8"))
    assert len(d["invites"]) == 31 and len(d["sessions"]) == 1   # 소비 결과(세션)와 새 초대가 서로 지우지 않았다


def test_logout_vs_revoke_and_unused_invite(tmp_path):
    sys.path.insert(0, SRC)
    from cont.public_front import AuthStore
    st = AuthStore(tmp_path)
    uid, s1 = st.consume(st.invite("u@example.com"))
    _, s2 = st.consume(st.invite("u@example.com"))             # 같은 사용자의 두 번째 기기 세션
    pending = st.invite("u@example.com")                        # 아직 쓰지 않은 초대
    st.logout(s1)                                               # 현재 세션 종료: 다른 세션·미사용 초대는 그대로
    assert st.session_user(s1) is None and st.session_user(s2) == uid and st.peek(pending) is not None
    assert st.revoke_user("u@example.com") == 1                 # 접근 철회: 남은 세션 종료
    assert st.session_user(s2) is None
    assert st.peek(pending) is None and st.consume(pending) is None   # 미사용 초대도 무효
