local cjson = require("cjson.safe")
local ffi = require("ffi")

local _M = {}
local CHUNK_BYTES = 262144
local MAX_ACTION_LINE_BYTES = 65536
local MAX_BULK_GROUPS = 256
local MAX_GROUP_VALUE_BYTES = 128
local BASE64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"

ffi.cdef[[
typedef unsigned char alo_Bytef;
typedef unsigned int alo_uInt;
typedef unsigned long alo_uLong;
typedef struct alo_z_stream {
    alo_Bytef *next_in;
    alo_uInt avail_in;
    alo_uLong total_in;
    alo_Bytef *next_out;
    alo_uInt avail_out;
    alo_uLong total_out;
    char *msg;
    void *state;
    void *zalloc;
    void *zfree;
    void *opaque;
    int data_type;
    alo_uLong adler;
    alo_uLong reserved;
} alo_z_stream;
int inflateInit2_(alo_z_stream *strm, int windowBits, const char *version, int stream_size);
int inflate(alo_z_stream *strm, int flush);
int inflateEnd(alo_z_stream *strm);
const char *zlibVersion(void);
]]

local function source_reader(source)
    if type(source) == "string" then
        local position = 1
        return function()
            if position > #source then
                return nil
            end
            local chunk = source:sub(position, position + CHUNK_BYTES - 1)
            position = position + #chunk
            return chunk
        end, nil
    end
    if type(source) == "table" and type(source.path) == "string" then
        local file, err = io.open(source.path, "rb")
        if not file then
            return nil, nil, err
        end
        return function()
            return file:read(CHUNK_BYTES)
        end, file
    end
    return nil, nil, "request body source is unavailable"
end

local function inflate_reader(read_chunk, encoding)
    local loaded, zlib = pcall(ffi.load, "libz.so.1")
    if not loaded then
        return nil, nil, "zlib is unavailable: " .. tostring(zlib)
    end

    local stream = ffi.new("alo_z_stream[1]")
    local window_bits = encoding:find("gzip", 1, true) and 31 or 15
    local result = zlib.inflateInit2_(
        stream,
        window_bits,
        zlib.zlibVersion(),
        ffi.sizeof(stream[0])
    )
    if result ~= 0 then
        return nil, nil, "could not initialize compressed body decoder"
    end

    local output = ffi.new("char[?]", CHUNK_BYTES)
    local input_buffer
    local input_eof = false
    local finished = false
    local closed = false
    local function close()
        if not closed then
            zlib.inflateEnd(stream)
            closed = true
        end
    end

    local function next_chunk()
        while not finished do
            if stream[0].avail_in == 0 and not input_eof then
                input_buffer = read_chunk()
                if input_buffer then
                    stream[0].next_in = ffi.cast("alo_Bytef *", input_buffer)
                    stream[0].avail_in = #input_buffer
                else
                    input_eof = true
                end
            end

            stream[0].next_out = ffi.cast("alo_Bytef *", output)
            stream[0].avail_out = CHUNK_BYTES
            local status = zlib.inflate(stream, 0)
            local produced = CHUNK_BYTES - stream[0].avail_out
            if status == 1 then
                finished = true
                close()
            elseif status ~= 0 then
                close()
                error("compressed request body is invalid (zlib status " .. status .. ")")
            elseif input_eof and stream[0].avail_in == 0 and produced == 0 then
                close()
                error("compressed request body ended before the stream completed")
            end

            if produced > 0 then
                return ffi.string(output, produced)
            end
        end
        return nil
    end

    return next_chunk, close
end

