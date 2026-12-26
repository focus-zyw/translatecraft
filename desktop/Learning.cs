using System.IO;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;

namespace TranslateCraft;

internal record Reading(string Uk, string Us);

public partial class App
{
    static readonly string ReadingFile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".translatecraft", "desktop-pronunciation.json");
    internal Dictionary<string, Reading> Readings { get; private set; } = new();
    internal void LoadReadings()
    {
        if (!File.Exists(ReadingFile)) return;
        try { Readings = JsonSerializer.Deserialize<Dictionary<string, Reading>>(File.ReadAllText(ReadingFile)) ?? new(); }
        catch (Exception ex) { MessageBox.Show("无法加载个人音标，原文件已保留。\n" + ex.Message); }
    }
    internal void ChangeReading(string key, Reading? value)
    {
        var copy = new Dictionary<string, Reading>(Readings);
        if (value == null) copy.Remove(key); else copy[key] = value;
        Directory.CreateDirectory(Path.GetDirectoryName(ReadingFile)!);
        File.WriteAllText(ReadingFile + ".tmp", JsonSerializer.Serialize(copy));
        File.Move(ReadingFile + ".tmp", ReadingFile, true);
        Readings = copy;
    }
}

public partial class Shell
{
    TextBlock? training;
    string FormatReading(JsonNode token)
    {
        var word = token["text"]!.ToString();
        var manual = app.Readings.GetValueOrDefault(word.ToLowerInvariant());
        var uk = manual?.Uk is { Length: > 0 } ? manual.Uk : token["uk"]?.ToString();
        var us = manual?.Us is { Length: > 0 } ? manual.Us : token["us"]?.ToString();
        return $"{word}     英 /{uk}/     美 /{us}/";
    }

    void Pronunciations()
    {
        var panel = new StackPanel { Margin = new Thickness(24) };
        var win = Dialog("个人发音词典", Scroll(panel));
        var name = Field(Word(SelectedEnglish) ? SelectedEnglish : "");
        var uk = Field(); var us = Field();
        var list = new StackPanel();
        void Fill()
        {
            var entry = app.Readings.GetValueOrDefault(name.Text.Trim().ToLowerInvariant());
            uk.Text = entry?.Uk ?? ""; us.Text = entry?.Us ?? "";
        }
        name.TextChanged += (_, _) => Fill(); Fill();
        void Refresh()
        {
            list.Children.Clear();
            foreach (var (word, entry) in app.Readings.OrderBy(p => p.Key))
            {
                var row = new WrapPanel();
                row.Children.Add(ActionButton($"{word}   英 {entry.Uk}   美 {entry.Us}", () => { name.Text = word; Fill(); return Task.CompletedTask; }));
                row.Children.Add(ActionButton("移除", () =>
                {
                    if (MessageBox.Show(win, "恢复 " + word + " 的自动音标？", "个人发音词典", MessageBoxButton.YesNo) == MessageBoxResult.Yes)
                    {
                        app.ChangeReading(word, null); Refresh(); Fill();
                    }
                    return Task.CompletedTask;
                }));
                list.Children.Add(row);
            }
        }
        panel.Children.Add(Caption("单词", 18)); panel.Children.Add(name);
        panel.Children.Add(Caption("英式音标")); panel.Children.Add(uk);
        panel.Children.Add(Caption("美式音标")); panel.Children.Add(us);
        panel.Children.Add(ActionButton("保存", () =>
        {
            var word = name.Text.Trim().ToLowerInvariant();
            var value = new Reading(uk.Text.Trim().Trim('/'), us.Text.Trim().Trim('/'));
            if (!Word(word) || value.Uk.Length + value.Us.Length == 0 || Math.Max(value.Uk.Length, value.Us.Length) > 160)
                throw new Exception("请填写英文单词，并提供至少一项音标，每项最多 160 字符。");
            app.ChangeReading(word, value);
            Refresh(); return Task.CompletedTask;
        }, true));
        panel.Children.Add(list); Refresh(); win.ShowDialog();
    }

