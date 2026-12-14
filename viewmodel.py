"""Display-only classification; offline snapshots are never counted as healthy."""
from core import iso
from datetime import datetime, timezone

LABELS = {"error":"Erreur","warning":"Attention","active":"Actif","ok":"OK","idle":"Non supervisé"}
COLORS = {"error":"#fb8188","warning":"#efbe78","active":"#8caee9","ok":"#9fd9c2","idle":"#a3aebd"}
def rows(records, cache):
    result=[]
    for host,record in records.items():
        stale="error" in record
        d=cache.get(host,{}) if stale else record.get("data",{})
        for a in d.get("agents",[]):
            level=a.get("level")
            # Older collectors classify a degraded live gateway as an error.
            if level=="error" and a.get("gateway")=="degraded":
                from core import cron_failed
                if not cron_failed(a.get("jobs",[])):level="warning"
            level="warning" if stale or level not in LABELS else level
            # Shared gateways expose aggregate activity, not per-profile activity.
            # Missing per-profile telemetry alone is not a fault when the shared gateway is live.
            shared_live=a.get("shared") is True and a.get("gateway")=="running" and a.get("cron_readable") is True
            if level=="ok" and a.get("active") is None and not shared_live:
                level="warning"
            result.append(dict(host=host,agent=a,level=level,stale=stale,checked_at=d.get("checked_at")))
    return sorted(result,key=lambda r:(list(LABELS).index(r["level"]),r["host"],r["agent"]["name"]))
def counts(items):
    return {k:sum(r["level"]==k for r in items) for k in LABELS}
def health_state(records, expected):
    if any("error" in r for r in records.values()):return "error"
    if not expected or len(records)<expected:return "warning"
    if any(not r["data"].get("hermes_found") or r["data"].get("proxy") in ("error","unreachable") for r in records.values()):return "warning"
    return "ok"

def local_date(value):
    dt=iso(value)
    return dt.astimezone().strftime("%d/%m/%Y à %H:%M") if dt else (value or "—")
