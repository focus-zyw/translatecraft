// Run with dotnet run --project tests/TrainingLogChecks --artifacts-path <temp-directory>
using System.Text.Json;
using TranslateCraft;

var root = Directory.CreateTempSubdirectory();
var failures = 0;
void Check(bool ok, string name)
{
    Console.WriteLine($"{(ok ? "PASS" : "FAIL")} {name}");
    if (!ok) failures++;
}

try
{
    PronunciationLab.CheckDaily(root.FullName, Check);
    await PronunciationLab.CheckProgress(Check);
    await PronunciationLab.CheckScoreWrites(root.FullName, Check);
    await ListeningChecks.Run(root.FullName, Check);
    ListeningChecks.CheckFirstAttempts(root.FullName, Check);
    ListeningChecks.CheckContext(Check);
    await CoachChecks.Run(root.FullName, Check);
    var path = Path.Combine(root.FullName, "training.json");
    var take = new Take(DateTimeOffset.UtcNow, "ship", "en-US", 70, 80, null, null, [new("ship", "ɪ", 60)]);
    var first = new TrainingLog(path);
    var second = new TrainingLog(path);
    first.Add(take);
    second.Add(take with { Text = "sheep" });
    Check(new TrainingLog(path).Items.Select(t => t.Text).SequenceEqual(["sheep", "ship"]), "stale writer preserves acknowledged take");
    first.Clear();
    second.Add(take with { Text = "new" });
    Check(new TrainingLog(path).Items.SingleOrDefault(t => t.Text == "new") != null &&
          new TrainingLog(path).Items.Count == 1, "stale writer respects clear");

    var legacy = JsonSerializer.Serialize(take).Replace(",\"Words\":[]", "");
    var mixed = $"[{legacy},null,{{\"Phones\":false}},{legacy}]";
    File.WriteAllText(path, mixed);
    var damaged = new TrainingLog(path);
    Check(damaged.Error != null && damaged.Matches("ship", "en-US").Count() == 2 &&
          damaged.Weak("en-US").Single().Score == 60, "read valid legacy rows around malformed rows");
    damaged.Add(take);
    Check(File.ReadAllText(path) == mixed && damaged.Items.Count == 3, "keep original bytes and show session score");
    File.WriteAllText(path, "[{");
    var truncated = new TrainingLog(path);
    truncated.Add(take);
    Check(truncated.Error != null && File.ReadAllText(path) == "[{", "preserve truncated file");

    File.WriteAllText(path, $"[{legacy}]");
    File.WriteAllText(path + ".tmp", "[");
    var resumed = new TrainingLog(path);
    resumed.Add(take);
    Check(resumed.Error == null && new TrainingLog(path).Items.Count == 2, "ignore interrupted temporary write");
    var stale = new TrainingLog(path);
    File.WriteAllText(path, "[{");
    stale.Add(take);
    Check(stale.Error != null && File.ReadAllText(path) == "[{", "recheck damaged disk before writing");

    stale.Clear();
    var writers = Enumerable.Range(0, 4).Select(_ => new TrainingLog(path)).ToArray();
    using var start = new ManualResetEventSlim();
    var jobs = writers.Select((log, index) => Task.Run(() =>
    {
        start.Wait();
        for (int i = 0; i < 5; i++) log.Add(take with { Text = $"{index}-{i}" });
    })).ToArray();
    start.Set();
    await Task.WhenAll(jobs);
    Check(writers.All(log => log.Error == null) &&
          new TrainingLog(path).Items.Select(t => t.Text).Distinct().Count() == 20, "concurrent writers retain all scores");
    var before = File.ReadAllBytes(path);
    Directory.CreateDirectory(path + ".tmp");
    var blocked = new TrainingLog(path);
    blocked.Add(take);
    Check(blocked.Error != null && blocked.Items.Count == 21 && File.ReadAllBytes(path).SequenceEqual(before),
          "failed staging keeps committed bytes and session score");
    Directory.Delete(path + ".tmp");
    File.WriteAllText(path, JsonSerializer.Serialize(Enumerable.Range(0, 500).Select(i => take with { Text = i.ToString() })));
    new TrainingLog(path).Add(take);
    var capped = new TrainingLog(path);
    Check(capped.Items.Count == 500 && capped.Items.First().Text == "ship" && capped.Items.Last().Text == "498",
          "newest 500 retained");
    var overflow = legacy.Replace(":80,", ":1e999,");
    File.WriteAllText(path, $"[{legacy},{overflow}]");
    var invalidScore = new TrainingLog(path);
    Check(invalidScore.Error != null && invalidScore.Items.Count == 1, "nonfinite score cannot poison next save");
}
finally { root.Delete(true); }
return failures == 0 ? 0 : 1;
