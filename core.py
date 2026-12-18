"""Read-only Hermes probes. Never return prompts, logs, credentials or command lines."""
import os, json, socket, time, ssl, hashlib, http.client, hmac, re
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlsplit
import psutil
from version import VERSION
from windows_session import console_status

DATA = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "HermesMonitor"
HOME = Path(os.environ.get("HERMES_HOME", str(Path.home() / ".hermes")))
def now():
    return datetime.now(timezone.utc).isoformat()
def read(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default
def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, path)
def iso(value):
    if not isinstance(value, str): return None
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return d.astimezone(timezone.utc)
    except ValueError: return None
def safe(value, limit=120):
    return str(value or "")[:limit]
def profile_dirs(root):
    if not root.is_dir(): return []
    profiles = [("default", root)]
    sub = root / "profiles"
    if sub.is_dir():
        profiles += [(p.name, p) for p in sorted(sub.iterdir()) if p.is_dir() and not p.name.startswith(".") and any((p / f).exists() for f in ("config.yaml","cron","gateway.pid","gateway_state.json"))]
    return profiles
def runtime(path):
    for p in (path / "gateway_state.json", path / "gateway" / "gateway_state.json"):
        data = read(p)
        if isinstance(data, dict): return data
    return {}
def gateway(path):
    rt = runtime(path)
    rec = None
    for p in (path / "gateway.pid", path / "gateway" / "gateway.pid"):
        rec = read(p)
        if rec is not None: break
    if isinstance(rec, int): rec = {"pid":rec}
    if not isinstance(rec, dict): rec = rt
    pid = rec.get("pid")
    if not isinstance(pid,int) or pid <= 0:
        return ("unknown" if not rt else "stopped", rt)
    try:
        proc = psutil.Process(pid)
        cmd = " ".join(proc.cmdline()).lower()
        if not proc.is_running() or proc.status() == psutil.STATUS_ZOMBIE:
            return ("stopped", rt)
        if "hermes" not in cmd or "gateway" not in cmd:
            return ("unknown", rt)
        start = rec.get("start_time")
        # Hermes uses epoch centiseconds on Windows in newer versions;
        # older records can contain epoch seconds. Compare in the same unit.
        if isinstance(start,(int,float)) and not isinstance(start,bool):
            if os.name == "nt" and start >= 100_000_000_000:
                start = start / 100
            if (os.name == "nt" or 1_000_000_000 <= start < 100_000_000_000) and start > 1_000_000_000:
                if abs(proc.create_time()-start)>3:
                    return ("stopped", rt)
        if rt.get("pid") == pid and rt.get("gateway_state") in ("starting","degraded","startup_failed","stopping"):
            return (rt["gateway_state"],rt)
        return ("running", rt if rt.get("pid")==pid else {})
    except psutil.NoSuchProcess:
        return ("stopped",rt)
    except (psutil.Error, OSError):
        return ("unknown",rt)
def jobs(path):
    f = path / "cron" / "jobs.json"
    if not f.exists(): return [], True
    raw = read(f)
    if isinstance(raw,dict): raw = raw.get("jobs")
    if not isinstance(raw,list): return [], False
    result=[]
    for j in raw:
        if not isinstance(j,dict): continue
        state = safe(j.get("state") or "unknown",30)
        last = safe(j.get("last_status"),30)
        enabled = j.get("enabled",True) is not False and state not in ("paused","completed","disabled")
        next_at=iso(j.get("next_run_at"))
        overdue=bool(enabled and state!="running" and next_at and (datetime.now(timezone.utc)-next_at).total_seconds()>180)
        result.append(dict(id=safe(j.get("id"),64),name=safe(j.get("name") or j.get("id") or "Cron"),
            state=state,enabled=enabled,last_status=last,last_run_at=safe(j.get("last_run_at"),40),
            next_run_at=safe(j.get("next_run_at"),40),overdue=overdue))
    return result,True
def health(port):
    try:
        c=http.client.HTTPConnection("127.0.0.1",int(port),timeout=2)
        try:
            c.request("GET","/health")
            return "ok" if c.getresponse().status==200 else "error"
        finally: c.close()
    except (OSError,ValueError,http.client.HTTPException): return "unreachable"
