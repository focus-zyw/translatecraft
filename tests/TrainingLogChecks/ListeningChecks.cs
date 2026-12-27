using System.Text.Json;
using TranslateCraft;

internal static class ListeningChecks
{
    internal static void CheckContext(Action<bool, string> check)
    {
        var bank = ContrastBank.Default;
        var coach = new LabCoach("", new CoachConfig(MinListeningItems: 2, MinListeningErrors: 2));
        var now = DateTimeOffset.UnixEpoch;
        PairAttempt Miss(string word, string other, string accent, int minutes) =>
            new(now.AddMinutes(minutes), word, other, 0, 1, $"pair-{word}-{other}", "vowel-kit-fleece",
                "context", accent, $"frame-{word}-{other}-1");
        PairAttempt[] rows = [
            Miss("ship", "sheep", "en-GB", 0), Miss("fill", "feel", "en-US", -1),
            Miss("fill", "feel", "en-GB", -2), Miss("ship", "sheep", "en-US", -3)
        ];
        var quiz = new PairQuizState();
        foreach (var (accent, target) in new[] { ("en-US", "fill-feel"), ("en-GB", "ship-sheep") })
        {
            var rec = coach.AnalyzeListening(rows, bank, accent, now).Recommendations.Single();
            check(rec.Accent == accent && rec.Mode == "context" && rec.RecommendedPairId == $"pair-{target}" &&
                  rec.RecommendedFrameId == $"frame-{target}-1", $"context recommendation for {accent}");
            var pair = rec.Group.Pairs.Single(p => p.Id == rec.RecommendedPairId);
            // The current non-review WPF path calls PickFrame without a preferred ID.
            var frame = PairQuizState.PickFrame(pair, rec.Accent);
            quiz.StartQuestion(PairQuizState.ParseMode(rec.Mode), true, 0, frame?.Id);
            check(quiz.Mode == PairMode.Context && quiz.FrameId == rec.RecommendedFrameId &&
                  ContrastBank.IsEnabledForLocale(pair, accent), $"context quiz state for {accent}");
        }
        quiz.StartQuestion(PairMode.Abx, false, 1);
        check(quiz.FrameId == null, "ABX does not inherit the previous sentence frame");
    }

    internal static void CheckFirstAttempts(string root, Action<bool, string> check)
    {
        var file = Path.Combine(root, "first-attempts.json");
        var bank = ContrastBank.Default;
        var coach = new LabCoach("", new CoachConfig(MinListeningItems: 2, MinListeningErrors: 2));
        var now = DateTimeOffset.UnixEpoch;
        var history = new LabHistory(file);
        // Same recorded instant, with the original word order reversed and no pair id.
        var reversed = new PairAttempt(now, "sheep", "ship", 0, 1, Lang: "en-US");
        history.Append(reversed);
        history.Append(new PairAttempt(now, "ship", "sheep", 1, 1, "pair-ship-sheep", Lang: "en-US"));
        history.Append(new PairAttempt(now, "sit", "seat", 0, 1, Lang: "en-US"));
        history.Append(reversed with { Mode = "abx" });
        history.Append(reversed with { Lang = null, Left = "bit", Right = "beat" });
        var reopened = new LabHistory(file);
        var mistakes = reopened.Mistakes(bank, "en-US").Where(m => m.PairId == "pair-ship-sheep").ToList();
        check(mistakes.Count == 1 && mistakes[0].Mode == "abx", "latest correction clears only reversed blind mistake");
        var diag = coach.AnalyzeListening(reopened.Items, bank, "en-US", now);
        check(diag.LegacyUnknownAccentCount == 1 && diag.TotalAttemptsInWindow == 4 &&
              diag.MaxGroupDistinctItems == 2, "keep unknown accents and ABX out of blind sample");
        check(diag.Recommendations is [{ Mode: "blind", FirstAttemptErrors: 2, Side0As1Errors: 1,
              Side1As0Errors: 1, RecommendedPairId: "pair-sit-seat" }],
              "equal timestamps keep first answers and canonical error directions");

        history.Append(new PairAttempt(now, "sit", "seat", 0, 0, Mode: "abx", Lang: "en-US"));
        history.Append(new PairAttempt(now, "sit", "seat", 0, 1, Mode: "abx", Lang: "en-US"));
        diag = coach.AnalyzeListening(new LabHistory(file).Items, bank, "en-US", now);
        check(!diag.Recommendations.Any(r => r.Mode == "abx"), "late retry error does not count as first ABX answer");
    }

