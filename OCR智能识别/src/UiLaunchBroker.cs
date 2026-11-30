using System.Diagnostics;
using System.IO.Pipes;

namespace OcrMiniApp;

/// <summary>
/// 汇总资源管理器 / Directory Opus 对多选文件发出的多个独立进程调用。
/// 第一个进程保留窗口，其余进程只把文件交给第一个进程后退出。
/// </summary>
internal sealed class UiLaunchBroker : IDisposable
{
    private const string PipeName = "ZhonghanTiandao.OcrMiniApp.UiLaunch.v1";
    private readonly CancellationTokenSource _cts = new();
    private readonly object _gate = new();
    private readonly List<LaunchBatch> _pending = new();
    private Task? _serverTask;
    private long _lastArrivalTicks = Stopwatch.GetTimestamp();

    public event Action<IReadOnlyList<string>>? FilesReceived;
    public event Action? ActivationRequested;

    public void Start(IEnumerable<string> localFiles)
    {
        Enqueue(Process.GetCurrentProcess().StartTime.ToUniversalTime().Ticks, localFiles);
        _serverTask = Task.Run(ServerLoopAsync);
    }

    /// <summary>
    /// 等待右键多选产生的短促进程批次到齐。按进程启动时间恢复 DOpus 的调用顺序。
    /// </summary>
    public IReadOnlyList<string> CollectInitial(TimeSpan quietPeriod, TimeSpan maximumWait)
    {
        var started = Stopwatch.GetTimestamp();
        while (Stopwatch.GetElapsedTime(started) < maximumWait)
        {
            var last = Interlocked.Read(ref _lastArrivalTicks);
            if (Stopwatch.GetElapsedTime(last) >= quietPeriod)
                break;
            Thread.Sleep(30);
        }
        return TakePending();
    }

    public IReadOnlyList<string> TakePending()
    {
        lock (_gate)
        {
            var result = _pending
                .OrderBy(b => b.StartedUtcTicks)
                .ThenBy(b => b.ArrivalOrder)
                .SelectMany(b => b.Files)
                .Distinct(StringComparer.OrdinalIgnoreCase)
                .ToList();
            _pending.Clear();
            return result;
        }
    }

    public static bool SendToPrimary(IEnumerable<string> files, TimeSpan timeout)
    {
        var list = files.Distinct(StringComparer.OrdinalIgnoreCase).ToList();
        var deadline = DateTime.UtcNow + timeout;
        while (DateTime.UtcNow < deadline)
        {
            try
            {
                using var pipe = new NamedPipeClientStream(".", PipeName, PipeDirection.Out, PipeOptions.None);
                pipe.Connect(250);
                using var writer = new BinaryWriter(pipe, System.Text.Encoding.UTF8, leaveOpen: false);
                writer.Write(Process.GetCurrentProcess().StartTime.ToUniversalTime().Ticks);
                writer.Write(list.Count);
                foreach (var path in list) writer.Write(path);
                writer.Flush();
                return true;
            }
            catch (TimeoutException) { Thread.Sleep(80); }
            catch (IOException) { Thread.Sleep(80); }
        }
        return false;
    }

    private async Task ServerLoopAsync()
    {
        while (!_cts.IsCancellationRequested)
        {
            try
            {
                await using var pipe = new NamedPipeServerStream(
                    PipeName, PipeDirection.In, 1, PipeTransmissionMode.Byte,
                    PipeOptions.Asynchronous | PipeOptions.CurrentUserOnly);
                await pipe.WaitForConnectionAsync(_cts.Token).ConfigureAwait(false);
                using var reader = new BinaryReader(pipe, System.Text.Encoding.UTF8, leaveOpen: true);
                var startedTicks = reader.ReadInt64();
                var count = Math.Clamp(reader.ReadInt32(), 0, 10000);
                var files = new List<string>(count);
                for (var i = 0; i < count; i++) files.Add(reader.ReadString());
                Enqueue(startedTicks, files);
                if (files.Count == 0) ActivationRequested?.Invoke();
                else FilesReceived?.Invoke(files);
            }
            catch (OperationCanceledException) when (_cts.IsCancellationRequested) { break; }
            catch (IOException) when (!_cts.IsCancellationRequested) { /* 下一连接 */ }
            catch (Exception) when (!_cts.IsCancellationRequested) { /* 坏消息不终止服务 */ }
        }
    }

    private void Enqueue(long startedTicks, IEnumerable<string> files)
    {
        var valid = files
            .Where(f => !string.IsNullOrWhiteSpace(f))
            .Select(Path.GetFullPath)
            .Where(f => File.Exists(f) && FileFilters.IsSupported(f))
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .ToList();
        lock (_gate)
            _pending.Add(new LaunchBatch(startedTicks, Stopwatch.GetTimestamp(), valid));
        Interlocked.Exchange(ref _lastArrivalTicks, Stopwatch.GetTimestamp());
    }

    public void Dispose()
    {
        _cts.Cancel();
        try { _serverTask?.Wait(500); } catch { /* shutdown */ }
        _cts.Dispose();
    }

    private sealed record LaunchBatch(long StartedUtcTicks, long ArrivalOrder, IReadOnlyList<string> Files);
}
