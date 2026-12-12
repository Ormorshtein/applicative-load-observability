local _M = {}

function _M.validate()
    local username = os.getenv("ES_AUTH_USERNAME") or ""
    local password = os.getenv("ES_AUTH_PASSWORD") or ""
    local api_key = os.getenv("ES_AUTH_API_KEY") or ""
    if (username == "") ~= (password == "") then
        error("both ES_AUTH_USERNAME and ES_AUTH_PASSWORD are required for basic auth")
    end
    if api_key ~= "" and (username ~= "" or password ~= "") then
        error("configure either ES_AUTH_API_KEY or basic auth, not both")
    end
end

function _M.apply()
    local api_key = os.getenv("ES_AUTH_API_KEY") or ""
    if api_key ~= "" then
        ngx.req.set_header("Authorization", "ApiKey " .. api_key)
        return true
    end

    local username = os.getenv("ES_AUTH_USERNAME") or ""
    local password = os.getenv("ES_AUTH_PASSWORD") or ""
    if username ~= "" then
        ngx.req.set_header("Authorization", "Basic " .. ngx.encode_base64(username .. ":" .. password))
    end
    return true
end

return _M
