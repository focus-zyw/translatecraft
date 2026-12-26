using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace TranslateCraft;

internal sealed partial class PronunciationLab
{
    readonly List<(string Text, string Translation)> lines = new();
    readonly (string Text, string Translation)[] samples = [
        ("I can meet you at the station.","我可以在车站和你见面。"),
        ("Pick it up and put it on the table.","把它拿起来放在桌上。"),
        ("We have a lot of time to practice.","我们有很多时间练习。"),
        ("Can you send me a copy of the report?","能发一份报告给我吗？"),
        ("I'll see you at eight.","八点见。"),
        ("The river flows quietly through the valley.","河水静静地流过山谷。"),
        ("Black coffee tastes good.","黑咖啡很好喝。"),
        ("Did you see the moon?","你看到月亮了吗？"),
        ("We left last night.","我们昨晚离开了。"),
        ("The water tastes better.","这水喝起来更好喝了。")
    ];
    string lastInput = "", lastTranslation = "";
    int sentence;
    static readonly (string Label, int Sample)[] Drills = [("弱读", 0), ("连读", 1), ("失爆", 6), ("同化", 7), ("省音", 8), ("美式闪音", 9), ("句子重音", 3)];
    string? focusKind;
    Button DrillMenu()
    {
        var button = Btn("语流专项  ⌄");
        var menu = new ContextMenu { PlacementTarget = button, Placement = System.Windows.Controls.Primitives.PlacementMode.Bottom };
        foreach (var entry in Drills)
        {
            var item = new MenuItem { Header = entry.Label + "    " + samples[entry.Sample].Text };
            item.Click += (_, _) => StartDrill(entry.Label, entry.Sample);
            menu.Items.Add(item);
        }
        button.ContextMenu = menu;
        button.Click += (_, _) => menu.IsOpen = true;
        return button;
    }
    void StartDrill(string kind, int index)
    {
        sentence = lines.Count + index;
        focusKind = kind;
        Reload();
    }
    int Total => lines.Count + samples.Length;
    (string Text, string Translation) Current => sentence < lines.Count ? lines[sentence] : samples[sentence - lines.Count];
    JsonNode? analysis;
    int cue;
    readonly List<Button> tokens = new();
    readonly List<Button> prompts = new();
    readonly StackPanel explanation = new();
    readonly WrapPanel words = new() { HorizontalAlignment = HorizontalAlignment.Center };
    readonly WrapPanel cues = new();
    static void Free(FrameworkElement el)
    {
        if (el.Parent is Panel panel) panel.Children.Remove(el);
        if (el.Parent is ContentControl content) content.Content = null;
    }
    void ClearPage()
    {
        foreach (var el in new FrameworkElement[] { recordingBar, note, trace, time, explanation, words, cues }) Free(el);
        page.Children.Clear();
        play = null;
    }
    void Step(int amount)
    {
        sentence = (sentence + amount + Total) % Total; Reload();
    }
    void LoadFlow()
    {
        ClearPage();
        cue = 0; analysis = null;
        string origin = sentence < lines.Count ? "练习文本" : "示例句";
        var preferred = focusKind;
        focusKind = null;
        page.Children.Add(Split(Text($"{origin}     ·     {sentence + 1:00} / {Total:00}", 14, "Muted"),
            Row(DrillMenu(), Icon("\uE76B", "上一句", () => Step(-1)), Icon("\uE76C", "下一句", () => Step(1))), new Thickness(0, 0, 0, 5)));
        words.Children.Clear(); tokens.Clear(); prompts.Clear(); cues.Children.Clear(); explanation.Children.Clear();
        page.Children.Add(words);
        var zh = Text(Current.Translation, 16, "Muted");
        zh.HorizontalAlignment = HorizontalAlignment.Center; zh.Margin = new Thickness(0, 5, 0, 8);
        page.Children.Add(zh);
        page.Children.Add(rhythm);
        rhythm.Children.Clear();
        page.Children.Add(ShadowControls());
        var legend = Row(Text("▥  参考波形     ", 13, "Accent"), Text("∿  估算音高", 13, "Pitch"));
        page.Children.Add(Split(legend, Text("美式宽式音标  ·  读法提示", 13, "Muted"), new Thickness(0, 9, 0, 3)));
        trace.Audio = null; trace.Fraction = 0; trace.InvalidateVisual(); time.Text = "—";
        page.Children.Add(trace);
        page.Children.Add(tracks);
        play = Btn("▶", TogglePlay, true);
        play.ToolTip = "播放或暂停整句";
        var repeat = Btn("循环");
        repeat.Click += (_, _) => { loop = !loop; repeat.Content = loop ? "循环中" : "循环"; };
        var left = Row(Icon("\uE892", "回到开头", () => { Stop(); Timeline(0); }), play, Icon("\uE71A", "停止", () => { Stop(); Timeline(0); Tell("已停止"); }), time, repeat);
        time.Margin = new Thickness(10, 0, 12, 0);
        RecordControls();
        page.Children.Add(Split(left, recordingBar, new Thickness(0, 11, 0, 4)));
        note.Margin = new Thickness(0, 5, 0, 8);
        page.Children.Add(note);
        page.Children.Add(report);
        page.Children.Add(cues);
        page.Children.Add(Rule());
        page.Children.Add(explanation);
        Execute(async ct =>
        {
            Tell("正在分析语流…");
            var data = await api.Request("/api/flow", new { text = Current.Text }, ct);
            ct.ThrowIfCancellationRequested();
            analysis = data;
            MakeWords(data["words"]!.AsArray());
            BuildRhythm();
            MakeCues(data["cues"]!.AsArray());
            int index = data["cues"]!.AsArray().ToList().FindIndex(c => c!["kind"]!.ToString() == preferred);
            SelectCue(Math.Max(index, 0));
            if (api.Provider == "local") await PrepareClip(ct);
            else Tell("当前为 Azure，点击播放后才会发送文本");
        });
    }

