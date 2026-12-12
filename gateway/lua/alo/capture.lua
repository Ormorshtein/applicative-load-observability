local cjson = require("cjson.safe")
local ffi = require("ffi")

local _M = {}
local config = require("alo.config")
local budget = require("alo.budget")
local identity = require("alo.identity")
local metrics = require("alo.metrics")
local strip = require("alo.strip")
local kafka = require("alo.kafka")

ffi.cdef[[
int link(const char *oldpath, const char *newpath);
]]

local STOP_ANCHORS = { '"hits":[', '"_source":', '"aggregations":' }
local WINDOW_ANCHOR = '{"took"'
local MAX_ANCHOR_BYTES = 16

local function first_anchor(text, anchors)
    local first
    for _, anchor in ipairs(anchors) do
        local position = text:find(anchor, 1, true)
        if position and (not first or position < first) then
            first = position
        end
    end
    return first
end

local function append_head(ctx, chunk)
    if ctx.head_done then
        return
    end
    local room = ctx.config.resp_head_bytes - ctx.head_len
    if room <= 0 then
        ctx.head_done = true
        return
    end

    if ctx.response_gzip then
        local safe = chunk:sub(1, room)
        if safe ~= "" then
            ctx.head_chunks[#ctx.head_chunks + 1] = safe
            ctx.head_len = ctx.head_len + #safe
        end
        ctx.head_done = ctx.head_len >= ctx.config.resp_head_bytes
        return
    end

    local lookahead = math.min(#chunk, room + MAX_ANCHOR_BYTES)
    local combined = ctx.head_tail .. chunk:sub(1, lookahead)
    local stop = first_anchor(combined, STOP_ANCHORS)
    if stop then
        local safe = combined:sub(1, stop - 1)
        if #safe > room then
            safe = safe:sub(1, room)
        end
        ctx.head_chunks[#ctx.head_chunks + 1] = safe
        ctx.head_len = ctx.head_len + #safe
        ctx.head_tail = ""
        ctx.head_done = true
        return
    end

    local tail_bytes = math.min(MAX_ANCHOR_BYTES - 1, #combined)
    local safe_bytes = #combined - tail_bytes
    local safe = combined:sub(1, math.min(safe_bytes, room))
    if safe ~= "" then
        ctx.head_chunks[#ctx.head_chunks + 1] = safe
        ctx.head_len = ctx.head_len + #safe
    end
    if ctx.head_len >= ctx.config.resp_head_bytes then
        ctx.head_done = true
        ctx.head_tail = ""
    else
        ctx.head_tail = combined:sub(safe_bytes + 1)
    end
end

local function previous_non_whitespace(text, position, previous)
    for i = position, math.max(1, position - 8), -1 do
        local char = text:sub(i, i)
        if not char:match("%s") then
            return char
        end
    end
    return previous
end

local function append_msearch_windows(ctx, chunk, previous_size)
    if ctx.op ~= "_msearch" or ctx.response_gzip or ctx.windows_full then
        return
    end
    local anchor_len = #WINDOW_ANCHOR
    local prefix = ctx.window_tail .. chunk:sub(1, anchor_len - 1)
    local crossing_text = ctx.window_tail .. chunk:sub(
        1,
        math.min(#chunk, anchor_len + ctx.config.msearch_window_bytes)
    )

    local function add_window(text, start, global_start, previous)
        if global_start <= ctx.last_window_start then
            return
        end
        local preceding = previous_non_whitespace(text, start - 1, previous)
        if preceding ~= "[" and preceding ~= "," then
            return
        end
        local last = math.min(#text, start + ctx.config.msearch_window_bytes - 1)
        local window = text:sub(start, last)
        local stop = first_anchor(window, STOP_ANCHORS)
        if stop then
            window = window:sub(1, stop - 1)
        end
        ctx.windows[#ctx.windows + 1] = window
        ctx.last_window_start = global_start
    end

    local crossing = crossing_text:find(WINDOW_ANCHOR, 1, true)
    if crossing and crossing <= #ctx.window_tail
        and crossing + anchor_len - 1 > #ctx.window_tail then
        local global_start = previous_size - #ctx.window_tail + crossing
        add_window(crossing_text, crossing, global_start, ctx.window_previous)
    end

    local position = 1
    while #ctx.windows < ctx.config.max_msearch_windows do
        local start = chunk:find(WINDOW_ANCHOR, position, true)
        if not start then
            break
        end
        add_window(chunk, start, previous_size + start, ctx.window_previous)
        position = start + 1
    end

    if #ctx.windows >= ctx.config.max_msearch_windows then
        ctx.windows_full = true
    else
        ctx.window_tail = prefix:sub(-anchor_len + 1)
        ctx.window_previous = previous_non_whitespace(chunk, #chunk, ctx.window_previous)
    end
end

local function encoded_response_head(ctx)
    local head = table.concat(ctx.head_chunks or {})
    if ctx.response_gzip and head ~= "" then
        return "gzip+b64:" .. ngx.encode_base64(head)
    end
    return head
end

local function request_body_size(body, body_file, content_length)
    local length = tonumber(content_length)
    if length then
        return length
    end
    if type(body) == "string" then
        return #body
    end
    if body_file then
        local file = io.open(body_file, "rb")
        if file then
            local size = file:seek("end")
            file:close()
            return tonumber(size) or 0
        end
    end
    return 0
end

local function link_body_file(path, event_id, spool_dir)
    local target = spool_dir .. "/" .. event_id
    if ffi.C.link(path, target) ~= 0 then
        return nil, ffi.errno()
    end
    return target
end

local function safe_headers(identity_data)
    local headers = {
        ["user-agent"] = identity_data.user_agent,
    }
    if identity_data.app_name ~= "" then
        headers["x-alo-app"] = identity_data.app_name
    end
    if identity_data.username ~= "" then
        headers["x-alo-user"] = identity_data.username
    end
    for key, value in pairs(identity_data.labels) do
        headers["x-alo-label-" .. key] = value
    end
    return headers
end

local function upstream_time_ms(raw)
    if not raw or raw == "" then
        return 0
    end
    local value = tonumber(raw:match("([^,]+)$") or raw)
    return value and value * 1000 or 0
end

local function send_event(event, cfg)
    local topic = os.getenv("ALO_KAFKA_TOPIC_EVENTS") or ""
    local ok, err = kafka.send(topic, nil, event, cfg.max_message_bytes)
    if not ok then
        ngx.log(ngx.WARN, "alo.kafka: event dropped: ", err)
        metrics.drop(err == "message_too_large" and "oversize" or "kafka_send_failed")
    end
end

local function local_process(event, source, strategy, content_encoding, cfg)
    local options = {
        body_size = event.req_bytes,
        content_encoding = content_encoding,
        keep_max_bytes = cfg.req_keep_max_bytes,
        update_max_bytes = cfg.req_keep_max_bytes,
        max_message_bytes = cfg.max_message_bytes,
    }
    if not source or strategy == "doc_size" then
        return strip.run(strategy, source or "", options)
    end
    if type(source) == "string" and #source <= cfg.inline_max_bytes then
        return strip.run(strategy, source, options)
    end

    local metadata = {
        strategy = strategy,
        body_size = event.req_bytes,
        content_encoding = content_encoding,
    }
    local body = ""
    if type(source) == "table" then
        metadata.source_path = source.path
    else
        body = source
    end
    local encoded = cjson.encode(metadata)
    if not encoded then
        return nil, false, "metadata_encode_failed"
    end

    local http = require("resty.http").new()
    http:set_timeout(10000)
    local response, err = http:request_uri("http://127.0.0.1:9146/process", {
        method = "POST",
        body = body,
        headers = {
            ["Content-Type"] = "application/octet-stream",
            ["X-Alo-Metadata"] = ngx.encode_base64(encoded),
        },
        keepalive = false,
    })
    if not response then
        return nil, false, "processor_unavailable: " .. (err or "unknown error")
    end
    if response.status ~= 200 then
        return nil, false, "processor_failed_http_" .. response.status
    end
    local result = cjson.decode(response.body)
    if type(result) ~= "table" or type(result.request_body) ~= "string" then
        return nil, false, "processor_returned_invalid_response"
    end
    return result.request_body, result.request_truncated
end

local function process_event(premature, event, source, content_encoding, cfg, reserved_bytes)
    if premature then
        if type(source) == "table" then
            os.remove(source.path)
        end
        if reserved_bytes > 0 then
            budget.release(reserved_bytes)
        end
        return
    end

    local body, truncated, err
    if event.mode == "meta" then
        body = ""
    elseif event.degraded == "oversize" or event.degraded == "inflight_budget"
        or event.degraded == "strip_queue_full" or event.degraded == "spool_link_failed" then
        body = ""
    elseif event.mode == "raw" and event.req_bytes > cfg.max_message_bytes then
        event.degraded = "oversize"
        body = ""
    else
        body, truncated, err = local_process(event, source, event.strategy, content_encoding, cfg)
    end

    if type(source) == "table" then
        if err and err:match("^processor_unavailable") then
            local cleanup_ok, cleanup_err = ngx.timer.at(300, function(premature, path)
                if not premature then
                    os.remove(path)
                end
            end, source.path)
            if not cleanup_ok then
                ngx.log(ngx.ERR, "alo.capture: could not schedule spool cleanup: ", cleanup_err)
            end
        else
            os.remove(source.path)
        end
    end
    if reserved_bytes > 0 then
        budget.release(reserved_bytes)
        local jobs, bytes = budget.snapshot()
        metrics.queue(jobs, bytes)
    end

    if not body then
        local reason = err or "strip_error"
        event.degraded = reason:match("^processor_unavailable") and "strip_error" or reason
        metrics.degrade(event.degraded)
        if event.mode == "raw" then
            event.request_body = ""
            event.response_body = ""
        end
    elseif event.mode == "raw" then
        event.request_body = body
    else
        event.request_body = body
        event.request_truncated = truncated == true
    end

    if event.degraded == "oversize" then
        event.request_body = ""
        event.response_body = ""
    end
    event.mode = nil
    event.strategy = nil
    event.req_bytes = nil
    event.source_path = nil
    send_event(event, cfg)
end

local function event_base(ctx, cfg, mode, headers, identity_data, body, body_file)
    local request_size = request_body_size(body, body_file, ngx.var.content_length)
    local response_size = tonumber(ngx.var.body_bytes_sent) or ctx.response_size or 0
    local upstream_ms = upstream_time_ms(ngx.var.upstream_response_time)
    local head = mode == "strip" and encoded_response_head(ctx) or ""
    local windows = mode == "strip" and ctx.windows or nil
    if ctx.windows_full then
        metrics.mark_partial("msearch_windows_capped")
    end
    if mode == "strip" and ctx.op == "_msearch" and ctx.response_gzip then
        metrics.mark_partial("msearch_gzip_response")
    end

    if mode == "raw" then
        local response_body = ctx.raw_response_overflow and "" or table.concat(ctx.raw_response_chunks or {})
        if ctx.response_gzip and response_body ~= "" then
            response_body = "gzip+b64:" .. ngx.encode_base64(response_body)
        end
        local event = {
            method = ngx.var.request_method,
            path = ngx.var.uri,
            headers = safe_headers(identity_data),
            request_body = "",
            response_body = response_body,
            response_status = ngx.status,
            upstream_response_time = tostring(upstream_ms / 1000),
            content_length = tostring(request_size),
            response_size_bytes = response_size,
            client_host = ngx.var.remote_addr or "",
            cluster_name = "${CLUSTER_NAME}",
        }
        if ctx.raw_response_overflow then
            event.degraded = "oversize"
        end
        return event, request_size
    end

    return {
        schema_version = 2,
        event_id = ngx.md5(tostring(ngx.now()) .. (ngx.var.request_id or "") .. tostring(ngx.worker.pid())),
        ts = ngx.req.start_time(),
        cluster = "${CLUSTER_NAME}",
        method = ngx.var.request_method,
        path = ngx.var.uri,
        op = ctx.op,
        status = ngx.status,
        upstream_ms = upstream_ms,
        req_bytes = request_size,
        resp_bytes = response_size,
        client_host = ngx.var.remote_addr or "",
        identity = {
            username = identity_data.username,
            user_agent = identity_data.user_agent,
            app_name = identity_data.app_name,
            labels = identity_data.labels,
        },
        request_body = "",
        request_truncated = false,
        resp_head = head,
        resp_gzip = ctx.response_gzip == true,
        resp_windows = windows,
        degraded = ctx.windows_full and "msearch_windows_capped" or nil,
    }, request_size
end

function _M.access()
    local cfg = config.load()
    if cfg.mode == "off" then
        return
    end
    local operation, strategy = require("alo.classify").classify(
        ngx.var.request_method,
        ngx.var.uri
    )
    ngx.ctx.alo_mode = cfg.mode
    ngx.ctx.config = cfg
    ngx.ctx.op = operation
    ngx.ctx.strategy = strategy
end

function _M.header_filter()
    local ctx = ngx.ctx
    if not ctx.alo_mode then
        return
    end
    ctx.response_gzip = ((ngx.header["Content-Encoding"] or ""):lower():find("gzip", 1, true) ~= nil)
    ctx.response_size = 0
    ctx.head_chunks = {}
    ctx.head_len = 0
    ctx.head_tail = ""
    ctx.head_done = false
    ctx.windows = {}
    ctx.window_tail = ""
    ctx.window_previous = ""
    ctx.last_window_start = 0
    ctx.windows_full = false
    ctx.raw_response_chunks = {}
    ctx.raw_response_size = 0
    ctx.raw_response_overflow = false
end

function _M.body_filter()
    local ctx = ngx.ctx
    if not ctx.alo_mode or ctx.alo_mode == "off" then
        return
    end
    local chunk = ngx.arg[1] or ""
    local eof = ngx.arg[2]
    if chunk == "" then
        if eof and ctx.alo_mode == "strip" and not ctx.head_done and ctx.head_tail ~= "" then
            local room = ctx.config.resp_head_bytes - ctx.head_len
            local tail = ctx.head_tail:sub(1, room)
            ctx.head_chunks[#ctx.head_chunks + 1] = tail
            ctx.head_len = ctx.head_len + #tail
            ctx.head_tail = ""
        end
        return
    end

    local previous_size = ctx.response_size
    ctx.response_size = previous_size + #chunk
    if ctx.alo_mode == "strip" then
        if not ctx.head_done then
            append_head(ctx, chunk)
        end
        if ctx.op == "_msearch" then
            append_msearch_windows(ctx, chunk, previous_size)
        end
    elseif ctx.alo_mode == "raw" and not ctx.raw_response_overflow then
        local max_bytes = ctx.config.max_message_bytes
        if ctx.raw_response_size + #chunk > max_bytes then
            ctx.raw_response_chunks = {}
            ctx.raw_response_overflow = true
        else
            ctx.raw_response_chunks[#ctx.raw_response_chunks + 1] = chunk
            ctx.raw_response_size = ctx.raw_response_size + #chunk
        end
    end
    if eof and ctx.alo_mode == "strip" and not ctx.head_done and ctx.head_tail ~= "" then
        local room = ctx.config.resp_head_bytes - ctx.head_len
        local tail = ctx.head_tail:sub(1, room)
        ctx.head_chunks[#ctx.head_chunks + 1] = tail
        ctx.head_len = ctx.head_len + #tail
        ctx.head_tail = ""
    end
end

function _M.log()
    local ctx = ngx.ctx
    if not ctx.alo_mode or ctx.alo_mode == "off" then
        return
    end

    local cfg = ctx.config
    local mode = ctx.alo_mode
    local headers = ngx.req.get_headers()
    local identity_data = identity.extract(headers)
    local body = ngx.req.get_body_data()
    local body_file = ngx.req.get_body_file()
    local event, request_size = event_base(ctx, cfg, mode, headers, identity_data, body, body_file)
    event.mode = mode
    event.strategy = mode == "raw" and "raw" or ctx.strategy
    event.req_bytes = request_size

    local source
    local content_encoding = (headers["content-encoding"] or ""):lower()
    if type(content_encoding) == "table" then
        content_encoding = tostring(content_encoding[1] or ""):lower()
    end
    if mode ~= "meta" and event.strategy ~= "doc_size" and request_size > 0 then
        if mode == "raw" and (request_size > cfg.max_message_bytes or ctx.raw_response_overflow) then
            event.degraded = "oversize"
        elseif type(body) == "string" then
            source = body
        elseif body_file then
            local path, link_err = link_body_file(body_file, event.event_id or ngx.md5(tostring(ngx.now())), cfg.spool_dir)
            if path then
                source = { path = path }
            else
                event.degraded = "spool_link_failed"
                ngx.log(ngx.WARN, "alo.capture: could not link request body into spool: ", link_err)
            end
        end
    end

    if mode == "raw" then
        if event.degraded == "oversize" then
            event.request_body = ""
            event.response_body = ""
            source = nil
        elseif type(source) == "table" then
            event.source_path = source.path
        end
    end

    local reserved_bytes = 0
    local large_source = source and (type(source) == "table" or request_size > cfg.inline_max_bytes)
    if large_source then
        local ok, reason = budget.reserve(request_size, cfg.inflight_budget_bytes, cfg.strip_max_queue)
        if not ok then
            if type(source) == "table" then
                os.remove(source.path)
            end
            source = nil
            event.degraded = reason == "inflight_budget" and reason or "strip_queue_full"
            metrics.degrade(event.degraded)
        else
            reserved_bytes = request_size
            local jobs, bytes = budget.snapshot()
            metrics.queue(jobs, bytes)
        end
    end

    metrics.event()
    local ok, timer_err = ngx.timer.at(
        0,
        process_event,
        event,
        source,
        content_encoding,
        cfg,
        reserved_bytes
    )
    if not ok then
        if type(source) == "table" then
            os.remove(source.path)
        end
        if reserved_bytes > 0 then
            budget.release(reserved_bytes)
        end
        ngx.log(ngx.WARN, "alo.capture: event timer failed: ", timer_err)
        metrics.drop("timer_failed")
    end
end

return _M
