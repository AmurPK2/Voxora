using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Threading;

internal sealed class SetupCore {
    internal const string Version = "2.4.0";
    internal readonly string Root;
    internal string Route = "", DriverMessage = "";
    internal string App { get { return Path.Combine(Root, "Voxora.exe"); } }
    internal string Ready { get { return Path.Combine(Root, ".voxora-installed"); } }
    internal string Installed {
        get {
            if (!File.Exists(Ready) || !File.Exists(App) ||
                !File.Exists(Path.Combine(Root, @"runtime\python314.dll"))) return "";
            string value = File.ReadAllText(Ready);
            return value == Version+" all" ? "all" : (value==Version+" effects" ? "effects" : "");
        }
    }
    readonly object sync = new object();
    volatile bool cancelled;
    Process current;

    internal SetupCore(string root) {
        Root=Path.GetFullPath(root);
    }

    internal void Reset() {
        cancelled=false;
        DriverMessage="";
    }

    internal void Cancel() {
        lock(sync) {
            cancelled=true;
            try {
                if (current!=null && !current.HasExited) {
                    current.StandardInput.WriteLine("stop");
                    current.StandardInput.Flush();
                }
            } catch (IOException) {} catch (InvalidOperationException) {}
        }
    }

    static void LocalOnly(string path) {
        if ((File.GetAttributes(path) & FileAttributes.ReparsePoint)!=0)
            throw new IOException("Choose a local folder without links for Voxora.");
    }

    static void Store(string path, Stream input) {
        string temp = path+".new-"+Guid.NewGuid().ToString("N");
        try {
            using (var output=new FileStream(temp, FileMode.CreateNew,FileAccess.Write,FileShare.None)) {
                input.CopyTo(output);
                output.Flush(true);
            }
            if (File.Exists(path)) {
                LocalOnly(path);
                File.Replace(temp,path,null);
            } else File.Move(temp,path);
        } finally {
            if (File.Exists(temp)) File.Delete(temp);
        }
    }

    void Unpack(Action<int,string> report) {
        Directory.CreateDirectory(Root);
        LocalOnly(Root);
        string marker=Path.Combine(Root, ".voxora-setup");
        if (!File.Exists(marker)) {
            if (Directory.GetFileSystemEntries(Root).Length!=0)
                throw new IOException("The destination contains another installation. Your files were left in place.");
            using(var s=new FileStream(marker,FileMode.CreateNew)) {
                byte[] id=Encoding.ASCII.GetBytes("Voxora Desktop");
                s.Write(id,0,id.Length);
            }
        }
        LocalOnly(marker);
        if (File.ReadAllText(marker)!="Voxora Desktop")
            throw new IOException("Unrecognized installation folder.");
        foreach(var proc in Process.GetProcessesByName("Voxora")) {
            using(proc) {
                try {
                    if (String.Equals(proc.MainModule.FileName,App,StringComparison.OrdinalIgnoreCase))
                        throw new IOException("Close Voxora before updating it, then try again.");
                } catch (InvalidOperationException) {} catch(System.ComponentModel.Win32Exception) {}
            }
        }
        if (File.Exists(Path.Combine(Root,"mikrofon-restore.json")))
            throw new IOException("Open Voxora to restore your microphone, then close it before updating.");
        using (var input=Assembly.GetExecutingAssembly().GetManifestResourceStream("Voxora.Payload"))
        using (var zip=new ZipArchive(input,ZipArchiveMode.Read)) {
            int i=0;
            foreach(var e in zip.Entries) {
                if(cancelled) throw new OperationCanceledException();
                string[] parts=e.FullName.Split('/');
                string dest=Root;
                for(int k=0;k<parts.Length;k++) {
                    string part=parts[k];
                    if (part=="." || part==".." || part=="" || part.IndexOfAny(Path.GetInvalidFileNameChars())>=0)
                        throw new InvalidDataException("Invalid application file.");
                    dest=Path.Combine(dest,part);
                    if(k+1<parts.Length) {
                        Directory.CreateDirectory(dest);
                        LocalOnly(dest);
                    }
                }
                using (var data=e.Open()) Store(dest,data);
                report(1+(++i*6/zip.Entries.Count), "Preparing the private app runtime");
            }
        }
    }

    internal void Run(string mode, Action<int,string> report) {
        if (mode!="driver") Unpack(report);
        if (cancelled) throw new OperationCanceledException();
        string interpreter=Path.Combine(Root, @"runtime\python.exe");
        var start = new ProcessStartInfo(interpreter,"-I -B -X utf8 -m scripts.install_client "+mode);
        start.WorkingDirectory=Root;
        start.UseShellExecute=false;
        start.CreateNoWindow=true;
        start.RedirectStandardInput=start.RedirectStandardOutput=start.RedirectStandardError=true;
        start.StandardOutputEncoding=start.StandardErrorEncoding=Encoding.UTF8;
        string error=null;
        bool done=false;
        using(var proc = new Process()) {
            proc.StartInfo=start;
            proc.ErrorDataReceived+=(s,e)=> {
                if (!String.IsNullOrWhiteSpace(e.Data)) Debug.WriteLine(e.Data);
            };
            lock(sync) {
                if(cancelled)throw new OperationCanceledException();
                proc.Start();
                current=proc;
            }
            try {
                proc.BeginErrorReadLine();
                string line;
                while ((line=proc.StandardOutput.ReadLine())!=null) {
                    int split=line.IndexOf('\t');
                    if(split<=0)continue;
                    string kind=line.Substring(0,split), text=line.Substring(split+1);
                    int percent;
                    if (kind=="error") error=text;
                    else if (kind=="route") Route=text;
                    else if (kind=="driver") DriverMessage=text;
                    else if (Int32.TryParse(kind,out percent)) {
                        if (percent==99) done=true;
                        if(!cancelled)report(Math.Max(0,Math.Min(99,percent)),text);
                    }
                }
                proc.WaitForExit();
                if(cancelled)throw new OperationCanceledException();
                if(proc.ExitCode!=0 || (mode!="driver" && !done) || (mode=="driver" && DriverMessage.Length==0))
                    throw new IOException(error ?? "Setup could not start the local runtime. Please retry.");
            } finally {
                lock(sync) current=null;
            }
        }
        if (mode=="driver") return;
        using(var bytes=new MemoryStream(Encoding.ASCII.GetBytes(Version+" "+mode)))
            Store(Ready,bytes);
        report(100,"Ready");
    }

    internal bool Shortcut(Environment.SpecialFolder folder) {
        return ShortcutIn(Environment.GetFolderPath(folder));
    }

    internal bool ShortcutIn(string dir) {
        try {
            if (String.IsNullOrWhiteSpace(dir)) return false;
            Directory.CreateDirectory(dir);
            dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
            foreach(string name in new []{"Voxora.lnk","Voxora (Windows).lnk"}) {
                string link=Path.Combine(dir,name);
                dynamic shortcut=shell.CreateShortcut(link);
                if (File.Exists(link) && !String.Equals(shortcut.TargetPath,App,StringComparison.OrdinalIgnoreCase))
                    continue;
                shortcut.TargetPath=App;
                shortcut.Arguments="";
                shortcut.WorkingDirectory=Root;
                shortcut.Description="Voxora · Real-time voice changer";
                shortcut.IconLocation=App+",0";
                shortcut.Save();
                return File.Exists(link);
            }
        } catch(Exception) {}
        return false;
    }
}
