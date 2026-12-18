"""Fixed, optional probes. No request URLs or commands from the network."""
import socket
import threading
import time

# Keep at most one outstanding resolver worker if a system resolver stalls.
_dns_lock = threading.Lock()


def resolve():
    for name in ("github.com", "slack.com"):
        try:
            if socket.getaddrinfo(name, 443, type=socket.SOCK_STREAM):
                return True
        except OSError:
            pass
    return False


def probe(internet=False, dns=False):
    if not internet and not dns:
        return {}
    result = {}
    deadline = time.monotonic() + 3
    resolved = threading.Event()
    worker = None
    if dns:
        def lookup():
            try:
                if resolve():
                    resolved.set()
            finally:
                _dns_lock.release()
        if _dns_lock.acquire(blocking=False):
            worker = threading.Thread(target=lookup, daemon=True)
            worker.start()
    if internet:
        result["internet"] = "error"
        for address in ("1.1.1.1", "1.0.0.1"):
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as conn:
                    conn.settimeout(1.25)
                    conn.connect((address, 443))
                    result["internet"] = "ok"
                    break
            except OSError:
                continue
    if dns:
        if worker:
            worker.join(max(0, deadline - time.monotonic()))
        result["dns"] = "ok" if resolved.is_set() else "error"
    return result


def summary(data):
    labels = {"internet": "Internet (TCP)", "dns": "DNS"}
    return "  ·  ".join(f"{name} {'OK' if data[k]=='ok' else 'en échec'}"
                        for k, name in labels.items() if data.get(k) in ("ok", "error"))
