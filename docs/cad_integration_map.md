# CAD·공통 결과·초안 전달 연계표와 계약 대응 (2026-12-05)

> 상태: 보조

첨부 V3 참고 패키지(`ConT_Development_Package_V3_20261204.zip`, SHA-256 `66e9af37…8285`, 지시서 값과 일치 확인)를 현재 제품 코드에 어떻게 연결했는지의 표다. 참고 코드는 제품 정본이 아니다.
이 문서는 **구현·연결·실제 실행·공개 인수를 따로** 적는다. 한 칸이 "코드·자동시험"이면 화면이나 실제 엔진에 연결됐다는 뜻이 아니다.

## 1. 기준 정정(보고 모순 정리)

| 변경 | 코드에 포함 | 공개 실행본 배포 | 화면 확인 |
|---|---|---|---|
| Studio 프로젝트 선택 이름만 표시(동명일 때만 ID), Physics 쪽 `srp` 목록 원복 | 0a6c0ab | 0a6c0ab(ship 후 확인) | 0a6c0ab 배포 뒤 촬영한 `shots4\after4`(대표 노트북)에서 "ui-check"로 표시됨. 앞선 보고의 "공개 미반영·재캡처 안 함"은 오기였다 |
| S8 패널 390px 시험 수정(시험만) | a4d965e | 실행 코드 변경 아님 | S8 패널 3건 재통과 |
| 문서·릴리스 기록 `rel-20261204-0a6c0ab-c3` | 709884a | 문서 전용 | 해당 없음 |

시험 집계는 합산하지 않는다: ① f281091 작업본의 UI·Studio·S8·FAB 묶음 210건 중 209건 통과·1건 실패(원인은 시험의 옛 전제, 수정 후 S8 패널 3건 통과), ② 이전 보고의 다른 묶음 집계는 별도 SHA·명령의 것이며 이 문서에서 더하지 않는다. 이번 작업본의 시험은 §6에 명령·범위로 적는다.

## 2. 연계표(역할 → 현재 경로 → 첨부 참고 → 분류)

| 역할 | 현재 경로 | 첨부 참고 | 분류 | 상태 |
|---|---|---|---|---|
| S8 요청·상태·응답 검증 | `dialogue/s8_link.py` | `analysis_state.mjs`의 식별자 규칙 | 재사용(변경 없음) | 기존 공개 기능 보존 |
| 해석 실행 상태(새 실행 초기화·늦은 응답·문제 개정) | `service/analysis_state.py`(신규) | `analysis_state.mjs` | 참고 규칙을 보강해 신규 이식 | 순수 함수+자동시험 12건. **화면·route에 아직 연결되지 않음** |
| 조건 카드 검사·SI 변환·지원 범위 | `service/cad_request.py`(신규) | `contracts.py`의 단위 규칙, M02·M04 지침 | 신규(ConT 쪽 요청 검증만, 계산 없음) | 자동시험 15건. 화면 연결 전 |
| CAD 전처리·격자 | `view/phys3d/cad.py`, `cadgmsh.py`, `femplate.py`(구멍 판 기계 하중 FEM) | `geometry.py` | 기존 유지. STEP 단일 솔리드 경로는 **없음** | 미연결 |
| 정상 3D 열·선형 열탄성 계산 | **ConT에 없음. 인텔리전스에도 승인된 3D 경로 없음**(§5) | `heat3d.py`, `thermoelastic3d.py` | ConT에 중복 구현하지 않음 | **차단** |
| 결과 표시·프로브 | `view/phys3d/femplate.py`(`map_to_display`는 화면용) | 원값/표시값 계약 | 기존 유지 | 변경 없음 |
| 저장·재열기 | S8 저장(`s8_runs/`), FAB 고정(`fab_pins/`), 대화 결과(`images/` 등) | `reference_bridge.py`, `storage.py` 검증 순서 | 기존 유지. 검증 순서만 채택(서버 원장 해시·호출 기록 대조) | 규칙은 `analysis_state.reopen_verified`에 반영, 화면 연결 전 |
| 공통 결과 목록 | `dialogue/results_index.py`(신규), `GET /api/results/all` | — | 기존 저장소를 읽는 얇은 adapter | 구현+시험 4건, Studio "결과 모음"에 계산·고정 결과 구역 연결(코드). 공개 확인 전 |
| FAB 질문 전달 | `dialogue/drafts.py`(신규), `POST /api/draft`, `GET /api/draft/<id>`, Studio `?draft=` | — | 신규(URL 본문 전달 대체) | 구현+시험 6건. 공개 확인 전 |
| Physics 보조 패널 | `view/phys3d/page.py`, `redesign_js.py`(`data-aux`) | — | 수정 | 구현. 시험 수정 중(§6) |

