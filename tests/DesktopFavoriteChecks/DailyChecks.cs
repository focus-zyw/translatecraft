using TranslateCraft;

internal static class DailyChecks
{
    public static async Task Run(Service api, string scenario)
    {
        DailyReview queue;
        try { queue = await DailyReview.Open(api, default); }
        catch (IOException error) when ((scenario is "missing" or "no-receipts") && error.Message.Contains("版本"))
        {
            Console.WriteLine($"{scenario} passed");
            return;
        }
        catch (Service.RequestRejected error) when (scenario == "temporary" && (int)error.Status == 503)
        {
            var favorites = await FavoriteReview.Open(api, default);
            await favorites.Start(default);
            await favorites.Grade(favorites.Current!, "known", default);
            Check(!favorites.Persistent && favorites.Current == null);
            Console.WriteLine("temporary passed");
            return;
        }

        Check(Source(queue) == "original");
        if (scenario == "restart")
        {
            Console.WriteLine("ready");
            await Console.In.ReadLineAsync();
        }
        using var lifetime = new CancellationTokenSource();
        var grading = queue.Grade("good", lifetime.Token);
        try
        {
            await queue.Grade("again", default);
            throw new Exception("Accepted a second grade for the same snapshot");
        }
        catch (InvalidOperationException) { }
        if (scenario == "cancel")
        {
            await Console.In.ReadLineAsync();
            lifetime.Cancel();
            try { await grading; throw new Exception("Published a cancelled grade"); }
            catch (OperationCanceledException) { }
            Console.WriteLine("cancel passed");
            return;
        }

        var next = await grading;
        switch (scenario)
        {
            case "receipt-restart":
                Check(next == null && queue.Unconfirmed);
                Console.WriteLine("ready");
                await Console.In.ReadLineAsync();
                Check(await queue.Confirm(default) == null && queue.Message.Contains("未确认") && queue.Message.Contains("变化"));
                Check(Source(queue) == "original" && !queue.Unconfirmed);
                break;
            case "restart":
                Check(next == null && queue.Message.Contains("变化") && Source(queue) == "original");
                var fresh = await DailyReview.Open(api, default);
                Check(Source(fresh) == "replacement" && fresh.Data["reviewed"]!.GetValue<int>() == 0);
                next = await fresh.Grade("good", default);
                break;
            case "legacy":
                Check(next == null && !queue.Unconfirmed && queue.Message.Contains("版本"));
                break;
            case "before":
            case "redirect":
            case "competing":
                Check(next == null && queue.Unconfirmed && await queue.Confirm(default) == null);
                Check(Source(queue) == "original" && queue.Unconfirmed);
                break;
            case "lost":
                Check(next == null && queue.Unconfirmed && Source(queue) == "original");
                next = await queue.Confirm(default);
                Check(!queue.Unconfirmed);
                break;
            case "wrong-ack":
                break;
            default:
                throw new Exception("Unexpected daily scenario");
        }
        if (scenario is "restart" or "lost" or "wrong-ack")
            Check(next != null && next.Data["card"] == null && next.Data["reviewed"]!.GetValue<int>() == 1);
        Console.WriteLine($"{scenario} passed");
    }

    private static string Source(DailyReview queue) => queue.Data["card"]!["source_text"]!.GetValue<string>();
    private static void Check(bool condition)
    {
        if (!condition) throw new Exception("Unexpected daily grade state");
    }
}
