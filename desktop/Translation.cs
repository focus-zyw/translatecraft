using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace TranslateCraft;

public partial class Shell
{
    int gear = 1, variant;
    string direction = "auto";
    CancellationTokenSource? current, study;
    JsonNode? result;
    readonly Dictionary<int, string> edits = new();
    JsonArray? Variants => result?["variants"] as JsonArray;
    bool EnglishSource => (result?["direction"]?.ToString() ?? direction) switch
    {
        "zh2en" => false,
        "en2zh" => true,
        _ => !Regex.IsMatch(Source.Text, @"[\u3400-\u9fff]")
    };
    string English => EnglishSource ? Source.Text : Target.Text;
    string Chinese => EnglishSource ? Target.Text : Source.Text;
    string SelectedEnglish => (EnglishSource ? Source : Target).SelectedText.Trim();
    static bool Word(string text) => Regex.IsMatch(text, @"^[A-Za-z][A-Za-z0-9'-]{0,99}$");

    void Cancel()
    {
        current?.Cancel();
        study?.Cancel();
    }

    void Labels()
    {
        From.Content = EnglishSource ? "English" : "简体中文";
        To.Content = EnglishSource ? "简体中文" : "English";
        From.ToolTip = To.ToolTip = direction == "auto" ? "自动识别，点击锁定方向" : "已锁定，点击恢复自动识别";
        foreach (var b in new[] { Fast, Polish })
        {
            var on = (b == Fast) == (gear == 1);
            b.SetResourceReference(BackgroundProperty, on ? "Paper" : "Side");
            b.SetResourceReference(ForegroundProperty, on ? "Accent" : "Muted");
        }
    }

    void Reset()
    {
        Cancel();
        study = null;
        result = null;
        edits.Clear();
        variant = 0;
        Versions.Children.Clear();
        Cards.Children.Clear();
        Target.Clear();
        Target.IsReadOnly = true;
        Choices.Visibility = Ipa.Visibility = Add.Visibility = ContextPanel.Visibility = Visibility.Collapsed;
        Target.Visibility = Visibility.Visible;
        TitleText.Text = string.IsNullOrWhiteSpace(Source.Text) ? "新建翻译" : Source.Text.Trim().Split('\n')[0];
        Hint.Visibility = Source.Text.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
        Topic.Text = "表达解析";
        Detail.Text = "选中英文单词或短语，点击「表达解析」查词。整句可使用句法分析或 AI 精讲。";
        Labels();
    }

    async Task Translate(string action)
    {
        if (action == "fast" || action == "polish") gear = action == "fast" ? 1 : 2;
        if (action == "swap") direction = EnglishSource ? "zh2en" : "en2zh";
        if (action == "direction") direction = direction == "auto" ? (EnglishSource ? "en2zh" : "zh2en") : "auto";
        Reset();
        var text = Source.Text.Trim();
        if (text.Length == 0) { Source.Focus(); return; }
        using var request = new CancellationTokenSource(TimeSpan.FromMinutes(4));
        current = request;
        var ct = request.Token;
        Report(gear == 1 ? "正在翻译…" : "正在生成三版精修…");
        try
        {
            var answer = await Api.Stream("/api/translate/stream",
                new { text, direction, gear, bypass_cache = action == "retry" },
                partial => { if (gear == 1) Target.Text = partial; }, ct);
            ct.ThrowIfCancellationRequested();
            Present(answer);
            if (hud)
            {
                Copy.Focus();
                if (Api.AutoCopy && gear == 1) CopyText(Target.Text);
            }
            if (EnglishSource && Word(text) && Source.Text.Trim() == text) await Analyze("lookup");
        }
        catch (OperationCanceledException) when (current == request)
        {
            Report("翻译已停止或超时");
        }
        finally { if (current == request) current = null; }
    }

