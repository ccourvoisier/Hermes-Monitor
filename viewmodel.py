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
            if level=="ok" and a.get("active") is None and not shared_live and a.get("gateway")!="disabled":
                level="warning"
            result.append(dict(host=host,agent=a,level=level,stale=stale,checked_at=d.get("checked_at")))
    return sorted(result,key=lambda r:(list(LABELS).index(r["level"]),r["host"],r["agent"]["name"]))
def counts(items):
    return {k:sum(r["level"]==k for r in items) for k in LABELS}
def health_state(records, expected):
    if any("error" in r for r in records.values()):return "error"
    if any(r.get("data",{}).get(k)=="error" for r in records.values() for k in ("internet","dns")):return "error"
    if not expected or len(records)<expected:return "warning"
    if any(not r["data"].get("hermes_found") or r["data"].get("proxy") in ("error","unreachable") for r in records.values()):return "warning"
    return "ok"

def local_date(value):
    dt=iso(value)
    return dt.astimezone().strftime("%d/%m/%Y à %H:%M") if dt else (value or "—")

CONSOLE_STATES={
    "disabled":("warning","Surveillance de session désactivée sur le collecteur"),
    "ready":("ok","Console active et déverrouillée"),
    "locked":("error","Session console verrouillée"),
    "no_console":("error","Aucune session console ouverte"),
    "wrong_user":("error","Compte attendu absent de la console"),
    "not_console":("warning","Session non console"),
    "inactive":("error","Session console inactive"),
    "unknown":("warning","État de la console non vérifié"),
    "offline":("error","Console non vérifiable : hôte inaccessible"),
    "unsupported":("warning","Collecteur à mettre à jour pour surveiller la console"),
}
def console_checks(records, cfg):
    result={}
    hosts=[h for h in cfg.get("hosts",[]) if h.get("require_console") or records.get(h["name"],{}).get("data",{}).get("require_console")]
    if cfg.get("local") and cfg.get("require_local_console"):
        hosts.append({"name":"LOCAL","console_notify":cfg.get("local_console_notify",True)})
    for h in hosts:
        name=h["name"]
        rec=records.get(name)
        if rec is None:state="unknown"
        elif "error" in rec:state="offline"
        else:
            data=rec.get("data",{}).get("console_session")
            state=data.get("state","unknown") if isinstance(data,dict) else "unsupported"
        if state not in CONSOLE_STATES:state="unknown"
        level,text=CONSOLE_STATES[state]
        result[name]={"state":state,"level":level,"text":text,"notify":h.get("console_notify",True)}
    return result
def with_console_counts(items, checks):
    result=counts(items)
    for check in checks.values():
        if check["level"] in ("error","warning"):result[check["level"]]+=1
    return result
