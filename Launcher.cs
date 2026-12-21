using System;
using System.IO;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyTitle("Voxora")]
[assembly: System.Reflection.AssemblyDescription("Voxora · Aurora")]
[assembly: System.Reflection.AssemblyCompany("@AmurPK2")]
[assembly: System.Reflection.AssemblyProduct("Voxora")]
[assembly: System.Reflection.AssemblyVersion("2.4.0.0")]
[assembly: System.Reflection.AssemblyFileVersion("2.4.0.0")]
[assembly: System.Reflection.AssemblyInformationalVersion("2.4.0 Aurora")]

internal static class Voxora {
    [DllImport("kernel32.dll", EntryPoint="LoadLibraryExW", ExactSpelling=true, CharSet=CharSet.Unicode, SetLastError=true)]
    static extern IntPtr LoadLibraryEx(string file, IntPtr reserved, uint flags);

    [DllImport("kernel32.dll", ExactSpelling=true, CharSet=CharSet.Ansi, SetLastError=true)]
    static extern IntPtr GetProcAddress(IntPtr dll, string name);

    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    delegate int PythonMain(int argc, IntPtr argv);

    // The running window belongs to this branded PE. The Python interpreter lives
    // inside the same process. Keep the project environment's imports isolated.
    static int Run(string root, bool test) {
        string home = Path.Combine(root, "runtime");
        string interpreter = Path.Combine(home,"pythonw.exe");
        if (!File.Exists(Path.Combine(home,"python314._pth"))) {
            // Keep source checkouts and existing desktop installations usable.
            string env = Path.Combine(root, ".venv");
            string cfg = Path.Combine(env,"pyvenv.cfg");
            if (!File.Exists(cfg)) throw new FileNotFoundException("Run Voxora Setup to restore the app runtime.");
            home = null;
            foreach (var line in File.ReadAllLines(cfg)) {
                string[] field = line.Split(new char[] {'='},2);
                if (field.Length == 2 && field[0].Trim() == "home") home=field[1].Trim();
            }
            if (String.IsNullOrEmpty(home) || !Path.IsPathRooted(home))
                throw new InvalidOperationException("Python home missing in .venv.");
            interpreter = Path.Combine(env,@"Scripts\pythonw.exe");
        }
        string dll = Path.Combine(home,"python314.dll");
        // Only the DLL's directory and System32 are needed for its dependencies.
        IntPtr library = LoadLibraryEx(dll,IntPtr.Zero,0x900);
        if (library == IntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error(), "Cannot load " + dll);
        IntPtr symbol = GetProcAddress(library,"Py_Main");
        if (symbol == IntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error());
        PythonMain python = (PythonMain)Marshal.GetDelegateForFunctionPointer(symbol,typeof(PythonMain));
        string script = Path.Combine(root,test ? @"tests\host_check.py" : "app.py");
        if (!File.Exists(script) || !File.Exists(interpreter))
            throw new FileNotFoundException("Keep Voxora.exe in its installation folder. Run Voxora Setup to repair it.");
        Environment.CurrentDirectory = root;
        Environment.SetEnvironmentVariable("VOXORA_HOST","1");
        string[] args = {interpreter,"-B","-E","-s","-X","utf8",script};
        IntPtr[] values = new IntPtr[args.Length+1];
        IntPtr argv=Marshal.AllocHGlobal(IntPtr.Size*values.Length);
        try {
            for(int i=0;i<args.Length;i++) values[i]=Marshal.StringToHGlobalUni(args[i]);
            Marshal.Copy(values,0,argv,values.Length);
            return python(args.Length,argv);
        } finally {
            foreach(IntPtr value in values) if (value!=IntPtr.Zero) Marshal.FreeHGlobal(value);
            Marshal.FreeHGlobal(argv);
        }
    }

    [STAThread]
    static int Main(string[] args) {
        bool test=args.Length == 1 && args[0]=="--self-test";
        string root=AppDomain.CurrentDomain.BaseDirectory;
        try {
            return Run(root,test);
        } catch(Exception e) {
            if (test) File.WriteAllText(Path.Combine(root,@"tests\host-error.txt"),e.ToString());
            else MessageBox.Show(e.Message,"Voxora",MessageBoxButtons.OK,MessageBoxIcon.Warning);
            return 1;
        }
    }
}
