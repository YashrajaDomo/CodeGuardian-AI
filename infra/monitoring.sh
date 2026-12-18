#!/usr/bin/env bash
# Guide Phase 13: dashboard, alerts and cost controls (Azure CLI only).
#   bash infra/monitoring.sh
#   BUDGET_USD=50 ALERT_EMAIL=you@example.com bash infra/monitoring.sh   # optional e-mail action group
# Creates (idempotent):
#   * Azure Workbook "CodeGuardian AI: operations and cost" on Application Insights (infra/workbook.json): scans per
#     day, average duration, block rate, validator rejection rate, token cost per scan, A2A health, errors;
#   * scheduled-query alerts: failed scans, A2A failures, PR gate latency over 5 minutes;
#   * a monthly cost budget on the resource group with 80% actual / 100% forecast notifications.
set -euo pipefail
export MSYS_NO_PATHCONV=1
HERE=$(cd "$(dirname "$0")" && pwd)
command -v cygpath >/dev/null && HERE=$(cygpath -m "$HERE")   # Git Bash on Windows: native python/az need C:/ paths
# shellcheck disable=SC1091
set -a; . "$HERE/.env.azure"; set +a
SUB=$(az account show --query id -o tsv)
BUDGET_USD=${BUDGET_USD:-50}
PREFIX=${OWNER:+$OWNER-}cg   # resource names carry OWNER (e.g. yashraj-cg-failed-scans); without OWNER: cg-*
: "${APPI_NAME:?set APPI_NAME (Application Insights component) in infra/.env.azure}"
APPI_ID=$(az resource show -g "$RG" -n "$APPI_NAME" --resource-type microsoft.insights/components --api-version 2020-02-02 --query id -o tsv | tr -d '\r')
TMP=$(mktemp -d); command -v cygpath >/dev/null && TMP=$(cygpath -m "$TMP"); trap 'rm -rf "$TMP"' EXIT

# ------------------------------------------------------------------ workbook
if [ -z "${WORKBOOK_ID:-}" ]; then
  WORKBOOK_ID=$(python -c "import uuid;print(uuid.uuid4())")
  echo "WORKBOOK_ID=$WORKBOOK_ID" >> "$HERE/.env.azure"
fi
python - "$HERE/workbook.json" "$APPI_ID" "$LOC" "$TMP/wb.json" <<'EOF'
import json, os, sys
src, appi, loc, out = sys.argv[1:]
owner = f" ({os.environ['OWNER']})" if os.environ.get("OWNER") else ""
data = open(src, encoding="utf-8").read().replace("__APPI_ID__", appi)
body = {"location": loc, "kind": "shared", "properties": {
    "displayName": f"CodeGuardian AI{owner}: operations and cost", "category": "workbook", "sourceId": appi.lower(),
    "serializedData": data, "version": "Notebook/1.0"}}
json.dump(body, open(out, "w", encoding="utf-8"))
EOF
az rest --method put -o none \
  --url "https://management.azure.com/subscriptions/$SUB/resourceGroups/$RG/providers/Microsoft.Insights/workbooks/$WORKBOOK_ID?api-version=2023-06-01" \
  --body @"$TMP/wb.json"
echo "workbook: https://portal.azure.com/#@/resource/subscriptions/$SUB/resourceGroups/$RG/providers/Microsoft.Insights/workbooks/$WORKBOOK_ID"

# ------------------------------------------------------------------ alerts (optional e-mail action group)
ACTION=()
if [ -n "${ALERT_EMAIL:-}" ]; then
  az monitor action-group create -g "$RG" -n "ag-$PREFIX" --short-name cgalerts \
    --action email oncall "$ALERT_EMAIL" -o none
  ACTION=(--action-groups "$(az monitor action-group show -g "$RG" -n "ag-$PREFIX" --query id -o tsv)")
