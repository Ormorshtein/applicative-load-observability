"""ALO v3 analyzer entrypoint: Kafka consumer/producer loop + /health and /metrics."""

from __future__ import annotations

import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

from ._logging import configure_logging
from .kafka_loop import KafkaRunner
from .record_builder import build_records, extract_raw_fields

configure_logging()


class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/health":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
        elif self.path == "/metrics":
            from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

            body = generate_latest()
            self.send_response(200)
            self.send_header("Content-Type", CONTENT_TYPE_LATEST)
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format: str, *args: Any) -> None:
        return


def _start_http_server(host: str, port: int) -> HTTPServer:
    server = HTTPServer((host, port), _HealthHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def _kafka_client_config() -> dict[str, str]:
    config = {"bootstrap.servers": os.environ.get("KAFKA_BROKERS", "kafka:9092")}
    protocol = os.environ.get("KAFKA_SECURITY_PROTOCOL", "PLAINTEXT").upper()
    if protocol not in {"PLAINTEXT", "SSL", "SASL_PLAINTEXT", "SASL_SSL"}:
        raise ValueError(f"Unsupported Kafka security protocol: {protocol}")
    config["security.protocol"] = protocol

    username = os.environ.get("KAFKA_SASL_USERNAME", "")
    password = os.environ.get("KAFKA_SASL_PASSWORD", "")
    if (username == "") != (password == ""):
        raise ValueError("Both KAFKA_SASL_USERNAME and KAFKA_SASL_PASSWORD are required")
    if protocol.startswith("SASL_"):
        if username == "":
            raise ValueError(f"Kafka SASL credentials are required for {protocol}")
        config["sasl.mechanisms"] = os.environ.get("KAFKA_SASL_MECHANISM", "SCRAM-SHA-256")
        config["sasl.username"] = username
        config["sasl.password"] = password
    elif username:
        raise ValueError(f"Kafka SASL credentials cannot be used with {protocol}")

    ca_location = os.environ.get("KAFKA_SSL_CA_LOCATION", "")
    if ca_location:
        config["ssl.ca.location"] = ca_location
    return config


def main() -> None:
    from confluent_kafka import Consumer, Producer

    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))
    _start_http_server(host, port)

    group_id = os.environ.get("KAFKA_GROUP_ID", "alo-analyzer")
    input_topic = os.environ.get("KAFKA_EVENTS_TOPIC", "alo-gateway-events")
    output_topic = os.environ.get("KAFKA_RESULTS_TOPIC", "alo-analyzer-results")

    client_config = _kafka_client_config()
    consumer = Consumer(
        {
            **client_config,
            "group.id": group_id,
            "auto.offset.reset": "earliest",
            "enable.auto.commit": False,
        }
    )
    producer = Producer(client_config)

    runner = KafkaRunner(
        consumer=consumer,
        producer=producer,
        input_topic=input_topic,
        output_topic=output_topic,
        build_records_fn=lambda norm: build_records(extract_raw_fields(norm)),
    )
    runner.run_forever()


if __name__ == "__main__":
    main()
