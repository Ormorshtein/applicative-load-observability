"""Builds the ALO Stack Health dashboard (Prometheus + ClickHouse).

The dashboard pivots on a single-select ``$cluster`` variable: every panel is
scoped to one cluster and aggregates across that cluster's instances, so the
view stays coherent whether a cluster runs 1 or 50 instances. A collapsed
"Per-Instance Drilldown" row exposes instance-level series on demand.

Metric names are declared once as module constants so they can be corrected in
one place if an exporter renames a series.
"""

from ._dashboards import PROMETHEUS_DS, _reset_ids, mk_text
from ._health_panels import (
    mk_dlq_table,
    mk_dlq_timeseries,
    mk_prom_stat,
    mk_prom_timeseries,
)

# ── Metric names ─────────────────────────────────────────────────────────────
# Gateway (nginx-lua-prometheus + optional nginx-prometheus-exporter)
GW_EVENTS_TOTAL = "alo_gateway_events_total"
GW_EVENTS_DROPPED = "alo_gateway_events_dropped_total"
GW_EVENTS_DEGRADED = "alo_gateway_events_degraded_total"
GW_STRIP_PARTIAL = "alo_gateway_strip_partial_total"
GW_STRIP_JOBS = "alo_strip_jobs_inflight"
GW_STRIP_BYTES = "alo_strip_inflight_bytes"

# Analyzer
AN_EVENTS_CONSUMED = "alo_analyzer_events_consumed_total"
AN_EVENTS_PROCESSED = "alo_analyzer_events_processed_total"
PROC_CPU = "process_cpu_seconds_total"
PROC_MEM = "process_resident_memory_bytes"

# Elasticsearch (optional, elasticsearch-exporter)
ES_CPU = "elasticsearch_process_cpu_percent"
ES_HEAP_USED = "elasticsearch_jvm_memory_used_bytes"
ES_HEAP_MAX = "elasticsearch_jvm_memory_max_bytes"
ES_GC = "elasticsearch_jvm_gc_collection_seconds_count"
ES_POOL = "elasticsearch_jvm_memory_pool_used_bytes"
ES_TP_QUEUE = "elasticsearch_thread_pool_queue_count"
ES_TP_REJECTED = "elasticsearch_thread_pool_rejected_count"

_RATE = "[$__rate_interval]"
_FULL, _HALF, _THIRD, _QUARTER, _SIXTH = 24, 12, 8, 6, 4
_H = 8
_KPI_H = 4


def _sel(*extra: str) -> str:
    """Cluster-scoped label selector, optionally with extra label matchers."""
    return "{" + ", ".join(['cluster="$cluster"', *extra]) + "}"


# ── Layout helpers ───────────────────────────────────────────────────────────


def _row(title, y, *, collapsed=False, panels=None):
    row = {
        "type": "row",
        "title": title,
        "collapsed": collapsed,
        "gridPos": {"h": 1, "w": _FULL, "x": 0, "y": y},
    }
    if panels is not None:
        row["panels"] = panels
    return row


def _header(title, y):
    return mk_text(title, f"### {title}", {"x": 0, "y": y, "w": _FULL, "h": 2})


# ── Template variables ───────────────────────────────────────────────────────


def _datasource_var(name, label, plugin, current_text, current_uid):
    return {
        "type": "datasource",
        "name": name,
        "label": label,
        "query": plugin,
        "regex": "",
        "current": {"text": current_text, "value": current_uid},
    }


def _cluster_var():
    # `up` is present for every scrape target, so the cluster list stays
    # complete even when optional exporters are disabled.
    query = "label_values(up, cluster)"
    return {
        "type": "query",
        "name": "cluster",
        "label": "Cluster",
        "datasource": PROMETHEUS_DS,
        "query": query,
        "definition": query,
        "includeAll": False,
        "multi": False,
        "sort": 1,
        "refresh": 2,
    }


def _instance_var(name, label, metric, extra=""):
    sel = f'{{cluster="$cluster"{("," + extra) if extra else ""}}}'
    query = f"label_values({metric}{sel}, instance)"
    return {
        "type": "query",
        "name": name,
        "label": label,
        "datasource": PROMETHEUS_DS,
        "query": query,
        "definition": query,
        "includeAll": True,
        "allValue": ".*",
        "multi": True,
        "sort": 1,
        "refresh": 2,
    }


def _templating():
    return {
        "list": [
            _datasource_var(
                "datasource_prometheus",
                "Prometheus",
                "prometheus",
                "Prometheus (ALO)",
                "alo-prometheus",
            ),
            _datasource_var(
                "datasource",
                "ClickHouse",
                "grafana-clickhouse-datasource",
                "ClickHouse (ALO)",
                "alo-clickhouse",
            ),
            _cluster_var(),
            _instance_var("gateway_instance", "Gateway", GW_EVENTS_TOTAL),
            _instance_var("analyzer_instance", "Analyzer", AN_EVENTS_CONSUMED),
            _instance_var("es_instance", "ES Instance", ES_CPU),
        ]
    }


