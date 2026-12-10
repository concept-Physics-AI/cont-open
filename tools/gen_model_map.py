"""docs/model_readiness.yaml(정본 데이터)에서 docs/model_function_map.md(요약표)를 만든다. 표를 손으로 고치지 않는다."""
import yaml

d = yaml.safe_load(open("docs/model_readiness.yaml", encoding="utf-8"))
L = ["# 모형 목록과 실제 함수 매핑", "", "> 상태: 보조", "",
     f"기준 커밋 {d.get('baseline_commit_checked', '?')}의 코드를 대조한 결과다. **정본 데이터는 [model_readiness.yaml](model_readiness.yaml)** 이고 이 표는 `python tools/gen_model_map.py`로 거기서 만든 요약이다(손으로 고치지 않는다). 작업별 실행·증거 상태의 단일 기록은 [execution_ledger.yaml](execution_ledger.yaml), 작업의 정의는 [integration_jobs.yaml](integration_jobs.yaml)이다.",
     "", "**읽는 법.** 코드·공급자·실제 실행·품질 평가·화면은 서로 다른 상태다. '설정에 있음'은 설치·실행이 아니고, '코드 있음'은 학습·정확도 검증이 아니며, 단위 시험 통과는 대표 인수가 아니다. `(없음)`·`(제안)`이 붙은 함수명은 제안 API이고 구현이 아니다. 증거 SHA는 두 가지를 나눠 적는다: `evidence_sha_code`(그 코드·시험이 있는 커밋)와 `evidence_sha_real_run`(실제 모델·브라우저로 실행한 커밋). 이전 실제 실행 SHA를 새 코드의 증거로 쓰지 않는다.", "",
     "## 1. 역할별 상태 (코드·공급자·실제 실행·품질 평가·화면)", "",
     "| 역할 | 종류 | 코드 | 공급자 | 실제 실행 | 품질 평가 | 화면 |", "|---|---|---|---|---|---|---|"]
for m in d["models"]:
    s = m["status_axes"]
    L.append(f"| {m['id']} | {m['model_kind4']} | {s['code']} | {s['provider']} | {s['real_run']} | {s['quality_eval']} | {s['screen']} |")
L += ["", "## 2. 역할별 실제 함수와 입출력", "",
      "| 역할 | 실제 함수·파일 | 입력 | 출력 | 호출하는 모델·엔진 | 미지원 | 실패 처리 | 코드 SHA | 실제 실행 SHA |", "|---|---|---|---|---|---|---|---|---|"]
for m in d["models"]:
    f = "<br>".join(f"`{x}`" if not x.startswith("(") else x for x in m["functions"])
    L.append(f"| {m['id']} | {f} | {m['input_schema']} | {m['output_schema']} | {m['engine']} | {m['unsupported']} | {m['failure_handling']} | "
             f"{', '.join(m['evidence_sha_code'])} | {', '.join(m['evidence_sha_real_run']) or '없음'} |")
L += ["", "## 3. 제안 API와 구현 API", "", "| 제안 함수(정리용) | 구현 여부 | 가까운 기존 함수 |", "|---|---|---|"]
L += [f"| {a} | {b} | {c} |" for a, b, c in [
    ("respond()", "구현(이름만 다름)", "`StudioSession.say`"),
    ("build_context()", "부분", "`dialogue.context.build_messages`(최근 대화 체인, 검색 없음)"),
    ("plan_task()", "부분", "`dialogue.plan.parse/validate/Executor`(체결 대화만)"),
    ("understand_asset()", "없음", "— (LLM `Message`가 문자열만 받음)"),
    ("resolve_selection()", "부분", "`objspec.select.select/select_region`(본딩 ObjectSpec 부품만)"),
    ("retrieve_evidence()", "없음", "—"),
    ("compose_style()", "구현(텍스트 규칙 기반, 식별자 기록 포함)", "`generation.style.compose_style/apply_style`, `config/models/generation/styles.yaml`"),
    ("generate_image()", "구현", "`generation.get_generator(...).generate(ImageRequest)`"),
    ("edit_image()", "계약만(실행 없음)", "`ImageRequest(mode='edit')` + `ensure_supported` 거절"),
    ("build_chart()", "부분", "`fab.signal_views`·`view`의 SVG 그래프(검증된 값만)"),
    ("build_scene_spec()", "부분", "`objspec.templates`(본딩 템플릿)"),
    ("edit_geometry()", "부분", "`objspec.select.edit_selection`(치수 편집만)"),
    ("build_timeline()", "구현(본딩)", "`objspec.scene.Timeline`, `view.scene4d`"),
    ("generate_video()", "없음", "—"), ("check_consistency()", "없음", "—"),
    ("validate_artifact()", "부분", "`answer.PhysicsAnswer` 검증 필드, `dialogue.studio_eval`")]]
L += ["", "## 4. 이미지 요청 계약의 현재 한계", "",
      "- `mode='edit'`은 원본(role=subject) 한 장만 받는다. 원본+스타일 참조를 함께 받으려면 공급자가 그 능력을 선언해야 하며, 지금은 그런 공급자가 없어 확장하지 않았다.",
      "- 마스크: 정규화 사각형은 원본 좌상단 기준 [0,1], 마스크 이미지는 원본과 같은 픽셀 크기여야 하고 크기·회전이 다르면 거절한다(흰색=변경, 검정=보존). 해시 형식·바이트 일치를 검사한다.",
      "- `style` 필드는 식별자 기록이다. 실제 스타일 적용은 `apply_style`이 프롬프트·부정 프롬프트로 바꿀 때만 일어나며 참조 이미지 기반 스타일은 없다.", "",
      "## 5. 아직 하지 않은 것 (순서대로)", "",
      "1. 비전 이해(VLM 호출 경로: `Message`에 이미지 입력 계약). 설정의 `qwen3-vl:8b`는 개발 PC에 설치된 `qwen3-vl:8b-instruct`와 이름이 다르다.",
      "2. 참조·부분 편집 공급자 선정과 연결(후보·용량·라이선스는 docs/style_timing_20261129.md).",
      "3. 구조 표현·계산 결과 표현 렌더러 연결(생성 이미지의 외형을 계산 근거로 쓰지 않는다).",
      "4. WorldSpec 최소 계약(ObjectSpec 포함·참조, schema 1 호환).",
      "5. 일관성 검사, 지식 검색, 구조·유동·진동 기준 문제, 생성 영상."]
open("docs/model_function_map.md", "w", encoding="utf-8").write("\n".join(L) + "\n")
