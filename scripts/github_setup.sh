#!/usr/bin/env bash
# Guide Phase 10: connect a real GitHub test repository to the PR gate (gh CLI, run by the repo admin).
#   GH_REPO=owner/repo ORCH_URL=https://<orchestrator-fqdn> WEBHOOK_SECRET=... ./scripts/github_setup.sh
# 1) webhook (pull_request events, JSON, HMAC secret) -> $ORCH_URL/webhooks/github
# 2) branch protection on main: the "CodeGuardian AI" check must pass before merging
# For writes (check runs, reviews) give the orchestrator either a GitHub App (recommended; permissions:
# pull requests read/write, checks read/write, contents read) via GITHUB_APP_ID / GITHUB_PRIVATE_KEY in Key Vault,
# or fine-grained tokens GITHUB_READ_TOKEN / GITHUB_WRITE_TOKEN; then set GITHUB_MOCK=false.
set -euo pipefail
: "${GH_REPO:?owner/repo}" "${ORCH_URL:?orchestrator public URL}" "${WEBHOOK_SECRET:?webhook secret (same as Key Vault webhook-secret)}"
BRANCH=${BRANCH:-main}

existing=$(gh api "repos/$GH_REPO/hooks" --jq ".[] | select(.config.url==\"$ORCH_URL/webhooks/github\") | .id" || true)
if [ -n "$existing" ]; then
  gh api -X PATCH "repos/$GH_REPO/hooks/$existing" -f "config[secret]=$WEBHOOK_SECRET" -f "config[content_type]=json" \
    -F active=true -f "events[]=pull_request" >/dev/null
  echo "webhook $existing updated"
else
  gh api -X POST "repos/$GH_REPO/hooks" -f name=web -F active=true -f "events[]=pull_request" \
    -f "config[url]=$ORCH_URL/webhooks/github" -f "config[content_type]=json" -f "config[secret]=$WEBHOOK_SECRET" \
    -f "config[insecure_ssl]=0" >/dev/null
  echo "webhook created"
fi

gh api -X PUT "repos/$GH_REPO/branches/$BRANCH/protection" --input - <<EOF
{
  "required_status_checks": {"strict": true, "checks": [{"context": "CodeGuardian AI"}]},
  "enforce_admins": true,
  "required_pull_request_reviews": {"required_approving_review_count": 1},
  "restrictions": null
}
EOF
echo "branch protection on $BRANCH requires the 'CodeGuardian AI' check"
