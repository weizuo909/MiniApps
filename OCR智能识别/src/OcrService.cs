using System.Collections.Concurrent;
using System.Text;
using Aspose.OCR;

namespace OcrMiniApp;

internal sealed class OcrPageBlock
{
    public int PageIndex { get; init; }
    public string Text { get; init; } = "";
}

internal sealed class OcrTableData
{
    public int PageIndex { get; init; }
    public int TableIndex { get; init; }
    public List<List<string>> Rows { get; init; } = new();
    public int ColumnCount => Rows.Count == 0 ? 0 : Rows.Max(r => r.Count);
}

internal sealed class OcrResult
{
    public string Text { get; init; } = "";
    public int PageCount { get; init; }
    public int CharCount => Text?.Length ?? 0;
    public List<OcrPageBlock> Pages { get; init; } = new();
    public List<OcrTableData> Tables { get; init; } = new();
    public string? Warning { get; init; }
}

/// <summary>
/// 稳定 OCR：固定大小引擎池（不额外 new）、租借阻塞、失败重试一次。
/// 多线程时每个引擎独占使用，避免 Aspose 单实例并发崩溃。
/// </summary>
internal sealed class OcrService : IDisposable
{
    private const string ChineseModelFile = "aspose-ocr-chinese-v2.ocr";
    private const string ResourceMutexName = @"Local\ZhonghanTiandao.OcrMiniApp.Resources.v1";
    private static readonly object ResourceInitGate = new();
    private static bool _resourcesReady;
    private readonly object _initGate = new();
    private readonly ConcurrentBag<AsposeOcr> _pool = new();
    private int _poolSize;
    private bool _licensed;
    private bool _licenseApplied;
    private bool _disposed;

