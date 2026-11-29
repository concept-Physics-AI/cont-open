"""세션 저장·복원: 대화·형상 이력·입력 출처·보기 상태를 저장하고 재시작(새 프로세스 상태) 뒤 복원, 사라진 선택은 재선택 안내."""
from __future__ import annotations

import json

import pytest

from cont.view.phys3d import cad, session

STATE = {"kind": "heat", "params": {"lx": 100, "ly": 60, "thickness": 10}, "sources": {"lx": "사용자 확정"},
         "holes": [{"d": 10.0, "x": 30.0, "y": 30.0}], "features": [{"op": "fillet", "edges": ["vert.x0y0"], "r": 5.0}],
         "messages": [{"cls": "u", "text": "구멍을 뚫어줘"}], "view": {"tab": "temp", "sel_ref": "fillet.1.vert.x0y0"}}


@pytest.fixture(autouse=True)
def _dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path))


def test_save_then_load_roundtrip_keeps_everything():
    r = session.save(STATE)
    body = session.load(r["id"])
    st = body["state"]
    assert st["sources"] == STATE["sources"] and st["holes"] == STATE["holes"] and st["features"] == STATE["features"]
    assert st["messages"] == STATE["messages"] and st["view"]["tab"] == "temp"
    assert len(r["sha256"]) == 64


@pytest.mark.skipif(not cad.available(), reason="CAD 엔진(OCP) 없음")
def test_restore_revalidates_shape_and_selection():
    ok = session.load(session.save(STATE)["id"])["state"]["restore_check"]
    assert ok["shape"] == "유효" and ok["selection"] == "유효" and ok["volume_mm3"] > 0
    gone = {**STATE, "view": {"sel_ref": "fillet.9.vert.x1y1"}}
    chk = session.load(session.save(gone)["id"])["state"]["restore_check"]
    assert chk["selection"] == "사라짐" and "다시 선택" in chk["messages"][0]
    bad = {**STATE, "features": [{"op": "fillet", "edges": ["vert.x0y0"], "r": 90.0}]}
    chk2 = session.load(session.save(bad)["id"])["state"]["restore_check"]
    assert chk2["shape"] == "복원 실패" and "기본 형상" in chk2["messages"][0]


def test_rejects_bad_id_corrupt_file_and_unknown_schema(tmp_path):
    with pytest.raises(session.SessionError):
        session.load("../etc/passwd")
    with pytest.raises(session.SessionError, match="없습니다"):
        session.load("abcdef0123456789")
    sid = session.save(STATE)["id"]
    p = session.data_dir() / f"{sid}.json"
    p.write_text("{not json", encoding="utf-8")
    with pytest.raises(session.SessionError, match="손상"):
        session.load(sid)
    p.write_text(json.dumps({"schema": "x"}), encoding="utf-8")
    with pytest.raises(session.SessionError, match="알 수 없는"):
        session.load(sid)
    with pytest.raises(session.SessionError):
        session.save({"kind": "gear"})


@pytest.mark.skipif(not cad.available(), reason="CAD 엔진(OCP) 없음")
def test_restore_accepts_screen_params_shape():
    st = {**STATE, "params": {"beam": {"length": 400}, "heat": STATE["params"]}}
    assert session.load(session.save(st)["id"])["state"]["restore_check"]["shape"] == "유효"


def test_concurrent_saves_use_distinct_temp_files_and_never_corrupt(tmp_path):
    """같은 세션에 여러 창이 동시에 저장해도 임시 파일이 겹치지 않고, 성공한 저장만 revision이 하나씩 오른다."""
    import threading
    first = session.save({"kind": "heat", "params": {"heat": {"lx": 100, "ly": 60, "thickness": 10}}})
    sid, results = first["id"], []

    def worker(i):
        try:
            results.append(session.save({"kind": "heat", "params": {"heat": {"lx": 100, "ly": 60, "thickness": 10}}, "n": i}, sid, 1)["revision"])
        except session.SessionConflict:
            results.append("conflict")

    ts = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert results.count(2) == 1 and results.count("conflict") == 7     # 같은 revision에서 시작한 8개 중 하나만 성공
    assert session.load(sid)["revision"] == 2
    assert not list((tmp_path / "sessions").glob("*.tmp"))              # 남은 임시 파일 없음


def test_legacy_file_without_revision_is_treated_as_revision_zero(tmp_path):
    import json as _j
    sid = "legacyfile0001"
    (tmp_path / "sessions").mkdir(exist_ok=True)
    (tmp_path / "sessions" / f"{sid}.json").write_text(_j.dumps({"schema": session.SCHEMA, "id": sid, "state": {"kind": "beam"}}), encoding="utf-8")
    with pytest.raises(session.SessionConflict):
        session.save({"kind": "beam"}, sid, None)
    assert session.save({"kind": "beam"}, sid, 0)["revision"] == 1
