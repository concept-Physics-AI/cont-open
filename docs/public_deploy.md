# ConT 공개 실행 구성 (초기 제한 공개)

> 상태: 보조

## 기록 원칙 (2026-12-04)

이 문서는 배포 설명이며 실시간 상태 응답이 아니다. 아래 배포 기록과 원격 코드의 최신 HEAD가 같다고 가정하지 않는다. 운영 구성은 CT06 릴리스 manifest의 code_sha·설정 개정·모델/엔진·자산·데이터 형식과 연결하고, 상세 계약은 [통합 인수 절차](integration_control_plan.md)의 "2026-12-04 적용 규칙"을 따른다.

문서 갱신 기준 코드: `1a59dfe56d28b96f11b887c085b1c4d33975bcbd`. 이 커밋의 인증 잠금·생성기 선택 전달·AI 상태 세분화는 코드 변경이며 공개 서비스의 실제 배포·생성·운영 인수 완료를 뜻하지 않는다. 기존 실제 자체 모델 연결 보고는 보존하고 증거 대조 대상으로 둔다. 이전 echo 기록을 최신 상태로 덮어씌우지 않는다.

이 문서 작업에서는 서버 설정·health·실제 호출·접근 통제·배포 산출물을 재검사하지 않았다. 아래 과거 실행 주장은 기존 배포 기록이며 새 문서 검증 결과가 아니다. 공개 기능 범위와 현재 가용성은 운영 기록의 관측 시각을 함께 확인한다.

## 구성
- `cont.public_front`: 인터넷에서 오는 모든 요청의 앞단. 공개 첫 화면, 초대 링크 입장, 로그인 세션, 사용자별 워커 프록시.
- 워커: 사용자마다 `cont.runtime_gateway` 한 벌(Studio·Physics·FAB). 폴더가 `--data/users/<uid>/`로 분리돼 다른 사용자의 프로젝트·세션을 주소로 열 수 없다.
- 엔진(S8)·LLM은 앞단 밖의 내부 서비스다. 외부에 직접 열지 않는다.

## 운영 명령
```sh
python -m cont.public_front invite --data DATA --email USER@EXAMPLE --days 14 --public-base https://HOST   # 일회용 초대 링크
python -m cont.public_front serve  --data DATA --assets ASSETS --public-base https://HOST --s8-url http://S8 --llm PROVIDER
python -m cont.public_front revoke --data DATA --email USER@EXAMPLE
```
초대 링크는 열고 '입장'을 눌러야 소비된다. 로그인은 초대 때 정한 일수 동안 유지되고 철회할 수 있다. 이메일 발송은 아직 연결하지 않았다(링크를 직접 전달).

## 한계(초기 제한 공개)
- 동시에 올리는 사용자 워커 수가 제한된다(`--max-workers`, 기본 4). 쉬면 내려가고 다음 요청에 다시 올라온다(데이터는 폴더에 남음).
- 현재 기록된 임시 구성에서는 웹·저장·S8은 NCP, AI 추론은 노트북이다. 노트북 종료 영향은 기능별로 구분한다. 상시 추론 이전은 병행하며 현재 공개 제품 연결을 기다리게 하지 않는다.
- 보 프로젝트의 세 화면 왕복·업로드·3D 전체 교정은 아직 공개 범위가 아니다.

## NCP 서버 배포 (2026-12-04, cont.conception-ai.com)
- 설치 위치(새 폴더, 기존과 분리): `/opt/cont-gateway/{releases/<SHA>, s8/s8_287da9f, assets/runtime_v3, venv, state}` (아래 기존 기록의 배포 SHA는 f11f9e1; 현재 실행본 재확인은 별도). 서비스: `cont-front-candidate`(127.0.0.1:8841, 앞단+사용자별 워커), `cont-s8-candidate`(127.0.0.1:8781, 내부 전용). 실행 사용자 `contgw`.
- nginx(`cont-dedicated`)가 기본으로 앞단(8841)으로 보낸다. 과거 ConT(정적 화면+`cont-backend-8001`, 데이터 `/opt/cont-backend/state`)는 삭제하지 않았다. 쿠키 `cont_legacy=1`(주소 `/__legacy_on`)인 브라우저만 과거 화면으로 간다. 과거 프로젝트 id(`proj_*`)가 달린 `/cont/studio|physics|fab` 링크는 과거 화면으로 열리고, 그 밖의 `/cont/*` 링크는 새 화면(`/`, `/physics`, `/fab`)으로 이동한다(쿼리 유지).
- KEIT(`keit-idea`, keit.conception-ai.com)는 건드리지 않았다.
- 대화 공급자는 **자체 실행 모델**이다(2026-12-04). 외부 유료 API 키는 필수 전제가 아니다. 공급자는 `/etc/cont-gateway/llm.env`의 `CONT_LLM`(기본 `ollama_local`, 시험용 `echo`)으로 고르고 키는 쓰지 않는다. 외부 API(anthropic·openai·gemini·openrouter)는 선택 사항이며 쓸 때만 키를 서버 비밀 설정(`bin/set-llm-key`, 숨김 입력)에 직접 넣는다.
- 구성(2026-12-04, 임시): **웹·저장·S8 = NCP, AI(Ollama) = 대표 노트북, 연결 = 역방향 SSH 터널.**
  - 모델: `gpt-oss:20b`(OpenAI 공개 가중치, Apache-2.0, 20.9B, MXFP4, 파일 13GB). 우리가 학습한 가중치가 아니다.
  - 연결: 노트북의 운영용 `ollama_tunnel.ps1`이 `ssh -R 127.0.0.1:11434:127.0.0.1:11434`로 NCP loopback에 노트북 Ollama를 낸다(끊기면 15초 뒤 재연결). 인터넷에는 열리지 않는다.
  - **의존성**: 노트북이 꺼지거나 터널 창이 닫히면 대화가 멈춘다. 이때 서버는 `/api/ai/status`가 `unreachable`이고 새 대화 요청을 접수하지 않으며(503 `ai_unavailable`), 로그인·프로젝트·저장 결과 읽기·S8 결과 보기는 계속 동작한다. 노트북 로그온 시 자동 시작은 아직 구성하지 않았다(대표 승인 필요).
  - 상시 추론 서버 이전은 동일 API 계약 호환 여부·모델 ID·인증·시간 제한·용량을 확인한 뒤 설정을 전환한다. 코드 변경 필요 여부와 실제 대화·저장 인수는 이전 후보에서 확인한다.
- 되돌리기: `/opt/cont-gateway/ROLLBACK.txt`.