    public bool IsLicensed => _licensed;
    public int PoolSize => _poolSize;
    public static string ResourceCacheDirectory => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "ZhonghanTiandao", "OCR智能识别", "AsposeOcrResources");

    /// <summary>压力场景默认 2；最大 4（再大易 OOM/卡死）。</summary>
    public static int RecommendedParallelism
    {
        get
        {
            int cpu = Math.Max(1, Environment.ProcessorCount);
            return Math.Clamp(cpu <= 4 ? 2 : 2, 1, 4);
        }
    }

    public void EnsureReady(int poolSize = 1)
    {
        poolSize = Math.Clamp(poolSize, 1, 4);
        lock (_initGate)
        {
            if (_disposed) throw new ObjectDisposedException(nameof(OcrService));
            EnsureChineseResources();
            if (!_licenseApplied)
            {
                ApplyLicense();
                _licenseApplied = true;
            }

            while (_poolSize < poolSize)
            {
                _pool.Add(CreateEngine());
                _poolSize++;
            }
        }
    }

    public void EnsureReady() => EnsureReady(1);

    private static AsposeOcr CreateEngine() => new();

    private static void EnsureChineseResources()
    {
        lock (ResourceInitGate)
        {
            if (_resourcesReady) return;
            Directory.CreateDirectory(ResourceCacheDirectory);
            using var processGate = new Mutex(false, ResourceMutexName);
            var owns = false;
            try
            {
                try { owns = processGate.WaitOne(TimeSpan.FromMinutes(3)); }
                catch (AbandonedMutexException) { owns = true; }
                if (!owns) throw new TimeoutException("等待 OCR 中文模型初始化超时");

                var cachedModel = Path.Combine(ResourceCacheDirectory, ChineseModelFile);
                MigrateLegacyModel(cachedModel);
                Resources.SetLocalPath(ResourceCacheDirectory, true);
                Resources.AllowAutomaticDownloads(true);
                if (!File.Exists(cachedModel))
                    Resources.FetchResource(ChineseModelFile);
                if (!File.Exists(cachedModel))
                    throw new FileNotFoundException("OCR 中文模型初始化失败", cachedModel);
                _resourcesReady = true;
            }
            finally
            {
                if (owns) processGate.ReleaseMutex();
            }
        }
    }

    private static void MigrateLegacyModel(string cachedModel)
    {
        try
        {
            var legacy = Path.Combine(Environment.CurrentDirectory, ChineseModelFile);
            if (Path.GetFullPath(legacy).Equals(Path.GetFullPath(cachedModel), StringComparison.OrdinalIgnoreCase) ||
                !File.Exists(legacy)) return;
            if (!File.Exists(cachedModel)) File.Move(legacy, cachedModel);
            else File.Delete(legacy);
        }
        catch { /* 迁移失败不影响专用缓存初始化；绝不再向业务目录写模型 */ }
    }

    private void ApplyLicense()
    {
        var candidates = new[]
        {
            Path.Combine(AppContext.BaseDirectory, "Aspose.Total.NET.lic"),
            Path.Combine(AppContext.BaseDirectory, "lic", "Aspose.Total.NET.lic"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
                @"ZhonghanTiandao\PracticeWorkbench\MiniApps\OCR智能识别\Aspose.Total.NET.lic"),
        };
        foreach (var p in candidates)
        {
            if (!File.Exists(p)) continue;
            try
            {
                var lic = new License();
                lic.SetLicense(p);
                _licensed = lic.IsLicensed;
                return;
            }
            catch { /* next */ }
        }
        _licensed = false;
    }

    /// <summary>从池中租借引擎；池空则等待（绝不无限 new）。</summary>
    private AsposeOcr Rent(CancellationToken ct)
    {
        while (!_disposed)
        {
            ct.ThrowIfCancellationRequested();
            if (_pool.TryTake(out var api))
                return api;
            Thread.Sleep(30);
        }
        throw new ObjectDisposedException(nameof(OcrService));
    }

    private void Return(AsposeOcr api)
    {
        if (_disposed)
        {
            try { api.Dispose(); } catch { /* ignore */ }
            return;
        }
        _pool.Add(api);
    }

    public OcrResult RecognizeFile(string path, CancellationToken ct, bool detectTables = false)
    {
        // 默认不跑表格（大批量更稳）；失败整文件重试 1 次
        Exception? last = null;
        for (int attempt = 1; attempt <= 2; attempt++)
        {
            ct.ThrowIfCancellationRequested();
            try
            {
                return RecognizeOnce(path, ct, detectTables, attempt);
            }
            catch (OperationCanceledException) { throw; }
            catch (Exception ex)
            {
                last = ex;
                try { Thread.Sleep(200 * attempt); } catch { /* ignore */ }
            }
        }
        throw last ?? new Exception("OCR 失败");
    }

    private OcrResult RecognizeOnce(string path, CancellationToken ct, bool detectTables, int attempt)
    {
        EnsureReady(1);
        var ext = Path.GetExtension(path).ToLowerInvariant();
        var settings = new RecognitionSettings
        {
            Language = Language.Chinese,
            UpscaleSmallFont = true,
            AutomaticColorInversion = true,
            // UNIVERSAL 比 TABLE 更稳、更省内存；表格另开可选通道
            DetectAreasMode = DetectAreasMode.UNIVERSAL
        };

        var api = Rent(ct);
        try
        {
            List<OcrPageBlock> pages;
            if (ext == ".pdf")
            {
                using var input = new OcrInput(InputType.PDF, null!);
                input.Add(path);
                var output = api.Recognize(input, settings);
                pages = CollectPages(output, ct);
            }
            else
            {
                using var input = new OcrInput(InputType.SingleImage, null!);
                input.Add(path);
                var output = api.Recognize(input, settings);
                pages = CollectPages(output, ct);
            }

            if (pages.Count == 0)
                pages.Add(new OcrPageBlock { PageIndex = 1, Text = "" });

            var text = BuildPagedText(pages, isPdf: ext == ".pdf");
            var tables = new List<OcrTableData>();
            string? warning = attempt > 1 ? "第2次重试成功" : null;

            if (detectTables)
            {
                try
                {
                    tables = RecognizeTablesSafe(api, path, ext, ct);
                }
                catch (Exception tex)
                {
                    warning = (warning == null ? "" : warning + "；") + "表格识别跳过: " + Truncate(tex.Message, 80);
                }
            }

            return new OcrResult
            {
                Text = text.TrimEnd(),
                PageCount = pages.Count,
                Pages = pages,
                Tables = tables,
                Warning = warning
            };
        }
        finally
        {
            Return(api);
        }
    }

    private static List<OcrPageBlock> CollectPages(OcrOutput output, CancellationToken ct)
    {
        var pages = new List<OcrPageBlock>();
        foreach (RecognitionResult r in output)
        {
            ct.ThrowIfCancellationRequested();
            pages.Add(new OcrPageBlock
            {
                PageIndex = pages.Count + 1,
                Text = r.RecognitionText ?? ""
            });
        }
        return pages;
    }

    private static List<OcrTableData> RecognizeTablesSafe(AsposeOcr api, string path, string ext, CancellationToken ct)
    {
        // 表格仅对图片更稳；PDF 大文件跳过结构表，避免二次全量识别拖垮
        if (ext == ".pdf")
            return new List<OcrTableData>();

        InputType inputType = InputType.SingleImage;
        using var input = new OcrInput(inputType, null!);
        input.Add(path);
        var tablePages = api.RecognizeTables(input, Language.Chinese);
        ct.ThrowIfCancellationRequested();

        var result = new List<OcrTableData>();
        if (tablePages == null) return result;

        int pageNo = 0;
        foreach (OCRTablePage page in tablePages)
        {
            pageNo++;
            if (page?.Tables == null) continue;
            foreach (OCRTable table in page.Tables)
            {
                if (table?.Rows == null) continue;
                var data = new OcrTableData
                {
                    PageIndex = pageNo,
                    TableIndex = table.TableIndex + 1,
                    Rows = ConvertTableRows(table)
                };
                if (data.Rows.Count > 0 && data.ColumnCount > 0)
                    result.Add(data);
            }
        }
        return result;
    }

    private static List<List<string>> ConvertTableRows(OCRTable table)
    {
        var rows = new List<List<string>>();
        int maxCol = 0;
        var raw = new List<List<(int Col, string Text)>>();

        foreach (OCRTableRow row in table.Rows)
        {
            var cells = new List<(int Col, string Text)>();
            if (row?.Cells != null)
            {
                foreach (OCRTableCell cell in row.Cells)
                {
                    if (cell == null) continue;
                    cells.Add((cell.ColumnIndex, cell.Text ?? ""));
                    if (cell.ColumnIndex + 1 > maxCol) maxCol = cell.ColumnIndex + 1;
                }
            }
            raw.Add(cells);
        }

        if (maxCol <= 0) maxCol = 1;
        foreach (var cells in raw)
        {
            var line = Enumerable.Repeat("", maxCol).ToList();
            foreach (var (col, text) in cells)
            {
                if (col >= 0 && col < maxCol)
                {
                    if (string.IsNullOrEmpty(line[col])) line[col] = text;
                    else if (!string.IsNullOrEmpty(text)) line[col] = line[col] + " " + text;
                }
            }
            if (line.All(string.IsNullOrWhiteSpace)) continue;
            rows.Add(line);
        }
        return rows;
    }

    private static string BuildPagedText(List<OcrPageBlock> pages, bool isPdf)
    {
        var sb = new StringBuilder(Math.Min(256 * 1024, pages.Sum(p => (p.Text?.Length ?? 0) + 64) + 256));
        int total = pages.Count;
        for (int i = 0; i < total; i++)
        {
            if (isPdf)
            {
                if (i == 0)
                    sb.AppendLine($">>>>>>>> 第 1 页 / 共 {total} 页（同一PDF文件内） <<<<<<<<");
                else
                    sb.AppendLine($">>>>>>>> 下一页 · 第 {i + 1} 页 / 共 {total} 页（同一PDF文件内） <<<<<<<<");
            }
            else
            {
                if (i == 0)
                    sb.AppendLine(">>>>>>>> 图片内容（单文件） <<<<<<<<");
                else
                    sb.AppendLine($">>>>>>>> 下一页 · 第 {i + 1} 段（同一图片文件内） <<<<<<<<");
            }
            sb.AppendLine(pages[i].Text);
            sb.AppendLine();
        }
        return sb.ToString();
    }

    private static string Truncate(string s, int n)
        => string.IsNullOrEmpty(s) ? s : (s.Length <= n ? s : s[..n] + "…");

    public void Dispose()
    {
        if (_disposed) return;
        _disposed = true;
        while (_pool.TryTake(out var api))
        {
            try { api.Dispose(); } catch { /* ignore */ }
        }
    }
}

