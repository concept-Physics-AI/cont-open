"""U3 화면 시험용 서버(가짜): 규칙으로 답하는 공급자(그림·장면 요청 JSON) + 가짜 이미지 생성기. 실제 모델이 아니다.
사용: python u3_cloud_server.py <저장폴더> <포트>"""
import sys, json
from cont.dialogue.studio_chat import StudioSession
from cont.dialogue.serve_studio import make_server
from cont.generation import get_generator
from cont.llm.base import LLMResponse


class Scripted:
    name = model = "scripted-fake"

    def complete(self, messages, **opts):
        last = messages[-1].content
        if "장면" in last:
            return LLMResponse(json.dumps({"make_scene": {"template": "hybrid_bonding_stack"}}), self.name, self.model)
        if "그림" in last:
            return LLMResponse(json.dumps({"make_image": {"prompt": "a steaming hot cup"}}), self.name, self.model)
        return LLMResponse("테스트용 응답입니다(규칙 답변 · AI 모델 미호출).", self.name, self.model)


srv = make_server(StudioSession(Scripted(), root=sys.argv[1], generator=get_generator("fake")), int(sys.argv[2]), "U3 화면 시험(테스트 모드)")
print("up", flush=True)
srv.serve_forever()
