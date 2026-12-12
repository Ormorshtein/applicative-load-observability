local _M = {}

local function number_env(name, default, minimum)
    local raw = os.getenv(name)
    if not raw or raw == "" then
        return default
    end
    local value = tonumber(raw)
    if not value or value < minimum or value % 1 ~= 0 then
        error(name .. " must be an integer >= " .. minimum)
    end
    return value
end

function _M.load()
    local mode = (os.getenv("ALO_CAPTURE_MODE") or "strip"):lower()
    if mode ~= "off" and mode ~= "meta" and mode ~= "strip" and mode ~= "raw" then
        error("ALO_CAPTURE_MODE must be one of off, meta, strip, raw")
    end

    return {
        mode = mode,
        thread_pool = "alo_strip",
        spool_dir = os.getenv("ALO_SPOOL_DIR") or "/tmp/nginx/alo_spool",
        resp_head_bytes = number_env("ALO_RESP_HEAD_BYTES", 8192, 1),
        req_keep_max_bytes = number_env("ALO_REQ_KEEP_MAX_BYTES", 1048576, 1),
        inline_max_bytes = number_env("ALO_INLINE_MAX_BYTES", 16384, 0),
        strip_threads = number_env("ALO_STRIP_THREADS", 4, 1),
        strip_max_queue = number_env("ALO_STRIP_MAX_QUEUE", 256, 1),
        inflight_budget_bytes = number_env(
            "ALO_INFLIGHT_BUDGET_BYTES", 268435456, 1
        ),
        max_message_bytes = number_env("ALO_KAFKA_MAX_MESSAGE_BYTES", 1048576, 1),
        max_msearch_windows = number_env("ALO_MSEARCH_MAX_WINDOWS", 2000, 1),
        msearch_window_bytes = number_env("ALO_MSEARCH_WINDOW_BYTES", 256, 1),
    }
end

return _M
