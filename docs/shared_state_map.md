# 세 화면 공유 상태 대조표와 읽기 어댑터 설계 (Studio · Physics · FAB)

> 상태: 보조

**2026-12-05 적용 범위:** 아래 U1/U2는 당시 계약·구현 기록이다. 공개 공통 상단과 FAB 진입점은 후속 개편됐지만 동일 대상·개정·결과의 보 전체 왕복은 아직 미확인이다. 현재 운영 근거는 [release_record.yaml](release_record.yaml), 화면 변경은 [ui_overhaul_20261204.md](ui_overhaul_20261204.md)을 따른다. 이 문서 갱신으로 시험을 다시 실행하지 않았다.

대표 지시(2026-12-02, 공개 UI 기준 화면 3항)의 문서 단계다. `ARCHITECTURE.md`의 "공개 UI 기준 화면과 실행 서버 연결"이 구현 전에 덧붙이기로 한 "어느 항목이 어디에 이미 있는지의 대조표"와, 대표가 정한 첫 연결의 읽기 어댑터 설계를 담는다. **이 문서는 코드를 바꾸지 않는다. 구현·화면 확인·배포는 아직 없다.** (2026-12-02 갱신: U1·U2는 가지 `feat/shared-state-u1u2`에서 코드·자동시험까지 구현됨, 화면·실제 모델 확인과 배포는 없음. 근거는 `docs/execution_ledger.yaml`의 `shared_state_u1u2_handoff`.)

- 기준 개정: `eb0b47c447bb33d7c3d5959687f0532ad4f83682` (가지 `feat/public-ui-api-base`). 아래 `파일:행`은 모두 이 개정의 `src/cont/` 기준이다.
- 방법: 코드를 읽고 위치·행을 적었다. 실행으로 확인한 것은 §3 M7 한 건뿐이며 그렇다고 표시했다. 읽지 못했거나 실행하지 않은 것은 "미확인"으로 적었다.
- 원칙: **새 통합 상태 파일·저장소를 만들지 않는다.** 모자란 칸만 기존 소유자의 기록에 선택 필드로 더한다(§4 원칙).

## 1. 한눈에 보기

| 항목 | 지금 어디에 있나 | 세 화면이 같은 값을 읽나 |
|---|---|---|
| 프로젝트 ID | Studio만 `prj-NNN`(서버 폴더의 `studio_projects.json`). FAB 보드는 Studio 프로젝트 폴더에 붙어 따라간다. phys3d에는 없다 | 아니오. Physics가 모른다 |
| 세션 ID | phys3d만 16자리 해시(세션 파일 이름). Studio는 세션이 아니라 프로젝트·대화 갈래·지점(`ckp-NNN`) | 아니오. 같은 낱말, 다른 단위 |
| 대상 ID·개정 | Studio: `target.<종류>.NNN` + 구조 명세 64자리 해시 + 결과 version(정수). phys3d: 상수 `beam.review`·`plate.review` + 12자리 형상 해시 | 아니오. 해시 체계가 다르다 |
| 선택 대상 | Studio: 지점의 `selection{result_id, parts[]}`. phys3d: `view.sel_ref`·`req.target`(`hole.N.wall`) | 아니오 |
| 계산 조건 | Studio: `WorldSpec.conditions`(`cond.load` 등) + 결과 기록의 `calc.inputs`. phys3d: `state.params`·구멍·`fem.saved`, 결과 산출물의 `conditions` | 아니오. 이름이 다르다 |
| 실행 ID | 서로 다른 5종(`run-…`, 결과 `run_id`, `ex-…`, `X-Exec-Id`, `job-…`) | 아니오 |
| 결과 참조 | Studio: `str-/scn-/img-…` + version. phys3d: 결과 포인터(`run_id`·`result_id`·`sha256`). FAB: `ref_id` + 정수 `pinned_version` | FAB은 Studio 결과만 읽는다 |
| 산출물 해시 | Studio: 결과 파일 sha256(ID 끝 12자리). phys3d: 산출물 파일 sha256·본문 `payload_sha256`·세션 파일 해시. FAB 항목에는 해시가 없다 | 아니오 |

핵심 발견 다섯 가지(자세한 목록은 §3).

1. **Studio가 실제로 쓰는 저장 경로와 문서가 "정본"으로 가리키는 경로가 다르다.** 자료 장부(`service/ledger.py`)·프로젝트 저장(`service/project.py`)·실행 저장(`service/runs.py`)은 Studio 서버(`dialogue/studio_chat.py`)도 phys3d도 부르지 않는다(호출처: `dialogue/scene_chat.py`, `fab/store.py`, `service/api.py`). Studio는 자기 폴더에 `studio_projects.json`·`studio_chat.json`·`structures/`·`studio_flux.json`·`fab_board.json`을 쓰고, phys3d는 `CONT_PHYS3D_DATA` 아래 `sessions/`·`results/`·`runs/`를 쓴다. 두 저장 루트를 이어 주는 참조가 없다.
2. **phys3d에는 프로젝트 ID와 대상 연결 필드가 없다.** 세션 파일의 `state`는 입력·결과 포인터·보기만 담는다.
3. **Studio에는 구멍 판 대상이 없다.** `studio_structure.KINDS`는 컵·관·보뿐이다(`dialogue/studio_structure.py:23`). 대표의 완료 조건 ③(선택 구멍 수정)은 이 구조 위에서는 불가능하다(§6, 결정 D1).
4. **같은 치수의 보도 Studio와 phys3d의 `version`이 다르다**(M7, 실행 확인). 해시만으로 "같은 대상"을 판정할 수 없다.
5. **`WorldSpec.results`·`revise`는 Studio에서 쓰이지 않는다.** 결과는 구조 기록 안의 `calc`에 따로 있다(M4).

## 2. 대조표 (항목별)

칸: 저장 위치 / 소유 주체 / 갱신 규칙 / 다른 화면이 읽을 수 있나 / 불일치·중복 지점(M번호는 §3).

### 2.1 프로젝트 ID

