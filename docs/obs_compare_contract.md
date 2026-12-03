# 관측 비교(C41) 계약: CSV 원자료 보존과 관측-예측 차이

> 상태: 보조

대표 지시 v4·v5의 C41(관측 정합·비교) 중 **화면과 분리 가능한 계약·순수 함수·반례 시험**만 구현한 가지 `feat/obs-compare-contract`의 설명이다. 새 정본이나 API를 만들지 않으며 기존 `cont.signal`(단위표 `config/units.yaml`, 시각 정렬)의 단위 변환을 그대로 쓴다. **화면·서버·Studio·Physics·FAB·저장 연결은 없다. 실제 CSV·실제 센서·실제 예측 결과로 시험하지 않았고, 모든 시험 자료는 테스트용 합성 관측이다.**

코드: `src/cont/obs/raw.py`(원자료), `src/cont/obs/compare.py`(비교·기록), 시험: `tests/test_obs_compare.py`.

## 1. 원자료 (`load_raw`)

| 보존 항목 | 방식 |
|---|---|
| 파일 | 바이트의 sha256, 파일 이름. `source_id = 이름@해시 앞 12자`라서 같은 이름·다른 내용이 구분된다 |
| 시각 | 원값·원단위 그대로(`time_raw`, `time_unit`)와 초로 바꾼 값. 시계 종류(`relative`/`absolute`)와 절대 시각의 기준 이름(`clock_ref`)은 호출자가 적는다. 기준이 없는 절대 시각은 거절한다 |
| 채널·센서 | 열 이름 `이름 [단위]`. 센서 ID는 호출자가 대응시킨다(추측하지 않는다) |
| 값 | 읽은 그대로. 빈칸은 `missing`, 읽을 수 없는 칸(N/A, NaN 등)은 `nonnumeric` 이유와 함께 NaN으로 둔다. 0으로 채우지 않는다 |
| 품질 | `<채널>_quality` 열. `bad`·`invalid`·`fault`는 비교에서 제외 |
| 교정 | `{"scale","offset","id"}` 기록. 적용은 비교 설정 `apply_calibration`을 켰을 때 한 번만이고 적용 여부를 `flags`에 남긴다. 원값은 바뀌지 않는다 |
| 포화 | 채널별 `(하한, 상한)`을 주면 그 값 이하·이상은 제외(`saturated`) |
| 출처 | `test_synthetic`→"테스트용 합성 관측", `field`→"현장 관측", 미지정→"출처 미정". 합성 자료를 현장 실측으로 표시하지 않는다 |

단위가 없는 시각 열, 읽을 수 없는 시각, 열 개수가 다른 줄, 겹치는 열 이름은 오류 코드와 함께 멈춘다.

## 2. 비교 (`compare`)

차이 = **관측 − 센서와 같은 위치·시간으로 변환한 예측** (`sign = "obs - pred"`). 예측은 이미 계산된 결과의 참조(`result_ref`: run_id·result_id·sha256)와 센서 조건 값으로만 받는다. 이 모듈은 새 물리 값을 만들지 않는다.

| 검사 | 결과 |
|---|---|
| 센서 ID 없음 / 다름 | `sensor_unspecified` / `sensor_mismatch` (차이를 내지 않음) |
| 양쪽에 CAD 개정이 있고 다름 | `cad_revision_mismatch` |
| 단위 없음 / 차원이 다름(mm와 ms 등) | `unit_missing` / `unit_mismatch`. 같은 차원이면 관측 단위로 바꾼 뒤 뺀다(m↔mm) |
| 시계 종류·기준이 다름 | `clock_mismatch`. 서로 다른 시간을 직접 빼지 않는다. 같은 종류 안의 어긋남은 사람이 `time_shift_s`로 명시하고 기록에 남긴다 |
| 관측 시각이 거꾸로 | 기본 `reversed_time`. `on_reverse="sort"`이면 정렬하고 원래 순서·원시 시간축을 기록 |
| 같은 시각 반복 | 기본 `duplicate_time`. `on_duplicate="exclude_later"`이면 뒤 행만 제외 |
| 관측 사이 큰 공백 | `max_gap_s`를 주면 `flags`에 표시. **관측은 보간하지 않는다** |
| 센서 지연 | `sensor_delay_s`에서 예측이 이미 반영한 `delay_applied_s`를 뺀 나머지만 적용(이중 적용 방지) |
| 예측 시각 대응 | `linear`(예측만 보간, 범위 밖은 `outside_prediction_range`, `pred_max_gap_s`보다 벌어진 구간은 제외) 또는 `none`(같은 시각만) |

