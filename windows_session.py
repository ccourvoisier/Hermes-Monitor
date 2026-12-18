"""Read-only Windows console checks. No desktop capture, credentials or account names exported."""
import os
import time
import ctypes as c
from ctypes import wintypes as w
import psutil

# WTSINFOEX contains a DWORD level followed by an aligned union.
# Only the stable initial fields of WTSINFOEX_LEVEL1 are needed.
class _Level1Prefix(c.Structure):
    _fields_=[("SessionId",c.c_uint32),("SessionState",c.c_int32),("SessionFlags",c.c_int32)]
class _LevelUnion(c.Union):
    _fields_=[("level1",_Level1Prefix),("_alignment",c.c_int64)]
class _InfoEx(c.Structure):
    _fields_=[("Level",c.c_uint32),("Data",_LevelUnion)]

def evaluate_console(session_id, user, protocol, connection, locked, account_match):
    """Unknown observations stay unknown; never infer an unlocked desktop."""
    if session_id==0xffffffff or user is False:return "no_console"
    if account_match is False:return "wrong_user"
    if protocol is not None and protocol!=0:return "not_console"
    if connection is not None and connection!=0:return "inactive"
    if locked is True:return "locked"
    if user is True and protocol==0 and connection==0 and locked is False and account_match is True:return "ready"
    return "unknown"

def service_console(value, now):
    """Only trust a recent observation from the protected SCM host."""
    raw, _, state = value.partition("|")
    if state not in ("unknown","no_console","wrong_user","not_console","inactive","locked","ready"):
        return "unknown"
    try:
        age = now - (int(raw) / 10_000_000 - 11644473600)
    except (ValueError, OverflowError):
        return "unknown"
    return state if -2 <= age <= 15 else "unknown"


def service_state(role):
    import winreg
    name = "HermesMonitorCollector" if role == "VM" else "HermesMonitor"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\HermesMonitor\\" + name,
                            0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            value = winreg.QueryValueEx(key, "Session")[0]
            return service_console(value, time.time())
    except (OSError, AttributeError):
        return "unknown"


def console_status():
    result={"state":"unknown","session_id":None,"locked":None,"expected_user":None}
    if os.name!="nt":return result
    role = os.environ.get("HERMES_MONITOR_WORKER")
    if role in ("PC","VM"):
        state = service_state(role)
        result.update(state=state, locked={"locked": True, "ready": False}.get(state),
                      expected_user={"wrong_user": False, "ready": True, "locked": True}.get(state))
        return result
    try:
        kernel=c.WinDLL("kernel32",use_last_error=True)
        api=c.WinDLL("wtsapi32",use_last_error=True)
        kernel.WTSGetActiveConsoleSessionId.argtypes=[]
        kernel.WTSGetActiveConsoleSessionId.restype=w.DWORD
        query=api.WTSQuerySessionInformationW
        query.argtypes=[w.HANDLE,w.DWORD,c.c_int,c.POINTER(c.c_void_p),c.POINTER(w.DWORD)]
        query.restype=w.BOOL
        free=api.WTSFreeMemory;free.argtypes=[c.c_void_p];free.restype=None
        sid=int(kernel.WTSGetActiveConsoleSessionId())
        if sid==0xffffffff:
            result["state"]="no_console";return result
        result["session_id"]=sid
        def read_field(kind,decode):
            ptr=c.c_void_p();size=w.DWORD()
            ok=query(None,sid,kind,c.byref(ptr),c.byref(size))
            try:
                if not ok or not ptr.value:return None
                return decode(ptr,size.value)
            finally:
                if ptr.value:free(ptr)
        def number(typ):
            return lambda ptr,n: c.cast(ptr,c.POINTER(typ)).contents.value if n>=c.sizeof(typ) else None
        def string(ptr,n):
            return c.wstring_at(ptr,n//c.sizeof(c.c_wchar)).split("\0",1)[0] if n>=c.sizeof(c.c_wchar) else None
        user=read_field(5,string)   # WTSUserName
        domain=read_field(7,string) # WTSDomainName
        protocol=read_field(16,number(c.c_uint16)) # WTSClientProtocolType
        connection=read_field(8,number(c.c_int32)) # WTSConnectState
        def lock_flag(ptr,n):
            if n<c.sizeof(_InfoEx):return None
            info=c.cast(ptr,c.POINTER(_InfoEx)).contents
            p=info.Data.level1
            if info.Level!=1 or p.SessionId!=sid:return None
            return {0:True,1:False}.get(p.SessionFlags)
        locked=read_field(25,lock_flag) # WTSSessionInfoEx
        match=None
        if user:
            try:
                account=psutil.Process().username()
                expected_domain,sep,expected_user=account.rpartition("\\")
                if not sep:expected_user=account
                match=expected_user.casefold()==user.casefold()
                if match and expected_domain:
                    match=expected_domain.casefold()==domain.casefold() if domain else None
            except (psutil.Error,OSError,AttributeError):pass
        # Reject a snapshot taken during a console session transition.
        if int(kernel.WTSGetActiveConsoleSessionId())!=sid:return result
        result.update(locked=locked,expected_user=match,
            state=evaluate_console(sid,None if user is None else bool(user),protocol,connection,locked,match))
        return result
    except (OSError,ValueError,TypeError,AttributeError,OverflowError):
        return result
