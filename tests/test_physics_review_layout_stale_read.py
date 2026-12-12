"""검토 창을 고른 직후, 그보다 먼저 보낸 대상 조회가 늦게 도착해도 방금 고른 창이 다시 접히지 않는다.

CI(#188 체크아웃 97a921c)의 H03 시험이 준비 단계에서 멈춘 자리: 조건 저장 뒤의 조회가 돌아오기 전에 다른 검토를 고르면,
창 배치 저장이 먼저 끝나고 옛 조회가 뒤에 도착해 배치를 저장 전 상태로 되돌렸다(고른 창이 요약 줄로 접힌 채 남음).
"""
import pytest

from test_physics_review_flow import _new, _open, br, gw, plate_file  # noqa: F401

pytestmark = pytest.mark.browser


class StaleGets:
    """대상 조회를 그 시점의 서버 내용으로 받아 두었다가, 풀어 줄 때 그 옛 내용을 전달한다."""

    def __init__(self, pg):
        self.pg, self.on, self.held = pg, False, []
        pg.route(lambda u: "/api/target" in u, self._h)

    def _h(self, route):
        if route.request.method == "GET" and self.on:
            self.held.append((route, route.fetch()))
        else:
            route.continue_()

    def wait(self, n):
        for _ in range(200):
            if len(self.held) >= n:
                return
            self.pg.wait_for_timeout(50)
        raise AssertionError(f"조회 {n}건을 붙잡지 못함: {len(self.held)}")

    def release(self):
        self.on = False
        for route, resp in self.held:
            route.fulfill(response=resp)
        self.held = []


@pytest.mark.parametrize("floating", [False, True])
def test_a_read_sent_before_i_picked_a_review_does_not_fold_it_back_when_it_arrives_late(gw, br, plate_file, floating):
    x, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    r1 = _new(x, by["hole.1"], False, floating)
    r2 = _new(x, by["top"], False, floating)                                                  # 지금 활성은 r2
    x.click(f".grchip[data-review='{r1}']")
    x.wait_for_function("(r)=>window.__gen.W.T.layout.active===r", arg=r1, timeout=10000)
    x.wait_for_timeout(600)
    g = StaleGets(x)
    g.on = True
    x.evaluate("()=>{window.__gen.reload()}")                                                 # 저장 뒤의 조회에 해당(활성 r1을 담은 응답)
    g.wait(1)
    with x.expect_response(lambda r: r.request.method == "POST" and '"review_layout"' in (r.request.post_data or ""), timeout=15000):
        x.click(f".grchip[data-review='{r2}']")                                              # 사용자가 r2를 고른다
    x.wait_for_function("(r)=>window.__gen.W.T.layout.active===r", arg=r2, timeout=10000)
    g.release()                                                                               # 옛 조회가 이제 도착
    x.wait_for_timeout(1500)
    st = x.evaluate("(r)=>({active:window.__gen.W.T.layout.active,rev:window.__gen.W.T.layout.rev,detail:(document.getElementById('grevdetail')||{dataset:{}}).dataset.review||null,win:(document.querySelector(\".grw[data-review='\"+r+\"']\")||{dataset:{}}).dataset.collapsed||null})", r2)
    print("LAYOUT-STALE", floating, st)
    assert st["active"] == r2, st                                                             # 고른 검토가 그대로 활성
    if floating:
        assert st["win"] == "false" and x.is_visible(f".grw[data-review='{r2}'] .grbody"), st   # 창이 다시 접히지 않는다
    else:
        assert st["detail"] == r2, st
    srv = x.evaluate("()=>fetch(location.pathname.replace(/\\/?$/,'')+'-api/api/target?id='+window.__gen.W.T.target_id+'&project=prj-rv').then(r=>r.json()).then(j=>j.layout.active).catch(e=>String(e))")
    print("LAYOUT-STALE-SERVER", srv)
    assert not errs
