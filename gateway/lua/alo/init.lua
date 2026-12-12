local _M = {}

function _M.validate()
    local config = require("alo.config").load()
    require("alo.upstream_auth").validate()
    if config.mode ~= "off" then
        local brokers, err = require("alo.kafka").parse_brokers(
            os.getenv("ALO_KAFKA_BROKERS") or ""
        )
        if not brokers then
            error("invalid ALO_KAFKA_BROKERS: " .. err)
        end
        if not os.getenv("ALO_KAFKA_TOPIC_EVENTS") or os.getenv("ALO_KAFKA_TOPIC_EVENTS") == "" then
            error("ALO_KAFKA_TOPIC_EVENTS is required when capture is enabled")
        end
    end
end

function _M.worker()
    local config = require("alo.config").load()
    local metrics = require("alo.metrics")
    metrics.init()
    if config.mode == "off" then
        return
    end

    local brokers, err = require("alo.kafka").parse_brokers(
        os.getenv("ALO_KAFKA_BROKERS") or ""
    )
    if not brokers then
        ngx.log(ngx.ERR, "alo.kafka: invalid broker list: ", err)
        return
    end

    local protocol = (os.getenv("ALO_KAFKA_SECURITY_PROTOCOL") or "PLAINTEXT"):upper()
    local username = os.getenv("ALO_KAFKA_USERNAME") or ""
    local password = os.getenv("ALO_KAFKA_PASSWORD") or ""
    local mechanism = (os.getenv("ALO_KAFKA_SASL_MECHANISM") or "SCRAM-SHA-256"):upper()
    if protocol ~= "PLAINTEXT" and protocol ~= "SSL"
        and protocol ~= "SASL_PLAINTEXT" and protocol ~= "SASL_SSL" then
        ngx.log(ngx.ERR, "alo.kafka: unsupported security protocol: ", protocol)
        return
    end
    local uses_sasl = protocol == "SASL_PLAINTEXT" or protocol == "SASL_SSL"
    if (username == "") ~= (password == "") then
        ngx.log(ngx.ERR, "alo.kafka: both SASL username and password must be configured")
        return
    end
    if uses_sasl and username == "" then
        ngx.log(ngx.ERR, "alo.kafka: SASL credentials are required for ", protocol)
        return
    end
    if not uses_sasl and username ~= "" then
        ngx.log(ngx.ERR, "alo.kafka: SASL credentials require a SASL security protocol")
        return
    end

    local opts = {
        producer_type = "async",
        flush_time = 1000,
        batch_num = 500,
        max_buffering = 50000,
        ssl = protocol == "SSL" or protocol == "SASL_SSL",
        ssl_verify = (protocol == "SSL" or protocol == "SASL_SSL")
            and os.getenv("ALO_KAFKA_TLS_VERIFY") ~= "false",
        error_handle = function(_, _, _, index, err)
            metrics.drop("kafka_flush_failed", math.max(1, math.floor((tonumber(index) or 0) / 2)))
            ngx.log(ngx.WARN, "alo.kafka: asynchronous flush failed: ", err)
        end,
    }
    if uses_sasl then
        opts.auth_config = {
            strategy = "sasl",
            mechanism = mechanism,
            user = username,
            password = password,
        }
    end

    local kafka = require("alo.kafka")
    local function initialize(premature)
        if premature then
            return
        end
        local producer, init_err = kafka.init(brokers, opts)
        if producer then
            ngx.log(ngx.INFO, "alo.kafka: producer initialized")
            return
        end
        ngx.log(ngx.WARN, "alo.kafka: producer initialization failed; retrying: ", init_err)
        local ok, timer_err = ngx.timer.at(5, initialize)
        if not ok then
            ngx.log(ngx.ERR, "alo.kafka: could not schedule producer retry: ", timer_err)
        end
    end

    local ok, timer_err = ngx.timer.at(0, initialize)
    if not ok then
        ngx.log(ngx.ERR, "alo.kafka: could not schedule producer initialization: ", timer_err)
    end
end

return _M
