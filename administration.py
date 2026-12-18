"""Collector-side administration. All operations and exported fields are explicit."""
import os
from pathlib import Path
import secrets
import socket
import threading
import time

import psutil
import connectivity

from core import now, read, snapshot, write
from remote_update import request_update, update_status
from version import VERSION

DEFAULTS = dict(interval=20, check_gateway=True, check_cron=True, check_session=True,
                require_console=False, check_slack=True, check_internet=False, check_dns=False, log_level="INFO")
LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
ACTIONS = ("diagnostics", "config", "restore", "refresh", "update", "restart")
CAPABILITIES = ("diagnostics", "config", "restore", "refresh", "restart")


class RequestError(Exception):
    def __init__(self, status):
        self.status = status


def validate(settings, current, restoring=False):
    if not isinstance(settings, dict) or settings.keys() != current.keys():
        raise RequestError(400)
    if any(type(value) is not type(current[key]) for key, value in settings.items()):
        raise RequestError(422)
    if (not 10 <= settings["interval"] <= 90 or settings["log_level"] not in LEVELS
            or settings["require_console"] and not settings["check_session"]):
        raise RequestError(422)
    home = settings["home"]
    if home == current["home"] or restoring:
        return
    path = Path(home)
    # Reject remote shares, devices, traversal and junctions before probing a new location.
    if (not 0 < len(home) <= 512 or any(ord(ch) < 32 for ch in home)
            or not path.is_absolute() or ".." in path.parts
            or (os.name == "nt" and (len(path.drive) != 2 or ":" in home[2:]))):
        raise RequestError(422)
    try:
        relative = path.relative_to(Path.home())
        parent = Path.home()
        for part in relative.parts:
            if part.endswith((" ", ".")):
                raise RequestError(422)
            parent /= part
            if getattr(parent.lstat(), "st_file_attributes", 0) & 0x400 or parent.is_symlink():
                raise RequestError(422)
        if not relative.parts or not path.is_dir() or not any(
                (path / f).exists() for f in ("config.yaml", "profiles", "cron", "gateway.pid",
                                              "gateway_state.json", "gateway/gateway_state.json")):
            raise RequestError(422)
    except (OSError, ValueError):
        raise RequestError(422) from None


