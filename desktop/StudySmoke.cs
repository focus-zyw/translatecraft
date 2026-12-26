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
    static void Shot(Window win, string name)
    {
        var element = (FrameworkElement)win.Content;
        element.UpdateLayout();
        var image = new RenderTargetBitmap((int)element.ActualWidth, (int)element.ActualHeight, 96, 96, PixelFormats.Pbgra32);
        image.Render(element);
        var png = new PngBitmapEncoder();
        png.Frames.Add(BitmapFrame.Create(image));
        using var file = File.Create(name + ".png");
        png.Save(file);
    }
    void CheckLibrary()
    {
        var draft = Target.Text;
        OfferSelection("Browser sentence.");
        if (Target.Text != draft || Offer.Visibility != Visibility.Visible) throw new Exception("Draft overwritten");
        ClearOffer();
        foreach (bool replace in new[] { false, true })
        {
            Target.Text = "one two";
            Target.Focus();
            Target.Select(4, 3);
            int pos = Target.CaretIndex;
            var timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(180) };
            int count = 0;
            timer.Tick += (_, _) =>
            {
                var win = OwnedWindows.Cast<Window>().FirstOrDefault(w => w.Title == "个人资料库");
                if (win == null) return;
                if (++count > 40) { win.Close(); return; }
                if (count == 1) { ChildrenOf<TextBox>(win).First().Text = "ephemeral"; return; }
                var b = ChildrenOf<Button>(win).FirstOrDefault(x => x.Content?.ToString() == (replace ? "替换译文选区" : "插入译文光标处"));
                if (b == null) return;
                if (!replace) Shot(win, "library");
                b.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            };
            timer.Start();
            Library();
            timer.Stop();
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
        var timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(200) };
        int phase = 0, tries = 0, completed = 0;
        Exception? failure = null;
        timer.Tick += (_, _) =>
        {
            var win = OwnedWindows.Cast<Window>().FirstOrDefault(w => w.IsVisible && w.Title == "今日学习");
            if (win == null) return;
            try
            {
                if (++tries > 50) throw new Exception("Timeout: " + phase);
                var card = win.OwnedWindows.Cast<Window>().FirstOrDefault(w => w.IsVisible);
                Button? Find(Window root, string label) => ChildrenOf<Button>(root).FirstOrDefault(b => b.IsVisible && Equals(b.Content, label));
                void Click(Button b) => b.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                if (phase == 0 && Find(win, "练习") is Button start)
                {
                    if (completed == 0) Shot(win, "today"); phase = 1; Click(start);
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
                else if (phase == 3 && card == null && ChildrenOf<TextBlock>(win).Count(t => t.Text.Contains("今日已练")) > completed)
                { if (++completed == 2) { phase = 4; win.Close(); } else phase = 0; }
            }
            catch (Exception ex) { failure = ex; win.Close(); }
        };
        timer.Start();
        try { await Today(); } finally { timer.Stop(); }
        if (failure != null) throw failure;
        if (phase != 4) throw new Exception("Today not finished");
        var result = await study.RefreshPlan();
        if (result["tasks"]!.AsArray().Count(t => t!["status"]!.ToString() == "done") != 2) throw new Exception("Study grade not durable");
    }
}
#endif