| 후보 | 저장 위치 | 소유 주체 | 갱신 규칙 | 다른 화면이 읽나 | 불일치 |
|---|---|---|---|---|---|
| Studio 프로젝트 | `<--root>/studio_projects.json`(`studio_workspace.py:21`). 기본 `prj-001`은 폴더 그대로(`studio_chat.py:40`, `studio_workspace.py:41`), 새 프로젝트는 `projects/prj-NNN/`(`:112`) | `Workspace`(Studio 서버 한 프로세스, `studio_workspace.py:31`) | 만들 때만 번호 = 최대+1(`:111`). 이름 변경·삭제 함수는 찾지 못함(미확인). 없는 ID는 오류이고 다른 프로젝트로 대신 열지 않음(`:92-96`) | Studio·FAB: 모든 `/api/*`가 `?project=`를 받음(`serve_studio.py:162-165`). Physics: 읽지 않음 | M1, M13 |
| FAB 보드 | 프로젝트 폴더의 `fab_board.json`(`fab/board.py:28,87`). 본문에 `project`(`:94`) | `Board`(프로젝트별, `serve_studio.py:175,289`가 `sess.project_id`를 넘김) | `Board` 기본 ID는 `"default"`(`board.py:86`)지만 Studio 경로는 항상 프로젝트 ID를 넘김 | Studio 서버를 통해서만 | M12 |
| 프로젝트 저장(구) | manifest `body.project_id`(`service/project.py:286`), 자료 장부 ID에 포함(`ledger.py:56`) | `scene_chat`(`dialogue/scene_chat.py:225`) | `save_project`가 같은 폴더에 다른 ID면 거절(`project.py:252`) | Studio 서버·phys3d는 부르지 않음 | M15 |
| 실행 저장 | 실행 기록 `project_id`(`service/api.py:57`), 파일 `<CONT_RUN_DIR>/run-….json`(`runs.py:21,32`) | `service.api.execute` | 호출자가 넘김. `fab/store.py:290`은 항상 `""` | Studio·phys3d는 부르지 않음 | M15 |
| phys3d | **없음.** `session.save`는 `state`를 그대로 저장하고 프로젝트 키가 없다(`session.py:75-116`). 한 곳에서 "프로젝트(세션)"이라고 부름(`chat.py:868`) | - | - | - | M1, M2 |
| 전환 틀 | 주소만 담음: `NAV = {"studio":"/","physics":"/physics","fab":"/fab"}`(`serve_studio.py:67`), `switcher.py:41-64`. 프로젝트를 운반하지 않음. Studio는 `sessionStorage "cont.project"`로 복원(`serve_studio.py:507,534`) | `with_switcher` | 정적 | 같은 출처 안에서만 | M13 |

### 2.2 세션 ID

| 후보 | 저장 위치 | 소유 주체 | 갱신 규칙 | 다른 화면이 읽나 | 불일치 |
|---|---|---|---|---|---|
| phys3d 세션 | `<CONT_PHYS3D_DATA 또는 홈 아래 .cont/phys3d>/sessions/<sid>.json`(`session.py:59-68`). `sid` = sha256(시각·pid)[:16](`:71-72`), 형식 `^[a-z0-9-]{8,40}$`(`:24`). 본문 `{schema:"cont.phys3d.session/0.1", id, revision, saved_at, state}`(`:97`) | phys3d 화면 + `POST /api/session`(`server.py:207-221`) | 저장마다 revision +1(`session.py:96`), 낙관 잠금: `base_revision`이 다르면 409(`:86-88`). 화면은 `?session=<sid>`로 열고 저장 때 주소를 바꿈(`app_js.py:287,458`) | 같은 데이터 폴더·`GET /api/session?id=`(`server.py:148-155`)로 읽힘. Studio·FAB 코드는 읽지 않음 | M2, M3 |
| phys3d 창 | 화면이 만든 `PD.sid = 'w'+무작위`(`app_js.py:428`) = 요청의 `client`, `req.session = CH.sid||PD.sid`(`:257`) | 화면 | 순번 `seq`는 (세션\|창)별(`chat.py:850-858`) | 서버 메모리 `_REQ`(`chat.py:767`, 재시작하면 비워지고 저장본에서 다시 만듦 `:829-839`) | - |
| Studio | 세션 개념 없음. 프로젝트당 대화 한 파일 `studio_chat.json`(`studio_chat.py:34,262-266`, `head`·갈래 `seq`), 지점 `ckp-NNN`(`studio_flux.py:71`), 작업 `job-<12자리>`·요청 ID(`studio_jobs.py:214,224`) | `StudioSession`·`FluxPoints`·`StudioJobs` | 대화는 턴 추가, 지점은 추가만(`studio_flux.py` 머리말) | Studio 서버 안에서만 | M2 |

### 2.3 대상 ID·개정

| 후보 | 저장 위치 | 소유 주체 | 갱신 규칙(개정·해시) | 다른 화면이 읽나 | 불일치 |
|---|---|---|---|---|---|
| Studio WorldSpec | 구조 결과 파일 `<프로젝트>/structures/str-NNN-<sha12>.json`의 `world`(`studio_chat.py:679,44`). `world.id = world.<종류>.NNN`(`:745`), `target.id = target.<종류>.NNN`(`world/spec.py:251`, 호출 `studio_chat.py:744`) | `StudioSession._store_structure`(`studio_chat.py:675`) | `WorldSpec.version` = 결과·parent 제외 본문의 sha256(`spec.py:206`, 본문에 `schema "worldspec@1"` 포함). `StructureRef.version` = 구조 명세 64자리 해시(`structure/spec.py:81`, 형식 강제 `spec.py:38-48`). 수정·계산 = 새 결과 version(정수 +1, 이전 보존) + `parent`·`root`(`studio_chat.py:690-714`), `parent_version`은 `replace`로 직접 지정(`:790,840`; `WorldSpec.revise`는 호출처 없음) | Studio 서버(`/api/result/<id>`, `/api/structure/<id>/…`), FAB(`fv.view`) | M4, M5, M6, M14 |
| Studio 장면 | `scenes/scn-NNN-<sha12>.json`, `spec_version` = ObjectSpec 해시(`studio_chat.py:884`) | 같음 | 보기 저장 = 새 version(`:1047`). WorldSpec에 연결되지 않음(`ARCHITECTURE.md` "본딩 장면 미연결") | 같음 | M5 |
| phys3d | 대상 ID는 상수: `"beam.review"`·`"plate.review"`(`data.py:65,110`). 형상 버전: `CadModel.version` = sha256([종류, 치수, 구멍, 연산])[:12](`cad.py:107`), 화면 기준 `geom_version` = sha1({종류·조건·구멍·연산})[:12](`chat.py:792-806`), 보 `version` = `BeamSpec.version[:12]`(`data.py:65`), 열 `version` = 입력 지문(`data.py:43,110`). 저장 때 `shape_record.version`(`session.py:538`) | 화면 + `session.save` | 구멍·치수·조건이 바뀌면 값이 바뀜. 변경 요청은 `check_base`가 기준·선택·대상을 검사(`chat.py:867-902`) | `GET /api/session`의 `geom_version`·`restore_check` | M5, M6, M7 |

### 2.4 선택 대상

| 후보 | 저장 위치 | 소유 주체 | 갱신 규칙 | 다른 화면이 읽나 | 불일치 |
|---|---|---|---|---|---|
| Studio 지점 | `studio_flux.json`의 지점 `selection{result_id, parts[]}`(`studio_flux.py:71-`) | `StudioSession.save_point`(`studio_chat.py:1109`) | 결과·부품 ID를 구조의 영역 ID(예 `pipe.fluid`)·장면 부품과 대조해 없으면 거절(`:1113-1138`). 복원은 값을 돌려줄 뿐 화면이 적용(`:1153-1179`) | Studio 화면 | M8 |
| phys3d | 세션 `state.view.sel_ref`(CAD 면 참조 또는 `hole.N.wall`)·`sel_stable`(`app_js.py:283`). 서버 판정 `restore_check.selection`(`session.py:550-587`). 요청의 `req.target`·`target_geo{d,x,y}`(`app_js.py:257`, `chat.py:842-902`) | 화면 + 서버 | 선택과 요청 대상이 다르면 거절(`chat.py:877`), 구멍 번호·좌표가 요청 뒤 바뀌면 거절(`chat.py:897-900`) | `GET /api/session` | M8 |
| 구 프로젝트 저장 | manifest `selection`(부품 ID 목록, `project.py:62,235`) | `scene_chat` | 저장 때 명세 부품과 대조 | 부르는 화면 없음(Studio·phys3d) | M15 |
| FAB | 선택 개념 없음(보드 항목은 결과 참조) | - | - | - | - |

