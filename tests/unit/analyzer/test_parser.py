"""Unit tests for analyzer/parser.py — all extraction functions."""

import base64
import json

import pytest

from analyzer.parser import (
    parse_applicative_provider,
    parse_bulk_doc_count,
    parse_docs_affected,
    parse_es_took_ms,
    parse_geo_vertex_count,
    parse_hits,
    parse_labels,
    parse_operation,
    parse_shards_total,
    parse_shards_total_bulk,
    parse_size,
    parse_target,
    parse_user_agent,
    parse_username,
    scrub_bulk_template,
    scrub_template,
)

# ---------------------------------------------------------------------------
# Header extraction: parse_username
# ---------------------------------------------------------------------------


class TestParseUsername:
    def test_gateway_username_without_authorization_header(self):
        assert parse_username({"x-alo-user": "alice"}) == "alice"

    def test_basic_auth(self):
        token = base64.b64encode(b"alice:password").decode()
        assert parse_username({"authorization": f"Basic {token}"}) == "alice"

    def test_basic_auth_no_password(self):
        token = base64.b64encode(b"bob:").decode()
        assert parse_username({"authorization": f"Basic {token}"}) == "bob"

    def test_basic_auth_colon_in_password(self):
        token = base64.b64encode(b"carol:p@ss:word").decode()
        assert parse_username({"authorization": f"Basic {token}"}) == "carol"

    def test_no_auth_header(self):
        assert parse_username({}) == ""

    def test_empty_auth_header(self):
        assert parse_username({"authorization": ""}) == ""

    def test_bearer_token_ignored(self):
        assert parse_username({"authorization": "Bearer eyJhbGciOiJI..."}) == ""

    def test_invalid_base64(self):
        assert parse_username({"authorization": "Basic !!!invalid!!!"}) == ""

    def test_case_sensitive_prefix(self):
        token = base64.b64encode(b"dave:pw").decode()
        # "basic " (lowercase) should not match — prefix is "Basic "
        assert parse_username({"authorization": f"basic {token}"}) == ""


# ---------------------------------------------------------------------------
# Header extraction: parse_applicative_provider
# ---------------------------------------------------------------------------


class TestParseApplicativeProvider:
    def test_x_app_name_fallback(self):
        assert parse_applicative_provider({"x-app-name": "catalog-sync"}) == "catalog-sync"

    def test_x_opaque_id_is_ignored(self):
        # x-opaque-id (e.g. Kibana's per-request opaque IDs) is not a
        # low-cardinality provider name — dropped as a source entirely, so
        # its presence should fall through to the next signal.
        headers = {"x-opaque-id": "kibana:9f2c-random-uuid", "user-agent": "curl/7.81.0"}
        assert parse_applicative_provider(headers) == "curl"

    def test_user_agent_fallback(self):
        assert (
            parse_applicative_provider({"user-agent": "elasticsearch-py/8.13.0"})
            == "elasticsearch-py"
        )

    def test_user_agent_with_space(self):
        assert parse_applicative_provider({"user-agent": "curl 7.81.0"}) == "curl"

    def test_no_headers(self):
        assert parse_applicative_provider({}) == ""

    def test_all_empty(self):
        headers = {"x-opaque-id": "", "x-app-name": "", "user-agent": ""}
        assert parse_applicative_provider(headers) == ""

    def test_x_app_name_priority_over_user_agent(self):
        headers = {"x-app-name": "my-app", "user-agent": "curl/7.81.0"}
        assert parse_applicative_provider(headers) == "my-app"


# ---------------------------------------------------------------------------
# Header extraction: parse_user_agent
# ---------------------------------------------------------------------------


class TestParseUserAgent:
    def test_present(self):
        assert parse_user_agent({"user-agent": "curl/7.81.0"}) == "curl/7.81.0"

    def test_missing(self):
        assert parse_user_agent({}) == ""


# ---------------------------------------------------------------------------
# Header extraction: parse_labels
# ---------------------------------------------------------------------------


