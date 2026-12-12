#!/usr/bin/env bash
set -euo pipefail

job="${1:-}"

case "$job" in
  lint)
    uv run ruff check .
    uv run ruff format --check .
    ;;
  typecheck)
    uv run mypy analyzer/
    ;;
  test)
    uv run pytest tests/unit/ --cov=analyzer --cov-report=term-missing
    ;;
  chart)
    helm lint helm/alo \
      --set global.clusterName=ci \
      --set gateway.elasticsearch.url=http://elasticsearch:9200
    helm template alo helm/alo \
      --set global.clusterName=ci \
      --set gateway.elasticsearch.url=http://elasticsearch:9200 >/dev/null
    ;;
  *)
    echo "Usage: $0 {lint|typecheck|test|chart}" >&2
    exit 2
    ;;
esac
