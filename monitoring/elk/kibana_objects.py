"""Generates monitoring/elk/kibana-objects.ndjson: data view, saved searches, Lens visualizations and the dashboard
"CodeGuardian: logs" for Kibana. setup-kibana.sh imports the file on `docker compose --profile elk up`.

Run after editing: python monitoring/elk/kibana_objects.py
Fixed ids keep links stable: dashboard /app/dashboards#/view/cg-logs-dashboard, data view "codeguardian-logs".
"""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).with_name("kibana-objects.ndjson")
DV = "codeguardian-logs"  # data view id
ERRORS_KQL = "cg.level:(ERROR or WARNING or CRITICAL) or cg.msg:(failed or failure or error or timeout)"
SCAN_KQL = "cg.correlation_id:scan-*"
A2A_KQL = 'cg.msg:"a2a task completed"'
VERSIONS = {"coreMigrationVersion": "8.8.0"}
JAEGER_UI = "http://localhost:16686"  # cg.trace_id is shown as a link to the trace in Jaeger


# ---------------------------------------------------------------- Lens columns
def date_hist() -> dict:
    return {"label": "@timestamp", "dataType": "date", "operationType": "date_histogram", "sourceField": "@timestamp",
            "isBucketed": True, "scale": "interval", "params": {"interval": "auto", "includeEmptyRows": True,
                                                               "dropPartials": False}}


def count(label: str) -> dict:
    return {"label": label, "customLabel": True, "dataType": "number", "operationType": "count",
            "sourceField": "___records___", "isBucketed": False, "scale": "ratio", "params": {"emptyAsNull": True}}


def terms(field: str, label: str, order_by: str, size: int = 10) -> dict:
    return {"label": label, "customLabel": True, "dataType": "string", "operationType": "terms", "sourceField": field,
            "isBucketed": True, "scale": "ordinal",
            "params": {"size": size, "orderBy": {"type": "column", "columnId": order_by}, "orderDirection": "desc",
                       "otherBucket": False, "missingBucket": False, "parentFormat": {"id": "terms"}}}


def metric(op: str, field: str, label: str, dtype: str = "number") -> dict:
    return {"label": label, "customLabel": True, "dataType": dtype, "operationType": op, "sourceField": field,
            "isBucketed": False, "scale": "ratio", "params": {"emptyAsNull": True}}


def lens(oid: str, title: str, vis_type: str, columns: dict, order: list[str], visualization: dict,
         kql: str = "") -> dict:
    return {
        "id": oid, "type": "lens", "typeMigrationVersion": "8.9.0", **VERSIONS,
        "attributes": {
            "title": title, "description": "", "visualizationType": vis_type,
            "state": {
                "datasourceStates": {"formBased": {"layers": {"l1": {
                    "columns": columns, "columnOrder": order, "incompleteColumns": {}}}}},
                "visualization": visualization,
                "query": {"query": kql, "language": "kuery"},
                "filters": [],
                "internalReferences": [], "adHocDataViews": {},
            },
        },
        "references": [{"type": "index-pattern", "id": DV, "name": "indexpattern-datasource-layer-l1"}],
    }


def xy(series: str, x: str, ys: list[str], split: str | None = None) -> dict:
    layer = {"layerId": "l1", "layerType": "data", "seriesType": series, "xAccessor": x, "accessors": ys}
    if split:
        layer["splitAccessor"] = split
    return {"legend": {"isVisible": True, "position": "right"}, "valueLabels": "hide", "preferredSeriesType": series,
            "layers": [layer]}


def search(oid: str, title: str, kql: str, columns: list[str], sort: str) -> dict:
    source = {"query": {"query": kql, "language": "kuery"}, "filter": [],
              "indexRefName": "kibanaSavedObjectMeta.searchSourceJSON.index"}
    return {
        "id": oid, "type": "search", "typeMigrationVersion": "8.0.0", **VERSIONS,
        "attributes": {"title": title, "description": "", "columns": columns, "sort": [["@timestamp", sort]],
                       "kibanaSavedObjectMeta": {"searchSourceJSON": json.dumps(source)}},
        "references": [{"type": "index-pattern", "id": DV, "name": "kibanaSavedObjectMeta.searchSourceJSON.index"}],
    }


