"""ClickHouse Kafka engine tables and materialized views for ALO results."""

from __future__ import annotations

from ._schema import _RAW_COLUMNS


def _literal(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def kafka_queue_ddl(
    brokers: str,
    topic: str,
    group_name: str,
    database: str = "alo",
    cluster: str = "",
) -> str:
    """Return DDL for the Kafka queue consuming analyzer result messages."""
    on_cluster = f" ON CLUSTER '{cluster}'" if cluster else ""
    columns = [("kind", "String"), *_RAW_COLUMNS, ("error", "String"), ("raw", "String")]
    column_sql = ",\n".join(f"    {name} {type_}" for name, type_ in columns)

    return f"""
CREATE TABLE IF NOT EXISTS {database}.alo_results_queue{on_cluster} (
{column_sql}
) ENGINE = Kafka()
SETTINGS
    kafka_broker_list = {_literal(brokers)},
    kafka_topic_list = {_literal(topic)},
    kafka_group_name = {_literal(group_name)},
    kafka_format = 'JSONEachRow',
    kafka_num_consumers = 1,
    kafka_handle_error_mode = 'stream';
""".strip()


def kafka_results_to_raw_mv_ddl(database: str = "alo", cluster: str = "") -> str:
    """Route valid analyzer records to ``alo_raw``."""
    on_cluster = f" ON CLUSTER '{cluster}'" if cluster else ""
    columns = ",\n    ".join(name for name, _ in _RAW_COLUMNS)
    return f"""
CREATE MATERIALIZED VIEW IF NOT EXISTS {database}.alo_results_to_raw_mv{on_cluster}
TO {database}.alo_raw AS
SELECT
    {columns}
FROM {database}.alo_results_queue
WHERE kind = 'record';
""".strip()


def kafka_results_to_dead_letter_mv_ddl(database: str = "alo", cluster: str = "") -> str:
    """Route analyzer dead letters to ``alo_dead_letter``."""
    on_cluster = f" ON CLUSTER '{cluster}'" if cluster else ""
    return f"""
CREATE MATERIALIZED VIEW IF NOT EXISTS {database}.alo_results_to_dead_letter_mv{on_cluster}
TO {database}.alo_dead_letter AS
SELECT
    now64(3) AS timestamp,
    cluster_name,
    substring(error, 1, 512) AS error,
    raw,
    request_path,
    request_method,
    request_body
FROM {database}.alo_results_queue
WHERE kind = 'dead_letter';
""".strip()


def kafka_results_errors_mv_ddl(database: str = "alo", cluster: str = "") -> str:
    """Persist Kafka parse errors without copying the possibly sensitive raw message."""
    on_cluster = f" ON CLUSTER '{cluster}'" if cluster else ""
    return f"""
CREATE MATERIALIZED VIEW IF NOT EXISTS {database}.alo_results_errors_mv{on_cluster}
TO {database}.alo_dead_letter AS
SELECT
    now64(3) AS timestamp,
    '' AS cluster_name,
    substring(_error, 1, 512) AS error,
    concat('sha256:', hex(SHA256(_raw_message))) AS raw,
    '' AS request_path,
    '' AS request_method,
    '' AS request_body
FROM {database}.alo_results_queue
WHERE _error != '';
""".strip()


def kafka_ddl(
    brokers: str,
    topic: str,
    group_name: str,
    database: str = "alo",
    cluster: str = "",
) -> list[tuple[str, str]]:
    """Return the queue and routing views in dependency order."""
    return [
        (
            "alo_results_queue",
            kafka_queue_ddl(brokers, topic, group_name, database, cluster),
        ),
        (
            "alo_results_to_raw_mv",
            kafka_results_to_raw_mv_ddl(database, cluster),
        ),
        (
            "alo_results_to_dead_letter_mv",
            kafka_results_to_dead_letter_mv_ddl(database, cluster),
        ),
        (
            "alo_results_errors_mv",
            kafka_results_errors_mv_ddl(database, cluster),
        ),
    ]
