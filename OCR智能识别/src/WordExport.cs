using Aspose.Words;
using Aspose.Words.Tables;
using System.Drawing;
using System.IO.Compression;
using System.Text;
using System.Xml.Linq;

namespace OcrMiniApp;

/// <summary>
/// 将 OCR 结果导出为 Word：正文 + 真表格 + 源文件超链接（便于点开核对）。
/// </summary>
internal static class WordExport
{
    private static bool _wordsLicensed;

    /// <summary>
    /// 占位链接前缀（纯 ASCII）。Aspose 直接保存中文 file:/// 会损坏链接，
    /// 先写入占位 URL，保存后再把 package 关系改成 Word 可识别的 Unicode file URI。
    /// </summary>
    private const string LinkPlaceholderHost = "https://ocr-local-link.invalid/";

    public static void EnsureWordsLicense()
    {
        if (_wordsLicensed) return;
        var candidates = new[]
        {
            Path.Combine(AppContext.BaseDirectory, "Aspose.Total.NET.lic"),
            Path.Combine(AppContext.BaseDirectory, "lic", "Aspose.Total.NET.lic"),
        };
        foreach (var p in candidates)
        {
            if (!File.Exists(p)) continue;
            try
            {
                var lic = new License();
                lic.SetLicense(p);
                _wordsLicensed = true;
                return;
            }
            catch { /* next */ }
        }
    }

    public static string Export(IReadOnlyList<OcrJob> jobs, string outputPath, string strategyNote)
    {
        EnsureWordsLicense();

        var doc = new Document();
        var builder = new DocumentBuilder(doc);
        // token -> Word-compatible Unicode file URI
        var linkMap = new Dictionary<string, string>(StringComparer.Ordinal);

        // 页面边距稍紧，便于打印
        var section = doc.FirstSection;
        section.PageSetup.LeftMargin = ConvertUtil.MillimeterToPoint(18);
        section.PageSetup.RightMargin = ConvertUtil.MillimeterToPoint(18);
        section.PageSetup.TopMargin = ConvertUtil.MillimeterToPoint(16);
        section.PageSetup.BottomMargin = ConvertUtil.MillimeterToPoint(16);

        WriteHeader(builder, jobs, strategyNote);
        WriteSourceIndex(builder, jobs, linkMap);

        builder.InsertBreak(BreakType.ParagraphBreak);
        builder.ParagraphFormat.ClearFormatting();
        builder.Font.ClearFormatting();
        builder.Font.Name = "微软雅黑";
        builder.Font.Size = 14;
        builder.Font.Bold = true;
        builder.Font.Color = Color.FromArgb(30, 40, 60);
        builder.Writeln("二、识别正文");
        builder.Font.Bold = false;
        builder.Font.Size = 9;
        builder.Font.Color = Color.FromArgb(100, 110, 130);
        builder.Writeln("说明：每个文件块标题旁有「打开原件」链接，Ctrl+单击即可打开 PDF/图片核对。表格为结构识别结果，复杂版式请以原件为准。");
        builder.Writeln("");

        int total = jobs.Count;
        for (int i = 0; i < total; i++)
        {
            var job = jobs[i];
            WriteFileBlock(builder, job, i + 1, total, linkMap);
        }

        WriteFooter(builder, jobs);

        var dir = Path.GetDirectoryName(outputPath);
        if (!string.IsNullOrEmpty(dir))
            Directory.CreateDirectory(dir);

        doc.Save(outputPath, SaveFormat.Docx);

        // 关键：把占位 URL 替换为 Word 可识别的 Unicode file URI（支持中文路径）。
        // 失败必须中止导出，不能把带坏链接的 Word 当成成功结果交付。
        PatchDocxHyperlinkTargets(outputPath, linkMap);

        return outputPath;
    }

