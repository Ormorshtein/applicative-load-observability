local _M = {}

local function dictionary()
    return ngx.shared.alo_state
end

function _M.reserve(bytes, max_bytes, max_jobs)
    local dict = dictionary()
    local jobs, jobs_err = dict:incr("strip_jobs", 1, 0)
    if not jobs then
        return false, jobs_err
    end
    if jobs > max_jobs then
        dict:incr("strip_jobs", -1)
        return false, "strip_queue_full"
    end

    local total, bytes_err = dict:incr("strip_inflight_bytes", bytes, 0)
    if not total then
        dict:incr("strip_jobs", -1)
        return false, bytes_err
    end
    if total > max_bytes then
        dict:incr("strip_inflight_bytes", -bytes)
        dict:incr("strip_jobs", -1)
        return false, "inflight_budget"
    end
    return true
end

function _M.release(bytes)
    local dict = dictionary()
    dict:incr("strip_inflight_bytes", -bytes)
    dict:incr("strip_jobs", -1)
end

function _M.snapshot()
    local dict = dictionary()
    return dict:get("strip_jobs") or 0, dict:get("strip_inflight_bytes") or 0
end

return _M
