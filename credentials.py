"""Protect persisted bearer tokens under the current Windows user, never machine-wide."""
import base64
import hashlib
import json
from pathlib import Path
import tempfile
import ctypes as c
import os

PREFIX = "dpapi:v1:"


class Blob(c.Structure):
    _fields_ = [("size", c.c_uint32), ("data", c.c_void_p)]


def _transform(raw, decrypt):
    if os.name != "nt":
        raise OSError("Windows DPAPI required")
    crypt = c.WinDLL("crypt32", use_last_error=True)
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes = [c.POINTER(Blob), c.c_void_p, c.c_void_p, c.c_void_p,
                   c.c_void_p, c.c_uint32, c.POINTER(Blob)]
    fn.restype = c.c_int
    free = c.WinDLL("kernel32").LocalFree
    free.argtypes = [c.c_void_p]
    free.restype = c.c_void_p
    buf = c.create_string_buffer(raw)
    source = Blob(len(raw), c.addressof(buf))
    result = Blob()
    # CRYPTPROTECT_UI_FORBIDDEN. No interactive prompts in scheduled tasks.
    if not fn(c.byref(source), None, None, None, None, 1, c.byref(result)):
        raise c.WinError(c.get_last_error())
    try:
        return c.string_at(result.data, result.size)
    finally:
        free(result.data)


def protect(value):
    if not value:
        return value
    return PREFIX + base64.b64encode(_transform(value.encode(), False)).decode("ascii")


def reveal(value):
    if not value or not value.startswith(PREFIX):
        return value  # pre-0.5.4
    return _transform(base64.b64decode(value[len(PREFIX):], validate=True), True).decode()


def protect_config(cfg):
    result = dict(cfg)
    for key in ("token", "update_token"):
        if result.get(key) and not result[key].startswith(PREFIX):
            result[key] = protect(result[key])
    return result


class AdminTokens:
    """Widget-only cache. Only successful interactive authentication populates it."""

    def __init__(self, directory):
        self.directory = directory
        self.session = {}

    @staticmethod
    def key(host):
        pin = host["pin"].strip().lower().replace(":", "")
        identity = json.dumps([host["name"], host["url"], pin], separators=(",", ":"))
        return hashlib.sha256(identity.encode()).hexdigest()

    def path(self, host):
        return self.directory / (self.key(host) + ".dpapi")

    def contains(self, host):
        return self.key(host) in self.session or self.path(host).is_file()

    def lookup(self, host):
        key = self.key(host)
        if key in self.session:
            return self.session[key]
        try:
            sealed = self.path(host).read_text(encoding="ascii")
            if not sealed.startswith(PREFIX):
                return None
            # Verify the identity inside DPAPI as well as in the filename.
            data = json.loads(reveal(sealed))
            if (isinstance(data, dict) and data.get("collector") == key
                    and isinstance(data.get("token"), str) and data["token"]):
                return data["token"]
        except (OSError, ValueError):
            pass
        return None

    def remember(self, host, token, persist):
        key = self.key(host)
        if not persist:
            self.forget(host)
            self.session[key] = token
            return
        try:
            sealed = protect(json.dumps({"collector": key, "token": token}))
            path = self.path(host)
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", dir=path.parent,
                                             delete=False) as output:
                tmp = Path(output.name)
                output.write(sealed)
            try:
                os.replace(tmp, path)
            finally:
                tmp.unlink(missing_ok=True)
            self.session.pop(key, None)
        except (OSError, ValueError):
            self.session[key] = token
            raise

    def forget(self, host):
        self.session.pop(self.key(host), None)
        self.path(host).unlink(missing_ok=True)
