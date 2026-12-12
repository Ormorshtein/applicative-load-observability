"""Prometheus metrics for the ALO v3 analyzer."""

from prometheus_client import Counter

EVENTS_CONSUMED = Counter(
    "alo_analyzer_events_consumed_total",
    "Total Kafka gateway events consumed by the analyzer",
)

EVENTS_PROCESSED = Counter(
    "alo_analyzer_events_processed_total",
    "Total analyzer result records produced by kind",
    ["kind"],
)
