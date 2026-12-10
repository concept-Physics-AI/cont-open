# 이미지 생성 (cont_models.generation)

> 상태: 보조

## 제품 안에서의 우선순위

M04는 M01·M03·M10 및 프로젝트 관리와 함께 최우선 핵심이다. 실제 생성 → 화면 표시 → 대상 선택 → 부분 수정 → 관련 결과 갱신 → 저장의 한 흐름으로 개발한다. 산업별 예측 모델과 실측 데이터는 설명 이미지 생성의 선행조건이 아니다. 상세 연결과 인수는 [generative_workflow.md](generative_workflow.md)를 따른다.

설명 이미지·공정 단계 애니메이션은 생성/구성할 수 있다. 정확한 치수 표기·그래프는 구조화된 값으로 그리고, 온도·응력·변형의 분포는 계산·측정 결과를 참조한다. 이미지에서 만든 3D는 자동으로 치수가 보장된 CAD가 되지 않는다. 공통 부품 ID와 구조 명세를 먼저 두고, 2D와 3D의 일치는 명시적 대응과 검수로 확인한다.

인터페이스·Fake 어댑터·시험 틀에 더해 diffusers 어댑터와 SDXL 설정이 추가됐다(PR #93). 기본 용도 연결은 아직 fake이다.

**SDXL 실제 생성 확인 (2026-11-25, 대표 PC, RTX 급 16GB 한 장):** fp16 가중치(`stabilityai/stable-diffusion-xl-base-1.0`)로 1024×1024, 30단계, 시드 1에서 이미지를 만들었다. 두 번째 호출은 9.7초, 최대 VRAM 11.26GB(16GB에 들어감), 같은 시드로 두 번 만든 결과의 sha256이 같다(`2025e5b7…`). 첫 호출 시간(약 57분)은 가중치 내려받기를 포함하므로 생성 속도가 아니다. 프롬프트는 "a steel hex bolt and nut"였는데 그림에는 볼트 여러 개와 너트 하나가 나와 지시를 정확히 따르지는 않았다(기준선으로 쓰는 이유). 이 확인은 한 번의 실행이며 FLUX.2 klein·Qwen-Image는 아직 어댑터·실측 비교가 없다.

현재는 학습된 기존 모델의 다운로드·추론·생성·편집 연결을 구현한다. 전용 학습 이미지 구축이나 이미지 모델 미세조정은 소프트웨어 완성·실제 사용 평가 이후에 검토한다. 모델 호출, 생성 파일 표시, 선택 수정과 저장이 지금의 인수 대상이다.

## 구조

- 호출: `get_generator(purpose="general").generate(ImageRequest(prompt, width, height, seed))` → `ImageResult`.
- 모델은 설정이 정한다: `config/models/generation/models.yaml` (+ `models.local.yaml`, git 제외). `CONT_GEN_MODEL`이 용도 연결보다 앞선다.
- 결과 기록(`record()`): 모델 이름, 실제 가중치, 시드, 크기, 이미지 sha256, `real`. 같은 결과를 다시 만들 근거다.
- `real=False`(가짜) 결과는 실제 생성 성공으로 세지 않는다. 가짜는 작은 그라디언트 PNG를 요청 내용에서 결정적으로 그린다.
- diffusers·transformers는 `src/cont_models/` 안에서만 가져온다(`config/authority.yaml`).

## 후보와 순서 (2026-11-25 결정)

| 순위 | 모델 | 용도 | 라이선스(웹 자료, 모델 카드 원문 확인 전) |
|---|---|---|---|
| 1 | FLUX.2 klein 4B | general | Apache 2.0 |
| 2 | Qwen-Image-2512 (양자화) | text_heavy | Apache 2.0 |
| 3 | SDXL 1.0 | draft, 시험 틀 검증용 기준선 | OpenRAIL++-M (사용 제한 조항) |

제외: FLUX.1 dev, FLUX.2 klein 9B·dev(비상업), Qwen-Image-2.1(연구용 라이선스라는 자료가 있음), SD 3.5(매출 조건), HiDream-I1(16GB에 빠듯).

## 단계

| 단계 | 내용 | 상태 |
|---|---|---|
| 1 | 인터페이스, 가짜 어댑터, 설정, 시험 | 완료 |
| 2 | SDXL 어댑터 + 실행 환경 설치, 실제 생성 확인 | 어댑터·설정·주입 시험 구현(PR #93). 실제 생성은 2026-11-25 한 번 확인(위 문단) |
| 3 | FLUX.2 klein, Qwen-Image 어댑터, 같은 문항으로 속도·VRAM·글자 정확도 비교 | 미착수 |
| 4 | 비교 결과로 용도 연결 확정 | 미착수 |

실제 모델을 부르는 시험은 기본으로 끈다. 가중치와 설치 경로는 저장소 밖(`models.local.yaml`)에 둔다.
