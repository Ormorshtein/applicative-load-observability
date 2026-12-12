-- Operation classification and stripping strategy selection.
local _M = {}

function _M.classify(method, path)
    if not path then
        return "other", "keep"
    end
    -- Strip query string if present
    local q = path:find("?", 1, true)
    local clean = q and path:sub(1, q - 1) or path

    if clean:match("/_bulk$") or clean == "/_bulk" then
        return "_bulk", "bulk_summary"
    end
    if clean:match("/_msearch$") or clean == "/_msearch" then
        return "_msearch", "keep"
    end
    if clean:match("/_search$") or clean == "/_search" then
        return "_search", "keep"
    end
    if clean:match("/_count$") or clean == "/_count" then
        return "_count", "keep"
    end
    if clean:match("/_update_by_query$") then
        return "_update_by_query", "keep"
    end
    if clean:match("/_delete_by_query$") then
        return "_delete_by_query", "keep"
    end
    if clean:match("/_update/[^/]+$") and method == "POST" then
        return "_update", "update"
    end
    if (clean:match("/_doc$") or clean:match("/_doc/[^/]+$") or clean:match("/_create/[^/]+$"))
        and (method == "POST" or method == "PUT") then
        return "_doc", "doc_size"
    end
    return "other", "keep"
end

return _M
