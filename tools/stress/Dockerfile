FROM python:3.12-slim
WORKDIR /app

COPY tools/__init__.py ./tools/__init__.py
COPY tools/common/ ./tools/common/
COPY tools/stress/ ./tools/stress/

ENTRYPOINT ["python", "-m", "tools.stress"]
CMD ["--list"]
