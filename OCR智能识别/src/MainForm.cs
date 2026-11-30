using System.Collections.Concurrent;
using System.Diagnostics;

namespace OcrMiniApp;

/// <summary>
/// v1.5.1：识别与导出分离；识别完成后由用户点击“导出Word”才写入文件。
/// </summary>
public sealed class MainForm : Form
{
    /// <summary>UI 色板：随系统亮/暗色切换，保证底色与字体对比清晰。</summary>
    private static class C
    {
        public static Color Bg;
        public static Color Card;
        public static Color Line;
        public static Color Text;
        public static Color Muted;
        public static Color Primary;
        public static Color PrimarySoft;
        public static Color ProgBorder;
        public static Color Ok;
        public static Color Bad;
        public static Color BadSoft;
        public static Color Warn;
        public static Color RowAlt;
        public static Color InputBg;

        public static bool IsSystemDark()
        {
            try
            {
                using var key = Microsoft.Win32.Registry.CurrentUser.OpenSubKey(
                    @"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize");
                var v = key?.GetValue("AppsUseLightTheme");
                return v is int i && i == 0;
            }
            catch
            {
                return false;
            }
        }

        public static void ApplyTheme(bool dark)
        {
            if (dark)
            {
                Bg = Color.FromArgb(11, 18, 32);
                Card = Color.FromArgb(17, 24, 39);
                Line = Color.FromArgb(51, 65, 85);
                Text = Color.FromArgb(248, 250, 252);
                Muted = Color.FromArgb(148, 163, 184);
                Primary = Color.FromArgb(96, 165, 250);
                PrimarySoft = Color.FromArgb(30, 58, 95);
                ProgBorder = Color.FromArgb(59, 130, 246);
                Ok = Color.FromArgb(34, 197, 94);
                Bad = Color.FromArgb(248, 113, 113);
                BadSoft = Color.FromArgb(127, 29, 29);
                Warn = Color.FromArgb(251, 191, 36);
                RowAlt = Color.FromArgb(15, 23, 42);
                InputBg = Color.FromArgb(15, 23, 42);
            }
            else
            {
                Bg = Color.FromArgb(245, 247, 250);
                Card = Color.White;
                Line = Color.FromArgb(226, 232, 240);
                Text = Color.FromArgb(15, 23, 42);
                Muted = Color.FromArgb(100, 116, 139);
                Primary = Color.FromArgb(37, 99, 235);
                PrimarySoft = Color.FromArgb(239, 246, 255);
                ProgBorder = Color.FromArgb(191, 219, 254);
                Ok = Color.FromArgb(5, 150, 105);
                Bad = Color.FromArgb(220, 38, 38);
                BadSoft = Color.FromArgb(254, 242, 242);
                Warn = Color.FromArgb(217, 119, 6);
                RowAlt = Color.FromArgb(248, 250, 252);
                InputBg = Color.White;
            }
        }
    }

    private const int PreviewMaxChars = 60000;

    private readonly BindingSource _binding = new();
    private readonly List<OcrJob> _jobs = new();
    private readonly OcrService _ocr = new();
    private readonly ConcurrentQueue<int> _dirtyRows = new();
    private readonly object _statLock = new();
    private readonly float _uiScale;

    private CancellationTokenSource? _cts;
    private System.Windows.Forms.Timer? _uiTimer;
    private bool _running;
    private int _done, _fail, _completed, _totalSteps, _runningCount;
    private string _progressText = "就绪";
    private string _statusText = "";
    private string? _lastWordPath;
    private string? _lastTxtPath;
    private volatile bool _uiNeedsSummary;
    private readonly List<string> _deferredExternalFiles = new();

    private DataGridView _grid = null!;
    private TextBox _preview = null!;
    private Label _previewTitle = null!;
    private ProgressBar _bar = null!;
    private Label _pct = null!;
    private Label _progressLine = null!;
    private Label _statusLine = null!;
    private Label _summary = null!;
    private ComboBox _outputMode = null!;
    private TextBox _outputDir = null!;
    private NumericUpDown _workers = null!;
    private Button _btnStart = null!;
    private Button _btnStop = null!;
    private Button _btnExport = null!;
    private Button _btnShell = null!;
    private CheckBox _chkTables = null!;
    private CheckBox _chkOpen = null!;
    private CheckBox _chkAuto = null!;
    private SplitContainer _split = null!;

