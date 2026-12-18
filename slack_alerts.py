"""Opt-in Slack delivery from the desktop. No raw probe text leaves the widget."""
import hashlib
import http.client
import json
import queue
import re
import threading
import time

from core import cron_failed, read, write
from credentials import PREFIX, reveal
from viewmodel import CONSOLE_STATES, console_checks

EVENTS = {
    "offline": ("Collecteur inaccessible", "Collecteur de nouveau accessible"),
    "console": ("Anomalie de la console Windows requise", "Console active et déverrouillée"),
    "gateway": ("Gateway arrêté ou en échec", "Gateway redémarré"),
    "proxy": ("Proxy HTTP indisponible", "Proxy HTTP opérationnel"),
    "cron": ("Tâche Hermes en échec ou en retard", "Aucune tâche active en échec ou en retard"),
    "internet": ("Accès Internet TCP en échec", "Accès Internet TCP rétabli"),
    "dns": ("Résolution DNS en échec", "Résolution DNS rétablie"),
    "degraded": ("Gateway dégradé", "Gateway opérationnel"),
}
DEFAULT_EVENTS = [k for k in EVENTS if k != "degraded"]
TEST_MESSAGE = "Hermes Monitor · Test des notifications Slack réussi."
HOOK = re.compile(r"https://hooks\.slack\.com(/services/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+)")


def post(sealed, text):
    """Return sanitized error and cooldown in seconds. Never follow redirects."""
    try:
        match = HOOK.fullmatch(reveal(sealed)) if sealed.startswith(PREFIX) else None
    except (ValueError, OSError):
        match = None
    if not match:
        return "Webhook illisible. Saisis de nouveau son URL.", 300
    try:
        connection = http.client.HTTPSConnection("hooks.slack.com", timeout=7)
        try:
            body = json.dumps({"text": text, "mrkdwn": False, "unfurl_links": False,
                               "unfurl_media": False}).encode()
            connection.request("POST", match[1], body, {"Content-Type": "application/json"})
            response = connection.getresponse()
            if response.status == 200 and response.read(64).strip() == b"ok":
                return "", 1
            if response.status == 429:
                delay = response.getheader("Retry-After") or ""
                return "Limite Slack atteinte.", max(1, int(delay)) if delay.isdigit() else 60
            return f"Envoi refusé par Slack (HTTP {response.status}).", 300 if response.status < 500 else 60
        finally:
            connection.close()
    except Exception:
        return "Slack inaccessible. Vérifie le réseau du PC.", 60


def observations(records, cfg):
    """One signal per host and check. Missing evidence never proves recovery."""
    checks = console_checks(records, cfg)
    for host, record in records.items():
        data = record.get("data")
        offline = "error" in record
        if not offline and not data:
            continue
        yield host, "offline", offline, "Collecte locale impossible" if host == "LOCAL" else ""
        if offline:
            continue
        for event in ("internet", "dns"):
            if data.get(event) in ("ok", "error"):
                yield host, event, data[event] == "error", ""
        if host in checks:
            state = checks[host]["state"]
            if state not in ("unsupported", "disabled", "unknown"):
                yield host, "console", state != "ready", CONSOLE_STATES[state][1]
        proxy = data.get("proxy")
        if proxy in ("ok", "error", "unreachable"):
            yield host, "proxy", proxy != "ok", ""
        agents = data.get("agents", [])
        states = {a.get("gateway") for a in agents if a.get("level") != "idle"}
        stopped = bool(states & {"stopped", "startup_failed"})
        if stopped or (states and states <= {"running", "degraded"}):
            yield host, "gateway", stopped, ""
        if "degraded" in states or states == {"running"}:
            yield host, "degraded", "degraded" in states, ""
        failed = any(cron_failed(a.get("jobs", [])) for a in agents)
        if failed or (agents and all(a.get("cron_readable") for a in agents)
                      and data.get("cron_enabled", True)):
            yield host, "cron", failed, ""


def key(host, event):
    return hashlib.sha256(json.dumps([host, event]).encode()).hexdigest()


def message(host, event, problem, detail):
    # Only the user-defined alias, never the hostname, account, job name, URL or logs.
    alias = re.sub(r"[^\w -]", "_", host)[:45] if host != "LOCAL" else "PC local"
    label = "Alerte" if problem else "Résolu"
    description = (detail or EVENTS[event][0]) if problem else EVENTS[event][1]
    if host == "LOCAL" and event == "offline" and not problem:
        description = "Collecte locale rétablie"
    return f"{label} · {alias} — {description}"


