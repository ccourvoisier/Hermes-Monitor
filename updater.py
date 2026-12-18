"""Fast-forward Git updater. Never resets local changes or downloads an EXE."""
import argparse, os, re, subprocess, sys, time
from pathlib import Path
import psutil

ROOT=Path(__file__).resolve().parent
EXPECTED="https://github.com/ccourvoisier/Hermes-Monitor"
def git(*args, timeout=30):
    env=dict(os.environ,GIT_TERMINAL_PROMPT="0",GCM_INTERACTIVE="never")
    p=subprocess.run(["git","-C",str(ROOT),*args],capture_output=True,text=True,encoding="utf-8",errors="replace",
                     timeout=timeout,env=env,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if p.returncode:
        raise RuntimeError("Git: "+(p.stderr.strip() or " ".join(args)))
    return p.stdout.strip()
def validate_repo():
    if Path(git("rev-parse","--show-toplevel")).resolve()!=ROOT:
        raise RuntimeError("Le dossier doit être un clone Git Hermes-Monitor.")
    if git("remote","get-url","origin").rstrip("/").removesuffix(".git").lower()!=EXPECTED.lower():
        raise RuntimeError("Le dépôt origin ne correspond pas au dépôt officiel.")
    if git("branch","--show-current")!="main":
        raise RuntimeError("Les mises à jour nécessitent la branche main.")
def check_update():
    validate_repo()
    head=git("rev-parse","HEAD")
    git("fetch","--no-tags","origin","refs/heads/main:refs/remotes/origin/main",timeout=60)
    target=git("rev-parse","origin/main")
    if target==head:return None
    try:git("merge-base","--is-ancestor",head,target)
    except RuntimeError as e:raise RuntimeError("La branche locale n'est pas en avance rapide. Vérifier Git manuellement.") from e
    raw=git("show",target+":version.py")
    m=re.search(r'^VERSION\s*=\s*["\x27](\d+\.\d+\.\d+(?:\.\d+)?)["\x27]',raw,re.M)
    return ("v"+m.group(1) if m else "main")+" ("+target[:7]+")",target
def install_update():
    validate_repo()
    if git("status","--porcelain"):
        raise RuntimeError("Modifications locales détectées. Committer ou sauvegarder les modifications avant mise à jour.")
    update=check_update()
    if update:
        print("Mise à jour vers",update[0],flush=True)
        git("merge","--ff-only",update[1],timeout=60)
    else:print("Code déjà à jour.",flush=True)
    subprocess.run([sys.executable,"-m","pip","install","-r",str(ROOT/"requirements.txt")],cwd=ROOT,check=True)
    subprocess.run([sys.executable,"-m","compileall","-q","monitor.py","collector.py","core.py","updater.py","admin_dialog.py","connectivity.py","incident_dialog.py","incidents.py","simulation.py","simulation_dialog.py","worker.py","supervision.py","windows_session.py","slack_alerts.py","slack_settings.py","administration.py","credentials.py"],cwd=ROOT,check=True)
    from core import DATA
    if (DATA / "pc-service.enabled").exists():
        (DATA / "pc-reload.request").touch()
    print("Mise à jour terminée.",flush=True)
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--wait-pid",type=int)
    parser.add_argument("--restart",action="store_true")
    args=parser.parse_args()
    try:
        if args.wait_pid:
            try:psutil.Process(args.wait_pid).wait(timeout=30)
            except psutil.NoSuchProcess:pass
        install_update()
        if args.restart:
            python=Path(sys.executable).with_name("pythonw.exe")
            subprocess.Popen([str(python),str(ROOT/"monitor.py")],cwd=ROOT,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    except Exception as e:
        print("ERREUR:",e,flush=True)
        print("Aucun reset Git automatique. Si les dépendances ont échoué, relancer install.bat.",flush=True)
        if args.restart:input("Entrée pour fermer...")
        return 1
    return 0
if __name__=="__main__":raise SystemExit(main())
