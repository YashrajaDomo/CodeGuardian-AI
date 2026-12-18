#!/usr/bin/env bash
# Phase 1: Azure foundation with plain Azure CLI (no Bicep). Re-runnable and idempotent.
#
# Two access modes:
#   USE_RBAC=true  (needs Owner / User Access Administrator): managed identity + RBAC roles everywhere, no keys.
#   USE_RBAC=false (Contributor only): service keys are stored in Key Vault (access-policy model) and read
#                  by the managed identity; Cosmos DB still uses Entra ID via its data-plane role assignment.
#
# Naming: every resource the script creates carries OWNER (default "yashraj"), e.g. styashrajcg<SUF>, kv-yashraj-cg<SUF>.
# Reuse existing resources by name: AOAI_NAME/AOAI_RG (Foundry), SEARCH_NAME, LAW_NAME, APPI_NAME.
# Example (this subscription):
#   RG=Sample LOC=eastus USE_RBAC=false AOAI_NAME=codeguardianai SEARCH_NAME=codeguardianai-search \
#   LAW_NAME=log-codeguardianai-43xnkz46bloum APPI_NAME=appi-codeguardianai-7105 \
#   SEARCH_INDEX=yashraj-codeguardian-kb SEARCH_MEMORY_INDEX=yashraj-codeguardian-kb ./infra/setup.sh
set -euo pipefail
export MSYS_NO_PATHCONV=1  # Git Bash on Windows: do not rewrite /repo, / scopes into C:/... paths
HERE="$(cd "$(dirname "$0")" && pwd)"
ENV_OUT="$HERE/.env.azure"
if [ -z "${SUF:-}" ] && [ -f "$ENV_OUT" ]; then SUF=$(grep '^SUF=' "$ENV_OUT" | cut -d= -f2 || true); fi
SUF=${SUF:-$(printf '%05d' $((RANDOM % 100000)))}
[ -f "$ENV_OUT" ] || echo "SUF=$SUF" > "$ENV_OUT"  # persist the suffix first so a failed run never creates duplicates
OWNER=${OWNER:-yashraj}   # lowercase letters/digits only (used in storage/ACR names)
RG=${RG:-rg-$OWNER-codeguardian}; LOC=${LOC:-eastus}; USE_RBAC=${USE_RBAC:-true}
CHAT_MODEL=${CHAT_MODEL:-gpt-5-nano}; CHAT_MODEL_VERSION=${CHAT_MODEL_VERSION:-2025-08-07}
EMBED_MODEL=${EMBED_MODEL:-text-embedding-3-small}; EMBED_MODEL_VERSION=${EMBED_MODEL_VERSION:-1}
AOAI_NAME=${AOAI_NAME:-aoai-$OWNER-cg$SUF}; AOAI_RG=${AOAI_RG:-$RG}
SEARCH_NAME=${SEARCH_NAME:-srch-$OWNER-cg$SUF}; SEARCH_SKU=${SEARCH_SKU:-basic}
# SKIP_SEARCH=true: no Azure AI Search (every AI need stays on the one Foundry resource); the apps then use their
# built-in Chroma vector store for knowledge and semantic memory (SEARCH_ENDPOINT empty).
SKIP_SEARCH=${SKIP_SEARCH:-false}
# Free tier allows 3 indexes: set both to one name to keep knowledge + semantic memory in a single index
SEARCH_INDEX=${SEARCH_INDEX:-$OWNER-security-knowledge}; SEARCH_MEMORY_INDEX=${SEARCH_MEMORY_INDEX:-$OWNER-findings-memory}
LAW_NAME=${LAW_NAME:-law-$OWNER-codeguardian}; APPI_NAME=${APPI_NAME:-appi-$OWNER-codeguardian}
ACR_NAME=${ACR_NAME:-acr${OWNER}cg$SUF}; CAE_NAME=${CAE_NAME:-cae-$OWNER-codeguardian}
COSMOS_NAME=${COSMOS_NAME:-cosmos-$OWNER-cg$SUF}; ST_NAME=${ST_NAME:-st${OWNER}cg$SUF}
KV_NAME=${KV_NAME:-kv-$OWNER-cg$SUF}; ID_NAME=${ID_NAME:-id-$OWNER-codeguard}
COSMOS_DB=${COSMOS_DB:-$OWNER-codeguardian}; REPORT_CONTAINER=${REPORT_CONTAINER:-$OWNER-reports}
SHARE_DATA=${SHARE_DATA:-$OWNER-cgdata}; SHARE_WORK=${SHARE_WORK:-$OWNER-cgwork}
MONTHLY_BUDGET=${MONTHLY_BUDGET:-100}
q() { "$@" -o none 2>/dev/null; }  # quiet existence probe
step() { echo "==> $*"; }

