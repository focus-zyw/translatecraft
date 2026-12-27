using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;

namespace TranslateCraft;

internal sealed partial class PronunciationLab
{
    string? recordingAttempt;
    readonly Dictionary<string, object> unsaved = new();
    readonly HashSet<string> submitting = new();
    internal int PendingGrades => unsaved.Count;
    internal const string ProgressWarning = "学习进度保存未确认 · 请在今日学习中重试，退出后将丢失待重试请求";
    readonly HashSet<string> skipped = new();
    internal string Accent => Lang;
    internal static string TaskKey(string text) => Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(text.Trim().Replace("\r\n", "\n")))).ToLowerInvariant();
    internal async Task<JsonNode> RefreshPlan()
    {
        string lang = Lang;
        var data = await api.Request("/api/learning/today", new { lang });
        if (lang != Lang) return await RefreshPlan();
        var done = data["completed"]!.AsArray().Select(x => x!.ToString()).ToHashSet();
        skipped.Clear();
        foreach (var key in data["skipped"]!.AsArray()) skipped.Add(key!.ToString());
        var today = DateTime.Today;
        shadowDone.RemoveWhere(x => x.Date != today);
        foreach (var item in DailyPlan(today)) if (done.Contains(TaskKey(item.Text))) shadowDone.Add((today, lang, item.Text));
        return data;
    }
    // UI-thread only. Retain just the original ledger request until acknowledged.
    async Task<bool> SaveGrade(string id, object body)
    {
        if (!submitting.Add(id)) return false;
        try
        {
            var result = await api.Request("/api/learning/attempts", body);
            if (result["saved"]?.GetValue<bool>() != true) throw new InvalidDataException();
            unsaved.Remove(id);
            return true;
        }
        catch (Exception)
        {
            unsaved[id] = body;
            status(ProgressWarning);
            return false;
        }
        finally { submitting.Remove(id); }
    }
    internal async Task RetryGrades()
    {
        foreach (var id in unsaved.Keys.ToArray())
            if (unsaved.TryGetValue(id, out var body) && !await SaveGrade(id, body)) break;
    }
    Task CompleteRecording(string text)
    {
        // A shadow recording and its optional assessment share one completion.
        // Only RetryGrades may resubmit a request with uncertain acknowledgement.
        if (recordingAttempt != null)
        {
            if (unsaved.ContainsKey(recordingAttempt)) status(ProgressWarning);
            return Task.CompletedTask;
        }
        recordingAttempt = Guid.NewGuid().ToString("N");
        return Complete(text, "shadow", "complete", recordingAttempt);
    }
    async Task Complete(string text, string mode, string outcome, string? id = null)
    {
        string lang = Lang;
        id ??= Guid.NewGuid().ToString("N");
        if (unsaved.ContainsKey(id)) { status(ProgressWarning); return; }
        var body = new { attempt_id = id, task = TaskKey(text), mode, lang, outcome };
        if (await SaveGrade(id, body) && mode == "shadow" && DailyPlan(DateTime.Today).Any(l => l.Text == text))
            shadowDone.Add((DateTime.Today, lang, text));
    }
    internal void OpenProfile() => ShowTraining();
    internal bool HasSkipped(string text) => skipped.Contains(TaskKey(text));
    internal void ReviewErrors() { SelectMode(true); ReviewPairs(Mistakes()); }
    internal int ErrorCount => Mistakes().Count;
    internal string Profile()
    {
        var rows = training.Items.Where(t => t.Lang == Lang).ToList();
        var weak = string.Join("   ", training.Weak(Lang, coach.Config.LowScoreThreshold).Take(4)
            .Select(w => $"/{bank.Phonemes.Resolve(w.Sound, Lang).Entry?.TeachingIpa ?? w.Sound}/ {w.Score:F0}"));
        var recent = rows.Where(t => t.Total != null).Take(5).ToArray();
        string score = recent.Length > 0 ? $"近 {recent.Length} 次均分 {recent.Average(x => x.Total):F1}" : "暂无评分";
        return $"{Lang}    {score}    盲听待重练 {ErrorCount} 组    " + (weak == "" ? "暂无薄弱音素" : "重点练习  " + weak);
    }
}
