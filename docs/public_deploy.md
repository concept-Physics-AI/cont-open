# ConT 공개 실행 구성 (초기 제한 공개)

> 상태: 보조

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
- 노트북에서 돌리면 노트북이 꺼질 때 서비스가 멈춘다. 노트북 없는 구성은 호스팅 결정 뒤에 같은 Dockerfile로 배포한다.
- 보 프로젝트의 세 화면 왕복·업로드·3D 전체 교정은 아직 공개 범위가 아니다.

## NCP 서버 배포 (2026-12-04, cont.conception-ai.com)
- 설치 위치(새 폴더, 기존과 분리): `/opt/cont-gateway/{releases/9f489c3, s8/s8_287da9f, assets/runtime_v3, venv, state}`. 서비스: `cont-front-candidate`(127.0.0.1:8841, 앞단+사용자별 워커), `cont-s8-candidate`(127.0.0.1:8781, 내부 전용). 실행 사용자 `contgw`.
- nginx(`cont-dedicated`)가 기본으로 앞단(8841)으로 보낸다. 과거 ConT(정적 화면+`cont-backend-8001`, 데이터 `/opt/cont-backend/state`)는 삭제하지 않았다. 쿠키 `cont_legacy=1`(주소 `/__legacy_on`)인 브라우저만 과거 화면으로 간다. 과거 프로젝트 id(`proj_*`)가 달린 `/cont/studio|physics|fab` 링크는 과거 화면으로 열리고, 그 밖의 `/cont/*` 링크는 새 화면(`/`, `/physics`, `/fab`)으로 이동한다(쿼리 유지).
- KEIT(`keit-idea`, keit.conception-ai.com)는 건드리지 않았다.
- 대화 공급자는 아직 `echo`(테스트용 응답)다. 실제 공급자 키는 `/etc/cont-gateway/llm.env`(권한 600, 저장소 밖)에 넣고 서비스 단위의 `--llm`을 바꿔야 한다.
- 되돌리기: `/opt/cont-gateway/ROLLBACK.txt`.
