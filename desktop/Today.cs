using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;

namespace TranslateCraft;

public partial class Shell
{
    System.Windows.Threading.DispatcherTimer? todayTimer;
    int todayRevision;
    DateTime todayDisplayed = DateTime.Today;

    void LeaveToday()
    {
        todayRevision++;
        todayTimer?.Stop();
    }

    internal async void OpenToday()
    {
        try { await ShowToday(true); }
        catch (Exception ex) { Report("今日学习 · " + ex.Message); }
    }
    void StartLesson(string text, int? materialId = null, string? materialKind = null, int? materialVersion = null)
    {
        ShowLab(true, text, materialId, materialKind, materialVersion);
    }
    async Task ShowToday(bool pronunciationOnly = false)
    {
        if (hud) return;
        if (!Api.Ready) { Report("本机服务未连接"); return; }
        StopLab();
        LeaveToday();
        lab ??= new PronunciationLab(Api, Report);

        var shell = new DockPanel();
        var body = new StackPanel { Margin = new Thickness(38, 18, 38, 24) };
        var scroller = Scroll(body);
        scroller.SetResourceReference(BackgroundProperty, "Paper");

        void Heading(string title)
        {
            var border = new Border { CornerRadius = new CornerRadius(7), Padding = new Thickness(10, 5, 10, 5), Margin = new Thickness(0, 12, 0, 6) };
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
        void ShowEvidence(string heading, string detail)
        {
            var box = new StackPanel { Margin = new Thickness(22) };
            box.Children.Add(Caption(heading, 18));
            box.Children.Add(Caption(detail, 14));
            var dlg = Dialog("推荐依据", Scroll(box), 540, 340, this);
            dlg.ShowDialog();
        }
        void OpenCoachSettings(Func<Task> reload)
        {
            var cfg = lab.Coach.Config;
            var box = new StackPanel { Margin = new Thickness(22) };
            box.Children.Add(Caption("个性化推荐阈值（本地生效）", 19));
            TextBox RowField(string label, string value)
            {
                box.Children.Add(Caption(label, 13));
                var tb = Field(value);
                box.Children.Add(tb);
                return tb;
            }
            var fWin = RowField("统计时间窗口（天，3–90）", cfg.WindowDays.ToString());
            var fLItems = RowField("听辨最少不同题目数（2–50）", cfg.MinListeningItems.ToString());
            var fLErr = RowField("听辨最少首次错题数（1–50）", cfg.MinListeningErrors.ToString());
            var fSTakes = RowField("发音最少有效录音次数（1–30）", cfg.MinSpeakingTakes.ToString());
            var fSWords = RowField("发音最少覆盖不同单词数（1–20）", cfg.MinSpeakingWords.ToString());
            var fScore = RowField("发音低分提示界限（50–95）", cfg.LowScoreThreshold.ToString("0.#"));
            var actions = new WrapPanel { Margin = new Thickness(0, 14, 0, 0) };
            var dlg = Dialog("推荐规则配置", Scroll(box), 520, 620, this);
            actions.Children.Add(ActionButton("保存规则", async () =>
            {
                var updated = cfg with
                {
                    WindowDays = int.Parse(fWin.Text.Trim()),
                    MinListeningItems = int.Parse(fLItems.Text.Trim()),
                    MinListeningErrors = int.Parse(fLErr.Text.Trim()),
                    MinSpeakingTakes = int.Parse(fSTakes.Text.Trim()),
                    MinSpeakingWords = int.Parse(fSWords.Text.Trim()),
                    LowScoreThreshold = double.Parse(fScore.Text.Trim())
                };
                lab.Coach.UpdateConfig(updated, cfg);
                dlg.Close();
                await reload();
            }, true));
            actions.Children.Add(ActionButton("恢复默认并清除稍后再练", async () =>
            {
                lab.Coach.Reset();
                dlg.Close();
                await reload();
            }));
            box.Children.Add(actions);
            dlg.ShowDialog();
        }

        Button? modeToggle = null;
        Border? headerBorder = null;

        async Task Load()
        {
            int stamp = ++todayRevision;
            var plan = await lab.RefreshPlan();
            var stats = await Api.Request("/api/learning");
            var day = stats["days"]!.AsArray().Last()!;
            var review = await Api.Request("/api/materials", new { action = "daily" });
            if (stamp != todayRevision || currentView != ShellView.Today) return;
            todayDisplayed = DateTime.Today;
            if (modeToggle != null) modeToggle.Content = pronunciationOnly ? "全部任务" : "只练发音";
            if (headerBorder?.Child is DockPanel dp && dp.Children[0] is StackPanel sp && sp.Children.Count > 1 && sp.Children[1] is TextBlock crumb)
                crumb.Text = pronunciationOnly ? "发音计划" : "每日计划";

            body.Children.Clear();
            var title = Caption($"今日学习     {day["total"]} / {stats["goal"]} 项", 24);
            title.Margin = new Thickness(2, 0, 2, 8);
            body.Children.Add(title);
            if (lab.PendingGrades > 0)
                Line($"有 {lab.PendingGrades} 次盲听或跟读进度待确认", PronunciationLab.ProgressWarning,
                    ActionButton("重试保存", async () =>
                    {
                        await lab.RetryGrades();
                        if (stamp == todayRevision && currentView == ShellView.Today) await Load();
                    }));
            var progress = new ProgressBar { Height = 5, Maximum = stats["goal"]!.GetValue<int>(), Value = day["total"]!.GetValue<int>(), BorderThickness = new Thickness(0) };
            progress.SetResourceReference(ForegroundProperty, "Pitch");
            progress.SetResourceReference(BackgroundProperty, "Side");
            body.Children.Add(progress);
            body.Children.Add(Caption($"连续 {stats["streak"]} 天    复习 {day["known"]!.GetValue<int>() + day["retry"]!.GetValue<int>()}    双语跟读 {day["practice"]}    发音 {day["shadow"]}    盲听 {day["listening"]}    听写 {day["dictation"]}    复述 {day["recall"]}", 14));
            if (!pronunciationOnly)
            {
                var tasks = plan["tasks"]!.AsArray().OfType<JsonObject>().ToList();
                var resume = tasks.FirstOrDefault(t => t["status"]!.ToString() == "started");
                Line($"材料复习    到期 {review["due"]}    新材料 {review["new"]}", "继续上次复习，或调整每日目标",
                    ActionButton("今日复习", async () => { await Review(); if (currentView == ShellView.Today) await Load(); }, resume == null));
                Heading("我的听写与复述");
                if (tasks.Count == 0) Line("用自己保存的句子练习", "搜索定稿或材料，选择「加入听写」或「加入复述」",
                    ActionButton("选择材料", () => ShowLibrary()));
                foreach (var task in tasks)
                {
                    string mode = task["mode"]!.ToString(), state = task["status"]!.ToString(), lang = lab.Accent;
                    var id = task["id"]!.GetValue<int>(); var version = task["current_version"]!.GetValue<int>();
                    string status = state switch { "started" => "继续上次", "done" => "今日已练", "later" => "下次 " + task["due"], "skip" => "已跳过", _ => "待练" };
                    var start = ActionButton(state == "started" ? "继续" : "练习", async () =>
                    {
                        await StudyCard(this, task, lang);
                        if (currentView == ShellView.Today) await Load();
                    }, task == resume);
                    var skip = ActionButton("今日跳过", async () =>
                    {
                        await Api.Request("/api/learning/attempts", new
                        {
                            task = task["task"], mode, lang, outcome = "skip",
                            attempt_id = task["attempt_id"]?.ToString()
                        });
                        await Load();
                    });
                    skip.Visibility = state is "started" or "due" ? Visibility.Visible : Visibility.Collapsed;
                    var remove = ActionButton("移出", async () =>
                    {
                        await Api.Request("/api/materials", new { action = "unenroll", id, @base = version, mode, task = task["task"] }); await Load();
                    });
                    Line((mode == "recall" ? "中译英复述" : "听写") + "   ·   " + status, $"材料 #{id}   ·   第 {version} 版", start, skip, remove);
                }
            }

            // P4.3: Separate Listening & Speaking personalized diagnostics & recommendations
            var listenDiag = lab.DiagnoseListening();
            var speakDiag = lab.DiagnoseSpeaking();
            Heading($"个性化纠音与辨音推荐（{lab.Accent} · 近 {lab.Coach.Config.WindowDays} 天）");
            if (lab.Coach.Error is string warning) body.Children.Add(Caption(warning, 14));

            // 1. Listening performance (100% offline capable)
            if (listenDiag.Recommendations.Count == 0)
            {
                string extra = listenDiag.LegacyUnknownAccentCount > 0 ? $"（另有 {listenDiag.LegacyUnknownAccentCount} 条旧版无口音记录未计入分口音诊断）" : "";
                Line("听辨表现 · 持续收集", listenDiag.StatusNoteZh + extra,
                    ActionButton("去易混音辨析", () => { ShowLab(true); lab.OpenDualChallenge(); lab.SwitchPairMode(PairMode.Compare); return Task.CompletedTask; }));
            }
            else
            {
                foreach (var rec in listenDiag.Recommendations.Take(2))
                {
                    var currentRec = rec;
                    string stateBadge = rec.IsSkipped ? " · 今日已跳过" : rec.IsDeferred ? " · 稍后再练" : "";
                    var btns = new List<Button>
                    {
                        ActionButton("查看依据", () => { ShowEvidence($"听辨推荐 · {PronunciationLab.FormatGroupContrast(currentRec.Group)}", currentRec.EvidenceZh); return Task.CompletedTask; })
                    };
                    if (!rec.IsDeferred && !rec.IsSkipped)
                    {
                        btns.Add(ActionButton("稍后再练", async () => { lab.Coach.Defer(currentRec.RecommendationKey, DateTimeOffset.Now); await Load(); }));
                        btns.Add(ActionButton("今日跳过", async () =>
                        {
                            await Api.Request("/api/learning/attempts", new { task = PronunciationLab.TaskKey(currentRec.RecommendationKey), mode = "shadow", lang = lab.Accent, outcome = "skip" });
                            await Load();
                        }));
                    }
                    btns.Add(ActionButton("去辨音", () =>
                    {
                        ShowLab(true);
                        lab.OpenListeningRecommendation(currentRec);
                        return Task.CompletedTask;
                    }, !rec.IsDeferred && !rec.IsSkipped));
                    Line($"听辨薄弱 · {PronunciationLab.FormatGroupContrast(rec.Group)} ({PairQuizState.ModeLabelZh(rec.Mode)}){stateBadge}", rec.ReasonZh, btns.ToArray());
                }
            }

            // 2. Speaking performance (works with Azure takes, and gives full offline workflow without Azure)
            if (speakDiag.Recommendations.Count == 0)
            {
                if (!speakDiag.HasAnyCloudScores)
                {
                    Line("发音表现 · 离线自主训练", speakDiag.StatusNoteZh,
                        ActionButton("双词自听挑战", () => { ShowLab(true); lab.OpenDualChallenge(); return Task.CompletedTask; }),
                        ActionButton("自然语流跟读", () => { ShowLab(true); return Task.CompletedTask; }));
                }
                else
                {
                    Line("发音表现 · 持续收集", speakDiag.StatusNoteZh,
                        ActionButton("继续跟读收集", () => { ShowLab(true); return Task.CompletedTask; }));
                }
            }
            else
            {
                foreach (var rec in speakDiag.Recommendations.Take(2))
                {
                    var currentRec = rec;
                    string stateBadge = rec.IsSkipped ? " · 今日已跳过" : rec.IsDeferred ? " · 稍后再练" : "";
                    var btns = new List<Button>
                    {
                        ActionButton("查看依据", () => { ShowEvidence($"发音推荐 · /{currentRec.TeachingIpa}/", currentRec.EvidenceZh); return Task.CompletedTask; })
                    };
                    if (!rec.IsDeferred && !rec.IsSkipped)
                    {
                        btns.Add(ActionButton("稍后再练", async () => { lab.Coach.Defer(currentRec.RecommendationKey, DateTimeOffset.Now); await Load(); }));
                        btns.Add(ActionButton("今日跳过", async () =>
                        {
                            await Api.Request("/api/learning/attempts", new { task = PronunciationLab.TaskKey(currentRec.RecommendationKey), mode = "shadow", lang = lab.Accent, outcome = "skip" });
                            await Load();
                        }));
                    }
                    btns.Add(ActionButton("原理 → 辨音 → 回练", () =>
                    {
                        ShowLab(true, currentRec.ContextSentence ?? currentRec.LowestWord);
                        lab.StartSoundLoop(currentRec.LowestWord, currentRec.SoundId, currentRec.ContextSentence ?? currentRec.LowestWord);
                        return Task.CompletedTask;
                    }, !rec.IsDeferred && !rec.IsSkipped));
                    Line($"发音加强 · /{rec.TeachingIpa}/ 均分 {rec.MeanScore:0.#}{stateBadge}", rec.ReasonZh, btns.ToArray());
                }
            }

            Heading("今日发音");
            foreach (var lesson in lab.DailyPlan(todayDisplayed).OrderBy(l => l.Done || lab.HasSkipped(l.Text)))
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
                    StartLesson(lesson.Text); return Task.CompletedTask;
                }));
            }
            var errors = ActionButton("重练错题", () => { ShowLab(true); lab.ReviewErrors(); return Task.CompletedTask; });
            errors.IsEnabled = lab.ErrorCount > 0;
            Heading("本周表现");
            var days = stats["days"]!.AsArray();
            int tests = days.Sum(d => d!["first"]!.GetValue<int>());
            int passed = days.Sum(d => d!["passed"]!.GetValue<int>());
            body.Children.Add(Caption($"近七天完成 {days.Sum(d => d!["total"]!.GetValue<int>())} 项    听写与复述跨日首次独立完成   " + (tests == 0 ? "暂无样本" : $"{passed} / {tests}"), 14));
            Line("个人能力档案", lab.Profile(), errors, ActionButton("查看档案", () =>
            {
                ShowLab(true); lab.OpenProfile(); return Task.CompletedTask;
            }));
        }

        modeToggle = ActionButton(pronunciationOnly ? "全部任务" : "只练发音", async () =>
        {
            pronunciationOnly = !pronunciationOnly;
            await Load();
        });
        headerBorder = ViewHeader("今日学习", pronunciationOnly ? "发音计划" : "每日计划",
            modeToggle,
            ActionButton("推荐规则", () => { OpenCoachSettings(Load); return Task.CompletedTask; }),
            ActionButton("学习统计", () => Statistics()),
            ActionButton("刷新", Load),
            ActionButton("返回工作台", () => { SwitchView(ShellView.Home); Source.Focus(); return Task.CompletedTask; }));
        DockPanel.SetDock(headerBorder, Dock.Top);
        shell.Children.Add(headerBorder);
        shell.Children.Add(scroller);

        TodayHost.Content = shell;
        SwitchView(ShellView.Today);

        var timer = new System.Windows.Threading.DispatcherTimer { Interval = TimeSpan.FromSeconds(20) };
        timer.Tick += async (_, _) =>
        {
            if (IsVisible && currentView == ShellView.Today && DateTime.Today != todayDisplayed)
                try { await Load(); } catch (Exception e) { Report(e.Message); }
        };
        todayTimer = timer;
        timer.Start();
        await Load();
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
        var uid = task["attempt_id"]?.ToString() ?? Guid.NewGuid().ToString("N");
        string? attempted = null;
        Task<JsonNode> Submit(string outcome) => Api.Request("/api/learning/attempts", new { task = key, lang, mode, outcome, attempt_id = uid });
        var started = await Submit("started");
        if (started["duplicate"]?.GetValue<bool>() == true) return; // Already graded in another window.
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
