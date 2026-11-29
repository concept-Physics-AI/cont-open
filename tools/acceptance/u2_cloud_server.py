"""U2 화면 시험용 서버(가짜): 규칙으로 답하는 공급자 + 느린 가짜 이미지 생성기(단계 사이 취소 확인). 실제 모델이 아니다.
사용: python u2_cloud_server.py <저장폴더> <포트> [생성초] """
import sys, json, time
from cont.dialogue.studio_chat import StudioSession
from cont.dialogue.serve_studio import make_server
from cont.generation import GenerationCancelled, get_generator
from cont.llm.base import LLMResponse


class Scripted:
    name = model = "scripted-fake"

    def complete(self, messages, **opts):
        last = messages[-1].content
        if "그림" in last:
            return LLMResponse(json.dumps({"make_image": {"prompt": "a steaming hot cup"}}), self.name, self.model)
        return LLMResponse("테스트용 응답입니다(규칙 답변 · AI 모델 미호출).", self.name, self.model)


class SlowGen:
    name = model = "slow-fake"
    real = False
    supports_cancel = True

    def __init__(self, seconds):
        self.seconds, self.inner = seconds, get_generator("fake")

    def generate(self, request, should_cancel=None):
        t0 = time.time()
        while time.time() - t0 < self.seconds:
            if should_cancel and should_cancel():
                raise GenerationCancelled("stop")
            time.sleep(0.05)
        return self.inner.generate(request)


root, port, secs = sys.argv[1], int(sys.argv[2]), float(sys.argv[3]) if len(sys.argv) > 3 else 6
srv = make_server(StudioSession(Scripted(), root=root, generator=SlowGen(secs)), port, "U2 화면 시험(테스트 모드)")
print("up", flush=True)
srv.serve_forever()