class TestParseLabels:
    def test_single_label(self):
        assert parse_labels({"x-alo-team": "payments"}) == {"team": "payments"}

    def test_multiple_labels(self):
        headers = {"x-alo-team": "payments", "x-alo-env": "staging"}
        assert parse_labels(headers) == {"team": "payments", "env": "staging"}

    def test_gateway_identity_headers_are_not_labels(self):
        headers = {"x-alo-user": "alice", "x-alo-app": "search-api", "x-alo-team": "payments"}
        assert parse_labels(headers) == {"team": "payments"}

    def test_ignores_non_alo_headers(self):
        headers = {"x-alo-team": "payments", "user-agent": "curl/7", "authorization": "Basic abc"}
        assert parse_labels(headers) == {"team": "payments"}

    def test_no_alo_headers(self):
        assert parse_labels({"user-agent": "curl/7"}) == {}

    def test_empty_headers(self):
        assert parse_labels({}) == {}

    def test_bare_prefix_ignored(self):
        assert parse_labels({"x-alo-": "empty-key"}) == {}

    def test_value_coerced_to_string(self):
        assert parse_labels({"x-alo-count": 42}) == {"count": "42"}

    def test_mixed_with_similar_prefixes(self):
        headers = {"x-alo-team": "a", "x-aloo-team": "b", "x-al-team": "c"}
        assert parse_labels(headers) == {"team": "a"}


# ---------------------------------------------------------------------------
# Path parsing: parse_target
# ---------------------------------------------------------------------------


class TestParseTarget:
    @pytest.mark.parametrize(
        "path, expected",
        [
            ("/products/_search", "products"),
            ("/logs-*/_search", "logs-*"),
            ("/index1,index2/_search", "index1,index2"),
            ("/_search", "_all"),
            ("/myindex/_doc/123", "myindex"),
            ("/_bulk", "_all"),
            ("/myindex/_update_by_query", "myindex"),
            ("/", "_all"),
            ("", "_all"),
            ("/myindex/_create/abc", "myindex"),
        ],
        ids=[
            "single_index",
            "wildcard",
            "multi_index",
            "no_index",
            "doc_path",
            "bulk_no_index",
            "nested_path",
            "root",
            "empty",
            "create",
        ],
    )
    def test_parse_target(self, path, expected):
        assert parse_target(path) == expected


# ---------------------------------------------------------------------------
# Path parsing: parse_operation
# ---------------------------------------------------------------------------


class TestParseOperation:
    @pytest.mark.parametrize(
        "method, path, expected",
        [
            ("POST", "/products/_search", "_search"),
            ("POST", "/_bulk", "_bulk"),
            ("PUT", "/myindex/_doc/123", "index"),
            ("DELETE", "/myindex/_doc/123", "delete"),
            ("PUT", "/myindex/_create/abc", "_create"),
            ("POST", "/myindex/_update/abc", "_update"),
            ("POST", "/myindex/_update_by_query", "_update_by_query"),
            ("POST", "/myindex/_delete_by_query", "_delete_by_query"),
            ("GET", "/myindex", "get"),
            ("PUT", "/myindex", "index"),
            ("DELETE", "/myindex", "delete"),
            ("GET", "/", "get"),
            ("POST", "/", "index"),
            ("GET", "/myindex/_doc/123", "get"),
            ("HEAD", "/myindex/_doc/123", "get"),
            ("POST", "/myindex/_doc", "index"),
            ("POST", "/myindex/_count", "_count"),
            ("POST", "/myindex/_validate/query", "_validate"),
            ("POST", "/_msearch", "_msearch"),
        ],
        ids=[
            "search",
            "bulk",
            "doc_put_index",
            "doc_delete",
            "create",
            "update",
            "update_by_query",
            "delete_by_query",
            "get_index",
            "put_index",
            "delete_index",
            "root_get",
            "root_post",
            "doc_get",
            "head_is_get",
            "post_doc_index",
            "count",
            "validate",
            "msearch",
        ],
    )
    def test_parse_operation(self, method, path, expected):
        assert parse_operation(method, path) == expected


# ---------------------------------------------------------------------------
# Request body extraction
# ---------------------------------------------------------------------------


class TestParseSize:
    def test_explicit_size(self):
        assert parse_size({"size": 50}) == 50

    def test_default_size(self):
        assert parse_size({}) == 10

    def test_zero_size(self):
        assert parse_size({"size": 0}) == 0


