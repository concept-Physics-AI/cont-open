"""진단 시연용 가상 데이터(정답을 알고 만든 신호). 화면을 만드는 호출은 cont.view.diagnosis_demo에 있다(2층은 4층을 가져오지 않는다)."""
from __future__ import annotations

from cont.packs.diagnosis import synthetic
from cont.packs.diagnosis.equipment import EquipmentDiagnosis, diagnose_equipment
from cont.packs.diagnosis.pack import Diagnosis, diagnose


def synthetic_case() -> Diagnosis:
    normal = synthetic.drive(3000, seed=1)
    current = synthetic.drive(2000, seed=2)
    current = synthetic.inject(current, "current", 1200, 1500, 0.9)                 # 전류가 갑자기 오른 구간
    current = synthetic.inject(current, "vibration", 1600, 2000, 0.6, ramp=True)    # 진동이 서서히 커지는 구간
    return diagnose("drive", normal, current,
                    {"current": "current", "vibration": "vibration", "temperature": "temperature"},
                    {"load": "load", "speed": "speed"}, time="t", question="이 구동부가 평소와 다르게 운전하고 있는가?")


def synthetic_equipment() -> EquipmentDiagnosis:
    """가상 설비 한 대: 구동계와 압력·유동계에 이상을 넣고, 열관리계와 사이클은 계통마다 하나씩 다른 상황을 둔다."""
    drv = synthetic.inject(synthetic.drive(2000, seed=2), "current", 1200, 1500, 0.9)           # 전류 급상승
    drv = synthetic.inject(drv, "vibration", 1600, 2000, 0.6, ramp=True)                        # 진동 점증
    pf = synthetic.inject(synthetic.pressure_flow(2000, seed=12), "dp", 900, 2000, 0.5, ramp=True)   # 차압이 서서히 상승
    pf = synthetic.inject(pf, "flow", 1500, 2000, -2.5)                                         # 유량 감소
    th = synthetic.thermal(2000, seed=22)                                                       # 정상
    cy = synthetic.inject(synthetic.cycle(600, seed=32), "cycle_time", 380, 600, 0.35)          # 사이클 지연
    cy = synthetic.inject(cy, "clamp_time", 380, 600, 0.3)
    return diagnose_equipment([
        {"name": "주 구동부", "module": "drive", "normal": synthetic.drive(3000, seed=1), "current": drv, "time": "t",
         "signals": {"current": "current", "vibration": "vibration", "temperature": "temperature"},
         "conditions": {"load": "load", "speed": "speed"}},
        {"name": "유압 공급 라인", "module": "pressure_flow", "normal": synthetic.pressure_flow(3000, seed=11), "current": pf,
         "time": "t", "signals": {"pressure": "pressure", "flow": "flow", "dp": "pressure_drop"},
         "conditions": {"setpoint": "setpoint", "pump": "speed"}},
        {"name": "가열 구역", "module": "thermal", "normal": synthetic.thermal(3000, seed=21), "current": th, "time": "t",
         "signals": {"error": "tracking_error", "heater": "heater_output", "coolant": "coolant_delta"},
         "conditions": {"setpoint": "setpoint", "ambient": "ambient"}},
        {"name": "동작 사이클", "module": "cycle", "normal": synthetic.cycle(900, seed=31), "current": cy, "time": "cycle",
         "signals": {"cycle_time": "cycle_time", "clamp_time": "step_time", "peak": "peak_load", "stop_error": "position_error"},
         "conditions": {"setting": "speed_setting", "load": "load"}},
    ], equipment="가상 설비 1호기", question="이 설비가 평소와 다르게 운전하고 있는가? 어느 계통인가?")
