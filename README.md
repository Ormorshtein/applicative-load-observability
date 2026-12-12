# Applicative Load Observability (ALO)

ALO is a transparent observability layer for Elasticsearch. The OpenResty gateway
proxies requests to the monitored cluster and emits bounded, privacy-preserving
events to Kafka. An analyzer consumes those events, computes stress scores and cost
indicators, then publishes records to ClickHouse for Grafana dashboards.

## Architecture

```text
Clients ──→ Gateway (OpenResty) ──→ Elasticsearch (monitored, untouched)
                 │
                 └── Kafka: alo-gateway-events
                         │
                         ▼
                    Analyzer
                         │
                         └── Kafka: alo-analyzer-results
                                  │
                                  ▼
                              ClickHouse ──→ Grafana

Prometheus scrapes gateway and analyzer metrics; ClickHouse Kafka-engine tables
consume analyzer results and route valid, dead-letter, and error records.
```

In the default `strip` capture mode, request document bodies are removed before
events leave the gateway; bounded metadata and search structure are retained for
analysis. The gateway's proxy response is independent of Kafka and analyzer health.
ALO never writes to the monitored Elasticsearch cluster.

## Quick Start

1. Copy `.env.example` to `.env` and set `ELASTICSEARCH_HOST` to the cluster you
   want to monitor. Compose includes a local Elasticsearch for development.
2. Start the stack:

   ```bash
   docker compose up -d --build
   ```

3. Send applications to `http://localhost:9200` and open Grafana at
   `http://localhost:3000` (default credentials: `admin` / `admin`).

Compose starts Kafka, ClickHouse, the analyzer, the gateway, and Grafana. Kafka
topics are initialized automatically for local development. For a local
SCRAM-SHA-256 check, configure `LOCAL_KAFKA_SASL_USERNAME` and
`LOCAL_KAFKA_SASL_PASSWORD`, then use the SASL listener settings documented in
`.env.example`. Production deployments should use external Kafka and supply
credentials and TLS trust configuration through their deployment secrets.

The on-prem SASL_SSL check and the `capture off` vs. `strip` p99 latency gate are
environment-specific rollout checks; they are not certified by the local Compose
smoke tests. See [REDESIGN.md](docs/REDESIGN.md) and
[benchmarking.md](tools/stress/benchmarking.md).

## Key Concepts

**Stress score** combines normalized latency, hits, shards, and documents affected
with operation-specific weights and bonuses for expensive query structures.
**Cost indicators** flag patterns such as scripts, wildcards, deep aggregations,
and unbounded hit counts. See [ARCHITECTURE.md](docs/ARCHITECTURE.md) for formulas.

**Templates** replace literal query values with `?` to group equivalent logical
queries. **Custom labels** can be attached with `x-alo-*` headers. `_msearch`
requests are fanned out into one record per sub-query, correlated by
`msearch_request_id`.

## Dashboards

| Dashboard | UID | Purpose |
|-----------|-----|---------|
| Stress Analysis | `alo-main` | Stress distributions, templates, trends, and response times |
| Stress Analysis (Hebrew) | `alo-main-he` | Hebrew-localized stress analysis |
| Cost Indicators | `alo-cost-indicators` | Score components, clause trends, and indicator frequency |
| Cluster Usage | `alo-usage` | Request rates, latency percentiles, errors, and top users |
| Stack Health | `alo-health` | Gateway capture/drop/degradation, analyzer throughput, and dead letters |

## Documentation

| Document | Description |
|----------|-------------|
| [Architecture](docs/ARCHITECTURE.md) | Pipeline design, scoring, record schema, ClickHouse schema, and configuration |
| [Rationale](docs/RATIONALE.md) | Design decisions and alternatives considered |
| [Redesign and rollout gates](docs/REDESIGN.md) | v3 requirements, implementation status, and external verification gates |
| [Helm Deployment](docs/HELM.md) | Kubernetes/OpenShift deployment, Kafka authentication, ClickHouse, and Grafana |
| [Dashboard Cheat Sheet](grafana/cheat_sheet.md) | How to read the dashboards |
| [Stress Tool](tools/stress/README.md) | Load generation and workload profiles |
| [Benchmarking](tools/stress/benchmarking.md) | Performance methodology and resource sizing |
| [Tests](tests/help.md) | Unit, integration, and challenge suites |
| [Contributing](CONTRIBUTING.md) | Development and release process |
| [Changelog](CHANGELOG.md) | Release history |

## Developer Quickstart

```bash
uv sync --extra dev
./scripts/ci.sh lint
./scripts/ci.sh typecheck
./scripts/ci.sh test
./scripts/ci.sh chart
```

Four images are published from this repository by the release workflow on a `v*`
tag: `ch-setup`, `analyzer`, `gateway`, and `grafana-setup`. They use the tag
format `oracle1012/applicative-load-observability:<component>-<version>`.
