# 배포 후보 묶음 해시와 화면 확인 기록

> 상태: 보조

작성 근거: 대표 지시(2026-12-02 13:05) 6항. 이 문서는 서식·도구·준비 초안만 다룬다. **배포·저장소 생성·워크플로 반영은 하지 않았다**(배포 미시도). 기준: [review_deploy_plan.md](review_deploy_plan.md).

## 1. 규칙

1. **증거는 묶음 해시에 건다.** "소스 SHA가 같다"는 "화면 파일이 같다"의 증거가 아니다. 같은 `a93e60a`라도 실제 GitHub 아티팩트와 샌드박스 재빌드는 파일 크기가 달랐고(index 1,311,802 ↔ 1,308,518, fab 3,438,405 ↔ 3,436,081, physics-work 679,444 ↔ 681,594; 원인 미확인), 재빌드끼리도 `physics*.html` 해시가 매번 달랐다(무작위 `run-` 번호, 프로세스 번호).
2. **묶음 = 배포할 파일 전체.** `tools/bundle_manifest.py make`가 파일·바이트·sha256과 묶음 해시를 낸다. 화면 확인 기록은 이 묶음 해시를 적고, 다른 묶음에서 한 확인을 옮겨 적지 않는다.
3. **배포 직전에 다시 빌드했으면 새 산출물이다.** 새 manifest를 만들고, 새 묶음 해시로 확인 기록을 새로 쓴다. 이전 기록은 이전 묶음의 것으로만 남긴다.
4. **재빌드는 재빌드라고 적는다.** 실제 아티팩트를 못 받았을 때 한 확인은 `source_kind: local_rebuild`이며 기록에서 `observed_on_rebuild`로 구분하고 통과로 세지 않는다.
5. **배포 뒤에는 배포된 파일을 다시 대조한다.** 배포 후 서빙되는 파일의 해시가 묶음 manifest와 같은지 확인하고, 그 뒤에야 "열리는 주소"로 보고한다(배포 성공 기록, HTTP 응답, 화면 확인은 따로 적는다).
6. 재현 가능한 빌드(무작위 `run-` 번호·프로세스 번호 제거, 의존성 고정)는 **별도 작업 후보**로만 둔다. 이 문서의 규칙은 재현성이 없어도 성립한다.

## 2. 도구

```
python tools/bundle_manifest.py make   <묶음 디렉터리> --out m.json --source-kind github_artifact --source-sha <40자> --run-id <실행번호> --artifact-name <이름>
python tools/bundle_manifest.py verify <묶음 디렉터리> m.json      # 파일 집합·바이트·해시가 모두 같아야 종료 코드 0
python tools/bundle_manifest.py link   m.json 확인기록.yaml        # 기록이 이 묶음에 걸려 있는지, 재빌드 증거를 통과로 섞지 않았는지
```

읽기만 하며 심볼릭 링크·경로 탈출은 거절한다. `source_kind`: `github_artifact`(upload-artifact), `pages_artifact`(github-pages), `local_rebuild`, `public_site_copy`(공개 사이트에서 내려받은 사본).

## 3. 화면 확인 기록 서식

`docs/review_artifact_records/<짧은SHA>.record.yaml` + 같은 이름의 `.manifest.json`. 필수 필드: `bundle_sha256`, `bundle_source`, `deploy_state`, `user_approval`(대표 응답이 없으면 `none`), `checks[]`(`id`, `what`, `env`, `result`, `evidence_bundle_sha256`), `not_checked`. 통과(`pass`)는 `evidence_bundle_sha256`이 이 묶음 해시일 때만 쓴다.

현재 기록: `a93e60a`(run 46791534500, 아티팩트 `review-site-a93e60a`, 5개 파일, 5,469,284바이트, 묶음 해시 `8f2fb0c3…7122c`). 실제 묶음에서 확인한 것은 노트북 Chrome에서 4개 항목뿐이고, 7개 화면 전체 확인은 재빌드 기준이라 통과로 세지 않았다.

## 4. 두 아티팩트의 구성 (섞지 않는다)

| | `review-site-<SHA>` (upload-artifact) | `github-pages` (upload-pages-artifact) |
|---|---|---|
| 경로 | `site/review` 하위 | `site` 전체 |
| 내용 | `<짧은SHA>/` 아래 index·physics·fab·physics-work·SHA.txt 5개 | 루트 기준 화면 4개(index·physics·fab·diagnosis, baseline_ref 재생성) + `review/<짧은SHA>/` |
| **기준 루트** | **없다** | 있다(재생성) |
| 보존 | 약 90일(만료 2027-03-02) | 1일(a93e60a 실행분 만료 2026-12-03T02:00:50Z) |
| 이 세션 확인 | 노트북에서 내려받아 해시 산출 | 목록 조회만. 내려받기는 프록시가 막음, 내용 미확인 |

`github-pages` 아티팩트는 사이트 교체용이라 이 방식(현행 review-site.yml)은 기존 공개본을 그대로 두지 않는다. 배포 후보로 쓸 묶음이 무엇인지(review-site 5개 파일인지, Pages 아티팩트 전체인지) 배포 전에 정하고, 그 묶음의 manifest를 만든다.

## 5. 별도 검토 저장소(A) 준비 (생성·푸시·배포 안 함)

목표: 기존 사이트 `cont-open`의 Pages를 건드리지 않는다. 새 저장소(가칭 `cont-open-review`, 이름은 대표가 정함)가 공개 저장소 `cont-open`의 지정 SHA를 체크아웃해 `tools/build_review_site.py`로 빌드하고, 자기 Pages에만 올린다.

필요 입력(새 저장소 쪽): 검토 목록 `reviews.yaml`(`sha`, `label`), Pages 소스 = GitHub Actions. 비밀값·토큰·배포 키 불필요(공개 저장소 체크아웃). 새 저장소에 올릴 파일은 아래 두 개뿐이다.

`README.md` 초안:
```
# cont-open-review
ConT 화면 검토용 정적 사이트. 계산 서버는 연결하지 않는다(연결 필요 상태로 표시).
- 주소: 배포 성공과 HTTP·화면 확인 뒤에만 적는다.
- 내용: reviews.yaml의 SHA마다 /<짧은SHA>/ 아래 index·physics·fab·physics-work.html 과 SHA.txt, 전체의 SHA256SUMS.txt.
- 기존 공개 사이트(cont-open)와 별개이며 그쪽에 영향을 주지 않는다.
```

`.github/workflows/review.yml` 초안은 [review_deploy_plan.md](review_deploy_plan.md) 4.3절의 (A)를 쓰되 다음을 더한다: 빌드 뒤 `tools/bundle_manifest.py make`를 `cont-open`의 해당 SHA에서 가져와 `site/MANIFEST.json`으로 같이 올린다(배포 묶음 해시가 사이트에서 대조 가능). 목록이 바뀌면 전체를 다시 빌드하므로 이전 검토 경로가 유지된다. 재빌드된 항목은 새 묶음으로 다시 식별한다(1절 3항). 이 파일들은 **저장소에 반영하지 않았다.**

미확인(대표 확인 필요): 조직의 저장소 생성 권한, 새 저장소의 Pages 설정, `cont-open`의 `github-pages` 환경 규칙 현재값(이 세션은 조회 실패, 값 미확인). (A)에서는 `cont-open`의 환경 규칙을 바꾸지 않는다.

## 6. 대표께 필요한 것 (한 가지)

조직 아래에 새 저장소를 만들어도 되는지(생성 권한)와 그 저장소 이름. 이 한 항목만 정해지면 다음 단계를 진행한다.
