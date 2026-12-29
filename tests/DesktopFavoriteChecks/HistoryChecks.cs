using TranslateCraft;

internal static class HistoryChecks
{
    public static async Task Run(Service api, string scenario)
    {
        var page = await HistoryPage.Load(api, "", 1, false, default);
        if (scenario is "star" or "delete" or "clear")
        {
            Check(page.Items[0]!["source_text"]!.GetValue<string>() == "Old history row", "Old list displayed");
            Console.WriteLine("ready");
            await Console.In.ReadLineAsync();
            Check(await Submit(page, scenario) == HistoryChange.Stale, "Old action was refused");
            var fresh = await HistoryPage.Load(api, "", 1, false, default);
            Check(fresh.Items.Any(row => row!["source_text"]!.GetValue<string>() == "Replacement history row"),
                "Replacement row survived");
            Check(await Submit(fresh, scenario) == HistoryChange.Applied, "Explicit action from refreshed list succeeded");
        }
        else if (scenario == "temporary")
        {
            var otherPage = await HistoryPage.Load(api, "", 1, false, default);
            try
            {
                await page.Delete(otherPage.Items[0]!, default);
                throw new Exception("Accepted a row captured from a different list");
            }
            catch (ArgumentException) { }
            Check(await Submit(page, "star") == HistoryChange.Applied, "Temporary favorite applied");
            var fresh = await HistoryPage.Load(api, "", 1, false, default);
            Check(fresh.Items[0]!["starred"]!.GetValue<bool>(), "Temporary favorite visible");
            Check(await Submit(fresh, "clear") == HistoryChange.Applied, "Temporary clear applied");
            Check(await Submit(fresh, "delete") == HistoryChange.Applied, "Temporary delete applied");
            Check(await Submit(fresh, "delete") == HistoryChange.Missing, "Deleting missing row reported accurately");
        }
        else if (scenario == "filter-race")
        {
            var unstar = page.Star(page.Items[0]!, false, default);
            var during = await HistoryPage.Load(api, "", 1, true, default);
            Check(during.Items.Count == 1, "In-flight filter saw the pre-commit favorite");
            Check(await unstar == HistoryChange.Applied, "Unstar committed after the read");
            var after = await HistoryPage.Load(api, "", 1, true, default);
            Check(after.Items.Count == 0, "Post-acknowledgment read corrected the filter");
        }
        else
        {
            var expected = scenario is "missing" or "legacy" ? HistoryChange.Unsupported : HistoryChange.Unconfirmed;
            Check(await Submit(page, "delete") == expected, "Destructive action outcome handled");
            var refreshed = await HistoryPage.Load(api, "", 1, false, default);
            Check((refreshed.Items.Count == 0) == (scenario is "lost" or "wrong-ack"),
                "Read-only refresh established current data");
        }
        Console.WriteLine($"{scenario} passed");
    }

    private static Task<HistoryChange> Submit(HistoryPage page, string action)
    {
        if (action == "clear") return page.ClearUnstarred(default);
        var row = page.Items.Single(item => item!["id"]!.GetValue<long>() == 1)!;
        return action == "star" ? page.Star(row, true, default) : page.Delete(row, default);
    }

    private static void Check(bool condition, string detail)
    {
        if (!condition) throw new Exception(detail);
    }
}
