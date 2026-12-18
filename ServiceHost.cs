// Windows PowerShell 5.1 compiles this fixed supervisor into Program Files.
// SCM never runs Python, Git, a shell, or an executable from a user profile.
// Task Scheduler supplies the owner's non-interactive, limited Windows token.
using System;
using System.ServiceProcess;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using Microsoft.Win32;
using System.Security.Principal;

public sealed class HermesHost : ServiceBase
{
    readonly string owner;
    readonly string taskName;
    readonly object gate = new object();
    Timer timer;
    bool stopping;
    int failures;
    DateTime nextStart = DateTime.MinValue;

    public HermesHost(string role, string account)
    {
        if (role != "PC" && role != "VM") throw new ArgumentException("Invalid role");
        ServiceName = role == "PC" ? "HermesMonitor" : "HermesMonitorCollector";
        taskName = ServiceName + "Worker";
        owner = account;
        CanShutdown = true;
        AutoLog = false;
    }

    [DllImport("kernel32.dll")] static extern uint WTSGetActiveConsoleSessionId();
    [DllImport("wtsapi32.dll")] static extern bool WTSQuerySessionInformationW(
        IntPtr server, uint session, int kind, out IntPtr buffer, out int bytes);
    [DllImport("wtsapi32.dll")] static extern void WTSFreeMemory(IntPtr buffer);

    static string Field(uint session, int kind)
    {
        IntPtr p;
        int n;
        if (!WTSQuerySessionInformationW(IntPtr.Zero, session, kind, out p, out n)) return null;
        try {
            if (kind == 5 || kind == 7)
                return n >= 2 ? Marshal.PtrToStringUni(p, n / 2).TrimEnd('\0') : "";
            if (kind == 16 && n >= 2) return Marshal.ReadInt16(p).ToString();
            if (kind == 8 && n >= 4) return Marshal.ReadInt32(p).ToString();
            // WTSINFOEX level 1 on 64-bit Windows. Validate level and session.
            if (kind == 25 && n >= 20 && Marshal.ReadInt32(p) == 1 &&
                    (uint)Marshal.ReadInt32(p, 8) == session) return Marshal.ReadInt32(p, 16).ToString();
            return null;
        } finally { if (p != IntPtr.Zero) WTSFreeMemory(p); }
    }

    public static string ConsoleState(string expected)
    {
        uint session = WTSGetActiveConsoleSessionId();
        if (session == UInt32.MaxValue) return "no_console";
        string user = Field(session, 5);
        if (user == null) return "unknown";
        if (user == "") return "no_console";
        string domain = Field(session, 7);
        string protocol = Field(session, 16);
        string connection = Field(session, 8);
        string flag = Field(session, 25);
        if (WTSGetActiveConsoleSessionId() != session || String.IsNullOrEmpty(domain)) return "unknown";
        if (!String.Equals(domain + "\\" + user, expected, StringComparison.OrdinalIgnoreCase)) return "wrong_user";
        if (protocol != null && protocol != "0") return "not_console";
        if (connection != null && connection != "0") return "inactive";
        if (flag == "0") return "locked";
        return flag == "1" && protocol == "0" && connection == "0" ? "ready" : "unknown";
    }

    void ManageTask(bool stop)
    {
        dynamic scheduler = Activator.CreateInstance(Type.GetTypeFromProgID("Schedule.Service", true));
        scheduler.Connect();
        dynamic task = scheduler.GetFolder(@"\").GetTask(taskName);
        dynamic principal = task.Definition.Principal;
        string user = (string)principal.UserId;
        if (!String.Equals(user, owner, StringComparison.OrdinalIgnoreCase)) {
            string sid = new NTAccount(owner).Translate(typeof(SecurityIdentifier)).Value;
            if (!String.Equals(user, sid, StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("Unexpected task account.");
        }
        if ((int)principal.RunLevel != 0 || (int)principal.LogonType != 1)
            throw new InvalidOperationException("The worker must be a limited password task.");
        if (stop) {
            if ((int)task.State == 4 || (int)task.State == 2) task.Stop(0);
        } else if ((int)task.State == 3 && DateTime.UtcNow >= nextStart) {
            task.Run(null);
            nextStart = DateTime.UtcNow.AddSeconds(10);
        }
    }

    void Tick(object ignored)
    {
        if (!Monitor.TryEnter(gate)) return;
        try {
            if (stopping) return;
            string state = "unknown";
            try { state = ConsoleState(owner); } catch { }
            using (RegistryKey key = Registry.LocalMachine.CreateSubKey(
                    @"SOFTWARE\HermesMonitor\" + ServiceName, RegistryKeyPermissionCheck.ReadWriteSubTree,
                    RegistryOptions.Volatile)) {
                key.SetValue("Session", DateTime.UtcNow.ToFileTimeUtc().ToString() + "|" + state);
            }
            ManageTask(false);
            failures = 0;
        } catch (Exception e) {
            // Avoid flooding the event log while Task Scheduler starts at boot.
            if (failures++ % 60 == 0) {
                try { EventLog.WriteEntry("Worker unavailable: " + e.GetType().Name + " " + e.HResult,
                          System.Diagnostics.EventLogEntryType.Error); } catch { }
            }
        } finally { Monitor.Exit(gate); }
    }

    protected override void OnStart(string[] args)
    {
        timer = new Timer(Tick, null, 0, 3000);
    }
    protected override void OnStop()
    {
        lock (gate) {
            stopping = true;
            timer.Dispose();
            try { ManageTask(true); } catch { }
        }
    }
    protected override void OnShutdown() { OnStop(); }

    public static int Main(string[] args)
    {
        if (args.Length != 2 || !Environment.Is64BitProcess) return 2;
        string account = Encoding.UTF8.GetString(Convert.FromBase64String(args[1]));
        if (args[0] == "Check") {
            Console.WriteLine(ConsoleState(account));
            return 0;
        }
        ServiceBase.Run(new HermesHost(args[0], account));
        return 0;
    }
}
