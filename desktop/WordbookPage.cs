using System.IO;
using System.Net;
using System.Net.Http;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace TranslateCraft;

internal sealed record WordbookQuery(string Query, int Page, string Exam, string State, string Order);
internal sealed record WordbookEntry(string Word, string Meaning, bool Known, bool Saved);

internal sealed class WordbookPage
{
    private const string ReadPath = "/api/materials";
    private const string CommitPath = "/api/materials/wordbooks";
    private const string Upgrade = "本机服务版本不支持安全修改词书，请更新服务。";
    private const string Refresh = "本机服务或词书已变化。请刷新后核对当前状态。";
    private const string Uncertain = "词条保存结果未确认。请刷新词书核对结果。";
    private readonly Service api;
    private readonly WordbookQuery query;
    private readonly string? generation;
    private bool writing;
    public bool CanWrite => generation != null && !writing && !Blocked;
    public bool Blocked { get; private set; }
    public int Page => query.Page;
    public int Pages { get; }
    public long Count { get; }
    public IReadOnlyList<WordbookEntry> Entries { get; }

    private WordbookPage(Service api, WordbookQuery query, JsonNode data)
    {
        this.api = api;
        var id = data["generation"] is JsonValue serial && serial.TryGetValue<string>(out var value) ? value : null;
        generation = Guid.TryParseExact(id, "N", out _) ? id : null;
        var page = data["page"]?.GetValue<int>() ?? 0;
        Pages = data["pages"]?.GetValue<int>() ?? 0;
        Count = data["count"]?.GetValue<long>() ?? -1;
        if (page < 1 || Pages < page || Count < 0 || data["items"] is not JsonArray rows)
            throw new IOException("词书结果不完整，请刷新。");
        this.query = query with { Page = page };
        Entries = rows.Select(row => new WordbookEntry(
            row?["word"]?.GetValue<string>() ?? throw new IOException("词条缺少原文。"),
            row?["meaning"]?.GetValue<string>() ?? throw new IOException("词条缺少释义。"),
            row?["known"]?.GetValue<bool>() ?? throw new IOException("词条缺少掌握状态。"),
            row?["saved"]?.GetValue<bool>() ?? throw new IOException("词条缺少收录状态。"))).ToArray();
    }

    private static async Task<JsonNode> Request(Service api, string path, WordbookQuery query,
        string action, string? generation = null, WordbookEntry? entry = null)
    {
        var body = new JsonObject
        {
            ["action"] = action, ["query"] = query.Query, ["page"] = query.Page, ["exam"] = query.Exam,
            ["state"] = query.State, ["order"] = query.Order,
        };
        if (entry != null)
        {
            body["word"] = entry.Word;
            body["generation"] = generation;
            if (action == "mastery") body["known"] = !entry.Known;
        }
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        return await api.Request(path, body, timeout.Token);
    }

    public static async Task<WordbookPage> Load(Service api, WordbookQuery query)
    {
        try { return new WordbookPage(api, query, await Request(api, ReadPath, query, "wordbooks")); }
        catch (OperationCanceledException error) { throw new IOException("读取词书超时，请刷新。", error); }
    }

    public Task<WordbookPage> ToggleMastery(WordbookEntry entry) => Commit(entry, "mastery");
    public Task<WordbookPage> Collect(WordbookEntry entry) => Commit(entry, "book_save");

    private async Task<WordbookPage> Commit(WordbookEntry entry, string action)
    {
        if (!CanWrite || !Entries.Any(row => ReferenceEquals(row, entry)) || (action == "book_save" && entry.Saved))
            throw new InvalidOperationException("请刷新词书后重新选择词条。");
        writing = true;
        try
        {
            var result = new WordbookPage(api, query, await Request(api, CommitPath, query, action, generation, entry));
            if (result.generation != generation) throw new IOException("词书回执来自不同的服务。");
            // A mastery filter may hide the updated row. In the unfiltered view it stays on its page.
            var updated = result.Entries.FirstOrDefault(row => row.Word == entry.Word);
            if (updated == null ? query.State == "all" :
                    action == "mastery" ? updated.Known == entry.Known : !updated.Saved)
                throw new IOException("词书回执未显示预期更改。");
            Blocked = true;
            return result;
        }
        catch (Service.RequestRejected error) when (error.Status is HttpStatusCode.Conflict
            or HttpStatusCode.NotFound or HttpStatusCode.MethodNotAllowed or HttpStatusCode.BadRequest)
        {
            Blocked = true;
            throw new IOException(error.Status switch
            {
                HttpStatusCode.NotFound or HttpStatusCode.MethodNotAllowed => Upgrade,
                HttpStatusCode.Conflict => Refresh,
                _ => error.Message
            }, error);
        }
        catch (Exception error) when (error is IOException or HttpRequestException or JsonException
            or FormatException or InvalidOperationException or OperationCanceledException)
        {
            Blocked = true;
            throw new IOException(Uncertain, error);
        }
        finally { writing = false; }
    }
}
