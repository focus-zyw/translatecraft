using System.Text.Json.Nodes;
using TranslateCraft;

internal static class MaterialChecks
{
    public static async Task Run(Service api, string scenario)
    {
        if (scenario.StartsWith("preview-", StringComparison.Ordinal))
        {
            await Preview(api, scenario);
            Console.WriteLine($"{scenario} passed");
            return;
        }
        var draft = new JsonObject { ["content"] = "Saved draft", ["notes"] = "Private fixture note" };
        Task<MaterialEditor> Open() => MaterialEditor.Open(api, "word", 1);

        if (scenario is "missing" or "null-token" or "old" or "missing-content")
        {
            await Refused(async () => { await Open(); });
            Console.WriteLine($"{scenario} passed");
            return;
        }

        var initial = await Open();
        Check(initial.Material["source_text"]!.GetValue<string>() == "original");
        if (scenario == "enroll-restart")
        {
            var recall = await Open();
            Console.WriteLine("ready");
            await Console.In.ReadLineAsync();
            await Refused(() => initial.Enroll("dictation"));
            await Refused(() => recall.Enroll("recall"));
            Check(initial.Blocked && recall.Blocked);
            Check(initial.Material["source_text"]!.GetValue<string>() == "original");
            var fresh = await Open();
            Check(fresh.Material["source_text"]!.GetValue<string>() == "replacement");
            await fresh.Enroll("dictation");
            await fresh.Enroll("recall");
            Check(!fresh.Blocked);
        }
        else if (scenario is "enroll-old" or "enroll-lost")
        {
            await Refused(() => initial.Enroll("recall"));
            Check(initial.Blocked);
            await Refused(() => initial.Enroll("recall"));
            Check(initial.Material["source_text"]!.GetValue<string>() == "original");
        }
        else if (scenario == "restart")
        {
            var restore = await Open();
            var delete = await Open();
            Console.WriteLine("ready");
            await Console.In.ReadLineAsync();
            await Refused(() => initial.Change("save", draft));
            await Refused(() => restore.Change("restore", restoreVersion: 1));
            await Refused(() => delete.Change("delete"));
            Check(initial.Blocked && restore.Blocked && delete.Blocked);
            await Refused(async () => { await initial.Inspect(); });
            var fresh = await Open();
            Check(fresh.Material["source_text"]!.GetValue<string>() == "replacement");
            Check(fresh.Material["current_version"]!.GetValue<long>() == 2);
            await fresh.Change("save", draft);
            await Refused(() => fresh.Change("delete"));
            var next = await Open();
            Check(next.Material["versions"]![0]!["content"]!.GetValue<string>() == "Saved draft");
            await next.Change("restore", restoreVersion: 1);
            var restored = await Open();
            Check(restored.Material["versions"]![0]!["content"]!.GetValue<string>() == "First revision");
            await restored.Change("delete");
        }
        else if (scenario == "pre-token")
        {
            Check(initial.Material["revision_token"]!.GetValue<string>() == "");
            await initial.Change("save", draft);
            Check((await Open()).Material["revision_token"]!.GetValue<string>().Length == 32);
        }
        else if (scenario == "noop")
        {
            await initial.Change("save", new JsonObject { ["content"] = "Second revision" });
        }
        else if (scenario == "stale-revision")
        {
            var newer = await Open();
            await newer.Change("save", new JsonObject { ["content"] = "Competing edit" });
            await Refused(() => initial.Change("delete"));
            Check(initial.Blocked);
            var actual = await initial.Inspect();
            Check(actual?["versions"]?[0]?["content"]?.GetValue<string>() == "Competing edit");
        }
        else if (scenario == "missing-inspect")
        {
            await Refused(async () => { await initial.Inspect(); });
        }
        else
        {
            await Refused(() => initial.Change("save", draft));
            Check(initial.Blocked);
            await Refused(() => initial.Change("save", draft));
            var actual = await initial.Inspect();
            Check(actual?["versions"]?[0]?["content"]?.GetValue<string>() ==
                (scenario is "lost" or "bad-ack" ? "Saved draft" : "Second revision"));
        }
        Check(draft["content"]!.GetValue<string>() == "Saved draft" &&
            draft["notes"]!.GetValue<string>() == "Private fixture note");
        Console.WriteLine($"{scenario} passed");
    }

    private static async Task Preview(Service api, string scenario)
    {
        Task<(JsonNode? Item, MaterialEditor? Enrollment)> Load() => MaterialEditor.Preview(api, "word", 1);
        var (item, enrollment) = await Load();
        Check(item?["source_text"]?.GetValue<string>() == "original");
        if (scenario is "preview-missing" or "preview-no-token")
        {
            Check(enrollment == null && item?["content"]?.GetValue<string>() == "Second revision");
            return;
        }
        Check(enrollment != null);
        if (scenario == "preview-restart")
        {
            var (_, second) = await Load();
            Console.WriteLine("ready");
            await Console.In.ReadLineAsync();
            var refused = await Refused(() => enrollment!.Enroll("dictation"));
            Check(refused.Message.Contains("刷新资料库"));
            await Refused(() => second!.Enroll("recall"));
            Check(enrollment!.Blocked && second!.Blocked && item?["source_text"]?.GetValue<string>() == "original");
            var (current, fresh) = await Load();
            Check(current?["source_text"]?.GetValue<string>() == "replacement");
            await fresh!.Enroll("dictation");
            await fresh.Enroll("recall");
            Check(!fresh.Blocked);
            return;
        }
        var failed = await Refused(() => enrollment!.Enroll("recall"));
        Check(failed.Message.Contains(scenario == "preview-lost" ? "今日学习" : "更新服务"));
        Check(!failed.Message.Contains("草稿"));
        Check(enrollment!.Blocked && item?["source_text"]?.GetValue<string>() == "original");
        await Refused(() => enrollment.Enroll("recall"));
    }

    private static async Task<Exception> Refused(Func<Task> attempt)
    {
        try { await attempt(); }
        catch (Exception error) when (error is IOException or InvalidOperationException) { return error; }
        throw new Exception("Unsafe or unconfirmed material operation was accepted");
    }

    private static void Check(bool condition)
    {
        if (!condition) throw new Exception("Unexpected material state");
    }
}
