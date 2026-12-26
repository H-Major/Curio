// Compiled in memory by the inbox, Authenticode-verified Windows PowerShell host.
// Only standard handles cross the boundary. A suspended child cannot execute
// until its token and AppContainer SID have been checked and its job assigned.
using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;

public static class CurioContainer {
    public static int Main() { return Run(); }
    [StructLayout(LayoutKind.Sequential)]
    struct Startup {
        public int size;
        public IntPtr reserved, desktop, title;
        public uint x, y, cx, cy, cols, rows, fill, flags;
        public ushort show, cb;
        public IntPtr data, stdin, stdout, stderr, attributes;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct Child { public IntPtr process, thread; public uint pid, tid; }
    [StructLayout(LayoutKind.Sequential)]
    struct SidAttributes { public IntPtr sid; public uint attributes; }
    [StructLayout(LayoutKind.Sequential)]
    struct Capabilities { public IntPtr sid, list; public uint count, reserved; }
    [StructLayout(LayoutKind.Sequential)]
    struct JobLimits {
        public long perProcess, perJob;
        public uint flags;
        public UIntPtr min, max;
        public uint active;
        public UIntPtr affinity;
        public uint priority, scheduling;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 6)] public ulong[] counters;
        public UIntPtr processMemory, jobMemory, processPeak, jobPeak;
    }
    [DllImport("userenv.dll", CharSet=CharSet.Unicode)]
    static extern int DeriveAppContainerSidFromAppContainerName(string name, out IntPtr sid);
    [DllImport("userenv.dll", CharSet=CharSet.Unicode)]
    static extern int CreateAppContainerProfile(string name, string display, string description, IntPtr caps, int count, out IntPtr sid);
    [DllImport("userenv.dll", CharSet=CharSet.Unicode)]
    static extern int DeleteAppContainerProfile(string name);
    [DllImport("kernel32.dll")] static extern IntPtr GetStdHandle(int which);
    [DllImport("kernel32.dll")] static extern bool SetHandleInformation(IntPtr handle, uint mask, uint flags);
    [DllImport("kernel32.dll")] static extern bool InitializeProcThreadAttributeList(IntPtr list, int count, int flags, ref IntPtr size);
    [DllImport("kernel32.dll")] static extern bool UpdateProcThreadAttribute(IntPtr list, int flags, IntPtr attr, IntPtr value, IntPtr size, IntPtr previous, IntPtr result);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern bool CreateProcess(string app, StringBuilder cmd, IntPtr pa, IntPtr ta, bool inherit, uint flags, IntPtr env, string cwd, ref Startup startup, out Child child);
    [DllImport("advapi32.dll")] static extern bool OpenProcessToken(IntPtr process, int access, out IntPtr token);
    [DllImport("advapi32.dll")] static extern bool GetTokenInformation(IntPtr token, int field, IntPtr buffer, int size, out int length);
    [DllImport("advapi32.dll")] static extern bool EqualSid(IntPtr a, IntPtr b);
    [DllImport("kernel32.dll")] static extern IntPtr CreateJobObject(IntPtr security, string name);
    [DllImport("kernel32.dll")] static extern bool SetInformationJobObject(IntPtr job, int kind, ref JobLimits value, int size);
    [DllImport("kernel32.dll")] static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
    [DllImport("kernel32.dll")] static extern uint ResumeThread(IntPtr thread);
    [DllImport("kernel32.dll")] static extern uint WaitForSingleObject(IntPtr process, uint timeout);
    [DllImport("kernel32.dll")] static extern bool GetExitCodeProcess(IntPtr process, out int result);
    [DllImport("kernel32.dll")] static extern bool TerminateProcess(IntPtr process, int status);

    static void Check(bool value) {
        if (!value) throw new InvalidOperationException();
    }
    static IntPtr Native(object value) {
        IntPtr p = Marshal.AllocHGlobal(Marshal.SizeOf(value));
        Marshal.StructureToPtr(value, p, false);
        return p;
    }
    static void Signal(string text) {
        var bytes = Encoding.ASCII.GetBytes(text + "\n");
        var output = Console.OpenStandardOutput();
        output.Write(bytes, 0, bytes.Length);
        output.Flush();
    }
    static void Grant(string path, string sid, string rights) {
        // Only app-created paths, never the selected executable or its parent.
        string command = Path.Combine(Environment.SystemDirectory, "icacls.exe");
        Check(path.IndexOf('"') == -1 && (File.GetAttributes(path) & FileAttributes.ReparsePoint) == 0);
        var info = new ProcessStartInfo(command, "\"" + path + "\" /grant:r *" + sid + ":" + rights + " /Q");
        info.UseShellExecute = false;
        info.CreateNoWindow = true;
        info.RedirectStandardOutput = info.RedirectStandardError = true;
        using (var p = Process.Start(info)) {
            p.WaitForExit();
            Check(p.ExitCode == 0);
        }
    }
    static string Read(string name) { return Environment.GetEnvironmentVariable("CT_" + name); }

    // One invocation per process. Windows frees the native allocations and closes
    // the kill-on-close job when the host exits, including on forced termination.
    public static int Run() {
        Child child = new Child();
        bool resumed = false;
        bool temporary = false;
        bool creatingProfile = true;
        string name = Read("ID");
        try {
            bool managed = Read("RESTRICTED") == "1";
            IntPtr sid;
            int created = CreateAppContainerProfile(name, "Curio", "OpenCode", IntPtr.Zero, 0, out sid);
            if (!managed && created == unchecked((int)0x800700B7))
                Check(DeriveAppContainerSidFromAppContainerName(name, out sid) == 0);
            else
                Check(created == 0);
            temporary = created == 0 && Read("TEMPORARY") == "1";
            creatingProfile = false;
            string principal = new SecurityIdentifier(sid).Value;
            string root = Read("HOME");
            Grant(root, principal, "(OI)(CI)RX");
            Grant(Path.Combine(root, "work"), principal, "(OI)(CI)RX");
            Grant(Path.Combine(root, "run"), principal, "(OI)(CI)M");
            if (!String.IsNullOrEmpty(Read("DATA"))) Grant(Read("DATA"), principal, "(OI)(CI)M");
            if (managed && !String.IsNullOrEmpty(Read("WORK"))) {
                // Only pre-validated disposable answer directories are eligible.
                Grant(Read("WORK"), principal, "(OI)(CI)M");
                Grant(Path.Combine(Read("WORK"), "outputs"), principal, "(OI)(CI)M");
                if (!String.IsNullOrEmpty(Read("INPUTS"))) {
                    Grant(Read("INPUTS"), principal, "(OI)(CI)RX");
                    Grant(Read("PACKAGES"), principal, "(OI)(CI)M");
                }
            }
            var handles = new IntPtr[] { GetStdHandle(-10), GetStdHandle(-11), GetStdHandle(-12) };
            var list = Marshal.AllocHGlobal(IntPtr.Size * handles.Length);
            for (int i = 0; i < handles.Length; ++i) {
                Check(SetHandleInformation(handles[i], 1, 1));
                Marshal.WriteIntPtr(list, i * IntPtr.Size, handles[i]);
            }
            IntPtr size = IntPtr.Zero;
            InitializeProcThreadAttributeList(IntPtr.Zero, 2, 0, ref size);
            var attrs = Marshal.AllocHGlobal(size);
            Check(InitializeProcThreadAttributeList(attrs, 2, 0, ref size));
            Check(UpdateProcThreadAttribute(attrs, 0, (IntPtr)0x20002, list, (IntPtr)(IntPtr.Size * handles.Length), IntPtr.Zero, IntPtr.Zero));
            // Only the legacy, single-user launcher may request internetClient.
            // Account processes communicate with Curio over inherited pipes.
            var internet = new SecurityIdentifier("S-1-15-3-1");
            var buffer = new byte[internet.BinaryLength];
            internet.GetBinaryForm(buffer, 0);
            var bytes = Marshal.AllocHGlobal(buffer.Length);
            Marshal.Copy(buffer, 0, bytes, buffer.Length);
            var caps = new Capabilities {
                sid = sid, count = 1, list = Native(new SidAttributes { sid = bytes, attributes = 4 })
            };
            if (managed) caps = new Capabilities { sid = sid };
            Check(UpdateProcThreadAttribute(attrs, 0, (IntPtr)0x20009, Native(caps), (IntPtr)Marshal.SizeOf(caps), IntPtr.Zero, IntPtr.Zero));
            var startup = new Startup {
                size = Marshal.SizeOf(typeof(Startup)), flags = 0x100,
                stdin = handles[0], stdout = handles[1], stderr = handles[2], attributes = attrs
            };
            IntPtr job = CreateJobObject(IntPtr.Zero, null);
            var limits = new JobLimits { flags = 0x2000, counters = new ulong[6] };
            if (managed) {
                // Terminate the entire job on last close, cap memory and active processes.
                limits.flags |= 0x200 | 0x8;
                limits.jobMemory = (UIntPtr)(2048U * 1024 * 1024);
                limits.active = 192;
            }
            Check(job != IntPtr.Zero && SetInformationJobObject(job, 9, ref limits, Marshal.SizeOf(limits)));
            var env = Marshal.StringToHGlobalUni(Encoding.Unicode.GetString(Convert.FromBase64String(Read("ENV"))));
            Check(CreateProcess(Read("PROGRAM"), new StringBuilder(Read("ARGS")), IntPtr.Zero, IntPtr.Zero, true,
                0x08080404, env, Path.Combine(root, "work"), ref startup, out child));
            Check(AssignProcessToJobObject(job, child.process));
            IntPtr token;
            Check(OpenProcessToken(child.process, 8, out token));
            int len;
            var info = Marshal.AllocHGlobal(256);
            Check(GetTokenInformation(token, 29, info, 256, out len) && Marshal.ReadInt32(info) == 1);
            Check(GetTokenInformation(token, 31, info, 256, out len) && EqualSid(sid, Marshal.ReadIntPtr(info)));
            Signal(managed ? "CT-PRIVATE" : "CT-CONTAINER");
            Check(ResumeThread(child.thread) != UInt32.MaxValue);
            resumed = true;
            WaitForSingleObject(child.process, UInt32.MaxValue);
            int code;
            Check(GetExitCodeProcess(child.process, out code));
            return code;
        } catch {
            if (!resumed) {
                if (child.process != IntPtr.Zero) TerminateProcess(child.process, 1);
                // A denied profile creation predates program launch. ACL,
                // executable and token failures must never allow a downgrade.
                Signal(creatingProfile ? "CT-START-FAILED" : "CT-UNVERIFIED");
            }
            return 1;
        } finally {
            if (temporary) DeleteAppContainerProfile(name);
        }
    }
}