az extension add -n containerapp --upgrade -y -o none 2>/dev/null || true
az config set extension.dynamic_install_allow_preview=true -o none 2>/dev/null || true
for ns in Microsoft.App Microsoft.ContainerRegistry Microsoft.DocumentDB Microsoft.KeyVault Microsoft.Storage \
          Microsoft.Search Microsoft.OperationalInsights Microsoft.Insights Microsoft.ManagedIdentity; do
  az provider register -n $ns -o none 2>/dev/null || true
done

step "resource group $RG"
q az group show -n $RG || az group create -n $RG -l $LOC -o none

step "identity $ID_NAME"
q az identity show -g $RG -n $ID_NAME || az identity create -g $RG -n $ID_NAME -l $LOC -o none
ID_RES=$(az identity show -g $RG -n $ID_NAME --query id -o tsv)
ID_PID=$(az identity show -g $RG -n $ID_NAME --query principalId -o tsv)
ID_CID=$(az identity show -g $RG -n $ID_NAME --query clientId -o tsv)
ME=$(az ad signed-in-user show --query id -o tsv 2>/dev/null || true)

step "monitoring ($LAW_NAME, $APPI_NAME)"
q az monitor log-analytics workspace show -g $RG -n $LAW_NAME || az monitor log-analytics workspace create -g $RG -n $LAW_NAME -l $LOC -o none
LAW_CID=$(az monitor log-analytics workspace show -g $RG -n $LAW_NAME --query customerId -o tsv)
LAW_KEY=$(az monitor log-analytics workspace get-shared-keys -g $RG -n $LAW_NAME --query primarySharedKey -o tsv)
LAW_ID=$(az monitor log-analytics workspace show -g $RG -n $LAW_NAME --query id -o tsv)
if ! q az resource show -g $RG -n $APPI_NAME --resource-type Microsoft.Insights/components; then
  az resource create -g $RG -n $APPI_NAME --resource-type Microsoft.Insights/components -l $LOC \
    --properties "{\"Application_Type\":\"web\",\"WorkspaceResourceId\":\"$LAW_ID\"}" -o none
fi
APPI_CONN=$(az resource show -g $RG -n $APPI_NAME --resource-type Microsoft.Insights/components --query properties.ConnectionString -o tsv)

step "container registry $ACR_NAME"
q az acr show -g $RG -n $ACR_NAME || az acr create -g $RG -n $ACR_NAME --sku Basic -l $LOC -o none
if [ "$USE_RBAC" != "true" ]; then az acr update -g $RG -n $ACR_NAME --admin-enabled true -o none; fi

step "container apps environment $CAE_NAME"
q az containerapp env show -g $RG -n $CAE_NAME || az containerapp env create -g $RG -n $CAE_NAME -l $LOC \
  --logs-workspace-id "$LAW_CID" --logs-workspace-key "$LAW_KEY" -o none

step "Azure OpenAI / Foundry $AOAI_RG/$AOAI_NAME"
if ! q az cognitiveservices account show -g "$AOAI_RG" -n "$AOAI_NAME"; then
  az cognitiveservices account create -g "$AOAI_RG" -n "$AOAI_NAME" --kind OpenAI --sku S0 -l $LOC --custom-domain "$AOAI_NAME" -o none
fi
have_dep() { q az cognitiveservices account deployment show -g "$AOAI_RG" -n "$AOAI_NAME" --deployment-name "$1"; }
have_dep chat || az cognitiveservices account deployment create -g "$AOAI_RG" -n "$AOAI_NAME" --deployment-name chat \
  --model-name "$CHAT_MODEL" --model-version "$CHAT_MODEL_VERSION" --model-format OpenAI --sku-name GlobalStandard --sku-capacity 30 -o none
have_dep embed || az cognitiveservices account deployment create -g "$AOAI_RG" -n "$AOAI_NAME" --deployment-name embed \
  --model-name "$EMBED_MODEL" --model-version "$EMBED_MODEL_VERSION" --model-format OpenAI --sku-name GlobalStandard --sku-capacity 30 -o none
AOAI_ID=$(az cognitiveservices account show -g "$AOAI_RG" -n "$AOAI_NAME" --query id -o tsv)
AOAI_ENDPOINT=$(az cognitiveservices account show -g "$AOAI_RG" -n "$AOAI_NAME" --query properties.endpoint -o tsv)
CHAT_MODEL_DEPLOYED=$(az cognitiveservices account deployment show -g "$AOAI_RG" -n "$AOAI_NAME" --deployment-name chat --query properties.model.name -o tsv)

