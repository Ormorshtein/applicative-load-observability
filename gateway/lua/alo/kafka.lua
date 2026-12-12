-- Async Kafka producer wrapper with kill switch and degradation support.
local cjson = require("cjson.safe")

local _M = {}

local producer_instance = nil
local initializing = false

function _M.parse_brokers(value)
    if type(value) ~= "string" or value == "" then
        return nil, "broker list is empty"
    end

    local brokers = {}
    for entry in (value .. ","):gmatch("(.-),") do
        entry = entry:match("^%s*(.-)%s*$")
        local host, port = entry:match("^%[([^%]]+)%]:(%d+)$")
        if not host then
            host, port = entry:match("^([^:]+):(%d+)$")
        end
        port = tonumber(port)
        if not host or host == "" or not port or port < 1 or port > 65535 then
            return nil, "invalid broker address: " .. entry
        end
        brokers[#brokers + 1] = { host = host, port = port }
    end

    return brokers
end

function _M.init(brokers, opts)
    if producer_instance then
        return producer_instance
    end
    if initializing then
        return nil, "producer initialization already in progress"
    end
    initializing = true

    local ok, producer = pcall(require, "resty.kafka.producer")
    if not ok then
        ngx.log(ngx.ERR, "alo.kafka: resty.kafka.producer not available: ", producer)
        initializing = false
        return nil, producer
    end
    local cfg = opts or {}
    cfg.producer_type = "async"

    local call_ok, instance, err = pcall(producer.new, producer, brokers, cfg)
    initializing = false
    if not call_ok then
        err, instance = instance, nil
    end
    if not instance then
        ngx.log(ngx.ERR, "alo.kafka: producer initialization failed: ", err)
        return nil, err
    end

    producer_instance = instance
    return producer_instance
end

function _M.send(topic, key, event, max_message_bytes)
    if not producer_instance then
        return false, "producer not initialized"
    end
    local payload = cjson.encode(event)
    if not payload then
        return false, "json encode failed"
    end
    if max_message_bytes and #payload > max_message_bytes then
        local metadata = {}
        for field, value in pairs(event) do
            metadata[field] = value
        end
        metadata.request_body = ""
        metadata.response_body = ""
        metadata.resp_head = ""
        metadata.resp_windows = nil
        metadata.degraded = "oversize"
        payload = cjson.encode(metadata)
        if not payload or #payload > max_message_bytes then
            return false, "message_too_large"
        end
    end

    local call_ok, ok, err = pcall(producer_instance.send, producer_instance, topic, key, payload)
    if not call_ok then
        err, ok = ok, nil
    end
    if not ok then
        ngx.log(ngx.WARN, "alo.kafka: send failed: ", err)
        return false, err
    end
    return true, nil
end

return _M
