using TranslateCraft;

internal static class CoachChecks
{
    internal static async Task Run(string root, Action<bool, string> check)
    {
        var path = Path.Combine(root, "rules.json");
        var now = DateTimeOffset.UnixEpoch;
        File.WriteAllText(path, """{"WindowDays":21}""");
        var a = new LabCoach(path);
        var b = new LabCoach(path);
        a.Defer("listen", now);
        b.Defer("speak", now);
        var both = new LabCoach(path);
        check(both.IsDeferred("listen", now) && both.IsDeferred("speak", now) &&
              both.Config.WindowDays == 21, "independent deferrals retain legacy preferences");

        a.UpdateConfig(a.Config with { WindowDays = 28 });
        b.UpdateConfig(b.Config with { LowScoreThreshold = 75 });
        var rules = new LabCoach(path);
        check(rules.Config.WindowDays == 28 && rules.Config.LowScoreThreshold == 75 &&
              rules.IsDeferred("listen", now) && rules.IsDeferred("speak", now), "merge unrelated rule edits");
        a.ClearDeferred();
        var cleared = new LabCoach(path);
        check(cleared.Config.DeferredUntil!.Count == 0 && cleared.Config.LowScoreThreshold == 75,
              "clear only deferrals");
        b.Defer("later", now);
        var later = new LabCoach(path);
        check(later.Config.DeferredUntil!.Count == 1 && later.IsDeferred("later", now),
              "stale window cannot revive cleared reminders");
        a.Reset();
        var reset = new LabCoach(path);
        check(reset.Config.WindowDays == 14 && reset.Config.LowScoreThreshold == 80 &&
              reset.Config.DeferredUntil!.Count == 0, "explicit full reset");
        later.Defer("fresh", now);
        var fresh = new LabCoach(path);
        check(fresh.Config.WindowDays == 14 && fresh.Config.DeferredUntil!.Count == 1,
              "fresh deferral preserves another window's reset");

        var snapshot = fresh.Config;
        new LabCoach(path).UpdateConfig(snapshot with { WindowDays = 35 });
        fresh.Defer("after-dialog-open", now);
        fresh.UpdateConfig(snapshot with { MinSpeakingWords = 4 }, snapshot);
        var merged = new LabCoach(path);
        check(merged.Config.WindowDays == 35 && merged.Config.MinSpeakingWords == 4 && merged.IsDeferred("after-dialog-open", now),
              "dialog compares edits to the original displayed values");
        merged.UpdateConfig(merged.Config with { WindowDays = 14 });
        check(new LabCoach(path).Config.WindowDays == 14, "fresh explicit edit can restore default value");

        var clients = Enumerable.Range(0, 4).Select(_ => new LabCoach(path)).ToArray();
        using var gate = new ManualResetEventSlim();
        var jobs = clients.Select((client, i) => Task.Run(() =>
        {
            gate.Wait();
            client.Defer($"key-{i}", now);
        })).ToArray();
        gate.Set();
        await Task.WhenAll(jobs);
        var saved = new LabCoach(path);
        check(clients.All(c => c.Error == null) && Enumerable.Range(0, 4).All(i => saved.IsDeferred($"key-{i}", now)),
              "four simultaneous deferrals survive restart");
        var before = File.ReadAllText(path);
        Directory.CreateDirectory(path + ".tmp");
        saved.Defer("unsaved", now);
        Directory.Delete(path + ".tmp");
        check(saved.Error != null && saved.IsDeferred("unsaved", now) && File.ReadAllText(path) == before,
              "failed staging only affects session");
        File.WriteAllText(path, "{");
        fresh.Defer("blocked", now);
        check(fresh.Error != null && File.ReadAllText(path) == "{", "preserve newly damaged preferences");
    }
}
