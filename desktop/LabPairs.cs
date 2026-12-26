using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace TranslateCraft;

internal sealed partial class PronunciationLab
{
    internal sealed record Example(string Word, string Ipa, string Meaning);

    ContrastBank bank = ContrastBank.Default;
    string currentGroupId = ContrastBank.Default.Groups[0].Id;
    string currentPairId = ContrastBank.Default.Groups[0].Pairs[0].Id;
    int chosen, answer, correct, attempts;
    bool quiz, answered, heard, alternating, swapped;

    internal ContrastBank Bank => bank;

    internal void UseBank(ContrastBank customBank)
    {
        bank = customBank ?? throw new ArgumentNullException(nameof(customBank));
        EnsureValidPairSelection();
    }

    void EnsureValidPairSelection()
    {
        var g = bank.FindGroup(currentGroupId) ?? bank.Groups[0];
        currentGroupId = g.Id;
        var localePairs = bank.PairsForLocale(g, Lang);
        var active = localePairs.Count > 0 ? localePairs : g.Pairs;
        if (!active.Any(p => p.Id == currentPairId))
            currentPairId = active[0].Id;
    }

    internal ContrastGroup CurrentGroup
    {
        get
        {
            EnsureValidPairSelection();
            return bank.FindGroup(currentGroupId)!;
        }
    }

    internal ContrastPair CurrentPairData
    {
        get
        {
            var g = CurrentGroup;
            var found = g.Pairs.FirstOrDefault(p => p.Id == currentPairId);
            if (found != null) return found;
            currentPairId = g.Pairs[0].Id;
            return g.Pairs[0];
        }
    }

    internal IReadOnlyList<ContrastPair> ActiveGroupPairs
    {
        get
        {
            var g = CurrentGroup;
            var localePairs = bank.PairsForLocale(g, Lang);
            return localePairs.Count > 0 ? localePairs : g.Pairs;
        }
    }

    int CurrentGroupIndex
    {
        get
        {
            var g = CurrentGroup;
            for (int i = 0; i < bank.Groups.Count; i++)
                if (bank.Groups[i].Id == g.Id) return i;
            return 0;
        }
    }

    int CurrentPairIndex
    {
        get
        {
            var list = ActiveGroupPairs;
            for (int i = 0; i < list.Count; i++)
                if (list[i].Id == currentPairId) return i;
            return 0;
        }
    }

    // Visual slots (0 = left card, 1 = right card). Respects quiz left/right swap.
    int CanonicalSide(int visualSlot) => swapped ? 1 - visualSlot : visualSlot;
    int VisualSlot(int canonicalSide) => swapped ? 1 - canonicalSide : canonicalSide;

    internal Example[] CurrentPair
    {
        get
        {
            var p = CurrentPairData;
            var left = p.Words[CanonicalSide(0)];
            var right = p.Words[CanonicalSide(1)];
            return [new(left.Text, left.Ipa, left.MeaningZh), new(right.Text, right.Ipa, right.MeaningZh)];
        }
    }

    void ChangePair(int gIndex, int pIndex)
    {
        reviewing = false; retry.Clear();
        int gi = ((gIndex % bank.Groups.Count) + bank.Groups.Count) % bank.Groups.Count;
        var g = bank.Groups[gi];
        var list = bank.PairsForLocale(g, Lang);
        if (list.Count == 0) list = g.Pairs;
        int pi = ((pIndex % list.Count) + list.Count) % list.Count;
        currentGroupId = g.Id;
        currentPairId = list[pi].Id;
        chosen = 0; quiz = false; answered = false; alternating = false; swapped = false;
        Reload();
    }

    void SelectPairById(string groupId, string pairId)
    {
        reviewing = false; retry.Clear();
        currentGroupId = groupId;
        currentPairId = pairId;
        EnsureValidPairSelection();
        chosen = 0; quiz = false; answered = false; alternating = false; swapped = false;
        Reload();
    }

