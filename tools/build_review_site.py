"""공개 검토 배포(서버 없이 열리는 정적 화면)를 만든다.

    python tools/build_review_site.py --sha <SHA> --out <dir> [--api-base <URL|빈값>]

만드는 파일: index.html(Studio: 일반 Studio 화면) · fastening.html(체결 시작 템플릿) · physics.html(Physics 작업 화면, 기본 진입) · physics-tools.html(계산 도구·계산 방법) · fab.html(FAB) · physics-work.html(옛 작업 화면 주소 → physics.html 이동).
- index.html은 serve_studio.PAGE(프로젝트·이전 대화·갈래·검토 지점·결과 모음·대화 입력)를 그대로 쓰고(cont.dialogue.serve_studio_static), 체결(M10 볼트) 정적 화면은 fastening.html 시작 템플릿으로 남긴다.
  Studio 서버 주소(--studio-server)가 없으면 index.html은 네트워크 요청 없이 '서버 연결 필요'를 보이고 과거 대화·프로젝트를 흉내 내지 않는다. 사용자 프로젝트·대화 기록은 산출물에 넣지 않는다.
- physics-tools.html·fab.html은 .github/workflows/demo.yml과 같은 모듈(physics_page·fab.store)로 만들고 기능은 그대로 둔다.
- 검토본에만 더하는 것: 화면 SHA(빌드 때 주입, 서버 SHA와 구분), 공통 상단 메뉴의 프로젝트 표시, Physics 메뉴가 작업 화면을 바로 여는 것.
- --api-base를 생략하면 환경 변수 CONT_API_BASE를, 그것도 없으면 빈 값(서버 없음)을 쓴다. 키·비밀은 받지도 쓰지도 않는다.
- 서버 실행·배포·CORS·인증은 이 도구의 일이 아니다.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

_SHA = re.compile(r"^[0-9A-Za-z._-]{1,64}$")
_BASE = re.compile(r"^https?://[A-Za-z0-9.-]+(:\d+)?(/[A-Za-z0-9._~/-]*)?$")


def _clean_base(v: str) -> str:
    v = (v or "").strip().rstrip("/")
    if v and not _BASE.match(v):
        raise SystemExit(f"--api-base는 http(s)://호스트[:포트][/경로] 형식이어야 합니다(계정·질의·조각 불가): {v!r}")
    return v


def build(sha: str, out: str | Path, api_base: str = "", studio_server: str = "", assets_dir: str = "") -> list[str]:
    if not _SHA.match(sha or ""):
        raise SystemExit(f"--sha 형식이 올바르지 않습니다: {sha!r}")
    api_base = _clean_base(api_base)
    studio_server = _clean_base(studio_server)
    if studio_server:                                   # Studio 시작 영역의 '이어 열기·결과 열기' 링크 대상(연결 확인은 하지 않는다)
        os.environ["CONT_STUDIO_SERVER_URL"] = studio_server
    else:
        os.environ.pop("CONT_STUDIO_SERVER_URL", None)
    # FAB 탐색 카드 이미지: GPT가 만든 참조 이미지라 공개 번들에 넣어도 되는지 확정되지 않았다. 기본은 '참조 이미지 없음'이며
    # (주변 환경의 CONT_ASSETS_DIR가 공개 번들로 새지 않게 항상 제거), 공개해도 되는 폴더를 --assets-dir로 명시할 때만 넣는다.
    if assets_dir:
        os.environ["CONT_ASSETS_DIR"] = assets_dir
    else:
        os.environ.pop("CONT_ASSETS_DIR", None)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    # 전환 틀의 이동 주소는 같은 폴더의 파일(demo.yml과 같은 방식)
    os.environ.update({"CONT_STUDIO_URL": "index.html", "CONT_PHYSICS_URL": "physics.html", "CONT_FAB_URL": "fab.html"})
    from cont.dialogue import serve_fastening, serve_studio_static as studio_static
    from cont.fab import store
    from cont.view import physics_page
    from cont.view.phys3d import static_export as se

    # 체결 시작 템플릿(기존 정적 체결 화면)은 fastening.html로 보존하고, 제품 기본 진입 index.html은 일반 Studio 화면으로 만든다
    serve_fastening.main(["--out", str(out / studio_static.TEMPLATE_FILE)])
    physics_page.main(["--out", str(out / se.TOOLS_FILE)])      # 계산 도구·계산 방법(기존 Physics 화면)은 보조 화면으로
    store.main(["--out", str(out / "fab.html")])
    old_note, new_note = studio_static.server_note(studio_server)
    tpl = out / studio_static.TEMPLATE_FILE
    tpl.write_text(studio_static.template_bar(se.decorate_page(tpl.read_text(encoding="utf-8"), "studio", sha, studio_server)), encoding="utf-8")
    (out / "index.html").write_text(se.decorate_page(studio_static.page(studio_server, se.PAGES), "studio", sha, studio_server), encoding="utf-8")
    for name, cur in (("fab.html", "fab"), (se.TOOLS_FILE, "tools")):
        p = out / name
        p.write_text(se.decorate_page(p.read_text(encoding="utf-8"), cur, sha, api_base), encoding="utf-8")
    if new_note != old_note:                              # 서버 주소가 있으면 Studio 두 화면의 서버 줄을 사실대로 바꾼다
        for name in ("index.html", studio_static.TEMPLATE_FILE):
            p = out / name
            p.write_text(p.read_text(encoding="utf-8").replace(old_note, new_note), encoding="utf-8")
    # Physics 메뉴·physics.html은 작업 화면을 바로 연다. 옛 작업 화면 주소(physics-work.html)는 이동 화면으로 보존한다.
    (out / se.PAGES["physics"]).write_text(se.work_page(api_base, sha, se.PAGES), encoding="utf-8")
    (out / se.WORK_FILE).write_text(se.redirect_page(se.PAGES["physics"]), encoding="utf-8")
    return [*se.PAGES.values(), studio_static.TEMPLATE_FILE, se.TOOLS_FILE, se.WORK_FILE]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sha", required=True, help="화면에 주입할 빌드 SHA(커밋)")
    ap.add_argument("--out", required=True, help="출력 폴더")
    ap.add_argument("--studio-server", default=os.environ.get("CONT_STUDIO_SERVER_URL", ""), help="Studio 서버 주소(비우면 시작 영역의 서버 필요 항목은 '서버 연결 필요'로 표시)")
    ap.add_argument("--assets-dir", default="", help="FAB 탐색 카드 참조 이미지 폴더(registry.json). 공개 번들에 넣어도 되는 자료만. 기본: 없음('참조 이미지 없음' 표시)")
    ap.add_argument("--api-base", default=os.environ.get("CONT_API_BASE", ""), help="서버 API 기준 주소(빈 값이면 서버 없음)")
    a = ap.parse_args(argv)
    files = build(a.sha, a.out, a.api_base, a.studio_server, a.assets_dir)
    print("written " + " ".join(files))
    return 0


if __name__ == "__main__":
    sys.exit(main())
