"""이름 붙인 검토(같은 CAD 개정을 가리키는 독립 세션 묶음): 만들기·복제는 계산하지 않고, 조건 변경은 그 검토만 오래됨으로 만들며, 비교는 같은 형상·단위일 때만 차이를 낸다.
합성 데이터·테스트용 응답. 실제 모델 확인이 아니다."""
import hashlib
import http.client
import json
import threading

import pytest

from test_beam_link_contract import env, stated, studio, _create, Counting, NoGen  # noqa: F401
from cont.view.phys3d import chat, data, link_open, reviews, session
from cont.view.phys3d.server import make_server

P = "prj-001"


@pytest.fixture
def calls(monkeypatch):
    c = {"beam": 0, "heat": 0}
    ob, oh = data.beam_payload, data.heat_payload
    monkeypatch.setattr(data, "beam_payload", lambda p: (c.__setitem__("beam", c["beam"] + 1), ob(p))[1])
    monkeypatch.setattr(data, "heat_payload", lambda p: (c.__setitem__("heat", c["heat"] + 1), oh(p))[1])
    return c


def _open(s, rec, e=210000):
    seed = s.physics_seed(rec["id"], "http://127.0.0.1:8770")
    _, out = link_open.handle({"mode": "start", "project": P, "seed": seed, "set": {"e_mpa": e}, "confirm": ["support", "unit", "width", "depth", "load_at"]})
    assert out["opened"], out
    return out


def _calc(sid, **chg):
    """명시적 계산을 흉내 낸다: 서버 계산 진입점으로 결과를 만들고 세션에 현재 결과로 저장한다."""
    body = session.load(sid)
    st = body["state"]
    st.pop("restore_check", None); st.pop("saved_result", None)       # 화면은 이 값들을 보내지 않는다(서버가 읽을 때 덧붙인 것)
    params = {**st["params"]["beam"], **chg}
    st["params"]["beam"] = params
    ref = session.record_result("beam", dict(params), data.beam_payload(dict(params)))
    st["result_refs"] = {"current": ref}
    session.save(st, sid, body["revision"])


def _change(sid, **chg):
    body = session.load(sid)
    st = body["state"]
    st.pop("restore_check", None); st.pop("saved_result", None)
    st["params"]["beam"] = {**st["params"]["beam"], **chg}
    refs = st.get("result_refs") or {}
    if refs.get("current"):
        st["result_refs"] = {"current_prior": refs["current"]}               # 화면은 조건이 바뀌면 현재 결과를 '이전 조건의 마지막 유효 결과'로 옮겨 저장한다
    session.save(st, sid, body["revision"])


def test_opening_a_beam_registers_one_named_review_without_computing(stated, calls):
    s, rec, _ = stated
    out = _open(s, rec)
    assert out["review"]["name"] == "검토 1" and out["review"]["review_id"].startswith("rvw-") and out["review"]["session_id"] == out["session"]["id"]
    assert out["review"]["has_result"] is False and out["review"]["target_id"] and out["review"]["geometry"]["id"] == rec["id"]
    assert calls == {"beam": 0, "heat": 0}                                                    # 열기·담기는 계산하지 않는다
    again = reviews.add(P, out["session"]["id"], "다른 이름")                                     # 같은 세션을 다시 담아도 늘지 않는다(멱등)
    assert again["created"] is False and len(reviews.list_reviews(P)["reviews"]) == 1


def test_clone_copies_conditions_not_results_and_keeps_origin(stated, calls):
    s, rec, _ = stated
    a = _open(s, rec)
    _calc(a["session"]["id"])
    n0 = calls["beam"]
    c = reviews.clone(P, a["review"]["review_id"], "하중 변경안")["review"]
    assert calls["beam"] == n0                                                                # 복제는 계산하지 않는다
    assert c["session_id"] != a["session"]["id"] and c["has_result"] is False and c["name"] == "하중 변경안"
    assert c["cloned_from"]["review_id"] == a["review"]["review_id"] and c["cloned_from"]["session_id"] == a["session"]["id"]
    assert c["geometry"] == a["review"]["geometry"]                                           # CAD 개정은 같은 참조를 공유한다
    cs = session.load(c["session_id"])["state"]
    asd = session.load(a["session"]["id"])["state"]
    assert cs["params"] == asd["params"] and "result_refs" not in cs                          # 조건은 복사, 결과는 가져오지 않는다
    assert (session.load(a["session"]["id"])["state"].get("result_refs") or {}).get("current")   # 원본 검토의 결과는 그대로


def test_changing_one_review_marks_only_that_review_stale(stated, calls):
    s, rec, _ = stated
    a = _open(s, rec)
    sa = a["session"]["id"]
    _calc(sa)
    b = reviews.clone(P, a["review"]["review_id"], "B")["review"]
    _calc(b["session_id"], load_n=3000.0)
    lst = {r["name"]: r for r in reviews.list_reviews(P)["reviews"]}
    assert lst["검토 1"]["validity"] == "valid" and lst["B"]["validity"] == "valid"
    _change(b["session_id"], load_n=4000.0)                                                   # B의 조건만 바꿈(재계산 없음)
    n0 = calls["beam"]
    lst = {r["name"]: r for r in reviews.list_reviews(P)["reviews"]}
    assert lst["B"]["validity"] == "stale" and lst["B"]["recompute_needed"] is True
    assert lst["검토 1"]["validity"] == "valid" and lst["검토 1"]["recompute_needed"] is False     # A는 영향 없음
    assert calls["beam"] == n0                                                                # 오래됨 판정은 계산하지 않는다
    assert session.load(sa)["state"]["params"]["beam"]["load_n"] == 1500.0


