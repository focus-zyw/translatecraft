using TranslateCraft;

using var api = new Service();
api.Connect(new Uri(args[0]));
var scenario = args[1];
if (scenario.StartsWith("wordbook-", StringComparison.Ordinal))
{
    await WordbookChecks.Run(api, scenario["wordbook-".Length..]);
    return;
}
if (scenario.StartsWith("material-", StringComparison.Ordinal))
{
    await MaterialChecks.Run(api, scenario["material-".Length..]);
    return;
}
if (scenario.StartsWith("daily-", StringComparison.Ordinal))
{
    await DailyChecks.Run(api, scenario["daily-".Length..]);
    return;
}
if (scenario.StartsWith("history-", StringComparison.Ordinal))
{
    await HistoryChecks.Run(api, scenario["history-".Length..]);
    return;
}
if (scenario is "missing" or "mismatch")
{
    try { await FavoriteReview.Open(api, default); }
    catch (IOException error) when (error.Message.Contains(scenario == "missing" ? "版本" : "已变化"))
    {
        Console.WriteLine("Open rejected");
        return;
    }
    throw new Exception("Opened with unverified history");
}

var round = await FavoriteReview.Open(api, default);
var card = round.Current ?? throw new Exception("Missing fixture card");
switch (scenario)
{
    case "restart":
    case "start-restart":
        var starting = scenario == "start-restart";
        Check(card.Source == "Old desktop favorite", "Read the old card before restart");
        Console.WriteLine("ready");
        await Console.In.ReadLineAsync();
        if (starting) await round.Start(default);
        else await round.Grade(card, "known", default);
        Check(round.Blocked != null && ReferenceEquals(round.Current, card), "Stale save did not advance");
        var current = await FavoriteReview.Open(api, default);
        Check(current.Current?.Source == "New desktop favorite", "Fresh round reads replacement");
        Check(!starting || current.NeedsStart, "Stale start left replacement round empty");
        await current.Start(default);
        await current.Grade(current.Current!, "known", default);
        Check(current.Current == null && !current.Unconfirmed && current.Blocked == null, "Fresh grade accepted");
        break;
    case "receipt":
        await round.Grade(card, "retry", default);
        Check(round.Unconfirmed && ReferenceEquals(round.Current, card), "Unconfirmed grade held in place");
        await round.Confirm(default);
        Check(!round.Unconfirmed && round.Current == null && round.Cards.Single().Grade == "retry",
            "Explicit read-only receipt recovered the committed grade");
        await round.Retry(default);
        await round.Grade(round.Current!, "known", default);
        Check(round.Current == null && !round.Unconfirmed && round.Blocked == null, "Fresh retry and grade accepted");
        break;
    case "before":
        await round.Grade(card, "known", default);
        await round.Confirm(default);
        Check(round.Unconfirmed && ReferenceEquals(round.Current, card), "Pre-commit failure did not advance");
        var reopened = await FavoriteReview.Open(api, default);
        Check(reopened.Current?.Id == card.Id, "Reopened acknowledged progress");
        await reopened.Grade(reopened.Current!, "known", default);
        Check(!reopened.Unconfirmed && reopened.Current == null, "Explicit new grade accepted");
        break;
    case "legacy":
        await round.Grade(card, "known", default);
        Check(round.Blocked?.Contains("版本") == true && ReferenceEquals(round.Current, card), "Legacy write refused");
        break;
    case "cancel":
        using (var close = new CancellationTokenSource(TimeSpan.FromSeconds(2)))
        {
            try
            {
                await round.Grade(card, "known", close.Token);
                throw new Exception("Canceled operation completed");
            }
            catch (OperationCanceledException) when (close.IsCancellationRequested) { }
        }
        Check(round.Unconfirmed && ReferenceEquals(round.Current, card), "Late reply did not advance closed round");
        break;
    case "temporary":
        Check(!round.Persistent && round.NeedsStart, "Temporary round opens from history");
        await round.Start(default);
        await round.Grade(card, "retry", default);
        await round.Retry(default);
        await round.Grade(round.Current!, "known", default);
        Check(round.Current == null && !round.Unconfirmed, "Temporary grades stay in the window");
        break;
    default:
        throw new Exception($"Unknown scenario {scenario}");
}
Console.WriteLine($"{scenario} passed");

static void Check(bool condition, string message)
{
    if (!condition) throw new Exception(message);
}

#if DEBUG
namespace TranslateCraft
{
    internal static class App { public static bool Live => false; }
}
#endif
