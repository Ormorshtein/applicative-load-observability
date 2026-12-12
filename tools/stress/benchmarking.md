# Gateway Capture Latency Benchmark

This procedure compares the gateway proxy with capture disabled (`off`) and
privacy-safe capture enabled (`strip`). The acceptance gate is
`p99_strip - p99_off <= 2 ms` for each workload. Local Docker results are a
smoke test; release acceptance must use the intended load environment and its
real Kafka/TLS configuration.

## Prerequisites

- Start the Compose stack and confirm `docker compose ps` reports gateway,
  Elasticsearch, Kafka, ClickHouse, and analyzer ready.
- Install the project environment with `uv sync --extra dev`.
- Keep Elasticsearch, Kafka, gateway resources, and host load unchanged between
  the two capture modes.

## Run identical workloads

Use the same commands and flags for both modes. Each command creates and removes
its own stress index; the 5,000-document seed and warmup are outside the measured
window. The `bulk` profile sends 300–500 documents per request, `large-response`
fetches up to 5,000 full documents, and `msearch` sends ten searches per request.

Set the mode and recreate only the gateway:

```bash
ALO_CAPTURE_MODE=off docker compose up -d --no-deps --force-recreate gateway
docker compose exec -T gateway printenv ALO_CAPTURE_MODE
```

Run each workload on the host against the published gateway port:

```bash
uv run --extra dev python -m tools.stress \
  --workload bulk --threads 4 --rate 10 --duration 60 --warmup 10 \
  --seed 5000 --gateway http://127.0.0.1:9200 --cleanup

uv run --extra dev python -m tools.stress \
  --workload large-response --threads 4 --rate 10 --duration 60 --warmup 10 \
  --seed 5000 --gateway http://127.0.0.1:9200 --cleanup

uv run --extra dev python -m tools.stress \
  --workload msearch --threads 4 --rate 10 --duration 60 --warmup 10 \
  --seed 5000 --gateway http://127.0.0.1:9200 --cleanup
```

Record each operation's p50 and p99 from the final report. Repeat with
`ALO_CAPTURE_MODE=strip`; do not change any flags or services between runs:

```bash
ALO_CAPTURE_MODE=strip docker compose up -d --no-deps --force-recreate gateway
docker compose exec -T gateway printenv ALO_CAPTURE_MODE
```

Repeat the same three stress commands above.

## Go/no-go

| Workload | p50 off | p99 off | p50 strip | p99 strip | p99 delta |
|---|---:|---:|---:|---:|---:|
| `_bulk` | | | | | |
| Large `_search` response | | | | | |
| `_msearch` | | | | | |

Calculate `p99_delta = p99_strip - p99_off` for each row. Proceed only when all
three deltas are at most 2 ms and both modes have acceptable error rates. If the
gate fails, investigate the gateway strip/thread-pool path before increasing
load. Do not treat a local smoke-test result as certification for an on-prem
cluster.

## Kafka authentication check

The local Compose Kafka listener is configured for SCRAM-SHA-256. Set
`LOCAL_KAFKA_SASL_USERNAME` and `LOCAL_KAFKA_SASL_PASSWORD` in the local `.env`,
then start the stack and confirm gateway capture metrics advance and analyzer
events are consumed without authentication errors. This verifies the local
broker path only. Separately test the actual on-prem brokers with their
SASL_SSL protocol, CA, username, password, and configured events topic before
deployment; the on-prem acceptance result must be recorded independently.