    void Present(JsonNode answer)
    {
        result = answer;
        gear = answer["gear"]!.GetValue<int>();
        Labels();
        if (Variants is { Count: > 0 } variants)
        {
            foreach (var item in variants)
            {
                var index = Versions.Children.Count + Cards.Children.Count;
                var label = $"{index + 1}  {item!["label"]}";
                var button = new Button { Tag = "variant" + index, Content = label };
                if (hud)
                {
                    var stack = new StackPanel();
                    var heading = new TextBlock { Text = label, FontSize = 13 };
                    heading.SetResourceReference(ForegroundProperty, "Accent");
                    stack.Children.Add(heading);
                    stack.Children.Add(new TextBlock { Text = item["text"]!.ToString(), TextWrapping = TextWrapping.Wrap, FontSize = 17 });
                    button.Content = stack;
                    button.HorizontalContentAlignment = HorizontalAlignment.Stretch;
                    Cards.Children.Add(button);
                }
                else Versions.Children.Add(button);
            }
            if (hud) { Target.Visibility = Visibility.Collapsed; Choices.Visibility = Visibility.Visible; }
        }
        Choose(0);
        Target.IsReadOnly = hud;
        Report($"{answer["model"]}  ·  {(answer["cached"]?.GetValue<bool>() == true ? "缓存命中" : answer["duration_ms"] + " ms")}" +
            (hud && gear == 2 ? "  ·  按 1 / 2 / 3 复制" : ""));
        var naming = answer["naming_suggestions"] as JsonArray;
        Detail.Text = naming is { Count: > 0 } ? "命名建议　" + string.Join("  ·  ", naming) :
            answer["note"]?.ToString() is { Length: > 0 } note ? note : Detail.Text;
        if (hud) Place();
    }

    void Choose(int index)
    {
        if (result == null || index >= Math.Max(1, Variants?.Count ?? 0)) return;
        if (!hud && !Target.IsReadOnly) edits[variant] = Target.Text;
        variant = index;
        Target.Text = edits.GetValueOrDefault(index, Generated);
        for (var i = 0; i < Versions.Children.Count; i++)
            ((Button)Versions.Children[i]).SetResourceReference(BackgroundProperty, i == index ? "Tint" : "Paper");
    }

    string Generated => (Variants is { Count: > 0 } v ? v[variant]!["text"] : result?["translation"])?.ToString() ?? "";

    bool Import(Shell other)
    {
        if (!CanReplace(this)) return false;
        bool target = other.Target.SelectionLength > 0;
        var selection = target ? other.Target : other.Source;
        ShowLab(false);
        direction = other.direction;
        gear = other.gear;
        Source.Text = other.Source.Text;
        Reset();
        if (other.result != null) { Present(other.result); Choose(other.variant); }
        importedOrigin = "hud";
        Reveal();
        var editor = target ? Target : Source;
        editor.Focus();
        editor.Select(selection.SelectionStart, selection.SelectionLength);
        return true;
    }

    // Watch only the English editor while its analysis is pending. Moving an
    // insertion point without selecting text leaves a whole-text query valid.
    sealed class AnalysisWatch : IDisposable
    {
        readonly TextBox input;
        readonly CancellationTokenSource request;
        readonly int start, length;

        public AnalysisWatch(TextBox input, CancellationTokenSource request)
        {
            this.input = input;
            this.request = request;
            start = input.SelectionStart;
            length = input.SelectionLength;
            input.SelectionChanged += SelectionChanged;
            input.TextChanged += TextChanged;
        }

        void SelectionChanged(object sender, RoutedEventArgs e)
        {
            if (input.SelectionLength != length || (length > 0 && input.SelectionStart != start))
                request.Cancel();
        }

        void TextChanged(object sender, TextChangedEventArgs e) => request.Cancel();

        public void Dispose()
        {
            input.SelectionChanged -= SelectionChanged;
            input.TextChanged -= TextChanged;
        }
    }

