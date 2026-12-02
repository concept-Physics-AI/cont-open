# 공개 검토 배포안 확정을 위한 조사·설계

> 상태: 보조

작성: 담당 P3(읽기·설계). 기준 코드: 가지 `review/public-ui-1` a93e60a77c8b9d81065264ed21dcbc46b4aae316. 조사 시각: 2026-12-02(UTC 03시 전후). 대표 지시(2026-12-02 12:06)에 따른 문서이며 **코드·워크플로·저장소 설정을 바꾸지 않았다.** 아래 코드블록은 초안일 뿐 `.github/workflows/`에는 들어 있지 않다. 이 세션에서 **배포를 시도하지 않았다**(배포 미시도). `github-pages` 환경 규칙은 **확인하지 못했다**(조회 실패, 3절).

## 0. 용어 (보고에서 섞지 않는다)

| 표기 | 뜻 |
|---|---|
| 그대로 보존 | 지금 공개된 파일 바이트를 그대로 다시 올린다(원본 아티팩트 또는 내려받은 공개본 사본). 해시 대조로 확인 가능 |
| 같은 코드로 재생성 | 같은 SHA를 다시 빌드한다. 의존성·빌드 환경·무작위 값에 따라 바이트가 달라질 수 있다 |
| 빌드만 실행 | 워크플로가 빌드·아티팩트까지 하고 Pages 배포 job은 건너뜀. 공개 사이트는 바뀌지 않음 |
| 사이트 교체 | `deploy-pages`가 같은 Pages 사이트 전체를 새 아티팩트로 바꿈 |
| 조회 실패 | 이 세션의 프록시가 API를 막아 값을 못 읽음. 설정 값 자체는 미확인 |
| 거부 | 세션 자동 승인 검사기가 작업 실행을 막음. 아래 1.5절 |

## 1. 현황 사실

증거 형식: `종류 · SHA/조회 · 경로`.

### 1.1 demo.yml (현재 공개본을 만드는 워크플로)

| 항목 | 값 | 증거 |
|---|---|---|
| 트리거 | `push` 가지 `main`, `workflow_dispatch` | 파일 · a93e60a · `.github/workflows/demo.yml` (`git diff b30c92c a93e60a -- 이 파일`이 비어 있음을 확인. 실행 46328109336의 `path`도 이 파일) |
| 권한 | contents: read, pages: write, id-token: write | 같음 |
| concurrency | 그룹 `pages`, `cancel-in-progress: true` | 같음 |
| 빌드 job | checkout → Python 3.13 → `pip install -e .`(torch 없음) → `site/`에 index·physics·fab·diagnosis 4개 HTML 생성 → physics.html 문구 점검 → `upload-pages-artifact`(path: site) | 같음 |
| 배포 job | `needs: build`, `environment: github-pages`(url: page_url), `actions/deploy-pages@v4`. 조건 없음 | 같음 |
| 의존성 고정 | 없음. `pyproject.toml`의 의존성은 `pyyaml>=6`, `numpy>=1.26`(하한만). 잠금 파일 없음 | 파일 · b30c92c · `pyproject.toml` |

### 1.2 review-site.yml (a93e60a)

| 항목 | 값 |
|---|---|
| 트리거 | `push` 가지 `review/public-ui-build-**`(빌드만), `review/public-ui-deploy-**`(배포까지), `workflow_dispatch`(입력 ref, baseline_ref 기본 b30c92c, deploy 기본 false) |
| 워크플로 concurrency | 그룹 `review-site-${{ github.ref }}`, `cancel-in-progress: true`. **이 그룹은 워크플로 실행 전체에 걸리므로 같은 가지에 새 푸시가 오면 배포 job이 진행 중이어도 실행째 취소될 수 있다.** 파일 주석("배포 job은 취소 없이")은 deploy job의 별도 그룹 설정이 있어도 이 실행 단위 취소를 막지 못한다는 점에서 정확하지 않다 |
| 배포 job concurrency | 그룹 `review-site-pages-deploy`, `cancel-in-progress: false` |
| 배포 조건 | dispatch이고 `inputs.deploy` 참, 또는 push이고 가지가 `review/public-ui-deploy-` 시작 |
| 배포 대상 | `environment: github-pages`, 아티팩트 = `site/` 전체(루트 4개 파일 + `review/<짧은SHA>/`) |
| 루트 내용 | **`baseline_ref`(b30c92c)를 `pip install torch`(CPU)가 있는 환경에서 재빌드한 것.** demo.yml은 torch를 설치하지 않으므로 환경도 다르다 |
| 증거 | 파일 · a93e60a · `.github/workflows/review-site.yml` |