def test_compare_gives_difference_only_when_comparable(stated, calls):
    s, rec, _ = stated
    a = _open(s, rec)
    _calc(a["session"]["id"])
    b = reviews.clone(P, a["review"]["review_id"], "B")["review"]
    _calc(b["session_id"], load_n=3000.0)
    n0 = calls["beam"]
    r = reviews.compare(P, a["review"]["review_id"], b["review_id"])
    assert calls["beam"] == n0 and r["read_only"] is True
    assert r["comparable"] is True and r["difference"]["unit"] == "mm"
    assert r["difference"]["b_minus_a"] == pytest.approx(r["b"]["max_deflection_mm"] - r["a"]["max_deflection_mm"]) and r["b"]["max_deflection_mm"] > r["a"]["max_deflection_mm"]
    assert "보간하지 않았습니다" in r["difference"]["basis"]
    _change(b["session_id"], load_n=5000.0)                                                   # B가 오래됨 → 차이를 내지 않는다
    r2 = reviews.compare(P, a["review"]["review_id"], b["review_id"])
    assert r2["comparable"] is False and "difference" not in r2 and any("B의 결과가 현재 조건의 결과가 아닙니다" in w for w in r2["why_not"])
    c = reviews.clone(P, a["review"]["review_id"], "결과 없음")["review"]
    r3 = reviews.compare(P, a["review"]["review_id"], c["review_id"])
    assert r3["comparable"] is False and any("저장 결과가 없습니다" in w for w in r3["why_not"])
    with pytest.raises(reviews.ReviewError):
        reviews.compare(P, a["review"]["review_id"], a["review"]["review_id"])


def test_compare_refuses_different_geometry_revision(stated, calls, tmp_path):
    s, rec, prov = stated
    a = _open(s, rec)
    _calc(a["session"]["id"])
    prov.r = [_create(length=800, load_n=1500)]
    rec2 = s.turn("길이 800 보에 1500N").data["structure"]                                       # 다른 Studio 결과(형상)
    b = _open(s, rec2)
    _calc(b["session"]["id"])
    r = reviews.compare(P, a["review"]["review_id"], b["review"]["review_id"])
    assert r["comparable"] is False and any("형상 개정이 다릅니다" in w or "대상이 다릅니다" in w for w in r["why_not"]) and "difference" not in r


def test_project_scope_names_ids_and_unreadable_file(stated, calls):
    s, rec, _ = stated
    a = _open(s, rec)
    with pytest.raises(reviews.ReviewError) as e:
        reviews.add("prj-009", a["session"]["id"], "남의 프로젝트")                                   # 다른 프로젝트로는 담을 수 없다(내용 노출 없음)
    assert e.value.http == 403
    assert reviews.list_reviews("prj-009")["reviews"] == []
    with pytest.raises(reviews.ReviewError):
        reviews.add(P, "0" * 16, "없는 세션")
    for bad in ("", "  ", "x" * 61, 5):
        with pytest.raises(reviews.ReviewError):
            reviews.rename(P, a["review"]["review_id"], bad)
    with pytest.raises(reviews.ReviewError):
        reviews.list_reviews("../etc")
    p = reviews._dir() / (P + ".json")
    raw = p.read_bytes()
    p.write_bytes(b"{broken")
    with pytest.raises(reviews.ReviewError) as e:
        reviews.list_reviews(P)
    assert e.value.http == 422 and p.read_bytes() == b"{broken"                                # 읽기 실패가 파일을 고치거나 지우지 않는다
    p.write_bytes(raw)


def test_reads_never_write_and_rename_remove_keep_sessions(stated, calls):
    s, rec, _ = stated
    a = _open(s, rec)
    rid, sid = a["review"]["review_id"], a["session"]["id"]
    p = reviews._dir() / (P + ".json")
    before = hashlib.sha256(p.read_bytes()).hexdigest()
    reviews.list_reviews(P)
    assert hashlib.sha256(p.read_bytes()).hexdigest() == before
    assert reviews.rename(P, rid, "기준안")["review"]["name"] == "기준안"
    sp = session._path(sid)
    raw = sp.read_bytes()
    reviews.remove(P, rid)
    assert sp.read_bytes() == raw and reviews.list_reviews(P)["reviews"] == []                # 목록에서만 빠지고 세션 파일은 그대로


def test_review_cap_and_http_api(stated, calls):
    s, rec, _ = stated
    a = _open(s, rec)
    srv = make_server(0, "rev-test", None)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def call(m, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1])
        c.request(m, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"} if body is not None else {})
        x = c.getresponse()
        return x.status, json.loads(x.read() or b"{}")
    try:
        code, j = call("GET", "/api/reviews?project=" + P)
        assert code == 200 and [r["name"] for r in j["reviews"]] == ["검토 1"]
        code, j = call("POST", "/api/reviews", {"op": "clone", "project": P, "review_id": a["review"]["review_id"], "name": "복제"})
        assert code == 201 and j["review"]["cloned_from"]["review_id"] == a["review"]["review_id"]
        assert call("POST", "/api/reviews", {"op": "nope"})[0] == 400
        assert call("GET", "/api/reviews?project=../x")[0] == 400
        for i in range(reviews.MAX_REVIEWS - 2):
            assert call("POST", "/api/reviews", {"op": "clone", "project": P, "review_id": a["review"]["review_id"], "name": "c%d" % i})[0] == 201
        code, j = call("POST", "/api/reviews", {"op": "clone", "project": P, "review_id": a["review"]["review_id"], "name": "넘침"})
        assert code == 409 and "까지입니다" in j["error"]
        assert calls == {"beam": 0, "heat": 0}
    finally:
        srv.shutdown()
