#!/usr/bin/env bash
# Guide Phase 12: deploy every service to Azure Container Apps (Azure CLI only, no Bicep).
#   bash infra/deploy.sh                      # build + push images, deploy all apps
#   SERVICES="orchestrator web-ui" bash infra/deploy.sh    # subset
#   BUILD=local bash infra/deploy.sh          # build with local Docker + push (default: ACR Tasks, az acr build)
#   SKIP_BUILD=1 bash infra/deploy.sh         # redeploy existing tags
# Reads infra/.env.azure (written by infra/setup.sh). Security:
#   * images run as non-root; only orchestrator and web-ui get external ingress, agents and MCP servers are internal;
#   * every secret is a Key Vault reference resolved by the user-assigned identity (no secret values in this script);
#   * apps authenticate to Azure OpenAI / Search / Blob with KV-held keys (Contributor-only mode) or Entra ID, to
#     Cosmos DB with the managed identity (data-plane role from setup.sh).
# Teardown: SERVICES=... bash infra/deploy.sh --delete
set -euo pipefail
export MSYS_NO_PATHCONV=1
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/.." && pwd)
if command -v cygpath >/dev/null; then HERE=$(cygpath -m "$HERE"); ROOT=$(cygpath -m "$ROOT"); fi   # Windows az/docker need C:/ paths
# shellcheck disable=SC1091
set -a; . "$HERE/.env.azure"; set +a

TAG=${TAG:-$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M%S)}   # git commit id
ALL="repo-mcp analysis-mcp github-mcp report-mcp scanner-agent validator-agent report-agent report-validator-agent pr-gate-agent orchestrator web-ui"
SERVICES=${SERVICES:-$ALL}
KV_NAME=${KEYVAULT_URL#https://}; KV_NAME=${KV_NAME%%.*}
ACR_SERVER=$(az acr show -n "$ACR_NAME" --query loginServer -o tsv)
CAE_ID=$(az containerapp env show -g "$RG" -n "$CAE_NAME" --query id -o tsv)
MIN_INTERNAL=${MIN_INTERNAL:-1}          # 1..5 replicas on HTTP concurrency; MIN_INTERNAL=0 scales idle agents to zero (cost)
GITHUB_MOCK=${GITHUB_MOCK:-true}         # set false once a GitHub App / tokens are in Key Vault (scripts/github_setup.sh)
TMP=$(mktemp -d); command -v cygpath >/dev/null && TMP=$(cygpath -m "$TMP")
trap 'rm -rf "$TMP"' EXIT

dockerfile() {
  case $1 in
    *-mcp) echo "mcp_servers/${1//-/_}/Dockerfile" ;;
    web-ui) echo "services/web_ui/Dockerfile" ;;
    *) echo "services/${1//-/_}/Dockerfile" ;;
  esac
}

if [ "${1:-}" = "--stop" ]; then     # after the demo: keep the apps, run zero replicas (no compute cost)
  for s in $SERVICES; do az containerapp update -g "$RG" -n "cg-$s" --min-replicas 0 -o none && echo "cg-$s scaled to zero when idle"; done
  exit 0
fi
if [ "${1:-}" = "--delete" ]; then
  for s in $SERVICES; do az containerapp delete -g "$RG" -n "cg-$s" --yes -o none && echo "deleted cg-$s"; done
  exit 0
fi

# ------------------------------------------------------------------ secrets that only this phase needs
kv_secret_exists() { az keyvault secret show --vault-name "$KV_NAME" -n "$1" --query id -o tsv >/dev/null 2>&1; }
if ! kv_secret_exists api-key; then   # API key for the public orchestrator API / UI (never printed)
  az keyvault secret set --vault-name "$KV_NAME" -n api-key --value "$(openssl rand -hex 24)" -o none
  echo "created Key Vault secret api-key (read it with: az keyvault secret show --vault-name $KV_NAME -n api-key --query value -o tsv)"
fi

# ------------------------------------------------------------------ Azure Files for shared /work (repo clones) and /data
ST_KEY=$(az keyvault secret show --vault-name "$KV_NAME" -n storage-account-key --query value -o tsv)
for share in cgwork cgdata; do
  az containerapp env storage set -g "$RG" -n "$CAE_NAME" --storage-name "$share" --azure-file-account-name "$ST_NAME" \
    --azure-file-account-key "$ST_KEY" --azure-file-share-name "$share" --access-mode ReadWrite -o none
done
unset ST_KEY

