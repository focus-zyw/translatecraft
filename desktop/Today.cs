using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;

namespace TranslateCraft;

public partial class Shell
{
    internal async void OpenToday()
    {
        try { await Today(true); }
        catch (Exception ex) { Report("今日学习 · " + ex.Message); }
    }
    void StartLesson(string text)
    {
        if (!LabHost.IsVisible) ShowLab(true, text);
        else lab!.Enter(text, "");
    }
    async Task Today(bool pronunciationOnly = false)
    {
        StopLab();
        lab ??= new PronunciationLab(Api, Report);
        var body = new StackPanel { Margin = new Thickness(28, 18, 28, 22) };
        var win = Dialog("今日学习", Scroll(body), 880, 760);
        ((ScrollViewer)win.Content).SetResourceReference(BackgroundProperty, "Paper");
        var timer = new System.Windows.Threading.DispatcherTimer { Interval = TimeSpan.FromSeconds(20) };
        var displayed = DateTime.Today;
        int revision = 0;
        void Heading(string title)
        {
            var border = new Border { CornerRadius = new CornerRadius(7), Padding = new Thickness(10, 5, 10, 5), Margin = new Thickness(0, 10, 0, 6) };
            border.SetResourceReference(Border.BackgroundProperty, "Tint");
            var text = Caption(title, 15); text.FontWeight = FontWeights.SemiBold; text.Margin = new Thickness(0);
            text.SetResourceReference(ForegroundProperty, "Accent"); border.Child = text; body.Children.Add(border);
        }
        void Line(string label, string detail, params Button[] commands)
        {
            var panel = new DockPanel { Margin = new Thickness(0, 4, 0, 4) };
            var actions = new WrapPanel { VerticalAlignment = VerticalAlignment.Center };
            foreach (var cmd in commands) actions.Children.Add(cmd);
            DockPanel.SetDock(actions, Dock.Right); panel.Children.Add(actions);
            var info = new StackPanel();
            var title = Caption(label, 16); title.Margin = new Thickness(3, 3, 0, 0);
            info.Children.Add(title);
            var sub = Caption(detail, 13); sub.SetResourceReference(ForegroundProperty, "Muted");
            sub.Margin = new Thickness(3, 2, 0, 4); info.Children.Add(sub);
            panel.Children.Add(info); body.Children.Add(panel);
        }
        async Task Load()
        {
            int stamp = ++revision;
            var plan = await lab.RefreshPlan();
            var stats = await Api.Request("/api/learning");
            var day = stats["days"]!.AsArray().Last()!;
            var review = await Api.Request("/api/materials", new { action = "daily" });
            if (stamp != revision) return;
            displayed = DateTime.Today;
            body.Children.Clear();
            var title = Caption($"今日学习     {day["total"]} / {stats["goal"]} 项", 24);
            var head = new DockPanel();
            var buttons = new WrapPanel();
            buttons.Children.Add(ActionButton(pronunciationOnly ? "全部任务" : "只练发音", async () =>
            {
                pronunciationOnly = !pronunciationOnly;
                await Load();
            }));
            buttons.Children.Add(ActionButton("学习统计", async () => { win.Close(); await Statistics(); }));
            buttons.Children.Add(ActionButton("刷新", Load));
            DockPanel.SetDock(buttons, Dock.Right); head.Children.Add(buttons); head.Children.Add(title);
            body.Children.Add(head);
            var progress = new ProgressBar { Height = 5, Maximum = stats["goal"]!.GetValue<int>(), Value = day["total"]!.GetValue<int>() };
            progress.SetResourceReference(ForegroundProperty, "Pitch"); body.Children.Add(progress);
            body.Children.Add(Caption($"连续 {stats["streak"]} 天    复习 {day["known"]!.GetValue<int>() + day["retry"]!.GetValue<int>()}    双语跟读 {day["practice"]}    发音 {day["shadow"]}    盲听 {day["listening"]}    听写 {day["dictation"]}    复述 {day["recall"]}", 14));
            if (!pronunciationOnly)
            {
                var tasks = plan["tasks"]!.AsArray().OfType<JsonObject>().ToList();
                var resume = tasks.FirstOrDefault(t => t["status"]!.ToString() == "started");
                Line($"材料复习    到期 {review["due"]}    新材料 {review["new"]}", "继续上次复习，或调整每日目标",
                    ActionButton("今日复习", async () => { win.Close(); await Review(); }, resume == null));
                Heading("我的听写与复述");
                if (tasks.Count == 0) Line("用自己保存的句子练习", "搜索定稿或材料，选择「加入听写」或「加入复述」",
                    ActionButton("选择材料", () => { win.Close(); Library(); return Task.CompletedTask; }));
                foreach (var task in tasks)
                {
                    string mode = task["mode"]!.ToString(), state = task["status"]!.ToString(), lang = lab.Accent;
                    var id = task["id"]!.GetValue<int>(); var version = task["current_version"]!.GetValue<int>();
                    string status = state switch { "started" => "继续上次", "done" => "今日已练", "later" => "下次 " + task["due"], "skip" => "已跳过", _ => "待练" };
                    var start = ActionButton(state == "started" ? "继续" : "练习", async () =>
                    {
                        await StudyCard(win, task, lang); await Load();
                    }, task == resume);
                    var skip = ActionButton("今日跳过", async () =>
                    {
                        await Api.Request("/api/learning/attempts", new { task = task["task"], mode, lang, outcome = "skip" });
                        await Load();
                    });
                    skip.Visibility = state is "started" or "due" ? Visibility.Visible : Visibility.Collapsed;
                    var remove = ActionButton("移出", async () =>
                    {
                        await Api.Request("/api/materials", new { action = "unenroll", id, @base = version, mode }); await Load();
                    });
                    Line((mode == "recall" ? "中译英复述" : "听写") + "   ·   " + status, $"材料 #{id}   ·   第 {version} 版", start, skip, remove);
                }
            }
            Heading("今日发音");
            foreach (var lesson in lab.DailyPlan(displayed).OrderBy(l => l.Done || lab.HasSkipped(l.Text)))
            {
                var skip = ActionButton("今日跳过", async () =>
                {
                    await Api.Request("/api/learning/attempts", new { task = PronunciationLab.TaskKey(lesson.Text), mode = "shadow", lang = lab.Accent, outcome = "skip" });
                    await Load();
                });
                bool skipped = lab.HasSkipped(lesson.Text);
                skip.Visibility = lesson.Done || skipped ? Visibility.Collapsed : Visibility.Visible;
                Line(lesson.Text, lesson.Reason, skip, ActionButton(lesson.Done ? "已练 · 再练" : skipped ? "已跳过 · 开始" : "跟读", () =>
                {
                    win.Close(); StartLesson(lesson.Text); return Task.CompletedTask;
                }));
            }
            var errors = ActionButton("重练错题", () => { win.Close(); ShowLab(true); lab.ReviewErrors(); return Task.CompletedTask; });
            errors.IsEnabled = lab.ErrorCount > 0;
            Heading("本周表现");
            var days = stats["days"]!.AsArray();
            int tests = days.Sum(d => d!["first"]!.GetValue<int>());
            int passed = days.Sum(d => d!["passed"]!.GetValue<int>());
            body.Children.Add(Caption($"近七天完成 {days.Sum(d => d!["total"]!.GetValue<int>())} 项    听写与复述跨日首次独立完成   " + (tests == 0 ? "暂无样本" : $"{passed} / {tests}"), 14));
            Line("个人能力档案", lab.Profile(), errors, ActionButton("查看档案", () =>
            {
                win.Close(); ShowLab(true); lab.OpenProfile(); return Task.CompletedTask;
            }));
        }
        await Load();
        timer.Tick += async (_, _) => { if (win.IsEnabled && DateTime.Today != displayed) try { await Load(); } catch (Exception e) { Report(e.Message); } };
        timer.Start();
        try { win.ShowDialog(); } finally { timer.Stop(); revision++; }
    }
    async Task StudyCard(Window owner, JsonNode task, string lang)
    {
        var id = task["id"]!.GetValue<int>();
        string kind = task["kind"]!.ToString(), mode = task["mode"]!.ToString();
        async Task<JsonNode> Current()
        {
            var row = (await Api.Request("/api/materials", new { action = "get", kind, id }))["material"];
            if (row == null || row["current_version"]!.ToString() != task["current_version"]!.ToString())
                throw new InvalidOperationException("材料版本已变化，请刷新今日学习。");
            return row;
        }
        var material = await Current();
        var content = material["versions"]![0]!["content"]!.ToString();
        var original = material["source_text"]!.ToString();
        var (english, chinese) = material["direction"]!.ToString() == "zh2en" ? (content, original) : (original, content);
        bool dictation = mode == "dictation";
        var key = task["task"]!.ToString();
        var uid = Guid.NewGuid().ToString("N");
        string? attempted = null;
        Task<JsonNode> Submit(string outcome) => Api.Request("/api/learning/attempts", new { task = key, lang, mode, outcome, attempt_id = uid });
        await Submit("started");
        var panel = new StackPanel { Margin = new Thickness(24) };
        var win = Dialog(dictation ? "听写练习" : "中译英复述", Scroll(panel), 710, 620, owner);
        using var cancel = new CancellationTokenSource();
        using var sound = new LabAudio();
        win.Closed += (_, _) => cancel.Cancel();
        panel.Children.Add(Caption(dictation ? "听完后写下听到的内容" : "根据中文，试着用英语表达", 21));
        if (dictation)
        {
            panel.Children.Add(ActionButton("播放本机参考音", async () =>
            {
                var audio = await Api.Reference(english, lang, "local", 1, cancel.Token);
                await sound.Play(TranslateCraft.Clip.Read(audio.Audio), cancel.Token);
            }));
        }
        else panel.Children.Add(Caption(chinese, 18));
        var answer = Field("", 120); panel.Children.Add(answer);
        var result = new StackPanel { Visibility = Visibility.Collapsed };
        var reveal = ActionButton("对照原文", () =>
        {
            if (string.IsNullOrWhiteSpace(answer.Text)) { answer.Focus(); return Task.CompletedTask; }
            answer.IsReadOnly = true; result.Visibility = Visibility.Visible;
            return Task.CompletedTask;
        }, true);
        panel.Children.Add(reveal); panel.Children.Add(result);
        result.Children.Add(Caption(english, 21));
        if (dictation) result.Children.Add(Caption(chinese));
        result.Children.Add(Caption(dictation ? "检查拼写、漏词和弱读。" : "核对条件、术语和含义。表达不同也可以正确。", 14));
        var grade = new WrapPanel(); result.Children.Add(grade);
        foreach (var (outcome, name) in new[] { ("retry", "需要再练"), ("known", "独立完成") })
            grade.Children.Add(ActionButton(name, async () =>
            {
                grade.IsEnabled = false;
                try
                {
                    if (attempted != null && attempted != outcome) throw new InvalidOperationException("提交尚未确认，请重试原评分。");
                    await Current(); attempted = outcome; await Submit(outcome); win.Close();
                }
                finally { grade.IsEnabled = true; }
            }, outcome == "known"));
        win.ShowDialog();
    }
}