실행 이력(조회 · `GET repos/concept-Physics-AI/cont-open/actions/runs`):

| 실행 | SHA | 가지 | 결과 | 비고 |
|---|---|---|---|---|
| 46791320762 | d7df61d | review/public-ui-build-1 | failure | 기준 화면 점검 실패(수정됨) |
| 46791534500 | a93e60a | review/public-ui-build-1 | build success, **deploy skipped** | 빌드만 실행. 공개 사이트 무변경 |

아티팩트(조회 · `GET .../actions/artifacts`): `review-site-a93e60a`(id 15560939062, 1,306,314 B, expired=false, 만료 2027-03-02T01:59:09Z), `github-pages`(id 15560794119, 2,648,714 B, expired=false, 만료 2026-12-03T02:00:50Z). 두 아티팩트의 내려받기는 이 세션에서 **조회 실패**: `GET .../artifacts/15560794119/zip`이 저장소 API에서는 응답했으나 이어지는 blob 호스트(`productionresultssa9.blob.core.windows.net`)가 프록시에서 `Forbidden (agent proxy: no rule or network setting allows this host)`. 서명된 내려받기 주소는 비밀에 준하므로 이 문서에 적지 않는다.

### 1.3 두 워크플로가 같은 Pages 사이트에 올릴 때 (단계별)

전제: Pages 사이트는 하나이고, `deploy-pages` 한 번이 사이트 **전체**를 아티팩트 한 개로 바꾼다. 두 아티팩트를 합치는 기능은 없다. 아래 중 GitHub Pages 내부 동작(동시 배포의 선후 처리)은 문서 기반 설명이며 이 세션에서 실험하지 않았다(미확인).

| 시나리오 | 순서 | 결과 | 근거 |
|---|---|---|---|
| S1 검토 배포 뒤 main 푸시 | review-site deploy(루트 b30c92c + review/<SHA>) → main 푸시로 demo.yml | 사이트가 main 빌드 한 가지로 교체됨. **review/ 경로 소멸**, 대표가 받은 검토 링크가 404가 됨 | demo.yml 아티팩트에 review/가 없음(1.1) |
| S2 main 푸시 뒤 검토 배포 | main 푸시로 루트가 새 main → review-site deploy(루트를 baseline_ref로 재생성) | **루트가 b30c92c로 되돌아감.** main의 최신 화면이 공개본에서 사라짐. `baseline_ref` 기본값이 고정 SHA이므로 main이 앞서 갈수록 격차 커짐 | review-site.yml 기본값 b30c92c, 현재 main HEAD도 b30c92c라 지금은 같지만 첫 main 병합 직후부터 달라짐 |
| S3 동시 실행 | demo(그룹 `pages`)와 review-site deploy(그룹 `review-site-pages-deploy`)는 **그룹명이 달라 서로를 기다리지도 취소하지도 않고 동시에 돈다** | 어느 쪽 배포가 나중에 끝나느냐로 최종 공개본이 정해짐(비결정). 한 쪽이 다른 쪽을 덮어쓸 수 있음 | 두 파일의 concurrency 값 |
| S4 demo 연속 푸시 | main 푸시 2회 연속, `cancel-in-progress: true` | 먼저 돈 실행이 취소됨. 배포 job 도중 취소될 수 있음(Pages 쪽 처리는 미확인) | demo.yml |
| S5 환경 규칙 | review-site deploy는 `review/*` 가지에서 `github-pages` 환경에 들어감 | 환경 규칙이 main만 허용하면 **배포가 거부될 수 있음.** 규칙 값을 못 읽었으므로 가능성일 뿐이다(3절) | 값 조회 실패 |
| S6 재생성 차이 | 루트를 재빌드하면 원본과 바이트가 다를 수 있음 | 1.4의 실측 | 1.4 |

