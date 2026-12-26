using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;

namespace TranslateCraft;

internal sealed partial class PronunciationLab
{
    readonly StackPanel report = new();
    bool assessing;
    void ForgetRecording()
    {
        recording = null;
        recordingAttempt = null;
        graded = false;
        trace.Visibility = Visibility.Visible;
        tracks.Children.Clear();
        waves.Clear();
        alignment = null; alignmentTask = null;
        report.Children.Clear();
        recordingBar.Children.Clear();
    }

    void Assess(Clip mine)
    {
        if (assessing || mine != recording) return;
        if (mine.Quiet) { Tell("录音音量过低，请靠近麦克风重录。未发送录音。"); return; }
        Stop();
        var text = pairs ? CurrentPair[chosen].Spoken : Current.Text;
        var lang = Lang;
        if (MessageBox.Show(Window.GetWindow(this),
            $"将本次 {mine.Duration:F1} 秒录音和以下文本发送至 Microsoft Azure Speech（{lang}），会使用你的语音服务额度。\n\n{text}\n\n训练档案将本地保存练习文本和分数，不保存录音。仅本次发送，是否继续？",
            "AI 纠音 · 云端评测", MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) != MessageBoxResult.Yes
            || recording != mine || !IsVisible) return;
        Execute(async ct =>
        {
            assessing = true;
            RecordControls();
            report.Children.Clear();
            Tell("Azure 正在评测发音…");
            try
            {
                var result = await api.Request("/api/speech/assess", new { text, lang, pcm = mine.Samples, consent = true }, ct);
                ct.ThrowIfCancellationRequested();
                if (recording == mine) { RenderScore(result, mine, lang); SaveTake(text, lang, result); await Complete(text, "shadow", "complete", recordingAttempt); }
            }
            finally { assessing = false; RecordControls(); }
        });
    }

    static string Tip(string sound, string locale = "en-US")
    {
        var resolved = PhonemeCatalog.Default.Resolve(sound, locale);
        var entry = resolved.Entry != null ? FindSoundById(resolved.Entry.Id) : Array.Find(Sounds, s => s.Ipa == sound);
        return entry?.Action ?? "听参考词，再回听自己的片段，放慢速度练习这个音和前后音的衔接。";
    }
    static JsonNode Scores(JsonNode node) => node["PronunciationAssessment"] ?? node;
    static double? Accuracy(JsonNode node) => Scores(node)["AccuracyScore"]?.GetValue<double>();
    static string Mark(double? score) => score?.ToString("0.#") ?? "—";

    void RenderScore(JsonNode result, Clip mine, string lang)
    {
        report.Children.Clear();
        var metrics = Scores(result);
        var row = new WrapPanel { Margin = new Thickness(0, 12, 0, 10) };
        foreach (var (field, caption) in new[] { ("PronScore", "综合"), ("AccuracyScore", "准确度"), ("FluencyScore", "流畅度"), ("CompletenessScore", "完整度") })
        {
            var score = metrics[field]?.GetValue<double>();
            if (score == null) continue;
            var item = Row(Text(caption + "   ", 14, "Muted"), Text(Mark(score), 23, field == "PronScore" ? "Accent" : "Ink", "Segoe UI"));
            item.Margin = new Thickness(0, 0, 30, 0);
            row.Children.Add(item);
        }
        report.Children.Add(Rule());
        report.Children.Add(row);
        var guidance = Text("", 14, "Accent");
        var loopActionHost = Row();
        var guidanceRow = Split(guidance, loopActionHost, new Thickness(0, 2, 0, 12));
        report.Children.Add(guidanceRow);
        var tiles = new WrapPanel { Margin = new Thickness(0, 0, 0, 10) };
        report.Children.Add(tiles);
        double threshold = coach.Config.LowScoreThreshold;
        double lowest = threshold;
        string advice = "";
        foreach (var word in result["Words"]!.AsArray().OfType<JsonObject>())
        {
            var name = word["Word"]!.ToString();
            var error = Scores(word)["ErrorType"]?.ToString() switch
            {
                "Omission" => "漏读",
                "Insertion" => "多读",
                "Mispronunciation" => "发音偏差",
                _ => ""
            };
            var tile = new StackPanel();
            var listen = Btn(name + "  " + Mark(Accuracy(word)) + "  " + error, () => Listen(name));
            listen.ToolTip = "听参考词";
            tile.Children.Add(listen);
            if (error == "漏读" && advice == "") advice = $"可能漏读了 {name}，点击单词听参考音。";
            var phones = new WrapPanel();
            tile.Children.Add(phones);
            foreach (var phone in (word["Phonemes"]?.AsArray() ?? new JsonArray()).OfType<JsonObject>())
            {
                string ipa = phone["Phoneme"]!.ToString();
                var points = Accuracy(phone);
                string hint = $"{name}   /{ipa}/    {Tip(ipa, lang)}";
                if (points < lowest) { lowest = points.Value; advice = "建议先练   " + hint; }
                var button = Btn(Text($"/{ipa}/  {Mark(points)}", 14, points < threshold ? "Accent" : "Pitch"), () =>
                {
                    guidance.Text = hint;
                    loopActionHost.Children.Clear();
                    var resolved = PhonemeCatalog.Default.Resolve(ipa, lang);
                    if (resolved.Entry != null)
                    {
                        var sid = resolved.Entry.Id;
                        var jumpBtn = Btn($"原理 → 辨音 → 回练 /{resolved.Entry.TeachingIpa}/", () => StartSoundLoop(name, sid), points < threshold);
                        jumpBtn.FontSize = 12; jumpBtn.Padding = new Thickness(9, 4, 9, 4);
                        loopActionHost.Children.Add(jumpBtn);
                    }
                    ReplayPhone(mine, phone);
                });
                button.ToolTip = "查看发音要领并回听附近录音";
                button.Padding = new Thickness(6, 5, 6, 5);
                phones.Children.Add(button);
            }
            var card = new Border
            {
                Child = tile,
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(9),
                Margin = new Thickness(0, 0, 10, 10),
                Padding = new Thickness(3, 0, 3, 2)
            };
            card.SetResourceReference(Border.BorderBrushProperty, "Line");
            tiles.Children.Add(card);
        }
        guidance.Text = advice.Length > 0 ? advice : "点击单词听参考音，点击音素查看要领、回听录音片段。";
        report.Children.Add(Rule());
        Tell($"Azure AI 纠音   ·   {lang}   ·   满分 100，蓝色标出低于 {threshold:0.#} 分的音素供复练");
        UpdateLayout();
        report.BringIntoView();
    }

    void ReplayPhone(Clip mine, JsonObject phone)
    {
        if (phone["Offset"] == null || phone["Duration"] == null) { Tell("该音素没有定位信息"); return; }
        double start = phone["Offset"]!.GetValue<double>() / 1e7;
        double end = start + phone["Duration"]!.GetValue<double>() / 1e7;
        int Index(double t) => (int)(Math.Clamp(t, 0, mine.Duration) * mine.Format.SampleRate) * mine.Format.BlockAlign;
        int a = Index(start - .14), b = Index(end + .14);
        if (a >= b) { Tell("该片段超出录音范围"); return; }
        Execute(ct => player.Play(mine with { Samples = mine.Samples[a..b] }, ct));
    }
}