    private static void WriteHeader(DocumentBuilder builder, IReadOnlyList<OcrJob> jobs, string strategyNote)
    {
        int pdf = jobs.Count(j => j.FileType == "PDF");
        int img = jobs.Count - pdf;
        int ok = jobs.Count(j => j.Status == JobStatus.Done);
        int fail = jobs.Count(j => j.Status == JobStatus.Failed);
        int tableCount = jobs.Sum(j => j.Tables?.Count ?? 0);

        builder.ParagraphFormat.ClearFormatting();
        builder.Font.ClearFormatting();
        builder.Font.Name = "微软雅黑";
        builder.Font.Size = 18;
        builder.Font.Bold = true;
        builder.Font.Color = Color.FromArgb(20, 50, 100);
        builder.ParagraphFormat.Alignment = ParagraphAlignment.Center;
        builder.Writeln("中翰 OCR 智能识别结果");

        builder.Font.Size = 10;
        builder.Font.Bold = false;
        builder.Font.Color = Color.FromArgb(80, 90, 110);
        builder.Writeln($"生成时间：{DateTime.Now:yyyy-MM-dd HH:mm:ss}");
        builder.Writeln($"文件数：{jobs.Count}（PDF {pdf} / 图片 {img}）· 成功 {ok} · 失败 {fail} · 识别表格 {tableCount} 个");
        if (!string.IsNullOrWhiteSpace(strategyNote))
            builder.Writeln($"输出策略：{strategyNote}");
        builder.ParagraphFormat.Alignment = ParagraphAlignment.Left;
        builder.Writeln("");
    }

    private static void WriteSourceIndex(DocumentBuilder builder, IReadOnlyList<OcrJob> jobs, Dictionary<string, string> linkMap)
    {
        builder.ParagraphFormat.ClearFormatting();
        builder.Font.ClearFormatting();
        builder.Font.Name = "微软雅黑";
        builder.Font.Size = 14;
        builder.Font.Bold = true;
        builder.Font.Color = Color.FromArgb(30, 40, 60);
        builder.Writeln("一、源文件索引（点击链接打开原件核对）");

        builder.Font.Size = 10;
        builder.Font.Bold = false;
        builder.Font.Color = Color.FromArgb(50, 56, 70);

        for (int i = 0; i < jobs.Count; i++)
        {
            var job = jobs[i];
            builder.Font.Bold = true;
            builder.Write($"{i + 1}. [{job.FileType}] ");
            builder.Font.Bold = false;
            builder.Write($"{job.FileName}  ");

            WriteFileHyperlink(builder, job.FilePath, "打开原件", linkMap);

            builder.Font.Color = Color.FromArgb(120, 126, 140);
            builder.Font.Size = 9;
            var meta = new StringBuilder();
            meta.Append($"  · 状态:{job.StatusText}");
            if (job.PageCount > 0) meta.Append($" · {job.PageCount}页");
            if (job.Tables is { Count: > 0 }) meta.Append($" · 表格{job.Tables.Count}");
            if (!string.IsNullOrEmpty(job.Message)) meta.Append($" · {job.Message}");
            builder.Writeln(meta.ToString());

            builder.Font.Size = 8;
            builder.Font.Color = Color.FromArgb(140, 145, 160);
            builder.Writeln($"   路径：{job.FilePath}");
            builder.Font.Size = 10;
            builder.Font.Color = Color.FromArgb(50, 56, 70);
        }
        builder.Writeln("");
    }