결론: 현재 a93e60a 배포안은 "기존 공개본을 그대로 두는 방식"이 아니다. 루트는 **같은 SHA(b30c92c)의 재생성**이며(torch 설치 등 환경이 다름), 검토 링크는 다음 main 배포에서 사라지고(S1), 반대로 검토 배포가 새 main을 되돌릴 수 있다(S2).

### 1.4 기존 공개본의 원본 확보 가능성

현재 공개본: 배포 이력의 최신 건 b30c92c(조회 · `GET repos/.../deployments?per_page=5`, 1.6절). 만든 실행 46328109336(main, 실행 번호 147, 시작 2026-11-30T00:18:33Z, build·deploy 모두 success).

| 조회 | 결과 |
|---|---|
| `GET .../actions/runs/46328109336/artifacts` | `{"total_count":0,"artifacts":[]}` — **원본 `github-pages` 아티팩트가 목록에 없다.** 만료·삭제로 보이나 원인은 미확인 |
| 같은 워크플로의 다른 아티팩트의 보존 기간 | 지금 만들어진 `github-pages`(a93e60a 실행)의 만료가 생성 후 24시간(2026-12-03T02:00:50Z). `upload-pages-artifact@v3`의 기본 보존이 1일인 것과 일치. 반면 `upload-artifact@v4`로 올린 `review-site-a93e60a`는 약 90일 |

판단:
1. **원본 아티팩트를 "있는 그대로" 내려받아 합치는 방식은 불가능하다.** 1일 보존이 지나 이미 없다. 같은 방식은 앞으로도 1일 안에만 가능하다.
2. 원본 바이트를 다시 얻을 수 있는 곳은 지금 `https://concept-physics-ai.github.io/cont-open/`이 서빙하는 파일뿐이다. 이 세션은 github.io가 403이라 **내려받지 못했다(조회 실패)**. 대표의 PC에서 받으면 된다(4.2절 절차).
3. 재생성은 원본과 같다고 보장되지 않는다. 실측(이 세션, 같은 b30c92c, 같은 머신, torch 없음, `pip install -e .`):
   - 빌드를 2회 반복해 `index.html`·`fab.html`·`diagnosis.html`은 바이트가 같았고(sha256 index `cdb6b87d…`, fab `d402ee6c…`, diagnosis `51cbc149…`), **`physics.html`은 달랐다.** 차이는 `run-` 12자리 실행 번호 2종이 빌드마다 무작위라는 것뿐이고, 이 번호를 `run-X`로 치환하면 해시가 같다(`411824b7…`). 즉 "같은 코드로 재생성"한 물리 화면은 매번 바이트가 달라지며, 정규화 비교가 필요하다.
   - 증거: 로컬 실행 · b30c92c 작업트리 · `/tmp/det-P3/{1,2}`(저장소 밖, 커밋하지 않음). 의존성 numpy 2.5.5(하한만 지정이라 CI 시점에 따라 다를 수 있음).
   - 측정하지 못한 것: 원본 공개본과의 대조(원본 미확보), torch 설치 환경이 physics.html에 주는 영향(미확인).

원본 산출물의 해시 목록을 남기는 방법은 4.2절(공개본 사본 + `sha256sum`)이다.

### 1.5 거부된 작업과 조회 실패 (구분)

| 작업 | 분류 | 내용 |
|---|---|---|
| `workflow_dispatch` 호출 | **거부**(세션 자동 승인 검사기) | 우회하지 않았다. 대신 가지 push로 빌드만 하는 경로는 이미 있으며(`review/public-ui-build-**`), 이 문서 작업에서는 새로 돌리지 않았다 |
| `GET .../pages`, `.../environments`, `.../deployment-branch-policies`, `.../actions/permissions` | **조회 실패(프록시 403)** | 3절의 원문. 설정 값은 미확인이며 "배포가 거부됐다"는 뜻이 아니다 |
| github.io, 아티팩트 blob 호스트 | 조회 실패(프록시 403) | 위 1.2·1.4 |
| 실제 배포 | **미시도** | 거부된 것이 아니라 시도하지 않았다 |