SEARCH_ID=""; SEARCH_ENDPOINT=""
if [ "$SKIP_SEARCH" != "true" ]; then
  step "AI Search $SEARCH_NAME"
  q az search service show -g $RG -n $SEARCH_NAME || az search service create -g $RG -n $SEARCH_NAME --sku $SEARCH_SKU -l $LOC \
    --auth-options aadOrApiKey --aad-auth-failure-mode http401WithBearerChallenge -o none
  SEARCH_ID=$(az search service show -g $RG -n $SEARCH_NAME --query id -o tsv)
  SEARCH_ENDPOINT=https://$SEARCH_NAME.search.windows.net
else
  step "AI Search skipped (SKIP_SEARCH=true): local Chroma vector store in the containers"
fi

step "Cosmos DB $COSMOS_NAME (serverless)"
q az cosmosdb show -g $RG -n $COSMOS_NAME || az cosmosdb create -g $RG -n $COSMOS_NAME --locations regionName=$LOC \
  --capabilities EnableServerless --default-consistency-level Session -o none
q az cosmosdb sql database show -g $RG -a $COSMOS_NAME -n $COSMOS_DB || az cosmosdb sql database create -g $RG -a $COSMOS_NAME -n $COSMOS_DB -o none
for c in findings feedback runs overrides deliveries; do
  q az cosmosdb sql container show -g $RG -a $COSMOS_NAME -d $COSMOS_DB -n $c || \
    az cosmosdb sql container create -g $RG -a $COSMOS_NAME -d $COSMOS_DB -n $c -p /repo -o none
done
COSMOS_ENDPOINT=$(az cosmosdb show -g $RG -n $COSMOS_NAME --query documentEndpoint -o tsv)
# Cosmos DB Built-in Data Contributor (data plane; allowed for Contributor)
for P in $ID_PID $ME; do
  [ -z "$P" ] && continue
  if [ -z "$(az cosmosdb sql role assignment list -g $RG -a $COSMOS_NAME --query "[?principalId=='$P'].id" -o tsv)" ]; then
    az cosmosdb sql role assignment create -g $RG -a $COSMOS_NAME --principal-id "$P" \
      --role-definition-id 00000000-0000-0000-0000-000000000002 --scope "/" -o none
  fi
done

step "storage $ST_NAME"
q az storage account show -g $RG -n $ST_NAME || az storage account create -g $RG -n $ST_NAME -l $LOC --sku Standard_LRS \
  --allow-blob-public-access false --min-tls-version TLS1_2 -o none
ST_KEY=$(az storage account keys list -g $RG -n $ST_NAME --query "[0].value" -o tsv)
az storage container create --account-name $ST_NAME --account-key "$ST_KEY" -n $REPORT_CONTAINER -o none
for s in $SHARE_DATA $SHARE_WORK; do
  q az storage share-rm show -g $RG --storage-account $ST_NAME -n $s || az storage share-rm create -g $RG --storage-account $ST_NAME -n $s --quota 20 -o none
done
BLOB_URL=$(az storage account show -g $RG -n $ST_NAME --query primaryEndpoints.blob -o tsv)

step "key vault $KV_NAME"
if ! q az keyvault show -g $RG -n $KV_NAME; then
  if [ "$USE_RBAC" = "true" ]; then
    az keyvault create -g $RG -n $KV_NAME -l $LOC --enable-rbac-authorization true -o none
  else
    az keyvault create -g $RG -n $KV_NAME -l $LOC --enable-rbac-authorization false -o none
  fi
fi
KV_URL=$(az keyvault show -g $RG -n $KV_NAME --query properties.vaultUri -o tsv)
KV_ID=$(az keyvault show -g $RG -n $KV_NAME --query id -o tsv)

if [ "$USE_RBAC" = "true" ]; then
  step "RBAC role assignments for the managed identity"
  assign() { az role assignment create --assignee-object-id "$1" --assignee-principal-type "$2" --role "$3" --scope "$4" -o none; }
  assign $ID_PID ServicePrincipal "Cognitive Services OpenAI User" "$AOAI_ID"
  if [ -n "$SEARCH_ID" ]; then
    assign $ID_PID ServicePrincipal "Search Index Data Contributor" "$SEARCH_ID"
    assign $ID_PID ServicePrincipal "Search Service Contributor" "$SEARCH_ID"
  fi
  assign $ID_PID ServicePrincipal "Storage Blob Data Contributor" "$(az storage account show -g $RG -n $ST_NAME --query id -o tsv)"
  assign $ID_PID ServicePrincipal "Key Vault Secrets User" "$KV_ID"
  assign $ID_PID ServicePrincipal "AcrPull" "$(az acr show -g $RG -n $ACR_NAME --query id -o tsv)"
  if [ -n "$ME" ]; then
    assign $ME User "Key Vault Secrets Officer" "$KV_ID"
    assign $ME User "Cognitive Services OpenAI User" "$AOAI_ID"
  fi
