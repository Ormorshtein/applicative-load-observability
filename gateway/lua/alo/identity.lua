-- Derive identity metadata in the gateway; never forward raw Authorization.
local _M = {}
local MAX_IDENTITY_VALUE_BYTES = 256
local MAX_LABELS = 32

local function bounded(value)
    return tostring(value or ""):sub(1, MAX_IDENTITY_VALUE_BYTES)
end

local function extract_basic_user(auth_header)
    if not auth_header or #auth_header > 2048 then
        return ""
    end
    local b64 = auth_header:match("^[Bb]asic%s+(.+)$")
    if not b64 or not ngx or not ngx.decode_base64 then
        return ""
    end
    local decoded = ngx.decode_base64(b64)
    if not decoded then
        return ""
    end
    local user = decoded:match("^([^:]+):")
    return user or ""
end

function _M.extract(headers)
    local labels = {}
    local label_count = 0
    local user_agent = ""
    local app_name = ""
    local username = ""

    for k, v in pairs(headers or {}) do
        local lk = k:lower()
        if lk == "user-agent" then
            user_agent = bounded(type(v) == "table" and v[1] or v)
        elseif lk == "x-alo-app" then
            app_name = bounded(type(v) == "table" and v[1] or v)
        elseif lk == "x-alo-user" then
            username = bounded(type(v) == "table" and v[1] or v)
        elseif lk == "authorization" and username == "" then
            local val = bounded(type(v) == "table" and v[1] or v)
            username = bounded(extract_basic_user(val))
        elseif lk:sub(1, 12) == "x-alo-label-" then
            local label_key = lk:sub(13)
            if label_key:match("^[a-z0-9_.-]+$")
                and (labels[label_key:sub(1, 64)] or label_count < MAX_LABELS) then
                local bounded_key = label_key:sub(1, 64)
                if labels[bounded_key] == nil then
                    label_count = label_count + 1
                end
                labels[bounded_key] = bounded(type(v) == "table" and v[1] or v)
            end
        end
    end

    return {
        username = username,
        user_agent = user_agent,
        app_name = app_name,
        labels = labels,
    }
end

return _M
