using System.Diagnostics;
using System.Text;

namespace OcrMiniApp;

internal static class Program
{
    private const string UiMutexName = @"Local\ZhonghanTiandao.OcrMiniApp.Ui.v1";

    [STAThread]
    static void Main(string[] args)
    {
        // Headless multi-select verification (no UI)
        if (args.Any(a => a.Equals("--verify", StringComparison.OrdinalIgnoreCase)))
        {
            Environment.Exit(RunVerify(args));
            return;
        }

        // Headless OCR + Word export verification
        if (args.Any(a => a.Equals("--verify-word", StringComparison.OrdinalIgnoreCase)))
        {
            Environment.Exit(RunVerifyWord(args));
            return;
        }

        // 压力测试：多线程工作队列（与 UI 同一套引擎池策略）
        // OCR智能识别.exe --stress --workers 2 --out D:\out "目录或文件..."
        if (args.Any(a => a.Equals("--stress", StringComparison.OrdinalIgnoreCase)))
        {
            Environment.Exit(RunStress(args));
            return;
        }

        var files = ParseInputFiles(args);
        using var uiMutex = new Mutex(initiallyOwned: true, UiMutexName, out var isPrimary);
        if (!isPrimary)
        {
            if (!UiLaunchBroker.SendToPrimary(files, TimeSpan.FromSeconds(6)))
                MessageBox.Show("已有 OCR 窗口正在启动，但文件交接失败，请稍后重试。",
                    "中翰 OCR 智能识别", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }

        using var broker = new UiLaunchBroker();
        broker.Start(files);
        // DOpus 会为每个选中文件各启动一次。等待短暂静默后再建窗，形成一个有序队列。
        files = broker.CollectInitial(TimeSpan.FromMilliseconds(650), TimeSpan.FromMilliseconds(2200)).ToList();

        ApplicationConfiguration.Initialize();
        // PerMonitorV2：高分屏更清晰，减少缩放导致的压字/模糊
        Application.SetHighDpiMode(HighDpiMode.PerMonitorV2);
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);

        using var form = new MainForm(files);
        broker.FilesReceived += received => form.ReceiveExternalFiles(received);
        broker.ActivationRequested += () => form.ActivateFromExternalLaunch();
        var late = broker.TakePending();
        if (late.Count > 0) form.ReceiveExternalFiles(late);
        Application.Run(form);
    }

