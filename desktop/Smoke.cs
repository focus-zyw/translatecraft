#if DEBUG
using System.IO;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace TranslateCraft;

public partial class Shell
{
    static void CheckAnalysisWatch()
    {
        var input = new System.Windows.Controls.TextBox { Text = "word and word" };
        input.Select(0, 4);
        using var selection = new CancellationTokenSource();
        using (new AnalysisWatch(input, selection))
        {
            input.Select(9, 4);
            if (!selection.IsCancellationRequested) throw new Exception("Moved selection kept stale context");
        }

        input.Select(0, 0);
        using var refinement = new CancellationTokenSource();
        using (new AnalysisWatch(input, refinement))
        {
            input.Select(1, 0);
            if (refinement.IsCancellationRequested) throw new Exception("Caret movement canceled whole-text analysis");
            input.Text = "edited version";
            if (!refinement.IsCancellationRequested || input.Text != "edited version")
                throw new Exception("Refinement failed to invalidate pending analysis");
        }

        using var finished = new CancellationTokenSource();
        using (new AnalysisWatch(input, finished)) { }
        input.SelectAll();
        if (finished.IsCancellationRequested) throw new Exception("Completed analysis retained input handlers");
    }

    internal async Task Smoke()
    {
        CheckAnalysisWatch();
        Source.Text = "ephemeral";
        await Translate("fast");
        if (result?["model"]?.ToString() != "ECDICT" || Target.Text == "" || phonetic == "")
            throw new Exception("Local lookup failed: " + Status.Text + " " + Detail.Text);
        await SaveMaterial("collect");
        await SaveMaterial("save");
        foreach (var kind in new[] { "word", "final" })
        {
            var saved = await Api.Request("/api/materials", new { action = "search", kind });
            if (saved["items"]!.AsArray().Count != 1) throw new Exception(kind);
        }
        Source.Text = "As the first light spills over the ridge, the valley slowly comes to life. A thin veil of mist drifts above the river, softening the edges of the distant hills.";
        await Translate("fast");
        if (!Target.Text.Contains("山谷")) throw new Exception("Stream failed");
        Source.Select(Source.Text.IndexOf("valley"), 6);
        await Analyze("lookup");
        if (meaning.Length == 0 || !ContextText.Inlines.OfType<System.Windows.Documents.Run>().Any(run => run.Text == "valley"))
            throw new Exception($"Context lookup failed: {Detail.Text} / {ContextText.Text}");
        app.Theme(false);
        Snapshot("studio");
        app.Theme(true);
        Snapshot("night");
        Source.Select(Source.Text.IndexOf("comes to life"), 13);
        await Analyze("lookup");
        if (expression != "comes to life") throw new Exception("Phrase lookup failed");
        app.Hud.Source.Text = "Good design makes complex things feel simple.";
        await app.Hud.Translate("fast");
        app.Hud.Snapshot("hud");
        app.Hud.Source.Text = "这个问题我们后面再处理。";
        await app.Hud.Translate("polish");
        if (app.Hud.Cards.Children.Count != 3) throw new Exception("Expected 3 versions");
        app.Hud.Snapshot("polish");
        Source.Text = app.Hud.Source.Text;
        Present(app.Hud.result!);
        Target.Text = "Edited";
        Choose(1);
        Target.Text = "Second edit";
        var snapshot = WorkspaceAnswer()!;
        if (snapshot["translation"]!.ToString() != "Edited" ||
            snapshot["variants"]![0]!["text"]!.ToString() != "Edited" ||
            snapshot["variants"]![1]!["text"]!.ToString() != "Second edit" ||
            Generated == "Second edit") throw new Exception("Lost workspace edits or mutated generated text");
        Choose(0);
        if (Target.Text != "Edited") throw new Exception("Lost variant edits");
        if ((await Api.Request("/api/history"))["items"]!.AsArray().Count < 3) throw new Exception("No history");
        if (Environment.GetEnvironmentVariable("TC_TEST_STUDY") == "1")
        {
            var favorite = (await Api.Request("/api/history"))["items"]![0]!.DeepClone();
            await Api.Request("/api/history/star", new { id = favorite["id"], starred = true });
            var round = new System.Text.Json.Nodes.JsonArray(favorite);
            var revision = (await Api.Request("/api/review"))["revision"]!.GetValue<long>();
            var before = (await Api.Request("/api/learning"))["lifetime"]!.GetValue<int>();
            revision = await BeginFavorites(round, revision);
            revision = await SaveFavorites(round, revision, favorite, "retry");
            revision = await BeginFavorites(round, revision);
            await SaveFavorites(round, revision, favorite, "known");
            if ((await Api.Request("/api/learning"))["lifetime"]!.GetValue<int>() != before + 2)
                throw new Exception("Favorite first grade or retry missing");
            await Api.Request("/api/history/star", new { id = favorite["id"], starred = false });
        }
        const string materials = "/api/materials";
        var savedFinal = (await Api.Request(materials, new { action = "get", kind = "final", source_text = "ephemeral", direction = "en2zh" }))["material"]!;
        var id = savedFinal["id"];
        await Api.Request(materials, new { action = "save", id, @base = 1, content = "修订" });
        var restored = await Api.Request(materials, new { action = "restore", id, @base = 2, version = 1 });
        if (restored["material"]!["versions"]![0]!["content"]!.ToString() != savedFinal["versions"]![0]!["content"]!.ToString()) throw new Exception("restore failed");
        var card = (await Api.Request(materials, new { action = "daily" }))["card"]!;
        var grade = await Api.Request(materials, new { action = "rate", id = card["id"], @base = card["current_version"], attempts = card["attempts"], rating = "good" });
        if (grade["reviewed"]!.GetValue<int>() != 1) throw new Exception("grade failed");
        var books = await Api.Request(materials, new { action = "wordbooks", exam = "cet4", page = 1 });
        if (books["items"]!.AsArray().Count == 0) throw new Exception("no CET4 words");
        if (Environment.GetEnvironmentVariable("TC_TEST_STUDY") == "1") { Show(); await CheckToday(); await CheckLibrary(); }
        if (Environment.GetEnvironmentVariable("TC_TEST_LAB") == "1")
        {
            app.Theme(false);
            Source.Clear();
            Show();
            ShowLab(true);
            await lab!.TestLab(Snapshot, app);
            // Capture embedded Today Learning view showing live P4.3 Listening + Speaking personalized recommendations
            await ShowToday(true);
            if (!TodayHost.IsVisible || currentView != ShellView.Today) throw new Exception("Embedded Today view failed");
            Snapshot("today-coach");
            ShowLab(false);
            if (Page.Visibility != Visibility.Visible || currentView != ShellView.Home) throw new Exception("Home navigation failed");
        }
        if (Environment.GetEnvironmentVariable("TC_TEST_READER") == "1")
        {
            Source.Text = "Good design makes complex things feel simple.";
            await Translate("fast");
            await CheckReader();
        }
    }