def platform_is_previous_run(rt, platform):
    """Only discard records with positive evidence of an earlier gateway incarnation."""
    pid=rt.get("pid")
    writer=platform.get("writer_pid")
    if isinstance(pid,int) and pid>0 and isinstance(writer,int) and writer>0 and writer!=pid:
        return True
    start=rt.get("start_time")
    old_start=platform.get("writer_start_time")
    if isinstance(start,(int,float)) and isinstance(old_start,(int,float)) and start>0 and old_start>0:
        if os.name=="nt":
            if start>=100_000_000_000:start/=100
            if old_start>=100_000_000_000:old_start/=100
            if start>1_000_000_000 and old_start>1_000_000_000 and abs(start-old_start)>3:return True
        elif abs(start-old_start)>200:return True
    # Legacy snapshots may only contain a platform timestamp. Compare against
    # the live gateway's creation time, not the snapshot's last update.
    updated=iso(platform.get("updated_at"))
    if updated is not None and isinstance(pid,int) and pid>0:
        try:
            born=psutil.Process(pid).create_time()
            if updated.timestamp()<born-3:return True
        except (psutil.Error,OSError,ValueError,OverflowError):pass
    return False
def platform_summary(rt, name, shared):
    """Expose only platform identifiers, state and machine-readable error codes."""
    raw=rt.get("platforms")
    if not isinstance(raw,dict):return []
    result=[]
    for key,p in raw.items():
        if not isinstance(key,str) or not isinstance(p,dict):continue
        if platform_is_previous_run(rt,p):continue
        if shared:
            prefix=name+":"
            if not key.startswith(prefix):continue
            key=key[len(prefix):]
        elif ":" in key:continue
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,60}",key):continue
        state=p.get("state")
        code=p.get("error_code")
        state=state if isinstance(state,str) and re.fullmatch(r"[a-zA-Z0-9_.-]{1,40}",state) else "unknown"
        code=code if isinstance(code,str) and re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}",code) else ""
        result.append(dict(name=key,state=state,error_code=code,needs_attention=p.get("needs_attention") is True))
    return result
def cron_failed(tasks):
    return any(t["enabled"] and (t["overdue"] or t["last_status"] in ("error","failed","delivery_failed","timeout")) for t in tasks)
def classify(status, tasks, valid, active, platforms, no_runtime=False):
    if status in ("stopped","startup_failed") or cron_failed(tasks):return "error"
    if status=="degraded" or any(p["needs_attention"] or p["state"] in ("fatal","error","failed","degraded") for p in platforms):return "warning"
    if not valid:return "unknown"
    if status=="unknown" and no_runtime and not tasks:return "idle"
    if status!="running":return "unknown"
    if active or any(t["state"]=="running" for t in tasks):return "active"
    return "ok"
def snapshot(root=HOME, proxy_port=0, *, check_gateway=True, check_cron=True,
             check_session=True, check_slack=True):
    root=Path(root)
    dirs=profile_dirs(root)
    default_status, default_rt=gateway(root) if check_gateway else ("disabled", {})
    served=default_rt.get("served_profiles") or []
    if not isinstance(served,(dict,list)): served=[]
    agents=[]
    for name,p in dirs:
        status,rt=gateway(p) if check_gateway else ("disabled", {})
        shared=False
        if name!="default" and status in ("unknown","stopped") and default_status in ("running","degraded") and name in served:
            status="running"; shared=True;rt=default_rt
        tasks,valid=jobs(p) if check_cron else ([], True)
        active=rt.get("active_agents") if not shared else None
        active=active if isinstance(active,int) and active>=0 else None
        if shared: active=None
        if status not in ("running","degraded"): active=None
        platforms=platform_summary(rt,name,shared) if status in ("running","degraded") else []
        if not check_slack:
            platforms=[item for item in platforms if item["name"].lower()!="slack"]
        no_runtime=not check_gateway or not any((p/f).exists() for f in ("gateway.pid","gateway_state.json","gateway/gateway.pid","gateway/gateway_state.json"))
        level=classify(status,tasks,valid,active,platforms,no_runtime and name!="default")
        if not check_gateway:
            level=("error" if cron_failed(tasks) else "warning" if not valid else
                   "idle" if not tasks else "active" if any(t["state"]=="running" for t in tasks) else "ok")
        agents.append(dict(name=name,gateway=status,shared=shared,active=active,level=level,cron_readable=valid,jobs=tasks,
                           platforms=platforms,version=safe(rt.get("code_version"),40)))
    try:
        sessions=len(psutil.users()) if check_session else None
    except (OSError,psutil.Error): sessions=None
    return dict(schema=1,version=VERSION,host=socket.gethostname(),checked_at=now(),
                hermes_found=bool(dirs),agents=agents,cron_enabled=check_cron,proxy=health(proxy_port) if proxy_port else "disabled",
                cpu=psutil.cpu_percent(interval=0.1),ram=psutil.virtual_memory().percent,sessions=sessions,console_session=console_status() if check_session else {"state":"disabled"})


