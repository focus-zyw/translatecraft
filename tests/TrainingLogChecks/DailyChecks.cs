namespace TranslateCraft;

// Supply the host fields otherwise owned by WPF. No UI or learning server.
internal sealed partial class PronunciationLab
{
    static string HistoryPath = "";
    readonly TrainingLog training = new(Path.Combine(Path.GetDirectoryName(HistoryPath)!, "scores.json"));
    readonly LabHistory history = new(HistoryPath);
    readonly ContrastBank bank = ContrastBank.Default;
    readonly HashSet<string> skipped = [];
    readonly (string Text, string Translation)[] samples = [("a", ""), ("b", ""), ("c", "")];
    string Lang = "en-US";
    OriginSession? originSession => null;
    static string Mark(double? score) => score.ToString()!;
    internal static string TaskKey(string text) => text;
    internal static string FormatGroupLabel(ContrastGroup group, int side) => group.Labels[side];

    internal static void CheckDaily(string root, Action<bool, string> check)
    {
        HistoryPath = Path.Combine(root, "test-results.json");
        var lab = new PronunciationLab();
        var now = new DateTimeOffset(new DateTime(2026, 12, 31, 23, 59, 0, DateTimeKind.Local));
        var day = now.LocalDateTime.Date;
        var old = new Take(now.AddDays(-1), "ship", lab.Lang, 60, 60, null, null, [new("ship", "ɪ", 60)]);
        lab.training.Add(old with { At = now.AddDays(-15), Lang = "en-GB", Text = "older" });
        var historical = lab.coach.AnalyzeSpeaking(lab.training.Items, lab.bank, "en-GB", now);
        check(historical.HasAnyCloudScores && historical.TotalScoredTakesInWindow == 0, "older scores retained outside coaching window");
        lab.training.Add(old);
        check(lab.DailyPlan(day)[0] is { Text: "ship", Done: false }, "past score selects practice without completing it");
        lab.training.Add(old with { At = now, Lang = "en-GB" });
        check(!lab.DailyPlan(day)[0].Done, "accent isolation");
        lab.training.Add(old with { At = now });
        lab.coach.Defer("fixture", now);
        lab = new PronunciationLab();
        check(lab.DailyPlan(day)[0].Done && lab.coach.IsDeferred("fixture", now), "score and deferral survive reopen");
        check(!lab.DailyPlan(day.AddDays(1))[0].Done && lab.coach.IsDeferred("fixture", now.AddMinutes(2))
              && !lab.coach.IsDeferred("fixture", now.AddDays(1)), "midnight resets completion independently of deferral");
        lab.training.Add(old with { At = now.AddMinutes(2), Text = "sit", Phones = [new("sit", "ɪ", 50)] });
        lab = new PronunciationLab();
        var group = lab.bank.Groups.First(g => g.Locales.Contains(lab.Lang) && g.Pairs.Length > 0);
        var pair = group.Pairs[0];
        lab.history.Append(new PairAttempt(now.AddMinutes(2), pair.Words[0].Text, pair.Words[1].Text,
            0, 1, pair.Id, group.Id, "blind", lab.Lang));
        lab = new PronunciationLab();
        check(lab.DiagnoseListening(now).TotalAttemptsInWindow == 0 &&
              lab.DiagnoseListening(now.AddMinutes(2)).TotalAttemptsInWindow == 1,
              "listening evidence respects the same clock boundary");
        var before = lab.DiagnoseSpeaking(now);
        var after = lab.DiagnoseSpeaking(now.AddMinutes(2));
        check(before.TotalScoredTakesInWindow == 2 && before.Recommendations.Count == 0,
              "clock rollback excludes future evidence");
        check(after.TotalScoredTakesInWindow == 3 && after.Recommendations.Count == 1,
              "record becomes eligible at its timestamp without data loss");
    }
}
