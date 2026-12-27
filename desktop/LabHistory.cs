using System.IO;
using System.Text.Json;
using System.Text.Json.Serialization;
#if WINDOWS
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
#endif

namespace TranslateCraft;

internal sealed record PairAttempt(
    DateTimeOffset Time,
    string Left,
    string Right,
    int Answer,
    int Choice,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? PairId = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? GroupId = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? Mode = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? Lang = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? FrameId = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] bool? Swapped = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? AudioBasis = null)
{
    [JsonIgnore] public bool Correct => Answer == Choice;
    [JsonIgnore] public string EffectiveMode => string.IsNullOrWhiteSpace(Mode) ? "blind" : Mode;
    [JsonIgnore] public string EffectiveLang => string.IsNullOrWhiteSpace(Lang) ? "unknown" : Lang;
    public string Word(int i) => i == 0 ? Left : Right;
}

internal sealed record ResolvedAttempt(
    PairAttempt Raw,
    ContrastGroup? Group,
    ContrastPair? Pair,
    int CanonicalAnswer,
    int CanonicalChoice,
    bool SwappedFromLegacy,
    LegacyMatchKind MatchKind)
{
    public bool Correct => CanonicalAnswer == CanonicalChoice;
    public string DedupeKey => Pair != null
        ? $"{Pair.Id}|{Raw.EffectiveMode}|{Raw.FrameId ?? ""}"
        : $"raw:{Raw.Left}|{Raw.Right}|{Raw.EffectiveMode}|{Raw.FrameId ?? ""}";
}

internal sealed record MistakeItem(string GroupId, string PairId, string Mode = "blind", string? FrameId = null);

internal sealed class LabHistory
{
    readonly string path;
    internal List<PairAttempt> Items { get; } = new();
    internal string? Error { get; private set; }

    internal LabHistory(string path)
    {
        this.path = Path.GetFullPath(path);
        try
        {
            using var input = new FileStream(this.path, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete);
            using var reader = new StreamReader(input);
            using var doc = JsonDocument.Parse(reader.ReadToEnd());
            if (doc.RootElement.ValueKind != JsonValueKind.Array)
                throw new JsonException("不支持的记录文件格式或更高版本。");
            foreach (var row in doc.RootElement.EnumerateArray())
            {
                try
                {
                    var r = row.Deserialize<PairAttempt>();
                    // Absent integer fields deserialize as zero, a legitimate answer.
                    if (r == null || string.IsNullOrWhiteSpace(r.Left) || string.IsNullOrWhiteSpace(r.Right)
                        || !row.TryGetProperty("Answer", out _) || !row.TryGetProperty("Choice", out _)
                        || r.Answer is not (0 or 1) || r.Choice is not (0 or 1))
                        throw new JsonException();
                    if (Items.Count < 500) Items.Add(r);
                }
                catch (JsonException)
                {
                    Error = "部分记录异常，仅显示有效记录。新成绩仅本次可见，请备份并修复 listening.json 后重启。";
                }
            }
        }
        catch (FileNotFoundException) { }
        catch (DirectoryNotFoundException) { }
        catch (Exception ex) when (ex is JsonException or IOException or UnauthorizedAccessException)
        {
            Error = "无法读取原练习记录，已保留原文件，本次成绩仅在内存中显示。";
        }
    }

    internal static ResolvedAttempt Resolve(PairAttempt attempt, ContrastBank bank)
    {
        if (!string.IsNullOrEmpty(attempt.PairId))
        {
            var found = bank.FindPair(attempt.PairId);
            if (found != null)
            {
                bool swapped = string.Equals(found.Value.Pair.Words[0].Text, attempt.Right, StringComparison.Ordinal)
                    && string.Equals(found.Value.Pair.Words[1].Text, attempt.Left, StringComparison.Ordinal);
                int ans = swapped ? 1 - attempt.Answer : attempt.Answer;
                int ch = swapped ? 1 - attempt.Choice : attempt.Choice;
                return new(attempt, found.Value.Group, found.Value.Pair, ans, ch, swapped, swapped ? LegacyMatchKind.Swapped : LegacyMatchKind.Exact);
            }
        }
        var legacy = bank.FindByLegacyWords(attempt.Left, attempt.Right);
        if (legacy.Kind is LegacyMatchKind.Exact or LegacyMatchKind.Swapped && legacy.Group != null && legacy.Pair != null)
        {
            int ans = legacy.Swapped ? 1 - attempt.Answer : attempt.Answer;
            int ch = legacy.Swapped ? 1 - attempt.Choice : attempt.Choice;
            return new(attempt, legacy.Group, legacy.Pair, ans, ch, legacy.Swapped, legacy.Kind);
        }
        return new(attempt, null, null, attempt.Answer, attempt.Choice, false, legacy.Kind);
    }