### 2.5 계산 조건

| 후보 | 저장 위치 | 소유 주체 | 갱신 규칙 | 다른 화면이 읽나 | 불일치 |
|---|---|---|---|---|---|
| Studio | `WorldSpec.conditions`(`id,value,unit,status`, 예 `cond.load`·`cond.youngs_modulus`, `studio_chat.py:838-840`)와 결과 기록 `calc.inputs`(`:702-703`). 구조 입력의 출처 `input_sources`는 version에서 제외(`structure/spec.py:83`) | `_run_structure` | 조건 수정 = 새 version(보존). 계산은 양 끝 단순 지지·집중하중 하나의 보 처짐만 | Studio·FAB | M9 |
| phys3d | `state.params{beam,heat}`·`sources`·`holes`·`features`·`fem.saved{cad_version, conditions}`(`app_js.py:282-283`). 결과 산출물에는 `conditions`·`cond_sha`·`condition_set`(`fem_store.py:167,195-205`) | 화면 + 서버 | 서버가 현재 입력과 결과 조건을 `_same_cond`로 대조해 다른 조건의 결과를 현재 결과로 저장하지 못하게 함(`session.py:174,219-220`). 풀이기 입력 목록 `_SOLVER_INPUTS`(`:590`) | `GET /api/session` | M9 |

### 2.6 실행 ID

| 후보 | 형식·저장 | 소유 주체 | 갱신 규칙 | 다른 화면이 읽나 |
|---|---|---|---|---|
| 서비스 실행 | `run-<12자리>`(`runs.py:21`, `api.py:27`), `<CONT_RUN_DIR>/run-….json`, `record_sha256`(`runs.py:42`) | `service.api.execute`, `fab/store.record_run`(`store.py:278-292`) | 한 번 쓰면 고치지 않음, 같은 ID 덮어쓰기 거절(`runs.py:57-`) | Studio·phys3d는 쓰지도 읽지도 않음 |
| phys3d 결과 | 결과 포인터의 `run_id` = sha256([result_id, 본문 해시, 계산 시각, produced, recomputed_from, role])[:20](`fem_store.py:196`). FEM은 시각·pid 기반(`:160`). 파일 `results/<run_id>.json`(`:65-75`) | `session.record_result`(`session.py:139`) | 같은 결과를 다시 저장하면 ID 유지, 재계산은 새 `run_id`(`fem_store.py:183-` 머리말) | 세션 `result_refs`·`GET /api/session` |
| phys3d 실행정보 | `ex-<20자리>`(`run_info.py:49`), `runs/ex/`, 세션 `state.runs`(`:166`), `parent_run_id`로 해석→수정→계산→내보내기 연결 | `server._note_runs`(`server.py:85`) | 서버가 만들고 화면은 ID 목록만 보냄 | 세션 복원 |
| 계산 기록 | `X-Exec-Id`·`X-Request-Id` 헤더와 서버 시작 식별자(`runlog.py:15-32`, `server.py:125`), `runs/compute.jsonl` | `runlog.record`(계산기 입구) | 복원이 계산을 부르지 않는지 세는 용도 | `GET /api/compute_log`(`server.py:133`) |
| Studio 작업 | `job-<12자리>`·`request_id`(`studio_jobs.py:214,224`), `studio_jobs.json`(`:30`) | `StudioJobs` | 서버 재시작 시 끝나지 않은 작업은 '중단됨'(`:179`) | Studio |
| 형상 작업 | `uuid[:12]`(`phys3d/jobs.py:17`) | phys3d `JobStore` | 메모리 | phys3d |

### 2.7 결과 참조

| 후보 | 형식 | 소유 주체 | 갱신 규칙 | 다른 화면이 읽나 | 불일치 |
|---|---|---|---|---|---|
| Studio 결과 | `str-/scn-/img-NNN-<sha12>` + `version`(정수) + `parent` + `root` + `sha256`(`studio_chat.py:704-714,927-931`). 상태 `ok/missing/…`(`:944`) | `StudioSession` | 새 version은 추가만, 최신 따라가기 없음 | `/api/result/<id>`, FAB, Physics 시안의 열기 패널(`serve_studio.py:510` `/physics?result=`) | M11 |
| `WorldSpec.results` | `ResultRef{id, version(64자리 sha256), kind, target, phenomenon, binding, generator, world_version}`(`world/spec.py:111`) | 계약만 있음 | Studio는 `with_result`·`stale_results`를 호출하지 않음(호출처 없음). 결과는 `calc` | - | M4 |
| phys3d 결과 포인터 | `POINTER_KEYS`(`fem_store.py:28`): `run_id, result_id(16자리), sha256, bytes, cad_version, kind, role, produced, recomputed_from, calculated_at, headline …`. 세션 `result_refs{current,current_prior,prev,compare}`(`session.py:119,191-224`), 계산 응답의 `result_ref`(`server.py:144,265`) | 서버가 만들고 세션이 포인터만 담음 | 서버가 산출물을 다시 읽어 해시·종류·조건 검증 후에만 저장(`session.py:191-224`) | `GET /api/session`(`restore_check.results`) | M10 |
| STEP 산출물 | `step-<해시 앞 20자>`, `step_refs`(`step_store.py:20,57`, `session.py:243-281`) | `step_store` | 같은 바이트는 같은 ID | 세션 | - |
| 자료 장부 | `art-<16자리>`(종류·sha256·부모·프로젝트의 해시, `ledger.py:56`), `CONT_LEDGER_DIR` | `service.ledger` | 쓰면 고치지 않음 | Studio·phys3d는 부르지 않음 | M15 |
| FAB 보드 항목 | `{item_id:"fb-…", kind:"result"|"asset", ref_id, pinned_version(정수|None), title, added_at}`(`board.py:145`). `ref_id` 형식 `^[A-Za-z0-9._-]{1,80}$`(`:31`) | `Board`(`expected_revision` 낙관 잠금 `:121-131`) | 새 version은 사용자가 명시적으로 바꿔야 함(`repin` `:170`) | 해석은 Studio 결과만(`board_view.py:79-95`, `open_url` `:52-63`은 `str-/scn-/img-`만) | M12 |

### 2.8 산출물 해시

