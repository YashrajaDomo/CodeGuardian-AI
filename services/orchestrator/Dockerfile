# orchestrator image. Build from the repository root:  docker build -f services/orchestrator/Dockerfile .
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/data WORK_DIR=/work LOCAL_REPOS_ROOT=/app/evaluation MCP_HOST=0.0.0.0 MCP_PORT=8000
WORKDIR /app
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*   # patch OS CVEs (Trivy)
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY common ./common
COPY mcp_servers ./mcp_servers
COPY rag ./rag
COPY services ./services
COPY evaluation ./evaluation
COPY infra/__init__.py infra/smoke_test_aoai.py ./infra/
RUN useradd -m -u 10001 appuser && mkdir -p /data /work && chown -R appuser /app /data /work
USER appuser
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8080/health')"
CMD ["uvicorn", "services.orchestrator.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers"]
