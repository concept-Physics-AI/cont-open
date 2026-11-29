"""Studio 작업 관리(U2): 모델 실행을 화면 상태 조회와 분리하고, 작업 ID·상태·대기열·취소를 한곳에서 다룬다.

원칙
- 모델(LLM·이미지)을 부르는 일은 작업 하나씩 **한 실행기(스레드 하나)**에서 순서대로 한다. GPU를 한 번에 하나만 쓴다.
- 잠금은 작업 등록·상태 변경·결과 반영처럼 짧은 구간에만 잡는다. 모델이 도는 동안에는 잡지 않으므로 상태 조회·기존 결과 열기가 막히지 않는다.
- 작업 기록은 대화 기록과 다른 파일(`studio_jobs.json`)에 둔다. 요청 ID 중복 방지는 최근 `keep_jobs`건 기록 안에서만 보장하며(그보다 오래된 요청 ID는 새 요청으로 처리), 접수 기록을 쓰지 못하면 접수하지 않는다.
- 서버를 다시 켜면 끝나지 않은 작업은 '중단됨'으로만 표시한다. 자동으로 다시 실행하지 않는다.
- 취소는 실제 가능한 만큼만 한다: 대기 중이면 실행 전에 취소, 실행 중이면 모델이 중단을 지원할 때만 중단을 요청하고 아니면
  '취소 요청됨·현재 계산 종료 대기'로 두며 끝나도 그 결과를 대화에 반영하지 않는다. 결과 반영(commit)이 시작된 뒤에는 취소할 수 없다.
- 진행률은 만들지 않는다. 단계는 실제로 확인되는 것만 적는다(응답 중·모델 준비·생성 중·결과 저장).
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

import yaml

from cont.tolerance import CONFIG_DIR

FILE = "studio_jobs.json"
SCHEMA = 1
REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
ACTIVE = ("queued", "running", "cancel_requested")
FINISHED = ("completed", "failed", "cancelled", "interrupted", "blocked")
PHASES = ("llm", "model_prep", "generating", "saving")
CANCEL_MODES = ("before_start", "wait_for_current", "interrupt")


class JobError(Exception):
    pass


class QueueFull(JobError):
    pass


class PersistFailed(JobError):
    """작업 기록 파일을 쓰지 못해 접수하지 않았다(저장 폴더가 있는 실행에서만)."""


class RequestConflict(JobError):
    pass


class Cancelled(Exception):
    """실행기가 취소를 확인해 결과를 버리고 멈출 때 던진다. 오류가 아니다."""


@lru_cache(maxsize=1)
def jobs_config() -> dict[str, int]:
    data = yaml.safe_load((CONFIG_DIR / "dialogue" / "studio_jobs.yaml").read_text(encoding="utf-8")) or {}
    cfg = {"queue_max": int(data.get("queue_max", 3)), "keep_jobs": int(data.get("keep_jobs", 5000)), "recent_in_state": int(data.get("recent_in_state", 8))}
    if cfg["queue_max"] < 1 or cfg["keep_jobs"] < 50 or cfg["recent_in_state"] < 1:
        raise ValueError("studio_jobs.yaml 값이 범위를 벗어났습니다")
    return cfg


@dataclass
class Job:
    job_id: str
    request_id: str
    text: str
    seq: int
    status: str = "queued"
    phase: str | None = None
    created: float = 0.0
    started: float | None = None
    finished: float | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    cancel_mode: str = "before_start"
    notes: list[str] = field(default_factory=list)
    committing: bool = False              # 결과 반영을 시작했다. 이후에는 취소할 수 없다
    turn: dict[str, Any] | None = None    # 방금 끝난 대화 턴(메모리에만 있고 저장하지 않는다)
    project: str | None = None            # 작업이 속한 프로젝트 ID(없으면 기본 프로젝트)
    link: dict[str, Any] = field(default_factory=dict)    # 작업의 출처: 프로젝트·원래 대화(thread)·요청 메시지·대상·기준 버전·입력 조건. 저장한다
    after: str | None = None              # 선행 작업 ID. 그 작업이 성공으로 끝난 뒤에만 실행한다
    extra: dict[str, Any] = field(default_factory=dict)   # 화면이 본 상태(seen)·충돌 선택(resolve). 메모리에만 두고 저장하지 않는다

    def to_dict(self) -> dict[str, Any]:
        return {"job_id": self.job_id, "request_id": self.request_id, "text": self.text, "seq": self.seq, "status": self.status, "phase": self.phase,
                "created": self.created, "started": self.started, "finished": self.finished, "result": self.result, "error": self.error,
                "cancel_mode": self.cancel_mode, "notes": list(self.notes), "project": self.project, "link": dict(self.link), "after": self.after}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Job":
        if not isinstance(d, dict) or not isinstance(d.get("job_id"), str) or not isinstance(d.get("request_id"), str) or not isinstance(d.get("text"), str) \
                or d.get("status") not in ACTIVE + FINISHED or not isinstance(d.get("seq"), int):
            raise JobError("작업 기록 항목의 모양이 맞지 않습니다")
        return cls(d["job_id"], d["request_id"], d["text"], d["seq"], d["status"], d.get("phase"), float(d.get("created") or 0), d.get("started"), d.get("finished"),
                   d.get("result"), d.get("error"), d.get("cancel_mode") or "before_start", list(d.get("notes") or []), project=d.get("project"),
                   link=dict(d.get("link") or {}), after=d.get("after"))


class JobContext:
    """실행기가 작업 단계를 알리고 취소를 확인하는 창구."""

    def __init__(self, mgr: "StudioJobs", job: Job):
        self._mgr, self._job = mgr, job

    @property
    def extra(self) -> dict[str, Any]:
        return self._job.extra

    def phase(self, name: str) -> None:
        self._mgr._set_phase(self._job, name)

    def note(self, text: str) -> None:
        self._mgr._add_note(self._job, text)

    def cancel_mode(self, mode: str) -> None:
        self._mgr._set_cancel_mode(self._job, mode)

    def cancelled(self) -> bool:
        return self._job.status == "cancel_requested"

    def begin_commit(self) -> bool:
        """결과를 대화에 반영해도 되는지. 취소가 이미 요청됐으면 False. True를 받으면 이후 취소는 받지 않는다."""
        return self._mgr._begin_commit(self._job)


class NoJob:
    """작업 관리 없이 직접 실행할 때(시험·평가기)의 빈 창구."""

    def __init__(self, extra: dict[str, Any] | None = None):
        self.extra = extra or {}

    def phase(self, name: str) -> None: ...
    def note(self, text: str) -> None: ...
    def cancel_mode(self, mode: str) -> None: ...
    def cancelled(self) -> bool: return False
    def begin_commit(self) -> bool: return True


Execute = Callable[[dict[str, Any], JobContext], "tuple[dict[str, Any], dict[str, Any] | None]"]


class StudioJobs:
    """작업 등록·상태·대기열·취소. execute(job_dict, ctx)는 (결과 요약, 대화 턴 dict)를 돌려주거나 Cancelled를 던진다."""

    def __init__(self, root: str | Path | None, execute: Execute, *, queue_max: int | None = None, keep_jobs: int | None = None, clock: Callable[[], float] = time.time):
        cfg = jobs_config()
        self.queue_max = int(queue_max if queue_max is not None else cfg["queue_max"])
        self.keep_jobs = int(keep_jobs if keep_jobs is not None else cfg["keep_jobs"])
        self.recent = cfg["recent_in_state"]
        self.root = Path(root) if root is not None else None
        self._execute, self._clock = execute, clock
        self._cv = threading.Condition(threading.RLock())
        self._jobs: dict[str, Job] = {}
        self._by_request: dict[str, str] = {}
        self._queue: deque[str] = deque()
        self._seq = 0
        self._closed = False
        self._persist_error: str | None = None
        self._load()
        self._thread = threading.Thread(target=self._loop, name="studio-job-runner", daemon=True)
        self._thread.start()

    # --- 저장 ---
    def _load(self) -> None:
        if self.root is None or not (self.root / FILE).exists():
            return
        try:
            body = json.loads((self.root / FILE).read_text(encoding="utf-8"))
            if not isinstance(body, dict) or body.get("schema") != SCHEMA or not isinstance(body.get("jobs"), list):
                raise JobError("작업 기록 파일의 형식이 맞지 않습니다")
            jobs = [Job.from_dict(d) for d in body["jobs"]]
        except (OSError, ValueError) as e:
            raise JobError(f"작업 기록 파일을 읽지 못했습니다: {type(e).__name__}") from e
        now, changed = self._clock(), False
        for j in jobs:
            if j.status in ACTIVE:                                  # 서버가 꺼질 때 끝나지 않은 작업은 중단됨으로만 표시한다
                j.status, j.phase, j.finished, changed = "interrupted", None, now, True
                j.notes.append("서버가 다시 시작되어 중단됐습니다. 자동으로 다시 실행하지 않았습니다.")
            self._jobs[j.job_id] = j
            self._by_request[j.request_id] = j.job_id
        self._seq = max([int(body.get("next_seq", 0))] + [j.seq + 1 for j in jobs])
        if changed:
            self._persist()

    def _persist(self) -> None:
        if self.root is None:
            return
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            body = {"schema": SCHEMA, "next_seq": self._seq, "jobs": [j.to_dict() for j in sorted(self._jobs.values(), key=lambda x: x.seq)]}
            tmp = self.root / (FILE + ".tmp")
            tmp.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.root / FILE)
            self._persist_error = None
        except OSError as e:
            self._persist_error = type(e).__name__          # 저장 실패는 상태에 드러낸다(성공으로 숨기지 않는다)

    def _trim(self) -> None:
        over = len(self._jobs) - self.keep_jobs
        if over <= 0:
            return
        for j in sorted((j for j in self._jobs.values() if j.status in FINISHED), key=lambda x: x.seq)[:over]:
            self._jobs.pop(j.job_id, None)
            self._by_request.pop(j.request_id, None)

    # --- 등록·조회 ---
    def submit(self, text: str, request_id: str | None = None, project: str | None = None, extra: dict[str, Any] | None = None, link: dict[str, Any] | None = None,
               after: str | None = None) -> tuple[dict[str, Any], bool]:
        """작업을 등록한다. 같은 요청 ID가 다시 오면 새로 만들지 않고 그 작업을 돌려준다(두 번째 값 False)."""
        if request_id is not None and not REQUEST_ID.match(request_id):
            raise JobError("요청 ID 형식이 맞지 않습니다")
        rid = request_id or "srv-" + uuid.uuid4().hex[:20]
        with self._cv:
            jid = self._by_request.get(rid)
            if jid is not None:
                j = self._jobs[jid]
                if j.text != text or (project is not None and j.project is not None and j.project != project):
                    raise RequestConflict("같은 요청 ID에 다른 내용이 왔습니다")
                return j.to_dict(), False
            if after is not None and after not in self._jobs:
                raise JobError("선행 작업을 찾지 못했습니다")
            if len(self._queue) >= self.queue_max:
                raise QueueFull(f"대기열이 가득 찼습니다(최대 {self.queue_max}건). 앞 작업이 끝난 뒤 다시 보내 주세요")
            j = Job("job-" + uuid.uuid4().hex[:12], rid, text, self._seq, created=self._clock(), project=project, extra=dict(extra or {}), link=dict(link or {}), after=after)
            self._seq += 1
            self._jobs[j.job_id] = j
            self._by_request[rid] = j.job_id
            self._queue.append(j.job_id)
            self._resolve_deps()
            self._trim()
            self._persist()
            if self.root is not None and self._persist_error:                # 영속 모드에서 접수 기록을 못 남겼으면 접수하지 않는다(정상 접수처럼 보이지 않게)
                self._queue.remove(j.job_id)
                self._jobs.pop(j.job_id, None)
                self._by_request.pop(rid, None)
                self._seq -= 1
                raise PersistFailed(f"작업 기록을 저장하지 못해 요청을 접수하지 않았습니다({self._persist_error}). 저장 공간·권한을 확인한 뒤 다시 보내 주세요")
            self._cv.notify_all()
            return j.to_dict(), True

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._cv:
            j = self._jobs.get(job_id)
            return self._view(j) if j else None

    def _view(self, j: Job) -> dict[str, Any]:
        d = j.to_dict()
        if j.status == "queued" and j.after:
            pred = self._jobs.get(j.after)
            if pred is not None and pred.status in ACTIVE:
                d["wait_reason"] = f"선행 작업 {pred.job_id}이(가) 끝나기를 기다립니다(성공했을 때만 실행합니다)"
        if j.status == "queued" and j.job_id in self._queue:
            d["ahead"] = list(self._queue).index(j.job_id) + (1 if any(x.status in ("running", "cancel_requested") for x in self._jobs.values()) else 0)
        return d

    def snapshot(self) -> dict[str, Any]:
        """화면 상태용: 끝나지 않은 작업 전부와 최근에 끝난 작업 몇 건."""
        with self._cv:
            act = [self._view(j) for j in sorted(self._jobs.values(), key=lambda x: x.seq) if j.status in ACTIVE]
            done = [self._view(j) for j in sorted(self._jobs.values(), key=lambda x: -x.seq) if j.status in FINISHED][: self.recent]
            return {"active": act, "recent": list(reversed(done)), "queue_max": self.queue_max, "keep_jobs": self.keep_jobs, "persist_error": self._persist_error, "server_time": self._clock()}

    def listing(self, project: str | None = None, default_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        """작업함: 모든 작업(진행·완료·실패·막힘)을 최근 순으로. 프로젝트를 주면 그 프로젝트 것만."""
        with self._cv:
            js = [j for j in self._jobs.values() if project is None or (j.project or default_id) == project]
            return [self._view(j) for j in sorted(js, key=lambda x: -x.seq)[:limit]]

    def wait(self, job_id: str, timeout: float = 600.0) -> dict[str, Any] | None:
        """작업이 끝날 때까지 기다린다(시험·동기 호출용). 끝난 작업의 턴은 turn 키로 준다."""
        end = time.monotonic() + timeout
        with self._cv:
            j = self._jobs.get(job_id)
            while j is not None and j.status in ACTIVE:
                left = end - time.monotonic()
                if left <= 0:
                    break
                self._cv.wait(left)
            if j is None:
                return None
            d = self._view(j)
            d["turn"] = j.turn
            return d

    def _resolve_deps(self) -> None:
        """선행 작업이 성공하지 못했거나 대상·조건이 바뀌었으면 후속 작업을 실행하지 않고 이유와 함께 '막힘'으로 표시한다. 락 안에서 부른다."""
        changed = True
        while changed:
            changed = False
            for jid in list(self._queue):
                j = self._jobs[jid]
                if not j.after:
                    continue
                pred = self._jobs.get(j.after)
                why = None
                if pred is None:
                    why = "선행 작업 기록이 없어 실행하지 않았습니다"
                elif pred.status in ("failed", "cancelled", "interrupted", "blocked"):
                    why = {"failed": "선행 작업이 실패했습니다", "cancelled": "선행 작업이 취소됐습니다", "interrupted": "선행 작업이 중단됐습니다", "blocked": "선행 작업이 막혔습니다"}[pred.status]
                elif pred.status == "completed":
                    want, got = j.link.get("target_id"), (pred.result or {}).get("target_id")
                    if want and got and want != got:
                        why = f"조건이 바뀌었습니다: 후속 작업은 {want}를 기준으로 접수됐지만 선행 결과는 {got}입니다"
                if why:
                    self._queue.remove(jid)
                    j.status, j.phase, j.finished, j.error = "blocked", None, self._clock(), why
                    j.notes.append(why + ". 실행하지 않았습니다. 필요하면 조건을 확인해 다시 요청하세요.")
                    changed = True

    def _next_runnable(self) -> str | None:
        for jid in self._queue:
            j = self._jobs[jid]
            if not j.after or (self._jobs.get(j.after) is not None and self._jobs[j.after].status == "completed"):
                return jid
        return None

    # --- 취소 ---
    def cancel(self, job_id: str) -> dict[str, Any] | None:
        with self._cv:
            j = self._jobs.get(job_id)
            if j is None:
                return None
            if j.status == "queued":
                try:
                    self._queue.remove(job_id)
                except ValueError:
                    pass
                j.status, j.phase, j.finished = "cancelled", None, self._clock()
                j.notes.append("대기 중에 취소했습니다. 모델은 실행되지 않았습니다.")
                self._resolve_deps()
            elif j.status == "running":
                if j.committing:
                    if "결과 저장 단계라 취소하지 못했습니다." not in j.notes:
                        j.notes.append("결과 저장 단계라 취소하지 못했습니다.")
                else:
                    j.status = "cancel_requested"
                    j.notes.append("취소를 요청했습니다." + (" 생성을 멈추도록 요청했습니다." if j.cancel_mode == "interrupt" else " 지금 계산은 도중에 멈출 수 없어 끝나기를 기다립니다."))
            self._persist()
            self._cv.notify_all()
            return self._view(j)

    # --- 실행기가 쓰는 짧은 상태 변경 ---
    def _set_phase(self, j: Job, name: str) -> None:
        if name not in PHASES:
            raise ValueError(name)
        with self._cv:
            if j.status in ("running", "cancel_requested"):
                j.phase = name
                self._persist()

    def _set_cancel_mode(self, j: Job, mode: str) -> None:
        if mode not in CANCEL_MODES:
            raise ValueError(mode)
        with self._cv:
            j.cancel_mode = mode

    def _add_note(self, j: Job, text: str) -> None:
        with self._cv:
            j.notes.append(str(text)[:300])
            self._persist()

    def _begin_commit(self, j: Job) -> bool:
        with self._cv:
            if j.status == "cancel_requested":
                return False
            j.committing = True
            return True

    def _loop(self) -> None:
        while True:
            with self._cv:
                while not self._closed:
                    self._resolve_deps()
                    nxt = self._next_runnable()
                    if nxt is not None:
                        break
                    self._cv.wait(1.0)
                if self._closed:
                    return
                self._queue.remove(nxt)
                j = self._jobs[nxt]
                j.status, j.phase, j.started, j.cancel_mode = "running", "llm", self._clock(), "wait_for_current"
                self._persist()
            outcome, result, turn, err = "completed", None, None, None
            try:
                result, turn = self._execute(j.to_dict(), JobContext(self, j))
            except Cancelled:
                outcome = "cancelled"
            except Exception as e:                                   # 어떤 오류도 실행기를 죽이지 않는다. 다음 작업은 계속 처리한다
                outcome, err = "failed", f"{type(e).__name__}: {str(e)[:200]}"
            with self._cv:
                j.finished, j.phase = self._clock(), None
                if outcome == "cancelled":
                    j.status = "cancelled"
                    j.notes.append("취소되어 결과를 대화에 반영하지 않았습니다.")
                elif outcome == "failed":
                    j.status, j.error = "failed", err
                else:
                    j.result, j.turn = result, turn
                    if result and result.get("kind") == "refused":
                        j.status, j.error = "failed", str((turn or {}).get("reply", ""))[:200]
                    else:
                        j.status = "completed"
                self._resolve_deps()
                self._persist()
                self._cv.notify_all()

    def close(self) -> None:
        with self._cv:
            self._closed = True
            self._cv.notify_all()
