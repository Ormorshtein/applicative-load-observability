"""Unit tests for analyzer.kafka_loop."""

import json
import unittest

from analyzer._metrics import EVENTS_CONSUMED, EVENTS_PROCESSED
from analyzer.kafka_loop import KafkaRunner, process_message


class TestKafkaLoop(unittest.TestCase):
    def test_error_messages_do_not_commit_missing_offsets(self) -> None:
        class ErrorMessage:
            @staticmethod
            def error():
                return "topic unavailable"

        class Consumer:
            committed = False

            @staticmethod
            def consume(num_messages: int, timeout: float):
                return [ErrorMessage()]

            def commit(self, asynchronous: bool) -> None:
                self.committed = True

        class Producer:
            flushed = False

            def flush(self) -> None:
                self.flushed = True

        consumer = Consumer()
        producer = Producer()
        runner = KafkaRunner(
            consumer=consumer,
            producer=producer,
            input_topic="events",
            output_topic="results",
            build_records_fn=lambda norm: [],
        )

        self.assertEqual(runner.run_once(), 0)
        self.assertFalse(consumer.committed)
        self.assertFalse(producer.flushed)

    def test_valid_event_produces_record(self) -> None:
        event = {
            "schema_version": 2,
            "event_id": "abc",
            "ts": 1762600000.0,
            "cluster": "prod-a",
            "method": "POST",
            "path": "/idx/_search",
            "op": "_search",
            "status": 200,
            "upstream_ms": 12.0,
            "req_bytes": 100,
            "resp_bytes": 200,
            "identity": {"username": "u1", "user_agent": "ua", "app_name": "", "labels": {}},
            "request_body": "{}",
            "request_truncated": False,
            "resp_head": "",
            "resp_gzip": False,
        }
        out = process_message(
            json.dumps(event).encode("utf-8"),
            lambda norm: [{"cluster_name": norm["cluster_name"], "doc": "should_be_stripped"}],
        )
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["kind"], "record")
        self.assertEqual(out[0]["cluster_name"], "prod-a")
        self.assertNotIn("doc", out[0])

    def test_msearch_fan_out(self) -> None:
        event = {"schema_version": 2, "cluster": "prod-a", "method": "POST", "path": "/_msearch"}
        out = process_message(
            json.dumps(event).encode("utf-8"),
            lambda norm: [{"sub": 1}, {"sub": 2}],
        )
        self.assertEqual(len(out), 2)
        self.assertTrue(all(r["kind"] == "record" for r in out))

    def test_malformed_json_produces_dead_letter(self) -> None:
        out = process_message(b"{not-json", lambda norm: [norm])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["kind"], "dead_letter")
        self.assertIn("error", out[0])
        self.assertNotIn("{not-json", out[0]["raw"])

    def test_dead_letter_contains_only_safe_event_metadata(self) -> None:
        event = {
            "schema_version": 1,
            "cluster_name": "prod",
            "path": "/_bulk",
            "request_body": '{"doc":"private value"}',
            "request_headers": {"authorization": "secret"},
        }
        out = process_message(
            json.dumps(event).encode("utf-8"),
            lambda _norm: (_ for _ in ()).throw(ValueError("failed")),
        )
        self.assertEqual(out[0]["kind"], "dead_letter")
        self.assertNotIn("private value", out[0]["raw"])
        self.assertNotIn("secret", out[0]["raw"])
        self.assertIn('"/_bulk"', out[0]["raw"])

    def test_commit_happens_after_successful_result_flush(self) -> None:
        class Message:
            @staticmethod
            def error():
                return None

            @staticmethod
            def value():
                return b'{"schema_version":1}'

        class Consumer:
            committed = False

            @staticmethod
            def consume(num_messages: int, timeout: float):
                return [Message()]

            def commit(self, asynchronous: bool) -> None:
                self.committed = True

        class Producer:
            def __init__(self, pending: int = 0) -> None:
                self.pending = pending
                self.produced = 0

            def produce(self, topic: str, value: bytes, on_delivery) -> None:
                self.produced += 1
                if self.pending == 0:
                    on_delivery(None, None)

            def flush(self, timeout: float) -> int:
                return self.pending

        consumer = Consumer()
        producer = Producer()
        consumed_before = EVENTS_CONSUMED._value.get()
        records_before = EVENTS_PROCESSED.labels(kind="record")._value.get()
        runner = KafkaRunner(
            consumer=consumer,
            producer=producer,
            input_topic="events",
            output_topic="results",
            build_records_fn=lambda _norm: [{"event": "safe"}],
        )
        self.assertEqual(runner.run_once(), 1)
        self.assertTrue(consumer.committed)
        self.assertEqual(EVENTS_CONSUMED._value.get(), consumed_before + 1)
        self.assertEqual(EVENTS_PROCESSED.labels(kind="record")._value.get(), records_before + 1)

        consumer = Consumer()
        producer = Producer(pending=1)
        runner = KafkaRunner(
            consumer=consumer,
            producer=producer,
            input_topic="events",
            output_topic="results",
            build_records_fn=lambda _norm: [{"event": "safe"}],
        )
        with self.assertRaises(RuntimeError):
            runner.run_once()
        self.assertFalse(consumer.committed)


if __name__ == "__main__":
    unittest.main()