    private static void WriteFileBlock(DocumentBuilder builder, OcrJob job, int index, int total, Dictionary<string, string> linkMap)
    {
        // 分隔线
        builder.ParagraphFormat.ClearFormatting();
        builder.Font.ClearFormatting();
        builder.Font.Name = "Consolas";
        builder.Font.Size = 9;
        builder.Font.Color = Color.FromArgb(180, 40, 40);
        builder.Writeln(new string('═', 56));

        builder.Font.Name = "微软雅黑";
        builder.Font.Size = 12;
        builder.Font.Bold = true;
        builder.Font.Color = Color.FromArgb(20, 40, 80);
        builder.Write($"【独立文件 {index}/{total}】 {job.FileName}  ");
        builder.Font.Bold = false;
        WriteFileHyperlink(builder, job.FilePath, "打开原件核对", linkMap);
        builder.Writeln("");

        builder.Font.Size = 9;
        builder.Font.Color = Color.FromArgb(70, 80, 100);
        builder.Writeln($"类型：{job.FileType}    格式：{job.ExtLabel}    页数/段数：{job.PageCount}    表格：{job.Tables?.Count ?? 0}");
        builder.Write("源文件完整路径：");
        WriteFileHyperlink(builder, job.FilePath, job.FileName, linkMap);
        builder.Writeln("");
        builder.Font.Color = Color.FromArgb(100, 110, 130);
        builder.Writeln("提示：本块正文属于同一源文件；多页 PDF 用「第 N 页」区分。");
        builder.Writeln("");

        if (job.Status == JobStatus.Failed)
        {
            builder.Font.Color = Color.FromArgb(180, 30, 30);
            builder.Font.Bold = true;
            builder.Writeln("【识别失败】" + (job.Message ?? "未知错误"));
            builder.Font.Bold = false;
            builder.Writeln("");
            return;
        }

        // 分页正文
        var pages = job.Pages;
        if (pages == null || pages.Count == 0)
        {
            // 兼容仅有 ResultText 的情况
            WritePlainText(builder, job.ResultText ?? "");
        }
        else
        {
            foreach (var page in pages)
            {
                builder.Font.Name = "微软雅黑";
                builder.Font.Size = 10;
                builder.Font.Bold = true;
                builder.Font.Color = Color.FromArgb(0, 100, 160);
                if (job.FileType == "PDF")
                    builder.Writeln($"—— 第 {page.PageIndex} 页 / 共 {pages.Count} 页 ——");
                else
                    builder.Writeln(pages.Count == 1
                        ? "—— 图片识别内容 ——"
                        : $"—— 第 {page.PageIndex} 段 ——");
                builder.Font.Bold = false;
                builder.Font.Color = Color.FromArgb(30, 34, 42);
                WritePlainText(builder, page.Text ?? "");
                builder.Writeln("");
            }
        }

        // 表格
        if (job.Tables is { Count: > 0 })
        {
            builder.Font.Name = "微软雅黑";
            builder.Font.Size = 11;
            builder.Font.Bold = true;
            builder.Font.Color = Color.FromArgb(20, 110, 70);
            builder.Writeln($"【结构表格】共 {job.Tables.Count} 个（便于复制到 Excel / 继续编辑）");
            builder.Font.Bold = false;
            builder.Writeln("");

            foreach (var table in job.Tables)
            {
                builder.Font.Size = 9;
                builder.Font.Bold = true;
                builder.Font.Color = Color.FromArgb(40, 90, 60);
                builder.Writeln($"表格 {table.TableIndex}" +
                    (table.PageIndex > 0 ? $"（来源第 {table.PageIndex} 页）" : "") +
                    $" · {table.Rows.Count} 行 × {table.ColumnCount} 列");
                builder.Font.Bold = false;
                InsertWordTable(builder, table);
                builder.Writeln("");
            }
        }
    }

    private static void WritePlainText(DocumentBuilder builder, string text)
    {
        builder.Font.Name = "微软雅黑";
        builder.Font.Size = 10;
        builder.Font.Bold = false;
        builder.Font.Color = Color.FromArgb(30, 34, 42);
        if (string.IsNullOrWhiteSpace(text))
        {
            builder.Font.Color = Color.Gray;
            builder.Writeln("（本页无识别文本）");
            return;
        }

        // 按行写入，避免超长单段
        foreach (var line in text.Replace("\r\n", "\n").Replace('\r', '\n').Split('\n'))
            builder.Writeln(line);
    }

    private static void InsertWordTable(DocumentBuilder builder, OcrTableData data)
    {
        if (data.Rows.Count == 0 || data.ColumnCount == 0) return;

        int rows = data.Rows.Count;
        int cols = data.ColumnCount;

        var table = builder.StartTable();
        for (int r = 0; r < rows; r++)
        {
            var row = data.Rows[r];
            for (int c = 0; c < cols; c++)
            {
                builder.InsertCell();
                builder.CellFormat.Borders.LineStyle = LineStyle.Single;
                builder.CellFormat.Borders.Color = Color.FromArgb(180, 190, 200);
                builder.CellFormat.VerticalAlignment = CellVerticalAlignment.Center;
                builder.CellFormat.LeftPadding = 4;
                builder.CellFormat.RightPadding = 4;
                if (r == 0)
                {
                    builder.CellFormat.Shading.BackgroundPatternColor = Color.FromArgb(235, 245, 255);
                    builder.Font.Bold = true;
                }
                else
                {
                    builder.CellFormat.Shading.BackgroundPatternColor = Color.White;
                    builder.Font.Bold = false;
                }
                builder.Font.Name = "微软雅黑";
                builder.Font.Size = 9;
                builder.Font.Color = Color.FromArgb(30, 34, 42);
                var cellText = c < row.Count ? (row[c] ?? "") : "";
                builder.Write(cellText.Trim());
            }
            builder.EndRow();
        }
        builder.EndTable();

        // 表格后空行
        builder.ParagraphFormat.ClearFormatting();
        builder.Writeln("");
        table.AutoFit(AutoFitBehavior.AutoFitToWindow);
    }