행마다 제외 이유(`reasons`)와 개수(`exclusion_counts`), 유효 마스크, 유효 표본 수를 낸다. 요약(평균·제곱평균제곱근·최대 절대값)은 유효 표본이 있을 때만 낸다.

상태 값: `compared` / `not_comparable`(유효 표본 0, 요약 없음, 평균 오차를 0으로 내지 않음) / `observation_only`·`prediction_only`(열람 상태이며 비교 성공이 아님) / `error`(코드와 메시지, 차이 없음). 절대 온도의 차이는 온도 차 단위(`ddegC` 등)로 낸다.

**불확도는 산정하지 않는다.** `uncertainty = {"state": "not_estimated", "value": None}`이며 0이 아니다. 상관을 고려한 합성 방법은 정해지지 않았다.

## 3. 저장 기록 (`ComparisonLedger`, `reopen_state`)

비교 ID로 기록하되 provenance 해시(원자료 sha256·예측 참조·설정·변환 버전)가 다른 결과를 같은 ID에 덮어쓰면 `OverwriteRefused(source_or_config_changed)`로 거절한다. 같은 내용은 `unchanged`, 새 ID는 저장된다. `compared`·`not_comparable`만 저장한다. 다시 열 때(`reopen_state`)는 읽기만 하며 다시 계산하지 않고 `ok`·`source_changed`·`source_missing`만 알린다. 파일·프로젝트 저장소에 쓰는 코드는 이 가지에 없다(딕셔너리/JSON 직렬화까지).

## 4. 기존 이름과의 읽기 대응 (대체 아님)

| 이 계약 | 기존 계약에서 대응하는 곳 |
|---|---|
| 관측 값의 지위 | `PhysicsAnswer`의 `STATUS_OBSERVED`(관측)와 `STATUS_PREDICTED`·`STATUS_SIMULATED`(예측·해석)를 구분해 그대로 쓰는 것을 전제한다. 이 모듈은 `PhysicsAnswer`를 만들지 않는다 |
| 불확도 미산정 | `PhysicsAnswer.uncertainty`는 현재 문자열이다. 구조화 확장은 별도 변경이며 여기서 하지 않는다 |
| 결과 참조 | `run_id`·`result_id`·`sha256`은 phys3d `run_info`·`state.link`·FAB 보드 항목 참조와 같은 의미로 쓴다. 새 ID 체계를 만들지 않는다 |
| CAD 개정 | `cad_version`·세션 revision 문자열을 그대로 받아 같은지만 비교한다 |
| 단위·시간 | `cont.signal.units.convert`, `config/units.yaml` |

## 5. 미구현·미연결 (이 가지에서 하지 않은 것)

- 공간 정합: CAD 좌표계 변환, 센서 위치→예측 영역 평균, 범위 밖 점·삭제된 부위 검출은 없다(개정 문자열 비교만).
- 관측 보간·시간 재표본화·수동 동기 보정 도구, 불확도 합성, 독립 관측 평가 구분.
- 지연 모델 자체(지연 값은 호출자가 줌), 센서 응답 변환(예측을 센서 조건으로 바꾸는 일은 호출자 몫).
- 파일 저장·프로젝트·검토 지점 연결, Physics·Studio·FAB 화면, 실제 CSV 가져오기 UI, 실제 계산 결과와의 연결.
- `cont.obs`는 층 구조(`tests/test_layer_dependencies.py`)에 아직 분류하지 않았다. 엔진 층에 둘지는 별도 결정이다.

완료 기준 대비: 필수 반례(같은 이름 다른 내용, 결측·포화·중복 시각, 단위·시계 혼동, 중복/역순·큰 공백, 지연 중복, 결측0 금지, 유효 표본 0, 해시 변경 덮어쓰기 금지)는 자동시험으로 확인했지만, 화면·실제 데이터·독립 복원 인수는 하지 않았다.