| 후보 | 무엇의 해시인가 | 어디에 | 불일치 |
|---|---|---|---|
| Studio 결과 | 정규화한 결과 본문(구조는 `{schema,project,target_id,spec,world,calc,view}`)의 sha256. ID 끝 12자리와 기록 `sha256`(`studio_chat.py:679-680,704`). 읽을 때 파일과 대조(`:600-614`) | 결과 파일·턴 기록 | 같은 이름 `sha256`이 대상마다 다름 |
| phys3d 산출물 | 포인터 `sha256` = 산출물 파일 바이트(`fem_store.py:204`), `payload_sha256` = 결과 본문(`:197`), `cond_sha`(`:167`). 읽을 때 불일치면 `hash_mismatch`(`:211-230`) | `results/<run_id>.json`, 세션 포인터 | 위 둘과 FAB의 정수 version이 서로 대응하지 않음(M12) |
| phys3d 세션 | `session_sha256` = 세션 파일 바이트(`session.py:114-116,516`) | 저장 응답·`restore_check` | 매 저장마다 바뀜(정상) |
| 구 프로젝트 저장 | manifest `body_sha256`(`project.py:286-`) | `scene_chat` 전용 | M15 |
| FAB | 보드 본문 sha256(`board.py:46`). **항목에는 해시가 없다** | `fab_board.json` | 고정이 정수 version에만 의존 |

## 3. 불일치·중복 지점

| # | 내용 | 근거 | 영향 |
|---|---|---|---|
| M1 | phys3d에 프로젝트 ID 필드가 없어 Physics 세션이 어느 Studio 프로젝트의 것인지 알 수 없다 | `session.py:75-116` | ⑤ FAB 배치, ⑥ 재개 |
| M2 | "세션"의 단위가 다르다: phys3d = 작업 파일 하나(프로젝트 밖), Studio = 프로젝트. `chat.py:868`은 "프로젝트(세션)"으로 혼용한다 | `session.py:59-72`, `studio_chat.py:262` | 용어를 통일하지 않으면 어댑터가 서로 다른 ID를 같은 칸에 넣는다 |
| M3 | 저장 루트가 서로 다르고 서로를 가리키지 않는다: Studio `--root`, `CONT_PHYS3D_DATA`(기본 홈 아래), `CONT_RUN_DIR`, `CONT_LEDGER_DIR`. phys3d 서버는 "기존 Studio 서버·프로젝트·저장소를 쓰지 않는다"고 선언한다 | `phys3d/server.py:1`, `session.py:59-62` | 읽기 어댑터는 직접 파일/HTTP 둘 중 하나를 골라야 한다(결정 D3) |
| M4 | `WorldSpec.results`·`with_result`·`stale_results`·`revise`가 Studio에서 쓰이지 않는다. 결과는 구조 기록 안의 `calc`에 있고 `parent_version`은 `replace`로 직접 쓴다 | 호출처 없음(전체 검색), `studio_chat.py:790,840` | 계약상의 "결과 참조"가 실제 데이터에 없다 |
| M5 | 대상 종류가 다르다: Studio = 컵·관·보(+장면), phys3d = 보·**구멍 있는 판**(열·FEM). 구멍 판이 Studio 대상으로 없다 | `studio_structure.py:23`, `view/phys3d/cad.py` | ③ 불가(D1) |
| M6 | 대상 ID가 다르다: `target.beam.001`(프로젝트 안 번호) vs 상수 `beam.review`·`plate.review` | `spec.py:251`, `data.py:65,110` | 같은 대상 연결이 ID로 불가 |
| M7 | **같은 치수·같은 지지의 보라도 `BeamSpec.version`이 다르다**(실행 확인: 길이 400·폭 20·깊이 30·하중 1000N 중앙, Studio 쪽 `load.center`·`illustrative`, phys3d 쪽 `load.main`·`user_input`) → 값이 서로 다름. 또 `CadModel.version`(12자리)은 `StructureRef`가 요구하는 64자리가 아니다 | `structure/spec.py:81`, `studio_chat.py:745`, `data.py:60-65`, `world/spec.py:38-48` | 해시 비교로 "같은 대상"을 판정할 수 없다 |
| M8 | 선택 ID가 다르다: 영역 ID(`pipe.fluid`, `beam.body`) vs 위치 번호 기반 `hole.N.wall`(구멍을 지우면 번호가 밀린다). `hole.N.wall`은 `WorldSpec.ID_RE`를 통과한다(`spec.py:18`) | `chat.py:842-847` | 번호만으로 이어 붙이면 틀린 구멍을 가리킬 수 있다. 좌표(`target_geo`) 대조가 유일한 안전장치 |
| M9 | 조건 이름이 다르다: `load_n`·`load_at`·`youngs_modulus_mpa`(LLM 요청) vs `cond.load`·`cond.youngs_modulus`(WorldSpec) vs `load_n`·`load_at`·`e_mpa`(phys3d). 단위(mm·N·MPa)는 같다 | `studio_chat.py:814,838`, `data.py:56` | 매핑표가 필요하다 |
| M10 | `run_id`가 동음이의다: 서비스 실행(`run-…`), phys3d 결과(해시 20자리), `ex-…`, 계산 기록(`exec_id`), Studio 작업(`job-…`) | §2.6 | 칸에 이름만 같아 보이면 혼동된다 |
| M11 | Studio 결과 열기 주소 `/physics?result=…`는 Studio 서버 안의 시안 화면(`physics_page`, 기능 "연결 전")으로 간다. phys3d는 `?session=`만 받는다 | `serve_studio.py:67,102,510`, `app_js.py:458`, `docs/product_switcher.md` | "Studio에서 Physics로 같은 대상 열기"가 현재는 phys3d를 열지 않는다(D2) |
| M12 | FAB 보드는 Studio 결과만 해석하고(`sess.result`), 고정은 정수 version, 항목에 해시가 없다 | `serve_studio.py:293,305`, `board_view.py:79-95` | phys3d 결과를 담을 수 없다 |
| M13 | 전환 틀이 프로젝트·세션·대상을 운반하지 않는다 | `switcher.py:46-64`, `serve_studio.py:67` | 화면을 오가면 맥락이 사라진다 |
| M14 | `WorldSpec.revise`와 직접 `replace`가 중복이다(기능은 같다) | `spec.py:226`, `studio_chat.py:790` | 경미 |
| M15 | 자료 장부·프로젝트 저장·실행 저장은 두 화면의 저장 경로가 아니다(구 장면 대화·FAB 고르기·서비스 API만 사용). "정본 저장소"처럼 읽히는 문서가 있어도 연결의 출발점으로 삼으면 안 된다 | 호출처 검색 | 설계에서 제외(재사용은 각 어댑터에서 판단) |

## 4. 읽기 어댑터 설계 (구현 금지, 문서)

### 4.1 원칙

