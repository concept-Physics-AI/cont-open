# 모형 목록과 실제 함수 매핑

> 상태: 보조

<!-- 생성 파일: 직접 수정 금지. 원본: docs/model_readiness.yaml, config/models/taxonomy.yaml, config/models/capabilities/*.yaml, 그 파일이 가리키는 기존 설정(config/physics/heat_stack.yaml 등). 생성 명령: python tools/gen_model_map.py (확인: --check) -->

기준 커밋 59b3f24의 코드를 대조한 결과이고, 분류·능력 참조(6장)와 2026-12-01 정정은 커밋 501762cc9b14의 코드를 대조했다. **손으로 쓰는 정본은 [model_readiness.yaml](model_readiness.yaml)(역할별 상태), 분류, 능력 선언, 그 선언이 가리키는 기존 설정, 생성기(`tools/gen_model_map.py`)의 고정 문장이고, 이 문서 전체가 생성물이다.** `python tools/gen_model_map.py`가 이 문서 하나만 통째로 덮어쓰며(다른 파일은 쓰지 않는다) 손으로 고치지 않는다. 작업별 실행·증거 상태의 단일 기록은 [execution_ledger.yaml](execution_ledger.yaml), 작업의 정의는 [integration_jobs.yaml](integration_jobs.yaml)이다.

**읽는 법.** 코드·공급자·실제 실행·품질 평가·화면은 서로 다른 상태다. '설정에 있음'은 설치·실행이 아니고, '코드 있음'은 학습·정확도 검증이 아니며, 단위 시험 통과는 대표 인수가 아니다. `(없음)`·`(제안)`이 붙은 함수명은 제안 API이고 구현이 아니다. 증거 SHA는 두 가지를 나눠 적는다: `evidence_sha_code`(그 코드·시험이 있는 커밋)와 `evidence_sha_real_run`(실제 모델·브라우저로 실행한 커밋). 이전 실제 실행 SHA를 새 코드의 증거로 쓰지 않는다.

## 1. 역할별 상태 (코드·공급자·실제 실행·품질 평가·화면)

| 역할 | 종류 | 코드 | 공급자 | 실제 실행 | 품질 평가 | 화면 |
|---|---|---|---|---|---|---|
| LLM_CHAT | 기반 AI 모델(외부 가중치 gpt-oss:20b, 자체 학습 없음) | 있음: 공급자 어댑터와 문맥 조립 | 연결: ollama_local(gpt-oss:20b) 설정과 실제 호출 기록 | 실행함: 개발 PC U4 인수(8f7fbf6)에서 인사·후속 대화 | 미실행: 전문 품질 평가 없음(studio_eval은 형식·거절 점검) | Studio 대화에 연결(U1~U4) |
| LLM_PLAN | 전문 기능 함수(LLM 공유) + 코드 검증 | 있음: Plan 검증·순차 실행기, 체결 도구 묶음 | LLM_CHAT과 같은 공급자를 쓴다 | 미실행: Studio에서 실제 모델로 계획을 짠 기록 없음 | 없음 | 체결 대화(fastening_chat)에만 연결. Studio에는 미연결 |
| VLM_INPUT | 기반 AI 모델(설정만 있음: qwen3-vl:8b) | 인터페이스만 있음: cont_models.vlm.base의 VisionProvider·ImageInput·VisionResponse(Protocol). 이를 구현한 공급자와 이미지를 모델에 넘기는 호출 경로는 src에 없다(llm.Message는 문자열만) | 설정만: ollama_vision=qwen3-vl:8b. 개발 PC 설치 목록(2026-11-29 ollama list)에는 qwen3-vl:8b-instruct만 있어 설정명과 설치명이 다르다. 호출한 기록 없음 | 미실행 | 미실행 | 없음 |
| IMAGE_CREATE | 기반 AI 모델(외부 가중치 SDXL base 1.0, 자체 학습 없음) | 있음: Generator 어댑터·요청 계약(참조·마스크·대상·스타일 필드)·ConT 스타일 최소판(generation/style.py: 식별자 기록+텍스트 규칙을 프롬프트로 적용, 개념 설명 이미지 전용) | 연결: sdxl(diffusers) 설정. 기본값은 fake | 실행함: 8f7fbf6 SDXL 1024·30단계(U4 인수), 4dae2cc 스타일 전후 18장, 59b3f24 별도 포트 검토본에서 구간별 시간 3회 | 사람이 본 한계를 기록함(docs/style_timing_20261129.md): 톤·배경·시점 일관성은 좋아졌고 관 수축·보 처짐 같은 현상 충실도는 좋아지지 않음. 자동 평가 없음 | Studio 이미지 생성에 연결(U1~U4) |
| IMAGE_EDIT | 기반 AI 모델(편집 지원 모델 미정) + 코드 검증 | 계약만: ImageRequest(mode=edit, references, mask)와 거절 검사. 편집 실행 코드 없음 | 없음: 편집을 지원하는 공급자가 없다(capabilities에 edit 없음) | 미실행 | 미실행 | 없음 |
| SCENE_SPEC | 전문 기능 함수 + 전용 엔진(별도 모형 없음) | 있음: 본딩 ObjectSpec·타임라인·3D/4D 뷰어 | 해당 없음(LLM 명세 생성은 본딩 템플릿 안에서만) | 실행함: 개발 PC U3·U4 인수의 장면 회전·재생 | 없음: 범용 대상 평가 없음 | Studio·Physics 공통 뷰어에 연결(본딩만) |
| KNOWLEDGE_RETRIEVAL | 전문 기능 함수(미구현) + 임베딩 모델(미정) | 없음: 검색·임베딩·재순위 코드 없음 | 없음 | 미실행 | 미실행 | 없음 |
| PINN_HEAT | 연구모형(PINN) + 물리 계산기(유한차분 기준) | 있음: 1D·2D 열 PINN 연구 코드, 문지기, 기준 유한차분 | 해당 없음 | 해당 없음: 일반 경로는 학습하지 않는다. 연구용 research_train은 단위 시험에서만 실행. 메모리에 올렸다는 사실은 제품 정확도 검증이 아니다 | 없음: 실측 검증 없음(증거 수준 E0/E1) | Physics 열 비교 화면·서비스 팩 heat_pinn에 연결(학습은 연결 안 됨) |
| PINN_STRUCTURE | 물리 계산기(축대칭 FEM) — 구조 PINN은 코드 없음 | 부분: 축대칭 FEM만 이 역할의 기준 계산이다. 구조 PINN 없음. 단순 지지보 처짐 해석식(structure.beam)과 구멍 판 FEM(structure.plate_hole_fem)은 별도 능력으로 존재하며 이 역할의 증거가 아니다 | 해당 없음 | 실행함: FEM 단위 시험(체결 계산) | 미실행: 실측 검증은 체결 범위 밖 미확인 | 체결 화면에만 연결 |
| PINN_VIBRATION | 물리 계산기(미구현) / 연구모형(미구현) | 없음: 진동 해석·PINN 코드 없음. cont.signal은 CSV 입력과 푸리에 변환 신호 분석(signal.analysis)이며 구조 동역학 풀이기가 아니므로 진동 해석 지원의 증거가 아니다 | 해당 없음 | 미실행 | 미실행 | 없음 |
| PINN_FLOW | 물리 계산기(미구현) / 연구모형(미구현) | 없음: 유동 해석·PINN 코드 없음. WorldSpec의 fluid_flow는 현상 이름 선언이며 유동 해석기의 증거가 아니다 | 해당 없음 | 미실행 | 미실행 | 없음 |
| INVERSE_OPERATOR | 물리 연산자 + 연구모형(열 역문제 PINN) | 부분: 열 Biot 수 역산(최소제곱·PINN, 합성 관측, inverse.heat_biot_research). 체결 늘어남→체결력·마찰 역산(fastening.estimate)은 체결 한정이며 일반 역문제 지원이 아니다 | 해당 없음 | 실행함: 합성 관측 단위 시험 | 미실행: 실측 관측 검증 없음 | 없음 |
| RESIDUAL_OPERATOR | 물리 연산자(부분) | 부분: PhysicsAnswer에 Residual 구조, 열 PINN 잔차. 종류·단위별 분리 연산자는 없음 | 해당 없음 | 실행함: 열 PINN 단위 시험 | 미실행 | 없음 |

## 2. 역할별 실제 함수와 입출력

| 역할 | 실제 함수·파일 | 입력 | 출력 | 호출하는 모델·엔진 | 미지원 | 실패 처리 | 코드 SHA | 실제 실행 SHA |
|---|---|---|---|---|---|---|---|---|
| LLM_CHAT | `cont_models.llm.get_provider / Provider.complete (src/cont_models/llm)`<br>`cont.dialogue.context.build_messages`<br>`cont.dialogue.studio_chat.StudioSession.say` | llm.Message(role, content: str)만 받는다. 이미지·파일 입력 없음 | llm.LLMResponse(text, provider, model, usage) | config/models/llm/providers.yaml의 공급자(기본 ollama_local) | 이미지 입력, 도구 호출 형식 강제, 장기 검색 문맥(현재는 분기 체인+ContextLimits) | 공급자 오류는 턴 실패로 기록하고 기존 결과를 보존(StudioSession). 시간초과·취소는 작업(job) 상태로 표시 | 762ef9a, 8f7fbf6 | 8f7fbf6 |
| LLM_PLAN | `cont.dialogue.plan.parse / validate / Executor.execute`<br>`cont.dialogue.plan_tools.fastening_tools`<br>`cont.dialogue.plan_store` | Plan(steps: Step(id, tool, args, after)) JSON, 허용 도구 Tool 표 | Run(steps별 StepState, 결과, 취소·시간초과) | 코드 검증 + LLM 제안(공급자는 LLM_CHAT과 공유) | Studio 이미지·장면·계산 도구, 오래된 선택 거절 정책의 Studio 적용 | 없는 도구·순환·미해결 의존은 실행 전에 거절(PlanError). 단계 실패 시 이후 단계 중단·기록 | 3353372 | 없음 |
| VLM_INPUT | (없음) 제안: understand_asset()<br>`cont.signal.csvio — CSV 입력 파서만 있음(VLM 아님)` | (제안) 원본 파일 sha256, 페이지·영역, 요청 필드. 현재 계약 없음 | (제안) 값·단위·원본 위치·확정/불명 상태. 현재 계약 없음 | (제안) VLM + OCR + 파서. 현재 호출 없음 | 사진·도면·표 이해 전체 | (제안) 읽지 못한 값은 불명으로 두고 계산에 넘기지 않는다 | e5f1625 | 없음 |
| IMAGE_CREATE | `cont_models.generation.get_generator / Generator.generate`<br>`cont_models.generation.base.ImageRequest·ImageRef·ImageMask·ensure_supported·request_record`<br>`cont.objspec.image.image_prompt / generate_image` | ImageRequest(prompt, width, height, seed, steps, negative_prompt, mode, references, mask, target, style) | ImageResult(png, model, weights, seed, real, params) + record()에 sha256 | diffusers SDXL(실제) / fake(시험용 가짜, real=False) | mode=reference·edit, mask(모든 공급자가 거절), 참조 기반 스타일, 계산 결과·구조 표현(렌더러 몫이라 거절) | 잘못된 요청은 GenerationError, 미지원 능력은 UnsupportedRequest(모델 적재 전), 취소는 GenerationCancelled | 8f7fbf6, 47c9a1b | 8f7fbf6, 4dae2cc, 59b3f24 |
| IMAGE_EDIT | `cont_models.generation.base.ensure_supported(미지원 거절)`<br>(없음) 제안: edit_image() | ImageRequest(mode='edit', references=(ImageRef(role='subject'),), mask=ImageMask(sha256|rect), prompt) | (제안) 새 이미지 + 부모 hash + 변경 영역 비교. 현재 ImageResult만 | (미정) 공급자 능력표를 먼저 만든 뒤 선택 | 편집 전체. fake·sdxl은 요청 시 명확히 거절 | UnsupportedRequest로 거절하고 원본 결과를 건드리지 않는다. 조용히 새로 생성하지 않는다 | 4ce389a, 47c9a1b | 없음 |
| SCENE_SPEC | `cont.objspec.spec.ObjectSpec / templates`<br>`cont.objspec.select.select·edit_selection`<br>`cont.objspec.scene.Timeline`<br>`cont.view.scene4d.scene4d` | ObjectSpec(parts, stages, 재료·치수) JSON | scene_data JSON, scene4d HTML, 장면 version(U4) | 코드 템플릿·자체 WebGL 뷰어(cont.view.scene4d, 외부 3D 라이브러리 없음). 생성형 3D 모델 아님 | 본딩 외 대상(보는 별도 구조 3D 뷰어 cont.view.structure_view3d 경로), 임의 CAD 형상. WorldSpec은 컵·관·보 구조 계약으로 구현돼 있다(cont.world.spec). 이 장면 경로에는 아직 연결되지 않았다. WorldSpec의 현상 이름(heat_transfer·fluid_flow·bending)은 선언일 뿐이며 fluid_flow가 있다는 사실은 유동 해석기의 설치·실행 증거가 아니다 | 알 수 없는 부품·단계는 ObjectSpecError/SelectionError로 거절 | 762ef9a, 8f7fbf6 | 8f7fbf6 |
| KNOWLEDGE_RETRIEVAL | (없음) 제안: retrieve_evidence() | (제안) 질문, 허용 문서 범위, 프로젝트 ID | (제안) 근거 문서·구간·인용 | (미정) | 전체 | (제안) 근거가 없으면 없다고 답하고 지어내지 않는다 | e5f1625 | 없음 |
| PINN_HEAT | `cont.learn.heat1d.train / predict / teacher_field`<br>`cont.learn.heat2d`<br>`cont.learn.gate.query`<br>`cont.learn.pack.HeatPinnPack.solve (일반 경로, 학습 없음)`<br>`cont.learn.pack.research_train (연구용, 사람이 직접 호출)`<br>`cont.packs.heat.fd (기준 유한차분)` | {points:[[x,t],...] ≤20, alpha?, profile?} (heat_pinn 팩) | PhysicsAnswer(quantities, method, basis, evidence_level, validation) | 올려 둔 PINN이 있고 학습 범위 안이면 PINN, 아니면 유한차분(물리 선생) | 일반 형상·경계, 열원, 2D 서비스 팩, 학습된 가중치 저장·불러오기. 기준 풀이로 적층 1D 열(heat.stack_1d, cont.packs.heat.stack, 범위는 config/physics/heat_stack.yaml)이 코드와 시험에 있으나 src 안에서 쓰는 곳이 없어 이 팩과 제품 경로에 연결되어 있지 않다 | 범위 밖은 값을 내지 않거나 물리 선생으로 되돌림. 일반 호출은 학습하지 않는다(이번 변경, tests/test_heat_pinn_pack.py) | f578820, 4ce389a | 없음 |
| PINN_STRUCTURE | `cont.fem.axisym.solve / edge_pressure`<br>`cont.packs.fastening.*` | (축대칭) 격자 r,z, 영률, 푸아송비, 절점력 | Solution(변위·응력, von Mises) | 유한요소(학습 없음) | 구조 PINN. 일반 3D 구조(보·구멍 판·STEP FEM은 capabilities의 별도 능력이며 지원 범위가 좁다) | 입력 형상 오류는 ValueError | 6218f17 | 없음 |
| PINN_VIBRATION | (없음) 제안: 단일 자유도 기준해 | (제안) 질량·강성·감쇠·외력·초기값 | (제안) 변위·속도·가속도·응답 | (제안) 해석해→수치적분 | 전체 | (제안) 지원 밖 조건은 거절 | e5f1625 | 없음 |
| PINN_FLOW | (없음) 제안: 단순 관·채널 기준해 | (제안) 통로·점성·밀도·유입 조건 | (제안) 속도·압력·유량 | (제안) 해석해 | 전체(난류·다상은 범위 밖) | (제안) 가정 위반 거절 | e5f1625 | 없음 |
| INVERSE_OPERATOR | `cont.learn.inverse_heat.least_squares_bi / train / answer`<br>`cont.learn.gate` | InverseSetup(관측 위치·시각·값, bounds) | Fitted·PhysicsAnswer(추정 Bi, 적합도) | 최소제곱(기준) + PINN(연구) | 열 외 물리, 일반 관측 정렬, 일반 공분산·식별 한계 보고(체결 역산은 제한된 식별 상태 표시만 있음) | 범위 밖·데이터 누락은 ValueError | 56d78ec | 없음 |
| RESIDUAL_OPERATOR | `cont.answer.Residual / PhysicsAnswer`<br>`cont.learn.heat1d (잔차 손실)` | (현재) 열 1D 문제의 장·방정식. 일반 입력 계약 없음 | Residual(종류, 값, 단위) | 자동미분 잔차(학습 아님) | 구조·유동·진동·관측 잔차 분리 | 입력 오류 거절 | fe87f04, 9ec23eb | 없음 |

## 3. 제안 API와 구현 API

| 제안 함수(정리용) | 구현 여부 | 가까운 기존 함수 |
|---|---|---|
| respond() | 구현(이름만 다름) | `StudioSession.say` |
| build_context() | 부분 | `dialogue.context.build_messages`(최근 대화 체인, 검색 없음) |
| plan_task() | 부분 | `dialogue.plan.parse/validate/Executor`(체결 대화만) |
| understand_asset() | 인터페이스만(구현 없음) | `cont_models.vlm.base.VisionProvider.describe`(Protocol만 있고 구현한 공급자는 없음. LLM `Message`는 문자열만 받음) |
| resolve_selection() | 부분 | `objspec.select.select/select_region`(본딩 ObjectSpec 부품만) |
| retrieve_evidence() | 없음 | — |
| compose_style() | 구현(텍스트 규칙 기반, 식별자 기록 포함) | `generation.style.compose_style/apply_style`, `config/models/generation/styles.yaml` |
| generate_image() | 구현 | `generation.get_generator(...).generate(ImageRequest)` |
| edit_image() | 계약만(실행 없음) | `ImageRequest(mode='edit')` + `ensure_supported` 거절 |
| build_chart() | 부분 | `fab.signal_views`·`view`의 SVG 그래프(검증된 값만) |
| build_scene_spec() | 부분 | `objspec.templates`(본딩 템플릿) |
| edit_geometry() | 부분 | `objspec.select.edit_selection`(치수 편집만) |
| build_timeline() | 구현(본딩) | `objspec.scene.Timeline`, `view.scene4d` |
| generate_video() | 없음 | — |
| check_consistency() | 없음 | — |
| validate_artifact() | 부분 | `answer.PhysicsAnswer` 검증 필드, `dialogue.studio_eval` |

## 4. 이미지 요청 계약의 현재 한계

- `mode='edit'`은 원본(role=subject) 한 장만 받는다. 원본+스타일 참조를 함께 받으려면 공급자가 그 능력을 선언해야 하며, 지금은 그런 공급자가 없어 확장하지 않았다.
- 마스크: 정규화 사각형은 원본 좌상단 기준 [0,1], 마스크 이미지는 원본과 같은 픽셀 크기여야 하고 크기·회전이 다르면 거절한다(흰색=변경, 검정=보존). 해시 형식·바이트 일치를 검사한다.
- `style` 필드는 식별자 기록이다. 실제 스타일 적용은 `apply_style`이 프롬프트·부정 프롬프트로 바꿀 때만 일어나며 참조 이미지 기반 스타일은 없다.

## 5. 아직 하지 않은 것 (순서대로)

1. 비전 이해(VLM 구현 공급자와 호출 경로: 인터페이스 `cont_models.vlm.base`는 있으나 구현이 없다). 설정의 `qwen3-vl:8b`는 개발 PC에 설치된 `qwen3-vl:8b-instruct`와 이름이 다르다.
2. 참조·부분 편집 공급자 선정과 연결(후보·용량·라이선스는 docs/style_timing_20261129.md).
3. 구조 표현·계산 결과 표현 렌더러 연결(생성 이미지의 외형을 계산 근거로 쓰지 않는다).
4. WorldSpec 버전 확장과 읽기 어댑터(WorldSpec `worldspec@1`은 있으나 단위·좌표·시간·재료·관측 계약과 현상별 풀이기 지원 검사는 아직). WorldSpec의 현상 이름(fluid_flow 등)은 선언이며 풀이기 증거가 아니다.
5. 일관성 검사, 지식 검색, 구조·유동·진동 기준 문제, 생성 영상.

## 6. 분류·능력 참조 (정의와 선언만)

분류와 능력은 [config/models/taxonomy.yaml](../config/models/taxonomy.yaml), [config/models/capabilities/](../config/models/capabilities/README.md)에 있다. 이 장은 거기서 생성한 목록이며 구현·설치·검증 상태가 아니다. 설치는 실행 환경 조회, 검증은 [실행 원장](execution_ledger.yaml)이 정본이다. 이 장의 어느 열도 실행 통과 증거가 아니다.

- 분류 건수(구현 실적 아님): 87건(PHY 33 + MATH 26 + GEN 12 + NUM 8 + OBS 8). **분류·검토 항목 수이며 모형 개수도 구현 개수도 아니다.** 산식: 번호 있는 모형군 71(=물리 33+수학 26+생성 12), 첨부 수치해법 8을 더해 79, 이번 검토에서 구체화한 관측·검증 8을 더해 87.
- 능력 선언 건수(구현·실행 실적 아님): 고유 능력 19개. 같은 능력이 여러 분류를 참조해도 한 번만 센다. 분류 참조 60건은 (능력, 분류) 쌍의 수이므로 능력 수로 더하지 않는다.
- 선언이 참조하는 분류 건수: 25/87. 이 수는 분류·선언 건수이며 구현됨·지원됨·실행 확인 건수가 아니다. 참조됨은 구현됨·검증됨이 아니다.

### 6.1 능력별 분류 참조와 src 호출 현황

| 능력 | 제목 | 분류 참조 | 코드 모듈 | 지원 한계값(설정 파일에서 읽음) | src 호출 현황 |
|---|---|---|---|---|---|
| fastening.joint_vdi2230 | 볼트 조인트 체결력·눌림·응력(VDI 2230 식 + 축대칭 FEM) | PHY-03, PHY-05, MATH-01 | `cont.packs.fastening.pack` | — | 예: `src/cont/dialogue/fastening_chat.py`, `src/cont/fab/previews.py`(전수 아님) |
| fastening.estimate | 볼트 늘어남 관측에서 체결력·마찰계수 역산(체결 한정) | MATH-15, MATH-17, MATH-26, OBS-03, OBS-05, PHY-33 | `cont.packs.fastening.estimate` | — | 예: `src/cont/fab/previews.py`, `src/cont/packs/fastening/pack.py`(전수 아님) |
| machining.turning | 선삭의 절삭력·동력·이론 표면 거칠기(키엔츨레 식) | PHY-05, MATH-01 | `cont.packs.machining.kienzle` | — | 예: `src/cont/packs/machining/pack.py`(전수 아님) |
| signal.analysis | 신호 스펙트럼·스펙트로그램·분포 요약(신호 분석) | MATH-25, OBS-04 | `cont.signal.analysis` | — | 예: `src/cont/fab/signal_views.py`, `src/cont/fab/own_signal.py`(전수 아님) |
| diagnosis.equipment | 설비 공통 이상진단(정상 기준선 대비 이탈 검출과 점검 후보) | MATH-13, MATH-25 | `cont.packs.diagnosis.pack` | — | 예: `src/cont/view/diagnosis_demo.py`, `src/cont/packs/diagnosis/demo.py`(전수 아님) |
| geometry.cad_plate_beam | 치수 기반 CAD 최소 경로(판·보 솔리드, 구멍·형상 편집, 표시 메시, STEP 내보내기) | MATH-24, GEN-02 | `cont.view.phys3d.cad` | — | 예: `src/cont/view/phys3d/session.py`, `src/cont/view/phys3d/cadjob.py`(전수 아님) |
| geometry.shape_spec | 치수에서 부품·조립체 명세와 화면용 메시 생성 | MATH-24, GEN-02 | `cont.shape.spec` | — | 예: `src/cont/objspec/templates.py`, `src/cont/view/viewer3d.py`(전수 아님) |
| generation.image | 텍스트에서 이미지 생성(공급자 어댑터 경유) | GEN-06, GEN-07 | `cont_models.generation.base` | — | 예: `src/cont/dialogue/studio_chat.py`, `src/cont/objspec/image.py`(전수 아님) |
| vlm.image_understanding | 이미지 읽기 모형 인터페이스(VisionProvider) | GEN-01, OBS-01 | `cont_models.vlm.base` | — | 예: `src/cont_models/vlm/__init__.py`(전수 아님) |
| llm.chat | 대화·계획 문장 생성(LLM 공급자 어댑터 경유) | GEN-01 | `cont_models.llm.base` | — | 예: `src/cont/dialogue/context.py`, `src/cont/view/phys3d/chat.py`(전수 아님) |
| heat.plate_2d | 2차원 직사각형 판의 비정상 열전도(유한차분) | PHY-10, MATH-03, NUM-01, NUM-03, NUM-04 | `cont.packs.heat.fd` | — | 예: `src/cont/view/phys3d/data.py`, `src/cont/packs/heat/pack.py`(전수 아님) |
| heat.slab_1d | 1차원 단일 판(슬래브)의 비정상 열전도와 해석해 기준 문제 | PHY-10, MATH-03, NUM-01, NUM-03, NUM-04 | `cont.packs.heat.fd` | — | 예: `src/cont/packs/heat/pack.py`, `src/cont/learn/heat1d.py`(전수 아님) |
| heat.stack_1d | 1차원 적층 열응답 기준 풀이(층별 물성·계면 열저항) | PHY-10, MATH-03, NUM-01, NUM-03, NUM-04 | `cont.packs.heat.stack` | `config/physics/heat_stack.yaml`: 최대 8층, 한계값 8종(값은 설정 파일이 정본) | src 안에서 쓰는 파일 없음(제품 경로 미연결) |
| heat.pinn_research | 1차원 열 PINN 연구 코드와 서비스 팩 heat_pinn(학습 모형 + 문지기, 일반 호출은 학습하지 않음) | GEN-08, PHY-10, MATH-03 | `cont.learn.pack` | — | 예: `src/cont/view/physics_heat.py`(전수 아님) |
| inverse.heat_biot_research | 열 Biot 수 역산(최소제곱 기준 + 연구용 PINN, 합성 관측) | MATH-15, MATH-17, GEN-08, PHY-10 | `cont.learn.inverse_heat` | — | src 안에서 쓰는 파일 없음(제품 경로 미연결) |
| structure.beam | 단순 지지보 집중하중 처짐(오일러-베르누이 해석식) | PHY-03, MATH-03 | `cont.structure.calc` | — | 예: `src/cont/view/phys3d/data.py`, `src/cont/dialogue/studio_chat.py`(전수 아님) |
| structure.plate_hole_fem | 구멍 판 선형 탄성 정적 FEM(3D 사면체) | PHY-03, MATH-03, MATH-07, NUM-01 | `cont.view.phys3d.femplate` | — | 예: `src/cont/view/phys3d/fem_conditions.py`, `src/cont/view/phys3d/chat.py`(전수 아님) |
| structure.step_fem | STEP 솔리드 선형 탄성 정적 FEM | PHY-03, MATH-03, MATH-07, NUM-01 | `cont.view.phys3d.fem` | — | src 안에서 쓰는 파일 없음(제품 경로 미연결) |
| structure.axisym_fem | 축대칭 선형 탄성 유한요소 | PHY-03, MATH-03, MATH-07, NUM-01 | `cont.fem.axisym` | — | 예: `src/cont/packs/fastening/field.py`(전수 아님) |

### 6.2 역할별 분류·능력 참조

| 역할 | 분류 참조 | 능력 참조 |
|---|---|---|
| LLM_CHAT | GEN-01 | llm.chat |
| LLM_PLAN | GEN-01 | llm.chat |
| VLM_INPUT | GEN-01, OBS-01 | vlm.image_understanding |
| IMAGE_CREATE | GEN-06, GEN-07 | generation.image |
| IMAGE_EDIT | GEN-06 | generation.image |
| SCENE_SPEC | MATH-24, GEN-02 | geometry.shape_spec, geometry.cad_plate_beam |
| KNOWLEDGE_RETRIEVAL | 없음 | 없음 |
| PINN_HEAT | GEN-08, PHY-10, MATH-03 | heat.pinn_research, heat.slab_1d, heat.stack_1d |
| PINN_STRUCTURE | PHY-03, GEN-08 | structure.axisym_fem |
| PINN_VIBRATION | PHY-07, GEN-08 | 없음 |
| PINN_FLOW | PHY-11, GEN-08 | 없음 |
| INVERSE_OPERATOR | MATH-15, MATH-17, OBS-05 | inverse.heat_biot_research, fastening.estimate |
| RESIDUAL_OPERATOR | OBS-07, GEN-08 | 없음 |
