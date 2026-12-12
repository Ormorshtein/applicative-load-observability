"""Kafka consumer/producer loop for the ALO v3 analyzer."""

from __future__ import annotations

import json
import logging
import signal
from collections.abc import Callable
from typing import Any

from analyzer._metrics import EVENTS_CONSUMED, EVENTS_PROCESSED
from analyzer.contract import normalize_event, privacy_backstop

logger = logging.getLogger(__name__)


def process_message(
    raw_bytes: bytes,
    build_records_fn: Callable[[dict[str, Any]], list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Decode, normalize, and score a single Kafka gateway event.

    Returns a list of result dicts, each tagged with ``kind``:
    ``"record"`` for valid observability records (including ``_msearch`` fan-out)
    or ``"dead_letter"`` on parse/build failure.
    """
    raw: dict[str, Any] | None = None
    try:
        decoded = json.loads(raw_bytes.decode("utf-8"))
        if not isinstance(decoded, dict):
            raise ValueError("Event payload must be a JSON object")
        raw = decoded
        norm = normalize_event(raw)
        records = build_records_fn(norm)
        return [{"kind": "record", **privacy_backstop(rec)} for rec in records]
    except Exception as exc:
        logger.warning("Failed to process gateway event: %s", exc)
        safe_event = {}
        if raw is not None:
            for source, target in (
                ("event_id", "event_id"),
                ("schema_version", "schema_version"),
                ("cluster", "cluster_name"),
                ("cluster_name", "cluster_name"),
                ("path", "request_path"),
                ("uri", "request_path"),
                ("method", "request_method"),
                ("status", "response_status"),
                ("op", "request_operation"),
                ("degraded", "degraded"),
            ):
                if source in raw and target not in safe_event:
                    safe_event[target] = raw[source]
        return [
            {
                "kind": "dead_letter",
                "error": f"{type(exc).__name__}: {str(exc)[:512]}",
                "raw": json.dumps(safe_event, ensure_ascii=False),
            }
        ]


class KafkaRunner:
    """At-least-once Kafka consumer -> analyzer -> producer loop."""

    def __init__(
        self,
        consumer: Any,
        producer: Any,
        input_topic: str,
        output_topic: str,
        build_records_fn: Callable[[dict[str, Any]], list[dict[str, Any]]],
        batch_size: int = 100,
        poll_timeout: float = 1.0,
    ) -> None:
        self._consumer = consumer
        self._producer = producer
        self._input_topic = input_topic
        self._output_topic = output_topic
        self._build_records_fn = build_records_fn
        self._batch_size = batch_size
        self._poll_timeout = poll_timeout
        self._running = True

    def stop(self) -> None:
        self._running = False

    def run_once(self) -> int:
        """Consume up to ``batch_size`` messages, produce results, flush, and commit."""
        msgs = self._consumer.consume(num_messages=self._batch_size, timeout=self._poll_timeout)
        if not msgs:
            return 0

        produced = 0
        has_valid_message = False
        delivery_errors: list[str] = []

        def on_delivery(error: Any, _message: Any) -> None:
            if error is not None:
                delivery_errors.append(str(error))

        for msg in msgs:
            if msg.error():
                logger.error("Kafka consumer error: %s", msg.error())
                continue
            has_valid_message = True
            EVENTS_CONSUMED.inc()
            results = process_message(msg.value(), self._build_records_fn)
            for item in results:
                EVENTS_PROCESSED.labels(kind=item["kind"]).inc()
                self._producer.produce(
                    self._output_topic,
                    value=json.dumps(item).encode("utf-8"),
                    on_delivery=on_delivery,
                )
                produced += 1

        if not has_valid_message:
            return 0

        remaining = self._producer.flush(10)
        if remaining:
            raise RuntimeError(f"Kafka producer flush left {remaining} message(s) pending")
        if delivery_errors:
            raise RuntimeError(f"Kafka result delivery failed: {delivery_errors[0]}")
        self._consumer.commit(asynchronous=False)
        return produced

    def run_forever(self) -> None:
        signal.signal(signal.SIGTERM, lambda *_: self.stop())
        signal.signal(signal.SIGINT, lambda *_: self.stop())
        self._consumer.subscribe([self._input_topic])
        try:
            while self._running:
                self.run_once()
        finally:
            self._consumer.close()
