namespace TranslateCraft;

internal sealed partial class PronunciationLab
{
    internal record Lesson(string Text, string Reason, bool Done);
    readonly HashSet<(DateTime Date, string Accent, string Text)> shadowDone = new();
    internal List<Lesson> DailyPlan(DateTime today)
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
}