1. **새 상태 파일·저장소를 만들지 않는다.** 연결 정보는 소유자의 기존 기록에 선택 필드로만 더한다: phys3d 세션 `state`, Studio 구조 기록 `body`·지점, FAB 보드 항목.
2. **참조만 담는다.** ID·해시·개정만 담고 치수·계산 수치는 복사하지 않는다(값은 소유자의 정본에서 읽는다).
3. **쓰기는 소유자만 한다.** phys3d 세션은 phys3d, Studio 구조는 `StudioSession`, 보드는 `Board`. 어댑터는 읽고, 쓰기는 소유자의 기존 쓰기 경로를 사용자 동작 때만 호출한다.
4. **전환 불변.** 읽기 어댑터는 모형 호출·계산·CAD 재생성·대상 복제·파일 쓰기를 하지 않는다. 계산은 사용자가 계산·편집 동작을 했을 때만 한다(`ARCHITECTURE.md` 공개 UI 절).
5. **기존 ID·해시는 바뀌지 않는다.** `link` 같은 새 필드는 `result_id`·`run_id`·`cond_sha`·`geom_version`·`WorldSpec.version`·구조 `version`의 계산 입력에 들어가지 않는다. `worldspec@1`·`cont.phys3d.session/0.1` 문자열은 바꾸지 않는다(바꾸면 기존 world 해시가 달라지고 `load`가 옛 파일을 거절한다 `session.py:506-507`, `world/spec.py:17,206`).
6. **읽기에 실패하면 실패를 그대로 보여 준다.** `missing·hash_mismatch·unreadable·unsupported_schema`(`fem_store.read`의 상태, `fem_store.py:211-230`)를 대체 결과 없이 표시한다.
7. **독립 사용을 깨지 않는다.** 연결 필드가 없으면 "연결 없음(독립 세션)"이고 기존 동작이 그대로다(`ARCHITECTURE.md` Studio·Physics 작업 공간 관계 1항).

공통 읽기 도구(한 곳): `view/phys3d/ref_reader.py`(신규 파일 하나, 상태 없음). 기존 `session.load`·`session.read_state`·`fem_store.read`를 호출하는 함수만 담는다. 백엔드 둘: 같은 호스트 직접 파일 읽기(`CONT_PHYS3D_DATA`)와 HTTP(`GET /api/session`, 기준 주소 `CONT_API_BASE`). 선택은 결정 D3.

### 4.2 `link` 필드 형식 (A1~A3·A6·A7 공통, 참조만)

phys3d 세션 `state.link`(선택, 없을 수 있음). 현재 값 형식은 제안이며 구현 전에 대표·검토자가 확정한다.

```
state.link = {
  "v": 1,
  "project_id": "prj-001",                                   # Studio Workspace 프로젝트 ID (정규식 ^prj-\d{3,}$)
  "studio_result": {"id": "str-001-<sha12>", "version": 2, "sha256": "<64자리>"},   # 열 때의 Studio 결과 기록(참조)
  "world": {"id": "world.beam.001", "version": "<64자리>", "target_id": "target.beam.001"},
  "geom_at_open": "<12자리>",                                # 열 때의 phys3d geom_version(chat.geom_version)
  "selection": {"region": "hole.2.wall", "geo": {"d": 8.0, "x": 30.0, "y": 20.0}}   # 선택(없을 수 있음)
}
```

### 4.3 어댑터별 설계

각 어댑터의 칸: 읽는 쪽 / 쓰는 쪽 / 기존 정본 / 새 필드 / 호환성 시험 / 변경 파일 / 예상 충돌 / 구현 순서(§7의 단위).

#### A1. 프로젝트·대상 연결 참조를 phys3d 세션에 담기 (②의 전제)

- 읽는 쪽: phys3d 복원, `ref_reader`(Studio·FAB가 사용). 쓰는 쪽: phys3d 화면의 저장(`POST /api/session`). 열 때 URL 질의(`project`, `result`)로 받은 값을 화면이 `state.link`에 실어 보내고, 서버는 형식만 검사한다.
- 기존 정본: 프로젝트 ID = Studio `Workspace`(`studio_workspace.py:23`), 대상·개정 = Studio 결과 기록과 `world`(`studio_chat.py:704-714`). phys3d는 정본을 복사하지 않고 참조만 담는다.
- 새 필드: `state.link`(§4.2). 세션 `schema` 문자열·`new_id`·revision 규칙·`MAX_BYTES`는 그대로.
- 호환성 시험:
  1. `link` 없는 기존 세션 파일(보존 번들 포함)을 `load` 전후 파일 해시가 같고 `restore_check`가 같다(읽기는 쓰지 않는다).
  2. 같은 입력에서 `link` 유무와 무관하게 `result_id`·`run_id`·`sha256`·`cond_sha`·`geom_version`·`shape_record`가 같다.
  3. `link` 저장→`load` 왕복 동일, 서버가 형식(프로젝트 정규식, 64자리 해시, `ID_RE`)을 위반하면 400.
  4. 두 창 충돌(409)·`SessionConflict`·`known_base` 재구성 동작이 그대로.
  5. `link`가 있어도 복원이 모형·계산을 부르지 않는다(`runlog` 증가 0).
- 변경 파일(예상): `view/phys3d/session.py`(검증 함수 한 개, `save`에서 호출), `view/phys3d/app_js.py`(저장 상태 객체에 한 항목, 복원 `rsOwn`에 한 줄, URL 질의 읽기), 신규 시험.
- 예상 충돌: `app_js.py`의 `saveNow` 상태 객체(`:282`)와 `rsOwn`·초기화(`:458`) — 실행정보 작업이 이미 같은 줄을 건드린 이력이 있다(`docs/execution_ledger.yaml`의 `run_info_handoff.integration_conflicts`). `session.py`의 `save`에서 `run_info.merge_for_save`와 `_validate_*` 호출 줄 인접(`:90-92`). 서버(`server.py`)는 변경 없음.
- 확인 필요(미확인): 화면 쪽 `rsOwn`이 `state`의 모르는 키를 무시하는지(저장은 `state` 전체를 그대로 쓰므로 서버는 보존함).

#### A2. Studio 대상 → Physics 열기 시드 (①→②)

- 읽는 쪽: Physics 화면. 쓰는 쪽: 없음(Studio 기록은 읽기만). 사용자가 Physics에서 저장하면 A1이 `link`를 쓴다.
- 기존 정본: Studio 구조 결과 파일(`studio_chat.py:600-614 _structure_body`), `world.conditions`.
- 새 필드: 저장되지 않는 응답 `cont.link.seed/1`: `{supported, reason, kind, params, holes, features, link}`. Studio 서버 읽기 전용 `GET /api/result/<id>/physics_seed?project=`(제안 경로). 순수 변환(구조 명세 → phys3d 입력)이다.
  - 보: `length·width·depth`, 하중 위치·크기 → `params.beam{length,width,depth,load_at,load_n}`. 탄성계수는 `cond.youngs_modulus`가 있을 때만 `e_mpa`로 넘기고 출처 상태(`status`)를 `sources`에 유지, 없으면 비워 둔다(임의 값을 채우지 않는다).
  - 구멍 판: 대상이 생긴 뒤(D1).
  - 컵·관·장면·이미지: `supported:false` + 이유. Physics 열기 단추는 이유와 함께 비활성.
