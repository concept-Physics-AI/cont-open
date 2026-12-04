# ConT 이미지 복구·실행 화면 연결

> 상태: 보조

**범위 정정(2026-12-05):** 아래 d9b4a88·29건 시험은 초기 로컬 게이트웨이 기록이다. 공개 앞단의 S8 고정·재열기와 FAB 가져오기·질문 전달은 현재 릴리스에 별도 연결됐으며, 보 전체 왕복은 미확인이다. 아래 워커 단독 실행 예를 인터넷 공개 서버의 설치 명령으로 사용하지 않는다.

기준 d9b4a88 위에 같은 출처 실행 게이트웨이를 추가한다. Studio는 `/`, 개편 Physics는 `/physics`, 개편 FAB은 `/fab`, 이미지 등록부 전체 보기는 `/assets`이다. 기존 `/api`는 Studio, `/physics-api/api`는 Physics, `/fab-api`는 FAB 계산기로 전달한다.

이미지 원본은 저장소 밖에서 지정한다. 기존 42종과 신규 E01~E08 8종을 별도 등록부에 준비했다. FAB 첫 화면은 A/B 30종, 전체 이미지 화면은 50종이다. 이미지가 없어도 제목·설명을 설정에서 읽는다. 참조 이미지와 계산 결과를 구분한다. 감사에서 불일치가 발견된 3D를 계산 가능한 완제품으로 등록하지 않는다.

실행 명령 형식:

```sh
python -m cont.runtime_gateway --root WORK_COPY --assets ASSET_ROOT --physics-data PHYSICS_WORK_COPY --public-base https://HOST:PORT --port LOCAL_PORT --llm ollama_local
```

게이트웨이는 loopback에 바인딩한다. 초기 실행 검증은 Tailscale 인증망 HTTPS 프록시에서 했다. 현재 공개 서비스는 NCP의 HTTPS·초대 로그인 앞단을 통하며 일반 PC·휴대폰에 Tailscale 설치를 요구하지 않는다. 노트북은 대화·이미지 추론을 맡는다. 기존 Tailscale 환경은 보존된 별도 검토 경로다. 현재 구성은 [public_deploy.md](public_deploy.md)와 [release_record.yaml](release_record.yaml)을 따른다.

검증: 새 게이트웨이 경로 분리·교차 출처 쓰기 거절·이미지 없는 메타데이터 시험과 기존 FAB 영향 시험 총 29건 통과. 최초 실행은 설치된 Hypothesis의 native DLL 로딩이 Windows 정책에 차단돼 종료 단계에서 실패했다. 시험 파일이 사용하지 않는 외부 pytest 플러그인 자동 로딩을 끈 후 종료 코드 0으로 확인했다. 정책이나 DLL을 변경하지 않았다.

UI 탐색·이미지 표시·프로젝트 조회·AI 턴·보 변경 계산·저장 재열기·전체 왕복은 각각 판정한다. 화면이 열리는 것만으로 보 왕복 완료를 기록하지 않는다. 이미지/문서/CSV 업로드, 신규 3D 교정, FAB pin_session UI 연결은 남은 개발이다.