internal enum JobStatus
{
    Waiting,
    Running,
    Done,
    Failed,
    Cancelled
}

internal sealed class OcrJob
{
    public int Index { get; set; }
    public string FilePath { get; init; } = "";
    public string FileName => Path.GetFileName(FilePath);
    public string FileType
    {
        get
        {
            var ext = Path.GetExtension(FilePath).ToLowerInvariant();
            return ext == ".pdf" ? "PDF" : "图片";
        }
    }
    public string ExtLabel => Path.GetExtension(FilePath).TrimStart('.').ToUpperInvariant();
    public string SizeText
    {
        get
        {
            try
            {
                var len = new FileInfo(FilePath).Length;
                if (len < 1024) return $"{len} B";
                if (len < 1024 * 1024) return $"{len / 1024.0:0.#} KB";
                return $"{len / (1024.0 * 1024.0):0.##} MB";
            }
            catch { return "-"; }
        }
    }
    public JobStatus Status { get; set; } = JobStatus.Waiting;
    public string StatusText => Status switch
    {
        JobStatus.Waiting => "等待",
        JobStatus.Running => "识别中",
        JobStatus.Done => "完成",
        JobStatus.Failed => "失败",
        JobStatus.Cancelled => "已取消",
        _ => Status.ToString()
    };
    public string Message { get; set; } = "";
    public string? ResultText { get; set; }
    public string? OutputTxtPath { get; set; }
    public string? OutputWordPath { get; set; }
    public List<OcrPageBlock> Pages { get; set; } = new();
    public List<OcrTableData> Tables { get; set; } = new();
    public int PageCount { get; set; }
    public TimeSpan Elapsed { get; set; }
    public string ElapsedText => Elapsed == TimeSpan.Zero && Status == JobStatus.Waiting
        ? ""
        : Elapsed.TotalSeconds < 60
            ? $"{Elapsed.TotalSeconds:0.0}s"
            : $"{(int)Elapsed.TotalMinutes}:{Elapsed.Seconds:D2}";
}