## 3. 계약 대응(참고 schema ≠ 제품 계약)

| 첨부 개념 | 제품 쪽 대응 | 차이·주의 |
|---|---|---|
| `run_id` | S8 실행 접수 응답의 `run_id` | 프런트가 선점하지 않는다. 멱등 요청 ID(`idempotency_key`)와 구분 |
| `caller_ref` | S8 요청의 `caller_ref` | 같은 CAD라도 조건 개정이 다르면 다른 `problem_revision` |
| `geometry_revision` / `problem_revision` | CAD 개정 / 조건 개정 | `analysis_state`가 따로 대조 |
| `Assessment.checks/required_checks` | DI `verdict()`의 계산·연결·적용·모형 검증 | 필수 목록은 서버 계약에서 받는다(응답의 값으로 기준을 낮출 수 없음). 실제 verdict 필드 대응표는 엔진 연결 시 확정 |
| `hash_verified`, `engine_calls` | 사용하지 않음 | 프로젝트 원장의 manifest 해시와 서버 호출 기록 전후값으로 판정 |
| 결과 참조 | `{project_id, kind, id, revision}` | 이미지에 mesh/geometry 필드를 만들어 넣지 않는다. `calculated`는 계산 결과(S8·고정)만 true |
| 초안 참조 | `{kind: asset|result, id, revision}` | 저장·읽기·전송 때 이 프로젝트에서 확인, 다른 사용자 폴더의 초안은 404 |

## 4. 변경 영향(계산 호출 규칙)과 현재 보장

표시(카메라·색·확대 배율)·패널 전환·목록 조회·초안 읽기는 계산을 만들지 않는다. 현재 자동시험으로 확인한 것: 결과 목록 조회가 S8 호출 기록·저장 폴더를 바꾸지 않음, 초안 저장·읽기가 모델·엔진을 부르지 않음.
열·구조·형상 변경에 따른 단계별 갱신(`dependencies.py` 규칙)은 계산 엔진이 연결된 뒤에만 의미가 있어 **아직 구현하지 않았다**.

## 5. 첫 실제 CAD 경로 — 차단 사유와 요구 계약

확인한 사실(2026-12-05, GitHub REST로 읽음): 인텔리전스 저장소 main의 `engines/`에는 3D 열·열탄성 엔진이 없고, PR #91(`mf/multiphys-oneway`, 열림·미병합, 머리 e17af2f)에는 1D `thermoelastic_laminate1d`만 있다. 따라서 "지원 STEP 하나 → 실제 정상 3D 열 → 선형 열탄성 → 저장 → 재열기"의 **실제 계산 단계는 아직 실행할 수 없다**. S8 1D 결과를 3D 열탄성 대체로 쓰지 않았고, 첨부 커널을 ConT에서 별도 계산 정본으로 돌리지 않았다.
ConT 쪽에서 준비한 것은 요청 검사(`cad_request.py`)와 상태 규칙(`analysis_state.py`)뿐이며 계약 시험으로만 기록한다.

인텔리전스 담당에 한 번에 요청할 계약:
1. 엔드포인트·작업: STEP 검사(`inspect`), 격자(`mesh`), 정상 열(`heat_steady`), 열탄성(`thermoelastic`)의 요청·접수(`run_id`, 취소)·상태·결과 조회.
2. 요청 스키마: `cad_request.build_request`의 `request`(SI 값, 면 그룹은 inventory digest에 묶음) + `idempotency_key`, `caller_ref`, `geometry_revision`, `problem_revision`.
3. 결과: 원값 파일(P1 온도 K, P2 변위 m, 적분점 응력 Pa)과 해시, 표시용 외피 mesh와 원래 cell/facet/point 대응, `verdict`(필수 검사 ID 목록 포함), 모델·코드·환경 식별.
4. 프로브 API: 위치 → 요소·기저 평가 원값.
5. 저장: 프로젝트 원장 manifest 해시와 실행 호출 기록(재열기 0호출을 서버 기록으로 대조할 수 있게).

