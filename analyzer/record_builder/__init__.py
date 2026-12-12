"""Record builder package — public surface for the observability record pipeline."""

import os

from analyzer.stress._cost_indicators import _COST_INDICATORS

from ._assembly import (
    _CLAUSE_COUNT_OUTPUT_KEYS,
    _TRUNCATION_SUFFIX,
    OperationMeta,
    ResponseMetrics,
    resolve_bulk_took,
)
from ._assembly import truncate_body as _truncate_body
from ._builder import (
    _parse_content_length,
    _parse_json_field,
    _parse_upstream_response_time,
    build_record,
    build_records,
    extract_raw_fields,
    partial_error_record,
)
from ._models import RawFields, StressResult

_COST_INDICATOR_KEYS: tuple[str, ...] = tuple(ind.name for ind in _COST_INDICATORS)
_STRESS_COMPONENT_KEYS: tuple[str, ...] = (
    "took",
    "shards",
    "hits",
    "docs_affected",
    "bonus",
)

# Storage cap for `request_body` in ClickHouse.
# ALO_REQUEST_BODY_STORE_MAX_BYTES caps the *stored* request.body string at
# this size (suffix included). Set 0 to disable truncation entirely.
_MAX_BODY_BYTES = int(os.environ.get("ALO_REQUEST_BODY_STORE_MAX_BYTES", "32000"))

__all__ = [
    "_CLAUSE_COUNT_OUTPUT_KEYS",
    "_COST_INDICATOR_KEYS",
    "_MAX_BODY_BYTES",
    "_STRESS_COMPONENT_KEYS",
    "_TRUNCATION_SUFFIX",
    "OperationMeta",
    "RawFields",
    "ResponseMetrics",
    "StressResult",
    "_parse_content_length",
    "_parse_json_field",
    "_parse_upstream_response_time",
    "_truncate_body",
    "build_record",
    "build_records",
    "extract_raw_fields",
    "partial_error_record",
    "resolve_bulk_took",
]
