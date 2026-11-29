"""새 Studio의 기본 대화: 대상·프로젝트 없이 시작하고, 인사·일반 설명·후속 대화를 실제 LLM으로 한다.

- 요청하지 않은 볼트·본딩 결과를 만들거나 보여 주지 않는다. 장면·이미지·계산은 아직 이 대화에 연결되지 않았고, 그 상태는 코드가 정한 능력 표(`CAPABILITIES`)로
  LLM에 알려 주고 화면에도 그대로 보여 준다(연결되지 않은 일을 한다고 말하지 않게 하기 위함).
- 답문은 LLM이 쓰는 설명이다. 이 대화에서 나온 숫자는 계산·측정 결과가 아니다. 물리 단위가 붙은 숫자가 답에 있으면 코드가 그 사실을 답 끝에 덧붙인다
  (LLM의 말을 믿지 않고 코드가 표시한다). 물리 수치는 계산·측정 도구가 연결된 뒤 그 결과에서만 나온다(C1).
- 대화 기록은 `studio_chat.json`에 원자적으로 저장하고 다시 열면 복원한다. 프로젝트 manifest에는 아직 넣지 않았다(대상 없는 프로젝트 표현은 세계 계약 최소판 몫).
- LLM은 `provider.complete()`로만 부른다(공급자 SDK 직접 호출 없음).
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from cont.dialogue.context import ContextLimits, build_messages, configured_limits

FILE = "studio_chat.json"
SCHEMA = 1
MAX_TEXT = 600
MAX_REPLY = 4000
MAX_TURNS_KEPT = 400

# 능력 표: (이름, 상태, 설명). 상태는 코드가 정한다. 연결되면 여기서만 고친다.
CAPABILITIES: tuple[tuple[str, str, str], ...] = (
    ("대화·일반 설명", "연결됨", "인사, 개념·원리 설명, 후속 질문. 이 대화의 숫자는 계산·측정 결과가 아니다"),
    ("장면(3D·4D) 만들기·수정", "연결 전", "본딩 적층 장면 대화는 별도 화면(장면 대화)에서만 된다. 이 화면에는 아직 연결되지 않았다"),
    ("이미지 만들기", "연결 전", "이 화면에는 연결되지 않았다"),
    ("물리 계산·그래프", "연결 전", "계산 도구가 연결되지 않아 온도·응력·변형 같은 수치를 계산해 줄 수 없다"),
    ("프로젝트 저장", "일부", "대화 기록만 저장하고 다시 열면 복원한다. 결과물 저장은 아직 없다"),
)

SYSTEM_PROMPT = (
    "너는 ConT Studio의 대화 도우미다. 물리와 제조에 밝은 한국어 대화 상대로, 사용자의 말에 자연스럽게 답한다. "
    "사용자가 인사하면 인사로 답한다. 사용자가 인사하지 않았으면 인사로 시작하지 않고, 대화 도중에 다시 인사하지 않는다. 개념이나 원리 질문에는 쉬운 말로 설명하며, 앞선 대화를 기억해 후속 질문에 이어 답한다. "
    "대상이나 프로젝트가 없어도 대화한다. 사용자가 요청하지 않은 볼트·본딩·특정 장면 이야기를 먼저 꺼내지 않는다. "
    "아래 '능력 표'에 '연결됨'이라고 적힌 일만 지금 할 수 있다고 말한다. '연결 전'인 일을 요청받으면 한 것처럼 꾸미지 말고, 지금 연결되지 않았다고 솔직히 말한 뒤 "
    "지금 가능한 설명이나 다음에 할 수 있는 말을 제안한다. "
    "특정 대상·조건의 온도·응력·변형·압력 같은 물리 수치를 계산한 것처럼 말하지 않는다. 일반 원리 설명에서 예로 드는 숫자는 '예시' 또는 '일반적으로'라고 밝힌다. "
    "답은 일반 문장으로만 쓴다(JSON·코드 블록·표를 쓰지 않는다). 짧게 답하고, 필요할 때만 길게 설명한다."
)

# 물리 단위가 붙은 숫자(예: 100 °C, 250MPa, 3.5 mm). 계산·측정 결과가 아니라는 표시를 코드가 붙이는 기준이다.
_PHYS_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?\s*(?:°\s?[CF]|℃|K\b|MPa|GPa|kPa|Pa\b|N·m|Nm\b|kN|N\b|W/m|W\b|J\b|kJ|mm|µm|μm|um|nm|cm|kg|g/cm|m/s|℃/s|도\b|켈빈|메가파스칼|기가파스칼|뉴턴)")
NUMERIC_NOTICE = "※ 위 숫자는 일반 설명용 예시이며 이 대화에서 계산·측정한 결과가 아닙니다."
UNCONNECTED_REPLY = "대화를 만들 LLM 공급자가 연결되어 있지 않습니다. 지금은 답할 수 없습니다."


class StudioChatError(Exception):
    pass


@dataclass
class StudioTurn:
    text: str
    kind: str                       # chat | refused
    reply: str
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"text": self.text, "kind": self.kind, "reply": self.reply}
        if self.data:
            d["data"] = self.data
        return d

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "StudioTurn":
        if not isinstance(d, Mapping) or d.get("kind") not in ("chat", "refused") or not isinstance(d.get("text"), str) or not isinstance(d.get("reply"), str):
            raise StudioChatError("대화 기록 항목의 모양이 맞지 않습니다")
        data = d.get("data")
        return cls(d["text"], d["kind"], d["reply"], dict(data) if isinstance(data, Mapping) else {})


def capability_table() -> list[dict[str, str]]:
    return [{"name": n, "state": s, "note": d} for n, s, d in CAPABILITIES]


def _capability_text() -> str:
    return "능력 표(코드가 정한 현재 상태):\n" + "\n".join(f"- {n}: {s} — {d}" for n, s, d in CAPABILITIES)


def mark_numbers(reply: str) -> tuple[str, bool]:
    """물리 단위가 붙은 숫자가 있으면 계산·측정 결과가 아니라는 표시를 코드가 덧붙인다."""
    if _PHYS_NUM.search(reply) and NUMERIC_NOTICE not in reply:
        return reply.rstrip() + "\n" + NUMERIC_NOTICE, True
    return reply, False


def _clean_reply(raw: Any) -> str:
    s = raw if isinstance(raw, str) else ""
    s = s.strip()
    fence = re.fullmatch(r"```[a-zA-Z]*\n?(.*?)\n?```", s, flags=re.S)       # 모델이 전체를 코드 블록으로 감싸는 경우
    if fence:
        s = fence.group(1).strip()
    return s[:MAX_REPLY]


class StudioSession:
    def __init__(self, provider: Any | None = None, *, root: str | Path | None = None, limits: ContextLimits | None = None, llm_opts: Mapping[str, Any] | None = None):
        self.provider = provider
        self.root = Path(root) if root is not None else None
        self.limits = limits or configured_limits()
        self.llm_opts = dict(llm_opts or {})
        self.turns: list[StudioTurn] = []
        if self.root is not None and (self.root / FILE).exists():
            self.turns = self._load()

    # --- 저장 ---
    def _load(self) -> list[StudioTurn]:
        try:
            body = json.loads((self.root / FILE).read_text(encoding="utf-8"))
            if not isinstance(body, Mapping) or body.get("schema") != SCHEMA or not isinstance(body.get("turns"), list):
                raise StudioChatError("대화 파일의 형식이 맞지 않습니다")
            return [StudioTurn.from_dict(d) for d in body["turns"]]
        except (OSError, ValueError) as e:
            raise StudioChatError(f"대화 파일을 읽지 못했습니다: {type(e).__name__}") from e

    def _save(self) -> None:
        if self.root is None:
            return
        self.root.mkdir(parents=True, exist_ok=True)
        body = {"schema": SCHEMA, "turns": [t.to_dict() for t in self.turns[-MAX_TURNS_KEPT:]]}
        tmp = self.root / (FILE + ".tmp")
        tmp.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.root / FILE)

    # --- 대화 ---
    def _messages(self, text: str) -> list[Any]:
        history = [(t.text, t.reply) for t in self.turns if t.kind == "chat"]          # 거절된 턴은 문맥에 넣지 않는다
        return build_messages(SYSTEM_PROMPT, _capability_text(), history, text, self.limits)

    def _end(self, t: StudioTurn) -> StudioTurn:
        self.turns.append(t)
        try:
            self._save()
        except OSError as e:
            t.data = {**t.data, "save_failed": type(e).__name__}
        return t

    def turn(self, text: str) -> StudioTurn:
        text = (text or "").strip()[:MAX_TEXT]
        if not text:
            return StudioTurn("", "refused", "말을 입력하세요.")                       # 기록하지 않는다
        if self.provider is None:
            return self._end(StudioTurn(text, "refused", UNCONNECTED_REPLY))
        try:
            raw = self.provider.complete(self._messages(text), **self.llm_opts).text
        except Exception as e:                                                      # 공급자 오류는 실패로 남기고 문맥에서는 뺀다
            return self._end(StudioTurn(text, "refused", f"LLM 호출에 실패했습니다({type(e).__name__}). 다시 시도해 주세요."))
        reply = _clean_reply(raw)
        if not reply:
            return self._end(StudioTurn(text, "refused", "LLM이 빈 답을 보냈습니다. 다시 시도해 주세요."))
        reply, noted = mark_numbers(reply)
        return self._end(StudioTurn(text, "chat", reply, {"numeric_notice": True} if noted else {}))

    def state_json(self) -> dict[str, Any]:
        return {"turns": [t.to_dict() for t in self.turns[-60:]], "capabilities": capability_table(),
                "llm": getattr(self.provider, "name", None), "saved": self.root is not None}
