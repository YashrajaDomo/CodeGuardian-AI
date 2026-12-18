# analysis-mcp image: includes semgrep, bandit, ruff, pip-audit and gitleaks. Build from the repository root.
# gitleaks is rebuilt from its release tag with the current Go toolchain and patched x/crypto, x/text and compress:
# the published 8.30.1 binary (Go 1.24.11) carries 40 HIGH/CRITICAL library CVEs (Trivy).
ARG GITLEAKS_VERSION=8.30.1
FROM golang:1.27-alpine AS gitleaks
ARG GITLEAKS_VERSION
RUN apk add --no-cache git \
 && git clone --depth 1 --branch "v${GITLEAKS_VERSION}" https://github.com/gitleaks/gitleaks /src \
 && cd /src && go get golang.org/x/crypto@latest golang.org/x/text@latest github.com/klauspost/compress@latest \
 && go mod tidy \
 && CGO_ENABLED=0 go build -trimpath -ldflags "-s -w -X github.com/zricethezav/gitleaks/v8/version.Version=v${GITLEAKS_VERSION}" -o /gitleaks . \
 && /gitleaks version

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/data WORK_DIR=/work LOCAL_REPOS_ROOT=/app/evaluation MCP_HOST=0.0.0.0 MCP_PORT=8000 \
    ANALYSIS_TOOLS_PATH=/opt/semgrep/bin:/usr/local/bin SEMGREP_SEND_METRICS=off
WORKDIR /app
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*   # patch OS CVEs (Trivy)
COPY --from=gitleaks /gitleaks /usr/local/bin/gitleaks
# semgrep pins mcp==1.29.0 (CVE-2026-115563); its MCP subcommand is unused here, so 1.30.0 replaces it (--no-deps)
RUN python -m venv /opt/semgrep && /opt/semgrep/bin/pip install semgrep==1.189.0 \
 && /opt/semgrep/bin/pip install --no-deps mcp==1.30.0
COPY requirements.txt requirements-analysis.txt ./
RUN pip install -r requirements.txt -r requirements-analysis.txt
COPY common ./common
COPY mcp_servers ./mcp_servers
COPY rag ./rag
COPY services ./services
COPY evaluation ./evaluation
RUN useradd -m -u 10001 appuser && mkdir -p /data /work && chown -R appuser /app /data /work
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/health')"
CMD ["python", "-m", "mcp_servers.analysis_mcp.server"]
