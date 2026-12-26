using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace TranslateCraft;

internal sealed partial class PronunciationLab
{
    internal sealed record Example(string Word, string Ipa, string Meaning, string Spoken);

    ContrastBank bank = ContrastBank.Default;
    readonly PairQuizState quizState = new();
    string currentGroupId = ContrastBank.Default.Groups[0].Id;
    string currentPairId = ContrastBank.Default.Groups[0].Pairs[0].Id;
    string categoryFilter = "all";
    string pairSearchQuery = "";
    int pairListPage;
    const int PairsPerPage = 12;
    bool alternating;
    TextBlock? abxStatusText;
    readonly Clip?[] dualClips = [null, null];
    readonly JsonNode?[] dualScores = [null, null];
    int dualRecordingSide = -1;
    bool dualCompleted;

    internal ContrastBank Bank => bank;
    internal PairQuizState QuizState => quizState;
    bool quiz => quizState.IsQuiz;
    bool answered => quizState.IsAnswered;
    bool heard => quizState.IsReady || quizState.IsAnswered;
    int chosen { get => quizState.ChosenSlot; set => quizState.ChosenSlot = value; }
    int answer => quizState.AnswerSlot;
    int correct => quizState.Correct;
    int attempts => quizState.Attempts;

    void ClearDual()
    {
        dualClips[0] = dualClips[1] = null;
        dualScores[0] = dualScores[1] = null;
        dualRecordingSide = -1;
        dualCompleted = false;
    }

    internal void InjectDualClipsForTest(Clip? first, Clip? second)
    {
        dualClips[0] = first;
        dualClips[1] = second;
        dualScores[0] = dualScores[1] = null;
        dualRecordingSide = -1;
        dualCompleted = false;
        if (pairs && quizState.Mode == PairMode.DualSpeak) BuildPairs();
    }

    internal static string FormatGroupLabel(ContrastGroup g, int side) =>
        g.Category == "special" ? g.Labels[side] : "/" + g.Labels[side] + "/";

    internal static string FormatGroupContrast(ContrastGroup g) =>
        g.Category == "special" ? $"{g.Labels[0]} · {g.Labels[1]}" : $"/{g.Labels[0]}–{g.Labels[1]}/";

    internal void UseBank(ContrastBank customBank)
    {
        bank = customBank ?? throw new ArgumentNullException(nameof(customBank));
        categoryFilter = "all";
        pairSearchQuery = "";
        pairListPage = 0;
        ClearDual();
        EnsureValidPairSelection();
    }

