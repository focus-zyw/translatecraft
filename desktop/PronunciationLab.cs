using System.IO;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Threading;

namespace TranslateCraft;

public partial class Shell
{
    enum ShellView { Home, Library, Today, Lab }
    ShellView currentView = ShellView.Home;
    PronunciationLab? lab;
    internal void StopLab() => lab?.Stop();
    internal void RefreshLab() => lab?.Refresh();
    int savedCaret, savedSelStart, savedSelLen;
    bool savedSourceEditor;

    void SwitchView(ShellView target)
    {
        if (hud) return;
        if (currentView == ShellView.Lab && target != ShellView.Lab) lab?.Leave();
        if (currentView == ShellView.Library && target != ShellView.Library) LeaveLibrary();
        if (currentView == ShellView.Today && target != ShellView.Today) LeaveToday();
        currentView = target;
        Page.Visibility = Header.Visibility = target == ShellView.Home ? Visibility.Visible : Visibility.Collapsed;
        LabHost.Visibility = target == ShellView.Lab ? Visibility.Visible : Visibility.Collapsed;
        LibraryHost.Visibility = target == ShellView.Library ? Visibility.Visible : Visibility.Collapsed;
        TodayHost.Visibility = target == ShellView.Today ? Visibility.Visible : Visibility.Collapsed;
        string activeTag = target switch
        {
            ShellView.Library => "library",
            ShellView.Today => "today",
            ShellView.Lab => "lab",
            _ => "home"
        };
        foreach (var button in Nav.Children.OfType<Button>())
        {
            if ((string)button.Tag == activeTag)
            {
                button.SetResourceReference(BackgroundProperty, "Accent");
                button.SetResourceReference(ForegroundProperty, "Paper");
            }
            else
            {
                button.ClearValue(BackgroundProperty);
                button.ClearValue(ForegroundProperty);
            }
        }
    }

    Border ViewHeader(string section, string subTitle, params UIElement[] actions)
    {
        var bar = new DockPanel { LastChildFill = false };
        var left = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
        var rootCrumb = new TextBlock { Text = section + "    ›", VerticalAlignment = VerticalAlignment.Center };
        rootCrumb.SetResourceReference(ForegroundProperty, "Muted");
        var pageCrumb = new TextBlock
        {
            Text = subTitle,
            Margin = new Thickness(15, 0, 0, 0),
            FontWeight = FontWeights.SemiBold,
            VerticalAlignment = VerticalAlignment.Center
        };
        pageCrumb.SetResourceReference(ForegroundProperty, "Ink");
        left.Children.Add(rootCrumb);
        left.Children.Add(pageCrumb);
        bar.Children.Add(left);
        var right = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
        foreach (var el in actions) right.Children.Add(el);
        DockPanel.SetDock(right, Dock.Right);
        bar.Children.Add(right);
        var border = new Border { BorderThickness = new Thickness(0, 0, 0, 1), Padding = new Thickness(30, 10, 30, 10), Child = bar };
        border.SetResourceReference(Border.BorderBrushProperty, "Line");
        return border;
    }

    void ShowLab(bool open, string? lesson = null, int? materialId = null, string? materialKind = null, int? materialVersion = null)
    {
        if (hud) return;
        if (open)
        {
            if (currentView == ShellView.Lab && lesson == null) return;
            if (!Api.Ready) { Report("请等待本机服务连接后再试"); return; }
            if (currentView == ShellView.Home)
            {
                var editor = EnglishSource ? Source : Target;
                savedSourceEditor = EnglishSource;
                savedCaret = editor.CaretIndex;
                savedSelStart = editor.SelectionStart;
                savedSelLen = editor.SelectionLength;
            }
            var text = SelectedEnglish.Length > 0 ? SelectedEnglish : English;
            lab ??= new PronunciationLab(Api, Report);
            LabHost.Content = lab;
            SwitchView(ShellView.Lab);
            lab.Enter(lesson ?? text, lesson == null && SelectedEnglish.Length == 0 ? Chinese : "",
                materialId, materialKind, materialVersion, savedCaret, savedSelStart, savedSelLen);
        }
        else
        {
            bool wasLab = currentView == ShellView.Lab;
            SwitchView(ShellView.Home);
            if (wasLab)
            {
                var editor = savedSourceEditor ? Source : Target;
                if (savedSelStart >= 0 && savedSelStart + savedSelLen <= editor.Text.Length)
                    editor.Select(savedSelStart, savedSelLen);
            }
        }
    }
}

