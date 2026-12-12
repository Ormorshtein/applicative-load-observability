"""Builds the observability record from a raw Nginx payload. No I/O."""

import json
import logging
from typing import Any

from .._decompression import decompress_body
from ..parser import (
    parse_bulk_doc_count,
    parse_docs_affected,
    parse_es_took_ms,
    parse_hits,
    parse_operation,
    parse_shards_total,
    parse_shards_total_bulk,
    parse_target,
    scrub_bulk_template,
    scrub_template,
)
from ..parser._v2 import parse_bulk_summary, parse_msearch_windows, parse_response_head
from ._assembly import (
    OperationMeta,
    ResponseMetrics,
    assemble_record,
    resolve_bulk_took,
    truncate_body,
)
from ._assembly import utc_timestamp as _utc_timestamp
from ._models import RawFields
from ._msearch import build_msearch_records
from ._stress import compute_stress

logger = logging.getLogger(__name__)


def _parse_json_field(raw: str) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        result = json.loads(raw)
        return result if isinstance(result, dict) else {}
    except json.JSONDecodeError as exc:
        logger.debug("body field not JSON: %s", exc)
        return {}


def _parse_upstream_response_time(raw: str) -> float:
    if not raw:
        return 0.0
    try:
        return float(raw) * 1000
    except (ValueError, TypeError):
        logger.debug("bad upstream_response_time: %r", raw)
        return 0.0


def _parse_content_length(raw: str) -> int:
    if not raw:
        return 0
    try:
        return int(raw)
    except (ValueError, TypeError):
        logger.debug("bad content_length: %r", raw)
        return 0


def extract_raw_fields(payload: dict[str, Any]) -> RawFields:
    request_value = payload.get("request_body", "")
    if isinstance(request_value, dict):
        raw_body = json.dumps(request_value, ensure_ascii=False)
    else:
        raw_body = decompress_body(str(request_value or ""))

    if payload.get("schema_version") == 2:
        response_body = _response_window_body(
            parse_response_head(
                payload.get("resp_head", ""),
                bool(payload.get("resp_gzip", False)),
            )
        )
        if payload.get("op") == "_msearch":
            response_body = {
                "responses": [
                    _response_window_body(window)
                    for window in parse_msearch_windows(payload.get("resp_windows"))
                ]
            }
    else:
        response_body = _parse_json_field(decompress_body(payload.get("response_body", "")))

    upstream_ms = payload.get("upstream_response_time_ms")
    if upstream_ms is None:
        upstream_ms = payload.get("upstream_ms")
    gateway_took_ms = (
        float(upstream_ms or 0)
        if upstream_ms is not None
        else _parse_upstream_response_time(payload.get("upstream_response_time", ""))
    )

    return RawFields(
        method=payload.get("method", "GET"),
        path=payload.get("path", payload.get("uri", "/")),
        headers=payload.get("headers", payload.get("request_headers", {})),
        request_body=_parse_json_field(raw_body),
        request_body_raw=raw_body,
        response_body=response_body,
        client_host=payload.get("client_host", ""),
        response_status=int(payload.get("response_status", payload.get("status", 0))),
        gateway_took_ms=gateway_took_ms,
        request_size_bytes=int(
            payload.get("request_size_bytes", payload.get("request_length", 0))
            or _parse_content_length(payload.get("content_length", ""))
        ),
        response_size_bytes=int(payload.get("response_size_bytes", payload.get("bytes_sent", 0))),
        cluster_name=payload.get("cluster_name", "default"),
    )


def _response_window_body(window: dict[str, Any]) -> dict[str, Any]:
    response: dict[str, Any] = {}
    if "took" in window:
        response["took"] = window["took"]
    if "timed_out" in window:
        response["timed_out"] = window["timed_out"]
    if "status" in window:
        response["status"] = window["status"]
    if "errors" in window:
        response["errors"] = window["errors"]
    if "hits_total" in window:
        response["hits"] = {
            "total": {
                "value": window["hits_total"],
                "relation": window.get("hits_total_relation", "eq"),
            }
        }
    if any(key in window for key in ("shards_total", "shards_successful", "shards_failed")):
        response["_shards"] = {
            "total": window.get("shards_total", 0),
            "successful": window.get("shards_successful", 0),
            "failed": window.get("shards_failed", 0),
        }
    return response


def build_record(raw: RawFields) -> dict[str, Any]:
    operation = parse_operation(raw.method, raw.path)

    if operation == "_msearch":
        return {"_msearch_records": build_msearch_records(raw)}

    target = parse_target(raw.path)
    bulk_summary = parse_bulk_summary(raw.request_body_raw) if operation == "_bulk" else None
    if operation == "_bulk":
        if bulk_summary:
            targets = bulk_summary["bulk_indices"]
            template = json.dumps(
                {"actions": sorted(bulk_summary["bulk_actions"]), "target": targets or ["_all"]},
                sort_keys=True,
            )
            if target == "_all" and targets:
                target = ",".join(targets)
        else:
            template, bulk_target = scrub_bulk_template(raw.request_body_raw)
            if target == "_all":
                target = bulk_target
    else:
        template = scrub_template(raw.request_body) if raw.request_body else ""

    hits, hits_lower_bound = parse_hits(raw.response_body)
    shards_total = (
        parse_shards_total_bulk(raw.response_body)
        if operation == "_bulk"
        else parse_shards_total(raw.response_body)
    )
    docs_affected = parse_docs_affected(operation, raw.response_body)
    bulk_doc_count = (
        bulk_summary["bulk_items"]
        if bulk_summary
        else parse_bulk_doc_count(raw.request_body_raw)
        if operation == "_bulk"
        else 0
    )
    es_took_ms = resolve_bulk_took(
        operation,
        parse_es_took_ms(raw.response_body),
        raw.gateway_took_ms,
    )

    stress = compute_stress(
        operation,
        raw,
        es_took_ms,
        hits,
        hits_lower_bound,
        shards_total,
        docs_affected,
        bulk_doc_count,
    )

    extra = {"request_body": template} if operation == "_bulk" and not bulk_summary else None
    return assemble_record(
        raw,
        OperationMeta(operation=operation, target=target, template=template),
        ResponseMetrics(
            es_took_ms=es_took_ms,
            hits=hits,
            shards_total=shards_total,
            docs_affected=docs_affected,
            bulk_doc_count=bulk_doc_count,
        ),
        stress,
        extra=extra,
    )


def build_records(raw: RawFields) -> list[dict[str, Any]]:
    """Build one record per captured request, including ``_msearch`` fan-out."""
    if parse_operation(raw.method, raw.path) == "_msearch":
        return build_msearch_records(raw)
    return [build_record(raw)]


def partial_error_record(payload: dict[str, Any], exc: Exception) -> dict[str, Any]:
    raw_text, _ = truncate_body(json.dumps(payload, ensure_ascii=False))
    return {
        "timestamp": _utc_timestamp(),
        "cluster_name": payload.get("cluster_name", "default"),
        "error": str(exc),
        "request_path": payload.get("path", ""),
        "request_method": payload.get("method", ""),
        "raw": raw_text,
    }