    /// <summary>
    /// 写入可点击本地文件链接。
    /// 先写 ASCII 占位 URL（Aspose 不会弄坏），保存后再 Patch 成 Word 可识别的 Unicode file URI。
    /// </summary>
    private static void WriteFileHyperlink(
        DocumentBuilder builder,
        string filePath,
        string displayText,
        Dictionary<string, string> linkMap)
    {
        if (string.IsNullOrWhiteSpace(filePath))
        {
            builder.Write(displayText);
            return;
        }

        string full;
        try { full = Path.GetFullPath(filePath); }
        catch { full = filePath; }

        var oldColor = builder.Font.Color;
        var oldUnderline = builder.Font.Underline;
        var oldBold = builder.Font.Bold;
        var oldName = builder.Font.Name;
        var oldSize = builder.Font.Size;

        builder.Font.Color = Color.FromArgb(0, 102, 204);
        builder.Font.Underline = Underline.Single;
        builder.Font.Bold = false;
        builder.Font.Name = "微软雅黑";

        try
        {
            var token = Guid.NewGuid().ToString("N");
            var placeholder = LinkPlaceholderHost + token;
            var fileUri = ToWordFileUri(full);
            linkMap[token] = fileUri;
            // 占位必须是纯 ASCII，否则 Aspose 写 rels 时会丢中文
            builder.InsertHyperlink(displayText, placeholder, false);
        }
        catch
        {
            builder.Write(displayText + "  路径: " + full);
        }

        builder.Font.Color = oldColor;
        builder.Font.Underline = oldUnderline;
        builder.Font.Bold = oldBold;
        builder.Font.Name = oldName;
        builder.Font.Size = oldSize;
    }

    /// <summary>
    /// 生成 Word 能正确解析的本地文件 URI。
    /// 中文必须保留为 Unicode；只转义会影响 URI 语义的 ASCII 字符。
    /// </summary>
    private static string ToWordFileUri(string fullPath)
    {
        fullPath = Path.GetFullPath(fullPath);
        var normalized = fullPath.Replace('\\', '/');
        var uriPath = normalized
            .Replace("%", "%25", StringComparison.Ordinal)
            .Replace("#", "%23", StringComparison.Ordinal)
            .Replace(" ", "%20", StringComparison.Ordinal);

        // UNC: //server/share/file -> file://server/share/file
        return uriPath.StartsWith("//", StringComparison.Ordinal)
            ? "file:" + uriPath
            : "file:///" + uriPath;
    }

