"""Studio 작업 공간: 프로젝트 여러 개를 한 서버에서 섞이지 않게 다룬다.

- 프로젝트마다 대화·결과 파일·FLUX 지점이 따로 있다(`StudioSession` 하나가 프로젝트 하나). 다른 프로젝트의 결과는 목록·열기·선택에 나오지 않는다.
- 대상 없이 대화를 시작해도 프로젝트 ID가 붙는다. 처음 만들어지는 기본 프로젝트(`prj-001`)는 기존 대화 폴더 그대로를 쓴다(파일을 옮기지 않으므로 기존 저장이 그대로 열린다).
  새 프로젝트는 `projects/<ID>/` 아래에 만든다.
- 프로젝트 목록은 `studio_projects.json`에 원자적으로 저장한다. 읽지 못하면 빈 목록으로 시작하지 않고 오류로 멈춘다.
- 작업 기록(`studio_jobs.json`)은 서버 전체에서 하나이고 작업마다 프로젝트 ID를 적는다.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Mapping

from cont.dialogue.studio_chat import DEFAULT_PROJECT, StudioChatError, StudioSession

FILE = "studio_projects.json"
SCHEMA = 1
PROJECT_ID = re.compile(r"^prj-\d{3,}$")
NAME_MAX = 60


class WorkspaceError(Exception):
    pass


class Workspace:
    def __init__(self, root: str | Path | None, factory: Callable[[Path | None, str, str], StudioSession], first: StudioSession | None = None):
        self.root = Path(root) if root is not None else None
        self._factory = factory
        self._lock = threading.RLock()
        self._sessions: dict[str, StudioSession] = {}
        self.projects: list[dict[str, Any]] = []
        if self.root is not None and (self.root / FILE).exists():
            self._load()
        if not self.projects:
            self.projects = [{"id": DEFAULT_PROJECT[0], "name": DEFAULT_PROJECT[1], "dir": ".", "created": time.time()}]
            self._save()
        if first is not None:
            self._sessions[self.projects[0]["id"]] = first

    @classmethod
    def from_session(cls, session: StudioSession) -> "Workspace":
        """이미 만든 세션(기본 프로젝트)과 같은 공급자·생성기·설정으로 다른 프로젝트 세션을 만드는 작업 공간."""
        def make(root: Path | None, pid: str, name: str) -> StudioSession:
            return StudioSession(session.provider, root=root, limits=session.limits, llm_opts=session.llm_opts, generator=session.generator,
                                 before_image=session.before_image, after_image=session.after_image, project_id=pid, project_name=name,
                                 image_style=session.image_style)
        return cls(session.root, make, first=session)

    def _load(self) -> None:
        try:
            body = json.loads((self.root / FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise WorkspaceError(f"프로젝트 목록 파일을 읽지 못했습니다: {type(e).__name__}") from e
        ps = body.get("projects") if isinstance(body, Mapping) else None
        if not isinstance(body, Mapping) or body.get("schema") != SCHEMA or not isinstance(ps, list) or not ps:
            raise WorkspaceError("프로젝트 목록 파일의 형식이 맞지 않습니다")
        ids = set()
        for p in ps:
            if not isinstance(p, Mapping) or not PROJECT_ID.match(str(p.get("id", ""))) or p["id"] in ids or not isinstance(p.get("name"), str) \
                    or not isinstance(p.get("dir"), str) or (p["dir"] != "." and not re.fullmatch(r"projects/prj-\d{3,}", p["dir"])):
                raise WorkspaceError("프로젝트 목록 항목의 모양이 맞지 않습니다")
            ids.add(p["id"])
        self.projects = [dict(p) for p in ps]

    def _save(self) -> None:
        if self.root is None:
            return
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.root / (FILE + ".tmp")
        tmp.write_text(json.dumps({"schema": SCHEMA, "projects": self.projects}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.root / FILE)

    @property
    def default_id(self) -> str:
        return self.projects[0]["id"]

    def _info(self, pid: str | None) -> dict[str, Any] | None:
        pid = pid or self.default_id
        return next((p for p in self.projects if p["id"] == pid), None)

    def has(self, pid: str | None) -> bool:
        with self._lock:
            return self._info(pid) is not None

    def get(self, pid: str | None = None) -> StudioSession:
        """프로젝트의 세션. 없는 프로젝트 ID는 오류(다른 프로젝트로 대신 열지 않는다)."""
        with self._lock:
            info = self._info(pid)
            if info is None:
                raise WorkspaceError("그 프로젝트가 없습니다")
            s = self._sessions.get(info["id"])
            if s is None:
                root = None if self.root is None else (self.root if info["dir"] == "." else self.root / info["dir"])
                s = self._factory(root, info["id"], info["name"])
                self._sessions[info["id"]] = s
            s.asset_resolver = getattr(self, "asset_resolver", None)        # 실행 직전 자산 동일성 재검사 hook(서버가 정한다)
            return s

    def create(self, name: str) -> dict[str, Any]:
        name = (name or "").strip()
        if not name or len(name) > NAME_MAX:
            raise WorkspaceError(f"프로젝트 이름은 1~{NAME_MAX}자여야 합니다")
        with self._lock:
            if self.root is None:
                raise WorkspaceError("저장 폴더가 없어 프로젝트를 더 만들 수 없습니다")
            n = 1 + max(int(p["id"][4:]) for p in self.projects)
            info = {"id": f"prj-{n:03d}", "name": name, "dir": f"projects/prj-{n:03d}", "created": time.time()}
            self.projects.append(info)
            try:
                (self.root / info["dir"]).mkdir(parents=True, exist_ok=True)
                self._save()
                self.get(info["id"])
            except (OSError, StudioChatError) as e:
                self.projects.remove(info)
                self._sessions.pop(info["id"], None)
                raise WorkspaceError(f"프로젝트를 만들지 못했습니다: {type(e).__name__}") from e
            return dict(info)

    def listing(self) -> list[dict[str, Any]]:
        with self._lock:
            out = []
            for p in self.projects:
                s = self.get(p["id"])
                st = s.state_json()
                out.append({"id": p["id"], "name": p["name"], "created": p["created"], "turns_total": st["turns_total"], "results_total": st["results_total"], "points_total": st["points_total"]})
            return out