internal sealed partial class PronunciationLab : UserControl
{
    readonly Service api;
    readonly Action<string> status;
    readonly LabAudio player = new();
    readonly Dictionary<(string, string, string, double), Clip> cache = new();
    readonly DispatcherTimer clock = new() { Interval = TimeSpan.FromMilliseconds(40) };
    readonly StackPanel page = new();
    readonly ScrollViewer scroll;
    readonly SoundTrace trace = new() { Height = 143 };
    readonly TextBlock time = Text("", 13, "Muted");
    readonly TextBlock note = Text("", 13, "Muted");
    readonly TextBlock title = Text("", 14);
    readonly StackPanel recordingBar = Row();
    readonly StackPanel tabs = Row();
    readonly StackPanel originHost = new();
    OriginSession? originSession;
    int? currentMaterialId, currentMaterialVersion;
    string? currentMaterialKind;
    int currentCaret, currentSelStart, currentSelLen;
    int language, speed = 1;
    CancellationTokenSource? operation;
    Clip? recording, reference;
    bool pairs, loop;
    double seek;
    Button? play;
    string Lang => language == 1 ? "en-GB" : "en-US";
    double Rate => speed switch { 0 => .75, 2 => 1.25, _ => 1 };
    Button Options(string[] labels, int selected, Action<int> apply)
    {
        var button = Btn(labels[selected] + "   ⌄");
        var menu = new ContextMenu { PlacementTarget = button, Placement = System.Windows.Controls.Primitives.PlacementMode.Bottom };
        for (int i = 0; i < labels.Length; i++)
        {
            int n = i;
            var entry = new MenuItem { Header = labels[i] };
            entry.Click += (_, _) => { button.Content = labels[n] + "   ⌄"; apply(n); ChangeVoice(); };
            menu.Items.Add(entry);
        }
        button.Click += (_, _) => menu.IsOpen = true;
        return button;
    }
    internal PronunciationLab(Service service, Action<string> report)
    {
        api = service; status = report;
        HorizontalContentAlignment = HorizontalAlignment.Stretch;
        VerticalContentAlignment = VerticalAlignment.Stretch;
        var layout = new DockPanel();
        Content = layout;
        var crumb = Row(Text("发音实验室     ›    ", 14, "Muted"), title);
        meter.Tick += (_, _) => MeterTick();
        trackClock.Tick += (_, _) => AdvanceTracks();
        level.SetResourceReference(ForegroundProperty, "Pitch");
        var top = Split(crumb, Row(DeviceMenu(), Btn("今日学习", () => ((Shell)Window.GetWindow(this)).OpenToday()), Btn("训练档案", ShowTraining), Btn("返回工作台", () => ((Shell)Window.GetWindow(this)).ReturnHome())), new Thickness(40, 9, 38, 9));
        DockPanel.SetDock(top, Dock.Top); layout.Children.Add(top);
        var settings = Row(Options(["美式朗读", "英式朗读"], language, n => language = n),
            Text("  │  ", 14, "Line"), Options(["0.75 ×", "1.0 ×", "1.25 ×"], speed, n => speed = n));
        var menu = Split(tabs, settings, new Thickness(40, 8, 40, 8));
        DockPanel.SetDock(menu, Dock.Top); layout.Children.Add(menu);
        var rule = Rule(); DockPanel.SetDock(rule, Dock.Top); layout.Children.Add(rule);
        originHost.Margin = new Thickness(40, 8, 40, 0);
        originHost.Visibility = Visibility.Collapsed;
        DockPanel.SetDock(originHost, Dock.Top); layout.Children.Add(originHost);
        page.Margin = new Thickness(40, 12, 40, 16);
        scroll = new ScrollViewer { Content = page, VerticalScrollBarVisibility = ScrollBarVisibility.Auto };
        layout.Children.Add(scroll);
        trace.Cursor = Cursors.Hand;
        trace.MouseLeftButtonDown += (_, e) =>
        {
            if (reference == null || pairs) return;
            Stop();
            seek = Math.Clamp(e.GetPosition(trace).X / trace.ActualWidth, 0, .99);
            Timeline(seek);
        };
        clock.Tick += (_, _) => Timeline(player.Progress);
        Unloaded += (_, _) => Stop();
    }
    static TextBlock Text(string s, double size = 15, string color = "Ink", string? font = null)
    {
        var t = new TextBlock { Text = s, FontSize = size, TextWrapping = TextWrapping.Wrap, VerticalAlignment = VerticalAlignment.Center };
        t.SetResourceReference(ForegroundProperty, color);
        if (font != null) t.FontFamily = new FontFamily(font);
        return t;
    }
    static StackPanel Row(params UIElement[] elements)
    {
        var p = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
        foreach (var el in elements) p.Children.Add(el);
        return p;
    }
    static Border Rule()
    {
        var line = new Border { Height = 1 };
        line.SetResourceReference(BackgroundProperty, "Line"); return line;
    }
    static Grid Split(UIElement left, UIElement right, Thickness margin, bool equal = false)
    {
        var grid = new Grid { Margin = margin };
        grid.ColumnDefinitions.Add(new ColumnDefinition());
        grid.ColumnDefinitions.Add(new ColumnDefinition { Width = equal ? new GridLength(1, GridUnitType.Star) : GridLength.Auto });
        Grid.SetColumn(right, 1);
        grid.Children.Add(left); grid.Children.Add(right);
        return grid;
    }
    static Button Btn(object label, Action? click = null, bool primary = false)
    {
        var b = new Button { Content = label };
        if (primary) b.SetResourceReference(StyleProperty, "Primary");
        if (click != null) b.Click += (_, _) => click();
        return b;
    }
    static Button Icon(string glyph, string tip, Action action)
    {
        var b = Btn(glyph, action);
        b.ToolTip = tip;
        System.Windows.Automation.AutomationProperties.SetName(b, tip);
        b.SetResourceReference(StyleProperty, "Icon");
        return b;
    }
    static Button Tab(string label, bool active, Action click)
    {
        var b = Btn(label, click);
        b.FontSize = 15;
        b.Padding = new Thickness(14, 9, 14, 9);
        b.SetResourceReference(ForegroundProperty, active ? "Accent" : "Muted");
        if (active) { b.SetResourceReference(BackgroundProperty, "Tint"); b.FontWeight = FontWeights.SemiBold; }
        return b;
    }
    void Tell(string s) { note.Text = s; status(principles ? "发音原理   ·   " + Symbol(soundIndex) : pairs ? (quiz ? $"本次{PairQuizState.ModeLabelZh(PairQuizState.ModeKey(quizState.Mode))}   {correct} / {attempts} 正确" : $"易混音辨析   ·   {CurrentGroupIndex + 1} / {FilteredGroups.Count}") : $"自然语流   ·   {sentence + 1} / {Total}"); }
    internal void Enter(string text, string translation, int? materialId = null, string? materialKind = null, int? materialVersion = null, int caret = 0, int selStart = 0, int selLen = 0)
    {
        var input = text.Trim();
        currentMaterialId = materialId;
        currentMaterialKind = materialKind;
        currentMaterialVersion = materialVersion;
        currentCaret = caret;
        currentSelStart = selStart;
        currentSelLen = selLen;
        if (input != lastInput || translation != lastTranslation)
        {
            lastInput = input; lastTranslation = translation;
            lines.Clear();
            lines.AddRange(SegmentLongText(input, translation));
            sentence = 0;
            selectedFocus = null;
            focusPickMode = false;
            showAllCues = false;
        }
        principles = pairs = false;
        Reload();
    }
    internal void SetAccent(string accent)
    {
        int next = accent == "en-GB" ? 1 : 0;
        if (language != next) { language = next; }
    }
    internal void StartSoundLoop(string focusWord, string soundId, string? explicitSentence = null)
    {
        var sent = explicitSentence ?? Current.Text;
        var trans = explicitSentence == null ? Current.Translation : "";
        var soundEntry = PhonemeCatalog.Default.FindById(soundId);
        var baseline = training.Matches(sent, Lang).FirstOrDefault()?.Total;
        originSession = new OriginSession(
            sent, trans, Lang,
            currentCaret, currentSelStart, currentSelLen,
            focusWord, soundId, soundEntry?.TeachingIpa ?? soundId,
            currentMaterialId, currentMaterialKind, currentMaterialVersion,
            baseline, false);
        Stop();
        principles = true; pairs = false;
        SwitchSoundById(soundId);
        Reload();
    }
    internal void JumpLoopToContrast()
    {
        if (originSession == null || string.IsNullOrEmpty(originSession.TargetSoundId)) return;
        var exact = bank.FindPairForSoundAndWord(originSession.TargetSoundId, originSession.FocusWord ?? "", Lang);
        if (exact != null)
        {
            OpenContrastPair(exact.Group.Id, exact.Pair.Id, exact.Side);
            return;
        }
        var linked = bank.GroupsForSound(originSession.TargetSoundId).FirstOrDefault();
        if (linked != null)
        {
            OpenContrastGroup(linked.Group.Id, linked.Side);
            return;
        }
        Tell($"/{originSession.TargetSoundIpa}/ 暂无直接对照词对，请回到原句或听示范跟读");
    }
    internal async void ReturnToOriginSentence()
    {
        if (originSession == null) return;
        var orig = originSession with { ReturnedFromDrill = true };
        originSession = orig;
        SetAccent(orig.Accent);
        string? materialNotice = null;
        if (orig.MaterialId.HasValue && !string.IsNullOrEmpty(orig.MaterialKind))
        {
            try
            {
                var resp = await api.Request("/api/materials", new { action = "get", kind = orig.MaterialKind, id = orig.MaterialId.Value });
                var check = LabCoach.CheckMaterialStatus(orig, resp["material"]);
                if (check.Status == MaterialSyncStatus.Deleted)
                {
                    originSession = null;
                    RenderOriginBar();
                    Tell(check.MessageZh!);
                    return;
                }
                if (check.Status == MaterialSyncStatus.Updated)
                    materialNotice = check.MessageZh;
            }
            catch (Exception) { /* Offline / transient read error: preserve in-session origin text */ }
        }
        Enter(orig.Sentence, orig.Translation, orig.MaterialId, orig.MaterialKind, orig.MaterialVersion,
            orig.CaretIndex, orig.SelectionStart, orig.SelectionLength);
        if (materialNotice != null) Tell(materialNotice);
    }
    internal void OpenListeningRecommendation(ListeningRecommendation rec)
    {
        SetAccent(rec.Accent);
        reviewing = false; retry.Clear();
        principles = false; pairs = true;
        currentGroupId = rec.Group.Id;
        currentPairId = rec.RecommendedPairId;
        EnsureValidPairSelection();
        var mode = PairQuizState.ParseMode(rec.Mode);
        if (mode is PairMode.Compare or PairMode.DualSpeak) mode = PairMode.Blind;
        Reload();
        StartQuestionInMode(mode, advancePair: false);
    }
    internal void OpenDualChallenge()
    {
        principles = false; pairs = true;
        Reload();
        SwitchPairMode(PairMode.DualSpeak);
    }
    void RenderOriginBar()
    {
        originHost.Children.Clear();
        if (originSession == null)
        {
            originHost.Visibility = Visibility.Collapsed;
            return;
        }
        originHost.Visibility = Visibility.Visible;
        var orig = originSession;
        string snippet = orig.Sentence.Length > 48 ? orig.Sentence[..48] + "…" : orig.Sentence;
        var latest = training.Matches(orig.Sentence, Lang).FirstOrDefault();
        string delta = orig.ReturnedFromDrill
            ? (orig.BaselineScore.HasValue && latest?.Total != null
                ? $" · 前后对照 {orig.BaselineScore.Value:0.#} → {latest.Total.Value:0.#} ({latest.Total.Value - orig.BaselineScore.Value:+0.#;-0.#;持平})"
                : " · 已回到原句，可跟读或对比回放")
            : "";
        var info = Text($"原句回练：「{snippet}」  ·  目标音 /{orig.TargetSoundIpa}/ ({orig.FocusWord}){delta}", 13, "Ink");
        var actions = Row();
        void StepBtn(string label, bool active, Action go)
        {
            var b = Tab(label, active, go);
            b.FontSize = 12; b.Padding = new Thickness(9, 4, 9, 4);
            actions.Children.Add(b);
        }
        StepBtn("① 发音原理", principles, () => { Stop(); principles = true; pairs = false; if (orig.TargetSoundId != null) SwitchSoundById(orig.TargetSoundId); Reload(); });
        StepBtn("② 对比辨音", pairs, JumpLoopToContrast);
        StepBtn("③ 回原句跟读", !principles && !pairs, ReturnToOriginSentence);
        var close = Btn("×", () => { originSession = null; RenderOriginBar(); });
        close.FontSize = 13; close.Padding = new Thickness(7, 3, 7, 3);
        close.ToolTip = "结束本次原句回练";
        actions.Children.Add(close);
        var box = new Border
        {
            Child = Split(info, actions, new Thickness(0)),
            Padding = new Thickness(12, 6, 10, 6),
            CornerRadius = new CornerRadius(10),
            BorderThickness = new Thickness(1)
        };
        box.SetResourceReference(Border.BackgroundProperty, "Tint");
        box.SetResourceReference(Border.BorderBrushProperty, "Line");
        originHost.Children.Add(box);
    }
    internal void Leave()
    {
        flowRevision++;
        Stop(); quizState.ResetToCompare(0); ClearDual(); ForgetRecording(); reference = null; cache.Clear(); reviewing = false; retry.Clear();
        trace.Audio = null;
    }
    void ChangeVoice()
    {
        flowRevision++;
        Stop();
        if (principles) { MapNote(); return; }
        if (pairs) { ClearDual(); UpdateTracks(); if (quiz && !answered) Replay(); else if (quizState.Mode == PairMode.DualSpeak) BuildPairs(); else Tell("朗读设置已更新"); }
        else Reload();
    }
    void SelectMode(bool pair)
    {
        if (!principles && pairs == pair) return;
        principles = false;
        pairs = pair; quizState.ResetToCompare(0); reviewing = false; retry.Clear(); Reload();
    }
    internal void Refresh()
    {
        if (!IsVisible || principles) return;
        if (pairs) { var last = note.Text; BuildPairs(); note.Text = last; } else trace.InvalidateVisual();
    }
    void Reload()
    {
        Stop(); ForgetRecording(); reference = null; seek = 0; loop = false;
        scroll.ScrollToHome();
        tabs.Children.Clear();
        tabs.Children.Add(Tab("自然语流", !pairs && !principles, () => SelectMode(false)));
        tabs.Children.Add(Tab("易混音辨析", pairs, () => SelectMode(true)));
        tabs.Children.Add(Tab("发音原理", principles, () => { if (!principles) { Stop(); principles = true; pairs = false; quizState.ResetToCompare(0); reviewing = false; retry.Clear(); Reload(); } }));
        RenderOriginBar();
        if (principles) { title.Text = "发音原理"; BuildMap(); return; }
        title.Text = pairs ? "易混音辨析" : "自然语流";
        if (pairs) BuildPairs(); else LoadFlow();
    }
    internal void Stop()
    {
        var wasRecording = player.Recording;
        meter.Stop();
        trackClock.Stop();
        quizState.InvalidateSession();
        operation?.Cancel();
        operation = null;
        clock.Stop();
        EndShadow();
        player.Dispose();
        if (alternating) { alternating = false; if (pairs) BuildPairs(); }
        if (wasRecording) { RecordControls(); Tell("已取消录音"); }
        if (play != null) play.Content = "▶";
    }
    void Execute(Func<CancellationToken, Task> action)
    {
        Stop();
        _ = Perform(action);
    }
    async Task Perform(Func<CancellationToken, Task> action)
    {
        using var task = new CancellationTokenSource();
        operation = task;
        if (recording != null) trackClock.Start();
        try { await action(task.Token); }
        catch (OperationCanceledException) when (task.IsCancellationRequested) { }
        catch (Exception ex) { if (!task.IsCancellationRequested) Tell(ex.Message); }
        finally
        {
            if (operation == task)
            {
                trackClock.Stop(); clock.Stop(); operation = null;
                EndShadow();
                if (play != null) play.Content = "▶";
                RecordControls();
            }
        }
    }
    internal async Task<Clip> Fetch(string text, CancellationToken ct)
    {
        var key = (text, Lang, api.Provider, Rate);
        if (cache.TryGetValue(key, out var clip)) return clip;
        var (bytes, marks) = await api.Reference(text, key.Item2, key.Item3, key.Item4, ct);
        clip = await Task.Run(() => TranslateCraft.Clip.Read(bytes) with { Marks = marks }, ct);
        ct.ThrowIfCancellationRequested();
        if (cache.Count >= 32) cache.Remove(cache.Keys.First());
        cache[key] = clip;
        return clip;
    }
    void Listen(string text) => Execute(async ct =>
    {
        Tell("准备朗读…");
        var clip = await Fetch(text, ct);
        Tell("朗读 · " + text);
        await player.Play(clip, ct);
        Tell("朗读完成");
    });
    void RecordControls()
    {
        recordingBar.Children.Clear();
        if (shadowing)
        {
            if (player.Recording) { recordingBar.Children.Add(level); recordingBar.Children.Add(elapsed); }
            recordingBar.Children.Add(Btn("退出跟读", () => { Stop(); Tell("已退出影子跟读"); }));
            return;
        }
        var record = Btn(player.Recording ? "结束录音" : "录音对比", () =>
        {
            if (player.Recording) { player.Finish(); return; }
            Execute(async ct =>
            {
                Tell($"正在录音 · {(pairs ? CurrentPair[chosen].Word : Current.Text)} · 再次点击结束，最长 20 秒");
                ForgetRecording();
                var pending = player.Capture(ct);
                MeterTick(); meter.Start();
                RecordControls();
                Clip clip;
                try { clip = await pending; }
                finally { if (!ct.IsCancellationRequested) meter.Stop(); }
                ct.ThrowIfCancellationRequested();
                recording = clip;
                UpdateTracks();
                Tell(clip.Quiet ? "录音音量过低，请靠近麦克风重录" :
                    clip.Pitch.All(hz => hz == 0) ? "未检测到稳定音高，请先听自己的录音，检查声音是否清晰。" :
                    $"已录制 {clip.Duration:F1} 秒 · 仅在确认 AI 纠音后发送至 Azure");
            });
        }, true);
        record.ToolTip = "使用麦克风录音，切换练习后丢弃";
        if (pairs && !player.Recording) record.Content = "录音 · " + CurrentPair[chosen].Word;
        if (assessing)
        {
            recordingBar.Children.Add(Btn("停止等待", () => { Stop(); Tell("已停止等待，已发送的评测可能仍会计费。"); }));
            return;
        }
        if (recording is Clip mine && !player.Recording)
        {
            recordingBar.Children.Add(Btn("听自己", () => Execute(ct => player.Play(mine, ct))));
            recordingBar.Children.Add(Btn("对比", () => Execute(async ct =>
            {
                var sample = pairs ? CurrentPair[chosen].Spoken : Current.Text;
                Tell("参考 · " + sample);
                var track = await Fetch(sample, ct);
                ct.ThrowIfCancellationRequested();
                DrawTracks(mine, track);
                await player.Play(track, ct);
                await Task.Delay(350, ct);
                Tell("我的录音");
                await player.Play(mine, ct);
                Tell("对比完成");
            })));
            if (!graded) recordingBar.Children.Add(Btn("AI 纠音", () => Assess(mine)));
        }
        if (player.Recording) { recordingBar.Children.Add(level); recordingBar.Children.Add(elapsed); }
        recordingBar.Children.Add(record);
    }
}
public partial class Shell
{
    internal void ReturnHome() => ShowLab(false);
}