- 호환성 시험: 같은 기록이면 같은 JSON(결정적); 호출 전후 `structures/`·`results/`·`runs/compute.jsonl`·모형 호출 수 불변; 다른 프로젝트의 결과·없는 ID는 404(다른 프로젝트로 대신 열지 않음); 기존 `/api/result/<id>` 응답 키 불변; `link` 없는 Physics 시작 경로 불변.
- 변경 파일(예상): `dialogue/serve_studio.py`(읽기 경로 하나), `dialogue/studio_chat.py` 또는 순수 함수 모듈 한 개(`dialogue/studio_link.py`, 신규), `view/phys3d/app_js.py`(시드 적용: 입력만 채움, 계산 호출 없음), `view/phys3d/page.py`.
- 예상 충돌: `app_js.py` 시작 경로(`:458`). **미확인**: 새 세션에서 `setKind`가 곧바로 `/api/beam`(계산)을 부르는지 — 부르면 "열기만으로 재계산 없음"을 지키려면 시드 열기 경로에서 결과 없음(`inputs_only`와 같은 상태) 표시가 필요하다. 구현 전에 실행으로 확인한다.

#### A3. 선택 구멍 참조 (③)

- 읽는 쪽: Studio(A4의 표시), phys3d 복원. 쓰는 쪽: phys3d 저장.
- 기존 정본: phys3d `view.sel_ref`·`hole.N.wall`·`target_geo`, 검증은 `restore_check.selection`(`session.py:550-587`)과 `chat.check_base`(`chat.py:867-902`).
- 새 필드: `link.selection{region, geo}`(§4.2)만. **구멍 ID 체계를 새로 만들지 않는다**(구멍 ID를 형상 해시에 넣으면 `geom_version`·`cad.version`이 바뀐다). 안전장치는 지금과 같은 번호+좌표 대조이며, 번호가 밀린 경우 자동으로 다른 구멍에 이어 붙이지 않고 "바뀜/사라짐"으로 표시한다.
- 호환성 시험: 구멍 삭제로 번호가 밀린 세션에서 좌표 불일치 → 표시만, 자동 재매핑 없음; 선택 없는 세션 불변; `check_base`의 거절 이유(`target_selection_mismatch`·`target_missing`·`target_changed`) 불변.
- 변경 파일: A1과 같음(별도 파일 없음). 충돌도 A1과 동일.

#### A4. Studio로 돌아와 변경된 대상 확인 (④)

- 읽는 쪽: Studio 서버(`ref_reader`). 쓰는 쪽: (읽기 표시 단계) 없음. (가져오기 단계) `StudioSession`의 기존 구조 저장 경로(`_store_structure`)만, 사용자가 "Physics 변경 가져오기"를 눌렀을 때.
- 기존 정본: 변경의 정본은 phys3d 세션(`state.holes`·`params`·`features`, `saved_version`), Studio 대상의 정본은 Studio 구조 기록.
- 표시 단계(읽기만): `GET /api/result/<id>/physics_link` → `link`가 가리키는 세션을 읽어 `{session_status(ok/없음/읽을 수 없음), revision, session_sha256, geom_changed(link.geom_at_open ≠ 세션 저장본 geom_version), selection_status, results_status, validity}`. 계산·모형 호출 0.
- 가져오기 단계(쓰기, 사용자 동작): 새 구조 version(`parent`=원래 결과, `change_note`="Physics 세션 … rev N에서 가져옴"). 동시 수정은 기존 `StaleVersion`/`expect_latest` 규칙으로 거절(`studio_chat.py:86,517`, `ARCHITECTURE.md` 7항). 새 필드: 구조 기록 `body.link`(원천 세션 ID·revision·`geom_version`, 선택). 새 기록에만 있고 기존 기록의 ID·해시는 바뀌지 않는다.
- 호환성 시험: 표시 단계에서 `structures/` 파일·`studio_chat.json` 불변; 가져오기 전 이전 version 보존·`parent` 연결·`world.parent_version`; 같은 상태에서 두 번 누르면 새 version을 또 만들지 않음(`add_scene_version`과 같은 동일 내용 규칙); 세션 없음/해시 불일치/형상 버전 불일치 표시; phys3d `compute_log` 증가 0.
- 변경 파일(예상): `dialogue/serve_studio.py`(읽기 경로·가져오기 경로), `dialogue/studio_chat.py`(가져오기 메서드 하나), `dialogue/studio_link.py`(매핑), `view/phys3d/ref_reader.py`.
- 예상 충돌: `studio_chat.py` `_store_structure` 호출부(`:675`) 주변과 `serve_studio.py` 쓰기 경로 구역. phys3d 쪽 충돌 없음(읽기만).
- 전제: 구멍 판 대상이 Studio에 있어야 구멍 변경을 가져올 수 있다(D1). 보는 지금도 가능하나 phys3d 보는 Studio 보와 `version`이 다르므로(M7) "같은 대상" 판정은 `link.world.target_id`+`link.studio_result`로 하고 해시 직접 비교를 쓰지 않는다. 입력(치수·하중) 매핑으로 새 `BeamSpec`을 만들 때 `load.center`·`dimension_status` 규칙은 Studio 쪽 정의를 따른다.

#### A5. phys3d 결과 → 결과 참조 형식 (⑤의 기반)

- 읽는 쪽: FAB(A6), Studio 카드(A4). 쓰는 쪽: phys3d 서버 `record_result`(변경 없음).
- 기존 정본: `fem_store` 포인터(`POINTER_KEYS`, `fem_store.py:28`)와 `results/<run_id>.json`. **새 형식을 만들지 않고 포인터를 그대로 "결과 참조"로 정의한다**: `(source:"phys3d", session_id, run_id, result_id, sha256, kind, role, cad_version, calculated_at)`.
- `ResultRef`로의 대응(정의만, 1단계에서는 `WorldSpec.results`에 쓰지 않는다): `id = run_id`, `version = sha256`(64자리 → `ResultRef` 형식 충족, `spec.py:111-135`), `kind = "computed"`, `generator = "phys3d:<solver.method>"`, `binding = "id_checked"`, `world_version` = 가져오기 후 Studio `world.version`. 현상이 `WorldSpec.PHENOMENA`(열 전달·유동·굽힘)에 없는 FEM 판 인장은 현상 종류 확장이 필요하다(1단계 범위 밖, 미결).
- 새 필드: 없음. 새 함수 하나: `ref_reader.read_pointer(run_id, sha256) -> status`(`fem_store.read`를 그대로 호출).
- 호환성 시험: `run_id`(20자리)·`result_id`(16자리)·`sha256`(64자리) 형식; 해시가 다르면 `hash_mismatch`; 파일이 없으면 `missing`; 재계산이 새 `run_id`를 만들어도 고정 참조는 원래 `run_id`·`sha256`을 유지; 읽기 전후 `results/` 불변.
- 변경 파일: `ref_reader.py`(A1과 공유). 예상 충돌: 없음(신규).

#### A6. FAB 보드에 phys3d 결과 참조 배치 (⑤)