    async Task CheckReader()
    {
        Show();
        var done = new TaskCompletionSource();
        var win = Dialog("本地渲染联调", new System.Windows.Controls.Grid());
        Microsoft.Web.WebView2.Wpf.WebView2? view = null;
        void Send(string mode, string text) => view!.CoreWebView2.PostWebMessageAsJson(
            System.Text.Json.JsonSerializer.Serialize(new { mode, text, id = 1, dialect = "us" }));
        view = Surface(win, "/static/desktop.html", () => Send("markdown", "# Test **Markdown**"), data =>
        {
            if (data["error"] != null) done.TrySetException(new Exception(data.ToString()));
            else if (data["rendered"]?.ToString() == "Test Markdown") Send("proof", "This is is an exampel.");
            else if (data["issues"]?.AsArray().Count > 0) done.TrySetResult();
            else done.TrySetException(new Exception("Renderer mismatch: " + data));
        });
        win.Content = view;
        win.Show();
        try { await done.Task.WaitAsync(TimeSpan.FromSeconds(18)); }
        finally { win.Close(); }
        async Task Open(Func<Task> launch, string expected)
        {
            var seen = false;
            var timer = new System.Windows.Threading.DispatcherTimer { Interval = TimeSpan.FromMilliseconds(150) };
            timer.Tick += (_, _) =>
            {
                foreach (Window dialog in OwnedWindows.Cast<Window>().ToList())
                {
                    if (dialog.Title == expected && dialog.IsVisible) { seen = true; dialog.Close(); }
                }
            };
            timer.Start();
            try { await launch(); } finally { timer.Stop(); }
            if (!seen) throw new Exception("Dialog not shown: " + expected);
        }
        await Open(Settings, "运行设置");
        await Open(Review, "今日复习");
        await Open(Statistics, "学习统计");
        await Open(Training, "跟读训练");
        await Open(() => Browse("history"), "翻译历史");
        await Open(() => Browse("materials"), "个人材料库");
        await Open(() => { Pronunciations(); return Task.CompletedTask; }, "个人发音词典");
        await Open(() => { EditMaterial(this, "word", null); return Task.CompletedTask; }, "新建材料");
    }

    void Snapshot(string name)
    {
        Frame.UpdateLayout();
        Frame.InvalidateMeasure();
        Frame.Measure(new Size(Width, hud ? double.PositiveInfinity : Height));
        var size = new Size(Width, hud ? Frame.DesiredSize.Height : Height);
        Frame.Arrange(new Rect(size));
        Frame.UpdateLayout();
        var image = new RenderTargetBitmap((int)size.Width, (int)size.Height, 96, 96, PixelFormats.Pbgra32);
        image.Render(Frame);
        var png = new PngBitmapEncoder();
        png.Frames.Add(BitmapFrame.Create(image));
        using var file = File.Create(name + ".png");
        png.Save(file);
    }
}
#endif
