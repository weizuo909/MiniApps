// 极小入口壳：保留原图标，启动 .zhcore.exe，并拉起水印运行时。
// 用 .NET Framework csc 编译，体积小，rcedit 改图标安全。
//
// 支持 requireAdministrator 原程序：
//   CreateProcess 返回 740 时，自身 runas 提权后重入（只弹一次 UAC），
//   再 CreateProcess 启动 core + 水印，避免改写 PE manifest（改写易导致 SxS 报错）。
//
// 身份兼容（避免业务程序因改名为 *.zhcore.exe 而“认不出自己”）：
//   1) 给 core 写入 ZHSTAMP_* / ZT_TOOLBOX_OPERATION 环境变量
//   2) 若旁路 product.json 含 operation_id，且命令行未带 --operation，则自动注入
//
// fail-open 原则：
//   - 水印进程失败绝不杀死 core
//   - 业务程序因未知参数秒退时，自动去掉 --operation 再启一次（兼容专用入口）
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Security.Principal;
using System.Threading;
using System.Windows.Forms;

internal static class Program
{
    const int ERROR_ELEVATION_REQUIRED = 740;
    // core 若因未知参数秒退，通常 <2s；慢 UI 程序正常会撑过这段时间。
    const int EARLY_EXIT_RETRY_MS = 2500;

