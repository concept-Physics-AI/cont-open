"""치수 기반 CAD 최소 경로: 스케치·돌출·구멍·치수 수정·유효성·STEP 내보내기·재열기.
CAD 엔진(OCP)이 없으면 건너뛴다(없다고 완료로 올리지 않는다: 건너뜀 사유가 시험 출력에 남는다)."""
from __future__ import annotations

import pytest

from cont.view.phys3d import cad

pytestmark = pytest.mark.skipif(not cad.available(), reason="CAD 엔진(OCP) 없음")


def test_beam_solid_valid_and_volume_matches_dimensions():
    m = cad.build("beam", {"length": 400, "width": 20, "depth": 30})
    v = cad.validate(m)
    assert v["valid_solid"] and v["volume_ok"] and v["volume_mm3"] == pytest.approx(400 * 20 * 30, rel=1e-9)
    assert [h["op"] for h in m.history] == ["sketch_rect", "extrude"]


def test_dimension_edit_keeps_history_and_updates_volume():
    m = cad.edit_dimension(cad.build("beam", {"length": 400, "width": 20, "depth": 30}), "depth", 36)
    assert m.history[-1] == {"op": "edit_dimension", "name": "depth", "old_mm": 30, "new_mm": 36.0}
    assert cad.validate(m)["volume_mm3"] == pytest.approx(400 * 20 * 36, rel=1e-9)
    with pytest.raises(cad.CadError):
        cad.edit_dimension(m, "radius", 5)


def test_plate_with_hole_is_valid_but_not_analyzable():
    m = cad.build("plate", {"lx": 100, "ly": 60, "thickness": 10}, {"d": 10, "x": 50, "z": 30})
    v = cad.validate(m)
    import math
    assert v["valid_solid"] and v["volume_mm3"] == pytest.approx((100 * 60 - math.pi * 25) * 10, rel=1e-6)
    assert v["analysis_supported"] is False and "해석 가능으로 표시하지 않습니다" in v["analysis_note"]


def test_hole_outside_plate_is_rejected():
    m = cad.build("plate", {"lx": 100, "ly": 60, "thickness": 10})
    with pytest.raises(cad.CadError):
        cad.add_hole(m, 20, 5, 30)
    with pytest.raises(cad.CadError):
        cad.add_hole(cad.build("beam", {"length": 400, "width": 20, "depth": 30}), 5, 10, 10)


def test_edit_that_pushes_hole_out_is_rejected():
    m = cad.build("plate", {"lx": 100, "ly": 60, "thickness": 10}, {"d": 10, "x": 90, "z": 30})
    with pytest.raises(cad.CadError):
        cad.edit_dimension(m, "lx", 50)


def test_step_export_and_reopen_roundtrip(tmp_path):
    m = cad.build("plate", {"lx": 100, "ly": 60, "thickness": 10}, {"d": 10, "x": 50, "z": 30})
    p = cad.export_step(m, tmp_path / "plate.step")
    assert p.stat().st_size > 500
    r = cad.reopen_check(m, p)
    assert r["solids"] == 1 and r["matches_model"]


def test_rejects_nonfinite_dimension():
    with pytest.raises(cad.CadError):
        cad.build("beam", {"length": float("nan"), "width": 20, "depth": 30})
