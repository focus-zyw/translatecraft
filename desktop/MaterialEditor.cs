using System.IO;
using System.Net;
using System.Net.Http;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace TranslateCraft;

internal sealed class MaterialEditor
{
    private const string Route = "/api/materials/edit";
    private readonly Service api;
    private readonly string kind, generation, token;
    private readonly long id, version;
    private readonly bool fromPreview;
    private bool busy;
    public JsonNode Material { get; }
    public bool Blocked { get; private set; }

    private MaterialEditor(Service api, string kind, long id, JsonNode reply)
        : this(api, kind, id, reply["generation"],
            reply["material"] ?? throw new IOException("材料已不存在，请刷新列表。"), requireVersions: true)
    {
    }

    private MaterialEditor(Service api, string kind, long id, JsonNode? server, JsonNode item, bool requireVersions)
    {
        this.api = api;
        this.kind = kind;
        this.id = id;
        fromPreview = !requireVersions;
        if (server is not JsonValue serial || !serial.TryGetValue<string>(out var instance)
            || !Guid.TryParseExact(instance, "N", out _))
            throw new IOException("本机服务版本不支持安全编辑，请更新服务。");
        generation = instance;
        Material = item;
        if (Material["revision_token"] is not JsonValue value || !value.TryGetValue<string>(out var revision)
            || (revision != "" && !Guid.TryParseExact(revision, "N", out _))
            || Material["id"]?.GetValue<long>() != id || Material["kind"]?.GetValue<string>() != kind
            || Material["current_version"]?.GetValue<long>() is not > 0)
            throw new IOException("无法确认材料版本，请刷新列表。");
        token = revision;
        version = Material["current_version"]!.GetValue<long>();
        if (requireVersions && (Material["versions"] is not JsonArray { Count: > 0 } versions ||
            versions[0]?["version"]?.GetValue<long>() != version ||
            versions[0]?["content"] is not JsonValue content || !content.TryGetValue<string>(out _)))
            throw new IOException("材料内容不完整，请刷新列表。");
    }

    public static async Task<MaterialEditor> Open(Service api, string kind, long id)
    {
        try
        {
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15));
            var reply = await api.Request(Route, new { action = "get", kind, id }, timeout.Token);
            return new MaterialEditor(api, kind, id, reply);
        }
        catch (Service.RequestRejected error) when (error.Status == HttpStatusCode.NotFound)
        {
            throw new IOException("本机服务版本不支持安全编辑，请更新服务。", error);
        }
        catch (OperationCanceledException error) { throw new IOException("打开材料超时，请重试。", error); }
    }

    public static async Task<(JsonNode? Item, MaterialEditor? Enrollment)> Preview(Service api, string kind, long id)
    {
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        var reply = await api.Request("/api/materials", new { action = "library", kind, id }, timeout.Token);
        var items = reply["items"]!.AsArray();
        if (items.Count == 0) return (null, null);
        var item = items[0]!;
        if (kind == "history") return (item, null);
        try { return (item, new MaterialEditor(api, kind, id, reply["generation"], item, requireVersions: false)); }
        catch (Exception error) when (error is IOException or InvalidOperationException or FormatException)
        {
            return (item, null);
        }
    }

    private JsonObject Bound(string action) => new()
    {
        ["action"] = action, ["kind"] = kind, ["id"] = id, ["base"] = version,
        ["base_token"] = token, ["generation"] = generation,
    };

    public Task Change(string action, JsonObject? fields = null, long? restoreVersion = null)
    {
        if (action is not ("save" or "restore" or "delete")) throw new ArgumentOutOfRangeException(nameof(action));
        var body = Bound(action);
        if (fields != null)
            foreach (var (key, value) in fields)
                if (key is "content" or "notes" or "context" or "us" or "uk")
                    body[key] = value?.DeepClone();
        if (restoreVersion != null) body["version"] = restoreVersion.Value;
        return Submit(Route, body);
    }

    public Task Enroll(string mode)
    {
        var body = Bound("enroll");
        body["mode"] = mode;
        return Submit("/api/materials/enroll", body);
    }

    private async Task Submit(string path, JsonObject body)
    {
        if (busy || Blocked) throw new InvalidOperationException("请先核对材料状态。");
        var action = body["action"]!.GetValue<string>();
        busy = true;
        try
        {
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15));
            var reply = await api.Request(path, body, timeout.Token);
            if (reply["generation"]?.GetValue<string>() != generation)
                throw new IOException("材料回执来自不同的服务。");
            if (action == "enroll")
            {
                if (reply["ok"]?.GetValue<bool>() != true) throw new IOException("练习加入回执无效。");
                return;
            }
            if (action == "delete")
            {
                if (reply["deleted"]?.GetValue<bool>() != true) throw new IOException("材料删除回执无效。");
            }
            else
            {
                var saved = new MaterialEditor(api, kind, id, reply);
                var unchanged = reply["unchanged"]?.GetValue<bool>() == true;
                if (unchanged ? saved.version != version || saved.token != token :
                    saved.version != version + 1 || saved.token == "" || saved.token == token)
                    throw new IOException("材料版本回执无效。");
            }
            Blocked = true;
        }
        catch (Service.RequestRejected error) when (error.Status is HttpStatusCode.BadRequest or HttpStatusCode.RequestEntityTooLarge)
        {
            throw; // Input was rejected before commit. Let the user correct it.
        }
        catch (Service.RequestRejected error) when (error.Status is HttpStatusCode.Conflict or HttpStatusCode.NotFound
            or HttpStatusCode.MethodNotAllowed)
        {
            Blocked = true;
            var message = error.Status == HttpStatusCode.Conflict
                ? (fromPreview ? "材料或本机服务已变化。请刷新资料库后重新选择材料。"
                    : "材料或本机服务已变化。草稿仍在本窗口，请复制后重新打开材料。")
                : (fromPreview ? "本机服务版本不支持安全加入练习，请更新服务。"
                    : "本机服务版本不支持安全编辑。草稿仍在本窗口，请复制后更新服务。");
            throw new IOException(message, error);
        }
        catch (Exception error) when (error is IOException or HttpRequestException or JsonException
            or FormatException or InvalidOperationException or OperationCanceledException)
        {
            Blocked = true;
            throw new IOException(action == "enroll"
                ? (fromPreview ? "加入结果未确认。请在今日学习核对练习。"
                    : "加入结果未确认。草稿仍在本窗口，请在今日学习核对练习。")
                : "操作结果未确认。草稿仍在本窗口，请先核对当前版本。", error);
        }
        finally { busy = false; }
    }

    public async Task<JsonNode?> Inspect()
    {
        try
        {
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(10));
            var reply = await api.Request(Route, Bound("get"), timeout.Token);
            if (reply["generation"]?.GetValue<string>() != generation) throw new IOException("本机服务已重启，请重新打开材料。");
            if (!reply.AsObject().ContainsKey("material")) throw new IOException("核对响应缺少材料状态。");
            return reply["material"] == null ? null : new MaterialEditor(api, kind, id, reply).Material;
        }
        catch (OperationCanceledException error) { throw new IOException("核对超时，请重试。", error); }
    }
}
