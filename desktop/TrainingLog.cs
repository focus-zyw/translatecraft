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
    static bool ValidScore(double? score) => score == null || score is >= 0 and <= 100;

    static bool Valid(Take t) => !string.IsNullOrWhiteSpace(t.Text)
        && t.Lang is "en-US" or "en-GB"
        && ValidScore(t.Total) && ValidScore(t.Accuracy) && ValidScore(t.Fluency) && ValidScore(t.Complete)
        && t.Words != null && t.Words.All(w => w != null && !string.IsNullOrWhiteSpace(w.Word) && ValidScore(w.Score))
        && t.Phones != null && t.Phones.All(p => p != null && !string.IsNullOrWhiteSpace(p.Sound)
            && !string.IsNullOrWhiteSpace(p.Word) && ValidScore(p.Score));

    public TrainingLog(string file)
    {
        path = Path.GetFullPath(file);
        try
        {
            using var input = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete);
            using var data = JsonDocument.Parse(input);
            if (data.RootElement.ValueKind != JsonValueKind.Array) throw new JsonException();
            int invalid = 0;
            foreach (var row in data.RootElement.EnumerateArray())
            {
                try
                {
                    var t = row.Deserialize<Take>();
                    if (t == null || !Valid(t)) { invalid++; continue; }
                    if (Items.Count < 500) Items.Add(t);
                }
                catch (JsonException) { invalid++; }
            }
            if (invalid > 0)
                Error = $"档案中有 {invalid} 条异常记录，已只读显示有效记录。新评分仅本次可见。请备份并修复 {Path.GetFileName(path)} 后重启。";
        }
        catch (FileNotFoundException) { }
        catch (DirectoryNotFoundException) { }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException)
        { Error = $"档案无法读取，已保留原文件。新评分仅本次可见。请备份并检查 {Path.GetFileName(path)} 的格式和权限后重启。"; }
    }
    public IEnumerable<Take> Matches(string text, string lang) => Items.Where(t => t.Lang == lang && t.Text == text);
    public IEnumerable<SoundGrade> Weak(string lang, double threshold = 80) => WeakSounds(Items.Where(t => t.Lang == lang), threshold);
    internal static IEnumerable<SoundGrade> WeakSounds(IEnumerable<Take> takes, double threshold = 80) => takes.SelectMany(t => t.Phones)
        .Where(p => double.IsFinite(p.Score))
        .GroupBy(p => p.Sound).Select(g => g.Take(5).ToArray())
        .Select(a => new SoundGrade(a.MinBy(p => p.Score)!.Word, a[0].Sound, a.Average(p => p.Score)))
        .Where(p => p.Score < threshold).OrderBy(p => p.Score);
    // Lock a stable sibling because replacing the log changes its file identity.
    FileStream AcquireWriter()
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        for (int attempt = 0; ; attempt++)
        {
            try { return new FileStream(path + ".lock", FileMode.OpenOrCreate, FileAccess.Write, FileShare.None); }
            catch (IOException) when (attempt < 20) { System.Threading.Thread.Sleep(10); }
        }
    }

    void Prepend(Take take)
    {
        Items.Insert(0, take);
        if (Items.Count > 500) Items.RemoveAt(500);
    }

    public void Add(Take take)
    {
        if (Error != null) { Prepend(take); return; }
        try
        {
            using var writer = AcquireWriter();
            var latest = new TrainingLog(path);
            if (latest.Error != null)
            {
                Error = latest.Error;
                Prepend(take);
                return;
            }
            latest.Prepend(take);
            var bytes = JsonSerializer.SerializeToUtf8Bytes(latest.Items);
            using (var output = new FileStream(path + ".tmp", FileMode.Create, FileAccess.Write, FileShare.None))
            {
                output.Write(bytes);
                output.Flush(true);
            }
            File.Move(path + ".tmp", path, true);
            Items.Clear();
            Items.AddRange(latest.Items);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            Prepend(take);
            Error = "档案忙或写入失败，新评分仅本次可见。请检查磁盘空间、文件权限及其他窗口后重启。";
        }
    }
    public void Clear()
    {
        using var writer = AcquireWriter();
        File.Delete(path + ".tmp"); File.Delete(path);
        Items.Clear(); Error = null;
    }
}
