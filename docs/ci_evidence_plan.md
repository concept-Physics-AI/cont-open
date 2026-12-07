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
