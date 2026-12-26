using System;
using System.IO;
using System.Diagnostics;
using System.Windows.Forms;
using System.Reflection;
[assembly: AssemblyTitle("Inko")]
[assembly: AssemblyProduct("Inko")]
[assembly: AssemblyVersion("0.6.1.0")]
[assembly: AssemblyFileVersion("0.6.1.0")]
class Launcher {
    [STAThread]
    static int Main(string[] args) {
        string dir = AppDomain.CurrentDomain.BaseDirectory;
        string home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        string conda = Path.Combine(home,"miniconda3");
        bool check = Array.IndexOf(args, "--check-microphone") >= 0;
        bool tray = Array.IndexOf(args, "--tray") >= 0;
        var p = new ProcessStartInfo(Path.Combine(conda,"pythonw.exe"),"-E -B -X utf8 " +
            (check ? "check_microphone.py" : "app.py" + (tray ? " --tray" : "")));
        p.WorkingDirectory = dir;
        p.UseShellExecute = false;
        p.CreateNoWindow = true;
        p.EnvironmentVariables["PATH"] = conda + ";" + Path.Combine(conda,@"Library\bin")+";"+Environment.GetEnvironmentVariable("PATH");
        try {
            using(var proc=Process.Start(p)) {
                if(check) return proc.WaitForExit(20000) ? proc.ExitCode : 2;
                if(proc.WaitForExit(4000) && proc.ExitCode!=0) {
                    MessageBox.Show("启动失败。请检查本机的 Miniconda 运行环境。","Inko");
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
