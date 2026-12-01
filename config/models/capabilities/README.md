# 능력 선언 (capabilities)

현재 코드로 확인되는 **구체 능력**만 선언한다. 한 능력은 "이 입력으로 이 출력을 이 범위에서 낸다"는 문장이다. 분야 이름이나 분류 항목(config/models/taxonomy.yaml)이 아니다.

## 이 폴더에 쓰지 않는 것

- 설치·가용·검증·인수 상태(`installed`, `validated`, `ready` 같은 값). 분류는 taxonomy가, 설치는 실행 환경 조회가, 검증 증거는 `docs/execution_ledger.yaml`이 정본이다. 선언이 있다는 사실은 설치도 검증도 아니다.
- 공급자 설정의 복사. LLM·이미지 생성 공급자의 모델 이름·주소·가중치는 `config/models/llm/providers.yaml`, `config/models/generation/models.yaml`에 있고 여기서는 `provider_config_refs`로 경로와 키만 가리킨다.
- 이번에 실행해 얻은 시험 통과 수. 시험 결과는 시험한 SHA와 함께 보고·원장에 적는다.

## 필드

| 필드 | 뜻 |
|---|---|
| `id` | `분야.능력` 형식의 고유 ID |
| `taxonomy` | 참조하는 분류 ID(`PHY-*`, `MATH-*`, `GEN-*`, `NUM-*`, `OBS-*`). 다대다이며 시험이 taxonomy에 있는지 검사한다 |
| `code` | 진입 모듈(`module`)과 호출 함수·클래스(`symbols`). 시험이 파일 존재를 검사한다 |
| `inputs`, `outputs`, `supported_range`, `not_supported` | 코드와 기존 문서에서 확인한 입력·출력·지원 범위·지원하지 않는 것 |
| `src_callers` | 이 능력의 모듈·함수를 `src/` 안에서 직접 쓰는 파일이 **하나도 없다**는 선언이다(빈 목록만 쓴다). 시험이 `src/`를 AST로 훑어 호출처가 0인지 검사하므로 import가 생기면 시험이 알려 준다 |
| `src_callers_sample` | 쓰는 파일의 예(전수 아님). 시험이 각 파일이 실제로 이 능력을 쓰는지 검사한다. 둘 중 하나만 둔다 |
| `connection_note` | `product_callers`를 읽는 방법과 한계 |
| `scope_ref` | 지원 한계값의 정본인 기존 설정 파일(예: `config/physics/heat_stack.yaml`). 값을 이 선언에 복제하지 않는다 |
| `provider_modes_source` | 공급자가 지원하는 mode를 코드의 `capabilities` 속성으로 정하는 파일. mode 목록을 복제하지 않는다 |
| `provider_config_refs` | 사용하는 기존 공급자 설정의 `path`와 `key` |

`src_callers_sample`에 파일이 있다는 것은 제품 화면 경로에서 호출된다는 뜻이 아니다(인수용 스크립트·재노출 모듈 포함). 화면 경로 연결과 실제 실행은 원장의 증거로 확인한다.

## 소유권과 복제 금지(대표 확정, 2026-12-01)

- 이 폴더는 능력·입출력·지원 범위의 **선언**과 기존 설정 **참조**만 소유한다. 설치됨·실행 성공·검증 완료 같은 동적 상태는 쓰지 않는다. 상태는 실행 환경 조회와 `docs/execution_ledger.yaml`에서 온다.
- 지원 한계값은 한 정본에 둔다. 선택: **기존 설정 파일을 참조한다**(`scope_ref`). 선언에 숫자를 복제하지 않고, `docs/model_function_map.md` 생성기가 그 설정 파일을 읽어 표에 싣는다. 선언이 설정과 어긋나면 `tests/test_taxonomy_capabilities.py`가 복제된 값을 검출한다. LLM·이미지 생성 공급자 설정도 참조 경로만 둔다.
- 정본과 생성물(`tools/gen_model_map.py` 머리말과 같은 서술): 손으로 쓰는 정본은 이 폴더의 능력 선언, `config/models/taxonomy.yaml`, `docs/model_readiness.yaml`(역할별 상태), `scope_ref`가 가리키는 기존 설정, 생성기 소스의 고정 문장이다. 생성물은 `docs/model_function_map.md` 하나이며 생성기가 이 파일 전체를 덮어쓴다. 생성기는 `docs/model_readiness.yaml`을 읽기만 하고 쓰지 않는다(손으로 쓰는 정본이다). 작업별 실행·증거는 `docs/execution_ledger.yaml`이 정본이다. 능력 선언만으로 구현·설치·실행 상태를 만들지 않는다.
- 건수 표기(대표 확정, 2026-12-01): 분류 87건과 능력 선언 19건은 분류·선언 건수이며 구현됨·지원됨·실행 확인 건수가 아니다. 이 수를 구현 실적처럼 쓰지 않는다. 선언이 늘면 이 문구가 아니라 생성기가 세는 값이 바뀐다.