    /// <summary>
    /// 验证：多图片 / 多 PDF / PDF+图片 混合能否全部进入队列并成功识别。
    /// 用法：OCR智能识别.exe --verify --out C:\temp\ocr_verify file1 file2 ...
    /// </summary>
    static int RunVerify(string[] args)
    {
        // WinExe may have no console; log to file + best-effort console
        static void Log(StringBuilder? live, string msg)
        {
            live?.AppendLine(msg);
            try { Console.WriteLine(msg); } catch { /* no console */ }
            Debug.WriteLine(msg);
        }

        var files = new List<string>();
        string? outDir = null;
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i].Equals("--verify", StringComparison.OrdinalIgnoreCase)) continue;
            if (args[i].Equals("--out", StringComparison.OrdinalIgnoreCase) && i + 1 < args.Length)
            {
                outDir = args[++i];
                continue;
            }
            if (args[i].StartsWith("-")) continue;
            var p = args[i].Trim('"');
            if (File.Exists(p) && FileFilters.IsSupported(p))
                files.Add(Path.GetFullPath(p));
            else if (Directory.Exists(p))
                files.AddRange(Directory.EnumerateFiles(p, "*.*", SearchOption.AllDirectories)
                    .Where(FileFilters.IsSupported).Select(Path.GetFullPath));
        }
        files = files.Distinct(StringComparer.OrdinalIgnoreCase).ToList();

        outDir ??= Path.Combine(Path.GetTempPath(), "ocr_verify_" + DateTime.Now.ToString("yyyyMMdd_HHmmss"));
        Directory.CreateDirectory(outDir);
        var liveLog = new StringBuilder();

        if (files.Count == 0)
        {
            Log(liveLog, "FAIL: no supported files");
            File.WriteAllText(Path.Combine(outDir, "verify_report.txt"), liveLog.ToString(), new UTF8Encoding(true));
            return 2;
        }

        int pdf = files.Count(f => Path.GetExtension(f).Equals(".pdf", StringComparison.OrdinalIgnoreCase));
        int img = files.Count - pdf;
        Log(liveLog, $"VERIFY start: total={files.Count} pdf={pdf} image={img}");
        Log(liveLog, $"out={outDir}");

        using var ocr = new OcrService();
        ocr.EnsureReady();
        Log(liveLog, $"licensed={ocr.IsLicensed}");

        int ok = 0, fail = 0;
        var report = new StringBuilder();
        report.AppendLine($"time={DateTime.Now:yyyy-MM-dd HH:mm:ss}");
        report.AppendLine($"total={files.Count}; pdf={pdf}; image={img}; licensed={ocr.IsLicensed}");
        report.AppendLine();

        var swAll = Stopwatch.StartNew();
        for (int i = 0; i < files.Count; i++)
        {
            var f = files[i];
            var type = Path.GetExtension(f).Equals(".pdf", StringComparison.OrdinalIgnoreCase) ? "PDF" : "IMG";
            Log(liveLog, $"[{i + 1}/{files.Count}] {type} {Path.GetFileName(f)}");
            var sw = Stopwatch.StartNew();
            try
            {
                var r = ocr.RecognizeFile(f, CancellationToken.None);
                var txt = Path.Combine(outDir, Path.GetFileNameWithoutExtension(f) + ".txt");
                File.WriteAllText(txt, r.Text, new UTF8Encoding(true));
                ok++;
                var line = $"OK\t{type}\t{Path.GetFileName(f)}\tpages={r.PageCount}\tchars={r.CharCount}\t{sw.Elapsed.TotalSeconds:0.0}s\t{txt}";
                Log(liveLog, "  " + line);
                report.AppendLine(line);
            }
            catch (Exception ex)
            {
                fail++;
                var line = $"FAIL\t{type}\t{Path.GetFileName(f)}\t{ex.Message}";
                Log(liveLog, "  " + line);
                report.AppendLine(line);
            }
        }
        swAll.Stop();
        report.AppendLine();
        report.AppendLine($"summary ok={ok} fail={fail} elapsed={swAll.Elapsed.TotalSeconds:0.0}s");
        report.AppendLine();
        report.AppendLine("--- log ---");
        report.Append(liveLog);
        var reportPath = Path.Combine(outDir, "verify_report.txt");
        File.WriteAllText(reportPath, report.ToString(), new UTF8Encoding(true));
        // also write exit code marker for callers without console
        File.WriteAllText(Path.Combine(outDir, "exitcode.txt"), (fail == 0 && ok == files.Count ? "0" : "1"), Encoding.ASCII);
        Log(liveLog, $"DONE ok={ok} fail={fail} report={reportPath}");

        return fail == 0 && ok == files.Count ? 0 : 1;
    }

    /// <summary>
    /// 验证：OCR + 导出 Word（含表格结构与源文件超链接）。
    /// 用法：OCR智能识别.exe --verify-word --out C:\temp\out file1 [file2...]
    /// </summary>
    static int RunVerifyWord(string[] args)
    {
        static void Log(StringBuilder live, string msg)
        {
            live.AppendLine(msg);
            try { Console.WriteLine(msg); } catch { /* no console */ }
            Debug.WriteLine(msg);
        }

        var files = new List<string>();
        string? outDir = null;
        bool tables = true;
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i].Equals("--verify-word", StringComparison.OrdinalIgnoreCase)) continue;
            if (args[i].Equals("--no-tables", StringComparison.OrdinalIgnoreCase)) { tables = false; continue; }
            if (args[i].Equals("--out", StringComparison.OrdinalIgnoreCase) && i + 1 < args.Length)
            {
                outDir = args[++i];
                continue;
            }
            if (args[i].StartsWith("-")) continue;
            var p = args[i].Trim('"');
            if (File.Exists(p) && FileFilters.IsSupported(p))
                files.Add(Path.GetFullPath(p));
            else if (Directory.Exists(p))
                files.AddRange(Directory.EnumerateFiles(p, "*.*", SearchOption.AllDirectories)
                    .Where(FileFilters.IsSupported).Select(Path.GetFullPath));
        }
        files = files.Distinct(StringComparer.OrdinalIgnoreCase).ToList();
        outDir ??= Path.Combine(Path.GetTempPath(), "ocr_word_" + DateTime.Now.ToString("yyyyMMdd_HHmmss"));
        Directory.CreateDirectory(outDir);
        var live = new StringBuilder();

        if (files.Count == 0)
        {
            Log(live, "FAIL: no supported files");
            File.WriteAllText(Path.Combine(outDir, "verify_word_report.txt"), live.ToString(), new UTF8Encoding(true));
            return 2;
        }

        Log(live, $"VERIFY-WORD start: total={files.Count} tables={tables}");
        Log(live, "out=" + outDir);

        using var ocr = new OcrService();
        ocr.EnsureReady();
        Log(live, "ocrLicensed=" + ocr.IsLicensed);
        WordExport.EnsureWordsLicense();

        var jobs = new List<OcrJob>();
        int ok = 0, fail = 0;
        var swAll = Stopwatch.StartNew();
        for (int i = 0; i < files.Count; i++)
        {
            var f = files[i];
            var job = new OcrJob { FilePath = f, Index = i + 1 };
            Log(live, $"[{i + 1}/{files.Count}] {job.FileType} {job.FileName}");
            var sw = Stopwatch.StartNew();
            try
            {
                var r = ocr.RecognizeFile(f, CancellationToken.None, tables);
                job.ResultText = r.Text;
                job.PageCount = r.PageCount;
                job.Pages = r.Pages;
                job.Tables = r.Tables;
                job.Status = JobStatus.Done;
                job.Message = $"ok pages={r.PageCount} chars={r.CharCount} tables={r.Tables.Count}";
                job.Elapsed = sw.Elapsed;
                ok++;
                Log(live, "  " + job.Message + $" {sw.Elapsed.TotalSeconds:0.0}s");
            }
            catch (Exception ex)
            {
                job.Status = JobStatus.Failed;
                job.Message = ex.Message;
                job.Elapsed = sw.Elapsed;
                fail++;
                Log(live, "  FAIL " + ex.Message);
            }
            jobs.Add(job);
        }

        string? wordPath = null;
        try
        {
            wordPath = Path.Combine(outDir, files.Count == 1
                ? Path.GetFileNameWithoutExtension(files[0]) + "_OCR识别.docx"
                : $"OCR批量识别_{files.Count}个文件.docx");
            WordExport.Export(jobs, wordPath, "verify-word");
            Log(live, "WORD ok size=" + new FileInfo(wordPath).Length + " path=" + wordPath);
        }
        catch (Exception ex)
        {
            Log(live, "WORD FAIL " + ex.Message);
            fail++;
        }

        swAll.Stop();
        var report = new StringBuilder();
        report.AppendLine($"time={DateTime.Now:yyyy-MM-dd HH:mm:ss}");
        report.AppendLine($"ok={ok} fail={fail} tablesTotal={jobs.Sum(j => j.Tables?.Count ?? 0)} elapsed={swAll.Elapsed.TotalSeconds:0.0}s");
        report.AppendLine("word=" + (wordPath ?? ""));
        report.AppendLine();
        report.Append(live);
        File.WriteAllText(Path.Combine(outDir, "verify_word_report.txt"), report.ToString(), new UTF8Encoding(true));
        File.WriteAllText(Path.Combine(outDir, "exitcode.txt"), (fail == 0 ? "0" : "1"), Encoding.ASCII);
        Log(live, $"DONE ok={ok} fail={fail}");
        return fail == 0 ? 0 : 1;
    }

    /// <summary>
    /// 压力测试：固定引擎池 + 工作队列并排识别 + 导出 Word。
    /// </summary>
    static int RunStress(string[] args)
    {
        static void Log(StringBuilder live, string msg)
        {
            var line = $"[{DateTime.Now:HH:mm:ss}] {msg}";
            live.AppendLine(line);
            try { Console.WriteLine(line); } catch { }
            Debug.WriteLine(line);
            try
            {
                // 同步刷到同目录 progress.log（若 out 已创建则主循环也会写）
            }
            catch { }
        }

        var files = new List<string>();
        string? outDir = null;
        int workers = OcrService.RecommendedParallelism;
        bool tables = false;
        bool exportWord = true;
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i].Equals("--stress", StringComparison.OrdinalIgnoreCase)) continue;
            if (args[i].Equals("--no-tables", StringComparison.OrdinalIgnoreCase)) { tables = false; continue; }
            if (args[i].Equals("--tables", StringComparison.OrdinalIgnoreCase)) { tables = true; continue; }
            if (args[i].Equals("--no-word", StringComparison.OrdinalIgnoreCase)) { exportWord = false; continue; }
            if (args[i].Equals("--workers", StringComparison.OrdinalIgnoreCase) && i + 1 < args.Length)
            {
                if (int.TryParse(args[++i], out var w)) workers = Math.Clamp(w, 1, 4);
                continue;
            }
            if (args[i].Equals("--out", StringComparison.OrdinalIgnoreCase) && i + 1 < args.Length)
            {
                outDir = args[++i];
                continue;
            }
            if (args[i].StartsWith("-")) continue;
            var p = args[i].Trim('"');
            if (File.Exists(p) && FileFilters.IsSupported(p))
                files.Add(Path.GetFullPath(p));
            else if (Directory.Exists(p))
                files.AddRange(Directory.EnumerateFiles(p, "*.*", SearchOption.AllDirectories)
                    .Where(FileFilters.IsSupported).Select(Path.GetFullPath));
        }
        files = files.Distinct(StringComparer.OrdinalIgnoreCase).OrderBy(f => f, StringComparer.OrdinalIgnoreCase).ToList();
        outDir ??= Path.Combine(Path.GetTempPath(), "ocr_stress_" + DateTime.Now.ToString("yyyyMMdd_HHmmss"));
        Directory.CreateDirectory(outDir);
        var live = new StringBuilder();
        var progressPath = Path.Combine(outDir, "progress.log");

        void LogP(string msg)
        {
            Log(live, msg);
            try { File.AppendAllText(progressPath, $"[{DateTime.Now:HH:mm:ss}] {msg}\r\n", new UTF8Encoding(true)); } catch { }
        }

        if (files.Count == 0)
        {
            LogP("FAIL: no files");
            File.WriteAllText(Path.Combine(outDir, "stress_report.txt"), live.ToString(), new UTF8Encoding(true));
            return 2;
        }

        LogP($"STRESS start total={files.Count} workers={workers} tables={tables} word={exportWord}");
        LogP("out=" + outDir);

        using var ocr = new OcrService();
        ocr.EnsureReady(workers);
        LogP("licensed=" + ocr.IsLicensed + " pool=" + ocr.PoolSize);
        if (exportWord) WordExport.EnsureWordsLicense();

        var jobs = new OcrJob[files.Count];
        for (int i = 0; i < files.Count; i++)
            jobs[i] = new OcrJob { FilePath = files[i], Index = i + 1, Status = JobStatus.Waiting, Message = "排队" };

        var queue = new System.Collections.Concurrent.ConcurrentQueue<int>();
        for (int i = 0; i < jobs.Length; i++) queue.Enqueue(i);

        int ok = 0, fail = 0, completed = 0;
        var swAll = Stopwatch.StartNew();
        var cts = new CancellationTokenSource();

        var workerTasks = new Task[workers];
        for (int w = 0; w < workers; w++)
        {
            int wid = w + 1;
            workerTasks[w] = Task.Run(() =>
            {
                while (queue.TryDequeue(out int idx))
                {
                    var job = jobs[idx];
                    job.Status = JobStatus.Running;
                    job.Message = "识别中";
                    var sw = Stopwatch.StartNew();
                    try
                    {
                        var r = ocr.RecognizeFile(job.FilePath, cts.Token, tables);
                        job.ResultText = r.Text;
                        job.Pages = r.Pages;
                        job.Tables = r.Tables;
                        job.PageCount = r.PageCount;
                        job.Elapsed = sw.Elapsed;
                        job.Status = JobStatus.Done;
                        job.Message = $"ok pages={r.PageCount} chars={r.CharCount}";
                        Interlocked.Increment(ref ok);
                        var c = Interlocked.Increment(ref completed);
                        LogP($"OK [{c}/{jobs.Length}] w{wid} {job.FileName} pages={r.PageCount} chars={r.CharCount} {sw.Elapsed.TotalSeconds:0.0}s");
                        // 单文件文本落地，便于核对
                        try
                        {
                            File.WriteAllText(Path.Combine(outDir, Path.GetFileNameWithoutExtension(job.FileName) + ".txt"),
                                r.Text, new UTF8Encoding(true));
                        }
                        catch { /* ignore */ }
                    }
                    catch (Exception ex)
                    {
                        job.Status = JobStatus.Failed;
                        job.Message = ex.Message;
                        job.Elapsed = sw.Elapsed;
                        Interlocked.Increment(ref fail);
                        var c = Interlocked.Increment(ref completed);
                        LogP($"FAIL [{c}/{jobs.Length}] w{wid} {job.FileName} {ex.Message}");
                    }
                }
            });
        }

        Task.WaitAll(workerTasks);
        swAll.Stop();

        string? wordPath = null;
        if (exportWord)
        {
            try
            {
                wordPath = Path.Combine(outDir, $"OCR压力测试_{jobs.Length}个文件.docx");
                WordExport.Export(jobs.ToList(), wordPath, $"stress workers={workers}");
                LogP("WORD ok size=" + new FileInfo(wordPath).Length);
            }
            catch (Exception ex)
            {
                LogP("WORD FAIL " + ex.Message);
                fail++;
            }
        }

        var report = new StringBuilder();
        report.AppendLine($"time={DateTime.Now:yyyy-MM-dd HH:mm:ss}");
        report.AppendLine($"total={jobs.Length} ok={ok} fail={fail} workers={workers} tables={tables}");
        report.AppendLine($"elapsed_sec={swAll.Elapsed.TotalSeconds:0.0}");
        report.AppendLine("word=" + (wordPath ?? ""));
        report.AppendLine();
        foreach (var j in jobs)
            report.AppendLine($"{j.StatusText}\t{j.FileName}\tpages={j.PageCount}\t{j.Elapsed.TotalSeconds:0.0}s\t{j.Message}");
        report.AppendLine();
        report.AppendLine("--- log ---");
        report.Append(live);
        File.WriteAllText(Path.Combine(outDir, "stress_report.txt"), report.ToString(), new UTF8Encoding(true));
        File.WriteAllText(Path.Combine(outDir, "exitcode.txt"), (fail == 0 && ok == jobs.Length ? "0" : "1"), Encoding.ASCII);
        LogP($"DONE ok={ok} fail={fail} elapsed={swAll.Elapsed.TotalSeconds:0.0}s");
        return fail == 0 && ok == jobs.Length ? 0 : 1;
    }

    /// <summary>
    /// Explorer multi-select (MultiSelectModel=Player) passes multiple paths as args.
    /// Supports mixed PDF + images in one invocation.
    /// </summary>
    public static List<string> ParseInputFiles(string[] args)
    {
        var list = new List<string>();
        if (args.Length == 0) return list;

        if (args.Any(a => a.Equals("--register", StringComparison.OrdinalIgnoreCase)
                       || a.Equals("/register", StringComparison.OrdinalIgnoreCase)))
        {
            try
            {
                ShellMenu.Install(Application.ExecutablePath);
                MessageBox.Show(
                    "已安装资源管理器右键菜单：「中翰OCR识别」\n\n" +
                    "支持多选：多个图片 / 多个PDF / PDF+图片混合。",
                    "OCR智能识别", MessageBoxButtons.OK, MessageBoxIcon.Information);
            }
            catch (Exception ex)
            {
                MessageBox.Show("安装右键菜单失败：\n" + ex.Message, "OCR智能识别",
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            Environment.Exit(0);
        }

        if (args.Any(a => a.Equals("--unregister", StringComparison.OrdinalIgnoreCase)
                       || a.Equals("/unregister", StringComparison.OrdinalIgnoreCase)))
        {
            try
            {
                ShellMenu.Uninstall();
                MessageBox.Show("已卸载资源管理器右键菜单。", "OCR智能识别",
                    MessageBoxButtons.OK, MessageBoxIcon.Information);
            }
            catch (Exception ex)
            {
                MessageBox.Show("卸载失败：\n" + ex.Message, "OCR智能识别",
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            Environment.Exit(0);
        }

        bool takeAll = false;
        foreach (var a in args)
        {
            if (a.Equals("--files", StringComparison.OrdinalIgnoreCase) ||
                a.Equals("-f", StringComparison.OrdinalIgnoreCase))
            {
                takeAll = true;
                continue;
            }
            if (a.Equals("--verify", StringComparison.OrdinalIgnoreCase) ||
                a.Equals("--verify-word", StringComparison.OrdinalIgnoreCase) ||
                a.Equals("--stress", StringComparison.OrdinalIgnoreCase) ||
                a.Equals("--no-tables", StringComparison.OrdinalIgnoreCase) ||
                a.Equals("--tables", StringComparison.OrdinalIgnoreCase) ||
                a.Equals("--no-word", StringComparison.OrdinalIgnoreCase) ||
                a.Equals("--workers", StringComparison.OrdinalIgnoreCase) ||
                a.Equals("--out", StringComparison.OrdinalIgnoreCase))
                continue;
            if (a.StartsWith("-") && !takeAll) continue;

            var path = a.Trim('"');
            if (string.IsNullOrWhiteSpace(path)) continue;
            if (File.Exists(path) && FileFilters.IsSupported(path))
                list.Add(Path.GetFullPath(path));
            else if (Directory.Exists(path))
                list.AddRange(Directory.EnumerateFiles(path, "*.*", SearchOption.AllDirectories)
                    .Where(FileFilters.IsSupported)
                    .Select(Path.GetFullPath));
        }
        return list.Distinct(StringComparer.OrdinalIgnoreCase).ToList();
    }
}

internal static class FileFilters
{
    public static readonly HashSet<string> Exts = new(StringComparer.OrdinalIgnoreCase)
    {
        ".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif", ".webp", ".jfif"
    };

    public static bool IsSupported(string path)
        => Exts.Contains(Path.GetExtension(path));

    public static string OpenDialogFilter =>
        "可识别文件（PDF+图片可混合多选）|*.pdf;*.png;*.jpg;*.jpeg;*.bmp;*.tif;*.tiff;*.gif;*.webp;*.jfif|" +
        "PDF|*.pdf|图片|*.png;*.jpg;*.jpeg;*.bmp;*.tif;*.tiff;*.gif;*.webp;*.jfif|所有文件|*.*";
}
