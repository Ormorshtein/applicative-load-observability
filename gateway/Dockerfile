FROM openresty/openresty:1.29.2.2-alpine
RUN apk add --no-cache ca-certificates curl gettext perl \
    && mkdir -p /tmp/lua-resty-kafka /tmp/penlight \
    && curl -fsSL https://github.com/Kong/lua-resty-kafka/archive/8c29ea75d97a0ea893afa221b97204a9eccf0b06.tar.gz \
         | tar -xz --strip-components=1 -C /tmp/lua-resty-kafka \
    && curl -fsSL https://github.com/lunarmodules/Penlight/archive/refs/tags/1.13.1.tar.gz \
         | tar -xz --strip-components=1 -C /tmp/penlight \
    && mkdir -p /usr/local/openresty/site/lualib/resty \
    && cp -R /tmp/lua-resty-kafka/lib/resty/kafka /usr/local/openresty/site/lualib/resty/ \
    && cp -R /tmp/penlight/lua/pl /usr/local/openresty/site/lualib/ \
    && curl -fsSL https://raw.githubusercontent.com/ledgetech/lua-resty-http/v0.17.2/lib/resty/http.lua \
         -o /usr/local/openresty/site/lualib/resty/http.lua \
    && curl -fsSL https://raw.githubusercontent.com/ledgetech/lua-resty-http/v0.17.2/lib/resty/http_headers.lua \
         -o /usr/local/openresty/site/lualib/resty/http_headers.lua \
    && curl -fsSL https://raw.githubusercontent.com/ledgetech/lua-resty-http/v0.17.2/lib/resty/http_connect.lua \
         -o /usr/local/openresty/site/lualib/resty/http_connect.lua \
    && /usr/local/openresty/bin/opm get fffonion/lua-resty-openssl \
    && /usr/local/openresty/bin/opm get knyar/nginx-lua-prometheus \
    && rm -rf /tmp/lua-resty-kafka /tmp/penlight \
    && apk del curl perl
COPY lua/alo /usr/local/openresty/site/lualib/alo
COPY nginx.conf.template /etc/nginx/nginx.conf.template
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh
ENTRYPOINT ["/entrypoint.sh"]
