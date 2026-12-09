using System;
using System.Diagnostics;
using System.IO;
using System.Net.Sockets;
using System.Threading;

namespace BaLauncher
{
    /// <summary>
    /// 碧蓝档案学生档案 · 启动器
    ///
    /// 行为：确保本地服务在跑 -> 用浏览器的 --app 模式打开图鉴。
    /// 已在运行时不重复起服务，只重开窗口。
    ///
    /// 位置无关：优先在「exe 所在目录」找 serve.py，
    /// 找不到再用编译时写死的工程路径。
    /// 所以放在工程根目录或放在桌面的工具箱里都能用。
    /// </summary>
    internal static class Program
    {
        private const int Port = 8777;
        private const string FallbackDir = @"C:\Users\AI\Desktop\Crawler\ba";
        private const string Pythonw = @"C:\Users\AI\miniconda3\envs\crawler\pythonw.exe";

        private static readonly string[] Browsers =
        {
            @"C:\Program Files\Google\Chrome\Application\chrome.exe",
            @"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            @"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            @"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        };

        private static string ExeDir()
        {
            try
            {
                return Path.GetDirectoryName(Process.GetCurrentProcess().MainModule.FileName);
            }
            catch
            {
                return null;
            }
        }

        private static string ResolveProjectDir()
        {
            string own = ExeDir();
            if (!string.IsNullOrEmpty(own) && File.Exists(Path.Combine(own, "serve.py")))
            {
                return own;
            }
            if (File.Exists(Path.Combine(FallbackDir, "serve.py")))
            {
                return FallbackDir;
            }
            return null;
        }

        private static bool IsPortOpen(int timeoutMs)
        {
            try
            {
                using (var client = new TcpClient())
                {
                    IAsyncResult ar = client.BeginConnect("127.0.0.1", Port, null, null);
                    if (!ar.AsyncWaitHandle.WaitOne(timeoutMs)) return false;
                    client.EndConnect(ar);
                    return true;
                }
            }
            catch
            {
                return false;
            }
        }

        private static void StartServer(string projectDir)
        {
            if (!File.Exists(Pythonw)) return;
            var psi = new ProcessStartInfo
            {
                FileName = Pythonw,
                Arguments = "\"" + Path.Combine(projectDir, "serve.py") + "\" --no-open --port " + Port,
                WorkingDirectory = projectDir,
                UseShellExecute = false,
                CreateNoWindow = true,
            };
            Process.Start(psi);
        }

        private static void OpenAppWindow(string url)
        {
            foreach (string browser in Browsers)
            {
                if (!File.Exists(browser)) continue;
                var psi = new ProcessStartInfo
                {
                    FileName = browser,
                    Arguments = "--app=" + url + " --window-size=1500,960",
                    UseShellExecute = false,
                };
                Process.Start(psi);
                return;
            }
            Process.Start(url);
        }

        [STAThread]
        private static void Main()
        {
            string dir = ResolveProjectDir();
            if (dir == null)
            {
                System.Windows.Forms.MessageBox.Show(
                    "找不到 serve.py。\n请把启动器放在工程根目录，或保持工程在默认位置。",
                    "碧蓝档案学生档案");
                return;
            }

            if (!IsPortOpen(300))
            {
                StartServer(dir);
                for (int i = 0; i < 60 && !IsPortOpen(300); i++)
                {
                    Thread.Sleep(150);
                }
            }
            OpenAppWindow("http://127.0.0.1:" + Port + "/");
        }
    }
}
