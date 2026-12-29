using TranslateCraft;

internal static class WordbookChecks
{
    public static async Task Run(Service api, string scenario)
    {
        var query = new WordbookQuery("focus", 1, "cet4", "all", "frequency");
        Task<WordbookPage> Open() => WordbookPage.Load(api, query);
        var old = await Open();
        var entry = old.Entries.Single();
        Check(!entry.Known && !entry.Saved);
        if (scenario == "restart")
        {
            var collectPage = await Open();
            Console.WriteLine("ready");
            await Console.In.ReadLineAsync();
            var masteryError = await Refused(() => old.ToggleMastery(entry));
            var collectError = await Refused(() => collectPage.Collect(collectPage.Entries.Single()));
            Check(masteryError.Contains("刷新") && collectError.Contains("刷新"));
            Check(!old.CanWrite && !collectPage.CanWrite);
            var fresh = await Open();
            Check(!fresh.Entries.Single().Known && !fresh.Entries.Single().Saved);
            fresh = await fresh.ToggleMastery(fresh.Entries.Single());
            Check(fresh.Entries.Single().Known);
            fresh = await fresh.Collect(fresh.Entries.Single());
            Check(fresh.Entries.Single().Saved);
        }
        else if (scenario == "filter")
        {
            var filtered = await WordbookPage.Load(api, query with { State = "unknown" });
            Check(filtered.Entries.Single().Word == entry.Word);
            var changed = await filtered.ToggleMastery(filtered.Entries.Single());
            Check(changed.CanWrite && changed.Entries.Count == 0);
        }
        else if (scenario == "legacy-read")
        {
            Check(!old.CanWrite && entry.Word == "focus");
            await Refused(() => old.ToggleMastery(entry));
            await Refused(() => old.Collect(entry));
        }
        else
        {
            var change = old.Collect(entry);
            // An earlier row and a second button cannot submit while the write is underway.
            Check(!old.CanWrite);
            await Refused(() => old.ToggleMastery(entry));
            var message = await Refused(() => change);
            Check(!old.CanWrite && !entry.Saved);
            Check(message.Contains(scenario == "legacy-write" ? "更新服务" : "未确认"));
            await Refused(() => old.Collect(entry));
            var fresh = await Open();
            Check(!fresh.Entries.Single().Known);
            Check(fresh.Entries.Single().Saved == (scenario is "lost" or "wrong-ack" or "echo"));
        }
        Console.WriteLine($"{scenario} passed");
    }

    private static async Task<string> Refused(Func<Task> attempt)
    {
        try { await attempt(); }
        catch (Exception error) when (error is IOException or InvalidOperationException) { return error.Message; }
        throw new Exception("Unexpected vocabulary write success");
    }

    private static void Check(bool condition)
    {
        if (!condition) throw new Exception("Unexpected vocabulary state");
    }
}