# ------------------------------------------------------------------ images
build_local() {  # $1 service: local Docker build + push with the ACR admin credential from Key Vault
  local s=$1
  if [ "$s" = "web-ui" ]; then docker build -q -t "$ACR_SERVER/codeguardian/$s:$TAG" "$ROOT/services/web_ui" >/dev/null
  else docker build -q -t "$ACR_SERVER/codeguardian/$s:$TAG" -f "$ROOT/$(dockerfile "$s")" "$ROOT" >/dev/null; fi
  docker push -q "$ACR_SERVER/codeguardian/$s:$TAG" >/dev/null
  echo "pushed codeguardian/$s:$TAG (local build)"
}
build_acr() {   # $1 service: ACR Tasks cloud build (az acr build)
  local s=$1 ctx="$ROOT" df
  df=$(dockerfile "$s")
  if [ "$s" = "web-ui" ]; then ctx="$ROOT/services/web_ui"; df=Dockerfile; fi
  (cd "$ctx" && az acr build -r "$ACR_NAME" -t "codeguardian/$s:$TAG" -f "$df" . -o none --no-logs) || return 1
  echo "built codeguardian/$s:$TAG (ACR Tasks)"
}
if [ -z "${SKIP_BUILD:-}" ]; then
  failed=""
  if [ "${BUILD:-acr}" = "acr" ]; then   # all ACR Tasks builds in parallel
    echo "building with ACR Tasks in parallel (tag $TAG)"
    for s in $SERVICES; do (build_acr "$s" > "$TMP/build-$s.log" 2>&1 || touch "$TMP/failed-$s") & done
    wait
    for s in $SERVICES; do
      if [ -e "$TMP/failed-$s" ]; then failed="$failed $s"; else grep -h "^built" "$TMP/build-$s.log"; fi
    done
    [ -n "$failed" ] && echo "ACR Tasks failed for:$failed (log: $(grep -h -m1 ERROR "$TMP"/build-*.log | cut -c1-160)); building those locally"
  else
    failed=$SERVICES
  fi
  if [ -n "$failed" ]; then
    az keyvault secret show --vault-name "$KV_NAME" -n acr-password --query value -o tsv |
      docker login "$ACR_SERVER" -u "$ACR_NAME" --password-stdin >/dev/null
    for s in $failed; do build_local "$s"; done
  fi
fi

# ------------------------------------------------------------------ app definitions
DOMAIN=$(az containerapp env show -g "$RG" -n "$CAE_NAME" --query properties.defaultDomain -o tsv)
ORCH_FQDN="cg-orchestrator.$DOMAIN"
UI_FQDN="cg-web-ui.$DOMAIN"
kv() { echo "${KEYVAULT_URL%/}/secrets/$1"; }

common_env() {   # shared configuration: endpoints only, secrets via secretRef
  cat <<EOF
          - {name: USE_MOCKS, value: "false"}
          - {name: GITHUB_MOCK, value: "$GITHUB_MOCK"}
          - {name: USE_RBAC, value: "$USE_RBAC"}
          - {name: AZURE_CLIENT_ID, value: "$AZURE_CLIENT_ID"}
          - {name: KEYVAULT_URL, value: "$KEYVAULT_URL"}
          - {name: AOAI_ENDPOINT, value: "$AOAI_ENDPOINT"}
          - {name: CHAT_DEPLOYMENT, value: "$CHAT_DEPLOYMENT"}
          - {name: CHAT_MODEL, value: "$CHAT_MODEL"}
          - {name: EMBED_DEPLOYMENT, value: "$EMBED_DEPLOYMENT"}
          - {name: SEARCH_ENDPOINT, value: "$SEARCH_ENDPOINT"}
          - {name: SEARCH_INDEX, value: "$SEARCH_INDEX"}
          - {name: SEARCH_MEMORY_INDEX, value: "$SEARCH_MEMORY_INDEX"}
          - {name: COSMOS_ENDPOINT, value: "$COSMOS_ENDPOINT"}
          - {name: COSMOS_DB, value: "$COSMOS_DB"}
          - {name: BLOB_ACCOUNT_URL, value: "$BLOB_ACCOUNT_URL"}
          - {name: REPORT_CONTAINER, value: "$REPORT_CONTAINER"}
          - {name: APPLICATIONINSIGHTS_CONNECTION_STRING, value: "$APPLICATIONINSIGHTS_CONNECTION_STRING"}
          - {name: DATA_DIR, value: /data}
          - {name: WORK_DIR, value: /work}
          - {name: REPO_MCP_URL, value: "http://cg-repo-mcp/mcp"}
          - {name: ANALYSIS_MCP_URL, value: "http://cg-analysis-mcp/mcp"}
          - {name: GITHUB_MCP_URL, value: "http://cg-github-mcp/mcp"}
          - {name: REPORT_MCP_URL, value: "http://cg-report-mcp/mcp"}
          - {name: SCANNER_A2A_URL, value: "http://cg-scanner-agent/"}
          - {name: VALIDATOR_A2A_URL, value: "http://cg-validator-agent/"}
          - {name: REPORT_A2A_URL, value: "http://cg-report-agent/"}
          - {name: REPORT_VALIDATOR_A2A_URL, value: "http://cg-report-validator-agent/"}
          - {name: PRGATE_A2A_URL, value: "http://cg-pr-gate-agent/"}
          - {name: PUBLIC_BASE_URL, value: "https://$ORCH_FQDN"}
          - {name: UI_BASE_URL, value: "https://$UI_FQDN"}
          - {name: FOUNDRY_PROJECT_ENDPOINT, value: "${FOUNDRY_PROJECT_ENDPOINT:-}"}
          - {name: FOUNDRY_AGENT_ID, value: "${FOUNDRY_AGENT_ID:-}"}
          - {name: INTERNAL_TOKEN, secretRef: internal-token}
          - {name: WEBHOOK_SECRET, secretRef: webhook-secret}
EOF
}

