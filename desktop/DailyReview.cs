using System.IO;
using System.Net;
using System.Net.Http;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace TranslateCraft;

// A displayed queue owns one grade attempt. Uncertain submissions may only be queried.
internal sealed class DailyReview
{
    private const string Upgrade = "本机服务版本不支持安全评分，请更新服务并重新打开今日复习。";
    private const string Changed = "本机服务或复习进度已变化，请重新打开今日复习。";
    private readonly Service api;
    private readonly string generation;
    private readonly long id, version, attempts;
    private readonly string requestId = Guid.NewGuid().ToString("N");
    private int submitted, checking;

    public JsonNode Data { get; }
    public bool Unconfirmed { get; private set; }
    public string Message { get; private set; } = "";

    private DailyReview(Service api, JsonNode data)
    {
        this.api = api;
        Data = data;
        if (data["generation"] is not JsonValue value || !value.TryGetValue<string>(out var instance) ||
            !Guid.TryParseExact(instance, "N", out _) || !data.AsObject().ContainsKey("receipt"))
            throw new IOException(Upgrade);
        generation = instance;
        if (!data.AsObject().ContainsKey("card") || data["now"] == null || data["reviewed"] == null)
            throw new IOException("复习队列不完整，请重新打开今日复习。");
        if (data["card"] is JsonNode card)
        {
            id = card["id"]?.GetValue<long>() ?? 0;
            version = card["current_version"]?.GetValue<long>() ?? 0;
            attempts = card["attempts"]?.GetValue<long>() ?? -1;
            if (id <= 0 || version <= 0 || attempts < 0 || card["source_text"] == null || card["intervals"] == null)
                throw new IOException("材料信息不完整，请重新打开今日复习。");
        }
    }

    public static async Task<DailyReview> Open(Service api, CancellationToken ct)
    {
        var queue = await Request(api, "/api/materials", new { action = "daily" }, ct);
        return new DailyReview(api, queue);
    }

    public async Task<DailyReview?> Grade(string rating, CancellationToken ct)
    {
        ct.ThrowIfCancellationRequested();
        if (id <= 0 || Interlocked.Exchange(ref submitted, 1) != 0)
            throw new InvalidOperationException("请重新打开今日复习后再评分。");
        try
        {
            var reply = await Request(api, "/api/materials/rate", new
            {
                action = "rate", generation, request_id = requestId, id, @base = version, attempts, rating
            }, ct);
            if (reply["generation"]?.GetValue<string>() == generation &&
                reply["receipt"]?.GetValue<string>() == requestId && reply["scheduled"]?.GetValue<long>() > 0)
                return new DailyReview(api, reply);
        }
        catch (Service.RequestRejected error) when (error.Status is HttpStatusCode.NotFound or HttpStatusCode.MethodNotAllowed
            or HttpStatusCode.Conflict or HttpStatusCode.BadRequest)
        {
            Message = error.Status is HttpStatusCode.NotFound or HttpStatusCode.MethodNotAllowed ? Upgrade : Changed;
            return null;
        }
        catch (Exception error) when (!ct.IsCancellationRequested && Uncertain(error)) { }
        Unconfirmed = true;
        Message = "评分结果未确认。可只读核对，或重新打开今日复习查看进度。";
        return await Confirm(ct);
    }

    public async Task<DailyReview?> Confirm(CancellationToken ct)
    {
        if (!Unconfirmed || Interlocked.Exchange(ref checking, 1) != 0) return null;
        try
        {
            var reply = await Request(api, "/api/materials", new { action = "daily", generation, request_id = requestId }, ct);
            if (reply["generation"]?.GetValue<string>() == generation && reply["receipt"]?.GetValue<string>() == requestId)
            {
                var next = new DailyReview(api, reply);
                Unconfirmed = false;
                return next;
            }
        }
        catch (Service.RequestRejected error) when (error.Status == HttpStatusCode.Conflict)
        {
            Message = "上次评分结果未确认。" + Changed;
            Unconfirmed = false;
        }
        catch (Exception error) when (!ct.IsCancellationRequested && Uncertain(error)) { }
        finally { Interlocked.Exchange(ref checking, 0); }
        return null;
    }

    private static bool Uncertain(Exception error) => error is IOException or HttpRequestException or JsonException
        or FormatException or InvalidOperationException or OperationCanceledException;

    private static async Task<JsonNode> Request(Service api, string path, object body, CancellationToken ct)
    {
        using var budget = CancellationTokenSource.CreateLinkedTokenSource(ct);
        budget.CancelAfter(TimeSpan.FromSeconds(10));
        try
        {
            var reply = await api.Request(path, body, budget.Token);
            ct.ThrowIfCancellationRequested();
            return reply;
        }
        catch (OperationCanceledException error) when (!ct.IsCancellationRequested)
        {
            throw new IOException("等待本机复习服务超时，请重新打开今日复习。", error);
        }
    }
}
