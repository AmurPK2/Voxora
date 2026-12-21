using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("Voxora Setup")]
[assembly: AssemblyDescription("Voxora · Aurora for Windows")]
[assembly: AssemblyCompany("@AmurPK2")]
[assembly: AssemblyProduct("Voxora")]
[assembly: AssemblyVersion("2.4.0.0")]
[assembly: AssemblyFileVersion("2.4.0.0")]
[assembly: AssemblyInformationalVersion("2.4.0 Aurora")]

sealed class Pill : Button {
    internal bool primary;
    bool hover;
    internal Pill(bool dark) {
        primary=dark;
        FlatStyle=FlatStyle.Flat;
        FlatAppearance.BorderSize=0;
        Cursor=Cursors.Hand;
        SetStyle(ControlStyles.UserPaint | ControlStyles.OptimizedDoubleBuffer, true);
        Font=new Font("Segoe UI",15, FontStyle.Bold, GraphicsUnit.Pixel);
    }
    protected override void OnMouseEnter(EventArgs e){hover=true;Invalidate();base.OnMouseEnter(e);}
    protected override void OnMouseLeave(EventArgs e){hover=false;Invalidate();base.OnMouseLeave(e);}
    protected override void OnPaint(PaintEventArgs e) {
        var g=e.Graphics;
        g.Clear(Parent.BackColor);
        g.SmoothingMode=SmoothingMode.AntiAlias;
        int d=Height-3;
        using(var path=new GraphicsPath()) {
            path.AddArc(1,1,d,d,90,180);
            path.AddArc(Width-2-d,1,d,d,270,180);
            path.CloseFigure();
            var fill=!Enabled ? Color.Gainsboro : primary ?
                (hover ? Color.FromArgb(61,60,67):Color.FromArgb(34,35,42)) :
                (hover ? Color.FromArgb(255,235,220):Color.White);
            using(var brush=new SolidBrush(fill)) g.FillPath(brush,path);
            using(var pen=new Pen(Focused ? Color.FromArgb(255,101,28) :
                    (primary ? fill:Color.FromArgb(214,217,225)),Focused ? 2 : 1)) g.DrawPath(pen,path);
        }
        TextRenderer.DrawText(g,Text,Font,ClientRectangle,
            !Enabled ? Color.DimGray : primary ? Color.White : Color.FromArgb(48,49,54),
            TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix);
    }
}

sealed class Meter : Control {
    internal int Value;
    internal Meter(){DoubleBuffered=true;}
    protected override void OnPaint(PaintEventArgs e) {
        e.Graphics.SmoothingMode=SmoothingMode.AntiAlias;
        using(var back=new Pen(Color.FromArgb(224,226,233),8))
        using(var fg=new Pen(Color.FromArgb(255,101,28),8)) {
            back.StartCap=back.EndCap=fg.StartCap=fg.EndCap=LineCap.Round;
            e.Graphics.DrawLine(back,5,6,Width-5,6);
            if(Value>0)e.Graphics.DrawLine(fg,5,6,5+(Width-10)*Value/100,6);
        }
    }
}

