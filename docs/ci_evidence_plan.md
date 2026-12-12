# CI 증거 계획(N0): 같은 SHA의 시험 결과를 남기는 방법

> 상태: 보조

진행: 계획·명령 준비. 깨끗한 환경의 실제 실행 결과는 아직 없다(이 문서는 실행 증거가 아니다).

## 증거 묶음
GitHub Actions 실행마다 `evidence-pytest-py<버전>-<sha>`, `evidence-browser-<sha>`가 올라간다.
- `env-*.txt`: SHA, Python, `pip freeze`, (브라우저) Chromium 버전
- `collected-*.txt`, `collected_browser.txt`: 수집된 시험 목록
- `junit-*.xml`, `pytest-*.log`: 통과·실패·오류·건너뜀·제외(deselected)를 구분한 원본 결과

## 실행 명령(후보 SHA를 직접 고를 때)
`gh workflow run tests --ref <브랜치>` 또는 Actions 화면의 "Run workflow"(workflow_dispatch). 푸시 시험은 main과 pull_request에서만 돈다.

## 기대 수집 범위
- 일반 pytest 작업(3.11·3.13): 브라우저 표시가 붙은 시험은 브라우저가 없어 건너뛰어진다. 이 작업의 건너뜀은 브라우저 증거가 아니다.
- 브라우저 작업: `-m browser` 전체. 표시는 (1) 소스에 playwright 포함, (2) gateway fixture 사용, (3) `tests/browser_required.txt` 명시 목록 중 하나면 붙는다. 누락은 `tests/test_conftest_policy.py`가 잡는다.
- 브라우저 표시 시험의 건너뜀은 이유와 상관없이 실패다. 예외는 사유 문장에 `[allowed-skip]`을 적은 경우뿐이며 그 사유는 보고에 따로 적는다.

## 보고 규칙
통과 수는 시험한 SHA에만 연결한다. 로컬 선택 회귀(키워드 선택)는 전체 스위트가 아니며 CI 증거로 대체하지 않는다.
