"""Shared probes and desktop service. No Qt or interactive logon required."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time
import uuid

import connectivity
from core import DATA, HOME, read, write, snapshot, remote
from credentials import reveal
from incidents import IncidentStore
from slack_alerts import SlackAlerts
from version import VERSION

DEFAULT=dict(mode="hyper",position="+40+40",mini_width=150,mini_height=24,mini_font=11,opacity=1.0,
             always_on_top=True,interval=30,local=True,home=str(HOME),proxy_port=0,hosts=[],notifications=True,
             check_internet=False,check_dns=False,hover=True,collapse=True,auto_dock=True,dock_fraction=.75,dock_screen="",require_local_console=False,local_console_notify=True)


def fetch_all(cfg):
    calls={}
    def local_snapshot():
        result=snapshot(Path(cfg["home"]),cfg["proxy_port"])
        result.update(connectivity.probe(cfg.get("check_internet"),cfg.get("check_dns")))
        return result
    if cfg["local"]: calls["LOCAL"]=local_snapshot
    for h in cfg["hosts"]:
        calls[h["name"]]=lambda h=h:remote(h["url"],reveal(h["token"]),h["pin"])
    result={}
    if calls:
        with ThreadPoolExecutor(max_workers=min(8,len(calls))) as pool:
            futures={k:pool.submit(v) for k,v in calls.items()}
            for name,f in futures.items():
                try: result[name]={"data":f.result()}
                except Exception as e:result[name]={"error":type(e).__name__}
    return result


def stamp(path):
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


class Engine:
    """Only the worker evaluates real incidents and posts automatic Slack alerts."""
    def __init__(self, base):
        self.base = base
        self.journal = IncidentStore(base / "incidents.sqlite3")
        self.slack = SlackAlerts(base / "slack-delivery.json", self.journal)
        self.status = base / "pc-status.json"
        self.last = None
        self.sampled = 0
        self.records = {}
        self.sequence = ""
        self.next_poll = self.next_beat = 0

    def publish(self):
        write(self.status, dict(version=VERSION, sequence=self.sequence, sampled=self.sampled,
              records=self.records, error=self.slack.error or self.journal.error))
        self.next_beat = time.monotonic() + 5

    def cycle(self):
        if self.slack.finish():
            self.publish()
        changed = (stamp(self.base / "settings.json"), stamp(self.base / "refresh.request"))
        if changed != self.last or time.monotonic() >= self.next_poll:
            saved = read(self.base / "settings.json")
            if not isinstance(saved, dict):
                raise ValueError("settings.json")
            cfg = {**DEFAULT, **saved}
            records = fetch_all(cfg)
            # Do not deliver a sample taken while configuration was being replaced.
            if stamp(self.base / "settings.json") != changed[0]:
                return
            self.journal.reload()
            self.journal.observe(records, cfg)
            self.slack.observe(records, cfg)
            self.records, self.last = records, changed
            self.sequence, self.sampled = uuid.uuid4().hex, time.time()
            self.next_poll = time.monotonic() + max(10, int(cfg["interval"]))
            self.publish()
        elif time.monotonic() >= self.next_beat:
            self.status.touch()
            self.next_beat = time.monotonic() + 5

    def run(self):
        reload_file = self.base / "pc-reload.request"
        generation = stamp(reload_file)
        try:
            while stamp(reload_file) == generation or self.slack.inflight:
                if stamp(reload_file) != generation:
                    self.slack.finish()
                else:
                    self.cycle()
                time.sleep(0.5)
        finally:
            self.journal.db.close()


class ServiceView:
    """UI bridge. A stale service never appears healthy and never starts a second sender."""
    def __init__(self, base):
        self.marker = base / "pc-service.enabled"
        self.path = base / "pc-status.json"
        self.request = base / "refresh.request"
        self.enabled = self.marker.exists()
        self.version = self.sequence = self.error = ""
        self.stale = self.enabled
        self.last_read = self.next_check = 0

    def refresh(self):
        if self.enabled:
            try:
                self.request.touch()
            except OSError:
                pass

    def poll(self):
        if time.monotonic() < self.next_check:
            return None
        self.next_check = time.monotonic() + 1
        self.enabled = self.marker.exists()
        if not self.enabled:
            self.stale = False
            self.last_read = 0
            return None
        modified = stamp(self.path)
        age = time.time() - modified / 1e9
        if not modified or age > 40 or age < -5:
            self.stale = True
            return None
        if modified == self.last_read:
            return None
        state = read(self.path, {})
        if (not isinstance(state,dict) or not state.get("sequence") or not isinstance(state.get("records"),dict)
                or not isinstance(state.get("sampled"), (int, float))
                or not 0 < state["sampled"] <= time.time() + 60):
            self.stale = True
            return None
        self.last_read = modified
        self.version = state.get("version","?")
        self.error = state.get("error","")
        if not self.stale and self.sequence == state["sequence"]:
            return None
        self.stale = False
        self.sequence = state["sequence"]
        return state

    def label(self):
        if not self.enabled:
            return "Supervision par le widget · session Windows requise"
        if self.stale:
            return "Service PC sans réponse · supervision non confirmée"
        return "Service PC v" + self.version + " · actif sans session"
