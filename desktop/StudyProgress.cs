using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;

namespace TranslateCraft;

internal sealed partial class PronunciationLab
{
    string? recordingAttempt;
    readonly Dictionary<string, object> unsaved = new();
    readonly HashSet<string> skipped = new();
    internal string Accent => Lang;
    internal static string TaskKey(string text) => Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(text.Trim().Replace("\r\n", "\n")))).ToLowerInvariant();
    internal async Task<JsonNode> RefreshPlan()
    {
        string lang = Lang;
        foreach (var pair in unsaved.ToArray())
        {
            await api.Request("/api/learning/attempts", pair.Value);
            unsaved.Remove(pair.Key);
        }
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
    async Task Complete(string text, string mode, string outcome, string? id = null)
    {
        string lang = Lang;
        id ??= Guid.NewGuid().ToString("N");
        var body = new { attempt_id = id, task = TaskKey(text), mode, lang, outcome };
        unsaved[id] = body;
        try
        {
            await api.Request("/api/learning/attempts", body);
            unsaved.Remove(id);
            if (mode == "shadow" && DailyPlan(DateTime.Today).Any(l => l.Text == text))
                shadowDone.Add((DateTime.Today, lang, text));
        }
        catch (Exception) { status("进度未保存 · 打开今日学习时将重试"); }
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
