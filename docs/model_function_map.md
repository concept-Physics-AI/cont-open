# 모형 목록과 실제 함수 매핑

> 상태: 보조

기준 커밋 59b3f24의 코드를 대조한 결과다. **정본 데이터는 [model_readiness.yaml](model_readiness.yaml)** 이고 이 표는 `python tools/gen_model_map.py`로 거기서 만든 요약이다(손으로 고치지 않는다). 작업별 실행·증거 상태의 단일 기록은 [execution_ledger.yaml](execution_ledger.yaml), 작업의 정의는 [integration_jobs.yaml](integration_jobs.yaml)이다.

**읽는 법.** 코드·공급자·실제 실행·품질 평가·화면은 서로 다른 상태다. '설정에 있음'은 설치·실행이 아니고, '코드 있음'은 학습·정확도 검증이 아니며, 단위 시험 통과는 대표 인수가 아니다. `(없음)`·`(제안)`이 붙은 함수명은 제안 API이고 구현이 아니다. 증거 SHA는 두 가지를 나눠 적는다: `evidence_sha_code`(그 코드·시험이 있는 커밋)와 `evidence_sha_real_run`(실제 모델·브라우저로 실행한 커밋). 이전 실제 실행 SHA를 새 코드의 증거로 쓰지 않는다.

## 1. 역할별 상태 (코드·공급자·실제 실행·품질 평가·화면)