    /// <summary>
    /// 打开 docx 包，用结构化 XML 修改精确的 Relationship Target。
    /// 修改前后都校验数量，避免导出一份看似成功、实际仍含占位链接的 Word。
    /// </summary>
    private static void PatchDocxHyperlinkTargets(string docxPath, Dictionary<string, string> linkMap)
    {
        if (linkMap.Count == 0) return;
        if (!File.Exists(docxPath))
            throw new FileNotFoundException("待修补超链接的 Word 文件不存在。", docxPath);

        XNamespace relNs = "http://schemas.openxmlformats.org/package/2006/relationships";
        var patchedDocuments = new List<(string EntryName, XDocument Document)>();
        var matchedTokens = new HashSet<string>(StringComparer.Ordinal);
        var patchedCount = 0;

        // 第一阶段严格只读：先确认每个 token 都能一一匹配。
        // 任何校验异常都不会以更新模式打开 DOCX，因此失败产物保持字节级不变。
        using (var zip = ZipFile.OpenRead(docxPath))
        {
            // 可能有多份 rels（正文、页眉等）。
            var relEntries = zip.Entries
                .Where(e => e.FullName.StartsWith("word/", StringComparison.OrdinalIgnoreCase)
                            && e.FullName.EndsWith(".rels", StringComparison.OrdinalIgnoreCase))
                .ToList();

            foreach (var entry in relEntries)
            {
                XDocument relationships;
                using (var stream = entry.Open())
                    relationships = XDocument.Load(stream, LoadOptions.PreserveWhitespace);

                var changed = false;
                foreach (var relationship in relationships.Root?.Elements(relNs + "Relationship")
                             ?? Enumerable.Empty<XElement>())
                {
                    var targetAttribute = relationship.Attribute("Target");
                    var target = targetAttribute?.Value;
                    if (target == null ||
                        !target.StartsWith(LinkPlaceholderHost, StringComparison.Ordinal))
                        continue;

                    // Aspose 某些版本会在 URL 末尾补一个斜杠。
                    var token = target[LinkPlaceholderHost.Length..].TrimEnd('/');
                    if (!linkMap.TryGetValue(token, out var fileUri))
                        throw new InvalidDataException($"Word 中出现未知的超链接占位符：{target}");

                    targetAttribute!.Value = fileUri;
                    relationship.SetAttributeValue("TargetMode", "External");
                    matchedTokens.Add(token);
                    patchedCount++;
                    changed = true;
                }

                if (changed)
                    patchedDocuments.Add((entry.FullName, relationships));
            }
        }

        if (patchedCount != linkMap.Count || matchedTokens.Count != linkMap.Count)
        {
            throw new InvalidDataException(
                $"Word 超链接写入不完整：应写入 {linkMap.Count} 个，实际找到 {patchedCount} 个（唯一占位符 {matchedTokens.Count} 个）。");
        }

        // 第二阶段才更新：只有完整校验通过的关系文件会被写回。
        using (var zip = ZipFile.Open(docxPath, ZipArchiveMode.Update))
        {
            foreach (var (entryName, relationships) in patchedDocuments)
            {
                // ZipArchive 不能直接缩短已有 entry，删除后重建可避免残留字节破坏 XML。
                zip.GetEntry(entryName)!.Delete();
                var newEntry = zip.CreateEntry(entryName, CompressionLevel.Optimal);
                using var stream = newEntry.Open();
                using var writer = new StreamWriter(
                    stream,
                    new UTF8Encoding(encoderShouldEmitUTF8Identifier: false));
                relationships.Save(writer, SaveOptions.DisableFormatting);
            }
        }

        ValidatePatchedHyperlinks(docxPath, linkMap.Count);
    }

    private static void ValidatePatchedHyperlinks(string docxPath, int expectedCount)
    {
        XNamespace relNs = "http://schemas.openxmlformats.org/package/2006/relationships";
        var hyperlinkCount = 0;

        using var zip = ZipFile.OpenRead(docxPath);
        foreach (var entry in zip.Entries.Where(e =>
                     e.FullName.StartsWith("word/", StringComparison.OrdinalIgnoreCase) &&
                     e.FullName.EndsWith(".rels", StringComparison.OrdinalIgnoreCase)))
        {
            XDocument relationships;
            using (var stream = entry.Open())
                relationships = XDocument.Load(stream);

            foreach (var relationship in relationships.Root?.Elements(relNs + "Relationship")
                         ?? Enumerable.Empty<XElement>())
            {
                var type = (string?)relationship.Attribute("Type");
                if (type == null || !type.EndsWith("/hyperlink", StringComparison.OrdinalIgnoreCase))
                    continue;

                var target = (string?)relationship.Attribute("Target") ?? "";
                if (target.StartsWith(LinkPlaceholderHost, StringComparison.Ordinal))
                    throw new InvalidDataException("Word 导出后仍残留超链接占位符。");
                if (!target.StartsWith("file:", StringComparison.OrdinalIgnoreCase))
                    continue;

                hyperlinkCount++;
            }
        }

        if (hyperlinkCount != expectedCount)
            throw new InvalidDataException(
                $"Word 超链接校验失败：应有 {expectedCount} 个本地文件链接，实际有 {hyperlinkCount} 个。");
    }

