using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace TranslateCraft;

internal sealed class Service : IDisposable
{
    private readonly HttpClient http = new(new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false })
    { Timeout = TimeSpan.FromMinutes(4) };
    private Process? host;
    public bool AutoCopy { get; private set; }
    public Uri Address => http.BaseAddress!;
    public async Task DeleteHistory(string query)
    {
        using var response = await http.DeleteAsync("/api/history" + query);
        response.EnsureSuccessStatusCode();
    }
    public bool Ready => http.BaseAddress != null && host is not { HasExited: true };

    public void Connect(Uri url)
    {
        if (!url.IsLoopback || url.Scheme != "http") throw new IOException("需要本机服务地址");
        http.BaseAddress = url;
        http.DefaultRequestHeaders.Add("Origin", url.GetLeftPart(UriPartial.Authority));
    }

    public async Task RunHost(Action<string, string> receive)
    {
        var root = new DirectoryInfo(AppContext.BaseDirectory);
        while (root != null && !File.Exists(Path.Combine(root.FullName, "translatecraft", "wpf_host.py")))
            root = root.Parent;
        if (root == null) throw new IOException("找不到项目目录，请通过 start_wpf.cmd 启动。");
        var python = Path.Combine(root.FullName, ".venv", "Scripts", "python.exe");
        var info = new ProcessStartInfo(File.Exists(python) ? python : "python", "-X utf8 -u -m translatecraft.wpf_host")
        {
            WorkingDirectory = root.FullName,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false),
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        info.Environment["TRANSLATECRAFT_DESKTOP_EXE"] = Environment.ProcessPath;
#if DEBUG
        if (App.Live) info.Arguments += " --live-test";
#endif
        host = Process.Start(info) ?? throw new IOException("Python 启动失败");
        string? error = null;
        host.ErrorDataReceived += (_, e) => { if (!string.IsNullOrEmpty(e.Data)) error = e.Data; };
        host.BeginErrorReadLine();
        while (await host.StandardOutput.ReadLineAsync() is { } line)
        {
            var data = JsonNode.Parse(line)!;
            var kind = data["event"]!.ToString();
            if (kind == "ready" || kind == "settings")
            {
                if (kind == "ready") Connect(new Uri(data["url"]!.ToString()));
                AutoCopy = data["auto_copy"]!.GetValue<bool>();
            }
            receive(kind, data["text"]?.ToString() ?? "");
        }
        await host.WaitForExitAsync();
        throw new IOException(error ?? "本机服务已退出");
    }

    public string Provider = "local";
    public void Command(string action, string text = "", string lang = "")
        => Send(new { action, text, lang, provider = Provider });
    public void Send(object command)
    {
        if (host != null && !host.HasExited)
            host.StandardInput.WriteLine(JsonSerializer.Serialize(command));
    }

    // The stdlib HTTP handler reads Content-Length, not chunked bodies.
    static StringContent Body(object data) => new(JsonSerializer.Serialize(data), Encoding.UTF8, "application/json");

    public async Task<(byte[] Audio, int[][] Marks)> Reference(string text, string lang, string provider, double rate, CancellationToken token)
    {
        using var body = Body(new { text, lang, provider, rate, wav = true });
        using var response = await http.PostAsync("/api/speech", body, token);
        if (!response.IsSuccessStatusCode)
            throw new IOException((await response.Content.ReadFromJsonAsync<JsonNode>(token))?["error"]?.ToString() ?? "无法读取语音");
        var marks = response.Headers.TryGetValues("X-Word-Times", out var values)
            ? JsonSerializer.Deserialize<int[][]>(values.First()) : null;
        return (await response.Content.ReadAsByteArrayAsync(token), marks ?? []);
    }

    internal sealed class RequestRejected(HttpStatusCode status, string message) : IOException(message)
    {
        public HttpStatusCode Status { get; } = status;
    }

    public async Task<JsonNode> Request(string path, object? body = null, CancellationToken ct = default,
        string? historyGeneration = null)
    {
        using var request = new HttpRequestMessage(body == null ? HttpMethod.Get : HttpMethod.Post, path);
        if (body != null) request.Content = Body(body);
        if (historyGeneration != null) request.Headers.Add("X-TranslateCraft-History-Generation", historyGeneration);
        using var response = await http.SendAsync(request, ct);
        if (!response.IsSuccessStatusCode)
        {
            var error = response.Content.Headers.ContentType?.MediaType == "application/json"
                ? await response.Content.ReadFromJsonAsync<JsonNode>(ct) : null;
            throw new RequestRejected(response.StatusCode, error?["error"]?.ToString() ?? "本机服务请求失败");
        }
        var result = await response.Content.ReadFromJsonAsync<JsonNode>(ct);
        return result ?? throw new IOException("本机服务返回空白结果");
    }

    public async Task<JsonNode> Stream(string path, object body, Action<string> progress, CancellationToken ct)
    {
        using var req = new HttpRequestMessage(HttpMethod.Post, path) { Content = Body(body) };
        using var response = await http.SendAsync(req, HttpCompletionOption.ResponseHeadersRead, ct);
        using var reader = new StreamReader(await response.Content.ReadAsStreamAsync(ct));
        while (await reader.ReadLineAsync(ct) is { } line)
        {
            ct.ThrowIfCancellationRequested();
            if (string.IsNullOrWhiteSpace(line)) continue;
            var ev = JsonNode.Parse(line)!;
            if (ev["error"] != null) throw new IOException(ev["error"]!.ToString());
            if (ev["type"]?.ToString() == "delta") progress(ev["text"]!.ToString());
            if (ev["result"] is JsonNode result) return result;
        }
        throw new IOException("翻译流中断，请重试");
    }

    public void Dispose()
    {
        http.Dispose();
        if (host == null) return;
        if (!host.HasExited)
        {
            host.StandardInput.Close();
            if (!host.WaitForExit(5000)) host.Kill(true);
        }
        host.Dispose();
    }
}
