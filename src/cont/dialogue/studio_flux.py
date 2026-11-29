"""FLUX 지점(검토 지점) 기록: 나중에 같은 자리에서 이어 하기 위해 그 순간의 위치·대상·조건·결과 version·선택·카메라·재생 위치를 적어 둔다.

- 대화 기록(`studio_chat.json`)과 다른 파일(`studio_flux.json`)에 둔다. 지점은 한 번 만들면 고치지 않는다(추가만 한다).
- 지점은 값을 복사해 적는다. 나중에 결과를 새 version으로 고쳐도 지점이 가리키던 결과·조건은 바뀌지 않는다.
- 이 파일은 지점의 '기록'일 뿐이다. 이어 하는 일(흐름 되돌리기)은 `StudioSession.resume`이 대화 기록의 갈래로 한다.
- 모델 응답·키·PC 경로는 적지 않는다.
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Mapping

FILE = "studio_flux.json"
SCHEMA = 1
POINT_ID = re.compile(r"^ckp-\d{3,}$")
LABEL_MAX = 80


class FluxError(Exception):
    pass


class FluxPoints:
    def __init__(self, root: str | Path | None, project_id: str):
        self.root = Path(root) if root is not None else None
        self.project_id = project_id
        self._lock = threading.RLock()
        self.points: list[dict[str, Any]] = []
        if self.root is not None and (self.root / FILE).exists():
            self._load()

    def _load(self) -> None:
        try:
            body = json.loads((self.root / FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise FluxError(f"FLUX 지점 파일을 읽지 못했습니다: {type(e).__name__}") from e
        pts = body.get("points") if isinstance(body, Mapping) else None
        if not isinstance(body, Mapping) or body.get("schema") != SCHEMA or not isinstance(pts, list):
            raise FluxError("FLUX 지점 파일의 형식이 맞지 않습니다")
        ids = set()
        for p in pts:
            if not isinstance(p, Mapping) or not POINT_ID.match(str(p.get("id", ""))) or p["id"] in ids or not isinstance(p.get("head_seq"), int):
                raise FluxError("FLUX 지점 항목의 모양이 맞지 않습니다")
            ids.add(p["id"])
        self.points = [dict(p) for p in pts]

    def _save(self) -> None:
        if self.root is None:
            return
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.root / (FILE + ".tmp")
        tmp.write_text(json.dumps({"schema": SCHEMA, "project": self.project_id, "points": self.points}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.root / FILE)

    def add(self, *, label: str, head_seq: int, turn_count: int, subject: Mapping[str, Any] | None, conditions: Mapping[str, Any] | None,
            heads: Mapping[str, str], selection: Mapping[str, Any] | None, camera: Mapping[str, Any] | None, playback_t: float,
            auto: bool = False, resumed_from: str | None = None) -> dict[str, Any]:
        label = (label or "").strip()
        if len(label) > LABEL_MAX:
            raise FluxError(f"지점 이름은 {LABEL_MAX}자 이하여야 합니다")
        if not isinstance(playback_t, (int, float)) or isinstance(playback_t, bool) or not math.isfinite(playback_t) or not 0 <= playback_t <= 1e6:
            raise FluxError("재생 위치는 0 이상의 유한한 숫자(초)여야 합니다")
        with self._lock:
            n = 1 + max((int(p["id"][4:]) for p in self.points), default=0)
            p = {"id": f"ckp-{n:03d}", "project": self.project_id, "label": label or ("자동 보존 지점" if auto else f"지점 {n}"), "created": time.time(), "auto": bool(auto),
                 "head_seq": int(head_seq), "turn_count": int(turn_count),
                 "subject": dict(subject) if subject else None,                  # 대상 없이 시작한 대화는 None
                 "conditions": dict(conditions) if conditions else None,         # 선택한 결과가 만들어진 조건(복사본)
                 "result_heads": dict(heads),                                      # 지점을 만든 때의 결과 묶음(root)별 최신 version ID
                 "selection": dict(selection) if selection else None,
                 "camera": dict(camera) if camera else None, "playback_t": float(playback_t), "resumed_from": resumed_from}
            self.points.append(p)
            try:
                self._save()
            except OSError as e:
                self.points.pop()
                raise FluxError(f"지점을 저장하지 못했습니다({type(e).__name__})") from e
            return dict(p)

    def get(self, pid: str) -> dict[str, Any] | None:
        with self._lock:
            return next((dict(p) for p in self.points if p["id"] == pid), None)

    def page(self, offset: int = 0, limit: int = 24) -> dict[str, Any]:
        with self._lock:
            pts = [dict(p) for p in reversed(self.points)]
        offset, limit = max(0, int(offset)), min(max(1, int(limit)), 100)
        return {"total": len(pts), "offset": offset, "points": pts[offset:offset + limit]}

    def at_head(self, head_seq: int) -> bool:
        with self._lock:
            return any(p["head_seq"] == head_seq for p in self.points)