    void BuildPairs()
    {
        ClearPage();
        EnsureValidPairSelection();
        var set = CurrentGroup;
        var activePairs = ActiveGroupPairs;
        int groupIndex = CurrentGroupIndex;
        var categoryLabel = ContrastBank.CategoryLabelZh(set.Category);
        var heading = Row(Text("最小对立词", 15), Text($"     ·     {categoryLabel}    {groupIndex + 1:00} / {bank.Groups.Count:00}", 14, "Muted"));
        page.Children.Add(Split(heading, Row(Icon("\uE76B", "上一组", () => ChangePair(groupIndex - 1, 0)), Icon("\uE76C", "下一组", () => ChangePair(groupIndex + 1, 0))), new Thickness(0, 0, 0, 6)));
        var name = Row(Text($"/{set.Labels[0]}/", 34, "Ink", "Segoe UI"), Text("   vs.   ", 20, "Muted", "Georgia"), Text($"/{set.Labels[1]}/", 34, "Ink", "Segoe UI"),
            Text(quiz ? $"     盲听   {correct} / {attempts} 正确" : "     听出两个音的差别", 17));
        page.Children.Add(Split(name, Btn("练习记录", ShowHistory), new Thickness(0, 0, 0, 18)));
        page.Children.Add(Split(Card(0), Card(1), new Thickness(0), true));
        if (!quiz) page.Children.Add(tracks);
        if (quiz)
        {
            var controls = Row(Btn("再听一次", Replay), Btn("结束盲听", () => SelectPairById(set.Id, currentPairId)));
            if (answered) controls.Children.Add(Btn(reviewing && retry.Count == 0 ? "完成重练" : "下一题", StartQuestion, true));
            page.Children.Add(Split(controls, Text(answered ? "Enter 继续    空格重听" : "按 1 / 2 作答    空格重听", 14, "Muted"), new Thickness(0, 13, 0, 8)));
        }
        else
        {
            RecordControls();
            page.Children.Add(Split(Row(Btn(alternating ? "停止交替" : "交替播放", Alternate), Btn("开始盲听", StartQuestion, true)), recordingBar, new Thickness(0, 13, 0, 8)));
        }
        note.Margin = new Thickness(0, 4, 0, 16); page.Children.Add(note);
        if (!quiz) page.Children.Add(report);
        Tell(quiz ? (answered ? "正确读音 · " + CurrentPair[answer].Word : "准备盲听…") : "点击卡片听单词。音标采用美式教学标注，朗读口音可切换。");
        page.Children.Add(Rule());
        var how = Text("发音要领", 17); how.FontWeight = FontWeights.SemiBold; how.Margin = new Thickness(0, 19, 0, 14);
        page.Children.Add(how);
        Border Hint(string ipa, string hint, string color)
        {
            var stack = new StackPanel(); stack.Children.Add(Text("/" + ipa + "/", 20, color, "Segoe UI"));
            var description = Text(hint, 15, "Muted"); description.LineHeight = 25; description.Margin = new Thickness(0, 7, 0, 0);
            stack.Children.Add(description);
            var b = new Border { Child = stack, Padding = new Thickness(15, 0, 0, 0), Margin = new Thickness(0, 0, 22, 0), BorderThickness = new Thickness(3, 0, 0, 0) };
            b.SetResourceReference(Border.BorderBrushProperty, color); return b;
        }
        page.Children.Add(Split(Hint(set.Labels[0], set.TipsZh[0], "Accent"), Hint(set.Labels[1], set.TipsZh[1], "Pitch"), new Thickness(0, 0, 0, 20), true));
        page.Children.Add(Rule());
        var more = new WrapPanel { Margin = new Thickness(0, 12, 0, 0) };
        more.Children.Add(Text("同组练习     "));
        foreach (var item in activePairs)
        {
            var targetPairId = item.Id;
            var b = Tab(item.Words[0].Text + "  /  " + item.Words[1].Text, targetPairId == currentPairId, () => SelectPairById(set.Id, targetPairId));
            b.FontFamily = new FontFamily("Georgia"); b.FontSize = 17;
            more.Children.Add(b);
        }
        page.Children.Add(more);
    }

