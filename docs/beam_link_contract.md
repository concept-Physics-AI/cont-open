# 보 연결 계약: 시드 변환 · Studio의 Physics 읽기 · FAB 고정 참조 (화면 비연결)

> 상태: 보조

보 프로젝트 왕복(U3·U5·U6·U4·U7·U8)의 **화면 파일과 겹치지 않는 서버·함수 준비 작업**이다. 가지 `feat/beam-link-contract`(기준 `review/integ-ui-2` 58a9ac8).
**구현과 자동시험까지만 했다. 화면 연결·실제 모델·브라우저 인수·배포는 없다.** 시험 자료는 모두 "테스트용 합성"이며 실제 사용자 프로젝트가 아니다. 구멍 판·선택 구멍 흐름은 대상이 아니다(D1: 보 먼저).

## 1. 시드 → Physics 입력 (U5) — `src/cont/view/phys3d/beam_link.py`

`convert_seed(seed, project_id=None, read=ref_reader.read_studio_structure)`는 `cont.link.seed/1`(보)을 읽어 Physics 입력 후보로 바꾼다. **쓰지 않고, 계산하지 않고, 모형을 부르지 않는다.**
시드의 `params`는 읽기 사본이라, 저장된 Studio 결과 기록을 ID·version·sha256으로 다시 읽어 대조한 뒤에만 값을 "Studio 기록에서 옴"으로 올린다.

| 입력 | 확정(from_studio)이 되는 경우 | 아닌 경우 |
|---|---|---|
| 길이·폭·깊이·하중 위치·하중 크기 | 기록의 `dimension_status`가 user_input·measured·from_data이거나, partial_user_input이면서 그 항목이 `input_sources`(user_stated·suggestion_accepted)에 있음. 단위가 mm으로 확정된 경우에 한함 | 설명용 기본값 → `needs_confirmation`, 값 없음(하중 크기 없는 보 등) → `missing` |
| 단위 | 기록에 mm 명시 | 명시 없음 → 확인 필요(그 숫자들도 확정하지 않음), mm 아님 → 거절(자동 변환 없음) |
| 지지 | 없음. Studio는 지지를 사용자가 확정했다는 기록을 두지 않으므로 항상 확인 필요 | 양 끝 핀(왼쪽)·롤러(오른쪽)가 아니면(고정단·위치 이동·좌우 바뀜) 거절 |
| 재질(탄성계수) | 없음. Studio 기록에 재질이 없고 기본값(200000 MPa)을 채우지 않음 | 항상 `missing` |

결과 `status`: `ok`(모두 확정) · `needs_confirmation`(남은 항목은 `pending`) · `rejected`(`code`·`reason`, 값 없음). 거절 코드: bad_seed · unsupported_target · bad_link · other_project · result_gone(사라짐) · hash_mismatch · unverified · target_mismatch · seed_mismatch(시드 값이 기록과 다름) · unknown_param · out_of_range · unit_not_supported · support_not_supported · unsupported_load.
같은 계통에 더 새 version이 있으면(stale) 지정한 version 그대로 변환하고 `notice`로만 알린다.

- `session_state(conv)`: `session.save`가 받는 입력 상태 사본(`params.beam`에는 값이 있는 항목만, 값 없는 `e_mpa` 등은 키를 만들지 않음, 확인 필요 항목은 `link_pending`, `link`는 U1과 같은 모양이며 값 복사 없음).
- `compute_allowed(state)` / `compute_confirmed(state)`: `link_pending`이 남았거나 필수 값이 없으면 계산을 시작하지 못한다(연결과 무관한 세션은 영향 없음). 확인 필요 항목이 기본값으로 계산에 들어가는 것을 막는 서버 쪽 관문이다.
- `apply_condition_change(state, {"set": {...}, "confirm": [...]})`: 사용자가 Physics에서 **명시적으로** 낸 변경·확정만 적용한다(알 수 없는 항목·불리언·무한수·범위 밖·값 없는 항목 확정은 거절, 상태는 바뀌지 않음).

## 2. Studio가 Physics 세션을 읽는다 (U6, 설계 D3) — `studio_read.py`

같은 PC 파일 읽기(`ref_reader`)는 그대로 두고, 서버 GET을 호환되게 덧붙였다. 둘 다 `studio_read.read_for_studio(project_id, session_id, revision=, sha256=, result_sha256=, include_payload=)`를 쓴다.

