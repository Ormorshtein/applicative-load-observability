"""Summary-aware parsers for v2 stripped gateway events."""

from __future__ import annotations

import base64
import json
import re
import zlib
from typing import Any

_RE_TOOK = re.compile(r'"took"\s*:\s*(\d+)')
_RE_TIMED_OUT = re.compile(r'"timed_out"\s*:\s*(true|false)')
_RE_ERRORS = re.compile(r'"errors"\s*:\s*(true|false)')
_RE_HITS_TOTAL = re.compile(r'"hits"\s*:\s*\{\s*"total"\s*:\s*(?:\{\s*"value"\s*:\s*(\d+)|(\d+))')
_RE_HITS_RELATION = re.compile(
    r'"hits"\s*:\s*\{\s*"total"\s*:\s*\{\s*"value"\s*:\s*\d+\s*,\s*"relation"\s*:\s*"([^"]+)"'
)
_RE_SHARDS = re.compile(
    r'"_shards"\s*:\s*\{\s*"total"\s*:\s*(\d+)\s*,\s*"successful"\s*:\s*(\d+)(?:\s*,\s*"skipped"\s*:\s*\d+)?\s*,\s*"failed"\s*:\s*(\d+)'
)
_RE_STATUS = re.compile(r'"status"\s*:\s*(\d+)')


def parse_bulk_summary(request_body: str | dict[str, Any]) -> dict[str, Any] | None:
    """Parse ``_alo_bulk_summary`` from a v2 stripped bulk request body.

    Returns ``None`` if the body is not a bulk summary.
    """
    if isinstance(request_body, str):
        if "_alo_bulk_summary" not in request_body:
            return None
        try:
            data = json.loads(request_body)
        except json.JSONDecodeError:
            return None
    elif isinstance(request_body, dict):
        data = request_body
    else:
        return None

    summary = data.get("_alo_bulk_summary")
    if not isinstance(summary, dict):
        return None

    groups = summary.get("groups") or []
    total_items = 0
    total_bytes = 0
    max_doc_bytes = 0
    actions: dict[str, int] = {}
    indices: set[str] = set()
    pipelines: set[str] = set()
    update_scripts = 0
    update_upserts = 0

    for grp in groups:
        if not isinstance(grp, dict):
            continue
        count = int(grp.get("count", 0))
        b = int(grp.get("bytes", 0))
        m = int(grp.get("max", 0))
        total_items += count
        total_bytes += b
        if m > max_doc_bytes:
            max_doc_bytes = m
        action = str(grp.get("action", "index"))
        actions[action] = actions.get(action, 0) + count
        if grp.get("index"):
            indices.add(str(grp["index"]))
        if grp.get("pipeline"):
            pipelines.add(str(grp["pipeline"]))
        update_scripts += int(grp.get("scripts", 0))
        update_upserts += int(grp.get("upserts", 0))

    return {
        "bulk_items": total_items,
        "bulk_bytes": total_bytes,
        "bulk_max_doc_bytes": max_doc_bytes,
        "bulk_actions": actions,
        "bulk_indices": sorted(indices),
        "bulk_pipelines": sorted(pipelines),
        "bulk_update_scripts": update_scripts,
        "bulk_update_upserts": update_upserts,
    }


def inflate_gzip_prefix(data: bytes | str) -> str:
    """Inflate a truncated gzip response head using streaming zlib."""
    raw = data.encode("latin-1") if isinstance(data, str) else data
    if not raw:
        return ""
    if raw.startswith(b"gzip+b64:"):
        try:
            raw = base64.b64decode(raw[len(b"gzip+b64:") :], validate=True)
        except ValueError:
            return ""
    decomp = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        out = decomp.decompress(raw)
        out += decomp.flush()
    except zlib.error:
        # Partial/truncated stream: return whatever was decompressed before EOF/error.
        out = b""
        decomp2 = zlib.decompressobj(16 + zlib.MAX_WBITS)
        for i in range(1, len(raw) + 1):
            try:
                out += decomp2.decompress(raw[i - 1 : i])
            except zlib.error:
                break
    return out.decode("utf-8", errors="replace")


def parse_response_head(resp_head: str, resp_gzip: bool = False) -> dict[str, Any]:
    """Extract ES response metadata from a (possibly truncated) response head."""
    text = inflate_gzip_prefix(resp_head) if resp_gzip and resp_head else resp_head
    result: dict[str, Any] = {}
    if not text:
        return result

    if m := _RE_TOOK.search(text):
        result["took"] = int(m.group(1))
    if m := _RE_TIMED_OUT.search(text):
        result["timed_out"] = m.group(1) == "true"
    if m := _RE_ERRORS.search(text):
        result["errors"] = m.group(1) == "true"
    if m := _RE_HITS_TOTAL.search(text):
        val = m.group(1) or m.group(2)
        if val is not None:
            result["hits_total"] = int(val)
    if m := _RE_HITS_RELATION.search(text):
        result["hits_total_relation"] = m.group(1)
    if m := _RE_SHARDS.search(text):
        result["shards_total"] = int(m.group(1))
        result["shards_successful"] = int(m.group(2))
        result["shards_failed"] = int(m.group(3))
    return result


def parse_msearch_windows(resp_windows: list[str] | None) -> list[dict[str, Any]]:
    """Extract per-sub-query metadata from ``_msearch`` response anchor windows."""
    if not resp_windows:
        return []
    parsed: list[dict[str, Any]] = []
    for win in resp_windows:
        entry = parse_response_head(win, resp_gzip=False)
        if m := _RE_STATUS.search(win):
            entry["status"] = int(m.group(1))
        parsed.append(entry)
    return parsed
