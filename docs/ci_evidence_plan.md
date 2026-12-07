# CI 증거 계획: 같은 코드와 실제 실행을 연결하기
> 상태: 보조

2026-12-07 보완. 과거 계획 준비 기록을 현재 CI 미실행으로 읽지 않는다. 최신 종료 결과는 실행 원장과 GitHub run에서 확인한다. 문서 갱신만으로 CI 성공을 선언하지 않는다.
## 실행 범위
- 일반 pytest 3.11·3.13은 `-m "not browser"`로 실행한다. browser 표시는 제외(deselected)이며 skip과 구분한다.
- browser 작업은 `-m browser --ignore=tests/test_physics_flow_capture.py`로 실행한다. 캡처 파일은 CONT_EVIDENCE_DIR을 지정한 별도 단계에서 실행한다.
- learn, physics-gmsh를 포함한 필수 5개 작업의 상태·종료코드를 기록한다. 한 작업의 성공으로 전체 성공을 대체하지 않는다.
- 설치 패키지와 marker 규칙은 실제 .github/workflows/tests.yml 및 conftest 정책을 기준으로 대조한다. ‘일반 작업에는 gmsh가 없다’와 같은 과거 설명을 재사용하지 않는다.
## 증거
artifact에는 환경, 수집 목록, JUnit, 로그를 보존한다. 코드 후보 head SHA, 실제 checkout/test SHA, run ID, attempt, 환경, 수집·통과·실패·오류·skip·deselected와 skip 사유를 구분한다. PR 실행의 병합 ref를 시험했다면 head와 함께 적는다.
workflow_dispatch는 선택 브랜치 실행 준비에 사용할 수 있다. 이후 head가 바뀌면 이전 성공을 새 SHA에 옮기지 않는다. 문서만 변경한 PR도 실제 실행한 검사 범위를 그대로 적는다.
## 후보와 인수
CI 성공, 후보 프로세스 실행, 실제 공급자·계산·브라우저 조작, 대표 인수, 공개 반영은 각각 다른 단계다. MP 표와 UXA 표는 실행 원장·release_record의 같은 후보를 참조한다. 실행하지 않은 시험에 통과를 붙이지 않는다.

## 증거 묶음 이름
GitHub Actions 실행마다 `evidence-pytest-py<버전>-<sha>`, `evidence-browser-<sha>`가 올라간다(env·collected·junit·pytest 로그). 이름과 범위는 실제 .github/workflows/tests.yml로 확인한다.

## 계산 실행 상태 전이표 (gen_review, 코드 4476ab7 기준 + 72f703a)
허용 상태: running · cancel_requested · cancelled · failed · interrupted · done. `_STARTED`는 이 프로세스가 지금 돌리는 실행의 표시이고, 종료 확정(`_finalize`)만 이를 해제한다.

| 현재 상태 | 사건 | 다음 상태 | 비고 |
|---|---|---|---|
| (없음) | 새 입력으로 계산 시작 | running | 표시 설정과 기록을 같은 잠금에서 한다. 같은 입력의 완료 결과가 있으면 done(참조) |
| running | 취소 요청 | cancel_requested | 작업자 중단은 별도 확인. 이미 끝난 실행은 취소하지 않는다(already) |
| cancel_requested | 작업자 시작 전 확인 | cancelled | 프로세스를 띄우지 않는다(engine_stopped) |
| running | 작업자 정상 결과 + 결과 파일 저장 성공 | done | 결과 ID·저장 개정 기록. 조건이 바뀌었으면 current_when_finished=false |
| running | 작업자 오류·시간 초과·결과 파일 저장 실패 | failed | 사유 기록, 성공 결과 노출 없음 |
| cancel_requested | 작업자 결과(정상·오류) 도착 | cancelled | 정상 결과는 late_result_discarded, 취소 요청 시각 보존 |
| running · cancel_requested | 최종 상태 저장 두 번 모두 실패 | (표시 해제 후) interrupted | 원인(예외 종류)을 먼저 기록한 뒤 해제. 다음 조회가 사유와 함께 interrupted로 바꾼다 |
| running · cancel_requested | 조회(reconcile)에서 이 프로세스 표시 없음 | interrupted | 서버 재시작 또는 최종 저장 실패. 취소 요청 뒤였으면 사유에 남긴다 |
| running · cancel_requested | 조회에서 표시 있음 | 변화 없음 | 살아 있는 실행을 조회가 바꾸지 않는다 |
| cancelled · failed · interrupted · done | 어떤 사건 | 변화 없음 | 종료 상태는 되돌리지 않는다 |

책임: 종료 확정(`_finalize`)은 최종 저장·오류 기록·표시 해제를 한 대상 잠금(RLock) 안에서 하고, 조회(reconcile)는 표시가 없는 running·cancel_requested만 정리한다. 결과 파일은 입력 지문(res-<16자>)으로 이름이 정해져 다른 실행과 공유될 수 있으므로 자동 삭제하지 않는다. 시험: tests/test_physics_review_state_race.py(8건), tests/test_physics_review_save_errors.py(4건, 실제 _atomic 단계 주입). 다중 프로세스 안전성은 시험하지 않았다(잠금은 프로세스 안).