    internal List<MistakeItem> Mistakes(ContrastBank bank, string? locale = null)
    {
        var result = new List<MistakeItem>();
        var seen = new HashSet<string>(StringComparer.Ordinal);
        foreach (var item in Items)
        {
            var resolved = Resolve(item, bank);
            if (!seen.Add(resolved.DedupeKey)) continue;
            if (resolved.Correct || resolved.Group == null || resolved.Pair == null) continue;
            if (locale != null && !ContrastBank.IsEnabledForLocale(resolved.Pair, locale)) continue;
            result.Add(new(resolved.Group.Id, resolved.Pair.Id, item.EffectiveMode, item.FrameId));
        }
        return result;
    }

    void Prepend(PairAttempt attempt)
    {
        Items.Insert(0, attempt);
        if (Items.Count > 500) Items.RemoveRange(500, Items.Count - 500);
    }

    internal void Append(PairAttempt attempt)
    {
        if (Error != null) { Prepend(attempt); return; }
        try
        {
            using var writer = LabArchive.AcquireWriter(path);
            var latest = new LabHistory(path);
            if (latest.Error != null)
            {
                Error = latest.Error;
                Prepend(attempt);
                return;
            }
            latest.Prepend(attempt);
            LabArchive.Write(path, latest.Items);
            Items.Clear();
            Items.AddRange(latest.Items);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            Prepend(attempt);
            Error = "无法保存练习记录，本次成绩仅在内存中显示。请检查磁盘空间、权限及其他窗口。";
        }
    }
}

#if WINDOWS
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
    readonly Queue<MistakeItem> retry = new();
    bool reviewing;

    List<MistakeItem> Mistakes() => history.Mistakes(bank, Lang);

    void ReviewPairs(IEnumerable<MistakeItem> items)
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
            Width = 690,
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
        int basicAbx = rows.Count(r => r.EffectiveMode == "abx" && r.AudioBasis == "same-tts-basic");
        string basicNote = basicAbx > 0 ? $"  ·  ABX基础匹配 {basicAbx}" : "";
        var stats = Text($"近 {rows.Count} 题   ·   答对 {rows.Count(r => r.Correct)}   ·   待重练 {wrong.Count} 题{basicNote}", 16);
        var start = Btn("重练错题", () => { win.Close(); ReviewPairs(wrong); }, true);
        start.IsEnabled = wrong.Count > 0;
        var header = Split(stats, start, new Thickness(0, 0, 0, 14));
        DockPanel.SetDock(header, Dock.Top); panel.Children.Add(header);
        var help = Text(history.Error ?? "仅保留最近 500 题。每道题（按词对、题型及句框）以最近一次作答为准，答对后移出错题。", 13, "Muted");
        help.Margin = new Thickness(0, 12, 0, 0);
        DockPanel.SetDock(help, Dock.Bottom); panel.Children.Add(help);
        var list = new StackPanel();
        if (rows.Count == 0) list.Children.Add(Text("完成盲听、ABX 或句中辨音后，这里会显示答案和时间。"));
        foreach (var attempt in rows)
        {
            var resolved = LabHistory.Resolve(attempt, bank);
            string tag = PairQuizState.ModeLabelZh(attempt.EffectiveMode);
            if (attempt.EffectiveMode == "abx" && attempt.AudioBasis == "same-tts-basic") tag += "·基础";
            string accent = attempt.EffectiveLang == "unknown" ? "旧记录" : attempt.EffectiveLang;
            string noteTag = resolved.MatchKind is LegacyMatchKind.Missing or LegacyMatchKind.Ambiguous ? " · 仅展示" : "";
            var line = Split(Text($"{attempt.Left}   /   {attempt.Right}", 19, "Ink", "Georgia"),
                Text($"{attempt.Time.LocalDateTime:MM-dd HH:mm}   {tag} · {accent}{noteTag}   正确 {attempt.Word(attempt.Answer)}   选择 {attempt.Word(attempt.Choice)}   {(attempt.Correct ? "✓" : "×")}", 13, attempt.Correct ? "Pitch" : "Muted"),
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
        if (Keyboard.FocusedElement is TextBox) return false;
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
            if (pairs) ChangePair(CurrentGroupIndex + delta, 0); else Step(delta);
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
#endif