write_yaml() {   # $1 service
  local s=$1 app="cg-$1" port=8000 external=false cpu=0.5 mem=1Gi min=$MIN_INTERNAL max=5 extra_env="" probe=/health
  case $s in
    orchestrator) port=8080; external=true; min=1; max=1 ;;   # in-memory SSE bus + background graph tasks: one replica
    web-ui) port=8081; external=true; min=1; max=2 ;;
    analysis-mcp) cpu=1.0; mem=2Gi ;;
    scanner-agent|validator-agent) cpu=1.0; mem=2Gi ;;
  esac
  case $s in
    *-agent) extra_env="          - {name: A2A_PUBLIC_URL, value: \"http://$app/\"}" ;;
    orchestrator) extra_env="          - {name: API_KEY, secretRef: api-key}
          - {name: SCAN_PARALLEL_GROUPS, value: \"4\"}" ;;
  esac
  {
    cat <<EOF
location: $LOC
name: $app
type: Microsoft.App/containerApps
identity:
  type: UserAssigned
  userAssignedIdentities:
    "$IDENTITY_ID": {}
properties:
  managedEnvironmentId: $CAE_ID
  configuration:
    activeRevisionsMode: Single
    ingress:
      external: $external
      targetPort: $port
      transport: http
      allowInsecure: false
    registries:
      - server: $ACR_SERVER
        username: $ACR_NAME
        passwordSecretRef: acr-password
    secrets:
      - {name: acr-password, keyVaultUrl: "$(kv acr-password)", identity: "$IDENTITY_ID"}
EOF
    if [ "$s" != "web-ui" ]; then
      cat <<EOF
      - {name: internal-token, keyVaultUrl: "$(kv internal-token)", identity: "$IDENTITY_ID"}
      - {name: webhook-secret, keyVaultUrl: "$(kv webhook-secret)", identity: "$IDENTITY_ID"}
EOF
      [ "$s" = "orchestrator" ] && echo "      - {name: api-key, keyVaultUrl: \"$(kv api-key)\", identity: \"$IDENTITY_ID\"}"
    fi
    cat <<EOF
  template:
    scale:
      minReplicas: $min
      maxReplicas: $max
      rules:
        - name: http
          http: {metadata: {concurrentRequests: "20"}}
    containers:
      - name: $s
        image: $ACR_SERVER/codeguardian/$s:$TAG
        resources: {cpu: $cpu, memory: $mem}
        probes:
          - {type: Liveness, httpGet: {path: $probe, port: $port}, initialDelaySeconds: 20, periodSeconds: 30}
          - {type: Readiness, httpGet: {path: $probe, port: $port}, initialDelaySeconds: 5, periodSeconds: 10}
EOF
    if [ "$s" = "web-ui" ]; then
      cat <<EOF
        env:
          - {name: API_UPSTREAM, value: "https://$ORCH_FQDN"}
EOF
    else
      echo "        env:"
      common_env
      [ -n "$extra_env" ] && echo "$extra_env"
      cat <<EOF
        volumeMounts:
          - {volumeName: work, mountPath: /work}
          - {volumeName: data, mountPath: /data}
    volumes:
      - name: work
        storageType: AzureFile
        storageName: cgwork
        mountOptions: "dir_mode=0777,file_mode=0777,uid=10001,gid=10001,mfsymlinks,nobrl,cache=strict"
      - name: data
        storageType: AzureFile
        storageName: cgdata
        mountOptions: "dir_mode=0777,file_mode=0777,uid=10001,gid=10001,mfsymlinks,nobrl,cache=strict"
EOF
    fi
  } > "$TMP/$app.yaml"
}

deploy() {
  local s=$1 app="cg-$1"
  write_yaml "$s"
  if az containerapp show -g "$RG" -n "$app" --query id -o tsv >/dev/null 2>&1; then
    az containerapp update -g "$RG" -n "$app" --yaml "$TMP/$app.yaml" -o none
  else
    az containerapp create -g "$RG" -n "$app" --yaml "$TMP/$app.yaml" -o none
  fi
  echo "deployed $app ($(az containerapp show -g "$RG" -n "$app" --query properties.configuration.ingress.fqdn -o tsv))"
}

# MCP servers first, then agents, then orchestrator and UI (dependency order)
for group in "*-mcp" "*-agent" "orchestrator" "web-ui"; do
  for s in $SERVICES; do
    # shellcheck disable=SC2254
    case $s in $group) deploy "$s" ;; esac
  done
done

echo
echo "Orchestrator: https://$ORCH_FQDN  (health: /health, API docs: /docs, webhook: /webhooks/github)"
echo "Web UI:       https://$UI_FQDN"
echo "Smoke test:   python infra/smoke_test_deploy.py"