else
  step "Key Vault access policies + service keys (Contributor mode)"
  az keyvault set-policy -n $KV_NAME --object-id $ID_PID --secret-permissions get list -o none
  [ -n "$ME" ] && az keyvault set-policy -n $KV_NAME --object-id $ME --secret-permissions get list set delete -o none
  setsec() { az keyvault secret set --vault-name $KV_NAME -n "$1" --value "$2" -o none; }
  setsec aoai-api-key "$(az cognitiveservices account keys list -g "$AOAI_RG" -n "$AOAI_NAME" --query key1 -o tsv)"
  [ -n "$SEARCH_ID" ] && setsec search-api-key "$(az search admin-key show -g $RG --service-name $SEARCH_NAME --query primaryKey -o tsv)"
  setsec blob-connection-string "$(az storage account show-connection-string -g $RG -n $ST_NAME --query connectionString -o tsv)"
  setsec acr-password "$(az acr credential show -n $ACR_NAME --query 'passwords[0].value' -o tsv)"
  setsec storage-account-key "$ST_KEY"
fi
q az keyvault secret show --vault-name $KV_NAME -n webhook-secret || \
  az keyvault secret set --vault-name $KV_NAME -n webhook-secret --value "$(python -c 'import secrets;print(secrets.token_hex(32))')" -o none
q az keyvault secret show --vault-name $KV_NAME -n internal-token || \
  az keyvault secret set --vault-name $KV_NAME -n internal-token --value "$(python -c 'import secrets;print(secrets.token_urlsafe(48))')" -o none

if [ -n "${BUDGET_EMAIL:-}" ]; then
  step "budget alert"
  az consumption budget create-with-rg -g $RG --budget-name budget-$OWNER-codeguardian --amount "$MONTHLY_BUDGET" \
    --category Cost --time-grain Monthly --start-date "$(date +%Y-%m-01)" --end-date "$(( $(date +%Y) + 2 ))-12-31" \
    --notifications "{\"actual80\":{\"enabled\":true,\"operator\":\"GreaterThan\",\"threshold\":80,\"contactEmails\":[\"$BUDGET_EMAIL\"]}}" \
    -o none 2>/dev/null || echo "   budget alert not created (needs Cost Management permission)"
fi

KEEP=$(grep -E '^(FOUNDRY_PROJECT_ENDPOINT|FOUNDRY_AGENT_ID|WORKBOOK_ID)=' "$ENV_OUT" 2>/dev/null || true)  # set by later steps
cat > "$ENV_OUT" <<EOF
SUF=$SUF
OWNER=$OWNER
RG=$RG
LOC=$LOC
USE_RBAC=$USE_RBAC
ACR_NAME=$ACR_NAME
CAE_NAME=$CAE_NAME
IDENTITY_ID=$ID_RES
AZURE_CLIENT_ID=$ID_CID
AOAI_NAME=$AOAI_NAME
AOAI_RG=$AOAI_RG
AOAI_ENDPOINT=$AOAI_ENDPOINT
CHAT_DEPLOYMENT=chat
CHAT_MODEL=$CHAT_MODEL_DEPLOYED
EMBED_DEPLOYMENT=embed
SEARCH_NAME=$SEARCH_NAME
SEARCH_ENDPOINT=$SEARCH_ENDPOINT
SEARCH_INDEX=$SEARCH_INDEX
SEARCH_MEMORY_INDEX=$SEARCH_MEMORY_INDEX
COSMOS_NAME=$COSMOS_NAME
COSMOS_ENDPOINT=$COSMOS_ENDPOINT
COSMOS_DB=$COSMOS_DB
ST_NAME=$ST_NAME
BLOB_ACCOUNT_URL=$BLOB_URL
REPORT_CONTAINER=$REPORT_CONTAINER
SHARE_DATA=$SHARE_DATA
SHARE_WORK=$SHARE_WORK
LAW_NAME=$LAW_NAME
APPI_NAME=$APPI_NAME
KEYVAULT_URL=$KV_URL
APPLICATIONINSIGHTS_CONNECTION_STRING=$APPI_CONN
EOF
[ -n "$KEEP" ] && echo "$KEEP" >> "$ENV_OUT"
echo "Done. Outputs in infra/.env.azure (no secrets). Next: python infra/smoke_test_aoai.py"
