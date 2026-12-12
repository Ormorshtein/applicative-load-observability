"""Event contract (schema_version 1 and 2) normalization and privacy backstop."""

from __future__ import annotations

import json
from typing import Any

SUPPORTED_SCHEMA_VERSIONS = (1, 2)

_SENSITIVE_HEADERS = frozenset({"authorization", "x-api-key", "cookie", "set-cookie"})


def normalize_event(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize a gateway event (v1 raw or v2 stripped) into the analyzer's internal dict.

    v1 events (no ``schema_version`` or ``schema_version == 1``) are returned
    with sensitive headers stripped.
    v2 events (``schema_version == 2``) are mapped to the internal fields
    expected by ``parser`` and ``record_builder``, preserving v2-specific
    fields (``event_id``, ``resp_head``, ``resp_gzip``, ``resp_windows``,
    ``degraded``, ``request_truncated``).
    """
    version = raw.get("schema_version", 1)
    if version not in SUPPORTED_SCHEMA_VERSIONS:
        raise ValueError(f"Unsupported schema_version: {version!r}")

    if version == 1:
        return _strip_headers_v1(raw)

    identity = raw.get("identity") or {}
    labels = identity.get("labels") or {}
    headers: dict[str, Any] = {
        "user-agent": identity.get("user_agent", ""),
    }
    if identity.get("username"):
        headers["x-alo-user"] = identity["username"]
    if identity.get("app_name"):
        headers["x-alo-app"] = identity["app_name"]
    for k, v in labels.items():
        headers[f"x-alo-label-{k}"] = v

    return {
        "schema_version": 2,
        "event_id": raw.get("event_id", ""),
        "@timestamp": raw.get("ts"),
        "cluster_name": raw.get("cluster", ""),
        "method": raw.get("method", ""),
        "uri": raw.get("path", ""),
        "op": raw.get("op", ""),
        "status": raw.get("status", 0),
        "upstream_response_time_ms": raw.get("upstream_ms", 0.0),
        "request_length": raw.get("req_bytes", 0),
        "bytes_sent": raw.get("resp_bytes", 0),
        "client_host": raw.get("client_host", ""),
        "username": identity.get("username", ""),
        "user_agent": identity.get("user_agent", ""),
        "app_name": identity.get("app_name", ""),
        "labels": labels,
        "request_headers": headers,
        "request_body": raw.get("request_body", ""),
        "request_truncated": bool(raw.get("request_truncated", False)),
        "resp_head": raw.get("resp_head", ""),
        "resp_gzip": bool(raw.get("resp_gzip", False)),
        "resp_windows": raw.get("resp_windows"),
        "degraded": raw.get("degraded"),
    }


def _strip_headers_v1(raw: dict[str, Any]) -> dict[str, Any]:
    out = dict(raw)
    headers = out.get("request_headers")
    if isinstance(headers, dict):
        out["request_headers"] = {
            k: v for k, v in headers.items() if k.lower() not in _SENSITIVE_HEADERS
        }
    return out


def privacy_backstop(record: dict[str, Any]) -> dict[str, Any]:
    """Final guarantee that no document content or auth headers are stored."""
    out = dict(record)
    for key in ("doc", "upsert", "_source"):
        out.pop(key, None)

    body = out.get("request_body")
    operation = str(out.get("request_operation", ""))
    if operation in {"_doc", "_create", "index", "create"}:
        out["request_body"] = ""
    elif isinstance(body, str):
        try:
            decoded = json.loads(body)
        except json.JSONDecodeError:
            out["request_body"] = ""
        else:
            out["request_body"] = json.dumps(_remove_document_fields(decoded), ensure_ascii=False)
    elif isinstance(body, (dict, list)):
        out["request_body"] = _remove_document_fields(body)

    headers = out.get("request_headers")
    if isinstance(headers, dict):
        out["request_headers"] = {
            k: v for k, v in headers.items() if k.lower() not in _SENSITIVE_HEADERS
        }
    return out


def _remove_document_fields(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _remove_document_fields(item)
            for key, item in value.items()
            if str(key).lower() not in {"doc", "upsert", "_source"}
        }
    if isinstance(value, list):
        return [_remove_document_fields(item) for item in value]
    return value