    public MainForm(IEnumerable<string>? initialFiles = null)
    {
        C.ApplyTheme(C.IsSystemDark());

        Text = "中翰 OCR 智能识别";
        AutoScaleMode = AutoScaleMode.Dpi;
        Font = new Font("Microsoft YaHei UI", 9F);
        BackColor = C.Bg;
        ForeColor = C.Text;
        StartPosition = FormStartPosition.CenterScreen;
        using (var dpiProbe = Graphics.FromHwnd(IntPtr.Zero))
            _uiScale = Math.Clamp(dpiProbe.DpiY / 96F, 1F, 4F);
        var wa = Screen.PrimaryScreen?.WorkingArea ?? new Rectangle(0, 0, 1400, 900);
        MinimumSize = new Size(
            Math.Min(wa.Width, Math.Max(1100, UiPx(760))),
            700);
        Size = new Size(
            Math.Clamp((int)(wa.Width * 0.8), 1100, 1500),
            Math.Clamp((int)(wa.Height * 0.82), 700, 950));
        AllowDrop = true;
        DoubleBuffered = true;
        KeyPreview = true;

        try
        {
            var ico = Path.Combine(AppContext.BaseDirectory, "OCR智能识别.ico");
            if (!File.Exists(ico)) ico = Path.Combine(AppContext.BaseDirectory, "assets", "app.ico");
            if (File.Exists(ico)) Icon = new Icon(ico);
        }
        catch { /* ignore */ }

        BuildUi();
        Wire();

        _uiTimer = new System.Windows.Forms.Timer { Interval = 250 };
        _uiTimer.Tick += (_, _) => PumpUi();
        _uiTimer.Start();

        var launchFiles = initialFiles?.ToList() ?? new List<string>();
        if (launchFiles.Count > 0)
        {
            AddFiles(launchFiles);
            _workers.Value = 1;      // 右键批量按队列顺序逐个识别，避免模型/内存争抢
            _outputMode.SelectedIndex = 0;
            _chkAuto.Checked = true;
            Shown += async (_, _) =>
            {
                if (_jobs.Count > 0 && _chkAuto.Checked)
                    await RunAsync();
            };
        }

        UpdateShellText();
        RefreshSummary();
        SetProgressUi(0, 1, "就绪 · 左队列 / 右预览 · 并排识别稳定优先");
    }

    // ===================== UI：Dock 固定高度，杜绝 AutoSize 挤爆内容区 =====================

