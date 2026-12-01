"""정본(손으로 씀: model_readiness.yaml·taxonomy.yaml·capabilities/*.yaml·그 설정 참조·이 파일의 고정 문장)에서 docs/model_function_map.md 하나를 통째로 덮어써 만든다.
생성물은 model_function_map.md뿐이며 다른 파일은 쓰지 않는다. 생성된 표를 손으로 고치지 않는다.

분류(config/models/taxonomy.yaml)와 능력 선언(config/models/capabilities/)은 정의·선언만이므로 이 표에서도 설치·검증 상태로 바꿔 쓰지 않는다.
같은 능력이 여러 분류를 참조해도 능력은 한 번만 센다(6장).
"""
import glob
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "model_function_map.md"


GENERATED_MARK = ("<!-- 생성 파일: 직접 수정 금지. 원본: docs/model_readiness.yaml, config/models/taxonomy.yaml, config/models/capabilities/*.yaml, "
                  "그 파일이 가리키는 기존 설정(config/physics/heat_stack.yaml 등). 생성 명령: python tools/gen_model_map.py (확인: --check) -->")


def _load(rel):
    return yaml.safe_load((ROOT / rel).read_text(encoding="utf-8"))


def capabilities():
    caps = []
    for f in sorted(glob.glob(str(ROOT / "config/models/capabilities/*.yaml"))):
        caps += yaml.safe_load(Path(f).read_text(encoding="utf-8"))["capabilities"]
    return caps


def build() -> str:
    d = _load("docs/model_readiness.yaml")
    tax = _load("config/models/taxonomy.yaml")
    caps = capabilities()
    L = ["# 모형 목록과 실제 함수 매핑", "", "> 상태: 보조", "", GENERATED_MARK, "",
         f"기준 커밋 {d.get('baseline_commit_checked', '?')}의 코드를 대조한 결과이고, 분류·능력 참조(6장)와 2026-12-01 정정은 커밋 {d.get('taxonomy_capability_checked_sha', '?')[:12]}의 코드를 대조했다. **손으로 쓰는 정본은 [model_readiness.yaml](model_readiness.yaml)(역할별 상태), 분류, 능력 선언, 그 선언이 가리키는 기존 설정, 생성기(`tools/gen_model_map.py`)의 고정 문장이고, 이 문서 전체가 생성물이다.** `python tools/gen_model_map.py`가 이 문서 하나만 통째로 덮어쓰며(다른 파일은 쓰지 않는다) 손으로 고치지 않는다. 작업별 실행·증거 상태의 단일 기록은 [execution_ledger.yaml](execution_ledger.yaml), 작업의 정의는 [integration_jobs.yaml](integration_jobs.yaml)이다.",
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
        ("understand_asset()", "인터페이스만(구현 없음)", "`cont_models.vlm.base.VisionProvider.describe`(Protocol만 있고 구현한 공급자는 없음. LLM `Message`는 문자열만 받음)"),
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
          "1. 비전 이해(VLM 구현 공급자와 호출 경로: 인터페이스 `cont_models.vlm.base`는 있으나 구현이 없다). 설정의 `qwen3-vl:8b`는 개발 PC에 설치된 `qwen3-vl:8b-instruct`와 이름이 다르다.",
          "2. 참조·부분 편집 공급자 선정과 연결(후보·용량·라이선스는 docs/style_timing_20261129.md).",
          "3. 구조 표현·계산 결과 표현 렌더러 연결(생성 이미지의 외형을 계산 근거로 쓰지 않는다).",
          "4. WorldSpec 버전 확장과 읽기 어댑터(WorldSpec `worldspec@1`은 있으나 단위·좌표·시간·재료·관측 계약과 현상별 풀이기 지원 검사는 아직). WorldSpec의 현상 이름(fluid_flow 등)은 선언이며 풀이기 증거가 아니다.",
          "5. 일관성 검사, 지식 검색, 구조·유동·진동 기준 문제, 생성 영상.",
          "", "## 6. 분류·능력 참조 (정의와 선언만)", "",
          "분류와 능력은 [config/models/taxonomy.yaml](../config/models/taxonomy.yaml), [config/models/capabilities/](../config/models/capabilities/README.md)에 있다. 이 장은 거기서 생성한 목록이며 구현·설치·검증 상태가 아니다. 설치는 실행 환경 조회, 검증은 [실행 원장](execution_ledger.yaml)이 정본이다. 이 장의 어느 열도 실행 통과 증거가 아니다.", ""]
    counts = tax["counts_not_model_counts"]
    total = sum(counts.values())
    L += [f"- 분류 건수(구현 실적 아님): {total}건(" + " + ".join(f"{k} {v}" for k, v in counts.items()) + "). **분류·검토 항목 수이며 모형 개수도 구현 개수도 아니다.** 산식: 번호 있는 모형군 71(=물리 33+수학 26+생성 12), 첨부 수치해법 8을 더해 79, 이번 검토에서 구체화한 관측·검증 8을 더해 87.",
          f"- 능력 선언 건수(구현·실행 실적 아님): 고유 능력 {len(caps)}개. 같은 능력이 여러 분류를 참조해도 한 번만 센다. 분류 참조 {sum(len(c['taxonomy']) for c in caps)}건은 (능력, 분류) 쌍의 수이므로 능력 수로 더하지 않는다.",
          f"- 선언이 참조하는 분류 건수: {len({t for c in caps for t in c['taxonomy']})}/{total}. 이 수는 분류·선언 건수이며 구현됨·지원됨·실행 확인 건수가 아니다. 참조됨은 구현됨·검증됨이 아니다.", "",
          "### 6.1 능력별 분류 참조와 src 호출 현황", "",
          "| 능력 | 제목 | 분류 참조 | 코드 모듈 | 지원 한계값(설정 파일에서 읽음) | src 호출 현황 |", "|---|---|---|---|---|---|"]
    for c in caps:
        calls = ("src 안에서 쓰는 파일 없음(제품 경로 미연결)" if c.get("src_callers") == [] else "예: " + ", ".join(f"`{x}`" for x in c["src_callers_sample"]) + "(전수 아님)")
        sr = c.get("scope_ref")
        lim = "—"
        if sr:
            cfg = _load(sr["path"])
            lim = f"`{sr['path']}`: 최대 {cfg['max_layers']}층, 한계값 {len(cfg['bounds'])}종(값은 설정 파일이 정본)"
        L.append(f"| {c['id']} | {c['title']} | {', '.join(c['taxonomy'])} | `{c['code']['module']}` | {lim} | {calls} |")
    L += ["", "### 6.2 역할별 분류·능력 참조", "", "| 역할 | 분류 참조 | 능력 참조 |", "|---|---|---|"]
    for m in d["models"]:
        L.append(f"| {m['id']} | {', '.join(m.get('taxonomy_refs') or []) or '없음'} | {', '.join(m.get('capability_refs') or []) or '없음'} |")
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    text = build()
    if argv and "--check" in argv:
        return 0 if OUT.read_text(encoding="utf-8") == text else 1
    OUT.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

