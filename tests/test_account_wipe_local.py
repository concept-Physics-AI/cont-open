"""FB-107-R1: 계정 메뉴의 '이 기기에서 미저장 입력 지우고 로그아웃'이 지우는 범위.

지금 로그인한 계정의 브라우저 임시 보관분(조건 충돌 입력·검토 대화 초안·화면 상태)만 지운다. 다른 계정의 보관분, 사용자 범위가 없던 예전 보관분,
이 기능과 무관한 값은 남긴다. 계정 범위를 확인하지 못하면 아무것도 지우지 않는다. 서버에는 요청을 보내지 않는다(범위 조회 제외).
메뉴 자체는 HTTPS(로그인 앞단 뒤)에서만 보이므로, 여기서는 메뉴가 부르는 정리 함수를 직접 부른다.
"""
from __future__ import annotations

import json

import pytest

from test_physics_review_flow import br, gw  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser
ME, OTHER = "a" * 16, "b" * 16


def _rec(scope, val):
    return json.dumps({"v": 1, "scope": scope, "project": "p", "target": "tgt-1", "review": None, "val": val}, ensure_ascii=False)


SEED = {
    f"cont.gen.rdraft.{ME}.tgt-1.rvw-1": _rec(ME, "내 초안"),
    f"cont.gen.vstate.{ME}.tgt-1": _rec(ME, {"sel": 1}),
    "cont.gen.condconf.tgt-1": json.dumps({"v": 1, "scope": ME, "project": "p", "target": "tgt-1", "conf": {"mine": {"load": 3200}}, "form": {"load": 3250}}),
    f"cont.gen.rdraft.{OTHER}.tgt-2.rvw-2": _rec(OTHER, "다른 계정 초안"),
    f"cont.gen.vstate.{OTHER}.tgt-2": _rec(OTHER, {"sel": 2}),
    "cont.gen.condconf.tgt-2": json.dumps({"v": 1, "scope": OTHER, "project": "p", "target": "tgt-2", "conf": {"mine": {"load": 1}}, "form": {"load": 2}}),
    "cont.gen.draft.tgt-1.rvw-1": "예전 형식 초안",
    "cont.gen.view.tgt-1": json.dumps({"sel": 3}),
    "cont.project_name": "무관한 값",
}
MINE = [k for k in SEED if ME in k or k == "cont.gen.condconf.tgt-1"]


@pytest.mark.parametrize("scope", [ME, None])
def test_wipe_removes_only_this_accounts_local_items(gw, br, scope):
    ctx = br.new_context(viewport={"width": 1280, "height": 720})
    try:
        ctx.route("**/__scope", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps({"scope": scope})) if scope else r.fulfill(status=401, content_type="application/json", body="{}"))
        pg = ctx.new_page()
        posts = []
        pg.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)
        pg.goto(gw[0] + "/physics?project=prj-rv")
        pg.wait_for_function("window.__contMenu && typeof window.__contMenu.wipeMine==='function'", timeout=20000)
        pg.evaluate("o=>{localStorage.clear();for(const k in o)localStorage.setItem(k,o[k])}", SEED)
        n = pg.evaluate("window.__contMenu.wipeMine()")
        left = pg.evaluate("Object.keys(localStorage).sort()")
        if scope:
            assert n == 3 and left == sorted(k for k in SEED if k not in MINE), (n, left)           # 내 것 3개만 지웠다
            assert pg.evaluate("o=>Object.keys(o).filter(k=>localStorage.getItem(k)!==null).every(k=>localStorage.getItem(k)===o[k])", SEED)   # 남은 것은 값도 그대로
        else:
            assert n == -1 and left == sorted(SEED), (n, left)                                      # 계정을 확인하지 못하면 아무것도 지우지 않는다
        assert posts == []
    finally:
        ctx.close()
