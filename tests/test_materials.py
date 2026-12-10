"""Studio 자료: 올리기·형식 구분·질문 참조·저장·재열기, 프로젝트 A/B 분리, 다른 사용자 차단. 시험용 응답(모델 호출 없음)."""
import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from test_beam_link_contract import env, NoGen  # noqa: F401
from cont.dialogue import materials as mt
from cont.dialogue import studio_chat as sc
from cont.dialogue.serve_studio import make_server as studio_server
from cont_models.llm.base import LLMResponse

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
TXT = "부품 목록\nM8 볼트 4개\n하중 조건: 2000 N\n".encode("utf-8")


class Seeing:
    name = model = "seeing"

    def __init__(self, *replies):
        self.seen, self.r = [], list(replies)

    def complete(self, messages, **opts):
        self.seen.append(json.dumps([getattr(m, "content", m) for m in messages], ensure_ascii=False))
        return LLMResponse(self.r.pop(0) if self.r else "참조한 자료를 확인했습니다.", "seeing", "seeing")


def boot(tmp_path, name="u"):
    root = tmp_path / name
    root.mkdir(parents=True, exist_ok=True)
    prov = Seeing()
    s = sc.StudioSession(prov, root=root, generator=NoGen())
    st = studio_server(s, 0, "t")
    threading.Thread(target=st.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{st.server_port}", st, prov, root


def call(base, method, path, body=None, ctype="application/json", raw=None):
    data = raw if raw is not None else (json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None)
    req = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": ctype} if data is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            b = r.read()
            return r.status, (json.loads(b) if r.headers.get("Content-Type", "").startswith("application/json") else b)
    except urllib.error.HTTPError as e:
        b = e.read()
        try:
            return e.code, json.loads(b)
        except ValueError:
            return e.code, b


def upload(base, name, data, project=None):
    q = "?name=" + urllib.request.quote(name) + ("&project=" + project if project else "")
    return call(base, "POST", "/api/material" + q, raw=data, ctype="application/octet-stream")


def wait_turn(base, project, n=1, t=40):
    t0 = time.time()
    while time.time() - t0 < t:
        c, j = call(base, "GET", "/api/state" + ("?project=" + project if project else ""))
        if c == 200 and len(j.get("turns", [])) >= n and not (j.get("jobs") or {}).get("active"):
            return j
        time.sleep(0.3)
    raise AssertionError("대화가 끝나지 않았다")


def test_formats_supported_and_unsupported_are_told(tmp_path, env):  # noqa: F811
    base, st, _, _ = boot(tmp_path)
    try:
        code, rec = upload(base, "목록.txt", TXT)
        assert code == 201 and rec["material"]["kind"] == "text" and rec["created"] is True
        code, img = upload(base, "사진.png", PNG)
        assert code == 201 and img["material"]["kind"] == "image" and img["material"]["passes_content"] is False
        for nm, data, want in [("설계.pdf", b"%PDF-1.4", 415), ("모델.step", b"ISO-10303", 415), ("표.xlsx", b"PK", 415), ("가짜.png", b"not a png", 422),
                               ("이상.txt", b"\xff\xfe\x00bad", 422), ("깨짐.json", b"{oops", 422), ("noext", b"abc", 415)]:
            code, j = upload(base, nm, data)
            assert code == want and j["error"] and "올리지 않았" in j["error"], (nm, code, j)
        code, lst = call(base, "GET", "/api/materials")
        assert [m["name"] for m in lst["materials"]] == ["목록.txt", "사진.png"]                     # 거절한 것은 목록에 없다
        assert ".pdf" in lst["formats"]["unsupported"]["ext"] and ".txt" in lst["formats"]["text"]["ext"]
        code, again = upload(base, "목록 사본.txt", TXT)                                               # 같은 내용은 같은 자료
        assert code == 200 and again["created"] is False and again["material"]["id"] == rec["material"]["id"]
    finally:
        st.shutdown(); st.server_close()


def test_failed_save_is_not_listed_and_nothing_half_written(tmp_path, env, monkeypatch):  # noqa: F811
    store = mt.MaterialStore(tmp_path / "p")
    real = mt.os.replace

    def boom(a, b):
        if str(b).endswith("index.json"):
            raise OSError("disk full")
        return real(a, b)
    monkeypatch.setattr(mt.os, "replace", boom)
    with pytest.raises(mt.MaterialError) as e:
        store.add("a.txt", TXT)
    assert e.value.code == "save_failed" and store.list() == []
    monkeypatch.setattr(mt.os, "replace", real)
    assert store.add("a.txt", TXT)[1] is True and len(store.list()) == 1                          # 같은 파일을 다시 올리면 정상 저장


def test_select_ask_reference_result_save_reopen(tmp_path, env):  # noqa: F811
    base, st, prov, root = boot(tmp_path)
    try:
        mid = upload(base, "목록.txt", TXT)[1]["material"]["id"]
        iid = upload(base, "사진.png", PNG)[1]["material"]["id"]
        code, dr = call(base, "POST", "/api/draft", {"text": "자료의 하중 조건을 알려 주세요", "refs": [{"kind": "material", "id": mid}, {"kind": "material", "id": iid}]})
        assert code == 201 and all(r["status"] == "ok" for r in dr["refs"])
        code, j = call(base, "POST", "/api/turn", {"text": "자료의 하중 조건을 알려 주세요", "request_id": "r" * 16, "draft_id": dr["draft_id"]})
        assert code in (200, 202), j
        state = wait_turn(base, None)
        sent = prov.seen[-1]
        assert "하중 조건: 2000 N" in sent and "M8 볼트" in sent                                         # 텍스트 내용은 문맥에 들어갔다
        assert "PNG" not in sent and "본문 미제공" in sent                                              # 이미지 내용은 전달하지 않고, 읽지 못했다고 밝힌다
        ctx = state["turns"][-1]["data"]["draft_context"]
        assert [(c["kind"], c["name"], c["read"]) for c in ctx] == [("material", "목록.txt", True), ("material", "사진.png", False)]
    finally:
        st.shutdown(); st.server_close()
    # 서버를 새로 띄워 같은 폴더를 다시 연다: 질문·참조 기록과 자료 파일이 그대로다(모델을 다시 부르지 않는다)
    prov2 = Seeing()
    s2 = sc.StudioSession(prov2, root=root, generator=NoGen())
    st2 = studio_server(s2, 0, "t"); threading.Thread(target=st2.serve_forever, daemon=True).start()
    try:
        b2 = f"http://127.0.0.1:{st2.server_port}"
        code, j = call(b2, "GET", "/api/state")
        assert j["turns"][-1]["data"]["draft_context"][0]["name"] == "목록.txt" and prov2.seen == []
        assert [m["name"] for m in call(b2, "GET", "/api/materials")[1]["materials"]] == ["목록.txt", "사진.png"]
        code, body = call(b2, "GET", f"/api/material/{iid}/file")
        assert code == 200 and body == PNG
    finally:
        st2.shutdown(); st2.server_close()


def test_changed_file_after_pin_stops_the_turn_without_substituting(tmp_path, env):  # noqa: F811
    base, st, prov, root = boot(tmp_path)
    try:
        mid = upload(base, "목록.txt", TXT)[1]["material"]["id"]
        code, dr = call(base, "POST", "/api/draft", {"text": "읽어 주세요", "refs": [{"kind": "material", "id": mid}]})
        (root / "materials" / (mid + ".txt")).write_bytes(b"changed")                                    # 저장 뒤 파일이 바뀜
        code, j = call(base, "POST", "/api/turn", {"text": "읽어 주세요", "request_id": "q" * 16, "draft_id": dr["draft_id"]})
        assert code == 409 and j["code"] == "draft_invalid" and prov.seen == []                         # 접수하지 않고 모델도 부르지 않는다
    finally:
        st.shutdown(); st.server_close()


def test_project_a_b_are_separate_for_the_same_user(tmp_path, env):  # noqa: F811
    base, st, prov, root = boot(tmp_path)
    try:
        code, a = call(base, "GET", "/api/projects")
        pa = a["default"]
        code, nb = call(base, "POST", "/api/project", {"name": "프로젝트 B"})
        pb = nb["new_project"]["id"] if isinstance(nb["new_project"], dict) else nb["new_project"]
        assert pa != pb
        mid = upload(base, "목록.txt", TXT, pa)[1]["material"]["id"]
        assert call(base, "GET", "/api/materials?project=" + pa)[1]["materials"][0]["id"] == mid
        assert call(base, "GET", "/api/materials?project=" + pb)[1]["materials"] == []                   # B에는 A의 자료가 보이지 않는다
        assert call(base, "GET", f"/api/material/{mid}/file?project={pb}")[0] == 404
        code, j = call(base, "POST", "/api/draft", {"project": pb, "text": "A의 자료로 질문", "refs": [{"kind": "material", "id": mid}]})
        assert code == 400 and "확인되지 않는" in j["error"]                                              # B 질문에 A의 자료를 연결할 수 없다
        code, dra = call(base, "POST", "/api/draft", {"project": pa, "text": "A의 질문", "refs": [{"kind": "material", "id": mid}]})
        code, j = call(base, "POST", "/api/turn", {"project": pb, "text": "A 초안으로 B에 보내기", "request_id": "b" * 16, "draft_id": dra["draft_id"]})
        assert code == 409 and prov.seen == []                                                          # A의 초안을 B로 보낼 수 없다
    finally:
        st.shutdown(); st.server_close()


def test_other_user_cannot_read_or_reference_my_materials(tmp_path, env):  # noqa: F811
    base1, st1, _, _ = boot(tmp_path, "user1")
    base2, st2, prov2, _ = boot(tmp_path, "user2")
    try:
        mid = upload(base1, "비공개.txt", TXT)[1]["material"]["id"]
        assert call(base2, "GET", "/api/materials")[1]["materials"] == []
        assert call(base2, "GET", f"/api/material/{mid}/file")[0] == 404
        code, j = call(base2, "POST", "/api/draft", {"text": "남의 자료", "refs": [{"kind": "material", "id": mid}]})
        assert code == 400 and prov2.seen == []
        same = upload(base2, "비공개.txt", TXT)[1]["material"]["id"]                                       # 같은 내용을 올려도 내 폴더에 따로 저장된다
        assert same == mid and call(base2, "GET", f"/api/material/{mid}/file")[0] == 200
    finally:
        for x in (st1, st2):
            x.shutdown(); x.server_close()


def test_numeric_notice_names_the_material_only_when_every_number_is_in_it():
    from cont.dialogue.studio_chat import MATERIAL_NOTICE, NUMERIC_NOTICE, mark_numbers
    src = "지점 간격: 871 mm\n집중 하중: 1,399 N (중앙)"
    r, n = mark_numbers("간격 871 mm, 하중 1399 N 입니다.", src)
    assert n and r.endswith(MATERIAL_NOTICE) and NUMERIC_NOTICE not in r                      # 자료에 적힌 값
    r, n = mark_numbers("간격 871 mm, 하중 1500 N 입니다.", src)
    assert n and r.endswith(NUMERIC_NOTICE)                                                    # 하나라도 자료에 없으면 일반 표시
    r, n = mark_numbers("간격 871 mm 입니다.", "")
    assert n and r.endswith(NUMERIC_NOTICE)                                                    # 자료가 없으면 일반 표시
    r, n = mark_numbers("간격 87 mm 입니다.", src)
    assert n and r.endswith(NUMERIC_NOTICE)                                                    # 871 안의 87은 일치로 세지 않는다
    r, n = mark_numbers("숫자 없는 답변입니다.", src)
    assert not n
