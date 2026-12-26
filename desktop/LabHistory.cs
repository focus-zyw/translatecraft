using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;

namespace TranslateCraft;

internal sealed record PairAttempt(DateTimeOffset Time, string Left, string Right, int Answer, int Choice)
{
    public bool Correct => Answer == Choice;
    public string Word(int i) => i == 0 ? Left : Right;
}

internal sealed class LabHistory
{
    readonly string path;
    internal List<PairAttempt> Items { get; } = new();
    internal string? Error { get; private set; }
    internal LabHistory(string path)
    {
        this.path = path;
        try
        {
            if (File.Exists(path))
            {
                var rows = JsonSerializer.Deserialize<PairAttempt[]>(File.ReadAllText(path));
                if (rows == null || rows.Any(r => r == null || string.IsNullOrWhiteSpace(r.Left) || string.IsNullOrWhiteSpace(r.Right)
                    || r.Answer is not (0 or 1) || r.Choice is not (0 or 1))) throw new JsonException();
                Items.AddRange(rows.Take(500));
            }
        }
        catch (Exception ex) when (ex is JsonException or IOException or UnauthorizedAccessException)
        {
            Error = "无法读取原练习记录，已保留文件，本次成绩仅在内存中显示。";
        }
    }
    internal void Append(PairAttempt attempt)
    {
        Items.Insert(0, attempt);
        if (Items.Count > 500) Items.RemoveRange(500, Items.Count - 500);
        if (Error != null) return;
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            File.WriteAllText(path + ".tmp", JsonSerializer.Serialize(Items));
            File.Move(path + ".tmp", path, true);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            Error = "无法保存练习记录，本次成绩仅在内存中显示。";
        }
    }
}

internal sealed partial class PronunciationLab
{
    static string HistoryPath
    {
        get
        {
#if DEBUG
            if (Environment.GetCommandLineArgs().Contains("--smoke")) return Path.Combine(Environment.CurrentDirectory, "test-results.json");
#endif
            return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".translatecraft", "listening.json");
        }
    }
    readonly LabHistory history = new(HistoryPath);
    readonly Queue<(int Group, int Pair)> retry = new();
    bool reviewing;
    List<(int Group, int Pair)> Mistakes()
    {
        var result = new List<(int, int)>();
        foreach (var latest in history.Items.DistinctBy(r => (r.Left, r.Right)).Where(r => !r.Correct))
        {
            for (int i = 0; i < groups.Length; i++)
            {
                int p = Array.FindIndex(groups[i].Rows, row =>
                {
                    var terms = row.Split(' ');
                    return terms[0] == latest.Left && terms[3] == latest.Right;
                });
                if (p >= 0) result.Add((i, p));
            }
        }
        return result;
    }
    void ReviewPairs(IEnumerable<(int Group, int Pair)> items)
    {
        retry.Clear();
        foreach (var item in items) retry.Enqueue(item);
        if (retry.Count == 0) return;
        reviewing = true;
        StartQuestion();
    }
    void ShowHistory()
    {
        Stop();
        var owner = (Shell)Window.GetWindow(this);
        var win = new Window
        {
            Owner = owner,
            Title = "易混音辨析 · 练习记录",
            Width = 650,
            Height = Math.Min(650, SystemParameters.WorkArea.Height),
            WindowStartupLocation = WindowStartupLocation.CenterOwner,
            Background = (System.Windows.Media.Brush)FindResource("Paper"),
            Foreground = Foreground,
            FontFamily = FontFamily,
            FontSize = 14
        };
        var panel = new DockPanel { Margin = new Thickness(24) };
        win.Content = panel;
        var rows = history.Items;
        var wrong = Mistakes();
        var stats = Text($"近 {rows.Count} 题    ·    答对 {rows.Count(r => r.Correct)}    ·    待重练 {wrong.Count} 组", 17);
        var start = Btn("重练错题", () => { win.Close(); ReviewPairs(wrong); }, true);
        start.IsEnabled = wrong.Count > 0;
        var header = Split(stats, start, new Thickness(0, 0, 0, 14));
        DockPanel.SetDock(header, Dock.Top); panel.Children.Add(header);
        var help = Text(history.Error ?? "仅保留最近 500 题。每对词以最近一次作答为准，答对后移出错题。", 13, "Muted");
        help.Margin = new Thickness(0, 12, 0, 0);
        DockPanel.SetDock(help, Dock.Bottom); panel.Children.Add(help);
        var list = new StackPanel();
        if (rows.Count == 0) list.Children.Add(Text("完成盲听后，这里会显示答案和时间。"));
        foreach (var attempt in rows)
        {
            var line = Split(Text($"{attempt.Left}   /   {attempt.Right}", 19, "Ink", "Georgia"),
                Text($"{attempt.Time.LocalDateTime:MM-dd HH:mm}     正确  {attempt.Word(attempt.Answer)}     选择  {attempt.Word(attempt.Choice)}     {(attempt.Correct ? "✓" : "×")}", 14, attempt.Correct ? "Pitch" : "Muted"),
                new Thickness(4, 12, 4, 12));
            list.Children.Add(line); list.Children.Add(Rule());
        }
        panel.Children.Add(new ScrollViewer { Content = list, VerticalScrollBarVisibility = ScrollBarVisibility.Auto });
        win.KeyDown += (_, e) => { if (e.Key == Key.Escape) win.Close(); };
        win.ShowDialog();
    }

    internal bool Shortcut(Key key)
    {
        if (Keyboard.Modifiers != ModifierKeys.None) return false;
        if (key == Key.Escape) { Stop(); Tell("已停止"); return true; }
        if (principles)
        {
            if (Keyboard.FocusedElement is Slider or CheckBox) return false;
            if (key == Key.Space) { Listen(ExampleWord(soundIndex, 0)); return true; }
            if (key is not (Key.Left or Key.Right)) return false;
            SwitchSound(Order[(Array.IndexOf(Order, soundIndex) + Order.Length + (key == Key.Left ? -1 : 1)) % Order.Length]);
            return true;
        }
        if (key is Key.Left or Key.Right)
        {
            int delta = key == Key.Left ? -1 : 1;
            if (pairs) ChangePair(group + delta, 0); else Step(delta);
            return true;
        }
        if (key == Key.Space)
        {
            if (!pairs) TogglePlay(); else if (quiz) Replay(); else Alternate();
            return true;
        }
        if (key == Key.Enter && quiz && answered) { StartQuestion(); return true; }
        if (key is Key.D1 or Key.D2 or Key.NumPad1 or Key.NumPad2)
        {
            int index = key is Key.D1 or Key.NumPad1 ? 0 : 1;
            if (pairs) Pick(index);
            else if (prompts.Count > index) SelectCue(index);
            return true;
        }
        return false;
    }
}