class TokenRejected(ValueError):
    """The pinned collector explicitly refused an administrative credential."""


ADMIN_ACTIONS = {"config":"PUT", "diagnostics":"GET", "refresh":"POST",
                 "restart":"POST", "restore":"POST"}

def remote_admin(endpoint, token, fingerprint, action, payload=None):
    if action not in ADMIN_ACTIONS:
        raise ValueError("Unsupported operation")
    return _remote_request(endpoint, token, fingerprint, action=action, payload=payload)

def _remote_request(endpoint, token, fingerprint, updating=False, action=None, payload=None):
    u=urlsplit(endpoint)
    if u.scheme!="https" or not u.hostname or u.username or u.password or u.path not in ("","/") or u.query or u.fragment:
        raise ValueError("HTTPS host:port required")
    pin=fingerprint.replace(":","").strip().lower()
    if len(pin)!=64 or any(c not in "0123456789abcdef" for c in pin): raise ValueError("Invalid TLS fingerprint")
    if not token: raise ValueError("Token required")
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname=False
    ctx.verify_mode=ssl.CERT_NONE
    c=http.client.HTTPSConnection(u.hostname,u.port or 443,context=ctx,timeout=5)
    try:
        c.connect()
        actual=hashlib.sha256(c.sock.getpeercert(binary_form=True)).hexdigest()
        if not hmac.compare_digest(actual,pin): raise ValueError("TLS fingerprint mismatch")
        method, path = ("POST", "/v1/update") if updating else ("GET", "/v1/status")
        if action:
            method, path = ADMIN_ACTIONS[action], "/v1/admin/"+action
            c.sock.settimeout(15)
        headers={"Authorization":"Bearer "+token}
        body=None
        if payload is not None:
            body=json.dumps(payload).encode()
            headers["Content-Type"]="application/json"
        c.request(method,path,body=body,headers=headers)
        response=c.getresponse()
        if response.status!=(202 if updating or action=="restart" else 200):
            if response.status == 401 and (action or updating):
                raise TokenRejected("Token d’administration refusé.")
            if action:
                errors={400:"Requête invalide.",
                        403:"Administration désactivée.", 404:"Fonction indisponible sur ce collecteur.",
                        409:"Configuration modifiée ou maintenance en cours. Recharge les données.",
                        422:"Vérifie le dossier Hermes et les paramètres.",
                        503:"Opération impossible. Vérifie le journal et la tâche Windows."}
                raise ValueError(errors.get(response.status, "Erreur HTTP "+str(response.status)))
            raise ValueError("Collector HTTP "+str(response.status))
        raw=response.read(2_000_001)
        if len(raw)>2_000_000: raise ValueError("Response too large")
        data=json.loads(raw)
        if action:
            if not isinstance(data,dict) or data.get("admin_schema")!=1:
                raise ValueError("Réponse d’administration incompatible.")
            return data
        if updating:
            if data.get("accepted") is not True:raise ValueError("Update not accepted")
            return data
        if data.get("schema")!=1 or not isinstance(data.get("agents"),list): raise ValueError("Unsupported collector schema")
        stamp=iso(data.get("checked_at"))
        if not stamp or abs((datetime.now(timezone.utc)-stamp).total_seconds())>120: raise ValueError("Stale snapshot / clock mismatch")
        return data
    finally: c.close()

def remote(endpoint, token, fingerprint):
    return _remote_request(endpoint,token,fingerprint)
def remote_update(endpoint, token, fingerprint):
    return _remote_request(endpoint,token,fingerprint,updating=True)
