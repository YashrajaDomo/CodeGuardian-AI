# syntax=docker/dockerfile:1
# ---- build ----
FROM node:24-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
ARG VITE_API_BASE=/api
ENV VITE_API_BASE=${VITE_API_BASE}
RUN npm run build

# ---- runtime: nginx as non-root on 8081 ----
FROM nginx:1.31-alpine AS runtime
RUN apk upgrade --no-cache && rm -f /etc/nginx/conf.d/default.conf \
 && mkdir -p /tmp/client_temp /tmp/proxy_temp /tmp/fastcgi_temp /tmp/uwsgi_temp /tmp/scgi_temp \
 && rm -f /etc/nginx/nginx.conf \
 && chown -R nginx:nginx /tmp /usr/share/nginx/html /var/cache/nginx /etc/nginx
# The image entrypoint renders templates with envsubst (API_UPSTREAM) and detects the DNS resolver.
ENV API_UPSTREAM=http://orchestrator:8080 \
    NGINX_ENVSUBST_OUTPUT_DIR=/etc/nginx \
    NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1
COPY nginx.conf.template /etc/nginx/templates/nginx.conf.template
COPY --from=build --chown=nginx:nginx /app/dist /usr/share/nginx/html
USER nginx
EXPOSE 8081
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD wget -qO- http://127.0.0.1:8081/health >/dev/null || exit 1
CMD ["nginx", "-g", "daemon off;"]