- 읽는 쪽: `board_view.view`. 쓰는 쪽: Studio 서버의 `POST /api/fab/board`(op `add`)→`Board.add`만.
- 기존 정본: `Board`(`board.py`), `ref_id` 형식 `^[A-Za-z0-9._-]{1,80}$`(`:31`), `version`은 정수 또는 None(`:134-137`).
- 항목 형식: `kind:"result"`(기존 값 유지), `ref_id = "p3d-" + run_id`(24자, 형식 통과, 기존 접두사 `img-·scn-·str-`와 겹치지 않음), `pinned_version = None`, 선택 필드 `pin{source:"phys3d", session_id, run_id, result_id, sha256, kind, cad_version, calculated_at}`와 `link{project_id, target_id, world_version}`. 새 보드 스키마를 만들지 않는다(`schema:1` 유지, 본문 해시는 새 키까지 포함해 다시 계산됨).
- 담기 절차: 서버가 `ref_reader`로 (1) 세션을 읽고 (2) 그 `run_id`가 세션 `result_refs`에 있고 (3) `read_pointer`가 `ok`이고 (4) `sha256`이 일치할 때만 `add`. 같은 `(kind, ref_id)` 중복 거절·`expected_revision` 충돌(409)은 그대로. 담는 순간의 참조를 고정하고 자동으로 최신을 따라가지 않는다(`ARCHITECTURE.md` 5항).
- 보기: `p3d-` 항목은 `state` = 읽기 상태(`ok/missing/hash_mismatch/…`), `newer = None`(명시적 새 version 선택은 후속), `open_url` = Physics 주소(`products.yaml`·`CONT_API_BASE`)의 `?session=<session_id>`. 고정한 결과가 그 세션의 현재 결과가 아니면 "고정한 결과는 이 세션의 현재 결과가 아닙니다(산출물은 읽을 수 있음)"로 알린다(phys3d는 세션의 `result_refs` 역할 결과만 연다, `session.py:119`). 유효성(현재 형상·조건의 결과인가)은 서버 판정 `restore_check.validity`를 읽어서 표시하고 새로 판정하지 않는다(`session.py:720`).
- 호환성 시험: 기존 Studio 결과 add·remove·move·repin 회귀(`tests/test_fab_board.py`); phys3d 항목의 add 성공·해시 불일치 거절·세션에 없는 `run_id` 거절·중복 거절·409; 보드 파일 해시 검증이 새 키 포함 보드를 읽음; 옛 보드 파일(새 키 없음)이 그대로 열림; `p3d-` 항목이 phys3d 재계산 뒤에도 원래 `run_id`·`sha256` 유지.
- 변경 파일(예상): `fab/board.py`(`add`에 선택 인자 한 개 또는 `add_ref` 메서드), `fab/board_view.py`(`view`·`open_url` 분기), `dialogue/serve_studio.py`(`add` 분기 `:290-296`), `view/phys3d/ref_reader.py`.
- 예상 충돌: `serve_studio.py` FAB 보드 경로(`:278-315`)와 `board_view.view`. 옛 코드가 새 항목을 읽으면 `sess.result`가 없어 "missing"으로 표시한다(데이터는 보존됨). 롤백 시 오해 소지가 있어 알림 필요.

#### A7. 저장 후 재개 (⑥)

- 읽는 쪽: Studio `resume`. 쓰는 쪽: Studio `save_point`(지점은 추가만 하는 기존 규칙 유지).
- 기존 정본: `FluxPoints`(`studio_flux.py`), 지점 `{id, subject, conditions, result_heads, selection, camera, playback_t, …}`(`:71-`).
- 새 필드(선택, 새 지점에만): `physics{session_id, revision, session_sha256, geom_version}`, `fab{board_revision}`. 옛 지점은 키가 없다.
- 재개 동작: 기존 대화 복원 + `restore.physics`(세션이 그 뒤 revision이 올랐는지, 열기 링크 `?session=`)와 `restore.fab`(보드 revision 변화) 안내. 자동으로 최신으로 바꾸지 않는다(`ARCHITECTURE.md` 6항: 당시 버전 표시). Physics는 자체 `restoreSession`으로 복원하며 계산을 부르지 않는다(복원 단계 1~5에서 계산 0, `docs/physics_viewer.md`).
- 호환성 시험: 기존 지점 시험 회귀; 새 키 없는 지점 `resume`; 지점 뒤 세션이 revision+1이 되면 "그 뒤 바뀜" 표시와 자동 교체 없음; 서버 재시작 뒤 동일; `session_sha256` 불일치 표시.
- 변경 파일(예상): `dialogue/studio_flux.py`(`add` 키워드 인자), `dialogue/studio_chat.py`(`save_point`·`resume`), `dialogue/serve_studio.py`(지점 경로).
- 예상 충돌: `studio_chat.py` `save_point` 시그니처(`:1109`) — A4와 같은 파일이므로 순서 조정.

#### A8. 화면 전환 맥락 운반

- 읽는 쪽: 각 화면의 URL 질의. 쓰는 쪽: `with_switcher`(링크 생성, 상태 없음).
- 기존 정본: Studio·FAB `?project=`(`serve_studio.py:77,507`, `board_view.py:21`), phys3d `?session=`(`app_js.py:458`), 주소 `config/products.yaml`.
- 새 필드: 없음. 질의 `project`(Physics는 A1에서 읽음), `result`(A2), `session`(Studio·FAB 쪽 링크). 규칙: 질의는 참조만 담고, 없는 값은 오류로 보이며 다른 프로젝트로 대신 열지 않는다(`studio_workspace.py:92-96`).
- 호환성 시험: 질의 없는 전환은 지금과 같다(`tests/test_switcher.py` 회귀); 전환만으로 `structures/`·`results/`·`compute.jsonl`·작업 기록 불변; 변조된 프로젝트 ID는 오류.
- 변경 파일(예상): `view/switcher.py`(맥락 인자는 선택, 기본 동작 불변), `dialogue/serve_studio.py`(NAV 생성부). 모든 화면이 쓰는 함수이므로 영향 범위가 넓다 — 기본값 불변 시험을 먼저 붙인다.

#### A9. 전환 불변 보장 (모든 어댑터 공통 시험)

- 시험 한 벌: 모형 공급자가 호출되면 실패하는 테스트 모드 공급자를 쓰고, ①~⑥ 순서 전후로 `structures/`·`results/`·`runs/compute.jsonl` 줄 수·`runs/ex/`·`artifacts/step/`·`sessions/*.json` 해시·`fab_board.json`(읽기 단계에서만)을 비교한다. 쓰기가 허용된 단계(Physics 저장, 가져오기, 담기, 지점 저장)에서만 해당 파일이 늘어난다.
- 완료 보고에는 테스트 모드 시험과 실제 모델·실제 화면 확인을 구분해 적는다.

## 5. 완료 조건 ①~⑥와 어댑터

| 단계 | 지금 가능한가 | 필요한 것 |
|---|---|---|
| ① Studio에서 작업 선택 | 컵·관·보 구조와 장면은 선택(결과 카드)·지점 저장 가능. **구멍 판은 불가**(M5) | D1 |
| ② Physics에서 같은 대상 열기 | **불가.** `/physics?result=`는 Studio 서버 안 시안 화면(M11). phys3d는 프로젝트·대상을 모른다(M1) | A1, A2, A8, D2 |
| ③ 선택 구멍 수정 | phys3d 안에서는 가능(`hole.N.wall`, 서버 기준 검사). Studio 대상과 연결되지 않음 | A1, A3, D1 |
| ④ Studio로 돌아와 변경된 대상 확인 | **불가**(Studio는 phys3d를 읽지 않음, M3) | A4, D3 |
| ⑤ FAB에 결과 참조 배치 | **불가.** 보드는 Studio 결과만 해석(M12) | A5, A6 |
| ⑥ 저장 후 재개 | 각각 따로는 가능(Studio 지점, phys3d `?session=` 복원, 보드 revision). 세 개를 한 번에 잇는 참조 없음 | A7 |