# ── Panel sections ───────────────────────────────────────────────────────────


def _kpi_row(y):
    """Six aggregated KPI tiles — replace the old per-instance gauge wall."""
    tiles = [
        (
            "Gateway Events",
            f"sum(rate({GW_EVENTS_TOTAL}{_sel()}{_RATE}))",
            {"unit": "ops"},
            "Captured gateway events per second.",
        ),
        (
            "Gateway Drops",
            f"sum(rate({GW_EVENTS_DROPPED}{_sel()}{_RATE}))",
            {"thresholds": [(None, "green"), (0.01, "red")]},
            "Gateway events dropped before Kafka delivery.",
        ),
        (
            "Degraded Events",
            f"sum(rate({GW_EVENTS_DEGRADED}{_sel()}{_RATE}))",
            {"thresholds": [(None, "green"), (0.01, "yellow")]},
            "Events reduced to metadata-only due to capture limits or pressure.",
        ),
        (
            "Strip Jobs",
            f"sum({GW_STRIP_JOBS}{_sel()})",
            {"thresholds": [(None, "green"), (200, "yellow"), (256, "red")]},
            "Gateway strip jobs currently executing.",
        ),
        (
            "Analyzer Events",
            f"sum(rate({AN_EVENTS_CONSUMED}{_sel()}{_RATE}))",
            {"unit": "ops"},
            "Kafka events consumed by the analyzer per second.",
        ),
        (
            "Strip Reserved Bytes",
            f"max({GW_STRIP_BYTES}{_sel()})",
            {"unit": "bytes"},
            "Maximum request-body bytes currently reserved across strip workers.",
        ),
    ]
    panels = []
    for i, (title, expr, opts, desc) in enumerate(tiles):
        panels.append(
            mk_prom_stat(
                title,
                expr,
                {"x": i * _SIXTH, "y": y, "w": _SIXTH, "h": _KPI_H},
                unit=opts.get("unit"),
                thresholds=opts.get("thresholds"),
                description=desc,
            )
        )
    return panels


def _pipeline_section(y):
    return [
        mk_prom_timeseries(
            "Gateway Delivery",
            [
                (f"sum(rate({GW_EVENTS_TOTAL}{_sel()}{_RATE}))", "captured"),
                (f"sum(rate({GW_EVENTS_DROPPED}{_sel()}{_RATE}))", "dropped"),
                (f"sum(rate({GW_EVENTS_DEGRADED}{_sel()}{_RATE}))", "degraded"),
            ],
            {"x": 0, "y": y, "w": _HALF, "h": _H},
            unit="ops",
            description="Gateway event capture and delivery health.",
        ),
        mk_prom_timeseries(
            "Analyzer Kafka Processing",
            [
                (f"sum(rate({AN_EVENTS_CONSUMED}{_sel()}{_RATE}))", "consumed"),
                (
                    f"sum by (kind) (rate({AN_EVENTS_PROCESSED}{_sel()}{_RATE}))",
                    "{{kind}} results/s",
                ),
            ],
            {"x": _HALF, "y": y, "w": _HALF, "h": _H},
            unit="ops",
            description="Input events consumed and output records produced per second. "
            "Fan-out means output can exceed input.",
        ),
        mk_prom_timeseries(
            "Strip Capacity",
            [
                (f"sum({GW_STRIP_JOBS}{_sel()})", "jobs"),
                (f"sum({GW_STRIP_BYTES}{_sel()})", "reserved bytes"),
            ],
            {"x": 0, "y": y + _H, "w": _HALF, "h": _H},
            description="Strip worker jobs and their reserved request bytes.",
        ),
        mk_prom_timeseries(
            "Incomplete Capture",
            [
                (f"sum by (reason) (rate({GW_STRIP_PARTIAL}{_sel()}{_RATE}))", "{{reason}}"),
            ],
            {"x": _HALF, "y": y + _H, "w": _HALF, "h": _H},
            thresholds=[(None, "green"), (1, "red")],
            description="Events with incomplete response metadata, broken down by reason.",
        ),
    ]