- `GET /api/link/session?project=prj-001&id=<세션>&revision=N&sha256=…&result_sha256=…&payload=1` (`server.py`에 라우트 한 줄 묶음 추가). 코드: 200 ok·stale / 400 bad_ref / 403 rejected / 404 missing / 409 hash_mismatch / 422 unreadable·unsupported_schema.
- **프로젝트 접근 검사**: 요청 프로젝트가 세션 `link.project_id`와 같아야만 내용을 싣는다. 다른 프로젝트·link 없음(해제 포함)은 `rejected`이며 조건·결과를 싣지 않는다.
- 돌려주는 것: 입력 조건(`params`·`sources`·`pending`)·최근 대화 50줄·역할별 결과 상태(산출물 해시 대조, 값 요약, `payload=1`이면 본문). 읽기 전용이다(저장·계산·모형 호출 없음).
- `ref_reader`에 덧붙인 것(기존 응답은 그대로): `read_studio_structure`가 `spec`·`world_version`을 추가로 돌려주고, `read_session(include_state=True)`일 때만 `state_view`를 돌려준다.

## 3. FAB 고정 참조 기록 (U4) — `pinned_ref.py`

`pin_result(project_id, session_id, role="current", revision=, session_sha256=, pinned_at=)`가 Studio 프로젝트 폴더의 `fab_pins/pin-<해시24>.json`을 쓴다(내용 주소, 한 번 쓰면 바꾸지 않음, 같은 내용 재기록은 그대로, 다른 내용이 같은 이름이면 거절, 링크 폴더 거절).

- 기록 = 결과 ID·세션 개정·세션 해시·산출물 해시·payload 해시·Studio 결과/대상 참조 + **그 시점의 결과 본문 사본**(`restorable_from: embedded_body`). 지문만으로 복원 가능하다고 주장하지 않는다: 원본 산출물이 지워져도 사본으로 읽고, 사본이 고정 당시 해시와 맞지 않으면(바깥 해시까지 다시 맞춘 변조 포함) 읽지 않는다.
- 기존 `fab_board.json`은 바꾸지 않는다. 보드 항목은 기존 모양 그대로 `kind="result"`, `ref_id=<pin ID>`, `pinned_version=<세션 개정>`이다. `board_entry(pin)`이 `Board.add`에 그대로 넘길 인자를 준다.
- `read_pin(project_id, pin_id, revision=, sha256=)` / `read_board_pin(project_id, item_id)`: ok · missing · hash_mismatch · unreadable · unsupported_schema · bad_ref · rejected. ok가 아니면 `loadable=False`, `label="불러올 수 없음: …"`, 본문 없음.

## 4. 시험 — `tests/test_beam_link_contract.py`

변환(확정 기준·반례·읽기 전용·조건 변경 원자성), U6(상태·프로젝트 접근·GET 엔드포인트가 함수와 같은 답), U4(본문 사본·보드 호환·원본 삭제 후 읽기·없음/변조 "불러올 수 없음"), 왕복 불변식(함수 수준, 서버 없음):
Studio 대상 열기 → 시드 변환 → 명시적 조건 변경 → 결과 참조 → FAB 고정 → Studio 읽기 → 저장 → 다시 열기에서 대상·개정·결과가 같고, 열기·읽기 단계의 계산·모형 호출·저장이 0회임을 호출 횟수와 파일 해시 비교로 확인한다. `state.link`: 키 없음 = 보존, null = 해제.

## 5. 구현하지 않은 것 · 연결하지 않은 것

- **화면 연결 없음.** 아래 연결 지점은 이 가지가 건드리지 않은 파일이다(다른 가지가 작업 중). 화면·실제 모델·브라우저 인수는 하지 않았다.
- 재질 선택·탄성계수 입력은 화면 쪽이다. 이 가지는 "탄성계수가 비어 있어 계산하지 않는다"는 관문까지만 있다. `/api/chat`·`chat.handle`은 아직 `compute_allowed`를 부르지 않으며(기본값 "기본 제안값"으로 채워 계산함), 연결 세션의 대화 계산은 이 관문 연결 전까지 막혀 있지 않다.
- U7(명시적 가져오기로 새 Studio revision 만들기)·U8(검토 지점이 참조 저장)·U3(이동 시 참조 전달)은 이 가지 범위 밖이다.
- FAB 화면은 `ref_id`가 `pin-`으로 시작하는 보드 항목을 아직 해석하지 못한다(`fab/workspace_ui.py` 미수정). 보드 카드에 고정 본문을 보여 주려면 `pinned_ref.read_board_pin`을 불러야 한다.
- 고정 시점의 "원본 산출물과 지금의 같음 비교"(live 대조)는 넣지 않았다. 고정 기록은 자기 본문 사본만 검증한다.
- Studio가 기록에 지지·재질을 남기지 않으므로 보 시드는 아직 한 번도 `ok`(전부 확정)가 되지 않는다. 사용자가 Physics에서 확정해야 한다.
- 열기(`session.load`) 때 형상 복원은 기존 동작대로 CAD를 다시 만들 수 있다(솔버 계산은 아님).