    Button Card(int i)
    {
        var example = CurrentPair[i];
        var pairData = CurrentPairData;
        var set = CurrentGroup;
        int canonical = CanonicalSide(i);
        var grid = new Grid { Height = 187 };
        var accent = i == 0 ? "Accent" : "Pitch";
        if (pairData.Id == "pair-ship-sheep" && (!quiz || answered))
        {
            string asset = example.Word.ToLowerInvariant() + "-" + (((App)Application.Current).Dark ? "night" : "day");
            grid.Background = new ImageBrush(new BitmapImage(new Uri("pack://application:,,,/Assets/" + asset + ".png"))) { Stretch = Stretch.Fill };
        }
        else
        {
            grid.SetResourceReference(Panel.BackgroundProperty, "Tint");
            if (!quiz || answered)
            {
                var letter = Text(set.Labels[canonical], 88, accent, "Georgia");
                letter.HorizontalAlignment = HorizontalAlignment.Right; letter.Opacity = .25; letter.Margin = new Thickness(0, 0, 34, 0);
                grid.Children.Add(letter);
            }
        }
        var lex = new StackPanel { Margin = new Thickness(26, 22, 10, 0) };
        lex.Children.Add(Text(example.Word, 35, "Ink", "Georgia"));
        lex.Children.Add(Text(quiz && !answered ? "盲听中 · 作答后显示音标与释义" : $"/{example.Ipa}/    {example.Meaning}", quiz && !answered ? 14 : 17, quiz && !answered ? "Muted" : "Ink"));
        var action = Text(quiz ? (answered ? (answer == i ? "✓ 正确答案" : chosen == i ? "× 你的选择" : "") : "选择 " + (i == 0 ? "A" : "B")) : "▶  听发音", 14, accent);
        action.Margin = new Thickness(0, 22, 0, 0); lex.Children.Add(action);
        grid.Children.Add(lex);
        var button = Btn(grid, () => Pick(i));
        button.Padding = new Thickness(0); button.HorizontalContentAlignment = HorizontalAlignment.Stretch;
        button.Margin = i == 0 ? new Thickness(0, 0, 10, 0) : new Thickness(10, 0, 0, 0);
        button.SizeChanged += (_, _) => grid.Clip = new RectangleGeometry(new Rect(grid.RenderSize), 14, 14);
        return button;
    }

    void Pick(int index)
    {
        if (!quiz || answered)
        {
            if (!quiz && chosen != index) { chosen = index; ForgetRecording(); RecordControls(); }
            Listen(CurrentPair[index].Word); return;
        }
        if (!heard) { Tell("请先听完本题发音"); return; }
        Stop();
        chosen = index; answered = true; attempts++;
        if (index == answer) correct++;
        var pairData = CurrentPairData;
        var set = CurrentGroup;
        int canonicalAnswer = CanonicalSide(answer);
        int canonicalChoice = CanonicalSide(index);
        string message = index == answer ? "答对了" : "听到的是 " + CurrentPair[answer].Word + "，你选了 " + CurrentPair[index].Word;
        history.Append(new PairAttempt(
            DateTimeOffset.Now,
            pairData.Words[0].Text,
            pairData.Words[1].Text,
            canonicalAnswer,
            canonicalChoice,
            PairId: pairData.Id,
            GroupId: set.Id,
            Mode: "blind",
            Lang: Lang,
            Swapped: swapped ? true : null));
        _ = Complete(ContrastBank.CanonicalTaskKey(pairData, "blind"), "listening", index == answer ? "known" : "retry");
        BuildPairs(); Tell(message + (history.Error == null ? "" : "  ·  " + history.Error));
    }

    void StartQuestion()
    {
        Stop(); ForgetRecording(); alternating = false;
        if (reviewing)
        {
            if (!retry.TryDequeue(out var next))
            {
                SelectPairById(currentGroupId, currentPairId);
                Tell($"本轮重练完成，还有 {Mistakes().Count} 对词可以重练。");
                return;
            }
            currentGroupId = next.GroupId;
            currentPairId = next.PairId;
        }
        else if (quiz)
        {
            var active = ActiveGroupPairs;
            int nextIndex = (CurrentPairIndex + 1) % active.Count;
            currentPairId = active[nextIndex].Id;
        }
        quiz = true; answered = heard = false;
        swapped = Random.Shared.Next(2) == 1;
        answer = Random.Shared.Next(2);
        BuildPairs(); Replay();
    }

    void Replay() => Execute(async ct =>
    {
        Tell("正在准备盲听…");
        var sample = await Fetch(CurrentPair[answer].Word, ct);
        Tell("请听发音…");
        await player.Play(sample, ct);
        ct.ThrowIfCancellationRequested();
        if (!answered) { heard = true; Tell("你听到了哪一个词？"); }
    });

    void Alternate()
    {
        if (alternating) { Stop(); alternating = false; BuildPairs(); return; }
        Execute(async ct =>
        {
            alternating = true; BuildPairs();
            try
            {
                for (int step = 0; step < 4; step++)
                {
                    var word = CurrentPair[step % 2].Word;
                    Tell($"交替播放   {step + 1} / 4   ·   {word}");
                    await player.Play(await Fetch(word, ct), ct);
                    await Task.Delay(400, ct);
                }
            }
            finally
            {
                if (!ct.IsCancellationRequested) { alternating = false; BuildPairs(); }
            }
        });
    }
}
