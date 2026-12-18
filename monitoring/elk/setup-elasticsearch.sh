#!/bin/sh
# One-shot setup for the "elk" profile (runs in the Elasticsearch image, which has curl):
#   - password of the built-in kibana_system user (Kibana's own login to Elasticsearch)
#   - lifecycle policy: roll over daily, delete logs after 7 days
#   - index template for the data stream "codeguardian-logs" (explicit mapping of the cg.* fields)
#   - role + user cg_filebeat that may only write to codeguardian-logs*
#   - role + user cg_grafana that may only read codeguardian-logs* (Grafana: Jaeger trace -> its logs)
# Idempotent: every call is a PUT/POST that can be repeated. Passwords come from .env, never from the repo.
set -eu
ES=http://elasticsearch:9200
: "${ELASTIC_PASSWORD:?ELASTIC_PASSWORD is not set (.env)}"
: "${KIBANA_PASSWORD:?KIBANA_PASSWORD is not set (.env)}"
: "${FILEBEAT_PASSWORD:?FILEBEAT_PASSWORD is not set (.env)}"
: "${GRAFANA_ES_PASSWORD:?GRAFANA_ES_PASSWORD is not set (.env)}"

echo "waiting for Elasticsearch..."
until curl -s -u "elastic:$ELASTIC_PASSWORD" "$ES/_cluster/health?wait_for_status=yellow&timeout=5s" | grep -q '"status"'; do
  sleep 3
done

req() {  # req METHOD PATH JSON
  code=$(curl -s -o /tmp/resp -w '%{http_code}' -u "elastic:$ELASTIC_PASSWORD" -X "$1" "$ES$2" \
    -H 'Content-Type: application/json' -d "$3")
  case "$code" in
    2*) echo "ok   $1 $2" ;;
    *) echo "FAIL $1 $2 -> HTTP $code: $(cat /tmp/resp)"; exit 1 ;;
  esac
}

req POST /_security/user/kibana_system/_password "{\"password\":\"$KIBANA_PASSWORD\"}"

req PUT /_ilm/policy/codeguardian-logs '{
  "policy": {"phases": {
    "hot":    {"actions": {"rollover": {"max_age": "1d", "max_primary_shard_size": "5gb"}}},
    "delete": {"min_age": "7d", "actions": {"delete": {}}}
  }}}'

# Only fields that are always scalars are mapped under cg.* (dynamic: false), so an unexpected object in some log
# line can never make Elasticsearch reject the event; unmapped extras stay visible in Discover (_source).
req PUT /_index_template/codeguardian-logs '{
  "index_patterns": ["codeguardian-logs*"],
  "data_stream": {},
  "priority": 500,
  "template": {
    "settings": {"index.lifecycle.name": "codeguardian-logs", "index.number_of_replicas": 0},
    "mappings": {
      "dynamic_templates": [{"strings": {"match_mapping_type": "string",
                                         "mapping": {"type": "keyword", "ignore_above": 1024}}}],
      "properties": {
        "@timestamp": {"type": "date"},
        "message":    {"type": "text"},
        "service":    {"properties": {"name": {"type": "keyword"}}},
        "container":  {"properties": {"name": {"type": "keyword"}}},
        "cg": {"dynamic": false, "properties": {
          "ts":             {"type": "keyword"},
          "level":          {"type": "keyword"},
          "logger":         {"type": "keyword"},
          "msg":            {"type": "text", "fields": {"keyword": {"type": "keyword", "ignore_above": 512}}},
          "correlation_id": {"type": "keyword"},
          "trace_id":       {"type": "keyword"},
          "span_id":        {"type": "keyword"},
          "agent":          {"type": "keyword"},
          "skill":          {"type": "keyword"},
          "node":           {"type": "keyword"},
          "task_id":        {"type": "keyword"},
          "attempt":        {"type": "integer"},
          "duration_s":     {"type": "float"},
          "error":          {"type": "text"},
          "exc":            {"type": "text"}
        }}
      }
    }
  }}'

# The data stream may already exist from an older template: add the trace fields to its backing indices too.
code=$(curl -s -o /tmp/resp -w '%{http_code}' -u "elastic:$ELASTIC_PASSWORD" "$ES/_data_stream/codeguardian-logs")
if [ "$code" = "200" ]; then
  req PUT /codeguardian-logs/_mapping '{"properties": {"cg": {"properties": {
    "trace_id": {"type": "keyword"}, "span_id": {"type": "keyword"}}}}}'
fi

req PUT /_security/role/cg_filebeat_writer '{
  "cluster": ["monitor", "read_ilm", "read_pipeline"],
  "indices": [{"names": ["codeguardian-logs*"], "privileges": ["create_doc", "auto_configure", "view_index_metadata"]}]
}'
req PUT /_security/user/cg_filebeat "{\"password\":\"$FILEBEAT_PASSWORD\",\"roles\":[\"cg_filebeat_writer\"],\"full_name\":\"CodeGuardian Filebeat\"}"

req PUT /_security/role/cg_grafana_reader '{
  "cluster": ["monitor"],
  "indices": [{"names": ["codeguardian-logs*"], "privileges": ["read", "view_index_metadata"]}]
}'
req PUT /_security/user/cg_grafana "{\"password\":\"$GRAFANA_ES_PASSWORD\",\"roles\":[\"cg_grafana_reader\"],\"full_name\":\"CodeGuardian Grafana (read-only)\"}"

echo "Elasticsearch setup complete"
