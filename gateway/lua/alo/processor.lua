local cjson = require("cjson.safe")
local config = require("alo.config")

local _M = {}

local function fail(status, message)
    ngx.status = status
    ngx.header.content_type = "application/json"
    ngx.say(cjson.encode({ error = message }))
end

local function valid_spool_path(path, spool_dir)
    if type(path) ~= "string" or path:sub(1, #spool_dir + 1) ~= spool_dir .. "/" then
        return false
    end
    return path:sub(#spool_dir + 2):match("^[%w_-]+$") ~= nil
end

function _M.handle()
    local cfg = config.load()
    ngx.req.read_body()

    local headers = ngx.req.get_headers()
    local encoded = headers["x-alo-metadata"]
    if type(encoded) ~= "string" then
        return fail(400, "metadata header is required")
    end
    local metadata_json = ngx.decode_base64(encoded)
    local metadata = metadata_json and cjson.decode(metadata_json)
    if type(metadata) ~= "table" then
        return fail(400, "metadata header is invalid")
    end
    if metadata.strategy ~= "raw" and metadata.strategy ~= "keep"
        and metadata.strategy ~= "doc_size" and metadata.strategy ~= "update"
        and metadata.strategy ~= "bulk_summary" then
        return fail(400, "metadata strategy is invalid")
    end

    local source
    local cleanup_path
    if metadata.source_path then
        if not valid_spool_path(metadata.source_path, cfg.spool_dir) then
            return fail(400, "invalid spool path")
        end
        source = { path = metadata.source_path }
        cleanup_path = metadata.source_path
    else
        source = ngx.req.get_body_data()
        if not source then
            local path = ngx.req.get_body_file()
            if path then
                source = { path = path }
            else
                source = ""
            end
        end
    end

    local options = {
        body_size = tonumber(metadata.body_size) or 0,
        content_encoding = metadata.content_encoding,
        keep_max_bytes = cfg.req_keep_max_bytes,
        update_max_bytes = cfg.req_keep_max_bytes,
        max_message_bytes = cfg.max_message_bytes,
    }

    local body, truncated, err
    local source_size = type(source) == "string" and #source or options.body_size
    if type(source) == "table" or source_size > cfg.inline_max_bytes then
        local thread_ok, result, result_truncated, result_err = ngx.run_worker_thread(
            cfg.thread_pool,
            "alo.strip",
            "run",
            metadata.strategy,
            source,
            options
        )
        if not thread_ok then
            err = result
        else
            body, truncated, err = result, result_truncated, result_err
        end
    else
        body, truncated, err = require("alo.strip").run(metadata.strategy, source, options)
    end

    if not body then
        if cleanup_path then
            os.remove(cleanup_path)
        end
        return fail(503, err or "body processing failed")
    end
    if cleanup_path then
        os.remove(cleanup_path)
    end

    ngx.header.content_type = "application/json"
    ngx.say(cjson.encode({
        request_body = body,
        request_truncated = truncated == true,
    }))
end

return _M
