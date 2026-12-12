# ALO v3 Implementation Status

## Implemented

- Schema-v2 gateway capture, identity allowlisting, bounded strip processing, gzip
  handling, Kafka producer configuration, degradation metrics, and loopback processor.
- Analyzer Kafka consumer/producer with manual offset commits, privacy backstop,
  `_msearch` fan-out, sanitized dead letters, health and Prometheus metrics.
- ClickHouse Kafka queue, routing/error materialized views, schema setup, and
  configurable SASL/TLS settings for internal ClickHouse.
- Compose Kafka pipeline, Helm Kafka/auth/TLS wiring, rollout settings, probes,
  ServiceMonitors, Grafana Stack Health panels, and v3.0.0 image/chart metadata.
- README, Helm guide, benchmarking guide, and architecture/design status updates.

## Verified locally

- Compose configuration, successful ClickHouse setup, healthy gateway/analyzer, and
  OpenResty gateway configuration.
- Gateway → Kafka → analyzer → ClickHouse ingestion, including bulk privacy and
  `_msearch` fan-out.
- Local gateway and analyzer connections using SASL_PLAINTEXT with SCRAM-SHA-256.
- Paired `off`/`strip` tests after the response-scanning optimization. Each run used
  4 threads, 5 ops/s, 60 seconds, 10 seconds warmup, and 5,000 seed documents:

  | Workload | p50 off | p99 off | p50 strip | p99 strip | p99 delta |
  |---|---:|---:|---:|---:|---:|
  | Large `_bulk` | 30.5 ms | 62.2 ms | 35.1 ms | 56.6 ms | -5.6 ms |
  | Large `_search` response | 23.5 ms | 36.1 ms | 23.8 ms | 36.7 ms | +0.6 ms |
  | `_msearch` (latest pair) | 4.5 ms | 10.1 ms | 4.7 ms | 9.1 ms | -1.0 ms |

  There were no request errors. A preceding matched `_msearch` pair measured
  `p99_off=10.5 ms` and `p99_strip=14.9 ms` (+4.4 ms), while the subsequent pair
  measured -1.0 ms. Treat the local msearch result as variable, not a confirmed
  go/no-go pass. These Compose measurements are not on-prem or production acceptance.
- Focused analyzer and ClickHouse unit tests in the preceding work segment; current
  full unit suite and Helm chart lint/template validation pass.

## Still open

- Verify SASL-SCRAM/SASL_SSL against the user's on-prem Kafka brokers, CA, and events
  topic. The local SASL_PLAINTEXT test does not cover this.
- Repeat the identical benchmark in the intended load environment and confirm every
  workload has `(p99_strip - p99_off) <= 2 ms` with acceptable error rates.
- Complete final repository review and publish the v3.0.0 release. The v3.0.0 images
  have not been published.
