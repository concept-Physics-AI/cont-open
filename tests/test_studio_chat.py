"""새 Studio 기본 대화: 중립 시작, 실제 LLM 호출 경로(가짜 공급자), 문맥 유지, 표시 규칙, 저장·복원, 서버.
여기의 공급자는 가짜(Canned)이며 실제 모델 시험이 아니다. 실제 모델 확인은 `dialogue.studio_eval`과 화면 인수 기록으로 따로 한다."""
import http.client
import json
import threading

import pytest

from cont.dialogue import studio_chat as sc
from cont.dialogue.serve_studio import make_server
from cont.llm.base import LLMResponse


class Canned:
    name = model = "canned"

    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def complete(self, messages, **opts):
        self.seen.append(messages)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return LLMResponse(r, "canned", "canned")


def texts(messages):
    return [(m.role, m.content) for m in messages]


def test_starts_without_target_and_greets_without_scene_content(tmp_path):
    s = sc.StudioSession(Canned("안녕하세요. 무엇을 함께 살펴볼까요?"), root=tmp_path)
    assert s.turns == [] and not any("볼트" in t.reply or "본딩" in t.reply for t in s.turns)
    t = s.turn("안녕")
    assert t.kind == "chat" and t.reply.startswith("안녕하세요")
    sent = texts(s.provider.seen[0])
    assert sent[-1] == ("user", "안녕")
    assert "연결 전" in sent[1][1] and "대화·일반 설명: 연결됨" in sent[1][1]            # 능력 표를 코드가 알려 준다
    assert "요청하지 않은 볼트·본딩" in sent[0][1]


def test_state_has_no_scene_and_capabilities_are_honest(tmp_path):
    st = sc.StudioSession(None, root=tmp_path).state_json()
    caps = {c["name"]: c["state"] for c in st["capabilities"]}
    assert caps["대화·일반 설명"] == "연결됨" and caps["이미지 만들기"] == "연결 전" and caps["물리 계산·그래프"] == "연결 전"
    assert "scene" not in json.dumps(st) and st["llm"] is None and caps["장면(3D·4D) 보기"] == "일부"
    for banned in ("볼트", "M10", "본딩"):
        assert banned not in json.dumps(st, ensure_ascii=False)                          # 능력 표 같은 화면 문구에도 시연 내용이 없다


def test_follow_up_carries_previous_turns_to_the_model(tmp_path):
    p = Canned("컵이 식는 것은 열이 주변으로 이동하기 때문입니다.", "공기와 닿는 면에서 가장 빨리 식습니다.")
    s = sc.StudioSession(p, root=tmp_path)
    s.turn("뜨거운 컵이 식는 이유가 궁금해.")
    s.turn("그럼 어디가 제일 빨리 식어?")
    second = texts(p.seen[1])
    assert ("user", "뜨거운 컵이 식는 이유가 궁금해.") in second and ("assistant", "컵이 식는 것은 열이 주변으로 이동하기 때문입니다.") in second
    assert second[-1] == ("user", "그럼 어디가 제일 빨리 식어?")


def test_numbers_with_physical_units_get_a_code_notice_but_plain_ones_do_not(tmp_path):
    s = sc.StudioSession(Canned("물은 보통 100°C에서 끓습니다.", "세 가지 방법이 있습니다.", "Pa 단위로 압력을 잰다."), root=tmp_path)
    a = s.turn("끓는점")
    assert a.reply.endswith(sc.NUMERIC_NOTICE) and a.data == {"numeric_notice": True}
    b = s.turn("방법")
    assert sc.NUMERIC_NOTICE not in b.reply and b.data == {}
    assert sc.NUMERIC_NOTICE not in s.turn("단위").reply                              # 숫자 없이 단위 이름만 있는 문장은 표시하지 않는다


def test_notice_is_not_added_twice_and_is_kept_in_history(tmp_path):
    reply, noted = sc.mark_numbers("250 MPa 정도입니다.\n" + sc.NUMERIC_NOTICE)
    assert not noted and reply.count(sc.NUMERIC_NOTICE) == 1


