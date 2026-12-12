"""Ensure committed Grafana dashboard JSONs match the Python builders."""

import json
from pathlib import Path

import pytest

from grafana._dashboard_builders import (
    build_cost_indicators_dashboard,
    build_main_dashboard,
    build_main_dashboard_he,
    build_usage_dashboard,
)
from grafana._health_dashboard import build_health_dashboard

HELM_FILES_DIR = Path(__file__).resolve().parents[3] / "helm" / "alo" / "files"

DASHBOARDS = [
    (build_main_dashboard, "grafana-alo-main.json"),
    (build_main_dashboard_he, "grafana-alo-main-he.json"),
    (build_cost_indicators_dashboard, "grafana-alo-cost-indicators.json"),
    (build_usage_dashboard, "grafana-alo-usage.json"),
    (build_health_dashboard, "grafana-alo-health.json"),
]


@pytest.mark.parametrize(("builder", "filename"), DASHBOARDS)
def test_dashboard_in_sync(builder, filename: str) -> None:
    committed_path = HELM_FILES_DIR / filename
    assert committed_path.is_file(), f"Missing committed dashboard: {committed_path}"
    committed = committed_path.read_text(encoding="utf-8")
    generated = json.dumps(builder(), indent=2)
    assert committed == generated, (
        f"{filename} is out of sync with its builder; "
        "run `python -m grafana._dashboards` to regenerate."
    )
