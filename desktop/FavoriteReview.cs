using System.IO;
using System.Net;
using System.Net.Http;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace TranslateCraft;

internal sealed class FavoriteReview(Service api, string generation, bool persistent, long revision,
    FavoriteReview.Card[] cards, bool needsStart)
{
    internal sealed record Card(long Id, string Source, string Translation, string Grade);
    private sealed record Submission(Card[] Cards, string RequestId);

    private long revision = revision;
    private Submission? pending;
    public IReadOnlyList<Card> Cards { get; private set; } = cards;
    public Card? Current => Cards.FirstOrDefault(card => card.Grade == "pending");
    public bool NeedsStart { get; private set; } = needsStart;
    public bool Unconfirmed => pending != null;
    public string? Blocked { get; private set; }
    public bool Persistent => persistent;

    private const string Restarted = "本机服务或复习进度已变化。请关闭此窗口，重新打开收藏复习。";
    private const string Upgrade = "本机服务版本不支持安全保存。请更新或重启本机服务后重新打开收藏复习。";

    public static async Task<FavoriteReview> Open(Service api, CancellationToken ct)
    {
        var snapshot = await Request(api, "/api/review", ct);
        var generation = snapshot["generation"]?.GetValue<string>();
        if (string.IsNullOrEmpty(generation) || !Guid.TryParseExact(generation, "N", out _))
            throw new IOException(Upgrade);
        var persistent = snapshot["persistent"]!.GetValue<bool>();
        var revision = snapshot["revision"]!.GetValue<long>();
        var rows = snapshot["cards"]!.AsArray();
        var needsStart = rows.Count == 0;
        if (needsStart)
        {
            var history = await Request(api, "/api/history?starred=1", ct);
            if (history["generation"]?.GetValue<string>() != generation)
                throw new IOException(Restarted);
            rows = history["items"]!.AsArray();
        }
        var cards = rows.Select(row => new Card(row!["id"]!.GetValue<long>(), row["source_text"]!.GetValue<string>(),
            row["translation"]!.GetValue<string>(), needsStart ? "pending" : row["grade"]!.GetValue<string>())).ToArray();
        return new FavoriteReview(api, generation, persistent, revision, cards, needsStart);
    }

    public Task Start(CancellationToken ct) => NeedsStart && Cards.Count > 0
        ? Submit(Cards.ToArray(), ct) : Task.CompletedTask;

    public Task Grade(Card card, string grade, CancellationToken ct)
    {
        if (NeedsStart || !ReferenceEquals(Current, card) || grade is not ("known" or "retry"))
            throw new InvalidOperationException("请重新打开当前条目后再评分。");
        return Submit(Cards.Select(row => ReferenceEquals(row, card) ? row with { Grade = grade } : row).ToArray(), ct);
    }

    public Task Retry(CancellationToken ct)
    {
        if (Current != null || !Cards.Any(row => row.Grade == "retry"))
            throw new InvalidOperationException("本轮还有未作答的条目，或没有需要重练的条目。");
        var next = Cards.Where(row => row.Grade == "known")
            .Concat(Cards.Where(row => row.Grade == "retry").Select(row => row with { Grade = "pending" }));
        return Submit(next.ToArray(), ct);
    }

    private async Task Submit(Card[] staged, CancellationToken ct)
    {
        ct.ThrowIfCancellationRequested();
        if (Unconfirmed || Blocked != null) throw new InvalidOperationException("请先核对保存进度。");
        if (!Persistent)
        {
            Cards = staged;
            NeedsStart = false;
            return;
        }
        pending = new Submission(staged, Guid.NewGuid().ToString("N"));
        try
        {
            // Older backends do not have this route, so they cannot ignore the generation header.
            var reply = await Request(api, "/api/review/commit", ct, new
            {
                @base = revision,
                request_id = pending.RequestId,
                cards = staged.Select(row => new { id = row.Id, grade = row.Grade })
            }, generation);
            if (reply["ok"]?.GetValue<bool>() == true && reply["generation"]?.GetValue<string>() == generation &&
                reply["revision"]?.GetValue<long>() is long saved && saved > revision)
            {
                Apply(saved);
                return;
            }
        }
        catch (Service.RequestRejected error) when (error.Status is HttpStatusCode.NotFound or HttpStatusCode.Conflict
            or HttpStatusCode.BadRequest)
        {
            pending = null;
            Blocked = error.Status == HttpStatusCode.NotFound ? Upgrade : Restarted;
            return;
        }
        catch (Exception error) when (!ct.IsCancellationRequested && IsUncertain(error)) { }
        // A lost response may follow a commit. Read the receipt without replaying the grade.
        await Confirm(ct);
    }

    public async Task Confirm(CancellationToken ct)
    {
        if (pending == null || Blocked != null) return;
        try
        {
            var snapshot = await Request(api, "/api/review", ct);
            if (snapshot["generation"]?.GetValue<string>() != generation)
            {
                Blocked = "上次保存结果未确认。" + Restarted;
                return;
            }
            if (snapshot["receipt"]?.GetValue<string>() == pending.RequestId &&
                snapshot["revision"]?.GetValue<long>() is long saved && saved > revision)
                Apply(saved);
        }
        catch (Exception error) when (!ct.IsCancellationRequested && IsUncertain(error)) { }
    }

    private void Apply(long savedRevision)
    {
        Cards = pending!.Cards;
        pending = null;
        revision = savedRevision;
        NeedsStart = false;
    }

    private static bool IsUncertain(Exception error) => error is IOException or HttpRequestException or
        JsonException or FormatException or InvalidOperationException or OperationCanceledException;

    private static async Task<JsonNode> Request(Service api, string path, CancellationToken ct,
        object? body = null, string? generation = null)
    {
        using var budget = CancellationTokenSource.CreateLinkedTokenSource(ct);
        budget.CancelAfter(TimeSpan.FromSeconds(10));
        try
        {
            var result = await api.Request(path, body, budget.Token, generation);
            ct.ThrowIfCancellationRequested();
            return result;
        }
        catch (OperationCanceledException error) when (!ct.IsCancellationRequested)
        {
            throw new IOException("等待本机复习服务超时，请重试。", error);
        }
    }
}
