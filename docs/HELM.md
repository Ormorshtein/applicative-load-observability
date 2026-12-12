# Helm Deployment

The chart is in `helm/alo/`. It deploys the OpenResty gateway, Kafka-consuming
analyzer, optional internal ClickHouse, and optional Grafana. Kafka is external
to the chart; create the events and results topics before enabling the pipeline.
The chart does not deploy Elasticsearch.

## Install

Set the monitored Elasticsearch URL and Kafka brokers in a values file:

```yaml
global:
  clusterName: prod-a

gateway:
  elasticsearch:
    url: http://elasticsearch.example.net:9200

kafka:
  brokers: kafka-1.example.net:9092,kafka-2.example.net:9092
  eventsTopic: alo-gateway-events
  resultsTopic: alo-analyzer-results
  securityProtocol: SASL_SSL
  saslMechanism: SCRAM-SHA-256
  auth:
    enabled: true
    existingSecret: alo-kafka-auth
  tls:
    caCertSecret: alo-kafka-ca
```

The Kafka auth secret must contain `username` and `password`; the CA secret must
contain `ca.crt`. Alternatively, provide `auth.username` and `auth.password`
or inline `tls.caCert` values. Inline credentials are stored in the Helm release
values; use pre-created secrets for production.

```bash
helm upgrade --install alo ./helm/alo \
  --namespace alo --create-namespace \
  --values my-values.yaml
```

Run `./scripts/ci.sh chart` to lint and render the chart. The gateway requires
`gateway.elasticsearch.url`. Set `kafka.securityProtocol` to `PLAINTEXT`,
`SSL`, `SASL_PLAINTEXT`, or `SASL_SSL`; SASL protocols require the shared Kafka
credentials. Use SCRAM-SHA-256 unless your brokers require another supported
mechanism.

## Capture and worker limits

The gateway defaults to body-stripping mode and bounded request/response capture.
The corresponding values are under `gateway.capture`:

```yaml
gateway:
  capture:
    mode: strip       # off | meta | strip | raw
    responseHeadBytes: 16384
    requestKeepMaxBytes: 32768
    inlineMaxBytes: 1048576
    inflightBudgetBytes: 67108864
    kafkaMaxMessageBytes: 1048576
    msearchMaxWindows: 16
    msearchWindowBytes: 65536
  stripThreads: 4
  stripMaxQueue: 256
```

The gateway and analyzer use independent Kafka connections and read the shared
broker, topic, SASL, and TLS settings from `kafka`. A custom CA is mounted into
both clients. The gateway's loopback-only processor listener and temporary spool
volume are internal to each pod; the processor is not exposed by a Service.

## ClickHouse and Grafana

ClickHouse is deployed internally by default. The `ch-setup` post-install /
post-upgrade Job creates the Kafka queue, routing materialized views, raw and
dead-letter tables, and summary views. Internal ClickHouse receives Kafka SASL
settings through a global config fragment and environment variables. If using
`clickhouse.external.enabled=true`, configure Kafka authentication and TLS in
that ClickHouse server as well; Helm can configure the setup job and analyzer
but cannot modify an external server's Kafka-engine client settings.

To use an external ClickHouse instance:

```yaml
clickhouse:
  external:
    enabled: true
    url: https://clickhouse.example.net:8443
    auth:
      enabled: true
      existingSecret: alo-clickhouse-auth
    tls:
      caCertSecret: alo-clickhouse-ca
```

Internal Grafana is enabled by default and receives the ClickHouse datasource and
dashboards. Set `grafana.prometheusUrl` to configure the Prometheus datasource.
For Prometheus Operator discovery, set `serviceMonitors.enabled: true`; gateway
Lua metrics are served on port 9145 and analyzer metrics on its HTTP port at
`/metrics`. The gateway nginx exporter and ClickHouse exporter are optional.

## Upstream Elasticsearch credentials and TLS

When the gateway must use fixed credentials for upstream Elasticsearch, enable
`gateway.elasticsearch.auth.injectAuth` and provide an existing secret or inline
credentials. Basic auth uses secret keys `username` and `password`; API-key auth
uses `apiKey`. The `gateway.elasticsearch.tls` block supports an existing CA
secret, an inline CA certificate, a server-name override, and an explicit
verification bypass for controlled test environments.

## Rollout verification

Before a load test, check pod readiness, gateway/analyzer metrics, Kafka
assignments, and ClickHouse ingestion. Run the same workload with
`gateway.capture.mode: off` and `strip`; record p50 and p99 and verify
`p99_strip - p99_off <= 2 ms`. Validate SCRAM-SHA-256 against the target Kafka
cluster before relying on Kafka capture. Local Compose success does not certify
an on-prem SASL_SSL cluster or the latency threshold.