class TestScrubTemplate:
    def test_simple_query(self):
        body = {"query": {"match": {"title": "shoes"}}, "size": 10}
        result = json.loads(scrub_template(body))
        assert result == {"query": {"match": {"title": "?"}}, "size": "?"}

    def test_nested_values_scrubbed(self):
        body = {"query": {"bool": {"must": [{"term": {"color": "red"}}]}}}
        result = json.loads(scrub_template(body))
        assert result == {"query": {"bool": {"must": [{"term": {"color": "?"}}]}}}

    def test_empty_body(self):
        assert scrub_template({}) == "{}"

    def test_list_values(self):
        body = {"terms": {"ids": [1, 2, 3]}}
        result = json.loads(scrub_template(body))
        assert result == {"terms": {"ids": ["?", "?", "?"]}}

    def test_sort_keys(self):
        body = {"z_field": 1, "a_field": 2}
        template = scrub_template(body)
        assert template.index("a_field") < template.index("z_field")


class TestScrubBulkTemplate:
    def test_index_actions(self):
        body = (
            '{"index":{"_index":"products"}}\n'
            '{"title":"shoes"}\n'
            '{"index":{"_index":"products"}}\n'
            '{"title":"hat"}\n'
        )
        template, targets = scrub_bulk_template(body)
        result = json.loads(template)
        assert result["actions"] == ["index"]
        assert result["target"] == ["products"]
        assert targets == "products"

    def test_mixed_actions(self):
        body = (
            '{"index":{"_index":"products"}}\n'
            '{"title":"shoes"}\n'
            '{"delete":{"_index":"logs","_id":"1"}}\n'
        )
        template, targets = scrub_bulk_template(body)
        result = json.loads(template)
        assert sorted(result["actions"]) == ["delete", "index"]
        assert sorted(result["target"]) == ["logs", "products"]
        assert "logs" in targets
        assert "products" in targets

    def test_multiple_indices(self):
        body = '{"index":{"_index":"idx1"}}\n{"data":1}\n{"create":{"_index":"idx2"}}\n{"data":2}\n'
        template, targets = scrub_bulk_template(body)
        result = json.loads(template)
        assert sorted(result["target"]) == ["idx1", "idx2"]
        assert targets == "idx1,idx2"

    def test_empty_body(self):
        template, targets = scrub_bulk_template("")
        assert template == ""
        assert targets == "_all"

    def test_no_index_in_actions(self):
        body = '{"index":{}}\n{"data":1}\n'
        template, targets = scrub_bulk_template(body)
        result = json.loads(template)
        assert result["target"] == ["_all"]
        assert targets == "_all"

    def test_malformed_lines_skipped(self):
        body = 'not json\n{"index":{"_index":"products"}}\n{"data":1}\n'
        template, targets = scrub_bulk_template(body)
        result = json.loads(template)
        assert result["actions"] == ["index"]
        assert targets == "products"

    def test_blank_lines_skipped(self):
        body = '\n{"index":{"_index":"products"}}\n\n{"data":1}\n\n'
        template, _targets = scrub_bulk_template(body)
        result = json.loads(template)
        assert result["actions"] == ["index"]

    def test_doc_body_with_action_like_field_name(self):
        """Document body containing a field named 'index' must not crash."""
        body = (
            '{"index":{"_index":"products"}}\n'
            '{"title":"shoes","index":42}\n'
            '{"index":{"_index":"products"}}\n'
            '{"title":"hat","delete":"never"}\n'
        )
        template, targets = scrub_bulk_template(body)
        result = json.loads(template)
        assert result["actions"] == ["index"]
        assert targets == "products"


