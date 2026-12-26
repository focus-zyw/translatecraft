using System.IO;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;

namespace TranslateCraft;

internal sealed partial class PronunciationLab
{
    readonly TrainingLog training = new(Path.Combine(Path.GetDirectoryName(HistoryPath)!,
        Path.GetFileName(HistoryPath) == "test-results.json" ? "test-training.json" : "training.json"));
    bool graded;
    static string ProgressLabel(Take take, Take? previous)
    {
        if (previous == null) return "首次练习";
        var diff = take.Total - previous.Total;
        return diff.HasValue ? "综合分较上次 " + diff.Value.ToString("+0.#;-0.#;持平") : "上次准确度 " + Mark(previous.Accuracy);
    }
    void SaveTake(string text, string lang, JsonNode result)
    {
        var take = Take.Parse(text, lang, result);
        var previous = training.Matches(text, lang).FirstOrDefault();
        training.Add(take);
        graded = true;
        RenderOriginBar();
        string summary = ProgressLabel(take, previous);
        report.Children.Add(Split(Text($"同一练习   ·   第 {training.Matches(text, lang).Count()} 次    {summary}    {training.Error}", 14, "Accent"),
            Btn("查看档案", ShowTraining), new Thickness(0, 6, 0, 6)));
    }
    void ShowTraining()
    {
        Stop();
        var win = new Window
        {
            Owner = Window.GetWindow(this),
            Title = "山岚 · 训练档案",
            Width = Math.Min(810, SystemParameters.WorkArea.Width),
            Height = Math.Min(680, SystemParameters.WorkArea.Height),
            WindowStartupLocation = WindowStartupLocation.CenterOwner,
            Background = (System.Windows.Media.Brush)FindResource("Paper"),
            FontFamily = FontFamily,
            Foreground = Foreground
        };
        var root = new DockPanel { Margin = new Thickness(24) };
        win.Content = root;
        var body = new StackPanel();
        void Practice(string text)
        {
            win.Close();
            Enter(text, "");
        }
        var header = Split(Text($"训练档案   ·   {Lang}   ·   {training.Items.Count(t => t.Lang == Lang)} 次", 20),
            Btn("清空全部档案", () =>
            {
                if (MessageBox.Show(win, "删除所有口音的跟读文本和评分？此操作无法撤销。", "清空训练档案",
                    MessageBoxButton.YesNo, MessageBoxImage.Warning, MessageBoxResult.No) != MessageBoxResult.Yes) return;
                try { training.Clear(); report.Children.Clear(); shadowDone.Clear(); win.Close(); }
                catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { MessageBox.Show(win, "无法清空档案，请检查文件权限。"); }
            }), new Thickness(0, 0, 0, 15));
        DockPanel.SetDock(header, Dock.Top); root.Children.Add(header);
        var footer = Text(training.Error ?? "仅在本机保留最近 500 次跟读的文本和分数。切换朗读口音可查看另一份记录。", 13, "Muted");
        DockPanel.SetDock(footer, Dock.Bottom); root.Children.Add(footer);
        root.Children.Add(new ScrollViewer { Content = body, VerticalScrollBarVisibility = ScrollBarVisibility.Auto });
        body.Children.Add(Text($"薄弱音素   ·   最近最多 5 次出现的平均分低于 {coach.Config.LowScoreThreshold:0.#}，点击练习例词", 14, "Muted"));
        var weak = new WrapPanel { Margin = new Thickness(0, 10, 0, 16) };
        foreach (var grade in training.Weak(Lang, coach.Config.LowScoreThreshold))
        {
            string ipa = bank.Phonemes.Resolve(grade.Sound, Lang).Entry?.TeachingIpa ?? grade.Sound;
            var btn = Btn($"/{ipa}/  {Mark(grade.Score)}   {grade.Word}", () => Practice(grade.Word));
            btn.ToolTip = Tip(grade.Sound, Lang); weak.Children.Add(btn);
        }
        if (weak.Children.Count == 0) weak.Children.Add(Text("暂无待加强音素", 15, "Pitch"));
        body.Children.Add(weak);
        foreach (var set in training.Items.Where(t => t.Lang == Lang).GroupBy(t => t.Text))
        {
            body.Children.Add(Rule());
            var latest = set.First();
            body.Children.Add(Split(Text(set.Key, 18, "Ink", "Georgia"), Btn("再次跟读", () => Practice(set.Key)), new Thickness(0, 10, 0, 4)));
            body.Children.Add(Text($"{set.Count()} 次    ·    {ProgressLabel(latest, set.Skip(1).FirstOrDefault())}    ·    历史最高 {Mark(set.Max(t => t.Total))}", 14, "Accent"));
            var details = new StackPanel();
            foreach (var t in set)
            {
                var item = Text($"{t.At.LocalDateTime:yyyy-MM-dd HH:mm}     综合 {Mark(t.Total)}     准确 {Mark(t.Accuracy)}     流畅 {Mark(t.Fluency)}     完整 {Mark(t.Complete)}", 14);
                item.Margin = new Thickness(0, 9, 0, 5); details.Children.Add(item);
                details.Children.Add(Text(string.Join("    ", t.Words.Select(w => w.Word + " " + Mark(w.Score) + (w.Error switch
                { "Omission" => " 漏读", "Insertion" => " 多读", "Mispronunciation" => " 发音偏差", _ => "" }))), 14, "Pitch"));
                details.Children.Add(Text(string.Join("     ", t.Phones.GroupBy(p => p.Word).Select(g => g.Key + "  " + string.Join("  ", g.Select(p => $"/{p.Sound}/ {Mark(p.Score)}")))), 13, "Muted"));
            }
            var expander = new Expander { Header = "逐次评分和音素明细", Content = details, Margin = new Thickness(0, 10, 0, 14) };
            expander.SetResourceReference(ForegroundProperty, "Ink");
            body.Children.Add(expander);
        }
        win.ShowDialog();
    }
}
