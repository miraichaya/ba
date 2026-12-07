using System;
using System.Diagnostics;
using System.IO;
using System.Net.Sockets;
using System.Threading;

namespace BaSimpleLauncher
{
    /// <summary>
    /// 碧蓝档案学生图鉴 · 单文件启动器
    ///
    /// 行为：确保本地服务在跑 -> 用 Chrome 的 --app 模式打开图鉴。
    /// 已是第二次启动（服务还活着）时只重开窗口，不重复起服务。
    ///
    /// 说明：--app 窗口属于浏览器进程，任务栏图标会是 Chrome 的图标，
    /// 这是该方案固有的限制；要自己的任务栏图标得用 WebView2 版（app 目录）。
    /// </summary>
    internal static class Program
    {
        private const string ProjectDir = @"C:\Users\AI\Desktop\Crawler\ba";
        private const string Pythonw = @"C:\Users\AI\miniconda3\envs\crawler\pythonw.exe";
        private const string ServeScript = @"C:\Users\AI\Desktop\Crawler\ba\serve.py";
        private const int Port = 8777;

        // Chrome 优先，其次 Edge
        private static readonly string[] Browsers =
        {
            @"C:\Program Files\Google\Chrome\Application\chrome.exe",
            @"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            @"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            @"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        };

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

        private static void StartServer()
        {
            if (!File.Exists(Pythonw) || !File.Exists(ServeScript)) return;
            var psi = new ProcessStartInfo
            {
                FileName = Pythonw,
                Arguments = "\"" + ServeScript + "\" --no-open --port " + Port,
                WorkingDirectory = ProjectDir,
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
            if (!IsPortOpen(300))
            {
                StartServer();
                for (int i = 0; i < 60 && !IsPortOpen(300); i++)
                {
                    Thread.Sleep(150);
                }
            }
            OpenAppWindow("http://127.0.0.1:" + Port + "/");
        }
    }
}
