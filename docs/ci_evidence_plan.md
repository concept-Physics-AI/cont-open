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

## 브라우저 추적(trace) 수집 범위 (2026-12-09)
- **상태 구분:** 추적 진단은 PR #165(a7ea965, 진단 서버 기준, 필수 5개+trace-probe 성공)에서 시작했고, 최신 후보 기반 통합은 PR #169(c69a35f, CI 대기)다. #165의 6개 성공을 후보의 6개 성공으로 쓰지 않는다. 이 문단은 후보 코드(2881b53)에 추적 기능이 아직 없다는 뜻이다.
- **수집 조건:** `CONT_TRACE_DIR`가 있을 때만 브라우저 시험의 모든 Playwright 컨텍스트에 추적을 걸고, 시험이 실패하면 컨텍스트별 zip을 남기고 통과하면 지운다. 증거 계측용 `CONT_EVIDENCE_DIR`와 섞지 않는다.
- **일찍 닫은 컨텍스트:** 실패 판정 전에 닫아도 닫는 시점에 추적을 저장한다. 시험이 닫지 않은 컨텍스트는 시험 끝에서 닫는다. 시험 준비·정리 단계(setup/teardown)에서 난 실패의 추적 정책은 아직 정하지 않았다.
- **예상 실패 진단(trace-probe 작업):** 일부러 실패하는 시험은 `CONT_TRACE_PROBE=1`일 때만 돌고 평소에는 `[allowed-skip]`으로 건너뛴다. 이 작업은 종료코드 1과 JUnit 실패가 정해진 이름·의도적 문구와 일치할 때만 성공이고, 필수 브라우저 작업의 통과 판정과 섞지 않는다.
- **무엇을 연결해 확인하는가:** `tools/check_trace_probe.py`가 JUnit 실패 이름, trace의 입력 동작과 네트워크 요청의 식별값, 서버 쪽 기록의 같은 식별값을 열어 비교한다. 진단 서버(#165)는 요청 식별값(X-Request-Id), 실제 ConT 서버(#169)는 화면이 보내는 실행 ID(X-Exec-Id)와 서버 접근 기록(runs/access.jsonl, 본문·질의 문장 없음)을 쓴다.
- **범위의 한계:** 검토창(2026-12-09)이 #165의 trace ZIP 2개를 열어 입력·요청·응답 값·서버 로그의 요청 식별값·의도적 실패·실패 전 화면을 확인했다고 보고했다(이 창이 직접 연 것은 아님). 이것은 진단용 시험이며, 모든 제품 시험의 서버 로그가 자동으로 수집된다는 뜻이 아니다. 앞서 기록한 "산출물 다운로드가 막혀 열어 보지 못했다"는 당시(2026-12-07) 개발창의 이력이다.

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
