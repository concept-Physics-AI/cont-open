"""deploy/rollback/backup_prod_data.sh를 격리 폴더에서 시험한다(운영 데이터·서버는 건드리지 않는다). 각 경로의 중첩·동일·심볼릭 링크를 독립 검사하고 덮어쓰기를 거절하는지 본다."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "rollback" / "backup_prod_data.sh"
pytestmark = pytest.mark.skipif(os.name == "nt", reason="bash 스크립트")


def _run(src, backups, staging):
    return subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, env={**os.environ, "CONT_STATE_DATA": str(src), "CONT_BACKUPS": str(backups), "CONT_COMPAT_STAGING": str(staging)})


@pytest.fixture()
def src(tmp_path):
    d = tmp_path / "state" / "data"
    (d / "projects" / "p1").mkdir(parents=True)
    (d / "projects" / "p1" / "a.json").write_text('{"x":1}', encoding="utf-8")
    (d / "u.lock").write_text("", encoding="utf-8")
    return d


def test_backup_restore_check_unique_destination_and_test_copy(tmp_path, src):
    bk, st = tmp_path / "bk", tmp_path / "st"
    r = _run(src, bk, st)
    assert r.returncode == 0, r.stderr
    assert "복원 확인 통과" in r.stdout
    names = [p.name for p in bk.iterdir() if p.is_dir()]
    assert len(names) == 1 and (st / names[0] / "data" / "COMPAT_TEST_COPY").exists()
    assert not os.access(bk / names[0] / "data" / "projects" / "p1" / "a.json", os.W_OK) or os.geteuid() == 0
    assert (bk / names[0] / "data" / "projects" / "p1" / "a.json").read_text(encoding="utf-8") == '{"x":1}'
    r2 = _run(src, bk, st)                                                       # 다시 돌려도 기존 백업을 덮지 않고 새 이름을 만든다
    assert r2.returncode == 0 and len([p for p in bk.iterdir() if p.is_dir()]) == 2
    for p in bk.iterdir():                                                       # 정리(읽기 전용 해제)
        if p.is_dir():
            subprocess.run(["chmod", "-R", "u+w", str(p)])


@pytest.mark.parametrize("which", ["bk_in_src", "tc_in_src", "bk_is_src", "src_in_bk", "same", "tc_in_bk"])
def test_each_path_is_checked_independently(tmp_path, src, which):
    ok_bk, ok_st = tmp_path / "bk", tmp_path / "st"
    args = {"bk_in_src": (src / "b", ok_st), "tc_in_src": (ok_bk, src / "t"),    # 한쪽만 원본 안이어도 막는다(BK·TC를 붙여 한 번만 검사하던 허점)
            "bk_is_src": (src, ok_st), "src_in_bk": (tmp_path, ok_st),
            "same": (ok_bk, ok_bk), "tc_in_bk": (ok_bk, ok_bk / "inner")}[which]
    r = _run(src, *args)
    assert r.returncode == 2 and r.stderr.strip(), (which, r.stdout, r.stderr)
    assert not (src / "b").exists() and not (src / "t").exists()                 # 원본 안에 아무것도 만들지 않았다


def test_symlinked_destination_is_refused(tmp_path, src):
    real = tmp_path / "real"; real.mkdir()
    (tmp_path / "link").symlink_to(src.parent)                                   # 링크가 원본 쪽을 가리킨다
    r = _run(src, tmp_path / "link" / "bk", tmp_path / "st")
    assert r.returncode == 2 and "심볼릭" in r.stderr
    (tmp_path / "link2").symlink_to(real)
    r = _run(src, tmp_path / "bk", tmp_path / "link2" / "st")
    assert r.returncode == 2 and "심볼릭" in r.stderr


def test_missing_source_is_refused(tmp_path):
    r = _run(tmp_path / "none", tmp_path / "bk", tmp_path / "st")
    assert r.returncode == 2 and "원본 폴더가 없습니다" in r.stderr