    void MakeWords(JsonArray data)
    {
        int i = 0;
        foreach (var item in data)
        {
            var word = item!["text"]!.ToString();
            var ipa = item["ipa"]!.ToString();
            var block = new StackPanel();
            int end = item["offset"]!.GetValue<int>() + word.Length;
            string punctuation = end < Current.Text.Length && ",.!?;:".Contains(Current.Text[end]) ? Current.Text[end].ToString() : "";
            var spelling = Text(word + punctuation, data.Count > 12 ? 24 : 32, "Ink", "Georgia");
            spelling.HorizontalAlignment = HorizontalAlignment.Center;
            block.Children.Add(spelling);
            var sound = Text(ipa.Length > 0 ? ipa : "—", 17, "Muted", "Segoe UI");
            sound.Margin = new Thickness(0, 4, 0, 0);
            sound.HorizontalAlignment = HorizontalAlignment.Center;
            block.Children.Add(sound);
            int index = i++;
            var button = Btn(block, () =>
            {
                var entries = analysis!["cues"]!.AsArray();
                int n = entries.ToList().FindIndex(c => c!["index"]!.GetValue<int>() == index);
                if (n >= 0) SelectCue(n);
                Listen(word);
            });
            button.ToolTip = "单词朗读 · 词典读音  " + string.Join(" / ", item["readings"]!.AsArray());
            button.Padding = new Thickness(9, 4, 9, 6);
            words.Children.Add(button);
            tokens.Add(button);
        }
    }
    void MakeCues(JsonArray data)
    {
        int n = 0;
        foreach (var item in data)
        {
            int index = n++;
            var button = Btn($"{n:00}   {item!["kind"]}   {item["phrase"]}", () => SelectCue(index));
            button.FontSize = 14;
            button.Padding = new Thickness(12, 9, 12, 9);
            cues.Children.Add(button);
            prompts.Add(button);
        }
    }
    internal void SelectCue(int index)
    {
        cue = index;
        var data = analysis!["cues"]![index]!;
        int start = data["index"]!.GetValue<int>(), count = data["count"]!.GetValue<int>();
        for (int i = 0; i < tokens.Count; i++)
        {
            bool on = i >= start && i < start + count;
            tokens[i].SetResourceReference(BackgroundProperty, on ? "Tint" : "Paper");
            var panel = (StackPanel)tokens[i].Content;
            for (int j = 0; j < 2; j++) ((TextBlock)panel.Children[j]).SetResourceReference(ForegroundProperty, on ? "Accent" : j == 0 ? "Ink" : "Muted");
        }
        for (int i = 0; i < prompts.Count; i++)
        {
            prompts[i].SetResourceReference(ForegroundProperty, i == cue ? "Accent" : "Muted");
            prompts[i].FontWeight = i == cue ? FontWeights.SemiBold : FontWeights.Normal;
        }
        explanation.Children.Clear();
        var left = new StackPanel { Margin = new Thickness(0, 0, 25, 0) };
        var phrase = data["phrase"]!.ToString();
        var sound = Text(data["title"]!.ToString(), 23, "Accent", "Segoe UI");
        sound.MaxWidth = 290;
        left.Children.Add(Row(sound, Icon("\uE767", "单独朗读", () => Listen(phrase)), Btn("听原句片段", PlayFragment)));
        var desc = Text(data["hint"]!.ToString());
        desc.Margin = new Thickness(0, 6, 0, 0); desc.LineHeight = 25;
        left.Children.Add(desc);
        var right = new StackPanel { Margin = new Thickness(26, 0, 0, 0) };
        right.Children.Add(Split(Text("跟读提示", 14, "Muted"), Btn("留白跟读 × 3", () => RunFragment(3)), new Thickness(0)));
        var tip = Text(data["tip"]!.ToString());
        tip.Margin = new Thickness(0, 9, 0, 0); tip.LineHeight = 25;
        right.Children.Add(tip);
        var border = new Border { Child = right, BorderThickness = new Thickness(1, 0, 0, 0) };
        border.SetResourceReference(Border.BorderBrushProperty, "Line");
        explanation.Children.Add(Split(left, border, new Thickness(0, 18, 0, 0), true));
        Locate();
    }

