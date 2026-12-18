"""Non-interactive, least-privilege worker launched by the fixed Windows task."""
import os
import sys
import time

from core import DATA, now, read, write
from credentials import PREFIX, reveal


def validate_profile(role):
    cfg = read(DATA / ("collector.json" if role == "VM" else "settings.json"))
    if not isinstance(cfg, dict):
        raise ValueError("Missing profile")
    if role == "VM":
        values = [cfg.get("token")]
        if cfg.get("update_token"):
            values.append(cfg["update_token"])
    else:
        values = [host.get("token") for host in cfg.get("hosts", [])]
        if cfg.get("slack", {}).get("enabled"):
            values.append(cfg["slack"].get("hook"))
    if not all(isinstance(value, str) and value.startswith(PREFIX) and reveal(value) for value in values):
        raise ValueError("Missing or unreadable DPAPI secret")


def main(role):
    if role not in ("PC", "VM") or os.name != "nt":
        return 2
    os.environ["HERMES_MONITOR_WORKER"] = role
    result = DATA / (role.lower() + "-worker.json")
    phase = "profile"
    try:
        validate_profile(role)
        phase = "startup"
        # SCM may start before the VM network receives its static address.
        if role == "VM":
            from collector import serve
            for attempt in range(12):
                try:
                    return serve()
                except OSError as exc:
                    if getattr(exc, "winerror", None) != 10049 or attempt == 11:
                        raise
                    time.sleep(5)
        else:
            from supervision import Engine
            Engine(DATA).run()
        return 0
    except Exception as exc:
        # Never persist raw exceptions that might contain credentials or URLs.
        write(result, {"at": now(), "phase": phase, "error": type(exc).__name__})
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) == 2 else ""))