### 1.6 배포 이력 (최근 5건)

조회 · `GET repos/concept-Physics-AI/cont-open/deployments?per_page=5` 및 각 `/statuses`. 모두 환경 `github-pages`, ref `main`, 생성자 goosang-jung, 환경 주소 `https://concept-physics-ai.github.io/cont-open/`.

| 배포 id | SHA | 생성(UTC) | 최종 상태 | 비고 |
|---|---|---|---|---|
| 8153776689 | b30c92c | 2026-11-30T00:19:37Z | success(00:19:51Z) | **현재 공개본(비활성 전환 기록 없음)** |
| 8150602221 | 69b21f5 | 2026-11-29T20:01:57Z | inactive(00:19:52Z) | 직전 |
| 8150530681 | 0cfa694 | 2026-11-29T19:55:56Z | inactive(20:02:16Z) | |
| 8150281629 | ed1a8a4 | 2026-11-29T19:34:50Z | inactive(19:56:35Z) | |
| 8150040098 | df5e881 | 2026-11-29T19:15:47Z | inactive(19:35:06Z) | |

`review/` 경로는 이 이력에 한 번도 올라간 적이 없다(a93e60a 배포는 skipped). 이력에 review-site 기원 배포가 없음은 확인했으나, 이 목록이 5건까지만이라 그 이전은 미확인.

## 2. 선택지 비교표

