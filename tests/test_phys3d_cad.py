"""치수 기반 CAD 경로: 솔리드 → 표시 메시 → STEP 이 같은 형상을 가리키는지 확인한다.
CAD 인수 환경에서는 OCP가 설치돼 있어야 하며, 없어서 건너뛴 실행은 CAD 인수로 인정하지 않는다(skip 사유가 출력에 남는다)."""
from __future__ import annotations

import math

import pytest

from cont.view.phys3d import cad

pytestmark = pytest.mark.skipif(not cad.available(), reason="CAD 엔진(OCP) 없음 — CAD 인수 불가")
PLATE = {"lx": 100, "ly": 60, "thickness": 10}
BEAM = {"length": 400, "width": 20, "depth": 30}


def test_beam_solid_valid_and_volume_matches_dimensions():
    m = cad.build("beam", BEAM)
    v = cad.validate(m)
    assert v["valid_solid"] and v["volume_ok"] and v["volume_mm3"] == pytest.approx(400 * 20 * 30, rel=1e-9)


def test_dimension_edit_replays_history():
    m = cad.edit_dimension(cad.build("beam", BEAM), "depth", 36)
    assert m.history[-1] == {"op": "edit_dimension", "name": "depth", "old_mm": 30, "new_mm": 36.0}
    assert cad.validate(m)["volume_mm3"] == pytest.approx(400 * 20 * 36, rel=1e-9)
    with pytest.raises(cad.CadError):
        cad.edit_dimension(m, "radius", 5)


@pytest.mark.parametrize("holes", [[], [{"d": 10, "x": 50, "y": 30}], [{"d": 10, "x": 30, "y": 30}, {"d": 8, "x": 70, "y": 30}]])
def test_display_mesh_is_the_cad_solid(holes):
    """표시 메시 부피 = CAD 솔리드 부피 = 치수로 계산한 부피, 메시가 바깥쪽 감김으로 닫혀 있다."""
    m = cad.build("plate", PLATE, holes)
    mesh = cad.tessellate(m)
    assert cad.mesh_volume(mesh) == pytest.approx(m.expected_volume, rel=2e-3)   # 원통은 삼각형 근사이므로 허용 오차를 둔다
    assert cad.validate(m)["volume_ok"] and mesh["version"] == m.version
    walls = [f["ref"] for f in mesh["faces"] if f["ref"].startswith("hole.")]
    assert sorted(walls) == [f"hole.{i}.wall" for i in range(1, len(holes) + 1)]
    bb = mesh["bbox"]                                    # 화면 좌표: X=길이, Y=두께(위), Z=폭
    assert [round(c, 6) for c in bb] == [0, 0, 0, 100, 10, 60]


def test_hole_wall_normals_point_toward_axis_and_top_up():
    m = cad.build("plate", PLATE, [{"d": 10, "x": 50, "y": 30}])
    mesh = cad.tessellate(m)
    top = next(f for f in mesh["faces"] if f["ref"] == "top")
    assert all(abs(top["nrm"][i] - 1) < 1e-6 for i in range(1, len(top["nrm"]), 3))      # 화면의 위(+Y)
    wall = next(f for f in mesh["faces"] if f["ref"] == "hole.1.wall")
    cx, cz = 50, 30                                      # 화면 X=x, Z=y
    for i in range(0, len(wall["pos"]), 3):
        px, pz = wall["pos"][i] - cx, wall["pos"][i + 2] - cz
        nx, nz = wall["nrm"][i], wall["nrm"][i + 2]
        assert px * nx + pz * nz < 0                      # 재료 바깥(구멍 안쪽)을 향함 = 축 쪽


def test_coordinate_mapping_is_single_and_documented():
    assert cad.to_view("plate", (1, 2, 3)) == (1, 3, 2)
    assert cad.to_view("beam", (1, 2, 3)) == (3, 2, 1)


def test_two_holes_history_matches_solid_and_overlap_rejected():
    m = cad.add_hole(cad.add_hole(cad.build("plate", PLATE), 10, 30, 30), 8, 70, 30)
    assert [h["op"] for h in m.history if h["op"] == "through_hole"] == ["through_hole", "through_hole"]
    assert cad.validate(m)["volume_mm3"] == pytest.approx((100 * 60 - math.pi * (25 + 16)) * 10, rel=1e-6)
    with pytest.raises(cad.CadError):
        cad.add_hole(m, 10, 36, 30)
    with pytest.raises(cad.CadError):
        cad.add_hole(m, 20, 5, 30)


def test_edit_hole_changes_solid_and_keeps_wall_reference_valid():
    m = cad.add_hole(cad.build("plate", PLATE), 10, 50, 30)
    n = cad.edit_hole(m, 1, d=14)
    assert cad.validate(n)["volume_mm3"] == pytest.approx((6000 - math.pi * 49) * 10, rel=1e-6)
    assert any(f["ref"] == "hole.1.wall" for f in cad.tessellate(n)["faces"])      # 면 이름이 의미로 유지됨
    assert n.version != m.version
    with pytest.raises(cad.CadError):
        cad.edit_hole(m, 2, d=5)                                                  # 없는 구멍: 재선택 요청 대상


def test_edit_that_pushes_hole_out_is_rejected():
    m = cad.add_hole(cad.build("plate", PLATE), 10, 90, 30)
    with pytest.raises(cad.CadError):
        cad.edit_dimension(m, "lx", 50)


def test_step_roundtrip_matches_shape_not_just_volume(tmp_path):
    m = cad.add_hole(cad.add_hole(cad.build("plate", PLATE), 10, 30, 30), 8, 70, 20)
    r = cad.reopen_check(m, cad.export_step(m, tmp_path / "plate.step"))
    assert r["solids"] == 1 and r["extent_ok"] and r["origin_ok"] and r["holes_ok"] and r["matches_model"]


def test_step_check_detects_same_volume_different_hole_position(tmp_path):
    a = cad.add_hole(cad.build("plate", PLATE), 10, 30, 30)
    b = cad.add_hole(cad.build("plate", PLATE), 10, 70, 30)                      # 부피는 같고 위치만 다름
    r = cad.reopen_check(a, cad.export_step(b, tmp_path / "b.step"))
    assert r["volume_ok"] and not r["holes_ok"] and not r["matches_model"]


def test_beam_step_roundtrip(tmp_path):
    m = cad.build("beam", BEAM)
    assert cad.reopen_check(m, cad.export_step(m, tmp_path / "beam.step"))["matches_model"]


def test_rejects_nonfinite_dimension():
    with pytest.raises(cad.CadError):
        cad.build("beam", {"length": float("nan"), "width": 20, "depth": 30})
