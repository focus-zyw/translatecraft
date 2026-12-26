#if DEBUG
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace TranslateCraft;

public partial class Shell
{
    static IEnumerable<T> ChildrenOf<T>(DependencyObject element) where T : DependencyObject
    {
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(element); i++)
        {
            var child = VisualTreeHelper.GetChild(element, i);
            if (child is T found) yield return found;
            foreach (var nested in ChildrenOf<T>(child)) yield return nested;
        }
    }
    async Task CheckLibrary()
    {
        var draft = Target.Text;
        OfferSelection("Browser sentence.");
        if (Target.Text != draft || Offer.Visibility != Visibility.Visible) throw new Exception("Draft overwritten");
        ClearOffer();
        foreach (bool replace in new[] { false, true })
        {
            SwitchView(ShellView.Home);
            Target.Text = "one two";
            Target.Focus();
            Target.Select(4, 3);
            int pos = Target.CaretIndex;
            await ShowLibrary();
            if (!LibraryHost.IsVisible || currentView != ShellView.Library) throw new Exception("Embedded Library view not shown");
            if (OwnedWindows.Cast<Window>().Any(w => w.IsVisible && w.Title == "个人资料库")) throw new Exception("Library should be embedded, not a modal dialog");
            libraryQuery!.Text = "ephemeral";
            Button? b = null;
            for (int i = 0; i < 40 && b == null; i++)
            {
                await Task.Delay(120);
                b = ChildrenOf<Button>(LibraryHost).FirstOrDefault(x => x.IsVisible && x.Content?.ToString() == (replace ? "替换译文选区" : "插入译文光标处"));
            }
            if (b == null) throw new Exception("Library preview action not found");
            if (!replace)
            {
                app.Theme(false);
                Snapshot("library");
                app.Theme(true);
                Snapshot("library-night");
                app.Theme(false);
            }
            b.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            if (currentView != ShellView.Home || !Page.IsVisible) throw new Exception("Library insert did not return to workbench");
            if (Target.Text != (replace ? "one ephemeral" : "one two".Insert(pos, "ephemeral"))) throw new Exception("Library insert: " + Target.Text);
        }
        Target.Text = draft;
        Source.Clear();
        OfferSelection("Browser sentence.");
        AcceptOffer();
        if (Source.SelectedText != "Browser sentence." || importedOrigin != "extension" || result != null)
            throw new Exception("Browser selection import");
    }
    async Task CheckToday()
    {
        var row = (await Api.Request("/api/materials", new { action = "get", kind = "final", source_text = "ephemeral", direction = "en2zh" }))["material"]!;
        foreach (string mode in new[] { "recall", "dictation" })
            await Api.Request("/api/materials", new { action = "enroll", id = row["id"], @base = row["current_version"], mode });
        var api = Api;
        var study = new PronunciationLab(api, Report);
        var data = await study.RefreshPlan();
        if (data["tasks"]!.AsArray().Count != 2) throw new Exception("Study enrollment");
        app.Theme(true);
        await ShowToday(false);
        if (!TodayHost.IsVisible || currentView != ShellView.Today) throw new Exception("Embedded Today view not shown");
        if (OwnedWindows.Cast<Window>().Any(w => w.IsVisible && w.Title == "今日学习")) throw new Exception("Today should be embedded, not a modal dialog");
        Snapshot("today");
        var done = new TaskCompletionSource();
        var timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(180) };
        int phase = 0, tries = 0, completed = 0;
        timer.Tick += (_, _) =>
        {
            try
            {
                if (++tries > 60) throw new Exception("Timeout: " + phase);
                var card = OwnedWindows.Cast<Window>().FirstOrDefault(w => w.IsVisible && (w.Title == "听写练习" || w.Title == "中译英复述"));
                Button? Find(DependencyObject root, string label) => ChildrenOf<Button>(root).FirstOrDefault(b => b.IsVisible && Equals(b.Content, label));
                void Click(Button b) => b.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                if (phase == 0 && card == null && Find(TodayHost, "练习") is Button start)
                {
                    phase = 1; Click(start);
                }
                else if (phase == 1 && card != null && Find(card, "对照原文") is Button reveal)
                {
                    ChildrenOf<TextBox>(card).First().Text = "ephemeral";
                    phase = 2; Click(reveal);
                }
                else if (phase == 2 && card != null && Find(card, "独立完成") is Button rate)
                {
                    phase = 3; Click(rate);
                }
                else if (phase == 3 && card == null && ChildrenOf<TextBlock>(TodayHost).Count(t => t.Text.Contains("今日已练")) > completed)
                {
                    if (++completed == 2) { phase = 4; timer.Stop(); done.TrySetResult(); }
                    else phase = 0;
                }
            }
            catch (Exception ex) { timer.Stop(); done.TrySetException(ex); }
        };
        timer.Start();
        try { await done.Task.WaitAsync(TimeSpan.FromSeconds(15)); }
        finally { timer.Stop(); }
        if (phase != 4) throw new Exception("Today not finished");
        var result = await study.RefreshPlan();
        if (result["tasks"]!.AsArray().Count(t => t!["status"]!.ToString() == "done") != 2) throw new Exception("Study grade not durable");
        SwitchView(ShellView.Home);
    }
}
#endif
