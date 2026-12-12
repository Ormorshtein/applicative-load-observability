local _M = {}
local counters = {}
local gauges = {}

function _M.init()
    local prometheus = require("prometheus").init("prometheus_metrics")
    counters.events = prometheus:counter(
        "alo_gateway_events_total",
        "Total events processed by the gateway"
    )
    counters.dropped = prometheus:counter(
        "alo_gateway_events_dropped_total",
        "Events dropped by the gateway",
        { "reason" }
    )
    counters.degraded = prometheus:counter(
        "alo_gateway_events_degraded_total",
        "Events degraded to metadata-only by the gateway",
        { "reason" }
    )
    counters.partial = prometheus:counter(
        "alo_gateway_strip_partial_total",
        "Events with incomplete response metadata",
        { "reason" }
    )
    gauges.jobs = prometheus:gauge(
        "alo_strip_jobs_inflight",
        "Gateway strip jobs currently in progress"
    )
    gauges.bytes = prometheus:gauge(
        "alo_strip_inflight_bytes",
        "Gateway request bytes currently reserved for stripping"
    )
    _M.prometheus = prometheus
end

function _M.event()
    counters.events:inc(1)
end

function _M.drop(reason, count)
    counters.dropped:inc(count or 1, { reason })
end

function _M.degrade(reason)
    counters.degraded:inc(1, { reason })
end

function _M.mark_partial(reason)
    counters.partial:inc(1, { reason })
end

function _M.queue(jobs, bytes)
    gauges.jobs:set(jobs)
    gauges.bytes:set(bytes)
end

return _M