    private void BuildUi()
    {
        // 顶栏按实际 DPI 计算高度，内容区 Fill —— 高分屏下也不裁切文字
        var top = new Panel
        {
            Dock = DockStyle.Top,
            BackColor = C.Bg,
            Padding = new Padding(12, UiPx(8), 12, UiPx(6))
        };

        // 第1行：标题
        var title = new Label
        {
            Dock = DockStyle.Top,
            Height = UiPx(30),
            Text = "中翰 OCR 智能识别  v1.5.1",
            Font = new Font("Microsoft YaHei UI", 13F, FontStyle.Bold),
            ForeColor = C.Text,
            TextAlign = ContentAlignment.MiddleLeft
        };

        // 第2行：按钮
        var bar = new FlowLayoutPanel
        {
            Dock = DockStyle.Top,
            Height = UiPx(38),
            WrapContents = false,
            Padding = new Padding(0, UiPx(2), 0, UiPx(2)),
            BackColor = C.Bg
        };
        bar.Controls.Add(Btn("添加文件", (_, _) => OnAddFiles()));
        bar.Controls.Add(Btn("添加文件夹", (_, _) => OnAddFolder()));
        bar.Controls.Add(Btn("移除", (_, _) => OnRemove()));
        bar.Controls.Add(Btn("清空", (_, _) => OnClear()));
        _btnStart = Btn("开始识别", async (_, _) => await RunAsync(), primary: true);
        _btnStop = Btn("停止", (_, _) => _cts?.Cancel(), danger: true);
        _btnStop.Enabled = false;
        bar.Controls.Add(_btnStart);
        bar.Controls.Add(_btnStop);
        _btnExport = Btn("导出Word", (_, _) => OnExportWord());
        bar.Controls.Add(_btnExport);
        bar.Controls.Add(Btn("输出目录", (_, _) => OpenOut()));
        _btnShell = Btn("右键菜单", (_, _) => OnShell());
        bar.Controls.Add(_btnShell);

        // 第3行：选项（固定高，控件不叠字）
        var opt = new FlowLayoutPanel
        {
            Dock = DockStyle.Top,
            Height = UiPx(44),
            BackColor = C.Card,
            Padding = new Padding(8, UiPx(4), 8, UiPx(4)),
            FlowDirection = FlowDirection.LeftToRight,
            WrapContents = false,
            AutoScroll = false
        };
        opt.Paint += (_, e) =>
        {
            using var p = new Pen(C.Line);
            e.Graphics.DrawRectangle(p, 0, 0, opt.Width - 1, opt.Height - 1);
        };

        Label OptLabel(string text) => new()
        {
            Text = text,
            AutoSize = true,
            ForeColor = C.Muted,
            Margin = new Padding(0, UiPx(8), 6, 0)
        };

        var lblOut = OptLabel("输出");
        _outputMode = new ComboBox
        {
            DropDownStyle = ComboBoxStyle.DropDownList,
            Width = 170,
            Font = Font,
            Margin = new Padding(0, UiPx(4), 10, 0),
            BackColor = C.InputBg,
            ForeColor = C.Text,
            FlatStyle = FlatStyle.Flat
        };
        _outputMode.Items.Add("手动导出");
        _outputMode.SelectedIndex = 0;
        _outputMode.Enabled = false;

        var lblDir = OptLabel("跨目录");
        _outputDir = new TextBox
        {
            Width = 300,
            Text = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Desktop), "OCR识别结果"),
            Margin = new Padding(0, UiPx(4), 6, 0),
            BackColor = C.InputBg,
            ForeColor = C.Text,
            BorderStyle = BorderStyle.FixedSingle
        };
        var btnBrowse = Btn("…", (_, _) =>
        {
            using var d = new FolderBrowserDialog();
            if (d.ShowDialog(this) == DialogResult.OK) _outputDir.Text = d.SelectedPath;
        });
        btnBrowse.AutoSize = false;
        btnBrowse.Width = 42;
        btnBrowse.Height = UiPx(30);
        btnBrowse.MinimumSize = new Size(42, UiPx(30));
        btnBrowse.Margin = new Padding(0, UiPx(2), 10, 0);

        var lblW = OptLabel("线程");
        _workers = new NumericUpDown
        {
            Width = 48,
            Minimum = 1,
            Maximum = 4,
            Value = OcrService.RecommendedParallelism,
            TextAlign = HorizontalAlignment.Center,
            Margin = new Padding(0, UiPx(4), 10, 0),
            BackColor = C.InputBg,
            ForeColor = C.Text
        };

        _chkTables = new CheckBox
        {
            Text = "表格(图片)",
            AutoSize = true,
            Checked = false, // 大批量默认关，稳
            Margin = new Padding(0, UiPx(6), 10, 0),
            ForeColor = C.Text,
            BackColor = Color.Transparent
        };
        _chkOpen = new CheckBox
        {
            Text = "完成后打开",
            AutoSize = true,
            Checked = true,
            Margin = new Padding(0, UiPx(6), 10, 0),
            ForeColor = C.Text,
            BackColor = Color.Transparent
        };
        _chkAuto = new CheckBox
        {
            Text = "自动开始",
            AutoSize = true,
            Checked = false,
            Margin = new Padding(0, UiPx(6), 0, 0),
            ForeColor = C.Text,
            BackColor = Color.Transparent
        };

        opt.Controls.AddRange(new Control[]
        {
            lblOut, _outputMode, lblDir, _outputDir, btnBrowse, lblW, _workers,
            _chkTables, _chkOpen, _chkAuto
        });

        // 第4行：进度（固定高度，百分比与条并排，说明单独一行 AutoEllipsis）
        var prog = new Panel
        {
            Dock = DockStyle.Top,
            Height = UiPx(58),
            BackColor = C.PrimarySoft,
            Padding = new Padding(8, UiPx(4), 8, UiPx(4))
        };
        prog.Paint += (_, e) =>
        {
            using var p = new Pen(C.ProgBorder);
            e.Graphics.DrawRectangle(p, 0, 0, prog.Width - 1, prog.Height - 1);
        };

        var progTop = new Panel { Dock = DockStyle.Top, Height = UiPx(26), BackColor = Color.Transparent };
        var progTitle = new Label
        {
            Text = "进度",
            Dock = DockStyle.Left,
            Width = UiPx(48),
            TextAlign = ContentAlignment.MiddleLeft,
            Font = new Font("Microsoft YaHei UI", 9F, FontStyle.Bold),
            ForeColor = C.Primary,
            BackColor = Color.Transparent
        };
        _pct = new Label
        {
            Text = "0%",
            Dock = DockStyle.Right,
            Width = UiPx(60),
            TextAlign = ContentAlignment.MiddleRight,
            Font = new Font("Microsoft YaHei UI", 11F, FontStyle.Bold),
            ForeColor = C.Primary,
            BackColor = Color.Transparent
        };
        _bar = new ProgressBar
        {
            Dock = DockStyle.Fill,
            Style = ProgressBarStyle.Continuous,
            Minimum = 0,
            Maximum = 100,
            Value = 0,
            Height = 18,
            Margin = new Padding(4, 3, 4, 3)
        };
        // 顺序：Fill 的 bar 要先加再被 Left/Right 挤，WinForms Dock 后加优先
        progTop.Controls.Add(_bar);
        progTop.Controls.Add(_pct);
        progTop.Controls.Add(progTitle);

        _progressLine = new Label
        {
            Dock = DockStyle.Top,
            Height = UiPx(22),
            AutoEllipsis = true,
            TextAlign = ContentAlignment.MiddleLeft,
            ForeColor = C.Text,
            BackColor = Color.Transparent,
            Text = "等待开始…"
        };
        // 先加底行，再加顶行（Dock Top 后加在上）
        prog.Controls.Add(_progressLine);
        prog.Controls.Add(progTop);

        // 汇总
        _summary = new Label
        {
            Dock = DockStyle.Top,
            Height = UiPx(24),
            AutoEllipsis = true,
            ForeColor = C.Muted,
            Text = "队列 0",
            TextAlign = ContentAlignment.MiddleLeft
        };

        // top 内从上到下：用 Dock Top 逆序添加
        top.Controls.Add(_summary);
        top.Controls.Add(prog);
        top.Controls.Add(opt);
        top.Controls.Add(bar);
        top.Controls.Add(title);
        top.Height = top.Padding.Vertical + title.Height + bar.Height + opt.Height + prog.Height + _summary.Height;

        // 状态底栏
        _statusLine = new Label
        {
            Dock = DockStyle.Bottom,
            Height = UiPx(24),
            AutoEllipsis = true,
            Padding = new Padding(12, UiPx(2), 12, UiPx(2)),
            ForeColor = C.Muted,
            BackColor = C.Card,
            Text = "就绪"
        };
        _statusLine.Paint += (_, e) =>
        {
            using var p = new Pen(C.Line);
            e.Graphics.DrawLine(p, 0, 0, _statusLine.Width, 0);
        };

        // 主分栏：左队列 右预览
        _split = new SplitContainer
        {
            Dock = DockStyle.Fill,
            Orientation = Orientation.Vertical,
            SplitterWidth = 6,
            Panel1MinSize = 50,
            Panel2MinSize = 50,
            BackColor = C.Bg,
            Padding = new Padding(12, 0, 12, 4)
        };

        _grid = new DataGridView
        {
            Dock = DockStyle.Fill,
            AllowUserToAddRows = false,
            AllowUserToDeleteRows = false,
            AllowUserToResizeRows = false,
            ReadOnly = true,
            MultiSelect = true,
            SelectionMode = DataGridViewSelectionMode.FullRowSelect,
            RowHeadersVisible = false,
            AutoSizeColumnsMode = DataGridViewAutoSizeColumnsMode.Fill,
            BackgroundColor = C.Card,
            BorderStyle = BorderStyle.None,
            EnableHeadersVisualStyles = false,
            ColumnHeadersHeight = UiPx(30),
            ColumnHeadersHeightSizeMode = DataGridViewColumnHeadersHeightSizeMode.DisableResizing,
            RowTemplate = { Height = UiPx(28) },
            Font = new Font("Microsoft YaHei UI", 9F),
            GridColor = C.Line,
            ColumnHeadersDefaultCellStyle = new DataGridViewCellStyle
            {
                BackColor = C.RowAlt,
                ForeColor = C.Text,
                Font = new Font("Microsoft YaHei UI", 9F, FontStyle.Bold),
                SelectionBackColor = C.RowAlt,
                SelectionForeColor = C.Text,
                Padding = new Padding(4, 2, 4, 2)
            },
            DefaultCellStyle = new DataGridViewCellStyle
            {
                BackColor = C.Card,
                ForeColor = C.Text,
                SelectionBackColor = C.PrimarySoft,
                SelectionForeColor = C.Text,
                Padding = new Padding(4, 1, 4, 1)
            },
            AlternatingRowsDefaultCellStyle = new DataGridViewCellStyle
            {
                BackColor = C.RowAlt,
                ForeColor = C.Text,
                SelectionBackColor = C.PrimarySoft,
                SelectionForeColor = C.Text
            }
        };
        typeof(DataGridView).InvokeMember("DoubleBuffered",
            System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.SetProperty,
            null, _grid, new object[] { true });

        _binding.DataSource = _jobs;
        _grid.DataSource = _binding;
        _grid.AutoGenerateColumns = false;
        _grid.Columns.Clear();
        _grid.Columns.Add(Col("Index", "#", 5, 34));
        _grid.Columns.Add(Col("FileType", "类型", 7, 44));
        _grid.Columns.Add(Col("FileName", "文件名", 32, 120));
        _grid.Columns.Add(Col("SizeText", "大小", 9, 60));
        _grid.Columns.Add(Col("StatusText", "状态", 9, 56));
        _grid.Columns.Add(Col("Message", "说明", 28, 100));
        _grid.Columns.Add(Col("ElapsedText", "耗时", 10, 52));
        _grid.CellFormatting += Grid_Format;

        var leftHead = new Label
        {
            Dock = DockStyle.Top,
            Height = UiPx(28),
            Text = "  文件队列",
            Font = new Font("Microsoft YaHei UI", 9F, FontStyle.Bold),
            TextAlign = ContentAlignment.MiddleLeft,
            BackColor = C.Card,
            ForeColor = C.Text
        };
        var left = new Panel { Dock = DockStyle.Fill, Padding = new Padding(1), BackColor = C.Line };
        var leftInner = new Panel { Dock = DockStyle.Fill, BackColor = C.Card };
        leftInner.Controls.Add(_grid);
        leftInner.Controls.Add(leftHead);
        left.Controls.Add(leftInner);
        _split.Panel1.Controls.Add(left);

        _previewTitle = new Label
        {
            Dock = DockStyle.Top,
            Height = UiPx(28),
            Text = "  识别预览（点选左侧行查看；批量时不自动刷新）",
            Font = new Font("Microsoft YaHei UI", 9F, FontStyle.Bold),
            TextAlign = ContentAlignment.MiddleLeft,
            BackColor = C.Card,
            ForeColor = C.Text,
            AutoEllipsis = true
        };
        _preview = new TextBox
        {
            Dock = DockStyle.Fill,
            Multiline = true,
            ReadOnly = true,
            ScrollBars = ScrollBars.Both,
            WordWrap = true,
            BorderStyle = BorderStyle.None,
            Font = new Font("Consolas", 9.5F),
            BackColor = C.Card,
            ForeColor = C.Text
        };
        var right = new Panel { Dock = DockStyle.Fill, Padding = new Padding(1), BackColor = C.Line };
        var rightInner = new Panel { Dock = DockStyle.Fill, BackColor = C.Card, Padding = new Padding(8, 2, 8, 6) };
        rightInner.Controls.Add(_preview);
        rightInner.Controls.Add(_previewTitle);
        right.Controls.Add(rightInner);
        _split.Panel2.Controls.Add(right);

        Controls.Add(_split);
        Controls.Add(_statusLine);
        Controls.Add(top);

        Shown += (_, _) => SafeSplit();
        ResizeEnd += (_, _) => SafeSplit();
    }

    private void SafeSplit()
    {
        try
        {
            int w = _split.ClientSize.Width;
            if (w < 300) return;
            int min1 = Math.Min(260, w / 3);
            int min2 = Math.Min(220, w / 4);
            if (min1 + min2 + _split.SplitterWidth >= w)
            {
                min1 = 80; min2 = 80;
            }
            _split.Panel1MinSize = min1;
            _split.Panel2MinSize = min2;
            int lo = min1;
            int hi = w - min2 - _split.SplitterWidth;
            int want = (int)(w * 0.58);
            if (hi > lo)
                _split.SplitterDistance = Math.Clamp(want, lo, hi);
        }
        catch { /* ignore */ }
    }

    private int UiPx(int logicalPixels)
        => Math.Max(logicalPixels, (int)Math.Ceiling(logicalPixels * _uiScale));

    private static DataGridViewTextBoxColumn Col(string prop, string h, float w, int min) => new()
    {
        DataPropertyName = prop,
        HeaderText = h,
        FillWeight = w,
        MinimumWidth = min,
        SortMode = DataGridViewColumnSortMode.NotSortable
    };

    private Button Btn(string text, EventHandler click, bool primary = false, bool danger = false)
    {
        var b = new Button
        {
            Text = text,
            AutoSize = true,
            MinimumSize = new Size(primary ? 96 : 72, UiPx(30)),
            Margin = new Padding(0, UiPx(2), 6, UiPx(2)),
            Padding = new Padding(8, UiPx(2), 8, UiPx(2)),
            FlatStyle = FlatStyle.Flat,
            Cursor = Cursors.Hand,
            UseVisualStyleBackColor = false,
            Font = new Font("Microsoft YaHei UI", 9F, primary ? FontStyle.Bold : FontStyle.Regular)
        };
        b.FlatAppearance.BorderSize = 1;
        if (primary)
        {
            b.BackColor = C.Primary;
            b.ForeColor = Color.White;
            b.FlatAppearance.BorderColor = C.Primary;
        }
        else if (danger)
        {
            b.BackColor = C.BadSoft;
            b.ForeColor = C.Bad;
            b.FlatAppearance.BorderColor = C.Bad;
        }
        else
        {
            b.BackColor = C.Card;
            b.ForeColor = C.Text;
            b.FlatAppearance.BorderColor = C.Line;
        }
        b.Click += click;
        return b;
    }

    private void Grid_Format(object? sender, DataGridViewCellFormattingEventArgs e)
    {
        if (e.RowIndex < 0 || e.RowIndex >= _jobs.Count || e.CellStyle == null) return;
        var job = _jobs[e.RowIndex];
        var name = _grid.Columns[e.ColumnIndex].DataPropertyName;
        if (name == "FileType")
        {
            e.CellStyle.ForeColor = job.FileType == "PDF" ? C.Bad : C.Ok;
            e.CellStyle.Font = new Font("Microsoft YaHei UI", 9F, FontStyle.Bold);
        }
        else if (name == "StatusText")
        {
            e.CellStyle.Font = new Font("Microsoft YaHei UI", 9F, FontStyle.Bold);
            e.CellStyle.ForeColor = job.Status switch
            {
                JobStatus.Waiting => C.Muted,
                JobStatus.Running => C.Primary,
                JobStatus.Done => C.Ok,
                JobStatus.Failed => C.Bad,
                JobStatus.Cancelled => C.Warn,
                _ => C.Text
            };
        }
    }

    private void Wire()
    {
        DragEnter += (_, e) =>
        {
            if (e.Data?.GetDataPresent(DataFormats.FileDrop) == true)
                e.Effect = DragDropEffects.Copy;
        };
        DragDrop += (_, e) =>
        {
            if (e.Data?.GetData(DataFormats.FileDrop) is string[] ps)
                AddFiles(Expand(ps));
        };
        _grid.CellClick += (_, _) => ShowPreviewSelected();
        _grid.SelectionChanged += (_, _) =>
        {
            if (!_running) ShowPreviewSelected();
        };
        _grid.CellDoubleClick += (_, e) =>
        {
            if (e.RowIndex < 0) return;
            if (_grid.Rows[e.RowIndex].DataBoundItem is OcrJob j)
            {
                var p = j.OutputWordPath ?? j.OutputTxtPath ?? j.FilePath;
                if (File.Exists(p))
                    Process.Start(new ProcessStartInfo(p) { UseShellExecute = true });
            }
        };
        FormClosing += (_, e) =>
        {
            if (_running)
            {
                if (MessageBox.Show("正在识别，确定退出？", Text, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes)
                {
                    e.Cancel = true;
                    return;
                }
                _cts?.Cancel();
            }
            _uiTimer?.Stop();
            _ocr.Dispose();
        };
        KeyDown += async (_, e) =>
        {
            if (e.Control && e.KeyCode == Keys.O) { OnAddFiles(); e.Handled = true; }
            if (e.Control && e.KeyCode == Keys.Enter) { await RunAsync(); e.Handled = true; }
            if (e.KeyCode == Keys.Delete) { OnRemove(); e.Handled = true; }
        };
    }

    // ===================== 进度 / UI 泵（主线程定时器，避免刷爆） =====================

    private void SetProgressUi(int cur, int total, string detail)
    {
        total = Math.Max(1, total);
        cur = Math.Clamp(cur, 0, total);
        int pct = (int)Math.Round(100.0 * cur / total);
        lock (_statLock)
        {
            _completed = cur;
            _totalSteps = total;
            _progressText = detail;
        }
        // 立即轻量刷新百分比（主线程时）
        if (!InvokeRequired)
        {
            _bar.Value = Math.Clamp(pct, 0, 100);
            _pct.Text = pct + "%";
            _progressLine.Text = detail;
        }
    }

    private void PumpUi()
    {
        if (IsDisposed) return;
        int done, fail, completed, total, running;
        string detail, status;
        lock (_statLock)
        {
            done = _done; fail = _fail; completed = _completed; total = Math.Max(1, _totalSteps);
            running = _runningCount;
            detail = _progressText;
            status = _statusText;
        }
        int pct = (int)Math.Round(100.0 * Math.Clamp(completed, 0, total) / total);
        if (_bar.Value != pct) _bar.Value = Math.Clamp(pct, 0, 100);
        var pctText = pct + "%";
        if (_pct.Text != pctText) _pct.Text = pctText;
        if (_progressLine.Text != detail) _progressLine.Text = detail;
        if (!string.IsNullOrEmpty(status) && _statusLine.Text != status) _statusLine.Text = status;

        int n = 0;
        while (n < 30 && _dirtyRows.TryDequeue(out int idx))
        {
            n++;
            if (idx >= 0 && idx < _jobs.Count)
            {
                try { _binding.ResetItem(idx); } catch { /* ignore */ }
            }
        }
        if (_uiNeedsSummary || n > 0)
        {
            _uiNeedsSummary = false;
            RefreshSummary(done, fail, running);
        }
    }

    private void MarkDirty(int index)
    {
        _dirtyRows.Enqueue(index);
        _uiNeedsSummary = true;
    }

    private void RefreshSummary(int? done = null, int? fail = null, int? running = null)
    {
        int pdf = _jobs.Count(j => j.FileType == "PDF");
        int d = done ?? _jobs.Count(j => j.Status == JobStatus.Done);
        int f = fail ?? _jobs.Count(j => j.Status == JobStatus.Failed);
        int r = running ?? _jobs.Count(j => j.Status == JobStatus.Running);
        int w = _jobs.Count(j => j.Status == JobStatus.Waiting);
        _summary.Text = $"队列 {_jobs.Count}  ·  PDF {pdf}  ·  识别中 {r}  ·  等待 {w}  ·  完成 {d}  ·  失败 {f}  ·  线程 {_workers.Value}";
    }

    private void ShowPreviewSelected()
    {
        if (_grid.CurrentRow?.DataBoundItem is not OcrJob job) return;
        if (string.IsNullOrEmpty(job.ResultText))
        {
            _previewTitle.Text = $"  预览 · {job.FileName} · {job.StatusText}";
            _preview.Text = job.Status == JobStatus.Running ? "识别中…" : "";
            return;
        }
        var t = job.ResultText;
        string note = "";
        if (t.Length > PreviewMaxChars)
        {
            note = " · 预览已截断";
            t = t[..PreviewMaxChars] + "\r\n\r\n…（完整内容见导出 Word/TXT）";
        }
        _previewTitle.Text = $"  预览 · {job.FileName} · {job.PageCount}页 · {job.ResultText.Length:N0}字{note}";
        _preview.Text = t;
    }

    // ===================== 文件与操作 =====================

    private static IEnumerable<string> Expand(IEnumerable<string> paths)
    {
        foreach (var p in paths)
        {
            if (File.Exists(p) && FileFilters.IsSupported(p)) yield return Path.GetFullPath(p);
            else if (Directory.Exists(p))
            {
                foreach (var f in Directory.EnumerateFiles(p, "*.*", SearchOption.AllDirectories).Where(FileFilters.IsSupported))
                    yield return Path.GetFullPath(f);
            }
        }
    }

    private void AddFiles(IEnumerable<string> files)
    {
        var set = new HashSet<string>(_jobs.Select(j => j.FilePath), StringComparer.OrdinalIgnoreCase);
        int add = 0;
        foreach (var f in files.Distinct(StringComparer.OrdinalIgnoreCase))
        {
            if (!File.Exists(f) || !FileFilters.IsSupported(f) || !set.Add(f)) continue;
            _jobs.Add(new OcrJob { FilePath = f });
            add++;
        }
        for (int i = 0; i < _jobs.Count; i++) _jobs[i].Index = i + 1;
        _binding.ResetBindings(false);
        RefreshSummary();
        lock (_statLock) _statusText = $"已添加 {add} · 队列 {_jobs.Count}";
    }

    /// <summary>接收同一用户会话里后续右键调用；始终复用当前窗口。</summary>
    public void ReceiveExternalFiles(IReadOnlyList<string> files)
    {
        if (IsDisposed) return;
        if (InvokeRequired)
        {
            BeginInvoke(() => ReceiveExternalFiles(files));
            return;
        }

        ActivateFromExternalLaunch();
        if (files.Count == 0) return;
        if (_running)
        {
            foreach (var file in files)
                if (!_jobs.Any(j => j.FilePath.Equals(file, StringComparison.OrdinalIgnoreCase)) &&
                    !_deferredExternalFiles.Contains(file, StringComparer.OrdinalIgnoreCase))
                    _deferredExternalFiles.Add(file);
            lock (_statLock)
                _statusText = $"当前批次识别中；另有 {_deferredExternalFiles.Count} 个文件待加入";
            return;
        }

        ResetCompletedBatchForExternalLaunch();
        AddFiles(files);
        _workers.Value = 1;
        _outputMode.SelectedIndex = 0;
        _chkAuto.Checked = true;
        BeginInvoke(async () => await RunAsync());
    }

    private void ResetCompletedBatchForExternalLaunch()
    {
        if (_jobs.Count == 0 || _jobs.Any(j => j.Status is JobStatus.Waiting or JobStatus.Running)) return;
        _jobs.Clear();
        _binding.ResetBindings(false);
        _preview.Clear();
        _lastWordPath = null;
        _lastTxtPath = null;
        SetProgressUi(0, 1, "已接收新的右键识别批次");
        RefreshSummary();
    }

    public void ActivateFromExternalLaunch()
    {
        if (IsDisposed) return;
        if (InvokeRequired)
        {
            BeginInvoke(ActivateFromExternalLaunch);
            return;
        }
        if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
        Show();
        Activate();
        BringToFront();
    }

    private void OnAddFiles()
    {
        using var d = new OpenFileDialog { Filter = FileFilters.OpenDialogFilter, Multiselect = true };
        if (d.ShowDialog(this) == DialogResult.OK) AddFiles(d.FileNames);
    }

    private void OnAddFolder()
    {
        using var d = new FolderBrowserDialog();
        if (d.ShowDialog(this) == DialogResult.OK) AddFiles(Expand(new[] { d.SelectedPath }));
    }

    private void OnRemove()
    {
        if (_running) return;
        var sel = _grid.SelectedRows.Cast<DataGridViewRow>().Select(r => r.DataBoundItem as OcrJob).Where(j => j != null).Cast<OcrJob>().ToList();
        foreach (var j in sel) _jobs.Remove(j);
        for (int i = 0; i < _jobs.Count; i++) _jobs[i].Index = i + 1;
        _binding.ResetBindings(false);
        RefreshSummary();
        _preview.Clear();
    }

    private void OnClear()
    {
        if (_running) return;
        _jobs.Clear();
        _binding.ResetBindings(false);
        _preview.Clear();
        SetProgressUi(0, 1, "列表已清空");
        RefreshSummary();
    }

    private void OnShell()
    {
        try
        {
            if (ShellMenu.IsInstalled())
            {
                if (MessageBox.Show("卸载右键菜单？", Text, MessageBoxButtons.YesNo) == DialogResult.Yes)
                    ShellMenu.Uninstall();
            }
            else
            {
                ShellMenu.Install(Application.ExecutablePath);
                MessageBox.Show("已安装「中翰OCR识别」右键菜单。", Text);
            }
            UpdateShellText();
        }
        catch (Exception ex)
        {
            MessageBox.Show(ex.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    private void UpdateShellText()
    {
        if (_btnShell != null)
            _btnShell.Text = ShellMenu.IsInstalled() ? "卸载右键" : "右键菜单";
    }

    private (string Dir, bool Same, string Note) ResolveOut()
    {
        var fallback = string.IsNullOrWhiteSpace(_outputDir.Text)
            ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Desktop), "OCR识别结果")
            : _outputDir.Text.Trim();
        if (_jobs.Count == 0)
        {
            Directory.CreateDirectory(fallback);
            return (fallback, false, fallback);
        }
        var dirs = _jobs.Select(j => Path.GetDirectoryName(j.FilePath) ?? "").Where(d => d.Length > 0)
            .Distinct(StringComparer.OrdinalIgnoreCase).ToList();
        if (dirs.Count == 1) return (dirs[0], true, dirs[0]);
        Directory.CreateDirectory(fallback);
        return (fallback, false, fallback);
    }

    private string UniquePath(string dir, string ext)
    {
        var stamp = DateTime.Now.ToString("yyyyMMdd_HHmmss");
        var baseName = _jobs.Count == 1
            ? Path.GetFileNameWithoutExtension(_jobs[0].FileName) + "_OCR识别"
            : $"OCR批量识别_{_jobs.Count}个_{stamp}";
        var path = Path.Combine(dir, baseName + "." + ext);
        int n = 1;
        while (File.Exists(path))
        {
            path = Path.Combine(dir, $"{baseName}_{n}.{ext}");
            n++;
        }
        return path;
    }

    private void OpenOut()
    {
        try
        {
            var pick = _lastWordPath ?? _lastTxtPath;
            if (!string.IsNullOrEmpty(pick) && File.Exists(pick))
            {
                Process.Start(new ProcessStartInfo("explorer.exe", $"/select,\"{pick}\"") { UseShellExecute = true });
                return;
            }
            var (dir, _, _) = ResolveOut();
            Directory.CreateDirectory(dir);
            Process.Start(new ProcessStartInfo("explorer.exe", $"\"{dir}\"") { UseShellExecute = true });
        }
        catch (Exception ex)
        {
            MessageBox.Show(ex.Message, Text);
        }
    }

    private void OnExportWord()
    {
        if (_running) return;
        var ready = _jobs.Where(j => j.Status is JobStatus.Done or JobStatus.Failed).ToList();
        if (ready.Count == 0)
        {
            MessageBox.Show("请先识别。", Text);
            return;
        }
        try
        {
            var (dir, _, note) = ResolveOut();
            Directory.CreateDirectory(dir);
            var path = UniquePath(dir, "docx");
            lock (_statLock) _statusText = "正在导出 Word…";
            SetProgressUi(0, 1, "导出 Word…");
            WordExport.Export(ready, path, note);
            _lastWordPath = path;
            foreach (var j in ready) j.OutputWordPath = path;
            var exported = "Word 已导出：" + Path.GetFileName(path);
            lock (_statLock) _statusText = exported;
            SetProgressUi(1, 1, exported);
            if (_chkOpen.Checked)
                Process.Start(new ProcessStartInfo(path) { UseShellExecute = true });
        }
        catch (Exception ex)
        {
            lock (_statLock) _statusText = "Word 导出失败：" + ex.Message;
            MessageBox.Show("导出失败：\n" + ex.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    // ===================== 核心：工作队列 + 固定线程池 =====================

    private async Task RunAsync()
    {
        if (_running) return;
        if (_jobs.Count == 0)
        {
            MessageBox.Show("请先添加文件。", Text);
            return;
        }

        _running = true;
        _btnStart.Enabled = false;
        _btnStop.Enabled = true;
        _btnExport.Enabled = false;
        _workers.Enabled = false;
        _cts = new CancellationTokenSource();
        var ct = _cts.Token;

        int workers = (int)_workers.Value;
        workers = Math.Clamp(workers, 1, 4);
        bool tables = _chkTables.Checked;
        _lastWordPath = null;
        _lastTxtPath = null;

        foreach (var j in _jobs)
        {
            j.Status = JobStatus.Waiting;
            j.Message = "排队";
            j.Elapsed = TimeSpan.Zero;
        }
        _binding.ResetBindings(false);

        lock (_statLock)
        {
            _done = 0; _fail = 0; _completed = 0; _runningCount = 0;
            _totalSteps = _jobs.Count;
            _progressText = workers == 1 ? "初始化引擎（顺序队列）…" : $"初始化引擎×{workers}…";
            _statusText = workers == 1
                ? $"顺序识别 · 共 {_jobs.Count} 个"
                : $"并排 {workers} 线程 · 共 {_jobs.Count} 个";
        }

        try
        {
            await Task.Run(() => _ocr.EnsureReady(workers), ct).ConfigureAwait(true);

            var queue = new ConcurrentQueue<int>();
            for (int i = 0; i < _jobs.Count; i++) queue.Enqueue(i);

            var workerTasks = new Task[workers];
            for (int w = 0; w < workers; w++)
            {
                workerTasks[w] = Task.Run(() =>
                {
                    while (!ct.IsCancellationRequested && queue.TryDequeue(out int idx))
                    {
                        var job = _jobs[idx];
                        job.Status = JobStatus.Running;
                        job.Message = tables ? "识别中(+表)" : "识别中";
                        Interlocked.Increment(ref _runningCount);
                        MarkDirty(idx);

                        var sw = Stopwatch.StartNew();
                        try
                        {
                            var r = _ocr.RecognizeFile(job.FilePath, ct, tables);
                            job.ResultText = r.Text;
                            job.Pages = r.Pages;
                            job.Tables = r.Tables;
                            job.PageCount = r.PageCount;
                            job.Elapsed = sw.Elapsed;
                            job.Status = JobStatus.Done;
                            var extra = r.Tables.Count > 0 ? $" · 表{r.Tables.Count}" : "";
                            if (!string.IsNullOrEmpty(r.Warning)) extra += " · " + r.Warning;
                            job.Message = $"{r.PageCount}页 · {r.CharCount}字{extra}";
                            Interlocked.Increment(ref _done);
                        }
                        catch (OperationCanceledException)
                        {
                            job.Status = JobStatus.Cancelled;
                            job.Message = "已取消";
                            job.Elapsed = sw.Elapsed;
                        }
                        catch (Exception ex)
                        {
                            job.Status = JobStatus.Failed;
                            job.Message = Trunc(ex.Message, 90);
                            job.Elapsed = sw.Elapsed;
                            job.ResultText = null;
                            job.Pages = new List<OcrPageBlock>();
                            job.Tables = new List<OcrTableData>();
                            Interlocked.Increment(ref _fail);
                        }
                        finally
                        {
                            Interlocked.Decrement(ref _runningCount);
                            int c = Interlocked.Increment(ref _completed);
                            MarkDirty(idx);
                            lock (_statLock)
                            {
                                _progressText = $"完成 {c}/{_jobs.Count} · 成功 {_done} · 失败 {_fail} · 最近 {job.FileName}";
                                _statusText = $"线程 {workers} · 进行中 {_runningCount} · {c}/{_jobs.Count}";
                            }
                        }
                    }
                }, ct);
            }

            try
            {
                await Task.WhenAll(workerTasks).ConfigureAwait(true);
            }
            catch (Exception ex) when (
                ex is OperationCanceledException ||
                (ex is AggregateException ae && ae.Flatten().InnerExceptions.All(x => x is OperationCanceledException)))
            {
                foreach (var j in _jobs.Where(x => x.Status is JobStatus.Waiting or JobStatus.Running))
                {
                    j.Status = JobStatus.Cancelled;
                    j.Message = "已取消";
                }
                lock (_statLock) { _progressText = "已停止"; _statusText = "已停止"; }
                _binding.ResetBindings(false);
                return;
            }

            int d = _done, f = _fail;
            var msg = $"识别完成 · 成功 {d} · 失败 {f} · 尚未生成文件，请点击「导出Word」";
            lock (_statLock)
            {
                _progressText = msg;
                _statusText = msg;
                _completed = _totalSteps;
            }
            _binding.ResetBindings(false);
            ShowPreviewSelected();

        }
        catch (Exception ex)
        {
            MessageBox.Show("识别过程出错：\n" + ex.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
        finally
        {
            _running = false;
            _btnStart.Enabled = true;
            _btnStop.Enabled = false;
            _btnExport.Enabled = true;
            _workers.Enabled = true;
            _binding.ResetBindings(false);
            RefreshSummary();
            if (_deferredExternalFiles.Count > 0)
            {
                var deferred = _deferredExternalFiles.ToList();
                _deferredExternalFiles.Clear();
                ResetCompletedBatchForExternalLaunch();
                AddFiles(deferred);
                _workers.Value = 1;
                _outputMode.SelectedIndex = 0;
                lock (_statLock)
                    _statusText = $"已加入后续 {deferred.Count} 个文件，继续顺序识别";
                BeginInvoke(async () => await RunAsync());
            }
        }
    }

    private static string Trunc(string s, int n)
        => string.IsNullOrEmpty(s) ? s : (s.Length <= n ? s : s[..n] + "…");
}
