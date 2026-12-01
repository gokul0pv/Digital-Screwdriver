using System.Collections.Concurrent;
using System.Diagnostics;
using System.Text;
using System.Text.Json;

namespace KltcgStudio;

internal sealed class ControllerService : IAsyncDisposable
{
    private readonly Process process;
    private readonly SemaphoreSlim writer = new(1);
    private readonly Task readTask;
    private volatile bool stopping;
    public ConcurrentQueue<JsonElement> Events { get; } = new();

    public ControllerService()
    {
        string bundled = Path.Combine(AppContext.BaseDirectory, "backend");
        string bundledPython = Path.Combine(bundled, "python", "python.exe");
        // run.bat points this at the source checkout so edits to kltcg_studio take effect
        // without repackaging; the portable release uses its bundled copy.
        string backend = Environment.GetEnvironmentVariable("KLTCG_BACKEND") is { Length: > 0 } source &&
                         Directory.Exists(Path.Combine(source, "kltcg_studio")) ? source : bundled;
        var start = new ProcessStartInfo
        {
            FileName = Environment.GetEnvironmentVariable("KLTCG_PYTHON") ??
                (File.Exists(bundledPython) ? bundledPython : "python.exe"),
            WorkingDirectory = backend,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false),
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        start.ArgumentList.Add("-u");
        start.ArgumentList.Add("-X");
        start.ArgumentList.Add("utf8");
        start.ArgumentList.Add("-m");
        start.ArgumentList.Add("kltcg_studio.desktop");
        foreach (string argument in Environment.GetCommandLineArgs().Skip(1))
            start.ArgumentList.Add(argument);
        process = Process.Start(start) ?? throw new InvalidOperationException("Could not start Python.");
        readTask = ReadAsync();
    }

    private async Task ReadAsync()
    {
        var errors = process.StandardError.ReadToEndAsync();
        try
        {
            while (await process.StandardOutput.ReadLineAsync().ConfigureAwait(false) is { } line)
            {
                using var document = JsonDocument.Parse(line);
                Events.Enqueue(document.RootElement.Clone());
            }
            if (!stopping)
                ReportFailure((await errors.ConfigureAwait(false)).Trim());
        }
        catch (Exception error) when (error is IOException or JsonException)
        {
            if (!stopping)
                ReportFailure(error.Message);
        }
    }

    private void ReportFailure(string message)
    {
        Events.Enqueue(JsonSerializer.SerializeToElement(new
        {
            @event = "fatal",
            title = "Controller service stopped",
            text = string.IsNullOrWhiteSpace(message) ? "Restart KL-TCG Studio." : message
        }));
    }

    public async Task SendAsync<T>(T request)
    {
        await writer.WaitAsync().ConfigureAwait(false);
        try
        {
            if (!stopping && !process.HasExited)
            {
                await process.StandardInput.WriteLineAsync(JsonSerializer.Serialize(request)).ConfigureAwait(false);
                await process.StandardInput.FlushAsync().ConfigureAwait(false);
            }
        }
        catch (IOException error)
        {
            if (!stopping)
                ReportFailure(error.Message);
        }
        finally
        {
            writer.Release();
        }
    }

    public async ValueTask DisposeAsync()
    {
        stopping = true;
        await writer.WaitAsync().ConfigureAwait(false);
        try
        {
            process.StandardInput.Close();
        }
        finally
        {
            writer.Release();
        }
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(3));
        try
        {
            await process.WaitForExitAsync(timeout.Token).ConfigureAwait(false);
        }
        catch (OperationCanceledException)
        {
            if (!process.HasExited)
                process.Kill(entireProcessTree: true);
        }
        await readTask.ConfigureAwait(false);
        process.Dispose();
    }
}
