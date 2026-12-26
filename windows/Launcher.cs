using System;
using System.IO;
using System.Diagnostics;
using System.Windows.Forms;
using System.Reflection;
[assembly: AssemblyTitle("Inko")]
[assembly: AssemblyProduct("Inko")]
[assembly: AssemblyVersion("0.7.2.0")]
[assembly: AssemblyFileVersion("0.7.2.0")]
class Launcher {
    [STAThread]
    static int Main(string[] args) {
        string dir = AppDomain.CurrentDomain.BaseDirectory;
        bool mic = Array.IndexOf(args, "--check-microphone") >= 0;
        bool tray = Array.IndexOf(args, "--tray") >= 0;
#if STANDALONE
        // The opt-in hardware check must run directly in the same host as the desktop link.
        if (mic) return 2;
        bool check = Array.IndexOf(args, "--self-check") >= 0;
        string runtime = Path.Combine(dir, "runtime");
        if (!check) {
            // Keep Inko.exe and App Paths working for existing shortcuts.
            string link = Path.Combine(runtime, tray ? "Inko-tray.lnk" : "Inko.lnk");
            try {
                if (!File.Exists(link)) throw new FileNotFoundException("缺少启动快捷方式，请重新安装 Inko。");
                Process.Start(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),
                                           "explorer.exe"), "\"" + link + "\"");
                return 0;
            } catch(Exception ex) {
                MessageBox.Show(ex.Message, "Inko");
                return 1;
            }
        }
        var p = new ProcessStartInfo(Path.Combine(runtime, "pythonw.exe"), "-I -B -X utf8 -m frozen --self-check");
        p.WorkingDirectory = runtime;
#else
        bool check = mic;
        string home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        string conda = Path.Combine(home,"miniconda3");
        var p = new ProcessStartInfo(Path.Combine(conda,"pythonw.exe"),"-E -B -X utf8 " +
            (check ? "check_microphone.py" : "app.py" + (tray ? " --tray" : "")));
        p.WorkingDirectory = dir;
        p.EnvironmentVariables["PATH"] = conda + ";" + Path.Combine(conda,@"Library\bin")+";"+Environment.GetEnvironmentVariable("PATH");
#endif
        p.UseShellExecute = false;
        p.CreateNoWindow = true;
        try {
            using(var proc=Process.Start(p)) {
                if(check) {
                    if(proc.WaitForExit(55000)) return proc.ExitCode;
                    proc.Kill();
                    return 2;
                }
                if(proc.WaitForExit(4000) && proc.ExitCode!=0) {
                    MessageBox.Show("启动失败。请检查 Inko 运行环境是否完整。","Inko");
                    return 1;
                }
                return 0;
            }
        } catch(Exception ex) {
            if (!check) MessageBox.Show(ex.Message,"Inko");
            return 1;
        }
    }
}