    string expression = "", meaning = "", phonetic = "";
    async Task Analyze(string action)
    {
        var input = EnglishSource ? Source : Target;
        var selected = input.SelectedText.Trim();
        var text = selected.Length > 0 ? selected : input.Text.Trim();
        if (text.Length == 0) { Report("请先输入英文或完成中译英"); return; }
        study?.Cancel();
        using var request = new CancellationTokenSource(TimeSpan.FromMinutes(4));
        study = request;
        using var watch = new AnalysisWatch(input, request);
        var ct = request.Token;
        Add.Visibility = ContextPanel.Visibility = Visibility.Collapsed;
        foreach (Button b in Tabs.Children)
            b.SetResourceReference(ForegroundProperty, b.Tag.ToString() == action ? "Accent" : "Muted");
        Topic.Text = action switch { "ipa" => "音标", "grammar" => "句法分析", "ai" => "AI 精讲", _ => "表达解析" };
        Detail.Text = "正在读取…";
        try
        {
            if (action == "lookup")
            {
                if (!Word(text))
                {
                    if (selected == "") { Detail.Text = "请先选中英文单词或短语，再点击「表达解析」。"; return; }
                    var phrase = await Api.Request("/api/dictionary", new { text }, ct);
                    ct.ThrowIfCancellationRequested();
                    expression = text;
                    meaning = phrase["meaning"]!.ToString();
                    phonetic = "";
                    Topic.Text = text;
                    Detail.Text = meaning.Length > 0 ? meaning : "本地词典未收录，可点击 AI 精讲查看语境解释。";
                    Add.Content = "＋ 加入表达库";
                }
                else
                {
                    var data = await Api.Request("/api/pronunciation", new { word = text }, ct);
                    ct.ThrowIfCancellationRequested();
                    expression = text;
                    meaning = data["meaning"]?.ToString() ?? "";
                    var manual = app.Readings.GetValueOrDefault(text.ToLowerInvariant());
                    phonetic = manual == null ? string.Join("   ", data["readings"]!.AsArray().Select(r => "/" + r!["ipa"] + "/"))
                        : string.Join("   ", new[] { manual.Uk.Length > 0 ? "英 /" + manual.Uk + "/" : "", manual.Us.Length > 0 ? "美 /" + manual.Us + "/" : "" });
                    Topic.Text = text + "   " + phonetic;
                    Detail.Text = meaning.Length > 0 ? meaning : "本地词典未收录";
                    Add.Content = "＋ 加入生词本";
                    Ipa.Text = phonetic;
                    if (hud && phonetic.Length > 0) { Ipa.Visibility = Visibility.Visible; Place(); }
                }
                Add.Visibility = Visibility.Visible;
                if (!hud && selected.Length > 0)
                {
                    int start = input.SelectionStart, end = start + input.SelectionLength;
                    int left = Math.Max(0, start - 100);
                    ContextText.Inlines.Clear();
                    ContextText.Inlines.Add((left > 0 ? "…" : "") + input.Text[left..start]);
                    var focus = new System.Windows.Documents.Run(input.SelectedText);
                    focus.SetResourceReference(System.Windows.Documents.TextElement.ForegroundProperty, "Accent");
                    ContextText.Inlines.Add(focus);
                    ContextText.Inlines.Add(input.Text.Length > end + 140 ? input.Text.Substring(end, 140) + "…" : input.Text[end..]);
                    ContextPanel.Visibility = Visibility.Visible;
                }
            }
            else if (action == "ai")
            {
                var data = await Api.Stream("/api/analyze/stream", new { text, translation = selected == "" ? Chinese : "", direction = "en2zh" }, s => Detail.Text = s, ct);
                ct.ThrowIfCancellationRequested();
                Detail.Text = data["markdown"]!.ToString();
            }
            else if (action == "ipa")
            {
                var data = await Api.Request("/api/phonetics", new { text }, ct);
                ct.ThrowIfCancellationRequested();
                Detail.Text = string.Join("\n", data["tokens"]!.AsArray().Where(t => t!["punct"]?.GetValue<bool>() != true)
                    .Select(t => FormatReading(t!)));
            }
            else
            {
                var data = await Api.Request("/api/grammar", new { text, direction = "en2zh" }, ct);
                ct.ThrowIfCancellationRequested();
                Detail.Text = string.Join("\n", data["sentences"]!.AsArray().SelectMany(s => s!["tokens"]!.AsArray())
                    .Select(t => $"{t!["text"]}　 {t["role"]}　 {t["pos"]} · {t["dep"]} → {t["head"]}"));
            }
        }
        catch (Exception) when (ct.IsCancellationRequested)
        {
            if (study == request)
            {
                Topic.Text = "分析已停止";
                Detail.Text = "请选择当前内容重新分析。";
            }
        }
        catch (Exception ex) { Detail.Text = ex.Message; Report(ex.Message); }
        finally { if (study == request) study = null; }
    }
}