class TestParseBulkDocCount:
    def test_empty_body(self):
        assert parse_bulk_doc_count("") == 0

    def test_single_index_action(self):
        body = '{"index":{"_index":"products"}}\n{"title":"shoes"}\n'
        assert parse_bulk_doc_count(body) == 1

    def test_multiple_index_actions(self):
        body = (
            '{"index":{"_index":"products"}}\n{"title":"shoes"}\n'
            '{"index":{"_index":"products"}}\n{"title":"hat"}\n'
            '{"index":{"_index":"products"}}\n{"title":"belt"}\n'
        )
        assert parse_bulk_doc_count(body) == 3

    def test_mixed_action_types(self):
        body = (
            '{"index":{"_index":"idx"}}\n{"x":1}\n'
            '{"create":{"_index":"idx"}}\n{"x":2}\n'
            '{"update":{"_index":"idx"}}\n{"doc":{"x":3}}\n'
            '{"delete":{"_index":"idx","_id":"1"}}\n'
        )
        assert parse_bulk_doc_count(body) == 4

    def test_delete_only_no_doc_body(self):
        """delete actions have no document body line."""
        body = '{"delete":{"_index":"idx","_id":"1"}}\n{"delete":{"_index":"idx","_id":"2"}}\n'
        assert parse_bulk_doc_count(body) == 2

    def test_malformed_lines_skipped(self):
        """Unparseable lines should not crash and not count."""
        body = 'not json at all\n{"index":{"_index":"idx"}}\n{"x":1}\n'
        assert parse_bulk_doc_count(body) == 1

    def test_blank_lines_ignored(self):
        body = '\n{"index":{"_index":"idx"}}\n\n{"x":1}\n\n'
        assert parse_bulk_doc_count(body) == 1

    def test_doc_body_with_action_like_key_not_double_counted(self):
        """A doc body line containing 'index' key must not count as an action."""
        body = (
            '{"index":{"_index":"products"}}\n'
            '{"title":"shoes","index":42}\n'
            '{"index":{"_index":"products"}}\n'
            '{"title":"hat"}\n'
        )
        assert parse_bulk_doc_count(body) == 2


# ---------------------------------------------------------------------------
# Response body extraction
# ---------------------------------------------------------------------------


class TestParseHits:
    def test_standard_response(self):
        resp = {"hits": {"total": {"value": 1500, "relation": "eq"}, "hits": []}}
        assert parse_hits(resp) == (1500, False)

    def test_lower_bound(self):
        resp = {"hits": {"total": {"value": 10000, "relation": "gte"}, "hits": []}}
        assert parse_hits(resp) == (10000, True)

    def test_missing_hits(self):
        assert parse_hits({}) == (0, False)

    def test_missing_total(self):
        assert parse_hits({"hits": {}}) == (0, False)


class TestParseShardsTotal:
    def test_standard(self):
        assert parse_shards_total({"_shards": {"total": 5}}) == 5

    def test_missing(self):
        assert parse_shards_total({}) == 0


class TestParseShardsTotalBulk:
    def test_bulk_response(self):
        resp = {
            "items": [
                {"index": {"_index": "idx1", "_shards": {"total": 2}}},
                {"index": {"_index": "idx1", "_shards": {"total": 2}}},  # duplicate index
                {"index": {"_index": "idx2", "_shards": {"total": 3}}},
            ]
        }
        # idx1=2 + idx2=3 = 5 (deduped by index name)
        assert parse_shards_total_bulk(resp) == 5

    def test_empty_bulk(self):
        assert parse_shards_total_bulk({"items": []}) == 0

    def test_no_items(self):
        assert parse_shards_total_bulk({}) == 0

    def test_single_index(self):
        resp = {
            "items": [
                {"index": {"_index": "idx1", "_shards": {"total": 3}}},
                {"create": {"_index": "idx1", "_shards": {"total": 3}}},
            ]
        }
        assert parse_shards_total_bulk(resp) == 3


# ---------------------------------------------------------------------------
# docs_affected
# ---------------------------------------------------------------------------


class TestParseDocsAffected:
    def test_bulk(self):
        resp = {"items": [{"index": {}}, {"index": {}}, {"create": {}}]}
        assert parse_docs_affected("_bulk", resp) == 3

    def test_update_by_query(self):
        assert parse_docs_affected("_update_by_query", {"updated": 42}) == 42

    def test_delete_by_query(self):
        assert parse_docs_affected("_delete_by_query", {"deleted": 10}) == 10

    def test_search_returns_zero(self):
        assert parse_docs_affected("_search", {"hits": {"total": {"value": 100}}}) == 0

    def test_unknown_op(self):
        assert parse_docs_affected("_create", {}) == 0

    def test_missing_field(self):
        assert parse_docs_affected("_update_by_query", {}) == 0