## 6. 화면 연결 지점 (파일·함수)

| 연결 | 파일·함수 | 부를 것 |
|---|---|---|
| Physics가 Studio 시드 받기(U5) | `view/phys3d/app_js.py`(입력칸 채우기), `server.py`에 시드 변환 라우트 추가 | `beam_link.convert_seed` → `session_state` → 입력칸·`link`·`link_pending` 표시 |
| 확정·변경 요청 저장 | `app_js.py` 확인 버튼, `server.py` 저장 경로 | `beam_link.apply_condition_change` → `session.save`(link 키는 보내지 않거나 그대로) |
| 계산 관문 | `server.py` `/api/chat`, `/api/beam` 입구, `chat.handle` | `beam_link.compute_allowed(state)`가 False면 계산 대신 확인 필요 항목을 알린다 |
| Studio가 Physics 변경·결과 읽기(U6) | `dialogue/serve_studio.py`(Studio 서버) 또는 화면 | 같은 PC면 `studio_read.read_for_studio`, 다른 서버면 `GET /api/link/session` |
| Physics 결과를 FAB에 고정(U4) | `fab/workspace_ui.py`, FAB 서버 라우트 | `pinned_ref.pin_result` → `Board.add(**pin["board"], expected_revision=…)` |
| FAB 카드에서 고정 본문 열기 | `fab/workspace_ui.py` | `pinned_ref.read_board_pin(project, item_id)`(`not_a_pin`이면 기존 결과 해석) |

## 7. 표준 질문의 근거 검증 → Physics 명시 확정 → 명시 계산 (2026-12-12)

표준 질문: "양끝을 받친 길이 500 mm, 폭 20 mm, 높이 30 mm인 보에 가운데로 1,500 N이 걸리면 얼마나 휘나요?"

1. **Studio 근거 검증** — `studio_structure.quantities()`가 숫자 안의 올바른 천 단위 쉼표(1,500)를 절 구분(`, `)보다 먼저 한 수치로 묶는다. 그룹이 맞지 않는 표기(`1,50`·`1,5000`)는 일부만 취하지 않고 근거에서 빼 되묻게 한다. 하중·길이·폭·단면 높이는 사용자가 항목 말 옆에 말한 값만 `ground_items`가 인정한다. 보에서는 '높이'를 단면 높이(depth)로 읽고(컵·관의 높이와 섞지 않는다), 모델이 `height`로 내도 depth로 받는다. 모델이 빠뜨린 길이·폭·높이·하중은 사용자 문장에 근거가 하나뿐일 때만 채우고(`fill_stated_dimensions`·`fill_unique_load`), 문장과 다른 값(예: 1,500 N 문장에 500 N)은 저장하지 않는다. 질문 안에서 보를 길이·힘과 함께 직접 설명했는데 모델이 계산으로 답하면 한 번만 다시 묻고 만들기일 때만 만든다(`describes_new_beam`).
2. **Physics 명시 확정** — 남은 항목이 E(값 없음)와 서버가 지원 값(양 끝 핀·롤러)으로 돌려준 지지 확정뿐이면 확인 카드는 E 입력 한 칸과 '계산에 적용할 지지' 문구를 보이고, 버튼 한 번("이 조건으로 확정하고 Physics 열기")이 기존 `POST /api/link/open`의 `mode:"start"`에 `set.e_mpa`와 `confirm:["support"]`를 보낸다. 서버의 변환·`apply_condition_change`·`compute_allowed`는 바뀌지 않았다. 지지·단위가 누락·모호·미지원이면 기존 체크 확인 또는 서버 거절이 그대로 나온다. 확정까지 계산 0.
3. **명시 계산** — 계산은 다음 화면의 "계산" 버튼에서만 일어난다. 미리보기·E 입력·확정·재열기는 계산하지 않는다.

시험: `tests/test_studio_beam_standard_question.py`, `tests/test_link_open_one_cell_ui.py`. 개정 기록에서 이전 결과를 소급해 바꾸지 않는다.