| 역할 | 종류 | 코드 | 공급자 | 실제 실행 | 품질 평가 | 화면 |
|---|---|---|---|---|---|---|
| LLM_CHAT | 기반 AI 모델(외부 가중치 gpt-oss:20b, 자체 학습 없음) | 있음: 공급자 어댑터와 문맥 조립 | 연결: ollama_local(gpt-oss:20b). 현재 운영 선택·실행 위치는 docs/release_record.yaml 참조 | 실행함: 개발 PC U4 인수(8f7fbf6)에서 인사·후속 대화; 공개 자체 모델 다중 턴·재로그인 문맥 유지(02f59c0) 제출 근거 추가. 독립 재실행 아님 | 미실행: 전문 품질 평가 없음(studio_eval은 형식·거절 점검) | Studio 대화에 연결(U1~U4); 공개 앞단 Studio 연결 보고. 전체 메뉴·품질·대표 인수와 구분 |
| LLM_PLAN | 전문 기능 함수(LLM 공유) + 코드 검증 | 있음: Plan 검증·순차 실행기, 체결 도구 묶음 | LLM_CHAT과 같은 공급자를 쓴다 | 미실행: Studio에서 실제 모델로 계획을 짠 기록 없음 | 없음 | 체결 대화(fastening_chat)에만 연결. Studio에는 미연결 |
| VLM_INPUT | 기반 AI 모델(설정만 있음: qwen3-vl:8b) | 없음: 이미지를 모델에 넘기는 코드 경로가 없다(Message는 문자열만) | 설정만: ollama_vision=qwen3-vl:8b. 개발 PC 설치 목록(2026-11-29 ollama list)에는 qwen3-vl:8b-instruct만 있어 설정명과 설치명이 다르다. 호출한 기록 없음 | 미실행 | 미실행 | 없음 |
| IMAGE_CREATE | 기반 AI 모델(외부 가중치 SDXL base 1.0, 자체 학습 없음) | 있음: Generator 어댑터·요청 계약(참조·마스크·대상·스타일 필드)·ConT 스타일 최소판(generation/style.py: 식별자 기록+텍스트 규칙을 프롬프트로 적용, 개념 설명 이미지 전용) | 연결: diffusers SDXL 및 공개 sdxl_remote(노트북). 저장소 시험 기본값 fake와 운영 설정을 구분 | 실행함: 8f7fbf6 SDXL 1024·30단계(U4 인수), 4dae2cc 스타일 전후 18장, 59b3f24 별도 포트 검토본에서 구간별 시간 3회; 공개 Studio 1장 생성·저장·동일 바이트 재열기(서비스 2e2a578 + 앞단 5e4c872). 두 SHA 조합의 제출 근거이며 244d2e7 신규 실행 아님 | 사람이 본 한계를 기록함(docs/style_timing_20261129.md): 톤·배경·시점 일관성은 좋아졌고 관 수축·보 처짐 같은 현상 충실도는 좋아지지 않음. 자동 평가 없음 | Studio 이미지 생성에 연결(U1~U4); 공개 Studio 생성·저장 읽기 보고. 이미지 편집·본딩 구조 일관성 인수는 별도 |
| IMAGE_EDIT | 기반 AI 모델(편집 지원 모델 미정) + 코드 검증 | 계약만: ImageRequest(mode=edit, references, mask)와 거절 검사. 편집 실행 코드 없음 | 없음: 편집을 지원하는 공급자가 없다(capabilities에 edit 없음) | 미실행 | 미실행 | 없음 |
| SCENE_SPEC | 전문 기능 함수 + 전용 엔진(별도 모형 없음) | 있음: 본딩 ObjectSpec·타임라인·3D/4D 뷰어 | 해당 없음(LLM 명세 생성은 본딩 템플릿 안에서만) | 실행함: 개발 PC U3·U4 인수의 장면 회전·재생 | 없음: 범용 대상 평가 없음 | Studio·Physics 공통 뷰어에 연결(본딩만) |
| KNOWLEDGE_RETRIEVAL | 전문 기능 함수(미구현) + 임베딩 모델(미정) | 없음: 검색·임베딩·재순위 코드 없음 | 없음 | 미실행 | 미실행 | 없음 |
| PINN_HEAT | 연구모형(PINN) + 물리 계산기(유한차분 기준) | 있음: 1D·2D 열 PINN 연구 코드, 문지기, 기준 유한차분 | 해당 없음 | 해당 없음: 일반 경로는 학습하지 않는다. 연구용 research_train은 단위 시험에서만 실행. 메모리에 올렸다는 사실은 제품 정확도 검증이 아니다 | 없음: 실측 검증 없음(증거 수준 E0/E1) | Physics 열 비교 화면·서비스 팩 heat_pinn에 연결(학습은 연결 안 됨) |
| PINN_STRUCTURE | 물리 계산기(축대칭 FEM) — 구조 PINN은 코드 없음 | 부분: 축대칭 FEM만 있음. 구조 PINN 없음 | 해당 없음 | 실행함: FEM 단위 시험(체결 계산) | 미실행: 실측 검증은 체결 범위 밖 미확인 | 체결 화면에만 연결 |
| PINN_VIBRATION | 물리 계산기(미구현) / 연구모형(미구현) | 없음: 진동 해석·PINN 코드 없음(signal은 CSV 입력) | 해당 없음 | 미실행 | 미실행 | 없음 |
| PINN_FLOW | 물리 계산기(미구현) / 연구모형(미구현) | 없음: 유동 해석·PINN 코드 없음 | 해당 없음 | 미실행 | 미실행 | 없음 |
| INVERSE_OPERATOR | 물리 연산자 + 연구모형(열 역문제 PINN) | 부분: 열 Biot 수 역산(최소제곱·PINN) | 해당 없음 | 실행함: 합성 관측 단위 시험 | 미실행: 실측 관측 검증 없음 | 없음 |
| RESIDUAL_OPERATOR | 물리 연산자(부분) | 부분: PhysicsAnswer에 Residual 구조, 열 PINN 잔차. 종류·단위별 분리 연산자는 없음 | 해당 없음 | 실행함: 열 PINN 단위 시험 | 미실행 | 없음 |

## 2. 역할별 실제 함수와 입출력

