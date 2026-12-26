using System.IO;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace TranslateCraft;

internal record SoundGrade(string Word, string Sound, double Score);
internal record WordGrade(string Word, double? Score, string? Error);
internal record Take(DateTimeOffset At, string Text, string Lang, double? Total, double? Accuracy, double? Fluency, double? Complete, SoundGrade[] Phones)
{
    public WordGrade[] Words { get; init; } = [];
    internal static Take Parse(string text, string lang, JsonNode data)
    {
        var scores = data["PronunciationAssessment"] ?? data;
        double? Read(string key) => scores[key]?.GetValue<double>();
        var grades = new List<SoundGrade>();
        var words = new List<WordGrade>();
        foreach (var word in data["Words"]!.AsArray().OfType<JsonObject>())
        {
            var metrics = word["PronunciationAssessment"] ?? word;
            words.Add(new(word["Word"]!.ToString(), metrics["AccuracyScore"]?.GetValue<double>(), metrics["ErrorType"]?.ToString()));
            if (word["Phonemes"] is not JsonArray phones) continue;
            foreach (var phone in phones.OfType<JsonObject>())
                if ((phone["PronunciationAssessment"] ?? phone)["AccuracyScore"]?.GetValue<double>() is double score)
                    grades.Add(new(word["Word"]!.ToString(), phone["Phoneme"]!.ToString(), score));
        }
        return new(DateTimeOffset.Now, text, lang, Read("PronScore"), Read("AccuracyScore"), Read("FluencyScore"), Read("CompletenessScore"), grades.ToArray()) { Words = words.ToArray() };
    }
}
internal sealed class TrainingLog
{
    readonly string path;
    public List<Take> Items { get; } = new();
    public string? Error { get; private set; }
    public TrainingLog(string file)
    {
        path = file;
        try
        {
            if (!File.Exists(file)) return;
            var data = JsonSerializer.Deserialize<Take[]>(File.ReadAllBytes(file));
            if (data == null || data.Any(t => t == null || string.IsNullOrWhiteSpace(t.Text) || t.Lang is not ("en-US" or "en-GB") ||
                t.Words == null || t.Words.Any(w => w == null) || t.Phones == null || t.Phones.Any(p => p == null || string.IsNullOrEmpty(p.Sound) || string.IsNullOrEmpty(p.Word)))) throw new JsonException();
            Items.AddRange(data.Take(500));
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException)
        { Error = "档案无法读取，已保留原文件。新评分仅在本次运行显示。"; }
    }
    public IEnumerable<Take> Matches(string text, string lang) => Items.Where(t => t.Lang == lang && t.Text == text);
    public IEnumerable<SoundGrade> Weak(string lang, double threshold = 80) => WeakSounds(Items.Where(t => t.Lang == lang), threshold);
    internal static IEnumerable<SoundGrade> WeakSounds(IEnumerable<Take> takes, double threshold = 80) => takes.SelectMany(t => t.Phones)
        .Where(p => double.IsFinite(p.Score))
        .GroupBy(p => p.Sound).Select(g => g.Take(5).ToArray())
        .Select(a => new SoundGrade(a.MinBy(p => p.Score)!.Word, a[0].Sound, a.Average(p => p.Score)))
        .Where(p => p.Score < threshold).OrderBy(p => p.Score);
    public void Add(Take take)
    {
        Items.Insert(0, take);
        if (Items.Count > 500) Items.RemoveAt(500);
        if (Error != null) return;
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            File.WriteAllBytes(path + ".tmp", JsonSerializer.SerializeToUtf8Bytes(Items));
            File.Move(path + ".tmp", path, true);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        { Error = "写入失败，新评分仅在本次运行显示。"; }
    }
    public void Clear()
    {
        File.Delete(path + ".tmp"); File.Delete(path);
        Items.Clear(); Error = null;
    }
}