    private static void WriteFooter(DocumentBuilder builder, IReadOnlyList<OcrJob> jobs)
    {
        builder.ParagraphFormat.ClearFormatting();
        builder.Font.ClearFormatting();
        builder.Font.Name = "Consolas";
        builder.Font.Size = 9;
        builder.Font.Color = Color.FromArgb(180, 40, 40);
        builder.Writeln(new string('═', 56));

        builder.Font.Name = "微软雅黑";
        builder.Font.Size = 9;
        builder.Font.Color = Color.FromArgb(100, 110, 130);
        builder.Writeln("");
        builder.Writeln("—— 文档结束 ——");
        builder.Writeln("本结果由「中翰 OCR 智能识别」自动生成。扫描件模糊、印章遮挡、复杂表格可能存在错字，请通过上方链接打开原件核对。");
        builder.Writeln($"合计源文件 {jobs.Count} 个，成功 {jobs.Count(j => j.Status == JobStatus.Done)}，失败 {jobs.Count(j => j.Status == JobStatus.Failed)}。");
    }

    /// <summary>生成合并 TXT（保留旧能力，且在文首写入可打开路径提示）。</summary>
    public static string BuildCombinedTxt(IReadOnlyList<OcrJob> jobs, string strategyNote)
    {
        var sb = new StringBuilder();
        sb.AppendLine("############################################################");
        sb.AppendLine("# 中翰 OCR 批量识别结果（多文件合并）");
        sb.AppendLine($"# 生成时间: {DateTime.Now:yyyy-MM-dd HH:mm:ss}");
        sb.AppendLine($"# 文件数: {jobs.Count}（PDF {jobs.Count(j => j.FileType == "PDF")} / 图片 {jobs.Count(j => j.FileType == "图片")}）");
        sb.AppendLine($"# 输出策略: {strategyNote}");
        sb.AppendLine("# 阅读说明:");
        sb.AppendLine("#   · 【独立文件 N/M】粗线分割 = 不同源文件");
        sb.AppendLine("#   · 「下一页」标记 = 同一 PDF/文件内部的下一页");
        sb.AppendLine("#   · 每个文件块内「路径:」后为完整路径，可复制到资源管理器打开核对");
        sb.AppendLine("############################################################");
        sb.AppendLine();
        sb.AppendLine("======== 源文件索引（复制路径到资源管理器地址栏打开） ========");
        for (int i = 0; i < jobs.Count; i++)
        {
            var j = jobs[i];
            sb.AppendLine($"{i + 1}. [{j.FileType}] {j.FileName}");
            sb.AppendLine($"   {j.FilePath}");
        }
        sb.AppendLine("================================================================");
        sb.AppendLine();

        for (int i = 0; i < jobs.Count; i++)
        {
            var job = jobs[i];
            sb.AppendLine();
            sb.AppendLine("████████████████████████████████████████████████████████████████");
            sb.AppendLine($"【独立文件 {i + 1}/{jobs.Count}】 {job.FileName}");
            sb.AppendLine($"类型: {job.FileType}" + (job.FileType == "PDF"
                ? "（同一文件内多页用「下一页」标记区分）"
                : "（图片/单页文件）"));
            sb.AppendLine($"路径: {job.FilePath}");
            if (job.PageCount > 0)
                sb.AppendLine($"页数/段数: {job.PageCount}");
            if (job.Tables is { Count: > 0 })
                sb.AppendLine($"表格数: {job.Tables.Count}（完整表格结构见 Word 导出）");
            sb.AppendLine("说明: 本分割线以上/以下的「下一页」属于同一文件内部；本【独立文件】块之间是不同源文件。");
            sb.AppendLine("████████████████████████████████████████████████████████████████");
            sb.AppendLine();
            if (job.Status == JobStatus.Failed)
                sb.AppendLine($"【识别失败】{job.Message}");
            else
                sb.AppendLine(job.ResultText ?? "");
            sb.AppendLine();
        }
        return sb.ToString();
    }
}