sealed class SetupWindow : Form {
    readonly SetupCore install;
    readonly Pill primary=new Pill(true), secondary=new Pill(false);
    readonly Label title, copy, detail, credit;
    readonly LinkLabel info=new LinkLabel();
    readonly Meter meter=new Meter();
    readonly Color ink=Color.FromArgb(48,49,54), grey=Color.FromArgb(84,85,94);
    bool working, driver;
    Action action, alternate;
    string url;
    int lastPercent=-1;
    string lastText="";
    const string Credits="https://github.com/AmurPK2/Voxora/blob/main/docs/credits.md";
    internal SetupWindow(SetupCore core) {
        install=core;
        Text="Voxora Setup";
        Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        FormBorderStyle=FormBorderStyle.FixedSingle;
        MaximizeBox=false; DoubleBuffered=true;
        StartPosition=FormStartPosition.CenterScreen;
        AutoScaleMode=AutoScaleMode.None;
        ClientSize=new Size(624,518);
        BackColor=Color.FromArgb(246,246,248);
        using(var source=Assembly.GetExecutingAssembly().GetManifestResourceStream("Voxora.Hero"))
        using(var art=Image.FromStream(source)) {
            var banner=new PictureBox {Image=new Bitmap(art),SizeMode=PictureBoxSizeMode.Zoom};
            Add(banner,0,0,624,182);
        }
        title=Caption(30,195,565,40,25,true);
        copy=Caption(31,241,560,64,15,false);
        meter.AccessibleName="Installation progress";
        Add(meter,31,310,560,14);
        detail=Caption(31,328,561,59,14,false);
        Add(secondary,30,397,236,50);
        Add(primary,278,397,316,50);
        primary.TabIndex=0;
        secondary.TabIndex=1;
        primary.Click+=(s,e)=> { if(action!=null)action(); };
        secondary.Click+=(s,e)=> { if(alternate!=null)alternate(); };
        credit=Caption(31,465,287,26,13,false);
        credit.Text="Voxora  "+SetupCore.Version+"   ·   @AmurPK2";
        info.Font=new Font("Segoe UI",13,GraphicsUnit.Pixel);
        info.LinkColor=info.ActiveLinkColor=Color.FromArgb(149,62,21);
        info.TextAlign=ContentAlignment.MiddleRight;
        info.LinkClicked+=(s,e)=> { try {Process.Start(new ProcessStartInfo(url){UseShellExecute=true});}
                                   catch { MessageBox.Show(this,url,"Open in your browser"); } };
        Add(info,319,465,271,26);
        AcceptButton=primary;
        FormClosing+=(s,e)=> { if(working){ e.Cancel=true; if(!driver)CancelWork(); } };
        info.TabIndex=2;
        if (install.Installed!="") Ready(true,true);
        else Welcome();
    }
    void Add(Control c,int x,int y,int w,int h) {
        c.SetBounds(x,y,w,h);
        Controls.Add(c);
    }
    Label Caption(int x,int y,int w,int h,int pixels,bool strong) {
        var l=new Label {Font=new Font("Segoe UI",pixels,strong?FontStyle.Bold:FontStyle.Regular,GraphicsUnit.Pixel),
            ForeColor=strong?ink:grey,TextAlign=ContentAlignment.MiddleLeft,AutoEllipsis=true,UseMnemonic=false};
        Add(l,x,y,w,h);
        return l;
    }
    void Buttons(string a, Action main, string b, Action second) {
        action=main; alternate=second;
        primary.Text=a; secondary.Text=b;
        primary.Enabled=main!=null; secondary.Enabled=second!=null;
        secondary.Visible=second!=null;
        primary.AccessibleName=a; secondary.AccessibleName=b;
    }
    void Link(string caption,string address){info.Text=caption; url=address;}
    void Welcome() {
        title.Text="Choose your voices";
        copy.Text="Get 9 built-in effects and 16 local AI voices. Setup downloads the audio engine and voices once from their publishers. No Python installation needed.";
        detail.Text="Full setup is for personal, non-commercial use. Review the voice terms before installing. Allow 1 GB of free space.";
        meter.Visible=false;
        Link("Voice credits and terms", Credits);
        Buttons("Install all 25  ·  ~350 MB",()=>Start("all"),"9 effects only  ·  ~140 MB",()=>Start("effects"));
    }
    void Launch() {
        try {
            Process.Start(new ProcessStartInfo(install.App){WorkingDirectory=install.Root,UseShellExecute=false});
            Close();
        } catch (Exception e) { MessageBox.Show(this,e.Message,"Voxora"); }
    }
    void Ready(bool found,bool shortcut) {
        bool all=install.Installed=="all";
        title.Text=found ? "Voxora is installed" : "Ready to change your voice";
        meter.Visible=false;
        Link("Voice credits and terms",Credits);
        copy.Text=(all ? "All 25 presets are ready. " : "All 9 effects are ready. ")+
            "Voxora starts with the microphone off. "+(shortcut ? "Next time, open Voxora from your shortcuts." : "Open "+install.App);
        detail.Text="Choose your microphone and headphones, then use My voice to personalize your presets.";
        if (!found && install.Route.Length==0) {
            detail.Text="No virtual mic detected. For calls, set up VB-CABLE and restart Windows. VB-Audio donationware. You can also use headphones only.";
            Link("VB-Audio support and licensing","https://vb-audio.com/Services/licensing.htm");
            Buttons("Open Voxora",Launch,"Set up VB-CABLE",AskDriver);
        } else {
            if(install.Route.Length>0)
                detail.Text="Detected "+install.Route+". For calls, use Default as the input in your calling app and press Start in Voxora.";
            Buttons("Open Voxora",Launch,all ? "Check setup" : "Add AI voices",() => {
                if(all)Start("all"); else Welcome();
            });
        }
    }
    void AskDriver() {
        var result=MessageBox.Show(this,"VB-CABLE by VB-Audio is donationware. Support the publisher at www.vb-cable.com. Review the license for professional use.\n\nOpen VB-Audio's own installer? Windows will ask for permission. Choose Install Driver, then restart Windows.","Optional virtual microphone",MessageBoxButtons.OKCancel,MessageBoxIcon.Information);
        if(result==DialogResult.OK)Start("driver");
    }
    void CancelWork() {
        if(!secondary.Enabled)return;
        secondary.Enabled=false;
        detail.Text="Stopping safely after the current operation…";
        install.Cancel();
    }
    void ShowProgress(int percent, string message) {
        if(install==null || IsDisposed || (percent==lastPercent && lastText==message))return;
        lastPercent=percent; lastText=message;
        BeginInvoke(new Action(()=>{
            if(!working || !secondary.Enabled)return;
            meter.Value=percent; meter.Invalidate();
            detail.Text=percent+"%   ·   "+message;
        }));
    }
    void Start(string mode) {
        if (working)return;
        working=true; driver=mode=="driver";
        install.Reset();
        lastPercent=-1;
        title.Text=driver?"Virtual microphone setup":"Installing Voxora";
        copy.Text=driver ? "Confirm the Windows prompt and follow VB-Audio's instructions. Voxora will not restart your PC." :
            "Setup checks each download before installing it. Leave this window open until the audio engine has been tested.";
        detail.Text=driver ? "Waiting for VB-Audio…" : "Preparing the application…";
        meter.Value=0; meter.Visible=!driver; meter.Invalidate();
        Buttons(driver?"Waiting for driver":"Installing…",null,"Cancel",driver ? (Action)null:CancelWork);
        var task=new BackgroundWorker();
        task.DoWork+=(s,e)=>install.Run(mode,ShowProgress);
        task.RunWorkerCompleted+=(s,e)=>{
            working=false; meter.Visible=false;
            if(driver) {
                Ready(true,true);
                detail.Text=e.Error!=null ? e.Error.Message : install.DriverMessage;
                Link("VB-CABLE help","https://vb-audio.com/Cable/");
                Buttons("Open Voxora",Launch,"Close",Close);
            } else if(e.Error!=null) {
                if(e.Error is OperationCanceledException) { Welcome(); title.Text="Setup paused"; return; }
                title.Text="Setup needs attention";
                copy.Text=e.Error.Message;
                detail.Text="Retry when ready. Completed downloads will be reused. You can also finish with just the nine effects.";
                Buttons("Retry",()=>Start(mode),"Effects only",()=>Start("effects"));
                Link("Installation help","https://github.com/AmurPK2/Voxora#install");
            } else {
#if SETUP_TEST
                bool shortcut=install.ShortcutIn(Path.Combine(install.Root,"shortcut test"));
                Ready(false,shortcut);
#else
                bool desktop=install.Shortcut(Environment.SpecialFolder.DesktopDirectory);
                bool menu=install.Shortcut(Environment.SpecialFolder.Programs);
                Ready(false,desktop||menu);
#endif
            }
        };
        task.RunWorkerAsync();
    }
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [STAThread]
    static int Main(string[] args) {
        SetProcessDPIAware();
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
#if SETUP_TEST
        string testRoot=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"clean setup ø");
        try {
            var test=new SetupCore(testRoot);
            if(args.Length==1 && args[0]=="exercise") {
                using (var form=new SetupWindow(test))
                using (var poll=new System.Windows.Forms.Timer()) {
                    form.ShowInTaskbar=false;
                    form.Opacity=0;
                    bool passed=false;
                    poll.Interval=180;
                    string logFile=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"flow.txt");
                    form.Shown+=(s,e)=>{
                        if(test.Installed=="all") form.secondary.PerformClick();
                        else { form.Welcome(); form.primary.PerformClick(); }
                        poll.Start();
                    };
                    poll.Tick+=(s,e)=>{
                        File.WriteAllText(logFile,form.title.Text+"\n"+form.copy.Text+"\n"+form.detail.Text);
                        if(!form.working) {
                            poll.Stop();
                            // WinForms disposes control handles when the main form closes.
                            passed=test.Installed=="all" && form.title.Text=="Ready to change your voice" &&
                                File.Exists(Path.Combine(testRoot,"shortcut test","Voxora.lnk"));
                            using(var b=new Bitmap(form.Width,form.Height)){
                                form.DrawToBitmap(b,new Rectangle(0,0,b.Width,b.Height));
                                b.Save(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"finish.png"));
                            }
                            form.Close();
                        }
                    };
                    Application.Run(form);
                    return passed ? 0 : 1;
                }
            }
            if(args.Length==1 && args[0]=="preview") {
                using(var form=new SetupWindow(test))
                {
                    form.Welcome();
                    form.ShowInTaskbar=false;
                    form.Opacity=0;
                    form.Show();
                    form.Refresh();
                    Application.DoEvents();
                    using(var b=new Bitmap(form.Width,form.Height)){
                        form.DrawToBitmap(b,new Rectangle(0,0,b.Width,b.Height));
                        b.Save(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"setup.png"));
                    }
                    form.Close();
                }
                return 0;
            }
            string mode=args.Length==1 && args[0]=="effects" ? "effects" : "all";
            using(var log=new StreamWriter(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"verify.txt"),false)) {
                int last=-10;
                test.Run(mode,(p,t)=>{if(p>=last+5 || p==99){log.WriteLine(p+" "+t);log.Flush();last=p;}});
                log.WriteLine("Ready "+test.Installed+" "+test.Route);
            }
            return test.Installed==mode ? 0 : 1;
        } catch(Exception error) {
            File.AppendAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"verify.txt"),error.ToString());
            return 1;
        }
#else
        bool first;
        using (var mutex=new Mutex(true,@"Local\VoxoraSetup",out first)) {
            if(!first) {MessageBox.Show("Voxora Setup is already open.","Voxora");return 0;}
            try {
                var root=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Programs","Voxora");
                Application.Run(new SetupWindow(new SetupCore(root)));
                return 0;
            } catch(Exception error){MessageBox.Show(error.Message,"Voxora Setup");return 1;}
        }
#endif
    }
}
