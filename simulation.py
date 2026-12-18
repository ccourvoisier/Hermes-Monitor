"""One desktop-only exercise. Synthetic samples never enter the live collection."""
import hashlib
import math
import time

from credentials import PREFIX
from slack_alerts import EVENTS, SlackAlerts, message, observations

SCENARIOS = {
    "offline": "Collecteur inaccessible",
    "console": "Session Windows verrouillée",
    "gateway": "Gateway arrêté",
    "degraded": "Gateway dégradé",
    "proxy": "Proxy COSMA indisponible",
    "cron": "Tâche Hermes en échec",
    "internet": "Accès Internet en échec",
    "dns": "Résolution DNS en échec",
}


def machines(cfg):
    return [h["name"] for h in cfg["hosts"]] + (["LOCAL"] if cfg.get("local") else [])


def title(host, event):
    if host == "LOCAL" and event == "offline":
        return "Collecte locale impossible"
    return SCENARIOS[event]


def sample(host, event, failed):
    """Provide just the evidence needed by the normal classifier for this exercise."""
    data = {"hermes_found": True}
    record = {"data": data}
    if event == "offline" and failed:
        record = {"error": "Simulation"}
    elif event == "console":
        data["console_session"] = {"state": "locked" if failed else "ready"}
    elif event in ("proxy", "dns", "internet"):
        data[event] = "error" if failed else "ok"
    elif event in ("gateway", "degraded"):
        status = "stopped" if event == "gateway" else "degraded"
        data["agents"] = [{"gateway": status if failed else "running"}]
    elif event == "cron":
        job = dict(enabled=True, overdue=False, last_status="error" if failed else "ok")
        data["agents"] = [dict(cron_readable=True, jobs=[job])]
    return {host: record}


def slack_block(cfg, journal, host, event, seconds):
    opts = cfg.get("slack", {})
    if not opts.get("enabled") or not opts.get("hook", "").startswith(PREFIX):
        return "Active l’envoi dans Paramètres → Notifications Slack."
    if host not in opts.get("hosts", []):
        return "Sélectionne cette machine dans Notifications Slack."
    if event not in opts.get("events", []):
        return f"Coche « {EVENTS[event][0]} » dans Notifications Slack."
    if journal.muted(host):
        return "La maintenance suspend les notifications de cette machine."
    if seconds <= opts.get("delay", 60):
        return f"Choisis une durée supérieure au délai Slack de {opts.get('delay', 60)} s."
    return ""


class Simulation:
    """The monitor owns the timer so closing a window does not lose the recovery."""
    def __init__(self, journal, notify):
        self.journal = journal
        self.notify = notify
        self.host = self.event = None
        self.active = self.running = False
        self.log = []
        self.sender = None
        self.failure = ""
        self.windows = False

    def note(self, text):
        self.log.append((time.strftime("%H:%M:%S"), text))

    @property
    def remaining(self):
        return max(0, math.ceil(self.deadline - time.monotonic())) if self.active else 0

    def start(self, cfg, host, event, seconds, slack=False, windows=False):
        if self.running:
            raise ValueError("Un test est déjà en cours.")
        if host not in machines(cfg) or event not in SCENARIOS or not 10 <= seconds <= 7200:
            raise ValueError("Vérifie la machine, le scénario et la durée du test.")
        if slack:
            reason = slack_block(cfg, self.journal, host, event, seconds)
            if reason:
                raise ValueError(reason)
        self.host, self.event, self.seconds = host, event, seconds
        self.log = []
        self.failure = ""
        self.windows = windows and cfg.get("notifications", False) and not self.journal.muted(host)
        self.active = self.running = True
        self.deadline = time.monotonic() + seconds
        self.sender = SlackAlerts(None) if slack else None
        self.detect = dict(hosts=[dict(name=host, require_console=True)] if host != "LOCAL" else [],
                           local=host == "LOCAL", require_local_console=True)
        if slack:
            opts = cfg["slack"]
            self.delay = opts.get("delay", 60)
            self.recovery = opts.get("recovery", True)
            self.sender.configure(opts)
        self.transition(cfg, True)
        if slack and self.delay:
            self.note(f"Alerte Slack prévue après {self.delay} s")
        self.tick(cfg)

    def transition(self, cfg, failed):
        self.active = failed
        self.records = sample(self.host, self.event, failed)
        signal = next(s for s in observations(self.records, self.detect) if s[1] == self.event)
        self.description = message(*signal)
        self.note(self.description)
        if (self.windows and cfg.get("notifications") and not self.journal.muted(self.host)
                and self.host in machines(cfg)):
            self.notify("[TEST] Hermes Monitor", self.description)

    def stop(self, cfg):
        if self.active:
            self.transition(cfg, False)
            self.tick(cfg)

    def tick(self, cfg):
        if not self.running:
            return
        if self.active and not self.remaining:
            self.transition(cfg, False)
        sender = self.sender
        if sender is not None:
            if sender.finish():
                kind = self.sending
                self.journal.delivered([(self.host, self.event, "[TEST] " + kind)], not sender.error)
                if sender.error:
                    self.failure = sender.error
                    self.note(f"{kind} · {self.failure}")
                    self.sender = None  # No retries or reminders for test messages.
                else:
                    self.note(f"{kind} · Slack a accepté le message")
                    if kind == "Résolution":
                        self.sender = None
            if self.sender is not None and not sender.inflight:
                self.dispatch(cfg)
        if not self.active and (self.sender is None or not (sender.inflight or sender.sent)):
            self.running = False
            self.sender = None

    def dispatch(self, cfg):
        sender = self.sender
        opts = cfg.get("slack", {})
        # Never switch destinations, resume after a mute or expand the original consent.
        if (self.host not in machines(cfg)
                or slack_block(cfg, self.journal, self.host, self.event, self.seconds)
                or hashlib.sha256(opts["hook"].encode()).hexdigest() != sender.destination):
            self.failure = "Envois interrompus après un changement de réglages ou de maintenance."
            self.note(self.failure)
            self.sender = None
            return
        if not self.active:
            if not sender.sent:
                self.note("Fin avant l’alerte · aucun envoi")
                self.sender = None
                return
            if not (self.recovery and opts.get("recovery", True)):
                self.note("Notification de résolution désactivée")
                self.sender = None
                return
        if self.active and sender.sent:
            return
        # Narrow the scope even if the user's live settings subscribe to other events.
        options = dict(opts, events=[self.event], hosts=[self.host], delay=self.delay, reminder=0)
        sender.observe(self.records, dict(self.detect, slack=options))
        if sender.inflight:
            self.sending = "Alerte" if self.active else "Résolution"
            self.note(self.sending + " · envoi vers Slack…")