## 6. 시험 범위(이번 작업본에서 새로 돌린 것)

- 새 모듈: `tests/test_results_index.py` 4건, `tests/test_drafts.py` 6건, `tests/test_analysis_state.py` 12건, `tests/test_cad_request.py` 15건, `tests/test_ui_overhaul_markers.py` 11건 — 통과.
- Physics 묶음(`-k "phys3d or link_open or beam_link"`): 단일 보조 패널 변경 직후 562건 중 525 통과·37 실패(숨겨진 패널의 요소를 누르는 시험이 원인). 시험을 한 패널씩 여는 방식으로 고쳤고(단언 삭제·skip 없음, 접기 시험은 단일 패널 의미로 다시 씀) 같은 묶음 562건 전부 통과(17분 27초). 이 통과는 작업본 변경 중 돌린 것이라 최종 SHA 시험이 아니다.
- 정적·화면 묶음(test_studio_static 외 16개 파일): 155건 중 3건(test_review_site, 숨은 패널 요소)을 고친 뒤 21건 전부 통과. 최종 후보 SHA에서 전체 묶음을 한 번 더 돌린다.

## 7. 열린 PR 계보 점검(2026-12-05, bf09c65 기준, 개발자가 직접 확인)

| PR | 상태 | bf09c65와의 관계 | 처리 |
|---|---|---|---|
| #146 #149 #150 #151 #152 #153 | 열림(main 기준 또는 중간 가지 기준) | 각 head 커밋이 bf09c65의 조상이다(통합 가지에 포함됨) | 재병합하지 않는다. main 반영 방식은 별도 결정 |
| #147 | 열림 | 마지막 1개 커밋(`tools/acceptance/compare_reliability.py` 실제 모델 반복 측정 도구)만 통합 가지에 없고 같은 경로의 파일은 내용이 다르다 | 도구 변경만 남음. 필요하면 최신 HEAD 위로 옮겨 별도 PR |
| #148 | 열림 | 원장 정정 1개 커밋. 원장 구조가 이후 크게 바뀌어 같은 파일 내용이 다르다 | 대체됨으로 본다. 필요한 사실만 현 원장에 옮기고 이 PR은 닫기 후보 |
| #154 | 닫힘(병합 안 됨) | 이력 보존 | 변경 없음 |
| #155 | 열림 | CI에 playwright 추가. 확인된 실행은 약 52%에서 멈춰 6시간 제한 도달 | 시간 제한·시험별 제한·실패/skip 식별 후 재실행 필요 |
| #156 | 열림 | 문서 정합 33파일. bf09c65 통합 병합 커밋(7678aab)으로 충돌 해소 | 문서 검사 오류 0개를 확인했으나 이는 형식 정합이며 실행 증거의 진위를 대신하지 않는다 |

## CAD 요청 검사(후보, review/integ-rt-s8 · 0fda45e 이후, 공개 실행본 미반영)

- `POST /api/cad/request/check`는 계산하지 않는다. 서버가 보관한 STEP 산출물에서 읽은 솔리드·면 목록으로만 선택(면 태그)을 검증한다. 보관본을 지정하지 않으면 형상 검증 불가로 둔다.
- 열 전용 요청은 구조 물성을 요구하지 않는다. 열탄성은 구조 물성·구속을 따로 요구한다.
- 구속이 3개라는 이유로 안정한 구조라고 판정하지 않는다. 구속 검증 엔진이 연결되기 전에는 `constraints_verified=false`, `engine.provided=false`, `runnable=false`.
- 이 검사는 실행 가능 여부의 일부일 뿐 해석 성공이 아니다. STEP 목록은 텍스트 엔티티 스캔이며 형상 커널 검사가 아니다.
