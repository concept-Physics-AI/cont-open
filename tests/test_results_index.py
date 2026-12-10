"""공통 결과 목록: 이미지·장면·구조·S8·고정을 기존 저장소에서 읽기만 해서 한 목록으로. 계산 호출 0회·변조/누락 표시·프로젝트 범위."""
import hashlib
import http.client
import json
import threading
import time

from cont.dialogue.s8_link import S8Store, _digest
from cont.dialogue.serve_studio import make_server
from cont.dialogue.studio_chat import StudioSession
from cont.fab import s8_pin as sp


def _rec(rid, rev=1, status="succeeded", project="prj-001"):
    c = [0.0, 0.01, 0.02]
    v = [350.0, 330.0, 300.0]
    return {"schema": "cont.s8.run/1", "record_id": rid, "project_id": project, "revision": rev, "release": "S8@0.1.2", "input": {}, "status": status, "run_id": "run-" + rid,
            "code_sha256": "c" * 64, "input_sha256": "i" * 64, "created_at": "2026-12-04T12:00:00Z", "finished_at": "2026-12-04T12:00:01Z", "coords": c, "values": v,
            "unit": "K", "coord_unit": "m", "display_sha256": _digest({"coords": c, "values": v}), "artifact": {"sha256": "a" * 64}, "history": [], "superseded": False,
            "validation": {"manufacturing_validated": False, "trained_model": False, "human_approval_required": True}}


def _serve(tmp_path):
    root = tmp_path / "chat"
    sess = StudioSession(None, root=root)
    srv = make_server(sess, 0, "", None, None)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def get(path):
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1])
        c.request("GET", path)
        x = c.getresponse()
        return x.status, json.loads(x.read() or b"{}")
    return srv, get, root, sess


def _image(root):
    d = root / "images"
    d.mkdir(parents=True, exist_ok=True)
    raw = b"\x89PNG-test-bytes"
    iid = "img-001-" + hashlib.sha256(raw).hexdigest()[:12]
    (d / (iid + ".png")).write_bytes(raw)
    return iid


def test_unified_list_reads_all_kinds_without_calling_engines(tmp_path):
    srv, get, root, sess = _serve(tmp_path)
    try:
        st = S8Store(root, sess.project_id)
        st.write(_rec("s8r-001", project=sess.project_id))
        pin = sp.pin_s8(root, sess.project_id, "s8r-001", st)
        iid = _image(root)
        before = (root / "s8_runs" / "calls.jsonl").exists()
        code, j = get("/api/results/all?limit=50")
        assert code == 200 and j["read_only"] is True and j["total"] == 3
        by = {r["kind"]: r for r in j["results"]}
        assert set(by) == {"image", "s8_run", "pin"} and j["counts"] == {"image": 1, "s8_run": 1, "pin": 1}
        assert by["s8_run"]["calculated"] is True and by["pin"]["calculated"] is True and by["image"]["calculated"] is False   # 생성 이미지는 계산 결과가 아니다
        assert by["image"]["ref"]["id"] == iid and by["pin"]["ref"]["id"] == pin["pin_id"] and by["pin"]["source_record_id"] == "s8r-001"
        assert by["image"]["kind_label"] == "생성 이미지" and by["s8_run"]["kind_label"] == "열전도 계산(엔진)"
        assert all(r["ref"]["project_id"] == sess.project_id for r in j["results"])
        assert (root / "s8_runs" / "calls.jsonl").exists() == before                   # 목록을 읽어도 엔진 호출 기록이 늘지 않는다
        assert "tmp_path" not in json.dumps(j) and str(tmp_path) not in json.dumps(j)  # 로컬 경로 비노출
    finally:
        srv.shutdown()


def test_unified_list_marks_tampered_and_missing_instead_of_showing_them_as_ok(tmp_path):
    srv, get, root, sess = _serve(tmp_path)
    try:
        st = S8Store(root, sess.project_id)
        st.write(_rec("s8r-001", project=sess.project_id))
        st.write(_rec("s8r-002", project=sess.project_id))
        p = root / "s8_runs" / "s8r-002.json"
        doc = json.loads(p.read_text(encoding="utf-8"))
        doc["body"]["values"][0] = 999.0
        p.write_text(json.dumps(doc), encoding="utf-8")                                # 값만 바꾼 변조
        pin = sp.pin_s8(root, sess.project_id, "s8r-001", st)
        pf = root / "fab_pins" / (pin["pin_id"] + ".json")
        pd = json.loads(pf.read_text(encoding="utf-8"))
        pd["body"]["record"]["values"][0] = 1.0
        pf.write_text(json.dumps(pd), encoding="utf-8")                                # 고정 본문 변조
        iid = _image(root)
        (root / "images" / (iid + ".png")).write_bytes(b"changed")                    # 이미지 파일이 바뀜 → 복구 대상에서도 빠진다
        code, j = get("/api/results/all?kinds=s8_run,pin&limit=50")
        assert code == 200 and j["kinds"] == ["s8_run", "pin"]
        s8 = {r["ref"]["id"]: r for r in j["results"] if r["kind"] == "s8_run"}
        assert s8["s8r-001"]["status"] == "ok" and s8["s8r-002"]["status"] == "tampered" and s8["s8r-002"]["open"] is None and s8["s8r-002"]["calculated"] is False
        pins = [r for r in j["results"] if r["kind"] == "pin"]
        assert len(pins) == 1 and pins[0]["status"] == "hash_mismatch" and pins[0]["open"] is None
    finally:
        srv.shutdown()


def test_kinds_filter_paging_and_bad_params(tmp_path):
    srv, get, root, sess = _serve(tmp_path)
    try:
        st = S8Store(root, sess.project_id)
        for i in range(1, 4):
            st.write(_rec("s8r-%03d" % i, project=sess.project_id))
            time.sleep(0.02)
        code, a = get("/api/results/all?kinds=s8_run&limit=2&offset=0")
        code2, b = get("/api/results/all?kinds=s8_run&limit=2&offset=2")
        assert code == code2 == 200 and a["total"] == 3 and len(a["results"]) == 2 and len(b["results"]) == 1
        ids = [r["ref"]["id"] for r in a["results"] + b["results"]]
        assert ids == ["s8r-003", "s8r-002", "s8r-001"]                                 # 최신 순
        assert get("/api/results/all?kinds=pin")[1]["total"] == 0
        assert get("/api/results/all?kinds=nope")[0] == 400                          # 알 수 없는 종류는 거절
        assert get("/api/results/all?limit=x")[0] == 400
    finally:
        srv.shutdown()


def test_list_reads_do_not_create_storage(tmp_path):
    srv, get, root, sess = _serve(tmp_path)
    try:
        before = sorted(p.name for p in root.rglob("*")) if root.exists() else []
        assert get("/api/results/all")[0] == 200
        after = sorted(p.name for p in root.rglob("*")) if root.exists() else []
        assert before == after                                                         # 읽기 전용: 폴더·파일을 만들지 않는다
    finally:
        srv.shutdown()
