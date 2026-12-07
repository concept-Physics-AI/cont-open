"""모형 연결 층 (ARCHITECTURE.md의 1층). 언어 모형(llm)·이미지 생성(generation)·시각 언어 모형(vlm)의 어댑터.

- 이 패키지는 `cont`(물리 엔진·작업 조율·화면)를 가져오지 않는다. 의존은 위에서 아래로만 흐른다.
- 공급자 SDK·torch·diffusers·transformers는 이 패키지 안에서만 가져온다(config/authority.yaml).
- 모형 목록과 설정은 config/models/ 에 둔다. 가중치는 저장소 밖(0층)에 있다.
"""