def build() -> list[dict]:
    objs: list[dict] = [{
        "id": DV, "type": "index-pattern", "typeMigrationVersion": "8.0.0", **VERSIONS,
        "attributes": {"title": "codeguardian-logs*", "name": "CodeGuardian logs", "timeFieldName": "@timestamp",
                       "fieldFormatMap": json.dumps({"cg.trace_id": {"id": "url", "params": {
                           "type": "a", "urlTemplate": JAEGER_UI + "/trace/{{value}}", "labelTemplate": "{{value}}",
                           "openLinkInCurrentTab": False}}})},
        "references": [],
    }]
    objs.append(search("cg-search-errors", "CodeGuardian: errors and failures", ERRORS_KQL,
                       ["service.name", "cg.level", "cg.msg", "cg.correlation_id", "cg.trace_id", "cg.agent",
                        "cg.error"], "desc"))
    objs.append(search("cg-search-scan", "CodeGuardian: scan trace across agents", SCAN_KQL,
                       ["cg.correlation_id", "cg.trace_id", "cg.span_id", "service.name", "cg.logger", "cg.msg",
                        "cg.agent", "cg.skill", "cg.duration_s"], "asc"))

    objs.append(lens("cg-lens-errors", "Errors and failures", "lnsMetric",
                     {"c_count": count("Errors and failures")}, ["c_count"],
                     {"layerId": "l1", "layerType": "data", "metricAccessor": "c_count"}, ERRORS_KQL))
    objs.append(lens("cg-lens-scans-count", "Scans seen in logs", "lnsMetric",
                     {"c_n": metric("unique_count", "cg.correlation_id", "Scans seen in logs")}, ["c_n"],
                     {"layerId": "l1", "layerType": "data", "metricAccessor": "c_n"}, SCAN_KQL))
    objs.append(lens("cg-lens-volume", "Log lines per service", "lnsXY",
                     {"c_svc": terms("service.name", "Service", "c_count", 12), "c_time": date_hist(),
                      "c_count": count("Log lines")}, ["c_svc", "c_time", "c_count"],
                     xy("bar_stacked", "c_time", ["c_count"], "c_svc")))
    objs.append(lens("cg-lens-levels", "Log lines by level", "lnsXY",
                     {"c_lvl": terms("cg.level", "Level", "c_count", 5), "c_time": date_hist(),
                      "c_count": count("Log lines")}, ["c_lvl", "c_time", "c_count"],
                     xy("bar_stacked", "c_time", ["c_count"], "c_lvl"), "cg.level:*"))
    objs.append(lens("cg-lens-a2a", "A2A task duration by agent (avg / max seconds)", "lnsXY",
                     {"c_agent": terms("cg.agent", "Agent", "c_avg", 10),
                      "c_avg": metric("average", "cg.duration_s", "Average (s)"),
                      "c_max": metric("max", "cg.duration_s", "Max (s)")}, ["c_agent", "c_avg", "c_max"],
                     xy("bar_horizontal", "c_agent", ["c_avg", "c_max"]), A2A_KQL))
    objs.append(lens("cg-lens-recent-scans", "Recent scans (click a scan id to filter)", "lnsDatatable",
                     {"c_id": terms("cg.correlation_id", "Scan id", "c_last", 10),
                      "c_last": metric("max", "@timestamp", "Last log line", "date"),
                      "c_count": count("Log lines"),
                      "c_svcs": metric("unique_count", "service.name", "Services involved"),
                      "c_a2a": metric("sum", "cg.duration_s", "A2A time (s)")},
                     ["c_id", "c_last", "c_count", "c_svcs", "c_a2a"],
                     {"layerId": "l1", "layerType": "data",
                      "columns": [{"columnId": c} for c in ("c_id", "c_last", "c_count", "c_svcs", "c_a2a")]},
                     SCAN_KQL))

    layout = [  # (object id, type, x, y, w, h)
        ("cg-lens-errors", "lens", 0, 0, 12, 7), ("cg-lens-scans-count", "lens", 12, 0, 12, 7),
        ("cg-lens-volume", "lens", 24, 0, 24, 14),
        ("cg-lens-levels", "lens", 0, 7, 24, 14),
        ("cg-lens-a2a", "lens", 24, 14, 24, 14),
        ("cg-lens-recent-scans", "lens", 0, 21, 24, 14),
        ("cg-search-errors", "search", 0, 35, 48, 15),
        ("cg-search-scan", "search", 0, 50, 48, 18),
    ]
    panels, refs = [], []
    for i, (oid, typ, x, y, w, h) in enumerate(layout, 1):
        pid = f"p{i}"
        panels.append({"type": typ, "gridData": {"x": x, "y": y, "w": w, "h": h, "i": pid}, "panelIndex": pid,
                       "embeddableConfig": {"enhancements": {}}, "panelRefName": f"panel_{pid}"})
        refs.append({"type": typ, "id": oid, "name": f"{pid}:panel_{pid}"})
    objs.append({
        "id": "cg-logs-dashboard", "type": "dashboard", "typeMigrationVersion": "8.9.0", **VERSIONS,
        "attributes": {
            "title": "CodeGuardian: logs", "description": "Service logs from Filebeat (compose profile elk)",
            "panelsJSON": json.dumps(panels), "optionsJSON": json.dumps({"useMargins": True, "syncColors": True,
                                                                        "syncCursor": True, "hidePanelTitles": False}),
            "timeRestore": True, "timeFrom": "now-1h", "timeTo": "now",
            "refreshInterval": {"pause": False, "value": 30000},
            "kibanaSavedObjectMeta": {"searchSourceJSON": json.dumps(
                {"query": {"query": "", "language": "kuery"}, "filter": []})},
        },
        "references": refs,
    })
    return objs


if __name__ == "__main__":
    objs = build()
    OUT.write_text("".join(json.dumps(o) + "\n" for o in objs), encoding="utf-8", newline="\n")
    print(f"wrote {OUT.name}: {len(objs)} objects")
