# 문서 목록과 적용 범위

> 상태: 보조

2026-12-05 문서 대조 기준: `709884a3385dc5cda6c60e2edac741ef6f6f3ef9`. 과거 시험·원본 자료는 보존한다. 날짜 갱신은 실행 재검증을 뜻하지 않는다.

현재 운영: [릴리스 기록](release_record.yaml)의 current → [실행 원장](execution_ledger.yaml)의 runtime_release → [기능 요약](../config/status.yaml). 설계는 ARCHITECTURE, 현재 개발 규칙은 CLAUDE, 작업 계약은 integration_jobs를 따른다.

## 전체 문서 범위

| 문서 | 상태 | 적용 범위 |
|---|---|---|
| [.github/pull_request_template.md](../.github/pull_request_template.md) | 참고 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [AGENTS.md](../AGENTS.md) | 참고 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [ARCHITECTURE.md](../ARCHITECTURE.md) | 정본 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [CLAUDE.md](../CLAUDE.md) | 정본 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [CONTRIBUTING.md](../CONTRIBUTING.md) | 참고 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [NOTICE.md](../NOTICE.md) | 참고 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [README.md](../README.md) | 참고 | 현재 운영/변경 요약 갱신·미확인 구분 |
| [config/models/generation/README.md](../config/models/generation/README.md) | 참고 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [config/models/llm/README.md](../config/models/llm/README.md) | 참고 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [config/reference/fastening/README.md](../config/reference/fastening/README.md) | 참고 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [config/tolerances/README.md](../config/tolerances/README.md) | 참고 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/adoption_tasks.md](adoption_tasks.md) | 참고 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/archive_adoption.md](archive_adoption.md) | 참고 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/asset_registry.md](asset_registry.md) | 보조 | 후속 적용 범위 명시·기존 기술/실행 기록 보존 |
| [docs/beam_link_contract.md](beam_link_contract.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/cad_integration_map.md](cad_integration_map.md) | 보조 | 같은 CAD 열·열탄성 연결 코드 지도·차단 사유·시험 범위(bf09c65 기준 현황) |
| [docs/development_system.md](development_system.md) | 보조 | 현재 운영/변경 요약 갱신·미확인 구분 |
| [docs/diagnosis.md](diagnosis.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/diagnosis_screen.md](diagnosis_screen.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/differentiation.md](differentiation.md) | 참고 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/direction_generalization.md](direction_generalization.md) | 기록 | 당시 기록 보존·현재 운영 완료 판단에 전용하지 않음 |
| [docs/fab_store.md](fab_store.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/fastening_estimate.md](fastening_estimate.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/fastening_field.md](fastening_field.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/fastening_recommend.md](fastening_recommend.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/fastening_screen.md](fastening_screen.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/fastening_sensing.md](fastening_sensing.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/fastening_slice1.md](fastening_slice1.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/femplate_hole_plate.md](femplate_hole_plate.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/generation.md](generation.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/generative_workflow.md](generative_workflow.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/heat_stack.md](heat_stack.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/hidden_physics.md](hidden_physics.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/input_materials.md](input_materials.md) | 참고 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/integrated_runtime.md](integrated_runtime.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/integration_control_plan.md](integration_control_plan.md) | 정본 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/integration_evidence_20261127.md](integration_evidence_20261127.md) | 기록 | 당시 기록 보존·현재 운영 완료 판단에 전용하지 않음 |
| [docs/intelligence_handoff_requirements.md](intelligence_handoff_requirements.md) | 참고 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/llm_check_20261123.md](llm_check_20261123.md) | 기록 | 당시 기록 보존·현재 운영 완료 판단에 전용하지 않음 |
| [docs/machining_slice1.md](machining_slice1.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/model_development.md](model_development.md) | 보조 | 후속 적용 범위 명시·기존 기술/실행 기록 보존 |
| [docs/model_function_map.md](model_function_map.md) | 보조 | model_readiness.yaml에서 자동 생성 |
| [docs/models.md](models.md) | 참고 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/objspec.md](objspec.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/physics_models.md](physics_models.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/physics_product.md](physics_product.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/physics_roadmap.md](physics_roadmap.md) | 기록 | 후속 적용 범위 명시·기존 기술/실행 기록 보존 |
| [docs/physics_viewer.md](physics_viewer.md) | 참고 | 후속 적용 범위 명시·기존 기술/실행 기록 보존 |
| [docs/product_switcher.md](product_switcher.md) | 보조 | 후속 적용 범위 명시·기존 기술/실행 기록 보존 |
| [docs/progress_20261125.md](progress_20261125.md) | 기록 | 당시 기록 보존·현재 운영 완료 판단에 전용하지 않음 |
| [docs/public_deploy.md](public_deploy.md) | 보조 | 현재 운영/변경 요약 갱신·미확인 구분 |
| [docs/roadmap.md](roadmap.md) | 정본 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/s8_connection.md](s8_connection.md) | 보조 | 후속 적용 범위 명시·기존 기술/실행 기록 보존 |
| [docs/scenarios.md](scenarios.md) | 참고 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/shape.md](shape.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/shared_state_map.md](shared_state_map.md) | 보조 | 후속 적용 범위 명시·기존 기술/실행 기록 보존 |
| [docs/signal_analysis.md](signal_analysis.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/structure_world_min.md](structure_world_min.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/studio_feature_preservation.md](studio_feature_preservation.md) | 보조 | 후속 적용 범위 명시·기존 기술/실행 기록 보존 |
| [docs/style_timing_20261129.md](style_timing_20261129.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/ui_common_menu_fab.md](ui_common_menu_fab.md) | 보조 | 후속 적용 범위 명시·기존 기술/실행 기록 보존 |
| [docs/ui_fab_gap.md](ui_fab_gap.md) | 보조 | 후속 적용 범위 명시·기존 기술/실행 기록 보존 |
| [docs/ui_feature_spec.md](ui_feature_spec.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/ui_handoff_u1_u7.md](ui_handoff_u1_u7.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/ui_overhaul_20261204.md](ui_overhaul_20261204.md) | 보조 | 현재 운영/변경 요약 갱신·미확인 구분 |
| [docs/ui_physics_gap.md](ui_physics_gap.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/ui_physics_request_state.md](ui_physics_request_state.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| [docs/ui_studio_gap.md](ui_studio_gap.md) | 보조 | 후속 적용 범위 명시·기존 기술/실행 기록 보존 |
| [docs/validation_intake.md](validation_intake.md) | 보조 | 설계·계약·기술 설명; 현재 제공 범위는 릴리스 근거와 대조 |
| docs/INDEX.md (이 문서) | 보조 | 전체 문서 색인 |

## 기계 판독 원장

| 파일 | 역할 |
|---|---|
| [integration_jobs.yaml](integration_jobs.yaml) | 작업 정의·37개 ID 보존 |
| [execution_ledger.yaml](execution_ledger.yaml) | 작업별 단계·증거·다음 행동 |
| [model_readiness.yaml](model_readiness.yaml) | 모형 준비·품질·대표 인수 구분 |
| [release_record.yaml](release_record.yaml) | 배포 구성·SHA별 증거·미확인 |
| [config/status.yaml](../config/status.yaml) | 제품 기능 요약 |

## 자료 보존과 확인 한계

- 시안 ZIP·원본 이미지·영상·CAD·모델 가중치·실제 대화·사용자 프로젝트는 이번 작업에서 수정하거나 다시 생성하지 않았다. 외부 자료의 존재·해시·서비스 연결을 문서 수정만으로 완료 표시하지 않는다.
- C:/Z: 전체 파일, 노트북 캡처 원본, 서버 자산 전체 바이트는 이번 갱신에서 전수 대조하지 않았다. GitHub 문서와 실제 운영의 완전 일치는 별도 읽기 검증이 남는다.
- 참조 그림·생성 이미지·CAD 형상·계산 원값·화면 보간값·실측은 구분한다. 준비 패키지의 모형·열탄성 결과를 공개 연결 완료로 등록하지 않는다.
- 라이선스·기술 식·과거 시험 결과는 확인된 변경 근거 없이 고치지 않는다.
- 문서 정합 검사는 포인터·근거 참조·생성표·변경 시 기록 동반을 확인한다. 증거 진위·실제 서버 구성·대표 인수는 자동 판정하지 않는다.
