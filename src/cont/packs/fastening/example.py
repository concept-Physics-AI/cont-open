"""체결 화면·대화·내보내기가 함께 쓰는 시연용 출발 조인트(2층). 화면(4층)이 아니라 팩 쪽에 둔다."""
from __future__ import annotations

from cont.packs.fastening.joint import BoltedJoint, LoadCase, Plate


def example() -> tuple[BoltedJoint, LoadCase]:
    """시연용 출발 조인트: M10 10.9, 강판 15 mm 두 장."""
    steel = 205000.0
    return (BoltedJoint("M10", "10.9", Plate(15.0, steel, 700.0), Plate(15.0, steel, 700.0), outer_diameter=40.0),
            LoadCase(50.0, 0.12, 0.12, (0.10, 0.14), axial_load_max=6000.0, transverse_load=1500.0, friction_interface=0.15, embedding=0.008))
