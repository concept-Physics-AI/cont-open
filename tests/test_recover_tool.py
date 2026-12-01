"""복구 도구(tools/recover_and_resume.py, tools/restore_screen.py)의 순수 판정 로직 시험.

서버 기동·heavy.lock·psutil·playwright·CTRL_BREAK 종료가 필요한 통합 실행은 Windows 노트북에서만 가능하며
이 파일은 그것을 대신하지 않는다. 여기서는 인자 해석, 하드코딩 부재, 모델 호출 0·계산 0 판정, 증거 ID 대조를 임시 폴더로 시험한다.
"""
import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name):
    sp = importlib.util.spec_from_file_location("_t_" + name, ROOT / "tools" / (name + ".py"))
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


rec = _load("recover_and_resume")
scr = _load("restore_screen")
SHA = "a" * 40
BASE_ARGV = ["--sha", SHA, "--code-source", "SRC", "--preserved", "P", "--code-dst", "C", "--data-dst", "D", "--port", "9001",
             "--out", "O", "--lock", "L", "--session-id", "s1"]


# ---- 인자 해석
def test_parse_and_validate_ok():
    a = rec.build_parser().parse_args(BASE_ARGV)
    assert rec.validate_args(a, {}) is None
    assert a.forbid == [] and a.protected_port == [] and a.screen_extra == ""


@pytest.mark.parametrize("drop", ["--sha", "--code-source", "--preserved", "--code-dst", "--data-dst", "--port", "--out"])
def test_required_args(drop):
    argv = list(BASE_ARGV)
    i = argv.index(drop)
    del argv[i:i + 2]
    with pytest.raises(SystemExit):
        rec.build_parser().parse_args(argv)


def test_validate_rejections():
    p = rec.build_parser()
    assert "40자" in rec.validate_args(p.parse_args([*BASE_ARGV[:1], "abc", *BASE_ARGV[2:]]), {})
    assert "보호된" in rec.validate_args(p.parse_args([*BASE_ARGV, "--protected-port", "9001"]), {})
    assert "보호된" in rec.validate_args(p.parse_args(BASE_ARGV), {"CONT_RECOVER_PROTECTED_PORTS": "1,9001"})
    no_lock = [x for x in BASE_ARGV if x not in ("--lock", "L")]
    assert "lock" in rec.validate_args(p.parse_args(no_lock), {})
    no_sid = [x for x in BASE_ARGV if x not in ("--session-id", "s1")]
    assert "session" in rec.validate_args(p.parse_args(no_sid), {})


def test_env_forbid_and_lock(monkeypatch):
    assert rec.effective_forbid(["x"], {"CONT_RECOVER_FORBID": "y" + __import__("os").pathsep + "x"}) == ["x", "y"]
    monkeypatch.setenv("CONT_HEAVY_LOCK", "ENVLOCK")
    assert rec.build_parser().parse_args([x for x in BASE_ARGV if x not in ("--lock", "L")]).lock == "ENVLOCK"


def test_screen_args_and_extra_sessions():
    a = scr.build_parser().parse_args(["--base", "http://h:1", "--session", "s", "--out", "o", "--data-dst", "d", "--evidence-run-id", "E",
                                       "--extra-session", "beam=b1", "--extra-session", "heat=h1"])
    assert scr.parse_extra_sessions(a.extra_session) == {"beam": "b1", "heat": "h1"}
    with pytest.raises(ValueError):
        scr.parse_extra_sessions(["noequals"])
    with pytest.raises(SystemExit):
        scr.build_parser().parse_args(["--base", "x", "--session", "s", "--out", "o", "--data-dst", "d"])  # evidence id 필수


# ---- 하드코딩 부재
@pytest.mark.parametrize("name", ["recover_and_resume", "restore_screen"])
def test_no_hardcoded_values_in_tools(name):
    text = (ROOT / "tools" / (name + ".py")).read_text(encoding="utf-8")
    a, b = text.find("_HARDCODE_PATTERNS = {"), text.find("def find_hardcoded")
    if a >= 0:
        text = text[:a] + text[b:]          # 탐지 패턴 정의 자체는 제외
    assert rec.find_hardcoded(text) == {}
    for word in ("DESKTOP-", "AI_Lab", "acc501", "ACC_LINK_RECORD", "wt_", "final\\"):
        assert word not in text, word


def test_find_hardcoded_detects_samples():
    bad = r'P = "C:\AI_Lab\x"; s = "' + "b" * 40 + '"; port = 8814; f = "run.bundle"; r = "/Us' + 'ers/a"; c = "501762c"'
    hits = rec.find_hardcoded(bad)
    assert set(hits) >= {"windows_drive_path", "full_sha", "fixed_port", "bundle_name", "unc_or_user_path", "short_sha_candidate"}
    assert rec.find_hardcoded("--code-source <번들.bundle 또는 저장소 경로> http://127.0.0.1:<포트>") == {}


