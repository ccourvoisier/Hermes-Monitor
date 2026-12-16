"""Protect persisted bearer tokens under the current Windows user, never machine-wide."""
import base64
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