# ---------------------------------------------------------------------------
# es_took_ms
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Geo vertex counting
# ---------------------------------------------------------------------------


class TestParseGeoVertexCount:
    def test_triangle(self):
        """Simple polygon with 3 vertices."""
        body = {
            "query": {
                "geo_shape": {
                    "location": {
                        "shape": {
                            "type": "polygon",
                            "coordinates": [[[0, 0], [1, 0], [0, 1]]],
                        }
                    }
                }
            }
        }
        assert parse_geo_vertex_count(body) == 3

    def test_rectangle(self):
        body = {
            "query": {
                "geo_shape": {
                    "location": {
                        "shape": {
                            "type": "polygon",
                            "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]],
                        }
                    }
                }
            }
        }
        assert parse_geo_vertex_count(body) == 5

    def test_multipolygon(self):
        """Two polygons — vertices are summed."""
        body = {
            "query": {
                "geo_shape": {
                    "location": {
                        "shape": {
                            "type": "multipolygon",
                            "coordinates": [
                                [[[0, 0], [1, 0], [0, 1]]],
                                [[[2, 2], [3, 2], [3, 3], [2, 3]]],
                            ],
                        }
                    }
                }
            }
        }
        assert parse_geo_vertex_count(body) == 7

    def test_geo_polygon_clause(self):
        """geo_polygon is counted the same as geo_shape."""
        body = {
            "query": {
                "geo_polygon": {
                    "location": {
                        "shape": {
                            "coordinates": [[[0, 0], [1, 0], [0, 1]]],
                        }
                    }
                }
            }
        }
        assert parse_geo_vertex_count(body) == 3

    def test_empty_coordinates(self):
        body = {
            "query": {
                "geo_shape": {
                    "location": {
                        "shape": {
                            "type": "polygon",
                            "coordinates": [],
                        }
                    }
                }
            }
        }
        assert parse_geo_vertex_count(body) == 0

    def test_no_query(self):
        assert parse_geo_vertex_count({}) == 0

    def test_no_geo_clauses(self):
        body = {"query": {"match": {"title": "shoes"}}}
        assert parse_geo_vertex_count(body) == 0

    def test_nested_in_bool(self):
        """geo_shape inside a bool query is still found."""
        body = {
            "query": {
                "bool": {
                    "filter": [
                        {
                            "geo_shape": {
                                "location": {
                                    "shape": {
                                        "type": "polygon",
                                        "coordinates": [[[0, 0], [1, 0], [0, 1], [0, 0]]],
                                    }
                                }
                            }
                        },
                    ]
                }
            }
        }
        assert parse_geo_vertex_count(body) == 4

    def test_multiple_geo_clauses_summed(self):
        """Two geo_shape clauses in a bool — vertices are summed."""
        body = {
            "query": {
                "bool": {
                    "filter": [
                        {
                            "geo_shape": {
                                "loc1": {
                                    "shape": {
                                        "coordinates": [[[0, 0], [1, 0], [0, 1]]],
                                    }
                                }
                            }
                        },
                        {
                            "geo_shape": {
                                "loc2": {
                                    "shape": {
                                        "coordinates": [[[2, 2], [3, 2]]],
                                    }
                                }
                            }
                        },
                    ]
                }
            }
        }
        assert parse_geo_vertex_count(body) == 5

    def test_inline_shape_without_shape_key(self):
        """When field value has coordinates directly (no 'shape' wrapper)."""
        body = {
            "query": {
                "geo_shape": {
                    "location": {
                        "coordinates": [[[0, 0], [1, 0], [0, 1]]],
                    }
                }
            }
        }
        assert parse_geo_vertex_count(body) == 3


class TestParseEsTookMs:
    def test_present(self):
        assert parse_es_took_ms({"took": 42}) == 42.0

    def test_missing(self):
        assert parse_es_took_ms({}) == 0.0

    def test_float_value(self):
        assert parse_es_took_ms({"took": 3.5}) == 3.5
