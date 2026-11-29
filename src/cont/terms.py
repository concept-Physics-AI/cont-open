"""화면·진행 안내·보고에 쓰는 용어. 내부 식별자(generator 이름 'fake', real=False, 저장 형식)는 호환을 위해 그대로 둔다.
테스트 모드: 고정 응답·자리표시를 쓰고 AI 모델을 부르지 않는다. 테스트 모드의 통과는 실제 AI 모델 연동 검증이 아니다."""
from __future__ import annotations

TEST_MODE = "테스트 모드"
TEST_MODE_DETAIL = "고정 응답 사용 · AI 모델 미호출"
TEST_MODE_IMAGE_NOTE = "※ 테스트 모드의 자리표시 그림입니다(고정 응답 사용 · AI 이미지 모델 미호출). 실제 이미지 생성이 아닙니다."


def model_display(model: str | None, real: bool) -> str:
    """결과 카드·실행 정보에 쓰는 모델 이름. 실제 모델은 이름 그대로, 아니면 '테스트 모드'."""
    return (model or "") if real else TEST_MODE