def _gateway_section(y):
    return [
        mk_prom_timeseries(
            "Capture and Delivery",
            [
                (f"sum(rate({GW_EVENTS_TOTAL}{_sel()}{_RATE}))", "captured/s"),
                (f"sum(rate({GW_EVENTS_DROPPED}{_sel()}{_RATE}))", "dropped/s"),
            ],
            {"x": 0, "y": y, "w": _HALF, "h": _H},
            unit="ops",
            thresholds=[(None, "green"), (0.01, "red")],
            description="Captured events and Kafka delivery drops.",
        ),
        mk_prom_timeseries(
            "Capture Degradation",
            [
                (f"sum by (reason) (rate({GW_EVENTS_DEGRADED}{_sel()}{_RATE}))", "{{reason}}"),
                (
                    f"sum by (reason) (rate({GW_STRIP_PARTIAL}{_sel()}{_RATE}))",
                    "partial {{reason}}",
                ),
            ],
            {"x": _HALF, "y": y, "w": _QUARTER, "h": _H},
            unit="ops",
            thresholds=[(None, "green"), (0.01, "yellow")],
            description="Events degraded to metadata-only or partially captured, by reason.",
        ),
        mk_prom_timeseries(
            "Strip Capacity",
            [
                (f"sum({GW_STRIP_JOBS}{_sel()})", "jobs"),
                (f"sum({GW_STRIP_BYTES}{_sel()})", "bytes"),
            ],
            {"x": _HALF + _QUARTER, "y": y, "w": _QUARTER, "h": _H},
            description="In-flight strip jobs and reserved bytes across the gateway fleet.",
        ),
        mk_prom_timeseries(
            "Events Dropped by Reason",
            [
                (f"sum by (reason) (rate({GW_EVENTS_DROPPED}{_sel()}{_RATE}))", "{{reason}}"),
            ],
            {"x": 0, "y": y + _H, "w": _FULL, "h": _H},
            thresholds=[(None, "green"), (0.01, "red")],
            description=(
                "Gateway events dropped before successful Kafka delivery, broken down by reason."
            ),
        ),
    ]


def _analyzer_section(y):
    return [
        mk_prom_timeseries(
            "Kafka Events Consumed",
            [
                (f"sum(rate({AN_EVENTS_CONSUMED}{_sel()}{_RATE}))", "events/s"),
            ],
            {"x": 0, "y": y, "w": _THIRD, "h": _H},
            unit="ops",
            description="Input events consumed from Kafka by the analyzer.",
        ),
        mk_prom_timeseries(
            "Result Record Rate",
            [
                (
                    f"sum by (kind) (rate({AN_EVENTS_PROCESSED}{_sel()}{_RATE}))",
                    "{{kind}}",
                ),
            ],
            {"x": _THIRD, "y": y, "w": _THIRD, "h": _H},
            unit="ops",
            description=(
                "Analyzer result records per second, split by normal records and dead letters."
            ),
        ),
        mk_prom_timeseries(
            "Dead Letter Rate",
            [
                (
                    (
                        f'sum(rate({AN_EVENTS_PROCESSED}'
                        f'{{cluster="$cluster", kind="dead_letter"}}{_RATE}))'
                    ),
                    "dead letters/s",
                ),
            ],
            {"x": 2 * _THIRD, "y": y, "w": _THIRD, "h": _H},
            unit="ops",
            thresholds=[(None, "green"), (0.01, "red")],
            description="Malformed or unscorable events routed to the analyzer dead-letter stream.",
        ),
        mk_prom_timeseries(
            "CPU Usage",
            [
                (f"avg(rate({PROC_CPU}{_sel()}{_RATE})) * 100", "avg cpu %"),
            ],
            {"x": 0, "y": y + _H, "w": _HALF, "h": _H},
            unit="percent",
            description="Average analyzer process CPU across the cluster.",
        ),
        mk_prom_timeseries(
            "Memory Usage",
            [
                (f"sum({PROC_MEM}{_sel()})", "resident"),
            ],
            {"x": _HALF, "y": y + _H, "w": _HALF, "h": _H},
            unit="bytes",
            description="Total analyzer resident memory across the cluster.",
        ),
    ]