    internal static async Task Run(string root, Action<bool, string> check)
    {
        var file = Path.Combine(root, "listening.json");
        var bank = ContrastBank.Default;
        var swapped = new PairAttempt(DateTimeOffset.UnixEpoch, "sheep", "ship", 0, 1);
        var correction = new PairAttempt(swapped.Time.AddMinutes(1), "ship", "sheep", 1, 1,
            "pair-ship-sheep", "vowel-kit-fleece", "blind", "en-US");
        var other = new PairAttempt(correction.Time.AddMinutes(1), "bed", "bad", 1, 0);
        new LabHistory(file).Append(swapped);
        var stale = new LabHistory(file);
        new LabHistory(file).Append(correction);
        stale.Append(other);
        var saved = new LabHistory(file);
        check(saved.Items.SequenceEqual([other, correction, swapped]) &&
              saved.Mistakes(bank, "en-US").Single().PairId == "pair-bed-bad", "stale append keeps corrected mistake cleared");
        File.Delete(file);
        stale.Append(correction);
        check(new LabHistory(file).Items.SequenceEqual([correction]), "removed listening history stays removed");

        var legacy = JsonSerializer.Serialize(swapped);
        var missing = """{"Left":"ship","Right":"sheep","Answer":0}""";
        File.WriteAllText(file, $"[{missing},{legacy}]");
        var incomplete = new LabHistory(file);
        check(incomplete.Error != null && incomplete.Mistakes(bank).Count == 1, "missing choice cannot fabricate a correct answer");
        var mixed = $"[{legacy},null,{{\"Answer\":false}},{JsonSerializer.Serialize(other)}]";
        File.WriteAllText(file, mixed);
        var damaged = new LabHistory(file);
        damaged.Append(correction);
        check(damaged.Error != null && damaged.Items.SequenceEqual([correction, swapped, other]) &&
              File.ReadAllText(file) == mixed, "valid legacy attempts readable without rewriting malformed rows");
        File.WriteAllText(file, "[");
        stale.Append(other);
        check(stale.Error != null && File.ReadAllText(file) == "[", "stale append protects truncated history");

        File.WriteAllText(file, $"[{legacy}]");
        File.WriteAllText(file + ".tmp", "[");
        new LabHistory(file).Append(correction);
        check(new LabHistory(file).Items.SequenceEqual([correction, swapped]), "partial temp file never replaces committed attempts");
        Directory.CreateDirectory(file + ".tmp");
        var blocked = new LabHistory(file);
        blocked.Append(other);
        check(blocked.Error != null && blocked.Items.Count == 3 && new LabHistory(file).Items.Count == 2,
              "failed staging keeps disk and session attempts separate");
        Directory.Delete(file + ".tmp");

        var writers = Enumerable.Range(0, 4).Select(_ => new LabHistory(file)).ToArray();
        using var gate = new ManualResetEventSlim();
        var jobs = writers.Select((writer, index) => Task.Run(() =>
        {
            gate.Wait();
            for (int i = 0; i < 5; i++) writer.Append(other with { Left = $"fixture-{index}-{i}" });
        })).ToArray();
        gate.Set();
        await Task.WhenAll(jobs);
        var rows = new LabHistory(file).Items;
        check(writers.All(w => w.Error == null) && rows.Count == 22 && rows.Distinct().Count() == 22,
              "four listening writers retain all 20 new and two prior attempts");
        File.WriteAllText(file, JsonSerializer.Serialize(Enumerable.Repeat(swapped, 500)));
        new LabHistory(file).Append(correction);
        var capped = new LabHistory(file);
        check(capped.Items.Count == 500 && capped.Items[0] == correction && capped.Mistakes(bank).Count == 0,
              "retain repeated attempts and apply newest correction at capacity");
    }
}