def test_provider_failure_empty_and_missing_provider_are_refused_and_stay_out_of_context(tmp_path):
    p = Canned(RuntimeError("down"), "  ", "정상 답입니다.", "이어서 답합니다.")
    s = sc.StudioSession(p, root=tmp_path)
    assert s.turn("하나").kind == "refused" and s.turn("둘").kind == "refused"
    assert s.turn("셋").kind == "chat"
    s.turn("넷")
    last = texts(p.seen[3])
    assert ("user", "하나") not in last and ("user", "둘") not in last and ("user", "셋") in last
    none = sc.StudioSession(None, root=tmp_path / "x").turn("안녕")
    assert none.kind == "refused" and none.reply == sc.UNCONNECTED_REPLY


def test_empty_input_is_not_recorded_and_long_input_is_cut(tmp_path):
    s = sc.StudioSession(Canned("네."), root=tmp_path)
    assert s.turn("   ").kind == "refused" and s.turns == []
    s.turn("가" * 2000)
    assert len(s.turns[0].text) == sc.MAX_TEXT


def test_code_block_wrapped_reply_is_unwrapped_and_reply_is_capped():
    assert sc._clean_reply("```\n안녕하세요\n```") == "안녕하세요"
    assert len(sc._clean_reply("가" * 9000)) == sc.MAX_REPLY and sc._clean_reply(None) == ""


def test_conversation_is_saved_and_restored_on_reopen(tmp_path):
    s = sc.StudioSession(Canned("안녕하세요.", "원리를 설명합니다."), root=tmp_path)
    s.turn("안녕")
    s.turn("설명해줘")
    again = sc.StudioSession(Canned("이어서입니다."), root=tmp_path)
    assert [t.to_dict() for t in again.turns] == [t.to_dict() for t in s.turns]
    again.turn("계속")
    assert ("user", "안녕") in texts(again.provider.seen[0])                              # 복원한 대화가 다음 말의 문맥이 된다
    assert not list(tmp_path.glob("*.tmp"))


def test_broken_or_foreign_conversation_file_is_reported_not_overwritten(tmp_path):
    (tmp_path / sc.FILE).write_text("{깨짐", encoding="utf-8")
    with pytest.raises(sc.StudioChatError):
        sc.StudioSession(Canned("x"), root=tmp_path)
    assert (tmp_path / sc.FILE).read_text(encoding="utf-8") == "{깨짐"
    (tmp_path / sc.FILE).write_text(json.dumps({"schema": 9, "turns": []}), encoding="utf-8")
    with pytest.raises(sc.StudioChatError):
        sc.StudioSession(Canned("x"), root=tmp_path)


