FROM python:3.12-slim
WORKDIR /app
COPY clickhouse_setup/__init__.py clickhouse_setup/setup.py clickhouse_setup/_client.py clickhouse_setup/_schema.py clickhouse_setup/_kafka_schema.py /app/clickhouse_setup/
CMD ["python", "-m", "clickhouse_setup.setup"]
