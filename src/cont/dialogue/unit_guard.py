"""자유 대화 답변의 단위 검사. 힘(N)과 토크(N·m)를 섞거나, 조건 없이 토크↔힘 환산 수치를 단정한 답을 찾는다.
모델의 말을 '정확하다'고 판정하지 않는다. 구조적으로 확인할 수 있는 단위 혼동과 근거 없는 환산 주장만 잡는다."""
from __future__ import annotations

import re
from typing import Any

_NUM = r"\d[\d,]*(?:\.\d+)?(?:\s*[-~–]\s*\d[\d,]*(?:\.\d+)?)?"
# 단위 표기 변형: N·m, N⋅m, N-m, N*m, N×m, Nm, N m, kN·m, N·mm, 뉴턴미터, 뉴턴·미터, kgf·m, lbf·ft. 한국어 조사(이고·은·의…)가 바로 붙어도 단위로 읽는다.
# 영문 글자만 단위 끝 경계로 본다(한글은 경계가 아님). nm(나노미터) 같은 소문자 n은 토크로 보지 않는다.
_SEP = r"\s?[·⋅∙•ㆍ.\-*×]?\s?"
_TQ_UNIT = (rf"(?:[kM]?N{_SEP}m{{1,2}}(?![A-Za-z])|[Kk][Gg][Ff]{_SEP}m{{1,2}}(?![A-Za-z])|[Ll][Bb][Ff]{_SEP}(?:ft|in)(?![A-Za-z])"
            rf"|(?:킬로)?뉴턴\s?[·⋅∙•ㆍ.\-]?\s?미터)")
_TORQUE = re.compile(rf"(?P<v>{_NUM})\s*(?P<u>{_TQ_UNIT})")
_FORCE = re.compile(rf"(?P<v>{_NUM})\s*(?P<u>kN(?![A-Za-z])|N(?![A-Za-z])|[Kk][Gg][Ff](?![A-Za-z])|[Ll][Bb][Ff](?![A-Za-z])|킬로뉴턴|뉴턴|[Nn]ewtons?(?![A-Za-z]))"
                    rf"(?!{_SEP}m{{1,2}}(?![A-Za-z]))(?!\s?[·⋅∙•ㆍ.\-]?\s?미터)(?!\s?/)")
# 환산을 말하는 표현: 토크 값과 힘 값을 이어 주는 말
_CUE = re.compile(r"≈|≒|=|약|정도|해당|대응|환산|수준|→|⇒|이면|일\s?때|라면|에\s?상당")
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


def _vals(rx: re.Pattern[str], text: str) -> list[tuple[int, int, str]]:
    return [(m.start(), m.end(), re.sub(r"[,\s]", "", m.group("v"))) for m in rx.finditer(text)]


def unit_issues(reply: str, user_text: str = "") -> list[dict[str, Any]]:
    """단위 혼동과 근거 없는 환산을 찾아 [{code, text, detail}]로 돌려준다. 없으면 빈 목록.
    user_text는 사용자가 말한 글. 사용자가 준 숫자는 되풀이해도 '환산 단정'으로 보지 않는다."""
    out: list[dict[str, Any]] = []
    for m in _TORQUE.finditer(reply):                                     # 토크 단위 숫자가 힘 말에 더 가까우면 힘을 토크 단위로 적은 것
        f, t = _dist(reply, m.start(), m.end(), _FORCE_WORDS), _dist(reply, m.start(), m.end(), _TORQUE_WORDS)
        if f is not None and (t is None or f < t):
            out.append({"code": "force_in_torque_unit", "text": m.group(0), "detail": f"힘(N)을 뜻하는 말 옆의 값이 토크 단위({m.group('u')})입니다"})
    for m in _FORCE.finditer(reply):                                      # 힘 단위 숫자가 토크 말에 더 가까우면 토크를 힘 단위로 적은 것
        f, t = _dist(reply, m.start(), m.end(), _FORCE_WORDS), _dist(reply, m.start(), m.end(), _TORQUE_WORDS)
        if t is not None and (f is None or t < f):
            out.append({"code": "torque_in_force_unit", "text": m.group(0), "detail": "토크를 뜻하는 말 옆의 값이 힘 단위(N)입니다. 토크는 N·m입니다"})
    if out or "계산기" in reply or "계산 결과" in reply:
        return out
    given = {re.sub(r"[,\s]", "", x.group("v")) for rx in (_TORQUE, _FORCE) for x in rx.finditer(user_text or "")}
    tq, fc = _vals(_TORQUE, reply), _vals(_FORCE, reply)
    for ta, tb, tv in tq:                                                 # 토크 값과 힘 값을 '≈·약·이면' 같은 말로 이은 환산: 사용자가 준 값이 아니면 근거 없는 환산
        for fa, fb, fv in fc:
            a, b = (tb, fa) if tb <= fa else (fb, ta)
            if 0 <= b - a <= 40 and _CUE.search(reply[a:b]) and not ({tv, fv} <= given):
                out.append({"code": "ungrounded_conversion", "text": reply[min(ta, fa):max(tb, fb)], "detail": "토크와 체결력을 숫자로 환산했지만 마찰·지름 조건이나 계산 결과가 없습니다"})
                return out
    new_pair = bool(tq) and bool(fc) and not all(v in given for v in [x[2] for x in tq + fc])   # 토크 값과 힘 값이 같이 나오는데 사용자가 준 값이 아님
    if new_pair and any(w in reply for w in ("클램프력", "클램핑력", "체결력", "축력", "예압")) \
            and any(w in reply for w in _TORQUE_WORDS) and not any(g in reply for g in _GROUND):
        out.append({"code": "ungrounded_conversion", "text": "", "detail": "토크와 체결력의 환산 수치를 마찰·지름 조건 없이 단정했습니다"})
    return out


CORRECTION = ("직전 답에 단위 문제가 있었습니다: {why}. 힘은 N(kN), 토크는 N·m로 구분해 다시 쓰세요. "
              "토크와 체결력(축력)의 관계는 마찰·나사 조건에 따라 달라지므로 그 조건이 주어지지 않았으면 환산 숫자를 말하지 말고, 관계식과 필요한 조건만 설명하세요.")
SAFE_REPLY = ("토크와 클램프력(축력)은 단위가 다른 양입니다. 토크는 N·m, 힘은 N으로 씁니다. 둘의 관계는 대략 T = K·d·F(K: 마찰에 따른 토크 계수, d: 볼트 지름, F: 축력)처럼 "
              "마찰·윤활·나사 조건에 따라 크게 달라지므로, 그 조건 없이 한 숫자로 환산해 말씀드리지 않습니다. 지름과 마찰 조건을 알려 주시면 계산 요청으로 이어갈 수 있는지 확인해 드리겠습니다.")