    IReadOnlyList<ContrastGroup> FilteredGroups
    {
        get
        {
            var matches = PairQuizState.FilterGroups(bank, categoryFilter, pairSearchQuery);
            return matches.Count > 0 ? matches : bank.Groups;
        }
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
            var list = FilteredGroups;
            for (int i = 0; i < list.Count; i++)
                if (list[i].Id == currentGroupId) return i;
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

    internal Example[] CurrentPair
    {
        get
        {
            var p = CurrentPairData;
            var left = p.Words[quizState.CanonicalSide(0)];
            var right = p.Words[quizState.CanonicalSide(1)];
            return [new(left.Text, left.Ipa, left.MeaningZh, left.AudioText), new(right.Text, right.Ipa, right.MeaningZh, right.AudioText)];
        }
    }

    ContrastFrame? CurrentContextFrame =>
        quizState.Mode == PairMode.Context
            ? PairQuizState.PickFrame(CurrentPairData, Lang, quizState.FrameId)
            : null;

    void ChangePair(int gIndex, int pIndex)
    {
        reviewing = false; retry.Clear(); ClearDual();
        var visible = FilteredGroups;
        int gi = ((gIndex % visible.Count) + visible.Count) % visible.Count;
        var g = visible[gi];
        var list = bank.PairsForLocale(g, Lang);
        if (list.Count == 0) list = g.Pairs;
        int pi = ((pIndex % list.Count) + list.Count) % list.Count;
        currentGroupId = g.Id;
        currentPairId = list[pi].Id;
        pairListPage = pi / PairsPerPage;
        alternating = false;
        quizState.ResetToCompare(0);
        Reload();
    }

    internal void SelectPairById(string groupId, string pairId, int preferredSide = 0)
    {
        reviewing = false; retry.Clear(); ClearDual();
        currentGroupId = groupId;
        currentPairId = pairId;
        EnsureValidPairSelection();
        pairListPage = CurrentPairIndex / PairsPerPage;
        alternating = false;
        quizState.ResetToCompare(preferredSide);
        Reload();
    }

    internal void SwitchPairMode(PairMode targetMode)
    {
        if (quizState.Mode == targetMode) return;
        Stop();
        ForgetRecording();
        ClearDual();
        alternating = false;
        reviewing = false; retry.Clear();
        if (targetMode == PairMode.Compare)
        {
            quizState.ResetToCompare(0);
            BuildPairs();
            return;
        }
        if (targetMode == PairMode.DualSpeak)
        {
            quizState.EnterDualSpeak();
            BuildPairs();
            return;
        }
        StartQuestionInMode(targetMode, advancePair: false);
    }

    Button GroupPickerButton(IReadOnlyList<ContrastGroup> visibleGroups, int groupIndex)
    {
        var g = CurrentGroup;
        var button = Btn($"{groupIndex + 1:00} / {visibleGroups.Count:00}  ·  {FormatGroupContrast(g)}  ⌄");
        button.FontSize = 13;
        button.Padding = new Thickness(10, 5, 10, 5);
        button.Click += (_, _) =>
        {
            var menu = new ContextMenu { PlacementTarget = button, Placement = System.Windows.Controls.Primitives.PlacementMode.Bottom, MaxHeight = 400 };
            for (int i = 0; i < visibleGroups.Count; i++)
            {
                var targetGroup = visibleGroups[i];
                int idx = i;
                var frameCount = targetGroup.Pairs.Sum(p => p.Frames?.Length ?? 0);
                var entry = new MenuItem
                {
                    Header = $"{idx + 1:00}. {FormatGroupContrast(targetGroup)}   {targetGroup.TitleZh}  ({targetGroup.Pairs.Length}对{(frameCount > 0 ? $" · {frameCount}句" : "")})",
                    IsChecked = targetGroup.Id == g.Id
                };
                entry.Click += (_, _) => ChangePair(idx, 0);
                menu.Items.Add(entry);
            }
            menu.IsOpen = true;
        };
        return button;
    }

    void BuildPairs()
    {
        ClearPage();
        EnsureValidPairSelection();
        abxStatusText = null;
        var set = CurrentGroup;
        var activePairs = ActiveGroupPairs;
        var visibleGroups = FilteredGroups;
        int groupIndex = CurrentGroupIndex;

        // Top browser bar: category filters + compact search + group switcher
        var filterRow = new WrapPanel { VerticalAlignment = VerticalAlignment.Center };
        var categories = new List<(string Key, string Label)> { ("all", $"全部 {bank.Groups.Count}"), ("vowel", "元音"), ("consonant", "辅音") };
        if (bank.Groups.Any(g => g.Category == "special")) categories.Add(("special", "专项"));
        foreach (var (key, label) in categories)
        {
            var k = key;
            var btn = Tab(label, categoryFilter == k, () =>
            {
                if (categoryFilter == k) return;
                categoryFilter = k;
                ClearDual();
                var nextList = PairQuizState.FilterGroups(bank, categoryFilter, pairSearchQuery);
                if (nextList.Count > 0 && !nextList.Any(x => x.Id == currentGroupId))
                {
                    currentGroupId = nextList[0].Id;
                    currentPairId = (bank.PairsForLocale(nextList[0], Lang).FirstOrDefault() ?? nextList[0].Pairs[0]).Id;
                    pairListPage = 0;
                }
                quizState.ResetToCompare(0);
                Reload();
            });
            btn.FontSize = 13; btn.Padding = new Thickness(10, 5, 10, 5);
            filterRow.Children.Add(btn);
        }
        var searchHost = new Grid { Width = 160, Height = 29, Margin = new Thickness(8, 0, 0, 0) };
        var searchBox = new TextBox
        {
            Text = pairSearchQuery,
            FontSize = 13,
            AcceptsReturn = false,
            TextWrapping = TextWrapping.NoWrap,
            VerticalScrollBarVisibility = ScrollBarVisibility.Disabled,
            VerticalContentAlignment = VerticalAlignment.Center,
            Padding = new Thickness(8, 2, 8, 2),
            ToolTip = "搜索音组、音标或单词（按 Enter 筛选）"
        };
        searchBox.SetResourceReference(BackgroundProperty, "Side");
        var searchHint = Text("搜索音组或单词…", 12, "Muted");
        searchHint.Margin = new Thickness(10, 0, 6, 0);
        searchHint.IsHitTestVisible = false;
        searchHint.Visibility = string.IsNullOrEmpty(pairSearchQuery) ? Visibility.Visible : Visibility.Collapsed;
        searchBox.TextChanged += (_, _) => searchHint.Visibility = searchBox.Text.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
        searchHost.Children.Add(searchBox);
        searchHost.Children.Add(searchHint);
        void ApplySearch()
        {
            var nextQuery = searchBox.Text.Trim();
            if (nextQuery == pairSearchQuery) return;
            pairSearchQuery = nextQuery;
            var matches = PairQuizState.FilterGroups(bank, categoryFilter, pairSearchQuery);
            if (matches.Count == 0)
            {
                Tell($"未找到匹配「{pairSearchQuery}」的音组");
                return;
            }
            ClearDual();
            if (!matches.Any(x => x.Id == currentGroupId))
            {
                currentGroupId = matches[0].Id;
                var hitPair = matches[0].Pairs.FirstOrDefault(p => p.Words.Any(w => w.Text.Contains(pairSearchQuery, StringComparison.OrdinalIgnoreCase)));
                currentPairId = (hitPair ?? matches[0].Pairs[0]).Id;
                pairListPage = CurrentPairIndex / PairsPerPage;
            }
            quizState.ResetToCompare(0);
            Reload();
        }
        searchBox.KeyDown += (_, e) => { if (e.Key == System.Windows.Input.Key.Enter) { e.Handled = true; ApplySearch(); } };
        var searchBtn = Btn("筛选", ApplySearch);
        searchBtn.FontSize = 13; searchBtn.Padding = new Thickness(9, 4, 9, 4);
        filterRow.Children.Add(searchHost);
        filterRow.Children.Add(searchBtn);
        if (!string.IsNullOrEmpty(pairSearchQuery))
        {
            var clearBtn = Btn("清空", () => { pairSearchQuery = ""; ClearDual(); quizState.ResetToCompare(0); Reload(); });
            clearBtn.FontSize = 13; clearBtn.Padding = new Thickness(8, 4, 8, 4);
            filterRow.Children.Add(clearBtn);
        }

        var navRight = Row(
            GroupPickerButton(visibleGroups, groupIndex),
            Icon("\uE76B", "上一组", () => ChangePair(groupIndex - 1, 0)),
            Icon("\uE76C", "下一组", () => ChangePair(groupIndex + 1, 0)));
        page.Children.Add(Split(filterRow, navRight, new Thickness(0, 0, 0, 6)));

        // Heading + mode bar
        var categoryLabel = ContrastBank.CategoryLabelZh(set.Category);
        string modeSubtitle = quizState.Mode switch
        {
            PairMode.Blind => $"     盲听   {correct} / {attempts} 正确",
            PairMode.Abx => $"     ABX 辨音   {correct} / {attempts} 正确",
            PairMode.Context => $"     句中辨音   {correct} / {attempts} 正确",
            PairMode.DualSpeak => "     双词发音挑战（离线自听对照）",
            _ => $"     {set.TitleZh}"
        };
        var name = Row(
            Text(FormatGroupLabel(set, 0), set.Category == "special" ? 26 : 32, "Ink", "Segoe UI"),
            Text("   vs.   ", 19, "Muted", "Georgia"),
            Text(FormatGroupLabel(set, 1), set.Category == "special" ? 26 : 32, "Ink", "Segoe UI"),
            Text(modeSubtitle, 16));
        page.Children.Add(Split(name, Btn("练习记录", ShowHistory), new Thickness(0, 2, 0, 10)));

        // Mode switcher pills
        bool groupHasFrames = activePairs.Any(p => PairQuizState.PickFrame(p, Lang) != null);
        var modeBar = new WrapPanel { Margin = new Thickness(0, 0, 0, 6) };
        void AddModePill(PairMode m, string label, bool enabled = true, string? tip = null)
        {
            var pill = Tab(label, quizState.Mode == m, () => SwitchPairMode(m));
            pill.FontSize = 14; pill.Padding = new Thickness(12, 6, 12, 6);
            pill.IsEnabled = enabled;
            if (tip != null) pill.ToolTip = tip;
            modeBar.Children.Add(pill);
        }
        AddModePill(PairMode.Compare, "对照试听");
        AddModePill(PairMode.Blind, "随机盲听");
        AddModePill(PairMode.Abx, "ABX 辨音", true, "依次听 A、B、X，判断 X 与 A 还是 B 相同");
        AddModePill(PairMode.Context, "句中辨音", groupHasFrames, groupHasFrames ? "听完整英语句子，辨别空槽中的目标词" : "当前音组暂无已审校句框");
        AddModePill(PairMode.DualSpeak, "双词挑战", true, "两词分别录制与本地自听对比，可选单次目标音反馈");
        var metaNote = CurrentPairData.LocaleNoteZh ?? set.LocaleNoteZh;
        var metaBadge = Text($"{categoryLabel} · {activePairs.Count} 对" + (metaNote is { Length: > 0 } ln ? " · " + ln : ""), 12, "Muted");
        page.Children.Add(Split(modeBar, metaBadge, new Thickness(0, 0, 0, 6)));

        if (quizState.Mode == PairMode.DualSpeak)
        {
            BuildDualSpeakSection(set);
        }
        else
        {
            // ABX sequence banner
            if (quizState.Mode == PairMode.Abx)
            {
                var abxPanel = new DockPanel();
                abxStatusText = Text(AbxStatusCaption(), 14, "Accent");
                var basisBadge = Text(api.Provider == "local" ? "基础匹配 · 同源本机合成音（独立统计）" : "基础匹配 · 同源云端合成音（独立统计）", 12, "Muted");
                DockPanel.SetDock(basisBadge, Dock.Right);
                abxPanel.Children.Add(basisBadge);
                abxPanel.Children.Add(abxStatusText);
                var abxCard = new Border { Child = abxPanel, Padding = new Thickness(14, 9, 14, 9), CornerRadius = new CornerRadius(10), Margin = new Thickness(0, 0, 0, 12) };
                abxCard.SetResourceReference(Border.BackgroundProperty, "Tint");
                page.Children.Add(abxCard);
            }

            // Sentence-in-context cloze banner
            if (quizState.Mode == PairMode.Context && CurrentContextFrame is ContrastFrame frame)
            {
                var stack = new StackPanel();
                int canonAns = quizState.CanonicalSide(answer);
                string displaySentence = answered ? PairQuizState.FillSentence(frame, CurrentPairData.Words[canonAns].Text) : frame.Sentence;
                var sentenceBlock = Text(displaySentence, 23, "Ink", "Georgia");
                stack.Children.Add(sentenceBlock);
                var subLine = answered
                    ? Text($"原句释义：{frame.MeaningZh[canonAns]}", 14, "Pitch")
                    : Text("完整听句子，判断空槽处听到的词（两个选项语法和语义均成立）", 13, "Muted");
                subLine.Margin = new Thickness(0, 6, 0, 0);
                stack.Children.Add(subLine);
                var box = new Border { Child = stack, Padding = new Thickness(18, 14, 18, 14), CornerRadius = new CornerRadius(12), BorderThickness = new Thickness(1), Margin = new Thickness(0, 0, 0, 12) };
                box.SetResourceReference(Border.BackgroundProperty, "Side");
                box.SetResourceReference(Border.BorderBrushProperty, "Line");
                page.Children.Add(box);
            }

            // Two choice / compare cards
            page.Children.Add(Split(Card(0), Card(1), new Thickness(0), true));
            if (!quiz) page.Children.Add(tracks);

            // Action row
            if (quiz)
            {
                var controls = Row(
                    Btn(quizState.Mode == PairMode.Context ? "重听原句" : quizState.Mode == PairMode.Abx ? "重播 A·B·X" : "再听一次", Replay),
                    Btn("返回对照", () => SwitchPairMode(PairMode.Compare)));
                if (answered) controls.Children.Add(Btn(reviewing && retry.Count == 0 ? "完成重练" : "下一题", () => StartQuestion(), true));
                page.Children.Add(Split(controls, Text(answered ? "Enter 继续    空格重听" : "按 1 / 2 作答    空格重听", 14, "Muted"), new Thickness(0, 13, 0, 8)));
            }
            else
            {
                RecordControls();
                page.Children.Add(Split(Row(Btn(alternating ? "停止交替" : "交替播放", Alternate), Btn("开始盲听", () => SwitchPairMode(PairMode.Blind), true)), recordingBar, new Thickness(0, 13, 0, 8)));
            }

            note.Margin = new Thickness(0, 4, 0, 14); page.Children.Add(note);
            if (!quiz) page.Children.Add(report);
            Tell(quiz
                ? (answered ? "正确读音 · " + CurrentPair[answer].Word : quizState.Mode == PairMode.Abx ? "准备播放 A → B → X…" : quizState.Mode == PairMode.Context ? "准备播放完整例句…" : "准备盲听…")
                : "点击卡片听单词。音标采用美式教学标注，朗读口音可切换。");
        }

        page.Children.Add(Rule());
        var how = Text("发音要领", 16); how.FontWeight = FontWeights.SemiBold; how.Margin = new Thickness(0, 12, 0, 8);
        page.Children.Add(how);
        Border Hint(string label, string hint, string color)
        {
            var stack = new StackPanel(); stack.Children.Add(Text(label, 18, color, "Segoe UI"));
            var description = Text(hint, 14, "Muted"); description.LineHeight = 22; description.Margin = new Thickness(0, 5, 0, 0);
            stack.Children.Add(description);
            var b = new Border { Child = stack, Padding = new Thickness(14, 0, 0, 0), Margin = new Thickness(0, 0, 22, 0), BorderThickness = new Thickness(3, 0, 0, 0) };
            b.SetResourceReference(Border.BorderBrushProperty, color); return b;
        }
        page.Children.Add(Split(Hint(FormatGroupLabel(set, 0), set.TipsZh[0], "Accent"), Hint(FormatGroupLabel(set, 1), set.TipsZh[1], "Pitch"), new Thickness(0, 0, 0, 12), true));
        page.Children.Add(Rule());

        // Paginated same-group pair pills
        int totalPages = Math.Max(1, (activePairs.Count + PairsPerPage - 1) / PairsPerPage);
        pairListPage = Math.Clamp(pairListPage, 0, totalPages - 1);
        var more = new WrapPanel { Margin = new Thickness(0, 10, 0, 0) };
        more.Children.Add(Text($"同组练习 ({activePairs.Count})     ", 14, "Muted"));
        foreach (var item in activePairs.Skip(pairListPage * PairsPerPage).Take(PairsPerPage))
        {
            var targetPairId = item.Id;
            bool hasFrame = PairQuizState.PickFrame(item, Lang) != null;
            string caption = item.Words[0].Text + "  /  " + item.Words[1].Text + (quizState.Mode == PairMode.Context && hasFrame ? " · 句" : "");
            var b = Tab(caption, targetPairId == currentPairId, () =>
            {
                if (quizState.Mode == PairMode.Context)
                {
                    if (!hasFrame) { Tell("该词对暂无句框，请在对照、盲听、ABX 或双词挑战模式练习"); return; }
                    currentPairId = targetPairId;
                    StartQuestionInMode(PairMode.Context, advancePair: false);
                }
                else if (quizState.Mode == PairMode.DualSpeak)
                {
                    Stop(); ClearDual(); currentPairId = targetPairId; BuildPairs();
                }
                else SelectPairById(set.Id, targetPairId);
            });
            b.FontFamily = new FontFamily("Georgia"); b.FontSize = 15;
            more.Children.Add(b);
        }
        if (totalPages > 1)
        {
            var prev = Btn("‹ 上一页", () => { pairListPage = Math.Max(0, pairListPage - 1); BuildPairs(); });
            prev.IsEnabled = pairListPage > 0; prev.FontSize = 13;
            var next = Btn("下一页 ›", () => { pairListPage = Math.Min(totalPages - 1, pairListPage + 1); BuildPairs(); });
            next.IsEnabled = pairListPage < totalPages - 1; next.FontSize = 13;
            more.Children.Add(prev);
            more.Children.Add(Text($" {pairListPage + 1} / {totalPages} ", 13, "Muted"));
            more.Children.Add(next);
        }
        page.Children.Add(more);
    }

    void BuildDualSpeakSection(ContrastGroup set)
    {
        var notice = new Border { Padding = new Thickness(14, 9, 14, 9), CornerRadius = new CornerRadius(10), Margin = new Thickness(0, 0, 0, 12) };
        notice.SetResourceReference(Border.BackgroundProperty, "Tint");
        notice.Child = Text("两词分开录制与本地自听，可完全离线完成。可选云端评测仅作单次目标音反馈，不能仅凭两个总分推断已稳定区分两个音；未录、静音、取消或网络失败均不计错。", 13, "Ink");
        page.Children.Add(notice);

        page.Children.Add(Split(DualCard(set, 0), DualCard(set, 1), new Thickness(0), true));

        bool bothReady = dualClips[0] is { Quiet: false } && dualClips[1] is { Quiet: false };
        var compareAll = Btn("交替自听对照 (A → B)", DualCompareBoth, bothReady);
        compareAll.IsEnabled = bothReady && !player.Recording;
        var finishBtn = Btn(dualCompleted ? "✓ 已记入今日练习" : "完成本轮双词自听", async () =>
        {
            if (!bothReady || dualCompleted) return;
            dualCompleted = true;
            await Complete(ContrastBank.CanonicalTaskKey(CurrentPairData, "dual-speak"), "shadow", "complete");
            BuildPairs();
            Tell("已记录本轮双词发音自听练习（仅计完成，不判错）");
        });
        finishBtn.IsEnabled = bothReady && !dualCompleted && !player.Recording;
        var clearBtn = Btn("清空录音", () => { Stop(); ClearDual(); BuildPairs(); Tell("已清空内存中的双词录音"); });
        clearBtn.IsEnabled = (dualClips[0] != null || dualClips[1] != null) && !player.Recording;
        var controls = Row(compareAll, finishBtn, clearBtn, Btn("返回对照", () => SwitchPairMode(PairMode.Compare)));
        UIElement rightStatus = player.Recording && dualRecordingSide >= 0 ? Row(level, elapsed) : Text("录音仅暂存内存，切词自动丢弃", 12, "Muted");
        page.Children.Add(Split(controls, rightStatus, new Thickness(0, 12, 0, 6)));

        note.Margin = new Thickness(0, 4, 0, 12);
        page.Children.Add(note);
        if (string.IsNullOrEmpty(note.Text))
            Tell("请分别录制左右两个词，随后点击「交替自听对照」检查自己的发音差异。");
    }

    Border DualCard(ContrastGroup set, int side)
    {
        var example = CurrentPair[side];
        var clip = dualClips[side];
        var score = dualScores[side];
        var accent = side == 0 ? "Accent" : "Pitch";
        var stack = new StackPanel();
        var head = Split(
            Row(Text(example.Word, 28, "Ink", "Georgia"), Text($"   /{example.Ipa}/", 16, "Muted", "Segoe UI")),
            Text(FormatGroupLabel(set, side), 16, accent, "Segoe UI"),
            new Thickness(0, 0, 0, 4));
        stack.Children.Add(head);
        string statusStr = dualRecordingSide == side && player.Recording ? "正在录音…"
            : clip == null ? "尚未录制（不计错）"
            : clip.Quiet ? $"录音过轻 ({clip.Duration:F1} s) · 不计错，请靠近麦克风重录"
            : $"已录制 {clip.Duration:F1} s · 可本地回放对比";
        stack.Children.Add(Text($"{example.Meaning}   ·   {statusStr}", 13, clip is { Quiet: false } ? "Pitch" : "Muted"));

        var actions = new WrapPanel { Margin = new Thickness(0, 12, 0, 0) };
        actions.Children.Add(Btn("▶ 听参考", () => Listen(example.Spoken)));
        bool thisRecording = player.Recording && dualRecordingSide == side;
        var recBtn = Btn(thisRecording ? "结束录音" : (clip == null ? "录音" : "重录"), () => DualRecord(side), thisRecording || clip == null);
        recBtn.IsEnabled = !player.Recording || thisRecording;
        actions.Children.Add(recBtn);
        if (clip != null && !player.Recording)
        {
            actions.Children.Add(Btn("听自己", () => Execute(ct => player.Play(clip, ct))));
            actions.Children.Add(Btn("参考+自己", () => Execute(async ct =>
            {
                Tell("参考 · " + example.Word);
                var refClip = await Fetch(example.Spoken, ct);
                await player.Play(refClip, ct);
                await Task.Delay(300, ct);
                Tell("我的录音 · " + example.Word);
                await player.Play(clip, ct);
                Tell("单侧对比完成");
            })));
            if (!clip.Quiet)
                actions.Children.Add(Btn("目标音评测", () => DualAssess(side)));
        }
        stack.Children.Add(actions);

        if (score != null)
        {
            var summary = FormatDualTargetFeedback(score, set.Contrast[side], Lang);
            var fb = Text(summary, 13, "Accent");
            fb.Margin = new Thickness(0, 10, 0, 0);
            stack.Children.Add(fb);
        }

        var box = new Border
        {
            Child = stack,
            Padding = new Thickness(18, 14, 18, 14),
            CornerRadius = new CornerRadius(12),
            BorderThickness = new Thickness(1),
            Margin = side == 0 ? new Thickness(0, 0, 10, 0) : new Thickness(10, 0, 0, 0)
        };
        box.SetResourceReference(Border.BackgroundProperty, "Side");
        box.SetResourceReference(Border.BorderBrushProperty, clip is { Quiet: false } ? accent : "Line");
        return box;
    }

    static string FormatDualTargetFeedback(JsonNode result, string targetSoundId, string lang)
    {
        var words = result["Words"]?.AsArray().OfType<JsonObject>().ToArray() ?? [];
        var phones = words.SelectMany(w => (w["Phonemes"]?.AsArray() ?? new JsonArray()).OfType<JsonObject>()).ToList();
        var matched = phones.Where(p => PhonemeCatalog.Default.Resolve(p["Phoneme"]?.ToString() ?? "", lang).Entry?.Id == targetSoundId).ToList();
        if (matched.Count > 0)
        {
            var items = matched.Select(p => $"/{p["Phoneme"]}/ {Mark(Accuracy(p))}");
            return "目标音单次反馈：" + string.Join(" · ", items) + "（仅作本次发音参考）";
        }
        var overall = Accuracy(result);
        return $"单次识别准确度：{Mark(overall)}（未单独命中目标音素段，请结合自听判断）";
    }

    void DualRecord(int side)
    {
        if (player.Recording && dualRecordingSide == side) { player.Finish(); return; }
        var example = CurrentPair[side];
        Execute(async ct =>
        {
            dualRecordingSide = side;
            dualScores[side] = null;
            dualCompleted = false;
            Tell($"正在录制 {example.Word} · 再次点击结束，最长 20 秒");
            var pending = player.Capture(ct);
            MeterTick(); meter.Start();
            BuildPairs();
            Clip clip;
            try { clip = await pending; }
            finally
            {
                if (!ct.IsCancellationRequested) meter.Stop();
                dualRecordingSide = -1;
            }
            ct.ThrowIfCancellationRequested();
            dualClips[side] = clip;
            BuildPairs();
            Tell(clip.Quiet
                ? $"{example.Word} 录音音量偏低（不计错），请靠近麦克风重录。"
                : $"已录制 {example.Word} ({clip.Duration:F1} s) · 仅存于内存");
        });
    }

    void DualCompareBoth()
    {
        if (dualClips[0] is not { Quiet: false } clipA || dualClips[1] is not { Quiet: false } clipB)
        {
            Tell("请先完成左右两词的有效录音（未录或静音不计错）");
            return;
        }
        var ex = CurrentPair;
        Execute(async ct =>
        {
            var refA = await Fetch(ex[0].Spoken, ct);
            var refB = await Fetch(ex[1].Spoken, ct);
            Tell($"参考 A · {ex[0].Word}");
            await player.Play(refA, ct);
            await Task.Delay(250, ct);
            Tell($"我的 A · {ex[0].Word}");
            await player.Play(clipA, ct);
            await Task.Delay(450, ct);
            Tell($"参考 B · {ex[1].Word}");
            await player.Play(refB, ct);
            await Task.Delay(250, ct);
            Tell($"我的 B · {ex[1].Word}");
            await player.Play(clipB, ct);
            Tell("双词交替自听对比完成 · 仔细辨听两词目标音差异");
        });
    }

    void DualAssess(int side)
    {
        var clip = dualClips[side];
        if (clip == null || clip.Quiet || assessing) { Tell("请先录制清晰音频后再请求目标音评测（未录或静音不计错）"); return; }
        var example = CurrentPair[side];
        var lang = Lang;
        Stop();
        if (MessageBox.Show(Window.GetWindow(this),
            $"将「{example.Word}」本次 {clip.Duration:F1} 秒录音发送至 Microsoft Azure Speech（{lang}），仅用于单次目标音反馈，会消耗你的语音服务额度。\n\n注意：两词各自评分不能直接等价于区分能力。\n是否继续发送？",
            "双词挑战 · 目标音评测", MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) != MessageBoxResult.Yes
            || dualClips[side] != clip || !IsVisible) return;
        Execute(async ct =>
        {
            assessing = true;
            Tell($"正在获取「{example.Word}」目标音反馈…");
            try
            {
                var result = await api.Request("/api/speech/assess", new { text = example.Spoken, lang, pcm = clip.Samples, consent = true }, ct);
                ct.ThrowIfCancellationRequested();
                if (dualClips[side] == clip)
                {
                    dualScores[side] = result;
                    SaveTake(example.Spoken, lang, result);
                    BuildPairs();
                    Tell($"已更新「{example.Word}」单次目标音反馈");
                }
            }
            catch (OperationCanceledException) { Tell("已取消评测（不计错）"); }
            catch (Exception ex) { Tell($"云端评测暂不可用（不计错，仍可本地自听）：{ex.Message}"); }
            finally { assessing = false; }
        });
    }

    string AbxStatusCaption() => quizState.AbxStep switch
    {
        0 => "正在播放   [A]   →   B   →   X",
        1 => "正在播放   A   →   [B]   →   X",
        2 => "正在播放   A   →   B   →   [X]（请判断 X 与 A 还是 B 相同）",
        _ => answered ? $"本轮完成 · X 对应 {(answer == 0 ? "A" : "B")} ({CurrentPair[answer].Word})"
            : heard ? "听完 A · B · X — 请选择 X 与哪一侧相同" : "即将依次播放 A → B → X"
    };

    Button Card(int i)
    {
        var example = CurrentPair[i];
        var pairData = CurrentPairData;
        var set = CurrentGroup;
        int canonical = quizState.CanonicalSide(i);
        var grid = new Grid { Height = quizState.Mode == PairMode.Context ? 152 : 187 };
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
                var letter = Text(set.Labels[canonical], set.Category == "special" ? 42 : 88, accent, "Georgia");
                letter.HorizontalAlignment = HorizontalAlignment.Right; letter.VerticalAlignment = VerticalAlignment.Bottom;
                letter.Opacity = .22; letter.Margin = new Thickness(0, 0, 26, 12);
                grid.Children.Add(letter);
            }
        }
        var lex = new StackPanel { Margin = new Thickness(26, quizState.Mode == PairMode.Context ? 16 : 22, 10, 0) };
        string slotBadge = i == 0 ? "A" : "B";
        lex.Children.Add(Text(quizState.Mode == PairMode.Abx ? $"{slotBadge}   {example.Word}" : example.Word, example.Word.Length > 10 ? 27 : 33, "Ink", "Georgia"));
        string detailLine = quiz && !answered
            ? (quizState.Mode == PairMode.Abx ? "ABX 辨音中 · 作答后显示音标与释义" : quizState.Mode == PairMode.Context ? "句中辨音中 · 作答后显示音标与释义" : "盲听中 · 作答后显示音标与释义")
            : $"/{example.Ipa}/    {example.Meaning}";
        lex.Children.Add(Text(detailLine, quiz && !answered ? 13 : 16, quiz && !answered ? "Muted" : "Ink"));
        string actionLabel = quiz
            ? (answered ? (answer == i ? "✓ 正确答案" : chosen == i ? "× 你的选择" : "") : quizState.Mode == PairMode.Abx ? $"X 与 {slotBadge} 相同" : "选择 " + slotBadge)
            : "▶  听发音";
        var action = Text(actionLabel, 14, accent);
        action.Margin = new Thickness(0, quizState.Mode == PairMode.Context ? 14 : 22, 0, 0);
        lex.Children.Add(action);
        grid.Children.Add(lex);
        var button = Btn(grid, () => Pick(i));
        button.Padding = new Thickness(0); button.HorizontalContentAlignment = HorizontalAlignment.Stretch;
        button.Margin = i == 0 ? new Thickness(0, 0, 10, 0) : new Thickness(10, 0, 0, 0);
        button.SizeChanged += (_, _) => grid.Clip = new RectangleGeometry(new Rect(grid.RenderSize), 14, 14);
        return button;
    }

    void Pick(int index)
    {
        if (quizState.Mode == PairMode.DualSpeak) { Listen(CurrentPair[index].Spoken); return; }
        if (!quiz || answered)
        {
            if (!quiz && chosen != index) { chosen = index; ForgetRecording(); RecordControls(); }
            Listen(CurrentPair[index].Spoken); return;
        }
        if (!quizState.TryGrade(index, out int canonicalAnswer, out int canonicalChoice, out bool isCorrect))
        {
            Tell("请先听完本题发音");
            return;
        }
        Stop();
        var pairData = CurrentPairData;
        var set = CurrentGroup;
        string modeKey = PairQuizState.ModeKey(quizState.Mode);
        string message = isCorrect ? "答对了" : "听到的是 " + CurrentPair[answer].Word + "，你选了 " + CurrentPair[index].Word;
        history.Append(new PairAttempt(
            DateTimeOffset.Now,
            pairData.Words[0].Text,
            pairData.Words[1].Text,
            canonicalAnswer,
            canonicalChoice,
            PairId: pairData.Id,
            GroupId: set.Id,
            Mode: modeKey,
            Lang: Lang,
            FrameId: quizState.FrameId,
            Swapped: quizState.Swapped ? true : null,
            AudioBasis: quizState.AudioBasis));
        _ = Complete(ContrastBank.CanonicalTaskKey(pairData, modeKey, quizState.FrameId), "listening", isCorrect ? "known" : "retry");
        BuildPairs(); Tell(message + (history.Error == null ? "" : "  ·  " + history.Error));
    }

    void StartQuestion() => StartQuestionInMode(quiz ? quizState.Mode : PairMode.Blind, advancePair: quiz);

    void StartQuestionInMode(PairMode mode, bool advancePair)
    {
        Stop(); ForgetRecording(); ClearDual(); alternating = false;
        string? preferredFrameId = null;
        if (reviewing)
        {
            if (!retry.TryDequeue(out var next))
            {
                SelectPairById(currentGroupId, currentPairId);
                Tell($"本轮重练完成，还有 {Mistakes().Count} 题可以重练。");
                return;
            }
            currentGroupId = next.GroupId;
            currentPairId = next.PairId;
            mode = PairQuizState.ParseMode(next.Mode);
            if (mode is PairMode.Compare or PairMode.DualSpeak) mode = PairMode.Blind;
            preferredFrameId = next.FrameId;
        }
        else
        {
            var active = ActiveGroupPairs;
            if (mode == PairMode.Context)
            {
                var withFrames = active.Where(p => PairQuizState.PickFrame(p, Lang) != null).ToArray();
                if (withFrames.Length == 0)
                {
                    Tell("当前音组暂无已审校的句中辨音例句");
                    quizState.ResetToCompare(0);
                    BuildPairs();
                    return;
                }
                int idx = Array.FindIndex(withFrames, p => p.Id == currentPairId);
                currentPairId = idx < 0 ? withFrames[0].Id : withFrames[(idx + (advancePair ? 1 : 0)) % withFrames.Length].Id;
            }
            else if (advancePair)
            {
                int nextIndex = (CurrentPairIndex + 1) % active.Count;
                currentPairId = active[nextIndex].Id;
            }
        }
        pairListPage = CurrentPairIndex / PairsPerPage;
        string? frameId = mode == PairMode.Context ? PairQuizState.PickFrame(CurrentPairData, Lang, preferredFrameId)?.Id : null;
        if (mode == PairMode.Context && frameId == null)
        {
            Tell("当前词对暂无适用当前口音的句框");
            quizState.ResetToCompare(0);
            BuildPairs();
            return;
        }
        string? audioBasis = mode == PairMode.Abx ? "same-tts-basic" : null;
        quizState.StartQuestion(mode, Random.Shared.Next(2) == 1, Random.Shared.Next(2), frameId, audioBasis);
        BuildPairs();
        Replay();
    }

    void Replay() => Execute(async ct =>
    {
        int session = quizState.BeginPlayback();
        if (quizState.Mode == PairMode.Abx)
        {
            var wordA = CurrentPair[0].Spoken;
            var wordB = CurrentPair[1].Spoken;
            Tell("正在准备 ABX 音频…");
            var clipA = await Fetch(wordA, ct);
            var clipB = await Fetch(wordB, ct);
            var clipX = answer == 0 ? clipA : clipB;
            if (session != quizState.SessionId || ct.IsCancellationRequested) return;

            if (quizState.SetAbxStep(session, 0)) { if (abxStatusText != null) abxStatusText.Text = AbxStatusCaption(); Tell("正在播放 A…"); }
            await player.Play(clipA, ct);
            await Task.Delay(320, ct);
            if (session != quizState.SessionId || ct.IsCancellationRequested) return;

            if (quizState.SetAbxStep(session, 1)) { if (abxStatusText != null) abxStatusText.Text = AbxStatusCaption(); Tell("正在播放 B…"); }
            await player.Play(clipB, ct);
            await Task.Delay(420, ct);
            if (session != quizState.SessionId || ct.IsCancellationRequested) return;

            if (quizState.SetAbxStep(session, 2)) { if (abxStatusText != null) abxStatusText.Text = AbxStatusCaption(); Tell("正在播放 X…"); }
            await player.Play(clipX, ct);
            ct.ThrowIfCancellationRequested();
            if (quizState.MarkHeard(session))
            {
                if (abxStatusText != null) abxStatusText.Text = AbxStatusCaption();
                Tell("X 与 A 还是 B 相同？按 1 / 2 作答");
            }
            return;
        }
        if (quizState.Mode == PairMode.Context && CurrentContextFrame is ContrastFrame frame)
        {
            var spokenSentence = PairQuizState.FillSentence(frame, CurrentPair[answer].Word);
            Tell("正在准备完整例句…");
            var sample = await Fetch(spokenSentence, ct);
            if (session != quizState.SessionId || ct.IsCancellationRequested) return;
            Tell("请听完整例句…");
            await player.Play(sample, ct);
            ct.ThrowIfCancellationRequested();
            if (quizState.MarkHeard(session))
                Tell("空槽处听到了哪一个词？按 1 / 2 作答");
            return;
        }
        Tell("正在准备盲听…");
        var single = await Fetch(CurrentPair[answer].Spoken, ct);
        if (session != quizState.SessionId || ct.IsCancellationRequested) return;
        Tell("请听发音…");
        await player.Play(single, ct);
        ct.ThrowIfCancellationRequested();
        if (quizState.MarkHeard(session))
            Tell("你听到了哪一个词？");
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
                    var ex = CurrentPair[step % 2];
                    Tell($"交替播放   {step + 1} / 4   ·   {ex.Word}");
                    await player.Play(await Fetch(ex.Spoken, ct), ct);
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