    [STAThread]
    static int Main(string[] args)
    {
        try
        {
            string dir = AppDomain.CurrentDomain.BaseDirectory;
            string me = Process.GetCurrentProcess().MainModule.FileName;
            string stem = Path.GetFileNameWithoutExtension(me);

            string core = Path.Combine(dir, stem + ".zhcore.exe");
            string cfg = Path.Combine(dir, stem + ".zhstamp.json");
            if (!File.Exists(core))
            {
                string[] cores = Directory.GetFiles(dir, "*.zhcore.exe");
                if (cores.Length == 1) core = cores[0];
            }
            if (!File.Exists(core))
            {
                MessageBox.Show("找不到原程序：\n" + core + "\n\n请用「版权钢印」还原或重新钢印。",
                    "版权钢印", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 4;
            }

            string rawArgLine = (args != null && args.Length > 0) ? EscapeArgs(args) : "";
            string operationId = TryReadOperationId(dir);
            string argLine = EnsureOperationArg(rawArgLine, operationId);
            bool injectedOperation = !string.IsNullOrEmpty(operationId)
                && !string.Equals(argLine ?? "", rawArgLine ?? "", StringComparison.Ordinal);

            Process proc;
            try
            {
                proc = StartCore(core, dir, argLine, stem, me, operationId);
            }
            catch (Win32Exception ex)
            {
                if (ex.NativeErrorCode != ERROR_ELEVATION_REQUIRED)
                    throw;

                // 原程序需要管理员：提权重启自己（一次 UAC），不要去改 PE 清单
                if (!IsAdmin())
                {
                    if (!RelaunchElevated(me, dir, argLine))
                        return 5; // 用户取消 UAC
                    return 0;
                }

                MessageBox.Show(
                    "已在管理员权限下仍无法启动原程序：\n" + core + "\n\n" + ex.Message,
                    "版权钢印", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 5;
            }

            if (proc == null) return 5;

            // 兼容专用入口不认识 --operation：秒退则去掉注入参数再启一次（fail-open）。
            if (injectedOperation)
            {
                try
                {
                    if (proc.WaitForExit(EARLY_EXIT_RETRY_MS) && proc.ExitCode != 0)
                    {
                        DebugLog(dir, string.Format(
                            "core early-exit code={0} with --operation; retry without inject",
                            proc.ExitCode));
                        proc = StartCore(core, dir, rawArgLine, stem, me, "");
                        if (proc == null) return 5;
                        argLine = rawArgLine;
                        operationId = "";
                    }
                }
                catch
                {
                    // 忽略重试探测异常，继续当前进程
                }
            }

            string rt = FindRuntime(dir, stem);
            if (!string.IsNullOrEmpty(rt) && File.Exists(rt) && File.Exists(cfg))
            {
                try
                {
                    // 若本进程已是管理员，CreateProcess 拉起的水印也是高完整性，可盖住管理员窗口
                    // wait-timeout：慢 UI（如批量归正）冷启动可达数秒，给足等窗时间。
                    string rtArgs = string.Format(
                        "--overlay --config \"{0}\" --wait-pid {1} --title \"{2}\" --wait-timeout 90",
                        cfg, proc.Id, stem.Replace("\"", ""));
                    StartPlain(rt, Path.GetDirectoryName(rt) ?? dir, rtArgs);
                }
                catch (Exception wmEx)
                {
                    // 水印失败不影响主程序
                    DebugLog(dir, "watermark start failed: " + wmEx.Message);
                }
            }

            try
            {
                proc.WaitForExit();
                return proc.ExitCode;
            }
            catch
            {
                return 0;
            }
        }
        catch (Exception ex)
        {
            MessageBox.Show(ex.Message, "版权钢印", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    static void DebugLog(string dir, string text)
    {
        try
        {
            string path = Path.Combine(dir ?? "", "zhstamp_debug.log");
            File.AppendAllText(
                path,
                DateTime.Now.ToString("HH:mm:ss ") + (text ?? "") + Environment.NewLine,
                Encoding.UTF8);
        }
        catch
        {
        }
    }

    static bool IsAdmin()
    {
        try
        {
            WindowsIdentity id = WindowsIdentity.GetCurrent();
            WindowsPrincipal p = new WindowsPrincipal(id);
            return p.IsInRole(WindowsBuiltInRole.Administrator);
        }
        catch
        {
            return false;
        }
    }

    static bool RelaunchElevated(string me, string workDir, string arguments)
    {
        try
        {
            ProcessStartInfo psi = new ProcessStartInfo();
            psi.FileName = me;
            psi.WorkingDirectory = workDir;
            psi.UseShellExecute = true;
            psi.Verb = "runas";
            psi.Arguments = arguments ?? "";
            Process.Start(psi);
            return true;
        }
        catch (Win32Exception)
        {
            // 用户点了“否”
            return false;
        }
    }

    /// <summary>
    /// 启动业务 core：写入钢印身份环境变量，必要时已带 --operation。
    /// </summary>
    static Process StartCore(
        string fileName,
        string workDir,
        string arguments,
        string originalName,
        string launcherPath,
        string operationId)
    {
        ProcessStartInfo psi = new ProcessStartInfo();
        psi.FileName = fileName;
        psi.WorkingDirectory = workDir;
        psi.UseShellExecute = false;
        psi.Arguments = arguments ?? "";

        // UseShellExecute=false 时 EnvironmentVariables 才会传给子进程
        try
        {
            psi.EnvironmentVariables["ZHSTAMP"] = "1";
            psi.EnvironmentVariables["ZHSTAMP_ORIGINAL_NAME"] = originalName ?? "";
            psi.EnvironmentVariables["ZHSTAMP_ORIGINAL_EXE"] = launcherPath ?? "";
            psi.EnvironmentVariables["ZHSTAMP_CORE_EXE"] = fileName ?? "";
            if (!string.IsNullOrEmpty(operationId))
            {
                psi.EnvironmentVariables["ZHSTAMP_OPERATION_ID"] = operationId;
                // 灵感工坊多皮肤小程序已约定读取此变量
                psi.EnvironmentVariables["ZT_TOOLBOX_OPERATION"] = operationId;
            }
        }
        catch
        {
            // 环境变量失败不阻断启动
        }

        return Process.Start(psi);
    }

    static Process StartPlain(string fileName, string workDir, string arguments)
    {
        ProcessStartInfo psi = new ProcessStartInfo();
        psi.FileName = fileName;
        psi.WorkingDirectory = workDir;
        psi.UseShellExecute = false;
        psi.Arguments = arguments ?? "";
        return Process.Start(psi);
    }

    static string FindRuntime(string dir, string stem)
    {
        string[] candidates = new string[]
        {
            Path.Combine(dir, stem + ".zhstamp_rt.exe"),
            Path.Combine(dir, "zhstamp_rt.exe"),
            Path.GetFullPath(Path.Combine(dir, "..", "版权钢印", "zhstamp_rt.exe")),
            Path.GetFullPath(Path.Combine(dir, "..", "zhstamp_rt.exe")),
        };
        foreach (string p in candidates)
        {
            if (File.Exists(p)) return p;
        }
        return null;
    }

    /// <summary>
    /// 从 product.json 读取 operation_id（灵感工坊三件套等共用壳程序需要）。
    /// 优先产品根 / _internal；src/product.json 仅作回退（开发目录常见）。
    /// 若配置显式 inject_operation=false 则不注入。
    /// </summary>
    static string TryReadOperationId(string dir)
    {
        string[] candidates = new string[]
        {
            Path.Combine(dir, "product.json"),
            Path.Combine(dir, "_internal", "product.json"),
            Path.Combine(dir, "src", "product.json"),
        };
        foreach (string path in candidates)
        {
            if (!File.Exists(path)) continue;
            try
            {
                string text = File.ReadAllText(path, Encoding.UTF8);
                // 显式关闭注入
                Match inj = Regex.Match(
                    text,
                    "\"inject_operation\"\\s*:\\s*(false|0)",
                    RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
                if (inj.Success)
                    return "";

                Match m = Regex.Match(
                    text,
                    "\"operation_id\"\\s*:\\s*\"([^\"]+)\"",
                    RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
                if (m.Success)
                {
                    string value = (m.Groups[1].Value ?? "").Trim();
                    if (value.Length > 0) return value;
                }
            }
            catch
            {
                // 忽略损坏的 product.json
            }
        }
        return "";
    }

    static string EnsureOperationArg(string argLine, string operationId)
    {
        if (string.IsNullOrEmpty(operationId)) return argLine ?? "";
        string line = argLine ?? "";
        // 已有 --operation / --operation=xxx 则不重复注入
        if (Regex.IsMatch(line, "(^|\\s)--operation(\\s|=|$)", RegexOptions.IgnoreCase))
            return line;
        string inject = "--operation " + operationId;
        return string.IsNullOrEmpty(line) ? inject : inject + " " + line;
    }

    static string EscapeArgs(string[] args)
    {
        System.Text.StringBuilder sb = new System.Text.StringBuilder();
        for (int i = 0; i < args.Length; i++)
        {
            if (i > 0) sb.Append(' ');
            string a = args[i] ?? "";
            if (a.IndexOfAny(new char[] { ' ', '\t', '"' }) >= 0)
            {
                sb.Append('"');
                sb.Append(a.Replace("\"", "\\\""));
                sb.Append('"');
            }
            else sb.Append(a);
        }
        return sb.ToString();
    }
}