class SlackAlerts:
    """Track only confirmed deliveries. Keep at most one automatic request in flight."""
    def __init__(self, path, journal=None):
        self.journal = journal
        self.last_sent = {}
        self.path = path
        self.pending = {}
        self.sent = set()
        self.destination = ""
        self.inflight = False
        self.results = queue.Queue()
        self.retry_after = 0
        self.error = ""

    def persist(self):
        if self.path is None:
            return
        try:
            write(self.path, {"destination": self.destination, "sent": sorted(self.sent),
                              "last_sent": {k: self.last_sent[k] for k in self.sent if k in self.last_sent}})
        except OSError:
            self.error = "Historique Slack non enregistré sur ce PC."

    def configure(self, opts):
        sealed = opts.get("hook", "")
        enabled = opts.get("enabled") is True and isinstance(sealed, str) and sealed.startswith(PREFIX)
        dest = hashlib.sha256(sealed.encode()).hexdigest() if enabled else ""
        if dest != self.destination:
            self.destination = dest
            self.pending.clear()
            self.sent.clear()
            self.last_sent.clear()
            self.error = ""
            self.retry_after = 0
            saved = read(self.path, {}) if dest and self.path is not None else {}
            if isinstance(saved, dict) and saved.get("destination") == dest and isinstance(saved.get("sent"), list):
                self.sent.update(k for k in saved["sent"] if isinstance(k, str))
                stamps = saved.get("last_sent", {})
                for k in self.sent:
                    value = stamps.get(k) if isinstance(stamps, dict) else None
                    self.last_sent[k] = value if type(value) is int else int(time.time())
            elif self.path is not None and self.path.exists():
                self.persist()
        allowed = {key(h, e) for h in opts.get("hosts", []) for e in opts.get("events", [])}
        self.pending = {k: t for k, t in self.pending.items() if k in allowed}
        self.last_sent = {k: t for k, t in self.last_sent.items() if k in allowed}
        if self.sent - allowed:
            self.sent.intersection_update(allowed)
            self.persist()

    def finish(self):
        try:
            dest, changes, entries, error, wait = self.results.get_nowait()
        except queue.Empty:
            return False
        self.inflight = False
        if self.journal:
            self.journal.delivered(entries, not error)
        if dest != self.destination:
            return False
        self.error = error
        self.retry_after = time.monotonic() + wait
        if not error:
            for k, problem in changes.items():
                if problem:
                    self.sent.add(k)
                    self.last_sent[k] = int(time.time())
                else:
                    self.sent.discard(k)
                self.pending.pop(k, None)
            self.persist()
        return True

    def observe(self, records, cfg):
        opts = cfg.get("slack", {})
        self.configure(opts)
        if self.journal and self.journal.stopped:
            stopped = {key(*pair) for pair in self.journal.stopped}
            if self.sent.intersection(stopped):
                self.sent.difference_update(stopped)
                self.persist()
        if not self.destination or self.inflight:
            return
        now = time.monotonic()
        changes, lines, pending, entries = {}, [], {}, []
        reminder = opts.get("reminder", 0) * 60
        wall = int(time.time())
        removed = False
        for host, event, problem, detail in observations(records, cfg):
            if host not in opts.get("hosts", []) or event not in opts.get("events", []):
                continue
            k = key(host, event)
            muted = self.journal and self.journal.muted(host)
            if problem and (muted or (self.journal and (host, event) in self.journal.acked)):
                continue
            if problem and k in self.sent:
                if not reminder or wall - self.last_sent.get(k, wall) < reminder:
                    continue
                kind = "Rappel"
            elif problem:
                pending[k] = self.pending.get(k, now)
                if now - pending[k] < opts.get("delay", 60):
                    continue
                kind = "Alerte"
            elif k not in self.sent:
                continue
            elif muted or not opts.get("recovery", True):
                self.sent.discard(k)
                removed = True
                continue
            else:
                kind = "Résolution"
            if len(lines) < 20:
                changes[k] = problem
                entries.append((host, event, kind))
                line = message(host, event, problem, detail)
                if kind == "Rappel":
                    line = line.replace("Alerte", "Rappel", 1)
                lines.append(line)
        self.pending = pending
        if removed:
            self.persist()
        if not changes or now < self.retry_after:
            return
        self.inflight = True
        dest, hook = self.destination, opts["hook"]
        # A memory-only sender is reserved for simulations. No unmarked test messages.
        title = "[TEST] Hermes Monitor" if self.path is None else "Hermes Monitor"
        text = title + "\n" + "\n".join(lines)

        def worker():
            try:
                outcome = post(hook, text)
            except Exception:
                outcome = ("Envoi Slack impossible.", 60)
            self.results.put((dest, changes, entries, *outcome))

        threading.Thread(target=worker, daemon=True).start()
