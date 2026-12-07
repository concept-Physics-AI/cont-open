# v20 인계 등록 — ConT 창 (보조)

> 상태: 보조

v20 인계(ConT_Start_v20.zip, SHA256SUMS 358개 일치 확인)를 기존 작업 ID에 연결한 기록이다. 정본 ID·정의는 [docs/integration_jobs.yaml](integration_jobs.yaml), 실행 상태는 [docs/execution_ledger.yaml](execution_ledger.yaml)이며 이 문서는 바꾸지 않는다. 표는 [handoff_v20_registration.csv](handoff_v20_registration.csv).

- START-* 는 이 인계에서만 쓰는 행 식별자이며 정본 ID가 아니다. 원본 333행은 신규 작업으로 만들지 않았고, 이번에는 첫 구현 흐름에 해당하는 START-06~09만 대조했다. 나머지 행은 담당 창 또는 미착수로 적었다.
- 등록 완료와 개발 완료는 다르다. 원장의 단계 수준은 바꾸지 않았다(구현·시험 일부만 있고 인수 증거가 없다).
- Physics·FAB 코드는 각각 별도 브랜치(`feat/u2-physics-body`, `feat/u3-fab-body`)에 있고 Studio 후보 트리와 섞이지 않는다.

## 갱신 2026-12-07
- 열을 코드 브랜치·PR / 코드 SHA / 시험 SHA와 범위 / 실행 SHA / 인수 상태로 나눠 적는다. 이전 SHA의 통과를 새 SHA의 결과로 옮기지 않는다.
- START-06~09만 대조했고 333행 전체 반영이 아니다. 나머지 행은 담당 창 또는 미착수다.
- Physics는 PR #159, FAB은 PR #160(초안)이며 통합 확인용 후보 브랜치는 `review/cand-u123`이다. 후보 서버(PC)에는 아직 올리지 못했다(대표 노트북 오프라인).