def _es_panels(y):
    sel_tp = _sel('type=~"search|write"')
    return [
        mk_prom_timeseries(
            "ES CPU",
            [
                (f"avg({ES_CPU}{_sel()})", "avg cpu %"),
            ],
            {"x": 0, "y": y, "w": _HALF, "h": _H},
            unit="percent",
            description="Average Elasticsearch process CPU across the cluster.",
        ),
        mk_prom_timeseries(
            "ES JVM Heap",
            [
                (f"sum({ES_HEAP_USED}{_sel()})", "used"),
                (f"sum({ES_HEAP_MAX}{_sel()})", "max"),
            ],
            {"x": _HALF, "y": y, "w": _HALF, "h": _H},
            unit="bytes",
            description="Elasticsearch JVM heap used vs max across the cluster.",
        ),
        mk_prom_timeseries(
            "ES GC Rate",
            [
                (f"sum by (gc) (rate({ES_GC}{_sel()}{_RATE}))", "{{gc}}"),
            ],
            {"x": 0, "y": y + _H, "w": _HALF, "h": _H},
            description="Elasticsearch garbage-collection rate by collector.",
        ),
        mk_prom_timeseries(
            "ES Thread Pool Queues",
            [
                (f"sum by (type) ({ES_TP_QUEUE}{sel_tp})", "{{type}}"),
            ],
            {"x": _HALF, "y": y + _H, "w": _HALF, "h": _H},
            description="Queued search/write operations. Growing queues = ES is the bottleneck.",
        ),
        mk_prom_timeseries(
            "ES Rejected Operations",
            [
                (f"sum by (type) (rate({ES_TP_REJECTED}{sel_tp}{_RATE}))", "{{type}} rejected/s"),
            ],
            {"x": 0, "y": y + 2 * _H, "w": _FULL, "h": _H},
            thresholds=[(None, "green"), (1, "red")],
            description="Rejected thread-pool tasks per second. Non-zero = ES is "
            "overloaded and dropping work.",
        ),
    ]


def _drilldown_panels(y):
    """Per-instance series, capped with topk so 50 instances stay readable."""
    an = 'instance=~"$analyzer_instance"'
    gw = 'instance=~"$gateway_instance"'
    return [
        mk_prom_timeseries(
            "Analyzer Event Rate (per instance)",
            [
                (f"topk(10, rate({AN_EVENTS_CONSUMED}{_sel(an)}{_RATE}))", "{{instance}}"),
            ],
            {"x": 0, "y": y, "w": _HALF, "h": _H},
            description="Top 10 analyzer instances by Kafka event consumption rate.",
        ),
        mk_prom_timeseries(
            "Gateway Request Rate (per instance)",
            [
                (
                    f"topk(10, sum by (instance) (rate({GW_EVENTS_TOTAL}{_sel(gw)}{_RATE})))",
                    "{{instance}}",
                ),
            ],
            {"x": _HALF, "y": y, "w": _HALF, "h": _H},
            unit="reqps",
            description="Top 10 gateway instances by request rate.",
        ),
    ]


# ── Assembly ─────────────────────────────────────────────────────────────────


def build_health_dashboard() -> dict:
    _reset_ids()
    panels: list[dict] = []
    y = 0

    panels.append(_header("Cluster Health", y))
    y += 2
    panels.extend(_kpi_row(y))
    y += _KPI_H

    panels.append(_row("Kafka Pipeline", y))
    y += 1
    panels.extend(_pipeline_section(y))
    y += 2 * _H

    panels.append(_row("Gateway (Nginx)", y))
    y += 1
    panels.extend(_gateway_section(y))
    y += 2 * _H

    panels.append(_row("Analyzer", y))
    y += 1
    panels.extend(_analyzer_section(y))
    y += 2 * _H

    panels.append(_row("Dead Letter Queue", y))
    y += 1
    panels.append(
        mk_dlq_timeseries(
            {"x": 0, "y": y, "w": _FULL, "h": _H},
            description="Documents in the dead-letter table for this cluster. "
            "Growth means the analyzer produced unindexable records.",
        )
    )
    y += _H
    panels.append(
        mk_dlq_table(
            {"x": 0, "y": y, "w": _FULL, "h": 10},
            description="Recent dead-letter documents for this cluster — what was "
            "rejected and why.",
        )
    )
    y += 10

    # Collapsed: Elasticsearch (optional exporter) and per-instance drilldown.
    panels.append(
        _row(
            "Elasticsearch (optional — requires elasticsearch-exporter)",
            y,
            collapsed=True,
            panels=_es_panels(y + 1),
        )
    )
    y += 1
    panels.append(
        _row("Per-Instance Drilldown", y, collapsed=True, panels=_drilldown_panels(y + 1))
    )
    y += 1

    return {
        "uid": "alo-health",
        "title": "ALO — Stack Health",
        "description": "Per-cluster operational health of the ALO pipeline: "
        "gateway capture, Kafka delivery, analyzer processing, and ClickHouse dead letters.",
        "tags": ["alo", "health", "prometheus"],
        "timezone": "browser",
        "schemaVersion": 40,
        "version": 1,
        "refresh": "15s",
        "graphTooltip": 1,
        "time": {"from": "now-30m", "to": "now"},
        "panels": panels,
        "templating": _templating(),
        "annotations": {"list": []},
        "links": [
            {
                "title": "Stress Analysis",
                "url": "/d/alo-main",
                "icon": "dashboard",
                "tooltip": "Jump to ALO Stress Analysis dashboard",
                "type": "link",
            }
        ],
        "editable": True,
    }
