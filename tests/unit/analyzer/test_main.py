"""Unit tests for analyzer.main HTTP health/metrics server."""

import threading
import unittest
import urllib.request
from http.server import HTTPServer
from unittest.mock import patch

from analyzer.main import _HealthHandler, _kafka_client_config


class TestAnalyzerMain(unittest.TestCase):
    def test_kafka_scram_config(self) -> None:
        environment = {
            "KAFKA_BROKERS": "kafka:9094",
            "KAFKA_SECURITY_PROTOCOL": "SASL_PLAINTEXT",
            "KAFKA_SASL_MECHANISM": "SCRAM-SHA-256",
            "KAFKA_SASL_USERNAME": "alo-test",
            "KAFKA_SASL_PASSWORD": "test-password",
        }
        with patch.dict("os.environ", environment, clear=True):
            self.assertEqual(
                _kafka_client_config(),
                {
                    "bootstrap.servers": "kafka:9094",
                    "security.protocol": "SASL_PLAINTEXT",
                    "sasl.mechanisms": "SCRAM-SHA-256",
                    "sasl.username": "alo-test",
                    "sasl.password": "test-password",
                },
            )

    def test_kafka_sasl_config_requires_both_credentials(self) -> None:
        with patch.dict(
            "os.environ",
            {"KAFKA_SECURITY_PROTOCOL": "SASL_PLAINTEXT", "KAFKA_SASL_USERNAME": "alo-test"},
            clear=True,
        ):
            with self.assertRaisesRegex(ValueError, "Both KAFKA_SASL_USERNAME"):
                _kafka_client_config()

    def test_health_endpoint(self) -> None:
        server = HTTPServer(("127.0.0.1", 0), _HealthHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health") as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.read(), b'{"status":"ok"}')
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
