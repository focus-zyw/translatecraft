using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace TranslateCraft;

internal sealed record FlowSegment(string Text, string Translation, int SourceOffset, int SourceLength);

internal sealed partial class PronunciationLab
{
    readonly List<FlowSegment> lines = new();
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
        ("The water tastes better.","这水喝起来更好喝了。"),
        ("I didn't say he stole the money.","我没说他偷了钱。"),
        ("When the server restarts, clients retry automatically.","服务器重启时，客户端会自动重试。"),
        ("I'm going to leave early, not going to school.","我打算早点走，不是去学校。"),
        ("Would you prefer coffee or tea?","你想要咖啡还是茶？"),
        ("We need some more time and fourteen years of data.","我们需要更多时间和十四年的数据。")
    ];
    string lastInput = "", lastTranslation = "";
    int sentence;
    static readonly (string Label, int Sample)[] Drills = [
        ("弱读", 0), ("连读", 1), ("失爆", 6), ("同化", 7), ("省音", 8), ("美式闪音", 9), ("句子重音", 3),
        ("对比焦点", 10), ("意群", 11), ("缩约", 12), ("语调", 13), ("重音", 14)
    ];
    string? focusKind;
    int? selectedFocus;
    bool focusPickMode;
    bool showAllCues;
    int flowRevision;

    internal static List<FlowSegment> SegmentLongText(string input, string translation)
    {
        var result = new List<FlowSegment>();
        if (string.IsNullOrWhiteSpace(input) || !Regex.IsMatch(input, "[a-zA-Z]")) return result;
        var sentenceMatches = Regex.Matches(input, @"[^\r\n.!?]+(?:[.!?]+|$)");
        var rawSentences = sentenceMatches.Cast<Match>()
            .Select(m => (Text: m.Value.Trim(), Offset: m.Index + (m.Value.Length - m.Value.TrimStart().Length)))
            .Where(s => Regex.IsMatch(s.Text, "[a-zA-Z]"))
            .ToList();

        foreach (var seg in rawSentences)
        {
            var words = Regex.Matches(seg.Text, @"\S+");
            if (words.Count <= 32 && seg.Text.Length <= 540)
            {
                result.Add(new(seg.Text, rawSentences.Count == 1 ? translation : "", seg.Offset, seg.Text.Length));
                continue;
            }
            // Split long sentence at clause punctuation first, then safe <= 30-word chunks, never truncating.
            int startWord = 0;
            while (startWord < words.Count)
            {
                int endWord = Math.Min(words.Count, startWord + 30);
                // Prefer ending at a comma/semicolon/colon/dash inside [startWord+8, endWord]
                for (int k = endWord - 1; k >= startWord + 8; k--)
                {
                    var wv = words[k].Value;
                    if (wv.EndsWith(',') || wv.EndsWith(';') || wv.EndsWith(':') || wv.EndsWith('—'))
                    {
                        endWord = k + 1;
                        break;
                    }
                }
                while (endWord > startWord + 1)
                {
                    int charLen = words[endWord - 1].Index + words[endWord - 1].Length - words[startWord].Index;
                    if (charLen <= 540) break;
                    endWord--;
                }
                int sliceStart = words[startWord].Index;
                int sliceEnd = words[endWord - 1].Index + words[endWord - 1].Length;
                string piece = seg.Text[sliceStart..sliceEnd].Trim();
                if (Regex.IsMatch(piece, "[a-zA-Z]"))
                    result.Add(new(piece, "", seg.Offset + sliceStart, piece.Length));
                startWord = endWord;
            }
        }
        return result;
    }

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
    internal void StartDrill(string kind, int index)
    {
        sentence = lines.Count + index;
        focusKind = kind;
        selectedFocus = kind == "对比焦点" ? 3 : null;
        focusPickMode = kind == "对比焦点";
        showAllCues = false;
        Reload();
    }
    int Total => lines.Count + samples.Length;
    (string Text, string Translation) Current => sentence < lines.Count
        ? (lines[sentence].Text, lines[sentence].Translation)
        : samples[sentence - lines.Count];
    JsonNode? analysis;
    int cue;
    readonly List<Button> tokens = new();
    readonly List<Button> prompts = new();
    readonly StackPanel explanation = new();
    readonly StackPanel thoughtBar = new();
    readonly StackPanel focusBanner = new();
    readonly WrapPanel words = new() { HorizontalAlignment = HorizontalAlignment.Center };
    readonly WrapPanel cues = new();
    static void Free(FrameworkElement el)
    {
        if (el.Parent is Panel panel) panel.Children.Remove(el);
        if (el.Parent is ContentControl content) content.Content = null;
    }
    void ClearPage()
    {
        foreach (var el in new FrameworkElement[] { recordingBar, note, trace, time, explanation, words, cues, thoughtBar, focusBanner }) Free(el);
        page.Children.Clear();
        play = null;
    }
    void Step(int amount)
    {
        sentence = (sentence + amount + Total) % Total;
        selectedFocus = null;
        focusPickMode = false;
        showAllCues = false;
        Reload();
    }

    internal void SelectFocusWord(int? index)
    {
        selectedFocus = index;
        if (analysis == null) return;
        LoadFlow(preserveAudio: true);
    }

    void LoadFlow(bool preserveAudio = false)
    {
        int rev = ++flowRevision;
        var cachedReference = preserveAudio ? reference : null;
        ClearPage();
        cue = 0; analysis = null;
        string origin = sentence < lines.Count
            ? (lines.Count > 1 ? $"练习文本（第 {sentence + 1}/{lines.Count} 段 · 偏移 {lines[sentence].SourceOffset}）" : "练习文本")
            : "示例句";
        var preferred = focusKind;
        focusKind = null;

        var focusToggle = Tab(focusPickMode ? "焦点选择中 ✓" : "切换焦点词", focusPickMode, () =>
        {
            focusPickMode = !focusPickMode;
            if (analysis != null) { RenderFocusBanner(); Tell(focusPickMode ? "点击句子中任意单词以切换信息焦点（仅更新教学建议）" : "已恢复点击单词听独立读音"); }
        });
        focusToggle.FontSize = 13; focusToggle.Padding = new Thickness(10, 5, 10, 5);
        focusToggle.ToolTip = "开启后点击任意词即可切换句子信息焦点并查看语意变化";

        page.Children.Add(Split(Text($"{origin}     ·     {sentence + 1:00} / {Total:00}", 14, "Muted"),
            Row(focusToggle, DrillMenu(), Icon("\uE76B", "上一句", () => Step(-1)), Icon("\uE76C", "下一句", () => Step(1))), new Thickness(0, 0, 0, 5)));
        words.Children.Clear(); tokens.Clear(); prompts.Clear(); cues.Children.Clear(); explanation.Children.Clear();
        thoughtBar.Children.Clear(); focusBanner.Children.Clear();
        page.Children.Add(words);
        var zh = Text(Current.Translation, 16, "Muted");
        zh.HorizontalAlignment = HorizontalAlignment.Center; zh.Margin = new Thickness(0, 4, 0, 6);
        page.Children.Add(zh);
        page.Children.Add(thoughtBar);
        page.Children.Add(focusBanner);
        page.Children.Add(rhythm);
        rhythm.Children.Clear();
        page.Children.Add(ShadowControls());
        var legend = Row(Text("▥  实测参考波形     ", 13, "Accent"), Text("∿  实测估算音高（无稳定基频留空）", 13, "Pitch"));
        page.Children.Add(Split(legend, Text("美式宽式音标 · 语流/意群属规则推测", 12, "Muted"), new Thickness(0, 8, 0, 3)));
        if (cachedReference != null)
        {
            trace.Audio = reference = cachedReference;
            trace.InvalidateVisual();
        }
        else
        {
            trace.Audio = null; trace.Fraction = 0; trace.InvalidateVisual(); time.Text = "—";
        }
        page.Children.Add(trace);
        page.Children.Add(tracks);
        play = Btn("▶", TogglePlay, true);
        play.ToolTip = "播放或暂停整句";
        var repeat = Btn("循环");
        repeat.Click += (_, _) => { loop = !loop; repeat.Content = loop ? "循环中" : "循环"; };
        var left = Row(Icon("\uE892", "回到开头", () => { Stop(); Timeline(0); }), play, Icon("\uE71A", "停止", () => { Stop(); Timeline(0); Tell("已停止"); }), time, repeat);
        time.Margin = new Thickness(10, 0, 12, 0);
        RecordControls();
        page.Children.Add(Split(left, recordingBar, new Thickness(0, 10, 0, 4)));
        note.Margin = new Thickness(0, 4, 0, 6);
        page.Children.Add(note);
        page.Children.Add(report);
        page.Children.Add(cues);
        page.Children.Add(Rule());
        page.Children.Add(explanation);

        var targetText = Current.Text;
        var targetLang = Lang;
        var targetFocus = selectedFocus;
        Execute(async ct =>
        {
            Tell("正在分析语流…");
            object payload = targetFocus.HasValue
                ? new { text = targetText, lang = targetLang, focus = targetFocus.Value }
                : new { text = targetText, lang = targetLang };
            var data = await api.Request("/api/flow", payload, ct);
            if (ct.IsCancellationRequested || rev != flowRevision) return;
            analysis = data;
            MakeWords(data["words"]!.AsArray(), data["thoughtGroups"]?.AsArray());
            RenderThoughtGroups(data["thoughtGroups"]?.AsArray());
            RenderFocusBanner();
            BuildRhythm();
            MakeCues(data["cues"]!.AsArray());
            int index = preferred == "对比焦点"
                ? data["cues"]!.AsArray().ToList().FindIndex(c => c!["ruleId"]?.ToString() == "rhythm.contrastive_focus")
                : data["cues"]!.AsArray().ToList().FindIndex(c => c!["kind"]!.ToString() == preferred);
            SelectCue(Math.Max(index, 0));
            if (cachedReference != null)
            {
                Locate();
                Timeline(0);
                Tell(data["focusChanged"]?.GetValue<bool>() == true
                    ? "已切换信息焦点（教学重音建议已更新，语音引擎不自动改重读）"
                    : "已更新语流分析");
            }
            else if (api.Provider == "local") await PrepareClip(ct, rev);
            else Tell("当前为 Azure，点击播放后才会发送文本");
        });
    }

    void RenderThoughtGroups(JsonArray? groups)
    {
        thoughtBar.Children.Clear();
        if (groups == null || groups.Count == 0) return;
        var strip = new WrapPanel { HorizontalAlignment = HorizontalAlignment.Center, Margin = new Thickness(0, 2, 0, 6) };
        strip.Children.Add(Text(groups.Count > 1 ? "意群切分   " : "语调提示   ", 12, "Muted"));
        foreach (var node in groups.OfType<JsonObject>())
        {
            int start = node["start"]!.GetValue<int>();
            int end = node["end"]!.GetValue<int>();
            int idx = node["index"]!.GetValue<int>();
            string tone = node["tone"]?.ToString() ?? "↘";
            string spanText = node["text"]?.ToString() ?? "";
            string reason = node["boundaryReason"]?.ToString() ?? "";
            var pill = Btn($"意群 {idx + 1} · {tone}  {spanText}", () => PlayWordSpan(start, end, rounds: 1));
            pill.FontSize = 12;
            pill.Padding = new Thickness(9, 4, 9, 4);
            pill.SetResourceReference(BackgroundProperty, "Side");
            pill.ToolTip = $"点击试听该意群 · {reason} · 规则推测语调 {tone}";
            strip.Children.Add(pill);
            if (groups.Count > 1)
            {
                var loopBtn = Btn("×2", () => PlayWordSpan(start, end, rounds: 2));
                loopBtn.FontSize = 11; loopBtn.Padding = new Thickness(6, 4, 6, 4);
                loopBtn.ToolTip = $"分段留白循环跟读意群 {idx + 1}";
                strip.Children.Add(loopBtn);
            }
        }
        thoughtBar.Children.Add(strip);
    }

    void RenderFocusBanner()
    {
        focusBanner.Children.Clear();
        if (analysis == null) return;
        bool changed = analysis["focusChanged"]?.GetValue<bool>() == true;
        if (!changed && !focusPickMode) return;
        int fIdx = analysis["focusIndex"]?.GetValue<int>() ?? 0;
        var focusWord = analysis["words"]?[fIdx]?["text"]?.ToString() ?? "";
        var expl = analysis["focusExplanation"]?.ToString() ?? "";
        var stack = new StackPanel();
        var head = new DockPanel();
        if (changed)
        {
            var reset = Btn("恢复默认焦点", () => SelectFocusWord(null));
            reset.FontSize = 12; reset.Padding = new Thickness(8, 3, 8, 3);
            DockPanel.SetDock(reset, Dock.Right);
            head.Children.Add(reset);
        }
        head.Children.Add(Text(changed ? $"对比焦点 · 「{focusWord}」" : $"焦点选择模式 · 当前默认焦点「{focusWord}」（点击句中任意词切换）", 13, "Accent"));
        stack.Children.Add(head);
        var desc = Text(expl, 13, "Ink");
        desc.Margin = new Thickness(0, 4, 0, 3);
        stack.Children.Add(desc);
        stack.Children.Add(Text("注意：本机与云端语音引擎无法按选定焦点自动改变重读词，此处仅更新教学重音建议，请模仿提示自行加重该词。", 12, "Muted"));
        var box = new Border { Child = stack, Padding = new Thickness(12, 8, 12, 8), CornerRadius = new CornerRadius(10), Margin = new Thickness(0, 0, 0, 8) };
        box.SetResourceReference(Border.BackgroundProperty, "Tint");
        focusBanner.Children.Add(box);
    }

    void MakeWords(JsonArray data, JsonArray? groups = null)
    {
        var breakBefore = new HashSet<int>();
        if (groups != null && groups.Count > 1)
            foreach (var g in groups.Skip(1).OfType<JsonObject>())
                breakBefore.Add(g["start"]!.GetValue<int>());

        int i = 0;
        foreach (var item in data)
        {
            int index = i++;
            if (breakBefore.Contains(index))
            {
                var sep = Text("│", 22, "Line");
                sep.Margin = new Thickness(4, 0, 4, 14);
                sep.ToolTip = "意群自然停顿边界（规则推测）";
                words.Children.Add(sep);
            }
            var word = item!["text"]!.ToString();
            var ipa = item["ipa"]!.ToString();
            var block = new StackPanel();
            int end = item["offset"]!.GetValue<int>() + word.Length;
            string punctuation = end < Current.Text.Length && ",.!?;:’”\"".Contains(Current.Text[end]) ? Current.Text[end].ToString() : "";
            var spelling = Text(word + punctuation, data.Count > 12 ? 23 : 30, "Ink", "Georgia");
            spelling.HorizontalAlignment = HorizontalAlignment.Center;
            block.Children.Add(spelling);
            var sound = Text(ipa.Length > 0 ? ipa : "—", 16, "Muted", "Segoe UI");
            sound.Margin = new Thickness(0, 3, 0, 0);
            sound.HorizontalAlignment = HorizontalAlignment.Center;
            block.Children.Add(sound);
            var button = Btn(block, () =>
            {
                if (focusPickMode)
                {
                    SelectFocusWord(index);
                    return;
                }
                var entries = analysis!["cues"]!.AsArray();
                int n = entries.ToList().FindIndex(c => c!["index"]!.GetValue<int>() == index);
                if (n >= 0)
                {
                    if (n >= prompts.Count && !showAllCues) { showAllCues = true; MakeCues(entries); }
                    SelectCue(n);
                }
                Listen(word);
            });
            var ctx = new ContextMenu();
            var setFocusItem = new MenuItem { Header = $"将「{word}」设为信息焦点" };
            setFocusItem.Click += (_, _) => SelectFocusWord(index);
            var listenItem = new MenuItem { Header = $"慢速/单读「{word}」" };
            listenItem.Click += (_, _) => Listen(word);
            ctx.Items.Add(setFocusItem);
            ctx.Items.Add(listenItem);
            if (!string.IsNullOrWhiteSpace(ipa))
            {
                var unitIds = PhonemeCatalog.Default.TokenizeIpa(ipa)
                    .Select(u => PhonemeCatalog.Default.Resolve(u, Lang).Entry)
                    .Where(e => e != null)
                    .DistinctBy(e => e!.Id)
                    .ToList();
                if (unitIds.Count > 0)
                {
                    ctx.Items.Add(new Separator());
                    foreach (var ph in unitIds)
                    {
                        var targetId = ph!.Id;
                        var phItem = new MenuItem { Header = $"音素回练 /{ph.TeachingIpa}/（原理 → 辨音 → 回原句）" };
                        phItem.Click += (_, _) => StartSoundLoop(word, targetId);
                        ctx.Items.Add(phItem);
                    }
                }
            }
            button.ContextMenu = ctx;
            var readings = string.Join(" / ", item["readings"]!.AsArray());
            button.ToolTip = (focusPickMode ? "点击设为信息焦点 · " : "点击单独朗读 · 右键可设焦点 · ") + (readings.Length > 0 ? "词典读音 " + readings : "未收录词");
            button.Padding = new Thickness(8, 4, 8, 5);
            words.Children.Add(button);
            tokens.Add(button);
        }
    }

    void MakeCues(JsonArray data)
    {
        cues.Children.Clear();
        prompts.Clear();
        const int DefaultVisibleCues = 4;
        int visibleCount = showAllCues ? data.Count : Math.Min(data.Count, DefaultVisibleCues);
        for (int n = 0; n < visibleCount; n++)
        {
            var item = data[n]!;
            int index = n;
            var button = Btn($"{n + 1:00}   {item["kind"]}   {item["phrase"]}", () => SelectCue(index));
            button.FontSize = 13;
            button.Padding = new Thickness(11, 7, 11, 7);
            cues.Children.Add(button);
            prompts.Add(button);
        }
        if (data.Count > DefaultVisibleCues)
        {
            var toggle = Btn(showAllCues ? "收起提示" : $"展开其余 {data.Count - DefaultVisibleCues} 条", () =>
            {
                showAllCues = !showAllCues;
                int keepCue = Math.Min(cue, showAllCues ? data.Count - 1 : DefaultVisibleCues - 1);
                MakeCues(data);
                SelectCue(keepCue);
            });
            toggle.FontSize = 13; toggle.Padding = new Thickness(10, 7, 10, 7);
            toggle.SetResourceReference(ForegroundProperty, "Accent");
            cues.Children.Add(toggle);
        }
    }

    internal void SelectCue(int index)
    {
        if (analysis == null) return;
        var allCues = analysis["cues"]!.AsArray();
        if (allCues.Count == 0) return;
        cue = Math.Clamp(index, 0, allCues.Count - 1);
        if (cue >= prompts.Count && !showAllCues)
        {
            showAllCues = true;
            MakeCues(allCues);
        }
        var data = allCues[cue]!;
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
        var left = new StackPanel { Margin = new Thickness(0, 0, 22, 0) };
        var phrase = data["phrase"]!.ToString();
        string category = data["category"]?.ToString() ?? "";
        string ruleId = data["ruleId"]?.ToString() ?? "";
        var metaLine = Text($"{category}   ·   规则推测（可能读法）   ·   {ruleId}", 12, "Muted");
        left.Children.Add(metaLine);
        var sound = Text(data["title"]!.ToString(), 21, "Accent", "Segoe UI");
        sound.MaxWidth = 310;
        left.Children.Add(Row(sound, Icon("\uE767", "单独朗读", () => Listen(phrase)), Btn("听原句片段", PlayFragment)));
        var desc = Text(data["hint"]!.ToString(), 14);
        desc.Margin = new Thickness(0, 5, 0, 0); desc.LineHeight = 23;
        left.Children.Add(desc);
        if (data["reason"]?.ToString() is { Length: > 0 } reason && reason != data["hint"]?.ToString())
        {
            var rBlock = Text("触发条件：" + reason, 13, "Muted");
            rBlock.Margin = new Thickness(0, 5, 0, 0);
            left.Children.Add(rBlock);
        }

        var right = new StackPanel { Margin = new Thickness(22, 0, 0, 0) };
        right.Children.Add(Split(Text("跟读与正反例", 14, "Muted"), Btn("留白跟读 × 3", () => RunFragment(3)), new Thickness(0)));
        var tip = Text(data["tip"]!.ToString(), 14);
        tip.Margin = new Thickness(0, 7, 0, 6); tip.LineHeight = 23;
        right.Children.Add(tip);
        if (data["positiveExample"]?.ToString() is { Length: > 0 } posEx)
            right.Children.Add(Text("正例：" + posEx, 13, "Pitch"));
        if (data["counterExample"]?.ToString() is { Length: > 0 } negEx)
        {
            var exText = Text("反例 / 例外：" + negEx + (data["exception"]?.ToString() is { Length: > 0 } exc ? "  ·  " + exc : ""), 12, "Muted");
            exText.Margin = new Thickness(0, 3, 0, 0); exText.LineHeight = 20;
            right.Children.Add(exText);
        }
        if (analysis["stats"] is JsonObject stats)
        {
            var statNote = Text($"本句命中 {stats["detectedCount"]} 条（规则库 {stats["detectableCatalogCount"]} 项自动提示 + {stats["teachingOnlyCount"]} 项教学认知）", 11, "Muted");
            statNote.Margin = new Thickness(0, 8, 0, 0);
            right.Children.Add(statNote);
        }

        var border = new Border { Child = right, BorderThickness = new Thickness(1, 0, 0, 0) };
        border.SetResourceReference(Border.BorderBrushProperty, "Line");
        explanation.Children.Add(Split(left, border, new Thickness(0, 14, 0, 0), true));
        Locate();
    }

    (double StartFrac, double EndFrac, bool ExactTiming) WordSpanRange(int first, int endExclusive)
    {
        if (reference == null || analysis == null) return (0, 0, false);
        var marks = reference.Marks;
        var wordNodes = analysis["words"]!.AsArray();
        int Position(int n) => Array.FindIndex(marks, m => m.Length >= 2 && m[0] == wordNodes[n]!["offset"]!.GetValue<int>());
        int left = Position(first), right = endExclusive >= wordNodes.Count ? marks.Length : Position(endExclusive);
        if (left >= 0 && right > left)
        {
            var ms = reference.Duration * 1000;
            return (Math.Clamp(marks[left][1] / ms, 0, 1), right == marks.Length ? 1 : Math.Clamp(marks[right][1] / ms, 0, 1), true);
        }
        // Fallback to estimated boundaries if no word marks exist
        if (starts.Length > endExclusive && reference.Duration > 0)
            return (Math.Clamp(starts[first] / reference.Duration, 0, 1), Math.Clamp(starts[endExclusive] / reference.Duration, 0, 1), false);
        return (0, 0, false);
    }

    void Locate()
    {
        trace.Start = trace.End = 0;
        trace.InvalidateVisual();
        if (reference == null || analysis == null) return;
        var allCues = analysis["cues"]!.AsArray();
        if (cue < 0 || cue >= allCues.Count) return;
        var item = allCues[cue]!;
        int first = item["index"]!.GetValue<int>(), next = first + item["count"]!.GetValue<int>();
        var (a, b, exact) = WordSpanRange(first, next);
        if (!exact || b <= a) return;
        trace.Start = a;
        trace.End = b;
    }

    void PlayWordSpan(int first, int endExclusive, int rounds) => Execute(async ct =>
    {
        int rev = flowRevision;
        if (reference == null) await PrepareClip(ct, rev);
        if (rev != flowRevision || ct.IsCancellationRequested) return;
        var (a, b, exact) = WordSpanRange(first, endExclusive);
        if (b <= a) { Tell("无法定位该意群片段，请使用整句播放"); return; }
        trace.Start = a; trace.End = b; trace.InvalidateVisual();
        var clip = reference!;
        int ByteAt(double fraction) => (int)(fraction * clip.Samples.Length) / clip.Format.BlockAlign * clip.Format.BlockAlign;
        var part = clip with { Samples = clip.Samples[ByteAt(a)..ByteAt(b)] };
        string timingTag = exact ? "逐词时间" : "估算边界";
        for (int i = 1; i <= rounds; i++)
        {
            if (rev != flowRevision) return;
            Tell(rounds == 1 ? $"正在播放意群片段（{timingTag}）" : $"意群跟读   {i} / {rounds}（{timingTag}）");
            await player.Play(part, ct);
            if (rounds == 1) break;
            Tell($"轮到你模仿该意群   {i} / {rounds}   ·   不录音");
            await Task.Delay(TimeSpan.FromSeconds(Math.Max(1.3, part.Duration * 1.35)), ct);
        }
        Tell("意群片段播放完成");
    });

    void PlayFragment() => RunFragment(1);
    void RunFragment(int rounds) => Execute(async ct =>
    {
        int rev = flowRevision;
        if (reference == null) await PrepareClip(ct, rev);
        if (rev != flowRevision || ct.IsCancellationRequested) return;
        if (trace.End <= trace.Start) { Tell("此语音没有逐词时间，请使用整句播放"); return; }
        var clip = reference!;
        int ByteAt(double fraction) => (int)(fraction * clip.Samples.Length) / clip.Format.BlockAlign * clip.Format.BlockAlign;
        var part = clip with { Samples = clip.Samples[ByteAt(trace.Start)..ByteAt(trace.End)] };
        int selection = cue;
        for (int i = 1; i <= rounds; i++)
        {
            if (selection != cue || rev != flowRevision) return;
            Tell(rounds == 1 ? "正在播放选中片段" : $"听参考片段   {i} / {rounds}");
            await player.Play(part, ct);
            if (rounds == 1) break;
            Tell($"轮到你跟读   {i} / {rounds}    ·    不录音");
            await Task.Delay(TimeSpan.FromSeconds(Math.Max(1.5, part.Duration * 1.4)), ct);
        }
        Tell("片段播放完成");
    });

    async Task PrepareClip(CancellationToken ct, int expectedRev = -1)
    {
        int rev = expectedRev >= 0 ? expectedRev : flowRevision;
        Tell("正在准备参考音频…");
        var clip = await Fetch(Current.Text, ct);
        ct.ThrowIfCancellationRequested();
        if (rev != flowRevision) return;
        trace.Audio = reference = clip;
        BuildRhythm();
        UpdateTracks();
        Locate();
        Timeline(0);
        Tell("点单词听独立读音，点波形定位。语流、意群与语调为规则推测（可能读法）。");
    }
    void Prepare() => Execute(ct => PrepareClip(ct, flowRevision));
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
            int rev = flowRevision;
            if (reference == null) await PrepareClip(ct, rev);
            if (rev != flowRevision) return;
            play!.Content = "Ⅱ";
            Tell("正在播放整句");
            do
            {
                clock.Start();
                await player.Play(reference!, ct, seek >= .995 ? 0 : seek);
                clock.Stop(); Timeline(0);
                ct.ThrowIfCancellationRequested();
            } while (loop && rev == flowRevision);
            Tell("播放完成");
        });
    }
}
