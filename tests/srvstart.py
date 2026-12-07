"""자식 서버의 시작 주소 줄을 기한 안에 읽는다. 기한이 지나면 자식을 정리하고 지금까지의 출력을 실패 메시지에 담는다
(파이프 출력 버퍼 때문에 주소 줄이 오지 않아 CI가 90분 동안 멈췄던 일의 재발 방지)."""
from __future__ import annotations

import queue
import subprocess
import threading


def start_line(p: subprocess.Popen, timeout: float = 60.0) -> str:
    q: queue.Queue[str] = queue.Queue()
    seen: list[str] = []

    def pump() -> None:
        try:
            for ln in p.stdout:                       # 시작 줄 이후에도 계속 비워 자식이 파이프에 막히지 않게 한다
                seen.append(ln)
                if len(seen) == 1:
                    q.put(ln)
        except (ValueError, OSError):
            pass
        finally:
            if not seen:
                q.put("")

    threading.Thread(target=pump, daemon=True).start()
    try:
        return q.get(timeout=timeout)
    except queue.Empty:
        p.kill()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        raise AssertionError(f"서버가 {timeout:.0f}초 안에 시작 주소를 내보내지 않았다(종료코드 {p.poll()}). 지금까지의 출력: {''.join(seen)[-800:]!r}")
