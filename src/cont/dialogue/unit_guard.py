"""자유 대화 답변의 단위 검사. 힘(N)과 토크(N·m)를 섞거나, 조건 없이 토크↔힘 환산 수치를 단정한 답을 찾는다.
모델의 말을 '정확하다'고 판정하지 않는다. 구조적으로 확인할 수 있는 단위 혼동과 근거 없는 환산 주장만 잡는다."""
from __future__ import annotations

import re
from typing import Any

_NUM = r"\d[\d,]*(?:\.\d+)?(?:\s*[-~–]\s*\d[\d,]*(?:\.\d+)?)?"
# 토크 단위: Nm, N·m, N-m, N m, kgf·m, lbf·ft. 힘 단위: N, kN, kgf, lbf
_TORQUE = re.compile(rf"(?P<v>{_NUM})\s*(?P<u>N\s?[·⋅.\-]?\s?m(?![A-Za-z])|kgf\s?[·⋅.\-]?\s?m(?![A-Za-z])|lbf\s?[·⋅.\-]?\s?ft(?![A-Za-z]))", re.I)
_FORCE = re.compile(rf"(?P<v>{_NUM})\s*(?P<u>kN(?![A-Za-z])|N(?![A-Za-z])|kgf(?![A-Za-z])|lbf(?![A-Za-z])|뉴턴)(?!\s?[·⋅.\-]?\s?m\b)")
_FORCE_WORDS = ("클램프력", "클램핑력", "체결력", "축력", "예압", "프리로드", "축방향 힘", "장력", "하중", "클램프 힘", "누르는 힘")
_TORQUE_WORDS = ("토크", "조임", "회전력")
_GROUND = ("마찰", "너트 계수", "토크 계수", "윤활", "나사", "가정", "조건", "K=", "K ≈", "계산기", "계산 결과")
WINDOW = 16


def _dist(text: str, a: int, b: int, words: tuple[str, ...]) -> int | None:
    """숫자 구간 [a,b) 가까이(WINDOW 안)에 있는 말까지의 가장 짧은 글자 거리. 없으면 None."""
    best = None
    for w in words:
        for m in re.finditer(re.escape(w), text):
            d = 0 if (m.start() < b and m.end() > a) else (m.start() - b if m.start() >= b else a - m.end())
            if d <= WINDOW and (best is None or d < best):
                best = d
    return best


def unit_issues(reply: str) -> list[dict[str, Any]]:
    """단위 혼동과 근거 없는 환산을 찾아 [{code, text, detail}]로 돌려준다. 없으면 빈 목록."""
    out: list[dict[str, Any]] = []
    for m in _TORQUE.finditer(reply):                                     # 토크 단위 숫자가 힘 말에 더 가까우면 힘을 토크 단위로 적은 것
        f, t = _dist(reply, m.start(), m.end(), _FORCE_WORDS), _dist(reply, m.start(), m.end(), _TORQUE_WORDS)
        if f is not None and (t is None or f < t):
            out.append({"code": "force_in_torque_unit", "text": m.group(0), "detail": f"힘(N)을 뜻하는 말 옆의 값이 토크 단위({m.group('u')})입니다"})
    for m in _FORCE.finditer(reply):                                      # 힘 단위 숫자가 토크 말에 더 가까우면 토크를 힘 단위로 적은 것
        f, t = _dist(reply, m.start(), m.end(), _FORCE_WORDS), _dist(reply, m.start(), m.end(), _TORQUE_WORDS)
        if t is not None and (f is None or t < f):
            out.append({"code": "torque_in_force_unit", "text": m.group(0), "detail": "토크를 뜻하는 말 옆의 값이 힘 단위(N)입니다. 토크는 N·m입니다"})
    if not out and _TORQUE.search(reply) and any(w in reply for w in ("클램프력", "클램핑력", "체결력", "축력", "예압")) \
            and any(w in reply for w in _TORQUE_WORDS) and not any(g in reply for g in _GROUND):
        out.append({"code": "ungrounded_conversion", "text": "", "detail": "토크와 체결력의 환산 수치를 마찰·지름 조건 없이 단정했습니다"})
    return out


CORRECTION = ("직전 답에 단위 문제가 있었습니다: {why}. 힘은 N(kN), 토크는 N·m로 구분해 다시 쓰세요. "
              "토크와 체결력(축력)의 관계는 마찰·나사 조건에 따라 달라지므로 그 조건이 주어지지 않았으면 환산 숫자를 말하지 말고, 관계식과 필요한 조건만 설명하세요.")
SAFE_REPLY = ("토크와 클램프력(축력)은 단위가 다른 양입니다. 토크는 N·m, 힘은 N으로 씁니다. 둘의 관계는 대략 T = K·d·F(K: 마찰에 따른 토크 계수, d: 볼트 지름, F: 축력)처럼 "
              "마찰·윤활·나사 조건에 따라 크게 달라지므로, 그 조건 없이 한 숫자로 환산해 말씀드리지 않습니다. 지름과 마찰 조건을 알려 주시면 계산 요청으로 이어갈 수 있는지 확인해 드리겠습니다.")