local function summarize_bulk(read_chunk)
    local groups_by_key = {}
    local groups = {}
    local groups_truncated = false
    local mode = "action"
    local action_carry = ""
    local current_group
    local doc_bytes = 0
    local doc_max = 0
    local doc_has_script = false
    local doc_has_upsert = false
    local doc_tail = ""
    local doc_last_byte = ""

    local function finish_doc()
        if doc_last_byte == "\r" then
            doc_bytes = math.max(0, doc_bytes - 1)
        end
        if current_group then
            current_group.count = current_group.count + 1
            current_group.bytes = current_group.bytes + doc_bytes
            current_group.max = math.max(current_group.max, doc_bytes)
            if current_group.action == "update" then
                current_group.scripts = current_group.scripts + (doc_has_script and 1 or 0)
                current_group.upserts = current_group.upserts + (doc_has_upsert and 1 or 0)
            end
        end
        current_group = nil
        doc_bytes = 0
        doc_has_script = false
        doc_has_upsert = false
        doc_tail = ""
        doc_last_byte = ""
    end

    local function process_action(line)
        if line:sub(-1) == "\r" then
            line = line:sub(1, -2)
        end
        if line:match("%S") then
            local meta = cjson.decode(line)
            if type(meta) == "table" then
                local action, info = next(meta)
                if type(info) == "table" then
                    if action ~= "index" and action ~= "create" and action ~= "update" and action ~= "delete" then
                        return
                    end
                    local index = tostring(info._index or ""):sub(1, MAX_GROUP_VALUE_BYTES)
                    local pipeline = tostring(info.pipeline or ""):sub(1, MAX_GROUP_VALUE_BYTES)
                    local key = table.concat({
                        tostring(action),
                        index,
                        pipeline,
                        tostring(info.routing ~= nil),
                        info._id ~= nil and "provided" or "auto",
                    }, "|")
                    local group = groups_by_key[key]
                    if not group then
                        if #groups >= MAX_BULK_GROUPS then
                            groups_truncated = true
                            if action ~= "delete" then
                                current_group = nil
                                mode = "document"
                            end
                            return
                        end
                        group = {
                            action = action,
                            index = index,
                            pipeline = pipeline,
                            routing = info.routing ~= nil,
                            id = info._id ~= nil and "provided" or "auto",
                            count = 0,
                            bytes = 0,
                            max = 0,
                            scripts = 0,
                            upserts = 0,
                        }
                        groups_by_key[key] = group
                        groups[#groups + 1] = group
                    end
                    if action == "delete" then
                        group.count = group.count + 1
                    else
                        current_group = group
                        mode = "document"
                    end
                end
            end
        end
    end

    local function process_document_segment(segment)
        if current_group then
            doc_bytes = doc_bytes + #segment
            doc_last_byte = segment:sub(-1)
            local searchable = doc_tail .. segment
            doc_has_script = doc_has_script or searchable:find('"script"', 1, true) ~= nil
            doc_has_upsert = doc_has_upsert
                or searchable:find('"doc_as_upsert":true', 1, true) ~= nil
            doc_tail = searchable:sub(-32)
        end
    end

    local function consume(chunk)
        local position = 1
        while position <= #chunk do
            local newline = chunk:find("\n", position, true)
            if mode == "action" then
                if newline then
                    process_action(action_carry .. chunk:sub(position, newline - 1))
                    action_carry = ""
                    position = newline + 1
                else
                    action_carry = action_carry .. chunk:sub(position)
                    if #action_carry > MAX_ACTION_LINE_BYTES then
                        return nil, "bulk action line exceeds configured bound"
                    end
                    break
                end
            elseif newline then
                process_document_segment(chunk:sub(position, newline - 1))
                finish_doc()
                mode = "action"
                position = newline + 1
            else
                process_document_segment(chunk:sub(position))
                break
            end
        end
        return true
    end

    while true do
        local chunk = read_chunk()
        if not chunk then
            break
        end
        local ok, err = consume(chunk)
        if not ok then
            return nil, err
        end
    end

    if mode == "document" then
        finish_doc()
    elseif action_carry ~= "" then
        process_action(action_carry)
        if mode == "document" then
            finish_doc()
        end
    end
    return cjson.encode({
        _alo_bulk_summary = {
            groups = groups,
            groups_truncated = groups_truncated,
        },
    })
end

local function read_limited(read_chunk, limit)
    local chunks = {}
    local total = 0
    while total <= limit do
        local chunk = read_chunk()
        if not chunk then
            return table.concat(chunks), false
        end
        local take = math.min(#chunk, limit + 1 - total)
        chunks[#chunks + 1] = chunk:sub(1, take)
        total = total + take
        if take < #chunk then
            return table.concat(chunks), true
        end
    end
    return table.concat(chunks), true
end

local function base64_encode(text)
    local output = {}
    for position = 1, #text, 3 do
        local first, second, third = text:byte(position, position + 2)
        local value = first * 65536 + (second or 0) * 256 + (third or 0)
        local first_index = math.floor(value / 262144) % 64 + 1
        local second_index = math.floor(value / 4096) % 64 + 1
        local third_index = math.floor(value / 64) % 64 + 1
        local fourth_index = value % 64 + 1
        output[#output + 1] = BASE64:sub(first_index, first_index)
        output[#output + 1] = BASE64:sub(second_index, second_index)
        output[#output + 1] = second and BASE64:sub(third_index, third_index) or "="
        output[#output + 1] = third and BASE64:sub(fourth_index, fourth_index) or "="
    end
    return table.concat(output)
end

local function strip_update(body)
    local decoded = cjson.decode(body)
    if type(decoded) ~= "table" then
        return cjson.encode({
            _alo_update_bytes = #body,
            has_script = body:find('"script"', 1, true) ~= nil,
            doc_as_upsert = body:find('"doc_as_upsert":true', 1, true) ~= nil,
        })
    end

    local out = {}
    for _, key in ipairs({ "script", "doc_as_upsert", "scripted_upsert", "detect_noop" }) do
        if decoded[key] ~= nil then
            out[key] = decoded[key]
        end
    end
    if decoded.doc ~= nil then
        out._alo_doc_bytes = #(cjson.encode(decoded.doc) or "")
    end
    if decoded.upsert ~= nil then
        out._alo_upsert_bytes = #(cjson.encode(decoded.upsert) or "")
    end
    return cjson.encode(out)
end

function _M.run(strategy, source, options)
    options = options or {}
    local size = tonumber(options.body_size) or (type(source) == "string" and #source or 0)
    local encoding = (options.content_encoding or ""):lower()
    encoding = encoding:match("^%s*(.-)%s*$")
    local gzip = encoding == "gzip" or encoding == "x-gzip"
    local deflate = encoding == "deflate"
    local compressed = strategy ~= "raw" and (gzip or deflate)
    if encoding ~= "" and encoding ~= "identity" and not gzip and not deflate then
        return nil, false, "unsupported request content encoding"
    end

    if strategy == "doc_size" then
        return cjson.encode({ _alo_doc_bytes = size }), false
    end

    local read_chunk, file, err = source_reader(source)
    if not read_chunk then
        return nil, false, err
    end
    local close_reader
    if compressed then
        local inflated, close, inflate_err = inflate_reader(read_chunk, encoding)
        if not inflated then
            if file then
                file:close()
            end
            return nil, false, inflate_err
        end
        read_chunk = inflated
        close_reader = close
    end

    local ok, body, truncated = pcall(function()
        if strategy == "bulk_summary" then
            local summary, summary_err = summarize_bulk(read_chunk)
            if not summary then
                error(summary_err)
            end
            return summary, false
        end

        local limit = options.keep_max_bytes or 1048576
        if strategy == "raw" then
            limit = options.max_message_bytes or limit
        elseif strategy == "update" then
            limit = options.update_max_bytes or limit
        end
        local text, is_truncated = read_limited(read_chunk, limit)
        if strategy == "raw" and (gzip or deflate) then
            return "gzip+b64:" .. base64_encode(text), is_truncated
        end
        if strategy == "update" then
            if is_truncated then
                return cjson.encode({
                    _alo_update_bytes = size,
                    has_script = text:find('"script"', 1, true) ~= nil,
                    doc_as_upsert = text:find('"doc_as_upsert":true', 1, true) ~= nil,
                }), false
            end
            return strip_update(text), false
        end
        return text:sub(1, limit), is_truncated
    end)

    if file then
        file:close()
    end
    if close_reader then
        close_reader()
    end
    if not ok then
        return nil, false, body
    end
    return body, truncated
end

function _M.strip(strategy, body, keep_max_bytes)
    return _M.run(strategy, body, { keep_max_bytes = keep_max_bytes })
end

return _M
