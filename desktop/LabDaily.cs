using System.Windows;
using System.Windows.Controls;

namespace TranslateCraft;

internal sealed partial class PronunciationLab
{
    internal record Lesson(string Text, string Reason, bool Done);
    readonly StackPanel daily = new();
    readonly HashSet<(DateTime Date, string Accent, string Text)> shadowDone = new();
    List<Lesson> DailyPlan(DateTime today)
    {
        var date = today.Date;
        var history = training.Items.Where(t => t.Lang == Lang).ToArray();
        var earlier = history.Where(t => t.At.LocalDateTime.Date < date).ToArray();
        List<Lesson> plan = [];
        void Add(string text, string why)
        {
            if (plan.Count >= 3 || plan.Any(l => l.Text == text)) return;
            bool done = shadowDone.Contains((date, Lang, text)) ||
                history.Any(t => t.Text == text && t.At.LocalDateTime.Date == date);
            plan.Add(new(text, why, done));
        }
        var weak = TrainingLog.WeakSounds(earlier).FirstOrDefault();
        if (weak != null)
        {
            Add(weak.Word, $"薄弱音 /{weak.Sound}/ · 均分 {Mark(weak.Score)}");
            var context = earlier.FirstOrDefault(t => t.Text.Contains(' ') && t.Phones.Any(p => p.Sound == weak.Sound));
            if (context != null) Add(context.Text, "放回原句练习");
        }
        foreach (var take in earlier.DistinctBy(t => t.Text).OrderBy(t => t.At))
        {
            var score = take.Total ?? take.Accuracy ?? 0;
            int interval = score < 80 ? 1 : score < 90 ? 3 : 7;
            int elapsed = (date - take.At.LocalDateTime.Date).Days;
            if (elapsed >= interval) Add(take.Text, $"间隔复习 · {elapsed} 天前");
            if (plan.Count >= 2) break;
        }
        for (int i = 0; i < samples.Length && plan.Count < 3; i++)
            Add(samples[(date.DayOfYear + i) % samples.Length].Text, "影子跟读");
        return plan;
    }
    void DrawDaily()
    {
        daily.Children.Clear();
        if (daily.Visibility == Visibility.Collapsed) return;
        var plan = DailyPlan(DateTime.Today);
        var count = plan.Count(l => l.Done);
        daily.Children.Add(Split(Text($"今日训练    {count} / {plan.Count}     ·     {Lang}", 16, "Accent"),
            Btn("收起", () => daily.Visibility = Visibility.Collapsed), new Thickness(0)));
        foreach (var lesson in plan)
        {
            var btn = Btn(lesson.Done ? "已练 · 再练" : "开始", () =>
            {
                daily.Visibility = Visibility.Collapsed;
                Enter(lesson.Text, "");
            });
            var info = Text(lesson.Reason, 13, lesson.Done ? "Pitch" : "Muted"); info.Width = 173;
            var title = Text(lesson.Text, 16, "Ink", "Georgia");
            title.TextWrapping = TextWrapping.NoWrap; title.TextTrimming = TextTrimming.CharacterEllipsis; title.ToolTip = lesson.Text;
            var line = new DockPanel(); line.Children.Add(info); line.Children.Add(title);
            daily.Children.Add(Split(line, btn, new Thickness(0, 3, 0, 3)));
        }
        daily.Children.Add(Text("完成影子跟读或获得评分即计入今日训练。未评分的跟读进度仅本次运行有效。", 12, "Muted"));
    }
    void ToggleDaily()
    {
        daily.Visibility = daily.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        if (daily.Visibility == Visibility.Visible) scroll.ScrollToTop();
        DrawDaily();
    }
}
