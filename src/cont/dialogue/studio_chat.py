"""새 Studio의 기본 대화: 대상·프로젝트 없이 시작하고, 인사·일반 설명·후속 대화를 실제 LLM으로 한다.

- 요청하지 않은 볼트·본딩 결과를 만들거나 보여 주지 않는다. 장면·이미지·계산은 아직 이 대화에 연결되지 않았고, 그 상태는 코드가 정한 능력 표(`CAPABILITIES`)로
  LLM에 알려 주고 화면에도 그대로 보여 준다(연결되지 않은 일을 한다고 말하지 않게 하기 위함).
- 답문은 LLM이 쓰는 설명이다. 이 대화에서 나온 숫자는 계산·측정 결과가 아니다. 물리 단위가 붙은 숫자가 답에 있으면 코드가 그 사실을 답 끝에 덧붙인다
  (LLM의 말을 믿지 않고 코드가 표시한다). 물리 수치는 계산·측정 도구가 연결된 뒤 그 결과에서만 나온다(C1).
- 대화 기록은 `studio_chat.json`에 원자적으로 저장하고 다시 열면 복원한다. 프로젝트 manifest에는 아직 넣지 않았다(대상 없는 프로젝트 표현은 세계 계약 최소판 몫).
- LLM은 `provider.complete()`로만 부른다(공급자 SDK 직접 호출 없음).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

from cont.dialogue.context import ContextLimits, build_messages, configured_limits
from cont.dialogue.studio_jobs import Cancelled, NoJob
from cont.generation import GenerationCancelled, GenerationError, ImageRequest
from cont.objspec import ObjectSpec, ObjectSpecError, ViewState, hybrid_bonding_stack

FILE = "studio_chat.json"
SCHEMA = 1
MAX_TEXT = 600
MAX_REPLY = 4000
MAX_TURNS_KEPT = 400
IMAGE_DIR = "images"
SCENE_DIR = "scenes"
SCENE_ID = re.compile(r"^scn-\d{3,}-[0-9a-f]{12}$")
# 대화로 만들 수 있는 장면 템플릿. 치수는 설명용 값이다(실측·계산 아님). 새 템플릿은 여기에만 추가한다.
SCENE_TEMPLATES: dict[str, tuple[str, Any]] = {"hybrid_bonding_stack": ("하이브리드 본딩 층 구조(설명용)", hybrid_bonding_stack)}
SCENE_NOTE = "이 장면은 설명용 템플릿이며 치수·움직임은 계산·측정 결과가 아닙니다. 재생 시간은 물리 시간이 아닙니다."
MAX_IMAGE_PROMPT = 600
IMAGE_ID = re.compile(r"^img-\d{3,}-[0-9a-f]{12}$")
IMAGE_NOTE = "이 그림은 설명을 돕는 표현이며 물리 계산·측정 결과가 아닙니다."
FAKE_NOTE = "※ 가짜 생성기가 만든 자리표시 그림입니다. 실제 이미지 생성이 아닙니다."

# 능력 표: (이름, 상태, 설명). 상태는 코드가 정한다. 연결되면 여기서만 고친다.
CAPABILITIES: tuple[tuple[str, str, str], ...] = (
    ("대화·일반 설명", "연결됨", "인사, 개념·원리 설명, 후속 질문. 이 대화의 숫자는 계산·측정 결과가 아니다"),
    ("장면(3D·4D) 보기", "일부", "요청하면 설명용 층 구조 장면을 만들어 결과 카드로 보여 주고, 크게 열어 회전·확대·부품 선택·단계 재생(접근·정렬·접촉)을 할 수 있다. 장면 수정·치수 편집(CAD)·물리 계산은 이 화면에 연결되지 않았다"),
    ("이미지 만들기", "연결 전", "이 화면에는 연결되지 않았다"),                        # 생성기가 있으면 _capabilities()가 바꾼다
    ("물리 계산·그래프", "연결 전", "계산 도구가 연결되지 않아 온도·응력·변형 같은 수치를 계산해 줄 수 없다"),
    ("프로젝트 저장", "일부", "대화 기록과 만든 이미지 파일을 저장하고 다시 열면 복원한다(남기는 대화는 최근 400턴). 프로젝트 전체 저장·결과 버전 관리는 아직 없다"),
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
    kind: str                       # chat | image | scene | refused
    reply: str
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"text": self.text, "kind": self.kind, "reply": self.reply}
        if self.data:
            d["data"] = self.data
        return d

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "StudioTurn":
        if not isinstance(d, Mapping) or d.get("kind") not in ("chat", "refused", "image", "scene") or not isinstance(d.get("text"), str) or not isinstance(d.get("reply"), str):
            raise StudioChatError("대화 기록 항목의 모양이 맞지 않습니다")
        data = d.get("data")
        return cls(d["text"], d["kind"], d["reply"], dict(data) if isinstance(data, Mapping) else {})


def _capabilities(generator: Any | None = None) -> tuple[tuple[str, str, str], ...]:
    """능력 표. 이미지 행은 생성기가 있을 때만 바뀐다: 실제 생성기=연결됨, 가짜 생성기=가짜(자리표시 그림이며 실제 이미지 아님)."""
    if generator is None:
        return CAPABILITIES
    real = bool(getattr(generator, "real", False))
    row = ("이미지 만들기", "연결됨" if real else "가짜",
           f"{getattr(generator, 'name', '생성기')}로 요청하면 만들어 대화 속 결과 카드로 보여 주고 크게 열어 볼 수 있다. 설명용 표현이며 물리 계산·측정 결과가 아니다" if real
           else "가짜 생성기가 자리표시 그림을 만든다. 실제 이미지 생성이 아니다")
    return tuple(row if n == "이미지 만들기" else (n, st, d) for n, st, d in CAPABILITIES)


def capability_table(generator: Any | None = None) -> list[dict[str, str]]:
    return [{"name": n, "state": s, "note": d} for n, s, d in _capabilities(generator)]


def _capability_text(generator: Any | None = None) -> str:
    return "능력 표(코드가 정한 현재 상태):\n" + "\n".join(f"- {n}: {s} — {d}" for n, s, d in _capabilities(generator))


IMAGE_RULE = (" 사용자가 그림·이미지를 만들어 달라고 명확히 요청했고 능력 표에서 '이미지 만들기'가 '연결됨'이나 '가짜'일 때만, 다른 글 없이 JSON 한 개 "
              "{\"make_image\":{\"prompt\":\"만들 그림을 영어 한두 문장으로 묘사\"}}만 출력한다. 요청하지 않았거나 '연결 전'이면 이 JSON을 쓰지 않는다. "
              "그림 묘사에 물리 수치(온도·응력 등)를 넣지 않는다. "
              "만든 그림의 픽셀은 볼 수 없다. 그림에 대해 물으면 만들 때 쓴 묘사(이력의 '요청 묘사')만 말하고, 거기 없는 모습은 지어내지 않으며 직접 확인할 수 없다고 밝힌다.")


SCENE_RULE = (" 사용자가 3D·4D 장면(예: 하이브리드 본딩의 접근·정렬·접촉)을 보여 달라고 명확히 요청했을 때만, 다른 글 없이 JSON 한 개 "
              "{\"make_scene\":{\"template\":\"hybrid_bonding_stack\"}}만 출력한다. 가능한 template은 hybrid_bonding_stack 하나뿐이며, 다른 대상은 아직 만들 수 없다고 말한다. "
              "장면은 설명용이다. 장면의 치수·움직임을 계산·측정 결과처럼 말하지 않는다.")


def parse_scene_request(raw: str) -> str | None:
    """LLM 출력이 장면 요청 JSON이면 template 이름을, 아니면 None. 모르는 template은 ValueError."""
    t = _clean_reply(raw)
    if not t.startswith("{"):
        return None
    try:
        obj = json.loads(t)
    except ValueError:
        return None
    if not isinstance(obj, Mapping) or "make_scene" not in obj:
        return None
    a = obj["make_scene"]
    name = a.get("template") if isinstance(a, Mapping) else None
    if name not in SCENE_TEMPLATES:
        raise ValueError(f"만들 수 없는 장면 template입니다(가능: {', '.join(SCENE_TEMPLATES)})")
    return name


def parse_image_request(raw: str) -> str | None:
    """LLM 출력이 이미지 요청 JSON이면 prompt를, 아니면 None. 모양이 비슷한데 틀린 것(빈 prompt 등)은 ValueError."""
    t = _clean_reply(raw)
    if not t.startswith("{"):
        return None
    try:
        obj = json.loads(t)
    except ValueError:
        return None
    if not isinstance(obj, Mapping) or "make_image" not in obj:
        return None
    a = obj["make_image"]
    prompt = a.get("prompt") if isinstance(a, Mapping) else None
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("이미지 요청에 prompt가 없습니다")
    return prompt.strip()[:MAX_IMAGE_PROMPT]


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
    """대화 상태(턴)와 저장. 모델 호출은 잠금 밖에서 하고, 턴 목록·파일 저장만 짧은 잠금(`_lock`)으로 보호한다.

    `run_turn(text, job)`은 작업 관리자(`studio_jobs`)의 실행기에서 부른다. `turn(text)`은 작업 관리 없이 바로 실행하는 같은 동작이다(시험·평가기용)."""

    def __init__(self, provider: Any | None = None, *, root: str | Path | None = None, limits: ContextLimits | None = None, llm_opts: Mapping[str, Any] | None = None,
                 generator: Any | None = None, before_image: Callable[[], Any] | None = None, after_image: Callable[[], Any] | None = None):
        self.provider, self.generator = provider, generator
        self.before_image, self.after_image = before_image, after_image          # GPU 메모리를 나눠 쓸 때 LLM·생성기를 번갈아 내리는 연결점
        self.root = Path(root) if root is not None else None
        self.limits = limits or configured_limits()
        self.llm_opts = dict(llm_opts or {})
        self._lock = threading.RLock()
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
        with self._lock:
            history = [(t.text, t.reply + (f"\n(요청 묘사: {t.data['image'].get('prompt', '')})" if t.kind == "image" else
                                              f"\n(만든 장면: {t.data['scene'].get('name', '')}, 설명용)" if t.kind == "scene" else ""))
                       for t in self.turns if t.kind in ("chat", "image", "scene")]                                  # 거절된 턴은 문맥에 넣지 않는다
        return build_messages(SYSTEM_PROMPT + (IMAGE_RULE if self.generator is not None else "") + SCENE_RULE, _capability_text(self.generator), history, text, self.limits)

    def _append(self, t: StudioTurn) -> StudioTurn:
        with self._lock:
            self.turns.append(t)
            try:
                self._save()
            except OSError as e:
                t.data = {**t.data, "save_failed": type(e).__name__}
        return t

    def _end(self, t: StudioTurn, job: Any) -> StudioTurn:
        """결과를 대화에 반영한다. 취소가 이미 요청됐으면 반영하지 않고 Cancelled를 던진다(늦게 도착한 결과를 정상 완료로 쓰지 않는다)."""
        if not job.begin_commit():
            raise Cancelled()
        return self._append(t)

    def turn(self, text: str) -> StudioTurn:
        return self.run_turn(text, NoJob())

    def run_turn(self, text: str, job: Any) -> StudioTurn:
        text = (text or "").strip()[:MAX_TEXT]
        if not text:
            return StudioTurn("", "refused", "말을 입력하세요.")                       # 기록하지 않는다
        if self.provider is None:
            return self._end(StudioTurn(text, "refused", UNCONNECTED_REPLY), job)
        msgs = self._messages(text)
        job.phase("llm")
        try:
            raw = self.provider.complete(msgs, **self.llm_opts).text
        except Exception as e:                                                      # 공급자 오류는 실패로 남기고 문맥에서는 뺀다
            return self._end(StudioTurn(text, "refused", f"LLM 호출에 실패했습니다({type(e).__name__}). 다시 시도해 주세요."), job)
        if job.cancelled():
            raise Cancelled()
        try:
            tpl = parse_scene_request(raw)
        except ValueError as e:
            return self._end(StudioTurn(text, "refused", f"장면 요청 형식이 맞지 않아 만들지 않았습니다: {e}"), job)
        if tpl is not None:
            return self._make_scene(text, tpl, job)
        if self.generator is not None:
            try:
                prompt = parse_image_request(raw)
            except ValueError as e:
                return self._end(StudioTurn(text, "refused", f"이미지 요청 형식이 맞지 않아 만들지 않았습니다: {e}"), job)
            if prompt is not None:
                return self._make_image(text, prompt, job)
        reply = _clean_reply(raw)
        if not reply:
            return self._end(StudioTurn(text, "refused", "LLM이 빈 답을 보냈습니다. 다시 시도해 주세요."), job)
        reply, noted = mark_numbers(reply)
        return self._end(StudioTurn(text, "chat", reply, {"numeric_notice": True} if noted else {}), job)

    # --- 이미지 ---
    def _next_image_no(self) -> int:
        """다음 이미지 번호. 남은 기록의 가장 큰 번호 다음 값(지워진 번호를 다시 쓰지 않는다)."""
        with self._lock:
            nums = [int(m.group(1)) for t in self.turns if t.kind == "image" and (m := re.match(r"img-(\d+)-", str(t.data.get("image", {}).get("id", ""))))]
        return 1 + max(nums, default=0)

    def images(self, offset: int = 0, limit: int = 24) -> dict[str, Any]:
        """저장된 이미지 기록을 최신 순으로 쪽 단위로 돌려준다. 화면의 최근 60턴 조회와 무관하게 남은 기록 전부를 찾을 수 있다."""
        with self._lock:
            recs = [{**t.data["image"], "turn": i} for i, t in enumerate(self.turns) if t.kind == "image" and isinstance(t.data.get("image"), Mapping)]
        recs.reverse()
        offset, limit = max(0, int(offset)), min(max(1, int(limit)), 100)
        return {"total": len(recs), "offset": offset, "images": recs[offset:offset + limit]}

    def _make_image(self, text: str, prompt: str, job: Any) -> StudioTurn:
        g = self.generator
        seed = self._next_image_no()
        warn = ""
        try:
            if self.before_image:
                job.phase("model_prep")
                try:
                    self.before_image()
                except Exception as e:                                           # 메모리 정리 실패는 조용히 넘기지 않고 실행 기록에 남기며, 생성은 한 번만 시도한다
                    warn = f"(GPU 메모리 정리에 실패했습니다: {type(e).__name__})"
                    job.note(f"이미지 전 LLM 해제 실패: {type(e).__name__}: {str(e)[:120]}")
            job.phase("generating")
            try:
                if getattr(g, "supports_cancel", False):
                    job.cancel_mode("interrupt")
                    res = g.generate(ImageRequest(prompt=prompt, seed=seed), should_cancel=job.cancelled)
                else:
                    res = g.generate(ImageRequest(prompt=prompt, seed=seed))
            finally:
                if self.after_image:
                    try:
                        self.after_image()
                    except Exception as e:
                        job.note(f"이미지 모델 해제 실패: {type(e).__name__}: {str(e)[:120]}")
        except GenerationCancelled:
            raise Cancelled()
        except (GenerationError, Exception) as e:
            msg = f"{type(e).__name__}: {str(e)[:120]}"
            if "out of memory" in str(e).lower() or "outofmemory" in type(e).__name__.lower():
                job.note("GPU 메모리 부족: 같은 요청을 자동으로 다시 시도하거나 모델을 반복해서 불러오지 않았습니다.")
            return self._end(StudioTurn(text, "refused", f"이미지를 만들지 못했습니다({msg}). {warn}".strip()), job)
        if job.cancelled():
            raise Cancelled()
        if not isinstance(res.png, bytes) or not res.png.startswith(b"\x89PNG"):
            return self._end(StudioTurn(text, "refused", "생성기가 올바른 PNG를 주지 않아 이미지를 쓰지 않았습니다."), job)
        if not job.begin_commit():                                              # 여기부터 취소할 수 없다
            raise Cancelled()
        job.phase("saving")
        n = self._next_image_no()
        iid = f"img-{n:03d}-{res.sha256[:12]}"
        saved = False
        if self.root is not None:
            d = self.root / IMAGE_DIR
            try:
                d.mkdir(parents=True, exist_ok=True)
                tmp = d / (iid + ".png.tmp")
                tmp.write_bytes(res.png)
                os.replace(tmp, d / (iid + ".png"))
                saved = True
            except OSError as e:
                return self._append(StudioTurn(text, "refused", f"이미지 파일을 저장하지 못했습니다({type(e).__name__}). 결과를 대화에 넣지 않았습니다."))
        rec = {**res.record(), "id": iid, "prompt": prompt, "saved": saved}
        reply = f"이미지를 만들었습니다({res.model}, seed {res.seed}). " + IMAGE_NOTE + ("" if res.real else "\n" + FAKE_NOTE)
        return self._append(StudioTurn(text, "image", reply, {"image": rec}))

    # --- 장면 ---
    def _next_scene_no(self) -> int:
        with self._lock:
            nums = [int(m.group(1)) for t in self.turns if t.kind == "scene" and (m := re.match(r"scn-(\d+)-", str(t.data.get("scene", {}).get("id", ""))))]
        return 1 + max(nums, default=0)

    def _make_scene(self, text: str, template: str, job: Any) -> StudioTurn:
        name, factory = SCENE_TEMPLATES[template]
        try:
            spec = factory()
            body = {"schema": 1, "template": template, "spec": spec.to_dict(), "view": ViewState().to_dict()}
            canon = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            sha = hashlib.sha256(canon.encode("utf-8")).hexdigest()
        except (ObjectSpecError, ValueError) as e:
            return self._end(StudioTurn(text, "refused", f"장면을 만들지 못했습니다({type(e).__name__}: {str(e)[:120]})."), job)
        if not job.begin_commit():
            raise Cancelled()
        job.phase("saving")
        iid = f"scn-{self._next_scene_no():03d}-{sha[:12]}"
        saved = False
        if self.root is not None:
            d = self.root / SCENE_DIR
            try:
                d.mkdir(parents=True, exist_ok=True)
                tmp = d / (iid + ".json.tmp")
                tmp.write_text(canon, encoding="utf-8")
                os.replace(tmp, d / (iid + ".json"))
                saved = True
            except OSError as e:
                return self._append(StudioTurn(text, "refused", f"장면 파일을 저장하지 못했습니다({type(e).__name__}). 결과를 대화에 넣지 않았습니다."))
        rec = {"id": iid, "kind": "scene", "name": name, "template": template, "spec_version": spec.version, "sha256": sha, "saved": saved,
               "dimension_status": spec.dimension_status, "origin": "template", "real": False,
               "capabilities": ["회전", "확대", "부품 선택", "단계 재생"], "editable": False}
        return self._append(StudioTurn(text, "scene", f"장면을 만들었습니다({name}). " + SCENE_NOTE, {"scene": rec}))

    def _scene_body(self, iid: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """기록에 있는 장면의 (기록, 파일 내용). 파일이 없거나 기록된 해시와 다르면 None."""
        if self.root is None or not SCENE_ID.match(iid or ""):
            return None
        with self._lock:
            rec = next((t.data["scene"] for t in self.turns if t.kind == "scene" and t.data.get("scene", {}).get("id") == iid), None)
        p = self.root / SCENE_DIR / (iid + ".json")
        if rec is None or not p.is_file():
            return None
        raw = p.read_text(encoding="utf-8")
        if hashlib.sha256(raw.encode("utf-8")).hexdigest() != rec.get("sha256"):
            return None
        try:
            return dict(rec), json.loads(raw)
        except ValueError:
            return None

    def scene_record(self, iid: str) -> dict[str, Any] | None:
        got = self._scene_body(iid)
        return got[0] if got else None

    def scene_spec(self, iid: str) -> tuple[ObjectSpec, ViewState] | None:
        got = self._scene_body(iid)
        if not got:
            return None
        try:
            return ObjectSpec.from_dict(got[1]["spec"]), ViewState.from_dict(got[1]["view"])
        except (ObjectSpecError, KeyError, ValueError):
            return None

    def results(self, offset: int = 0, limit: int = 24) -> dict[str, Any]:
        """이미지와 장면 결과를 최신 순으로 쪽 단위로 돌려준다(공통 결과 목록)."""
        with self._lock:
            recs = [{**t.data["image"], "kind": "image", "turn": i} if t.kind == "image" else {**t.data["scene"], "turn": i}
                    for i, t in enumerate(self.turns) if t.kind in ("image", "scene") and isinstance(t.data.get("image" if t.kind == "image" else "scene"), Mapping)]
        recs.reverse()
        offset, limit = max(0, int(offset)), min(max(1, int(limit)), 100)
        return {"total": len(recs), "offset": offset, "results": recs[offset:offset + limit]}

    def image_bytes(self, iid: str) -> bytes | None:
        """기록에 있는 이미지의 파일을 돌려준다. 파일이 없거나 기록된 해시와 다르면 None(바뀐 파일을 같은 결과로 내주지 않는다)."""
        if self.root is None or not IMAGE_ID.match(iid or ""):
            return None
        with self._lock:
            rec = next((t.data["image"] for t in self.turns if t.kind == "image" and t.data.get("image", {}).get("id") == iid), None)
        p = self.root / IMAGE_DIR / (iid + ".png")
        if rec is None or not p.is_file():
            return None
        b = p.read_bytes()
        return b if hashlib.sha256(b).hexdigest() == rec.get("sha256") else None

    def state_json(self) -> dict[str, Any]:
        with self._lock:
            return {"turns": [t.to_dict() for t in self.turns[-60:]], "images_total": sum(1 for t in self.turns if t.kind == "image"), "results_total": sum(1 for t in self.turns if t.kind in ("image", "scene")), "capabilities": capability_table(self.generator),
                    "llm": getattr(self.provider, "name", None), "saved": self.root is not None}