fi
alert() {  # name, severity, description, KQL (fires when the query returns rows); az rest = no CLI extension
  python - "$1" "$2" "$3" "$4" "$APPI_ID" "$LOC" "${ACTION[1]:-}" "$TMP/alert.json" <<'PY'
import json, sys
name, sev, desc, query, scope, loc, ag, out = sys.argv[1:]
body = {"location": loc, "properties": {
    "displayName": name, "description": desc, "severity": int(sev), "enabled": True, "scopes": [scope],
    "evaluationFrequency": "PT15M", "windowSize": "PT15M", "autoMitigate": True,
    "criteria": {"allOf": [{"query": query, "timeAggregation": "Count", "operator": "GreaterThan", "threshold": 0,
                            "failingPeriods": {"numberOfEvaluationPeriods": 1, "minFailingPeriodsToAlert": 1}}]},
    "actions": {"actionGroups": [ag] if ag else []}}}
json.dump(body, open(out, "w"))
PY
  az rest --method put -o none --body @"$TMP/alert.json" \
    --url "https://management.azure.com/subscriptions/$SUB/resourceGroups/$RG/providers/Microsoft.Insights/scheduledQueryRules/$1?api-version=2023-03-15-preview"
  echo "alert: $1"
}
alert "$PREFIX-failed-scans" 2 "A CodeGuardian scan failed closed (PR blocked by failure)" \
  'customMetrics | where name == "codeguardian.scans" and tostring(customDimensions.status) == "failed" | where valueSum > 0'
alert "$PREFIX-a2a-failures" 2 "A2A calls between agents are failing" \
  'customMetrics | where name == "codeguardian.a2a.calls" and tostring(customDimensions.status) == "failed" | summarize n = sum(valueSum) | where n >= 3'
alert "$PREFIX-pr-latency" 3 "PR gate slower than the 5-minute target" \
  'customMetrics | where name == "codeguardian.scan.duration" and tostring(customDimensions.mode) == "pr" | where valueMax > 300'

# ------------------------------------------------------------------ cost budget on the resource group
START=$(date -u +%Y-%m-01)
END=$(date -u -d "$START +1 year" +%Y-%m-01 2>/dev/null || python -c "import datetime as d;t=d.date.today();print(t.replace(year=t.year+1,day=1))")
python - "$BUDGET_USD" "$START" "$END" "${ALERT_EMAIL:-}" "$TMP/budget.json" <<'EOF'
import json, sys
amount, start, end, email, out = sys.argv[1:]
contact = {"contactRoles": ["Owner", "Contributor"], "contactEmails": [email] if email else []}
body = {"properties": {"category": "Cost", "amount": float(amount), "timeGrain": "Monthly",
        "timePeriod": {"startDate": f"{start}T00:00:00Z", "endDate": f"{end}T00:00:00Z"},
        "notifications": {
            "actual80": {"enabled": True, "operator": "GreaterThanOrEqualTo", "threshold": 80, "thresholdType": "Actual", **contact},
            "forecast100": {"enabled": True, "operator": "GreaterThanOrEqualTo", "threshold": 100, "thresholdType": "Forecasted", **contact}}}}
json.dump(body, open(out, "w"))
EOF
BUDGET_URL="https://management.azure.com/subscriptions/$SUB/resourceGroups/$RG/providers/Microsoft.Consumption/budgets/$PREFIX-budget?api-version=2023-05-01"
if err=$(az rest --method put -o none --url "$BUDGET_URL" --body @"$TMP/budget.json" 2>&1); then
  echo "budget: $PREFIX-budget, $BUDGET_USD USD/month on $RG (80% actual, 100% forecast)"
elif amount=$(az rest --method get --url "$BUDGET_URL" --query properties.amount -o tsv 2>/dev/null); then
  echo "WARNING: budget $PREFIX-budget exists ($amount USD/month) but was not updated: ${err:0:200}" >&2
else
  echo "ERROR: budget NOT created (needs Cost Management write permission on $RG): ${err:0:300}" >&2
  exit 1
fi
