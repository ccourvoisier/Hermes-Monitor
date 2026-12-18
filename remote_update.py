"""Fixed-purpose maintenance. The service worker exits for a clean SCM-managed restart."""
import os, sys, subprocess, time, contextlib
from pathlib import Path
from core import DATA, read, write, now, iso
from datetime import datetime, timezone
from version import VERSION

STATUS=DATA/"collector-update.json"
LOG=DATA/"collector-update.log"
TASK="HermesMonitorCollectorUpdate"
COLLECTOR="HermesMonitorCollector"
ROOT=Path(__file__).resolve().parent
def update_status():
    data=read(STATUS,{}) or {}
    state=data.get("state","idle")
    if state not in ("idle","queued","running","success","failed"):state="idle"
    stamp=iso(data.get("updated_at"))
    if state in ("queued","running") and (not stamp or (datetime.now(timezone.utc)-stamp).total_seconds()>1800):
        state="failed"
    return dict(state=state,updated_at=data.get("updated_at"),version=data.get("version"),
                action="restart" if data.get("action")=="restart" else "update")
def set_status(state,version=None,action="update"):
    write(STATUS,dict(state=state,updated_at=now(),version=version,action=action))
def scheduled(*args,timeout=30):
    # All callers use fixed task names/actions; no network-supplied arguments.
    exe=Path(os.environ.get("SystemRoot",r"C:\Windows"))/"System32"/"schtasks.exe"
    return subprocess.run([str(exe),*args],check=True,capture_output=True,timeout=timeout,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
def request_update(action="update"):
    if action not in ("update","restart"):raise ValueError("Invalid maintenance action")
    if update_status()["state"] in ("queued","running"):return False
    set_status("queued",VERSION,action)
    if os.environ.get("HERMES_MONITOR_WORKER") == "VM":
        return True
    try:scheduled("/Run","/TN",TASK)
    except Exception:
        set_status("failed",VERSION,action);raise
    return True
def restart_collector():
    # Executed by the existing independent maintenance task. No Git or pip.
    time.sleep(2)  # let the collector finish its HTTPS response
    ok=False
    try:
        scheduled("/End","/TN",COLLECTOR)
        time.sleep(2)
        ok=True
    except Exception:
        pass
    finally:
        try:scheduled("/Run","/TN",COLLECTOR)
        except Exception:ok=False
        set_status("success" if ok else "failed",VERSION,"restart")
    return 0 if ok else 1

def run(supervised=False):
    # Ignore manual invocations without an accepted local request.
    job=update_status()
    if job["state"]!="queued":return 1
    action=job["action"]
    set_status("running",VERSION,action)
    if action=="restart":
        if supervised:
            set_status("success",VERSION,action)
            return 0
        return restart_collector()
    ok=False
    DATA.mkdir(parents=True,exist_ok=True)
    try:
        with LOG.open("w",encoding="utf-8") as log,contextlib.redirect_stdout(log),contextlib.redirect_stderr(log):
            from updater import validate_repo, git, check_update
            validate_repo()
            if git("status","--porcelain"):raise RuntimeError("Local changes: update refused")
            target=check_update()
            if target:
                if not supervised:
                    scheduled("/End","/TN",COLLECTOR)
                    time.sleep(2)
                git("merge","--ff-only",target[1],timeout=60)
                subprocess.run([sys.executable,"-m","pip","install","-r",str(ROOT/"requirements.txt")],
                    cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=900)
                subprocess.run([sys.executable,"-m","compileall","-q","collector.py","core.py","remote_update.py","administration.py","connectivity.py","credentials.py","worker.py","windows_session.py"],
                    cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=60)
            ok=True
    except Exception as e:
        with LOG.open("a",encoding="utf-8") as log:log.write("\nUpdate failed: "+type(e).__name__+"\n")
    finally:
        if not supervised:
            try:scheduled("/Run","/TN",COLLECTOR)
            except Exception:ok=False
        set_status("success" if ok else "failed")
    return 0 if ok else 1
if __name__=="__main__":raise SystemExit(run())
