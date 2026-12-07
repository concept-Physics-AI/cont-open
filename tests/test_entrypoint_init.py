"""R09: 고정 자료 읽기 모듈의 등록은 시험 도구(conftest)의 선행 import에 기대지 않는다. 새 프로세스에서 지원 진입점을 가져와 등록을 확인하고,
등록되지 않은 환경은 자료를 읽은 것처럼 두지 않고 명시 거절한다. 실제 제공 진입점: cont.dialogue.serve_studio(단독 서버), cont.runtime_gateway(통합 실행은 main() 안에서 serve_studio를 가져온다)."""
import os
import subprocess
import sys
from pathlib import Path

SRC = str(Path(__file__).resolve().parents[1] / "src")


def _fresh(code: str) -> str:
    env = {**os.environ, "PYTHONPATH": SRC}
    r = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def test_supported_entrypoints_register_pin_backends_in_a_new_process():
    code = "import sys; sys.path.insert(0, %r); import cont.dialogue.serve_studio; from cont.dialogue import results_index as r; print(','.join(sorted(r._BACKENDS)))" % SRC
    assert _fresh(code) == "pinned_ref,s8_pin"
    code2 = "import sys; sys.path.insert(0, %r); import cont.runtime_gateway as g; from cont.dialogue.serve_studio import make_server; from cont.dialogue import results_index as r; print(','.join(sorted(r._BACKENDS)))" % SRC
    assert _fresh(code2) == "pinned_ref,s8_pin"                                                    # 통합 실행이 쓰는 경로(main() 안의 import와 같은 모듈)


def test_unregistered_environment_refuses_instead_of_pretending_to_read(tmp_path):
    code = """
import sys; sys.path.insert(0, %r)
from cont.dialogue import results_index as ri
from cont.dialogue.studio_chat import StudioSession
class P:
    name = 'x'
    def complete(self, *a, **k): raise AssertionError('모델 호출 없음')
s = StudioSession(P(), root=%r)
ctx, why = s._draft_context({'refs': [{'kind': 'pin', 'id': 'pin-abc', 'revision': 1, 'digest': 'x'}]})
print(bool(ctx), 'not ready' if '준비되지 않아' in why else why)
""" % (SRC, str(tmp_path))
    assert _fresh(code) == "False not ready"