def call(srv, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
    h = {"Content-Type": "application/json", **(headers or {})} if method == "POST" else dict(headers or {})
    c.request(method, path, json.dumps(body) if body is not None else None, h)
    r = c.getresponse()
    data = r.read()
    c.close()
    try:
        return r.status, json.loads(data)
    except ValueError:
        return r.status, data.decode("utf-8")


@pytest.fixture
def stop():
    servers = []
    yield servers.append
    for s in servers:
        s.shutdown()
        s.server_close()


def serve(tmp_path, provider, stop, build=""):
    srv = make_server(sc.StudioSession(provider, root=tmp_path), 0, build)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    stop(srv)
    return srv


def test_page_is_neutral_and_shows_build_environment_and_capabilities(tmp_path, stop):
    srv = serve(tmp_path, Canned("안녕하세요."), stop, build="검토본-테스트")
    st, page = call(srv, "GET", "/")
    assert st == 200 and "ConT" in page and "Studio" in page
    for banned in ("볼트", "M10", "본딩", "추천 문구", "미리 만든 대화"):
        assert banned not in page                                                       # 요청하지 않은 시연 내용을 첫 화면에 넣지 않는다
    st, state = call(srv, "GET", "/api/state")
    assert state["build"] == "검토본-테스트" and state["llm"] == "canned" and state["turns"] == []
    assert {c["state"] for c in state["capabilities"]} == {"연결됨", "연결 전", "일부"}


def test_turn_endpoint_greets_continues_and_rejects_bad_requests(tmp_path, stop):
    srv = serve(tmp_path, Canned("안녕하세요.", "이어서 답합니다."), stop)
    st, r = call(srv, "POST", "/api/turn", {"wait": True, "text": "안녕"})
    assert st == 200 and r["turn"]["kind"] == "chat" and len(r["turns"]) == 1
    st, r = call(srv, "POST", "/api/turn", {"wait": True, "text": "그다음은?"})
    assert st == 200 and len(r["turns"]) == 2
    assert call(srv, "POST", "/api/turn", {"wait": True, "text": "  "})[0] == 400
    assert call(srv, "POST", "/api/turn", {"x": 1})[0] == 400
    assert call(srv, "POST", "/api/turn", {"wait": True, "text": "안녕"}, {"Origin": "http://evil.example"})[0] == 400
    assert call(srv, "POST", "/api/other", {"text": "안녕"})[0] == 404


def test_form_posts_without_json_content_type_are_rejected(tmp_path, stop):
    srv = serve(tmp_path, Canned("x"), stop)
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
    c.request("POST", "/api/turn", "text=hi", {"Content-Type": "application/x-www-form-urlencoded"})
    assert c.getresponse().status == 400


def test_second_turn_is_queued_not_rejected_while_the_first_is_answering(tmp_path, stop):
    gate, started = threading.Event(), threading.Event()

    class Slow(Canned):
        def complete(self, messages, **opts):
            started.set()
            gate.wait(5)
            return super().complete(messages, **opts)

    srv = serve(tmp_path, Slow("첫 답", "둘째 답"), stop)
    st, a = call(srv, "POST", "/api/turn", {"text": "하나", "request_id": "req-aaaaaaaa"})
    assert st == 202 and started.wait(5)
    st, b = call(srv, "POST", "/api/turn", {"text": "둘", "request_id": "req-bbbbbbbb"})
    assert st == 202 and b["job"]["status"] == "queued"                                     # 두 번째는 거절이 아니라 대기열에 들어간다
    gate.set()
    done = srv.studio_app.jobs.wait(b["job"]["job_id"], 10)
    assert done["status"] == "completed" and [t["text"] for t in call(srv, "GET", "/api/state")[1]["turns"]] == ["하나", "둘"]


def test_eval_harness_checks_rules_with_a_scripted_provider():
    from cont.dialogue import studio_eval as ev
    cfg = {"cases": [{"id": "ok", "turns": [{"say": "안녕", "not_has": ["볼트"], "has_any": ["안녕"]}]},
                     {"id": "bad_scene", "turns": [{"say": "안녕", "not_has": ["볼트"]}]},
                     {"id": "bad_regex", "turns": [{"say": "계산", "not_regex": ["\\d+\\s*도"]}]}]}
    p = Canned("안녕하세요.", "안녕하세요, 볼트 결과를 보여 드릴게요.", "5분 뒤는 63 도입니다.")
    res = ev.run(p, cfg)
    assert res["passed"] == 1 and res["per_case"]["ok"]["passed"] == 1 and res["per_case"]["bad_scene"]["passed"] == 0 and res["per_case"]["bad_regex"]["passed"] == 0
    assert res["meta"]["code_sha"] and "model_location" in res["meta"]
    assert ev.check_turn(sc.StudioTurn("x", "refused", "실패"), {}) != []                  # 거절은 통과가 아니다


def test_three_workspaces_are_reachable_from_one_server_with_a_shared_switcher(tmp_path, stop):
    srv = serve(tmp_path, Canned("x"), stop)
    titles = {}
    for path, key in (("/", "Studio"), ("/physics", "Physics"), ("/fab", "FAB")):
        st, page = call(srv, "GET", path)
        assert st == 200
        titles[path] = page
        assert 'aria-current="page"' in page and f'aria-current="page" href="{path}">{key}</a>' in page      # 지금 화면이 표시된다
        for href in ('href="/"', 'href="/physics"', 'href="/fab"'):
            assert href in page                                                                                    # 세 탭이 모두 같은 서버 안으로 이동한다
    assert call(srv, "GET", "/index.html")[0] == 200 and call(srv, "GET", "/other")[0] == 404


def test_mockups_say_they_are_mockups_and_never_show_numbers_or_scene_words(tmp_path, stop):
    from cont.view.workspaces import FEATURES
    srv = serve(tmp_path, Canned("x"), stop)
    for path in ("/physics",):
        page = call(srv, "GET", path)[1]
        assert "화면 시안입니다" in page and "동작하지 않으며" in page
        for banned in ("볼트", "M10", "본딩", "미리 만든 대화"):
            assert banned not in page
        assert " MPa" not in page and "°C" not in page                                                              # 계산 전에는 수치를 보여 주지 않는다
        assert page.count("disabled") >= 4                                                                         # 입력·버튼이 실제로 비활성
    assert all(state == "연결 전" for feats in FEATURES.values() for _, state, _ in feats)                          # 아직 연결된 시안 기능은 없다
    assert "결과 모음" in call(srv, "GET", "/")[1]                                                               # 오른쪽에 떠 있던 결과 영역은 없어지고 결과 모음·확대 보기로 대체


# ---- 이미지 (가짜 생성기 시험이며 실제 이미지 생성 시험이 아니다) ----
from cont.generation import GenerationError, get_generator  # noqa: E402


IMG = json.dumps({"make_image": {"prompt": "a hot ceramic cup on a table with steam"}})


def test_image_request_makes_a_saved_traceable_image_and_labels_the_fake(tmp_path):
    s = sc.StudioSession(Canned("컵이 식는 이유 설명", IMG), root=tmp_path, generator=get_generator("fake"))
    s.turn("컵이 식는 이유가 궁금해")
    t = s.turn("그림으로 보여줘")
    assert t.kind == "image"
    r = t.data["image"]
    assert r["real"] is False and r["prompt"].startswith("a hot ceramic cup") and r["saved"] and r["id"].startswith("img-001-") and r["id"].endswith(r["sha256"][:12])
    assert sc.FAKE_NOTE in t.reply and sc.IMAGE_NOTE in t.reply                           # 테스트 모드의 그림이라고 코드가 표시한다
    assert (tmp_path / "images" / (r["id"] + ".png")).read_bytes()[:4] == b"\x89PNG"
    assert s.image_bytes(r["id"]).startswith(b"\x89PNG")


def test_image_rule_and_capability_are_given_to_the_model_only_when_a_generator_exists(tmp_path):
    with_g = Canned("x")
    sc.StudioSession(with_g, root=tmp_path / "a", generator=get_generator("fake")).turn("안녕")
    sent = texts(with_g.seen[0])
    assert "make_image" in sent[0][1] and "이미지 만들기: 테스트 모드" in sent[1][1]
    without = Canned("x")
    sc.StudioSession(without, root=tmp_path / "b").turn("안녕")
    assert "make_image" not in texts(without.seen[0])[0][1] and "이미지 만들기: 연결 전" in texts(without.seen[0])[1][1]


def test_image_json_is_plain_text_when_no_generator_is_connected(tmp_path):
    s = sc.StudioSession(Canned(IMG), root=tmp_path)                                       # 생성기가 없으면 JSON을 이미지 요청으로 해석하지 않는다
    t = s.turn("그림으로 보여줘")
    assert t.kind == "chat" and (tmp_path / "images").exists() is False


def test_bad_image_requests_are_refused_without_files(tmp_path):
    g = get_generator("fake")
    s = sc.StudioSession(Canned(json.dumps({"make_image": {"prompt": "  "}}), json.dumps({"make_image": "x"}), '{"other": 1}'), root=tmp_path, generator=g)
    assert s.turn("그려줘").kind == "refused" and s.turn("그려줘").kind == "refused"
    assert s.turn("그려줘").kind == "chat"                                                 # make_image가 없는 JSON은 일반 답
    assert not (tmp_path / "images").exists()


def test_generator_failure_is_refused_and_after_hook_still_runs(tmp_path):
    calls = []

    class Boom:
        name, real = "boom", True

        def generate(self, req):
            raise GenerationError("no CUDA GPU")

    s = sc.StudioSession(Canned(IMG), root=tmp_path, generator=Boom(), before_image=lambda: calls.append("before"), after_image=lambda: calls.append("after"))
    t = s.turn("그려줘")
    assert t.kind == "refused" and "이미지를 만들지 못했습니다" in t.reply and calls == ["before", "after"]
    assert not (tmp_path / "images").exists() and "image" not in t.data


def test_before_hook_failure_is_reported_but_generation_is_still_tried(tmp_path):
    def bad():
        raise OSError("ollama down")

    s = sc.StudioSession(Canned(IMG), root=tmp_path, generator=get_generator("fake"), before_image=bad)
    assert s.turn("그려줘").kind == "image"


def test_non_png_output_is_not_written(tmp_path):
    from cont.generation import ImageResult

    class Bad:
        name, real = "bad", True

        def generate(self, req):
            return ImageResult(png=b"not a png", width=64, height=64, model="bad", weights="w", seed=1, real=True)

    s = sc.StudioSession(Canned(IMG), root=tmp_path, generator=Bad())
    assert s.turn("그려줘").kind == "refused" and not (tmp_path / "images").exists()


def test_image_is_restored_on_reopen_and_a_changed_file_is_not_served(tmp_path):
    g = get_generator("fake")
    s = sc.StudioSession(Canned(IMG), root=tmp_path, generator=g)
    iid = s.turn("그려줘").data["image"]["id"]
    again = sc.StudioSession(Canned("x"), root=tmp_path, generator=g)
    assert again.turns[0].kind == "image" and again.image_bytes(iid) == s.image_bytes(iid)       # 재열기에서 같은 파일
    (tmp_path / "images" / (iid + ".png")).write_bytes(b"\x89PNG tampered")
    assert again.image_bytes(iid) is None
    assert again.image_bytes("img-999-aaaaaaaaaaaa") is None and again.image_bytes("../../etc/passwd") is None


def test_second_image_gets_the_next_number_and_image_reply_is_in_the_following_context(tmp_path):
    p = Canned(IMG, "이전 그림을 설명합니다.")
    s = sc.StudioSession(p, root=tmp_path, generator=get_generator("fake"))
    s.turn("그려줘")
    s.turn("방금 그림 설명해줘")
    ctx = texts(p.seen[1])
    assert any(r == "assistant" and c.startswith(s.turns[0].reply) and "요청 묘사:" in c for r, c in ctx)   # 이미지 턴의 코드 답과 만들 때 쓴 묘사가 문맥에 들어간다
    assert "픽셀은 볼 수 없다" in ctx[0][1]                                                      # 그림 내용을 지어내지 않게 하는 규칙
    p.replies.append(IMG)
    assert s.turn("또 그려줘").data["image"]["id"].startswith("img-002-")


def test_image_endpoint_serves_the_recorded_file_and_rejects_everything_else(tmp_path, stop):
    srv = make_server(sc.StudioSession(Canned(IMG), root=tmp_path, generator=get_generator("fake")), 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    stop(srv)
    st, r = call(srv, "POST", "/api/turn", {"wait": True, "text": "그려줘"})
    iid = r["turn"]["data"]["image"]["id"]
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
    c.request("GET", f"/api/image/{iid}")
    resp = c.getresponse()
    body = resp.read()
    assert resp.status == 200 and resp.getheader("Content-Type") == "image/png" and body[:4] == b"\x89PNG"
    assert call(srv, "GET", "/api/image/img-009-aaaaaaaaaaaa")[0] == 404 and call(srv, "GET", "/api/image/..%2f..%2fx")[0] == 404
    assert {c["name"]: c["state"] for c in call(srv, "GET", "/api/state")[1]["capabilities"]}["이미지 만들기"] == "테스트 모드"


def test_ollama_unloader_posts_keep_alive_zero_to_the_server_root():
    import http.server

    seen = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            seen["path"], seen["body"] = self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *_):
            pass

    from cont.dialogue.serve_studio import ollama_unloader
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    class P:
        base_url, model = f"http://127.0.0.1:{srv.server_address[1]}/v1", "gpt-oss:20b"

    try:
        ollama_unloader(P())()
    finally:
        srv.shutdown()
        srv.server_close()
    assert seen == {"path": "/api/generate", "body": {"model": "gpt-oss:20b", "keep_alive": 0}}
    assert ollama_unloader(object()) is None


def test_image_numbers_never_reuse_and_images_are_listed_in_pages_beyond_the_screen_window(tmp_path):
    p = Canned(*([IMG] * 7))
    s = sc.StudioSession(p, root=tmp_path, generator=get_generator("fake"))
    for _ in range(7):
        s.turn("그려줘")
    ids = [t.data["image"]["id"] for t in s.turns]
    assert [i.split("-")[1] for i in ids] == [f"{n:03d}" for n in range(1, 8)]
    s.turns = s.turns[2:]                                                                    # 앞쪽 기록이 잘려 나가도 남은 번호와 겹치지 않는다
    assert s._next_image_no() == 8
    a = s.images(0, 3)
    assert a["total"] == 5 and [r["id"] for r in a["images"]] == ids[:1:-1][:3]             # 최신 순
    b = s.images(3, 3)
    assert [r["id"] for r in b["images"]] == ids[:1:-1][3:] and s.images(0, 1000)["images"].__len__() == 5
    assert s.state_json()["images_total"] == 5


def test_images_endpoint_pages_and_rejects_bad_numbers(tmp_path, stop):
    srv = make_server(sc.StudioSession(Canned(IMG, IMG, IMG), root=tmp_path, generator=get_generator("fake")), 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    stop(srv)
    for _ in range(3):
        call(srv, "POST", "/api/turn", {"wait": True, "text": "그려줘"})
    st, r = call(srv, "GET", "/api/images?offset=1&limit=1")
    assert st == 200 and r["total"] == 3 and len(r["images"]) == 1 and r["images"][0]["id"].startswith("img-002-") and r["images"][0]["real"] is False
    assert call(srv, "GET", "/api/images?offset=x")[0] == 400


def test_studio_page_has_cards_viewer_gallery_and_no_floating_side_panel_or_dark_theme():
    from cont.dialogue.serve_studio import PAGE
    for need in ('id="vw"', 'role="dialog"', 'aria-modal="true"', "Escape", "loading=\"lazy\"", 'id="gal"', "원본 받기", "실행 정보", "크게 보기"):
        assert need in PAGE, need
    assert "prefers-color-scheme" not in PAGE and PAGE.count("<aside") == 1 and '<aside id="side"' in PAGE          # 떠 있는 오른쪽 패널은 없고 접을 수 있는 왼쪽 목록만 있다
    assert "볼트" not in PAGE and "본딩" not in PAGE                                          # 빈 화면에서는 산업 결과 문구가 없다
    assert "[hidden]{display:none!important}" in PAGE                                        # 단추의 display 규칙이 hidden 속성을 덮어 '더 보기' 등이 남아 보이지 않게


def _lum(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def test_color_tokens_keep_text_contrast_at_least_4_5():
    from cont.view.result_viewer import CSS, TOKENS

    def ratio(a, b):
        x, y = sorted((_lum(a), _lum(b)), reverse=True)
        return (x + 0.05) / (y + 0.05)
    t = TOKENS
    for fg, bg in [("ink", "bg"), ("ink", "panel"), ("sub", "bg"), ("sub", "panel"), ("bad", "panel"), ("ink", "me")]:
        assert ratio(t[fg], t[bg]) >= 4.5, (fg, bg)
    assert ratio("#FFFFFF", t["sig"]) >= 4.5 and ratio(t["sig"], t["panel"]) >= 4.5            # 주 버튼 글자(흰색)와 강조색 글자
    assert ratio("#7A4A30", t["panel"]) >= 4.5                                               # 가짜 표시 글자
    assert all(v in CSS for v in t.values())                                                  # 토큰이 실제 CSS에 쓰인다


def test_favicon_request_is_answered_without_an_error(tmp_path, stop):
    srv = make_server(sc.StudioSession(Canned(), root=tmp_path), 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    stop(srv)
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
    c.request("GET", "/favicon.ico")
    r = c.getresponse()
    r.read()
    assert r.status == 204


def test_user_visible_text_has_no_fake_or_dummy_wording(tmp_path):
    """테스트 모드는 화면에서 '테스트 모드'로만 부른다('가짜'·fake·dummy를 노출하지 않는다). 내부 식별자·설정값은 그대로다."""
    from cont.generation import get_generator
    from cont import terms
    g = get_generator("fake")
    rows = sc._capabilities(g)
    row = next(r for r in rows if r[0] == "이미지 만들기")
    visible = " ".join([sc.FAKE_NOTE, row[1], row[2], terms.TEST_MODE_DETAIL, terms.model_display("fake", False)])
    for w in ("가짜", "fake", "dummy", "Fake"):
        assert w not in visible, (w, visible)
    assert row[1] == "테스트 모드" and "미호출" in sc.FAKE_NOTE and terms.model_display("sdxl", True) == "sdxl"
    assert g.real is False and getattr(g, "name", "") == "fake"          # 내부 식별자·real=False는 그대로(저장 형식 호환)
