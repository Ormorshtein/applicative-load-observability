from clickhouse_setup._kafka_schema import (
    kafka_ddl,
    kafka_queue_ddl,
    kafka_results_errors_mv_ddl,
    kafka_results_to_dead_letter_mv_ddl,
    kafka_results_to_raw_mv_ddl,
)


def test_queue_reads_analyzer_results_as_json_each_row():
    ddl = kafka_queue_ddl("kafka:9092", "alo-analyzer-results", "alo-clickhouse")
    assert "CREATE TABLE IF NOT EXISTS alo.alo_results_queue" in ddl
    assert "kafka_format = 'JSONEachRow'" in ddl
    assert "kafka_topic_list = 'alo-analyzer-results'" in ddl
    assert "kind String" in ddl
    assert "request_body String CODEC(ZSTD(3))" in ddl


def test_materialized_views_route_records_and_dead_letters():
    raw_ddl = kafka_results_to_raw_mv_ddl()
    dead_letter_ddl = kafka_results_to_dead_letter_mv_ddl()
    errors_ddl = kafka_results_errors_mv_ddl()

    assert "TO alo.alo_raw" in raw_ddl
    assert "WHERE kind = 'record'" in raw_ddl
    assert "TO alo.alo_dead_letter" in dead_letter_ddl
    assert "WHERE kind = 'dead_letter'" in dead_letter_ddl
    assert "FROM alo.alo_results_queue" in errors_ddl
    assert "WHERE _error != ''" in errors_ddl
    assert "SHA256(_raw_message)" in errors_ddl


def test_cluster_mode_applies_to_queue_and_views():
    statements = kafka_ddl(
        "kafka:9092",
        "alo-analyzer-results",
        "alo-clickhouse",
        database="alo",
        cluster="prod",
    )
    assert len(statements) == 4
    assert all("ON CLUSTER 'prod'" in ddl for _, ddl in statements)


def test_string_literals_are_escaped():
    ddl = kafka_queue_ddl("kafka:9092", "topic'one", "group\\one")
    assert "kafka_topic_list = 'topic\\'one'" in ddl
    assert "kafka_group_name = 'group\\\\one'" in ddl


def test_credentials_are_not_embedded_in_table_ddl():
    ddl = kafka_queue_ddl("kafka:9094", "alo-analyzer-results", "alo-clickhouse")
    assert "kafka_sasl_password" not in ddl
    assert "local-password" not in ddl
