FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.11.1 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml .
RUN uv pip install --system --no-cache -r pyproject.toml
COPY analyzer/ ./analyzer/
COPY clickhouse_setup/ ./clickhouse_setup/
EXPOSE 8000
CMD ["python", "-m", "analyzer.main"]
