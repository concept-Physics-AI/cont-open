"""관측 비교(C41): CSV 원자료 보존과 관측-예측 차이 계약. 새 물리 값을 만들지 않는다.

이 모듈은 화면·서버·Studio·Physics·FAB에 연결되어 있지 않다(계약과 순수 함수만). 설계는 docs/obs_compare_contract.md.
"""
from cont.obs.compare import (Comparison, CompareConfig, ComparisonLedger, ObsError, OverwriteRefused, Prediction, compare,
                              reopen_state)
from cont.obs.raw import Channel, RawObservation, load_raw

__all__ = ["Channel", "RawObservation", "load_raw", "Prediction", "CompareConfig", "Comparison", "ComparisonLedger",
           "ObsError", "OverwriteRefused", "compare", "reopen_state"]