    async Task Statistics()
    {
        var stats = await Api.Request("/api/learning");
        var panel = new StackPanel { Margin = new Thickness(28) };
        var win = Dialog("学习统计", Scroll(panel), 680, 700);
        panel.Children.Add(Caption($"连续 {stats["streak"]} 天    累计 {stats["lifetime"]} 项    收藏 {stats["favorites"]} 条", 21));
        foreach (var day in stats["days"]!.AsArray())
        {
            panel.Children.Add(Caption($"{day!["day"]}     跟读 {day["practice"]}    掌握 {day["known"]}    再练 {day["retry"]}"));
            panel.Children.Add(Caption($"发音 {day["shadow"]}    盲听 {day["listening"]}    听写 {day["dictation"]}    复述 {day["recall"]}    共练 {day["attempts"]} 次",14));
            if(day["first"]!.GetValue<int>()>0)panel.Children.Add(Caption($"跨日首次独立完成 {day["passed"]} / {day["first"]}",14));
            panel.Children.Add(new ProgressBar { Maximum = stats["goal"]!.GetValue<int>(), Value = day["total"]!.GetValue<int>(), Height = 6, Margin = new Thickness(2, 0, 2, 12) });
        }
        panel.Children.Add(Caption($"每日目标 {stats["goal"]} 项，可在今日复习中调整。"));
        win.ShowDialog();
    }

    async Task Training()
    {
        var source = Source.Text.Trim();
        var target = Target.Text.Trim();
        if (source.Length == 0) { Report("请先输入原文"); return; }
        var prefs = (await Api.Request("/api/practice", new { }))["prefs"]!;
        var azure = (await Api.Request("/api/speech"))["azure"]!.GetValue<bool>();
        var panel = new StackPanel { Margin = new Thickness(26) };
        var win = Dialog("跟读训练", Scroll(panel), 720, 700);
        var preview = Field(source + "\n\n" + target, 165); preview.IsReadOnly = true;
        panel.Children.Add(preview);
        ComboBox Select(string title, string[] labels, int index)
        {
            var box = new ComboBox { ItemsSource = labels, SelectedIndex = Math.Max(index, 0), Padding = new Thickness(8) };
            panel.Children.Add(Caption(title)); panel.Children.Add(box); return box;
        }
        string[] orders = ["both", "reverse", "source", "target"];
        int[] rounds = [1, 2, 3, 5];
        object[] gaps = ["auto", 0, 2, 4, 6];
        var order = Select("顺序", ["原文 → 译文", "译文 → 原文", "只听原文", "只听译文"], Array.IndexOf(orders, prefs["order"]?.ToString()));
        var count = Select("轮数", ["1", "2", "3", "5"], Array.IndexOf(rounds, prefs["rounds"]?.GetValue<int>() ?? 1));
        var gap = Select("跟读留白", ["自动", "不留白", "2 秒", "4 秒", "6 秒"], Array.FindIndex(gaps, v => v.ToString() == prefs["gap"]?.ToString()));
        var voice = Select("语音服务", azure ? ["本机", "Azure 云端"] : ["本机"], azure && Api.Provider == "azure" ? 1 : 0);
        var actions = new WrapPanel { Margin = new Thickness(0, 18, 0, 6) };
        panel.Children.Add(actions);
        void Button(string label, Action action) => actions.Children.Add(ActionButton(label, () => { action(); return Task.CompletedTask; }));
        void Start(bool resume)
        {
            Api.Provider = voice.SelectedIndex == 1 ? "azure" : "local";
            Api.Send(new
            {
                action = "practice",
                source,
                target,
                lang = EnglishSource ? "en-US" : "zh-CN",
                provider = Api.Provider,
                resume,
                options = new { order = orders[order.SelectedIndex], rounds = rounds[count.SelectedIndex], gap = gaps[gap.SelectedIndex] }
            });
        }
        Button("开始", () => Start(false)); Button("续练", () => Start(true));
        Button("暂停或继续留白", () => Api.Command("pause")); Button("跳过留白", () => Api.Command("skip"));
        Button("停止", () => { Api.Command("stop"); Report("已停止"); });
        training = Caption("按训练顺序播放，留白时可跟读。"); panel.Children.Add(training);
        try { win.ShowDialog(); } finally { training = null; Api.Command("stop"); }
    }
}
