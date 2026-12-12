"""Unit tests for schema_version 2 event contract and summary-aware parsers."""

import base64
import gzip
import json
import unittest
from pathlib import Path

from analyzer.contract import normalize_event, privacy_backstop
from analyzer.parser._v2 import (
    parse_bulk_summary,
    parse_msearch_windows,
    parse_response_head,
)
from analyzer.record_builder import build_records, extract_raw_fields

FIXTURES_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "contract"


class TestContractV2(unittest.TestCase):
    def test_bulk_summary_fixture(self) -> None:
        raw = json.loads((FIXTURES_DIR / "bulk_summary.json").read_text(encoding="utf-8"))
        norm = normalize_event(raw)
        self.assertEqual(norm["schema_version"], 2)
        self.assertEqual(norm["cluster_name"], "prod-a")
        self.assertEqual(norm["username"], "ingest-svc")
        self.assertNotIn("authorization", norm["request_headers"])

        bulk = parse_bulk_summary(norm["request_body"])
        self.assertIsNotNone(bulk)
        assert bulk is not None
        self.assertEqual(bulk["bulk_items"], 48000)
        self.assertEqual(bulk["bulk_bytes"], 51200000)
        self.assertEqual(bulk["bulk_max_doc_bytes"], 4100)
        self.assertEqual(bulk["bulk_indices"], ["logs-app"])
        self.assertEqual(bulk["bulk_pipelines"], ["parse"])

        head = parse_response_head(norm["resp_head"], norm["resp_gzip"])
        self.assertEqual(head["took"], 171)
        self.assertFalse(head["errors"])
        self.assertEqual(head["shards_total"], 2)
        self.assertEqual(head["shards_successful"], 2)
        self.assertEqual(head["shards_failed"], 0)

        record = build_records(extract_raw_fields(norm))[0]
        self.assertEqual(record["request_operation"], "_bulk")
        self.assertEqual(record["request_bulk_doc_count"], 48000)
        self.assertEqual(record["request_path"], "/logs-app/_bulk")
        self.assertEqual(record["identity_username"], "ingest-svc")
        self.assertNotIn("secret", record["request_body"])

    def test_v2_msearch_uses_windows_and_fans_out(self) -> None:
        event = {
            "schema_version": 2,
            "cluster": "prod-a",
            "method": "POST",
            "path": "/_msearch",
            "op": "_msearch",
            "status": 200,
            "upstream_ms": 10,
            "req_bytes": 100,
            "resp_bytes": 200,
            "identity": {},
            "request_body": '{"index":"a"}\n{"query":{"match_all":{}}}\n'
            '{"index":"b"}\n{"query":{"match_all":{}}}\n',
            "resp_head": "",
            "resp_windows": [
                '"took":12,"_shards":{"total":1,"successful":1,"failed":0},'
                '"hits":{"total":{"value":5,"relation":"eq"}}',
                '"took":22,"_shards":{"total":2,"successful":2,"failed":0},'
                '"hits":{"total":{"value":7,"relation":"eq"}}',
            ],
        }
        records = build_records(extract_raw_fields(normalize_event(event)))
        self.assertEqual(len(records), 2)
        self.assertEqual([record["response_es_took_ms"] for record in records], [12, 22])
        self.assertEqual([record["response_hits"] for record in records], [5, 7])
        self.assertEqual([record["request_target"] for record in records], ["a", "b"])

    def test_gzip_response_head(self) -> None:
        payload = (
            b'{"took":42,"timed_out":false,"_shards":{"total":5,"successful":5,"failed":0},'
            b'"hits":{"total":{"value":1234,"relation":"eq"}}}'
        )
        compressed = gzip.compress(payload)[:80]  # truncated gzip prefix
        head = parse_response_head(compressed.decode("latin-1"), resp_gzip=True)
        self.assertEqual(head["took"], 42)
        self.assertFalse(head["timed_out"])

    def test_base64_gzip_response_head(self) -> None:
        payload = b'{"took":73,"errors":false,"_shards":{"total":3,"successful":3,"failed":0}}'
        encoded = "gzip+b64:" + base64.b64encode(gzip.compress(payload)[:80]).decode()
        head = parse_response_head(encoded, resp_gzip=True)
        self.assertEqual(head["took"], 73)
        self.assertFalse(head["errors"])

    def test_msearch_windows(self) -> None:
        windows = [
            '"took":12,"timed_out":false,"_shards":{"total":1,"successful":1,"failed":0},"hits":{"total":{"value":50,"relation":"eq"}}',
            '"took":88,"timed_out":true,"status":200',
        ]
        parsed = parse_msearch_windows(windows)
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["took"], 12)
        self.assertEqual(parsed[0]["hits_total"], 50)
        self.assertEqual(parsed[1]["took"], 88)
        self.assertTrue(parsed[1]["timed_out"])
        self.assertEqual(parsed[1]["status"], 200)

    def test_privacy_backstop_and_v1_compat(self) -> None:
        v1 = {
            "method": "POST",
            "uri": "/idx/_search",
            "request_headers": {"Authorization": "Bearer secret", "User-Agent": "ua"},
            "doc": {"secret": "data"},
        }
        norm = normalize_event(v1)
        self.assertNotIn("Authorization", norm["request_headers"])
        cleaned = privacy_backstop(norm)
        self.assertNotIn("doc", cleaned)
        self.assertNotIn("Authorization", cleaned["request_headers"])

    def test_privacy_backstop_removes_nested_document_payloads(self) -> None:
        cleaned = privacy_backstop(
            {
                "request_operation": "_update",
                "request_body": json.dumps(
                    {
                        "doc": {"secret": "document"},
                        "upsert": {"secret": "upsert"},
                        "script": {"source": "counter += params.value", "params": {"value": 4}},
                    }
                ),
            }
        )
        self.assertNotIn("document", cleaned["request_body"])
        self.assertNotIn("upsert", cleaned["request_body"])
        self.assertIn("counter += params.value", cleaned["request_body"])


if __name__ == "__main__":
    unittest.main()
