# 이미지 자산 등록부

> 상태: 보조

사람이 만들었거나 GPT 같은 다른 AI가 만든 이미지를 ConT 화면에 걸어 둘 때 쓰는 기록 형식이다(`cont.assets`, PR 130 브랜치, 미병합). **형식과 검증만 구현했고 화면·서버 연결과 실제 이미지 등록은 아직 없다.**

## 1. 항목

| 항목 | 뜻 |
|---|---|
| asset_id | `ast-`로 시작하는 고유 ID |
| field | 분야(체결·본딩·관절·일반 등) |
| target | 연결 대상 이름(관·컵·보 등). 구조 대상 ID가 아니다 |
| title | 사람이 읽는 제목 |
| source_path / thumbnail_path | 자산 폴더 기준 상대 경로. 절대 경로·드라이브 문자·`..` 거부 |
| origin | `gpt_made`·`human_made`·`external`·`cont_generated` |
| style_version | `cont-clean@2` 같은 형식, 모르면 빈 값 |
| features | `view`·`compare_by_hand`·`link_to_target`(이미지 출신 무관), `structure_spec`·`calc`·`scene3d`(cont_generated만) |
| result_id | ConT 생성 기록의 결과 ID. `cont_generated`에만 필요하고 그 밖의 출신에는 붙일 수 없다 |
| sha256 | 파일이 있으면 등록 때 기록하고 열 때 다시 대조(`ok`·`changed`·`missing`·`unchecked`) |

## 2. 지키는 것

- GPT·사람·외부 이미지는 3D·계산·구조 명세 연결을 켤 수 없다. 이미지일 뿐 구조 명세나 계산 결과가 아니다.
- ConT 생성의 증거로 세는 것은 `cont_generated`이고 `result_id`가 있는 것뿐이다(`counts_as_cont_generation`). GPT가 만든 이미지는 항상 아니다.
- 등록부 파일에는 PC 경로를 남기지 않는다. 자산 폴더는 저장소 밖이며 환경 변수 `CONT_ASSETS_DIR`로 지정한다(공개 저장소 규칙).
- 파일이 바뀌면 다른 이미지로 대체하지 않고 `changed`로 알린다. 손으로 고친 등록부가 3D 기능이나 절대 경로를 주장하면 불러올 때 거부한다.

## 3. 아직 하지 않은 것

| 항목 | 상태 |
|---|---|
| Studio·Physics 화면에서 자산 보기·고르기 | 연결 전 |
| 서버 경로(목록·썸네일·원본) | 없음 |
| GPT가 만든 이미지의 실제 등록 | 0건(이미지 파일이 이 저장소·세션에 없음) |
| 자산과 구조 대상의 연결 화면 | 없음 |
| 새 스타일 버전(청록·파랑 + 주황 강조) | 없음. 기존 `cont-clean@2`를 덮어쓰지 않고 새 버전으로 만들 예정 |