| 역할 | 실제 함수·파일 | 입력 | 출력 | 호출하는 모델·엔진 | 미지원 | 실패 처리 | 코드 SHA | 실제 실행 SHA |
|---|---|---|---|---|---|---|---|---|
| LLM_CHAT | `cont_models.llm.get_provider / Provider.complete (src/cont_models/llm)`<br>`cont.dialogue.context.build_messages`<br>`cont.dialogue.studio_chat.StudioSession.say` | llm.Message(role, content: str)만 받는다. 이미지·파일 입력 없음 | llm.LLMResponse(text, provider, model, usage) | config/models/llm/providers.yaml의 공급자(기본 ollama_local) | 이미지 입력, 도구 호출 형식 강제, 장기 검색 문맥(현재는 분기 체인+ContextLimits) | 공급자 오류는 턴 실패로 기록하고 기존 결과를 보존(StudioSession). 시간초과·취소는 작업(job) 상태로 표시 | 762ef9a, 8f7fbf6 | 8f7fbf6, 02f59c0 |
| LLM_PLAN | `cont.dialogue.plan.parse / validate / Executor.execute`<br>`cont.dialogue.plan_tools.fastening_tools`<br>`cont.dialogue.plan_store` | Plan(steps: Step(id, tool, args, after)) JSON, 허용 도구 Tool 표 | Run(steps별 StepState, 결과, 취소·시간초과) | 코드 검증 + LLM 제안(공급자는 LLM_CHAT과 공유) | Studio 이미지·장면·계산 도구, 오래된 선택 거절 정책의 Studio 적용 | 없는 도구·순환·미해결 의존은 실행 전에 거절(PlanError). 단계 실패 시 이후 단계 중단·기록 | 3353372 | 없음 |
| VLM_INPUT | (없음) 제안: understand_asset()<br>`cont.signal.csvio — CSV 입력 파서만 있음(VLM 아님)` | (제안) 원본 파일 sha256, 페이지·영역, 요청 필드. 현재 계약 없음 | (제안) 값·단위·원본 위치·확정/불명 상태. 현재 계약 없음 | (제안) VLM + OCR + 파서. 현재 호출 없음 | 사진·도면·표 이해 전체 | (제안) 읽지 못한 값은 불명으로 두고 계산에 넘기지 않는다 | e5f1625 | 없음 |
| IMAGE_CREATE | `cont_models.generation.get_generator / Generator.generate`<br>`cont_models.generation.base.ImageRequest·ImageRef·ImageMask·ensure_supported·request_record`<br>`cont.objspec.image.image_prompt / generate_image` | ImageRequest(prompt, width, height, seed, steps, negative_prompt, mode, references, mask, target, style) | ImageResult(png, model, weights, seed, real, params) + record()에 sha256 | diffusers SDXL(실제) / fake(시험용 가짜, real=False) | mode=reference·edit, mask(모든 공급자가 거절), 참조 기반 스타일, 계산 결과·구조 표현(렌더러 몫이라 거절) | 잘못된 요청은 GenerationError, 미지원 능력은 UnsupportedRequest(모델 적재 전), 취소는 GenerationCancelled | 8f7fbf6, 47c9a1b | 8f7fbf6, 4dae2cc, 59b3f24, 2e2a578, 5e4c872 |
| IMAGE_EDIT | `cont_models.generation.base.ensure_supported(미지원 거절)`<br>(없음) 제안: edit_image() | ImageRequest(mode='edit', references=(ImageRef(role='subject'),), mask=ImageMask(sha256|rect), prompt) | (제안) 새 이미지 + 부모 hash + 변경 영역 비교. 현재 ImageResult만 | (미정) 공급자 능력표를 먼저 만든 뒤 선택 | 편집 전체. fake·sdxl은 요청 시 명확히 거절 | UnsupportedRequest로 거절하고 원본 결과를 건드리지 않는다. 조용히 새로 생성하지 않는다 | 4ce389a, 47c9a1b | 없음 |
| SCENE_SPEC | `cont.objspec.spec.ObjectSpec / templates`<br>`cont.objspec.select.select·edit_selection`<br>`cont.objspec.scene.Timeline`<br>`cont.view.scene4d.scene4d` | ObjectSpec(parts, stages, 재료·치수) JSON | scene_data JSON, scene4d HTML, 장면 version(U4) | 코드 템플릿·자체 WebGL 뷰어(cont.view.scene4d, 외부 3D 라이브러리 없음). 생성형 3D 모델 아님 | 본딩 외 대상(보는 별도 구조 3D 뷰어 cont.view.structure_view3d 경로), 임의 CAD 형상. WorldSpec은 컵·관·보 구조 계약으로 구현돼 있다(cont.world.spec). 이 장면 경로에는 아직 연결되지 않았다 | 알 수 없는 부품·단계는 ObjectSpecError/SelectionError로 거절 | 762ef9a, 8f7fbf6 | 8f7fbf6 |
| KNOWLEDGE_RETRIEVAL | (없음) 제안: retrieve_evidence() | (제안) 질문, 허용 문서 범위, 프로젝트 ID | (제안) 근거 문서·구간·인용 | (미정) | 전체 | (제안) 근거가 없으면 없다고 답하고 지어내지 않는다 | e5f1625 | 없음 |
| PINN_HEAT | `cont.learn.heat1d.train / predict / teacher_field`<br>`cont.learn.heat2d`<br>`cont.learn.gate.query`<br>`cont.learn.pack.HeatPinnPack.solve (일반 경로, 학습 없음)`<br>`cont.learn.pack.research_train (연구용, 사람이 직접 호출)`<br>`cont.packs.heat.fd (기준 유한차분)` | {points:[[x,t],...] ≤20, alpha?, profile?} (heat_pinn 팩) | PhysicsAnswer(quantities, method, basis, evidence_level, validation) | 올려 둔 PINN이 있고 학습 범위 안이면 PINN, 아니면 유한차분(물리 선생) | 일반 형상·경계, 열원, 2D 서비스 팩, 학습된 가중치 저장·불러오기 | 범위 밖은 값을 내지 않거나 물리 선생으로 되돌림. 일반 호출은 학습하지 않는다(이번 변경, tests/test_heat_pinn_pack.py) | f578820, 4ce389a | 없음 |
| PINN_STRUCTURE | `cont.fem.axisym.solve / edge_pressure`<br>`cont.packs.fastening.*` | (축대칭) 격자 r,z, 영률, 푸아송비, 절점력 | Solution(변위·응력, von Mises) | 유한요소(학습 없음) | 봉·보·일반 3D 구조, 구조 PINN | 입력 형상 오류는 ValueError | 6218f17 | 없음 |
| PINN_VIBRATION | (없음) 제안: 단일 자유도 기준해 | (제안) 질량·강성·감쇠·외력·초기값 | (제안) 변위·속도·가속도·응답 | (제안) 해석해→수치적분 | 전체 | (제안) 지원 밖 조건은 거절 | e5f1625 | 없음 |
| PINN_FLOW | (없음) 제안: 단순 관·채널 기준해 | (제안) 통로·점성·밀도·유입 조건 | (제안) 속도·압력·유량 | (제안) 해석해 | 전체(난류·다상은 범위 밖) | (제안) 가정 위반 거절 | e5f1625 | 없음 |
| INVERSE_OPERATOR | `cont.learn.inverse_heat.least_squares_bi / train / answer`<br>`cont.learn.gate` | InverseSetup(관측 위치·시각·값, bounds) | Fitted·PhysicsAnswer(추정 Bi, 적합도) | 최소제곱(기준) + PINN(연구) | 열 외 물리, 일반 관측 정렬, 식별 한계 보고 | 범위 밖·데이터 누락은 ValueError | 56d78ec | 없음 |
| RESIDUAL_OPERATOR | `cont.answer.Residual / PhysicsAnswer`<br>`cont.learn.heat1d (잔차 손실)` | (현재) 열 1D 문제의 장·방정식. 일반 입력 계약 없음 | Residual(종류, 값, 단위) | 자동미분 잔차(학습 아님) | 구조·유동·진동·관측 잔차 분리 | 입력 오류 거절 | fe87f04, 9ec23eb | 없음 |

## 3. 제안 API와 구현 API

| 제안 함수(정리용) | 구현 여부 | 가까운 기존 함수 |
|---|---|---|
| respond() | 구현(이름만 다름) | `StudioSession.say` |
| build_context() | 부분 | `dialogue.context.build_messages`(최근 대화 체인, 검색 없음) |
| plan_task() | 부분 | `dialogue.plan.parse/validate/Executor`(체결 대화만) |
| understand_asset() | 없음 | — (LLM `Message`가 문자열만 받음) |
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

1. 비전 이해(VLM 호출 경로: `Message`에 이미지 입력 계약). 설정의 `qwen3-vl:8b`는 개발 PC에 설치된 `qwen3-vl:8b-instruct`와 이름이 다르다.
2. 참조·부분 편집 공급자 선정과 연결(후보·용량·라이선스는 docs/style_timing_20261129.md).
3. 구조 표현·계산 결과 표현 렌더러 연결(생성 이미지의 외형을 계산 근거로 쓰지 않는다).
4. WorldSpec 최소 계약(ObjectSpec 포함·참조, schema 1 호환).
5. 일관성 검사, 지식 검색, 구조·유동·진동 기준 문제, 생성 영상.
