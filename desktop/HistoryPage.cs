using System.IO;
using System.Net;
using System.Net.Http;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace TranslateCraft;

internal enum HistoryChange { Applied, Missing, Stale, Unsupported, Unconfirmed }

internal sealed class HistoryPage(Service api, JsonNode data, string? generation)
{
    public JsonArray Items { get; } = data["items"]!.AsArray();
    public bool HasMore { get; } = data["has_more"]?.GetValue<bool>() == true;
    public bool CanChange => generation != null;

    public static async Task<HistoryPage> Load(Service api, string query, int page, bool starred, CancellationToken ct)
    {
        var path = $"/api/history?q={Uri.EscapeDataString(query)}&page={page}&starred={(starred ? 1 : 0)}";
        using var budget = CancellationTokenSource.CreateLinkedTokenSource(ct);
        budget.CancelAfter(TimeSpan.FromSeconds(10));
        try
        {
            var data = await api.Request(path, ct: budget.Token);
            ct.ThrowIfCancellationRequested();
            var generation = data["generation"]?.GetValue<string>();
            return new HistoryPage(api, data, Guid.TryParseExact(generation, "N", out _) ? generation : null);
        }
        catch (OperationCanceledException error) when (!ct.IsCancellationRequested)
        {
            throw new IOException("等待本机历史记录超时，请重试。", error);
        }
    }

    private long RecordId(JsonNode row) => ReferenceEquals(row.Parent, Items)
        ? row["id"]!.GetValue<long>() : throw new ArgumentException("这条记录不属于当前历史列表。", nameof(row));

    public Task<HistoryChange> Star(JsonNode row, bool starred, CancellationToken ct) =>
        Commit(new { action = "star", id = RecordId(row), starred }, ct);

    public Task<HistoryChange> Delete(JsonNode row, CancellationToken ct) =>
        Commit(new { action = "delete", id = RecordId(row) }, ct);

    public Task<HistoryChange> ClearUnstarred(CancellationToken ct) =>
        Commit(new { action = "clear_unstarred" }, ct);

    private async Task<HistoryChange> Commit(object body, CancellationToken ct)
    {
        ct.ThrowIfCancellationRequested();
        if (generation == null) return HistoryChange.Unsupported;
        using var budget = CancellationTokenSource.CreateLinkedTokenSource(ct);
        budget.CancelAfter(TimeSpan.FromSeconds(10));
        try
        {
            // The dedicated path prevents older services from silently ignoring the generation.
            var reply = await api.Request("/api/history/commit", body, budget.Token, generation);
            ct.ThrowIfCancellationRequested();
            if (reply["generation"]?.GetValue<string>() == generation && reply["ok"]?.GetValue<bool>() is bool ok)
                return ok ? HistoryChange.Applied : HistoryChange.Missing;
        }
        catch (Service.RequestRejected error) when (error.Status == HttpStatusCode.Conflict)
        {
            return HistoryChange.Stale;
        }
        catch (Service.RequestRejected error) when (error.Status == HttpStatusCode.NotFound)
        {
            return HistoryChange.Unsupported;
        }
        catch (Exception error) when (!ct.IsCancellationRequested && error is (IOException or HttpRequestException
            or JsonException or FormatException or InvalidOperationException or OperationCanceledException)) { }
        // A lost response may follow a commit. Let the caller refresh without resubmitting.
        return HistoryChange.Unconfirmed;
    }
}