# ---- 모델 호출 0
def test_log_state_and_llm_judge(tmp_path):
    log = tmp_path / "llm_calls.jsonl"
    before = rec.log_state(str(log))
    assert before == {"state": "absent", "lines": 0}
    assert rec.judge_llm_calls(before, rec.log_state(str(log)), True)["status"] == rec.PASS
    log.write_text("", encoding="utf-8")                                   # 빈 파일 = 호출 0
    assert rec.judge_llm_calls(before, rec.log_state(str(log)), True)["status"] == rec.PASS
    log.write_text('{"a":1}\n\n{"a":2}\n', encoding="utf-8")
    after = rec.log_state(str(log))
    assert after["lines"] == 2
    j = rec.judge_llm_calls(before, after, True)
    assert j["status"] == rec.FAIL and j["calls"] == 2
    assert rec.judge_llm_calls(after, after, True)["status"] == rec.FAIL   # 이전 실행 기록이 남은 로그


def test_llm_unconfirmed_cases(tmp_path):
    missing_parent = rec.log_state(str(tmp_path / "nodir" / "x.jsonl"))
    assert missing_parent["state"] == "unknown"
    assert rec.judge_llm_calls({"state": "absent", "lines": 0}, missing_parent, True)["status"] == rec.UNCONFIRMED
    assert rec.log_state("")["state"] == "unknown"
    assert rec.judge_llm_calls({"state": "absent", "lines": 0}, {"state": "absent", "lines": 0}, False)["status"] == rec.UNCONFIRMED


def test_log_state_unreadable_is_unknown(tmp_path):
    assert rec.log_state(str(tmp_path))["state"] == "unknown"           # 폴더를 파일처럼 열면 OSError -> 미확인


# ---- 계산 0
@pytest.mark.parametrize("b,a,st", [(0, 0, "pass"), (0, 1, "fail"), (2, 2, "fail"), (None, 0, "unconfirmed"), (0, None, "unconfirmed"),
                                    ("0", 0, "unconfirmed"), (True, 0, "unconfirmed")])
def test_compute_runs_judge(b, a, st):
    assert rec.judge_compute_runs(b, a)["status"] == st


# ---- 같은 실행 증거
def test_evidence_run_id_and_match(tmp_path):
    eid = rec.make_evidence_run_id("2026-12-01T10:00:00", SHA, 9001)
    assert eid == "2026-12-01T10:00:00|%s|9001" % SHA
    assert rec.judge_evidence_match(eid, {"evidence_run_id": eid})["ok"]
    assert not rec.judge_evidence_match(eid, {"evidence_run_id": rec.make_evidence_run_id("2026-11-30T09:00:00", SHA, 8870)})["ok"]
    assert not rec.judge_evidence_match(eid, {})["ok"]
    assert not rec.judge_evidence_match(eid, None)["ok"]


def test_out_dir_must_be_fresh(tmp_path):
    assert rec.out_dir_state(str(tmp_path / "new"))[0]
    (tmp_path / "empty").mkdir()
    assert rec.out_dir_state(str(tmp_path / "empty"))[0]
    d = tmp_path / "old"
    d.mkdir()
    (d / "recover_result.json").write_text("{}", encoding="utf-8")        # 다른 실행(예: D3)의 결과가 남은 폴더
    ok, why = rec.out_dir_state(str(d))
    assert not ok and "recover_result.json" in why
    f = tmp_path / "file"
    f.write_text("x", encoding="utf-8")
    assert not rec.out_dir_state(str(f))[0]


def test_check_records_unconfirmed_as_not_ok():
    rec.R["checks"].clear()
    assert rec.check("t_unconfirmed", False, "x", status=rec.UNCONFIRMED) is False
    assert rec.R["checks"]["t_unconfirmed"] == {"ok": False, "status": "unconfirmed", "detail": "x"}
    assert rec.check("t_pass", True) is True
    rec.R["checks"].clear()


def test_screen_count_lines(tmp_path):
    assert scr.count_lines("-") is None
    assert scr.count_lines(str(tmp_path / "none")) is None
    p = tmp_path / "l"
    p.write_text("a\n\nb\n", encoding="utf-8")
    assert scr.count_lines(str(p)) == 2


def test_docstring_has_usage_with_placeholders():
    d = rec.__doc__
    assert re.search(r"<[^>]+>", d) and "evidence_run_id" in d and "노트북에서만" in d
