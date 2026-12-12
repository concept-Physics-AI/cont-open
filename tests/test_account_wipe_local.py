"""FB-107-R1: 계정 메뉴의 '이 기기에서 이 프로젝트의 미저장 입력 지우고 로그아웃'이 지우는 범위.

지우는 것: 지금 로그인한 계정이 '지금 연 프로젝트'에서 남긴 브라우저 임시 보관분(조건 충돌 입력·검토별 조건 충돌 입력·검토 대화 초안·화면 상태).
남기는 것: 같은 계정의 다른 프로젝트, 다른 계정, 사용자 범위가 없던 예전 보관분, 이 기능과 무관한 값. 서버에는 쓰기 요청을 보내지 않는다.
지우지 않는 경우: 계정을 확인하지 못할 때, 이 화면을 연 계정과 지금 로그인한 계정이 다를 때(열어 둔 이전 계정의 탭).
메뉴 자체는 HTTPS(로그인 앞단 뒤)에서만 보이므로, 여기서는 메뉴가 부르는 정리 함수를 직접 부른다. 메뉴→확인→정리→로그아웃→재로그인은 격리 실행판에서 따로 조작한다.
"""
from __future__ import annotations

import json

import pytest

from test_physics_review_flow import br, gw  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser
ME, OTHER, PJ, PJ2 = "a" * 16, "b" * 16, "prj-rv", "prj-other"


def _rec(scope, project, val):
    return json.dumps({"v": 1, "scope": scope, "project": project, "target": "t", "review": None, "val": val}, ensure_ascii=False)


def _conf(scope, project):
    return json.dumps({"v": 1, "scope": scope, "project": project, "target": "t", "conf": {"mine": {"load": 3200}}, "form": {"load": 3250}})


SEED = {
    f"cont.gen.rdraft.{ME}.tgt-1.rvw-1": _rec(ME, PJ, "내 초안"),
    f"cont.gen.vstate.{ME}.tgt-1": _rec(ME, PJ, {"sel": 1}),
    f"cont.gen.rcconf.{ME}.tgt-1.rvw-1": _rec(ME, PJ, {"mine": {"load": 3200}}),
    "cont.gen.condconf.tgt-1": _conf(ME, PJ),
    f"cont.gen.rdraft.{ME}.tgt-9.rvw-9": _rec(ME, PJ2, "내 다른 프로젝트 초안"),
    f"cont.gen.vstate.{ME}.tgt-9": _rec(ME, PJ2, {"sel": 9}),
    "cont.gen.condconf.tgt-9": _conf(ME, PJ2),
    f"cont.gen.rdraft.{OTHER}.tgt-2.rvw-2": _rec(OTHER, PJ, "다른 계정 초안"),
    f"cont.gen.vstate.{OTHER}.tgt-2": _rec(OTHER, PJ, {"sel": 2}),
    "cont.gen.condconf.tgt-2": _conf(OTHER, PJ),
    "cont.gen.draft.tgt-1.rvw-1": "예전 형식 초안",
    "cont.gen.view.tgt-1": json.dumps({"sel": 3}),
    "cont.project_name": "무관한 값",
}
MINE = [k for k in SEED if (ME in k or k == "cont.gen.condconf.tgt-1") and "tgt-9" not in k]


@pytest.mark.parametrize("case", ["mine", "unconfirmed", "account-changed", "opened-unconfirmed"])
def test_wipe_removes_only_this_accounts_items_of_the_open_project(gw, br, case):
    who = {"scope": ME}
    ctx = br.new_context(viewport={"width": 1280, "height": 720})
    try:
        ctx.route("**/__scope", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps({"scope": who["scope"]})) if who["scope"] else r.fulfill(status=401, content_type="application/json", body="{}"))
        pg = ctx.new_page()
        posts = []
        pg.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)
        pg.goto(gw[0] + f"/physics?project={PJ}")
        pg.wait_for_function("window.__contMenu && typeof window.__contMenu.wipeMine==='function'", timeout=20000)
        pg.evaluate("o=>{localStorage.clear();for(const k in o)localStorage.setItem(k,o[k])}", SEED)
        if case == "opened-unconfirmed":                                                              # 화면을 열 때 계정을 확인하지 못했고 그 뒤에야 조회가 된다
            who["scope"] = None
            assert pg.evaluate("window.__contMenu.scope0()") is None
            who["scope"] = ME
        else:
            assert pg.evaluate("window.__contMenu.scope0()") == ME                                   # 이 화면을 연 계정
            who["scope"] = {"mine": ME, "unconfirmed": None, "account-changed": OTHER}[case]
        n = pg.evaluate("window.__contMenu.wipeMine()")
        left = pg.evaluate("Object.keys(localStorage).sort()")
        if case == "mine":
            assert len(MINE) == 4 and n == 4 and left == sorted(k for k in SEED if k not in MINE), (n, left)   # 이 계정·이 프로젝트의 4개만
            assert pg.evaluate("o=>Object.keys(o).filter(k=>localStorage.getItem(k)!==null).every(k=>localStorage.getItem(k)===o[k])", SEED)   # 남은 것은 값도 그대로
        else:
            assert n == -1 and left == sorted(SEED), (case, n, left)                                 # 아무것도 지우지 않는다(다른 계정의 것도)
        assert posts == []
    finally:
        ctx.close()