## 6. 결정이 필요한 것

- **D1. 구멍 판을 Studio 대상으로 둘 방법.** 현재 `cont.structure`는 컵·관·보뿐이다. 선택지: (a) `cont.structure`에 판(치수·구멍) 종류를 추가하되 형상 정본은 phys3d `CadModel`(치수·구멍·연산)으로 하고 `StructureRef.version`은 같은 정규 입력의 64자리 sha256을 새 속성으로 계산, (b) `StructureRef.kind`에 `cadmodel` 추가(주의: `worldspec@1`을 읽는 옛 코드는 새 값을 거절하므로 롤백이 막히고, `SCHEMA` 문자열을 바꾸면 모든 기존 `world.version` 해시가 바뀌므로 바꾸지 않는다), (c) 첫 연결을 보 대상으로 ①~⑥ 배선을 먼저 닫고 구멍 단위는 D1 확정 뒤. **이 문서의 권고: (c)로 시작하고 구멍 판은 (a) 계열로 결정**한다. 구조 계약을 바꾸면 `ARCHITECTURE.md`·`config/authority.yaml`을 코드보다 먼저 고친다(`CLAUDE.md` 2항). 어느 쪽이든 ③은 구멍 판 대상이 생기기 전에는 완료 조건으로 닫을 수 없다.
- **D2. Physics의 자리.** phys3d는 독립 서버(`CONT_API_BASE`로 주소 분리, `server.py:1`)이고 Studio 서버의 `/physics`는 시안이다. 권고: 지금은 합치지 않고 URL 질의로 맥락을 운반한다(A8). Studio의 "Physics에서 열기"를 phys3d 주소로 바꾸는 시점은 대표 결정.
- **D3. 서버 사이 읽기 방식.** 같은 호스트에서 데이터 폴더를 직접 읽거나, `GET /api/session`(이미 있음)으로 HTTP 읽기. 결과 산출물을 읽는 HTTP 경로는 지금 없다(신규 읽기 경로 한 개 필요). 공개 배포(별개 구현 전 항목)는 HTTP가 전제다. 권고: `ref_reader` 한 곳에 백엔드 둘, 첫 단위는 직접 읽기만.

## 7. 구현 단위 목록 (작은 순서, 각 단위 = 가지 하나)

| 단위 | 내용 | 어댑터 | 건드리는 파일(예상) | 선행 | 시험 근거 |
|---|---|---|---|---|---|
| U1 | phys3d 세션 `link` 필드(읽기·형식 검사·왕복), 기존 ID·해시 불변 시험 | A1 | `session.py`, `app_js.py`(최소), 시험 | 없음 | §4.3 A1 시험 |
| U2 | `ref_reader`(직접 읽기) + 결과 참조 읽기 `read_pointer` | A5 | 신규 `ref_reader.py`, 시험 | 없음(U1과 병행 가능) | A5 시험 |
| U3 | 전환 맥락 운반(링크 질의만, 기본 동작 불변) | A8 | `switcher.py`, `serve_studio.py` | 없음 | A8 시험 |
| U4 | FAB 보드 phys3d 참조 항목(담기·보기) | A6 | `board.py`, `board_view.py`, `serve_studio.py` | U1, U2 | A6 시험 |
| U5 | Studio 시드(보) + Physics 시드 적용(계산 없이) | A2 | `serve_studio.py`, `studio_link.py`, `app_js.py` | U1, U3 | A2 시험, 미확인 항목 실행 확인 |
| U6 | Studio 변경 확인(읽기 표시) | A4 표시 | `serve_studio.py`, `ref_reader.py` | U1, U2 | A4 표시 시험 |
| U7 | Physics 변경 가져오기(새 구조 version, 쓰기) | A4 가져오기 | `studio_chat.py`, `serve_studio.py` | U6 | A4 가져오기 시험 |
| U8 | 지점에 Physics·FAB 참조 | A7 | `studio_flux.py`, `studio_chat.py` | U1, U4 | A7 시험 |
| U9 | 구멍 판 대상(D1 확정 뒤) + 선택 구멍 참조 | A3, A2, A4 확장 | `structure/`, `world/`, `studio_structure.py`, 문서 먼저 | D1 | A3 시험 |
| U10 | 통합 시험 ①~⑥(보 먼저, 구멍은 U9 뒤) + 전환 불변 | A9 | 시험 | U1~U8 | A9 |

**권장 첫 단위: U1**(그리고 파일이 겹치지 않는 U2를 병행). 이유: ① phys3d 한 곳만 바꾸고 Studio·FAB를 건드리지 않는다, ② "기존 세션 ID·해시 불변"을 시험으로 바로 증명할 수 있다, ③ 이후 모든 어댑터(A2~A7)가 읽는 필드의 전제다, ④ 가장 충돌이 큰 `app_js.py` 변경은 최소 두 군데(저장 상태 한 항목, 복원 한 줄)로 한정한다.

## 8. 아직 모르는 것(미확인)

- 새 phys3d 세션에서 `setKind('beam')`이 곧바로 `/api/beam`(계산)을 부르는지. A2의 "열기만으로 재계산 없음"을 지키는 방법이 달라진다.
- 화면이 `state`의 모르는 키(`link`)를 다룰 때의 전체 경로(`rsOwn` 등). 서버 저장은 `state`를 그대로 쓰므로 보존된다.
- Studio 구조 기록 `body`에 키를 더했을 때 `_structure_body`·`_recovered`(`studio_chat.py:600,956`)의 호환.
- Studio 프로젝트의 이름 변경·삭제 경로(찾지 못함).
- Windows에서의 보드 잠금(`board.py` 머리말에 미검증 표시) 등 플랫폼 차이, 공개 배포의 CORS·인증(별개, 구현 전).
- 실제 모델·화면에서의 동작: 이 문서는 코드 읽기와 M7 한 건의 실행만 했고 화면·모델 확인은 하지 않았다.

## 9. 확인 방법 (재현)

- M7: 저장소 루트에서 `PYTHONPATH=src python3 -`로 `cont.structure.BeamSpec`을 두 가지 방식(Studio 쪽: 하중 ID `load.center`·`dimension_status="illustrative"`, phys3d 쪽: `data.beam_payload`가 만드는 `load.main`·`user_input`)으로 같은 치수에 만들어 `.version`을 비교한다. 이 개정에서 서로 다르고, `data.beam_payload(...)["version"]`은 phys3d `BeamSpec.version[:12]`와 같다. 모형 호출·파일 쓰기 없음.
- 호출처 검색: `grep -rn "service.project\|save_project\|open_project" src`, `grep -rn "with_result\|ResultRef\|stale_results\|\.revise(" src`.
- 정적 검사: `python -m cont.devplan --root .`, `pytest tests/test_devplan.py tests/test_docs_status.py tests/test_control_tower.py`.