    void Locate()
    {
        trace.Start = trace.End = 0;
        trace.InvalidateVisual();
        if (reference == null || analysis == null) return;
        var item = analysis["cues"]![cue]!;
        int first = item["index"]!.GetValue<int>(), next = first + item["count"]!.GetValue<int>();
        var marks = reference.Marks;
        int Position(int n) => Array.FindIndex(marks, m => m[0] == analysis["words"]![n]!["offset"]!.GetValue<int>());
        int left = Position(first), right = next == tokens.Count ? marks.Length : Position(next);
        if (left < 0 || right <= left) return;
        var ms = reference.Duration * 1000;
        trace.Start = Math.Clamp(marks[left][1] / ms, 0, 1);
        trace.End = right == marks.Length ? 1 : Math.Clamp(marks[right][1] / ms, 0, 1);
    }
    void PlayFragment() => RunFragment(1);
    void RunFragment(int rounds) => Execute(async ct =>
    {
        if (reference == null) await PrepareClip(ct);
        if (trace.End <= trace.Start) { Tell("此语音没有逐词时间，请使用整句播放"); return; }
        var clip = reference!;
        int ByteAt(double fraction) => (int)(fraction * clip.Samples.Length) / clip.Format.BlockAlign * clip.Format.BlockAlign;
        var part = clip with { Samples = clip.Samples[ByteAt(trace.Start)..ByteAt(trace.End)] };
        int selection = cue;
        for (int i = 1; i <= rounds; i++)
        {
            if (selection != cue) return;
            Tell(rounds == 1 ? "正在播放选中片段" : $"听参考片段   {i} / {rounds}");
            await player.Play(part, ct);
            if (rounds == 1) break;
            Tell($"轮到你跟读   {i} / {rounds}    ·    不录音");
            await Task.Delay(TimeSpan.FromSeconds(Math.Max(1.5, part.Duration * 1.4)), ct);
        }
        Tell("片段播放完成");
    });

    async Task PrepareClip(CancellationToken ct)
    {
        Tell("正在准备参考音频…");
        var clip = await Fetch(Current.Text, ct);
        ct.ThrowIfCancellationRequested();
        trace.Audio = reference = clip;
        BuildRhythm();
        UpdateTracks();
        Locate();
        Timeline(0);
        Tell("点单词听独立读音，点波形定位。弱读、连读和重音为规则提示。");
    }
    void Prepare() => Execute(PrepareClip);
    void Timeline(double fraction)
    {
        if (reference == null) return;
        seek = fraction;
        time.Text = $"{fraction * reference.Duration:0.0}  /  {reference.Duration:0.0} s";
        trace.Fraction = fraction;
        Follow(fraction * reference.Duration);
        trace.InvalidateVisual();
    }
    void TogglePlay()
    {
        if (clock.IsEnabled) { Stop(); Tell("已暂停"); return; }
        if (analysis == null) { Reload(); return; }
        Execute(async ct =>
        {
            if (reference == null) await PrepareClip(ct);
            play!.Content = "Ⅱ";
            Tell("正在播放整句");
            do
            {
                clock.Start();
                await player.Play(reference!, ct, seek >= .995 ? 0 : seek);
                clock.Stop(); Timeline(0);
                ct.ThrowIfCancellationRequested();
            } while (loop);
            Tell("播放完成");
        });
    }
}