class Collector:
    def __init__(self, config, stored):
        self.config = config
        self.stored = stored  # includes sealed credentials, never serialized to the client
        self.settings = {key: stored.get(key, default) for key, default in DEFAULTS.items()}
        self.settings.update(home=stored["home"], check_proxy=stored.get("check_proxy",
                             bool(stored.get("proxy_port"))))
        self.revision = stored.get("revision") or secrets.token_hex(16)
        self.port = stored.get("proxy_port") or 8000
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.cache = {}
        self.generation = 0
        self.started = time.monotonic()
        self.instance = secrets.token_hex(16)
        self.journal = config.with_name("collector-events.json")
        self.events = read(self.journal, [])
        # Discard unknown fields from local history before exposing it over HTTPS.
        self.events = [e for e in self.events[-200:] if isinstance(e, dict)
                       and set(e) == {"at", "action", "level", "peer", "status"}
                       and e["action"] in (*ACTIONS, "start", "poll") and e["level"] in LEVELS
                       and isinstance(e["peer"], str) and isinstance(e["at"], str)
                       and type(e["status"]) is int] if isinstance(self.events, list) else []
        self.log_ok = True
        self.record("start")

    def record(self, action, level="INFO", peer="", status=200):
        # Audit operations irrespective of the selected probe verbosity.
        if action == "poll" and LEVELS.index(level) < LEVELS.index(self.settings["log_level"]):
            return
        self.events = self.events[-199:] + [dict(at=now(), action=action, level=level,
                                                 peer=peer, status=status)]
        try:
            write(self.journal, self.events)
            self.log_ok = True
        except OSError:
            self.log_ok = False

    def probe(self, settings):
        result = snapshot(Path(settings["home"]), self.port if settings["check_proxy"] else 0,
                        check_gateway=settings["check_gateway"], check_cron=settings["check_cron"],
                        check_slack=settings["check_slack"], check_session=settings["check_session"])
        result.update(connectivity.probe(settings["check_internet"], settings["check_dns"]))
        return result

    def poll(self):
        while True:
            with self.lock:
                settings, generation = self.settings, self.generation
                self.wake.clear()
            try:
                value = self.probe(settings)
            except Exception:
                value = {}
            with self.lock:
                if generation != self.generation:
                    continue
                self.cache = value
                if not value:
                    self.record("poll", "ERROR", status=503)
                elif (value.get("proxy") in ("error", "unreachable") or not value.get("hermes_found")
                      or value.get("internet") == "error" or value.get("dns") == "error"):
                    self.record("poll", "WARNING")
                else:
                    self.record("poll", "DEBUG")
            self.wake.wait(settings["interval"])

    def status(self, enabled):
        with self.lock:
            if not self.cache:
                raise RequestError(503)
            return dict(self.cache, service_mode=os.environ.get("HERMES_MONITOR_WORKER")=="VM",
                        remote_update_enabled=enabled, remote_update=update_status(),
                        require_console=self.settings["require_console"],
                        admin_capabilities=list(CAPABILITIES) if enabled else [])

    def apply(self, action, body):
        keys = {"revision", "settings"} if action == "config" else {"revision"}
        if not isinstance(body, dict) or body.keys() != keys:
            raise RequestError(400)
        if body["revision"] != self.revision or read(self.config) != self.stored:
            raise RequestError(409)
        proposed = body.get("settings", self.stored.get("previous_settings"))
        if proposed is None:
            raise RequestError(409)
        # Legacy widgets and 0.5.5 backups lack these two optional settings.
        if isinstance(proposed, dict):
            proposed = dict(proposed)
            for field in ("check_dns", "check_internet"):
                proposed.setdefault(field, False if action == "restore" else self.settings[field])
        validate(proposed, self.settings, restoring=action == "restore")
        # Probe before committing. A failed trial or atomic replace leaves the old file and cache intact.
        trial = self.probe(proposed)
        if not trial or (proposed["home"] != self.settings["home"] and not trial["hermes_found"]):
            raise RequestError(422)
        new = dict(self.stored, **proposed, previous_settings=self.settings,
                   revision=secrets.token_hex(16))
        write(self.config, new)
        self.settings, self.stored, self.revision = proposed, new, new["revision"]
        self.generation += 1
        self.cache = trial
        self.wake.set()

    def diagnostics(self):
        try:
            account = psutil.Process().username()
        except (psutil.Error, OSError):
            account = "?"
        return dict(admin_schema=1, service_mode=os.environ.get("HERMES_MONITOR_WORKER")=="VM", instance=self.instance, host=socket.gethostname(), version=VERSION, account=account,
                    revision=self.revision, settings=self.settings, proxy_port=self.port,
                    uptime=int(time.monotonic()-self.started), checked_at=self.cache.get("checked_at"),
                    internet=self.cache.get("internet"), dns=self.cache.get("dns"),
                    proxy=self.cache.get("proxy"), session=self.cache.get("console_session", {}).get("state"),
                    profiles=len(self.cache.get("agents", [])), update=update_status()["state"],
                    can_restore=bool(self.stored.get("previous_settings")), log_ok=self.log_ok,
                    events=self.events[-50:])

    def execute(self, action, body, peer):
        with self.lock:
            try:
                if action not in ACTIONS:
                    raise RequestError(404)
                if action != "diagnostics" and update_status()["state"] in ("queued", "running"):
                    raise RequestError(409)
                if action in ("config", "restore"):
                    self.apply(action, body)
                elif body is not None:
                    raise RequestError(400)
                elif action == "refresh":
                    self.cache = self.probe(self.settings)
                    self.generation += 1
                elif action in ("restart", "update"):
                    if not request_update(action):
                        raise RequestError(409)
            except RequestError as exc:
                self.record(action, "WARNING", peer, exc.status)
                raise
            except Exception:
                self.record(action, "ERROR", peer, 503)
                raise RequestError(503) from None
            if action in ("restart", "update"):
                self.record(action, "INFO", peer, 202)
                return 202, {"accepted": True, "admin_schema": 1}
            if action != "diagnostics":
                self.record(action, peer=peer)
            return 200, self.diagnostics()
