# ConT 공개 실행 앞단 + 사용자별 워커(Studio·Physics·FAB). 엔진(S8)·LLM은 별도 서비스(주소를 --s8-url·--llm으로 지정).
FROM python:3.11-slim
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
COPY config ./config
RUN pip install --no-cache-dir -e . pyyaml
ENV PYTHONPATH=/app/src PYTHONUNBUFFERED=1
VOLUME ["/data", "/assets"]
EXPOSE 8840
# (미검증: 이 Dockerfile은 아직 빌드·실행해 보지 않았다.) 앞단은 loopback에 묶이므로 같은 네트워크 네임스페이스의 TLS 프록시·터널이 앞에 필요하다.
CMD ["sh", "-c", "python -m cont.public_front serve --data /data --assets /assets --public-base \"$CONT_PUBLIC_BASE\" --port 8840 ${CONT_S8_URL:+--s8-url $CONT_S8_URL} ${CONT_LLM:+--llm $CONT_LLM}"]