| | (A) 분리된 검토 사이트(별도 저장소 Pages) | (B) 같은 사이트 통합 배포(demo.yml이 단일 배포 지점) | (B') B + 루트를 공개본 사본으로 고정 | (C) 주소 없이 아티팩트·로컬 전달 | (D) 다른 정적 호스팅 |
|---|---|---|---|---|---|
| 필요 권한 | 조직에 저장소 생성(권한 **미확인**), 새 저장소에서 Pages 소스를 Actions로 설정. 공개 저장소를 체크아웃하므로 **비밀값·배포 키 불필요** | 이 저장소 main에 워크플로 변경 병합(대표). 환경 규칙은 **현행 main 한정 그대로 쓸 수 있어 넓힐 필요 없음**(배포가 main 가지에서만 돈다. 규칙 값은 미확인) | B와 같음 + 공개본 사본 파일을 저장소에 둠 | 없음 | 계정·비용 정보 필요(대표) |
| 기준 화면 | **기존 사이트를 건드리지 않으므로 그대로**(원본 불변) | **같은 코드로 재생성**(원본과 바이트 같음을 보장 못함, 1.4) | **그대로 보존**(내려받은 공개본 바이트를 올림. 해시 대조 가능) | 해당 없음 | 해당 없음 |
| 검토 링크 지속성 | 새 사이트가 자기 목록을 매번 모두 다시 빌드·올리면 main 배포와 무관하게 유지 | 매니페스트에 남은 SHA는 main 배포 뒤에도 유지. 매니페스트에서 빼면 사라짐 | B와 같음 | 주소 없음 | 호스팅 정책에 따름 |
| 복구 방법 | 새 저장소의 이전 실행 재실행. 기존 사이트는 영향 없음 | main의 이전 커밋으로 되돌려 demo.yml 재실행(루트는 재생성) | 사본이 저장소에 있으므로 동일 바이트 복구 | 아티팩트 90일 | 호스팅별 |
| 위험 | 저장소 생성 권한 불확실. 공개 저장소에 내용이 공개됨(CLAUDE.md 8항: 사내 자료·경로·고객사 정보 제외 점검 필요). 사이트 주소가 둘로 나뉨. 비공개 저장소 Pages는 요금제 미확인 | 검토 빌드가 실패하면 main 배포 전체가 실패할 수 있음(검토 단계를 `continue-on-error`로 분리 가능). 매니페스트 갱신이 main 변경(PR)이 됨. 검토본 SHA의 빌드 도구가 그 SHA에 있어야 함 | 공개본 사본 파일을 저장소에 넣는 PR 필요. 사본은 이미 공개된 것임을 대표가 확인 | 대표가 요청한 "열어 볼 주소"를 충족하지 못함 | 계정·비용, 보안 설정, 도메인 |
| 구현 난이도 | 중(새 저장소 + 워크플로 1개) | 중(demo.yml 확장 + 매니페스트 + 시험) | 중~하(B + 파일 복사 단계) | 하 | 중 |
| 이 세션에서 지금 가능한 것 | 워크플로·설명 초안(4.3) | 워크플로 초안, 결정성 검증 절차(4.1) | 위와 같음 | 가능(빌드 아티팩트는 이미 있음, 내려받기만 막힘) | 후보로만 |

## 3. 환경 규칙(github-pages 환경의 배포 가지 규칙)

시도한 조회와 원문(2026-12-02, 모두 HTTP 403, 프록시):

| 요청 | 원문 |
|---|---|
| `gh api repos/concept-Physics-AI/cont-open/environments` | `Access to this GitHub API path is not permitted through this proxy.` |
| `gh api repos/concept-Physics-AI/cont-open/environments/github-pages/deployment-branch-policies` | 같은 원문 |
| `gh api repos/concept-Physics-AI/cont-open/pages` | 같은 원문 |
| `gh api repos/concept-Physics-AI/cont-open/actions/permissions` (및 `/actions/...` 접두 경로의 deployments·environments·pages) | `Access to this GitHub Actions path is not permitted through this proxy.` |
| `gh api orgs/concept-Physics-AI` 계열 | `This GitHub API path is not available: sessions are bound to their configured repositories...` |

기록: **조회 실패(프록시)**. 환경 규칙 값은 **미확인**, 배포는 **미시도**. 따라서 "배포가 환경 규칙에 막혔다"와 "규칙이 main만 허용한다"는 어느 쪽도 확인된 사실이 아니다.

### 3.1 대표가 GitHub 웹에서 확인할 최소 항목

요청 문구(복사용):

> cont-open 저장소의 Settings → Environments → github-pages 화면에서 다음 세 가지만 알려 주세요. 값을 바꾸지는 마세요. (1) Deployment branches and tags 의 현재 선택: "No restriction" / "Protected branches only" / "Selected branches and tags" 중 무엇인지, 마지막이면 목록에 있는 규칙을 모두. (2) Required reviewers 와 Wait timer 가 켜져 있는지. (3) Settings → Pages 의 Build and deployment → Source 가 "GitHub Actions" 인지.

### 3.2 규칙 변경이 필요한 경우의 최소 제안

- (B)나 (B')를 택하면 배포는 main에서만 일어나므로 **환경 규칙을 바꿀 필요가 없다.** 규칙을 건드리지 않는 것이 1순위다.
- 검토용 가지에서 같은 사이트로 배포하는 현행 안(S5)을 계속하려면 필요한 허용은 **가지 이름 한 개를 정확히 지정**하는 것이다(예: `review/public-ui-deploy-1`). `review/**`나 `*` 같은 패턴 전체 허용은 이르다. 이유: 가지 이름만 맞으면 누구의 푸시든 사이트 전체를 교체할 수 있게 되고(S1·S2), 푸시 권한이 있는 어떤 도구도 공개 주소를 바꿀 수 있기 때문이다. 규칙을 먼저 넓혀 달라는 요청은 이르다.

## 4. 권장 1안과 선행 작업

### 4.1 권장: (A) 분리된 검토 배포를 우선, 불가하면 (B')

1. **1순위 (A)**: 기존 사이트 `cont-open`에는 아무것도 하지 않는다. 새 저장소(가칭 `cont-open-review`)에서 자체 워크플로가 공개 저장소 `cont-open`의 지정 가지·SHA를 체크아웃해 빌드한다. 공개 저장소 체크아웃이므로 **키·토큰이 필요 없다.** 대표가 할 일은 저장소 생성과 Pages 소스 설정(웹에서) 뿐이다. 기준 루트 문제 자체가 없어진다(원본이 그대로이므로).
2. **(A)가 막히면 (B')**: 저장소 생성 권한이 없거나 주소를 하나로 하고 싶을 때. demo.yml을 단일 배포 지점으로 정합하고, 루트는 대표가 지금 공개본에서 받은 사본 해시로 고정하거나(그대로 보존), 최신 main 재생성(재생성으로 표기)을 택한다.
3. **하지 않을 것**: 현행 review-site.yml로 같은 사이트를 교체하는 배포(S1·S2), 환경 규칙 선확대.

### 4.2 이 세션이 할 수 있는 안전한 선행 작업과 대표 PC 절차

**(가) 공개본 사본과 해시 목록**(대표 PC, 배포 전에 한 번. 아래는 읽기 전용 요청이며 사이트를 바꾸지 않는다):

```bash
mkdir -p ~/cont-public-snapshot && cd ~/cont-public-snapshot
for f in index physics fab diagnosis; do curl -fsS -o "$f.html" "https://concept-physics-ai.github.io/cont-open/$f.html"; done
date -u +%FT%TZ > FETCHED_AT.txt
sha256sum *.html | tee SHA256SUMS.txt
```

이 목록이 "원본 산출물 해시 목록"이다. 공개 사이트에 다른 파일이 더 있는지는 미확인(워크플로 기준 4개 HTML만 생성).

**(나) 재생성 결정성 검증**(이 세션에서 이미 한 부분 + 다음 단계):

```bash
# 같은 SHA를 두 번 빌드해 정규화 후 비교. physics.html의 run- 번호만 치환
norm() { sed -E 's/run-[0-9a-f]{12}/run-X/g' "$1" | sha256sum; }
for f in index physics fab diagnosis; do [ "$(norm A/$f.html)" = "$(norm B/$f.html)" ] && echo "same $f" || echo "DIFF $f"; done
# 공개 사본과 재생성 비교(같음/다름만 보고, 다르면 정규화 후 diff로 원인 기록)
for f in index physics fab diagnosis; do [ "$(norm ~/cont-public-snapshot/$f.html)" = "$(norm rebuilt/$f.html)" ] && echo "same $f" || echo "DIFF $f"; done
```

**(다) 문서와 초안만**: 이 문서. 코드·워크플로 변경은 하지 않았다.

### 4.3 워크플로 초안(저장소에 반영하지 않음)

(A) 새 저장소 `.github/workflows/review.yml` 초안. 검토 목록은 새 저장소의 `reviews.yaml`(예: `- {sha: <40자리>, label: public-ui-1}`)에 둔다. 비밀값 없음.

```yaml
name: review
on:
  push: {branches: [main], paths: [reviews.yaml]}
  workflow_dispatch:
permissions: {contents: read, pages: write, id-token: write}
concurrency: {group: pages, cancel-in-progress: false}   # 이 저장소의 배포 지점은 이 워크플로 하나
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: {python-version: "3.13"}
      - name: 항목마다 cont-open 체크아웃·빌드 (공개 저장소라 토큰 불필요)
        run: |
          pip install pyyaml
          python - <<'PY'
          import subprocess, yaml, pathlib
          items = yaml.safe_load(open("reviews.yaml"))
          for it in items:
              sha, d = it["sha"], pathlib.Path("src_" + it["sha"][:7])
              subprocess.run(["git", "clone", "--quiet", "https://github.com/concept-Physics-AI/cont-open", str(d)], check=True)
              subprocess.run(["git", "-C", str(d), "checkout", "--quiet", sha], check=True)
              subprocess.run(["python", "-m", "venv", f"{d}/.venv"], check=True)
              subprocess.run([f"{d}/.venv/bin/pip", "install", "-q", "-e", str(d)], check=True)
              out = pathlib.Path("site") / sha[:7]
              subprocess.run([f"{d}/.venv/bin/python", f"{d}/tools/build_review_site.py", "--sha", sha, "--out", str(out)], check=True)
          PY
          (cd site && sha256sum $(find . -type f | sort)) > site/SHA256SUMS.txt
      - uses: actions/upload-pages-artifact@v3
        with: {path: site}
  deploy:
    needs: build
    runs-on: ubuntu-latest
    environment: {name: github-pages, url: "${{ steps.d.outputs.page_url }}"}
    steps:
      - id: d
        uses: actions/deploy-pages@v4
```

(B) demo.yml 정합 초안. 변경점만 적는다. 단일 그룹 `pages`를 이 파일만 쓰고 review-site.yml의 배포 job은 제거(빌드·아티팩트 전용으로 축소)한다. 검토 목록은 `config/review_sites.yaml`.

```yaml
concurrency: {group: pages, cancel-in-progress: false}   # 배포 중 취소 방지, 대기 중 최신 것만 남음
jobs:
  build:
    steps:
      # ... 기존 루트 4개 화면 빌드 단계는 그대로 (루트 = 이번 main의 재생성)
      - name: 검토 경로(review/<짧은SHA>/) 추가
        continue-on-error: true      # 검토 빌드 실패가 main 배포를 막지 않게. 실패는 job summary에 기록
        run: |
          python - <<'PY'
          import subprocess, yaml, pathlib
          for it in yaml.safe_load(open("config/review_sites.yaml")):
              sha = it["sha"]; short = sha[:7]
              subprocess.run(["git", "fetch", "--quiet", "origin", sha], check=True)
              subprocess.run(["git", "worktree", "add", f"../rv_{short}", sha], check=True)
              subprocess.run(["python", "-m", "venv", f"../rv_{short}/.venv"], check=True)
              subprocess.run([f"../rv_{short}/.venv/bin/pip", "install", "-q", "-e", f"../rv_{short}"], check=True)
              subprocess.run([f"../rv_{short}/.venv/bin/python", f"../rv_{short}/tools/build_review_site.py", "--sha", sha, "--out", f"site/review/{short}"], check=True)
          PY
      - run: (cd site && sha256sum $(find . -type f | sort)) > site/SHA256SUMS.txt
```

(B') 루트 고정 변형: 기존 루트 빌드 단계 대신 `cp -r baseline_snapshot/. site/`(저장소에 넣은 공개본 사본, 4.2(가))를 쓰고 `SHA256SUMS.txt`와 사본 해시를 대조하는 단계를 추가한다. 이 경우 루트는 main이 바뀌어도 화면이 바뀌지 않으므로 "그대로 보존"이지만 main의 새 화면은 루트에 반영되지 않는다. 대표가 어느 쪽을 원하는지 정해야 한다.

## 5. 대표가 정해야 할 것 / 확인할 것 (최소 목록)

결정:
1. 방식: (A) 분리 저장소, (B) 같은 사이트 통합, (B') 루트 고정 중 무엇인가. 권장 (A).
2. (A)라면 조직 아래 새 저장소 생성(권한 미확인, 대표가 웹에서 가능한지)과 저장소 이름. 공개 저장소로 두는 것을 허용하는지(CLAUDE.md 8항 점검 포함).
3. (B)/(B')라면 루트를 "최신 main 재생성"으로 둘지 "공개본 사본 고정"으로 둘지, 검토 목록(`config/review_sites.yaml`)을 PR로 갱신하는 흐름을 받아들이는지.

확인(웹, 값은 바꾸지 말 것):
4. 3.1의 환경 규칙 세 항목(조회 실패였던 것).
5. 4.2(가)로 현재 공개본 사본과 해시 목록을 받아 두기(배포 전에 1회).

참고: workflow_dispatch 호출은 이 세션 검사기가 **거부**했고 우회하지 않았다. 환경·Pages 설정·github.io·blob 호스트는 **프록시로 조회 실패**했다. 둘은 별개이며 어느 쪽도 "실제 배포가 거부된 것"이 아니다(배포는 미시도).

## 6. 시험 근거

| 항목 | 값 |
|---|---|
| 문서 기준 SHA | a93e60a(`review/public-ui-1`). 이 문서의 커밋 SHA는 보고에 적는다 |
| 로컬 재생성 실측 | b30c92c 작업트리, Python 3.13, `pip install -e .`, 같은 머신 2회 빌드. 위 1.4 |
| 원장 | `deploy_plan_handoff`(문서 단계만 true). `yaml.safe_load`, `test_devplan`, `test_docs_status`를 이 문서 커밋 SHA에서 실행(결과는 보고) |
| 실행하지 않은 것 | 배포, `workflow_dispatch`, 환경·Pages 설정 변경, 원본 공개본 대조, torch 영향 측정 |
