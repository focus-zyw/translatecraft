using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Input;

namespace TranslateCraft;

public partial class Shell
{
    Window Dialog(string title, UIElement content, int width = 680, int height = 640, Window? owner = null)
    {
        var win = new Window
        {
            Title = title,
            Owner = owner ?? this,
            Width = Math.Min(width, SystemParameters.WorkArea.Width),
            Height = Math.Min(height, SystemParameters.WorkArea.Height),
            WindowStartupLocation = WindowStartupLocation.CenterOwner,
            FontFamily = FontFamily,
            FontSize = 14,
            Foreground = Foreground,
            Content = content
        };
        win.SetResourceReference(BackgroundProperty, "Paper");
        win.SetResourceReference(ForegroundProperty, "Ink");
        win.PreviewKeyDown += (_, e) => { if (e.Key == Key.Escape) win.Close(); };
        return win;
    }

    static TextBlock Caption(string text, int size = 14)
    {
        var block = new TextBlock { Text = text, FontSize = size, Margin = new Thickness(2, 9, 2, 7), TextWrapping = TextWrapping.Wrap };
        block.SetResourceReference(ForegroundProperty, "Ink");
        return block;
    }
    static ScrollViewer Scroll(UIElement content) => new() { Content = content, VerticalScrollBarVisibility = ScrollBarVisibility.Auto };
    static Button ActionButton(string text, Func<Task> run, bool primary = false)
    {
        var button = new Button { Content = text };
        if (primary) button.SetResourceReference(StyleProperty, "Primary");
        button.Click += async (_, _) =>
        {
            button.IsEnabled = false;
            try { await run(); }
            catch (OperationCanceledException) { }
            catch (Exception ex) { MessageBox.Show(ex.Message, "TranslateCraft"); }
            finally { button.IsEnabled = true; }
        };
        return button;
    }

    TextBox Field(string value = "", int height = 40)
    {
        var box = new TextBox
        {
            Text = value,
            Height = height,
            AcceptsReturn = height > 40,
            Padding = new Thickness(10, 8, 10, 8),
            VerticalContentAlignment = VerticalAlignment.Center
        };
        box.SetResourceReference(BackgroundProperty, "Side");
        return box;
    }

    async Task Settings()
    {
        var cfg = await Api.Request("/api/settings");
        var panel = new StackPanel { Margin = new Thickness(28, 10, 28, 22) };
        var win = Dialog("运行设置", Scroll(panel), 640, 740);
        panel.Children.Add(Caption("本机服务已连接  ·  " + Api.Address, 17));
        panel.Children.Add(Caption($"网页选文未送达时，请将扩展端口设为 {Api.Address.Port}，并重新加载扩展。"));
        try
        {
            int count = NAudio.Wave.WaveInEvent.DeviceCount;
            panel.Children.Add(Caption(count > 0 ? $"检测到 {count} 个录音设备，可在发音实验室切换。" : "未检测到麦克风，请检查系统声音输入和桌面应用权限。"));
        }
        catch (Exception ex) { panel.Children.Add(Caption("无法枚举录音设备 · " + ex.Message)); }
        var fields = new Dictionary<string, TextBox>();
        void Edit(string key, string name)
        {
            panel.Children.Add(Caption(name));
            fields[key] = Field(cfg[key]?.ToString() ?? "");
            panel.Children.Add(fields[key]);
        }
        CheckBox Toggle(string key, string name)
        {
            var c = new CheckBox { Content = name, IsChecked = cfg[key]?.GetValue<bool>() == true, Foreground = Foreground, Margin = new Thickness(4, 12, 0, 5) };
            panel.Children.Add(c);
            return c;
        }
        panel.Children.Add(Caption("翻译与快捷键", 21));
        Edit("gear1_model", "即译模型");
        Edit("gear2_model", "精修模型");
        Edit("hotkey_selection", "划词翻译");
        Edit("hotkey_input", "输入互译");
        var copy = Toggle("auto_copy_gear1", "悬浮窗即译后自动复制");
        var startup = Toggle("launch_at_startup", "登录 Windows 后启动 TranslateCraft");
        var agy = Toggle("antigravity_enabled", "启用 Antigravity 回退");
        panel.Children.Add(Caption("备用模型", 20));
        var backup = Toggle("fallback_enabled", "启用备用 API");
        Edit("fallback_url", "接口地址");
        Edit("fallback_model", "备用模型名称");
        panel.Children.Add(Caption(cfg["fallback_has_key"]?.GetValue<bool>() == true ? "已保存密钥，地址不变时留空保留" : "API Key"));
        var secret = new PasswordBox { Padding = new Thickness(8) };
        panel.Children.Add(secret);
        var clear = Toggle("fallback_clear_key", "清除已存密钥");
        var rate = await Api.Request("/api/speech/rate");
        var rates = new ComboBox { ItemsSource = new[] { .5, .75, .9, 1, 1.25, 1.5 }, SelectedItem = rate["rate"]?.GetValue<double>() ?? 1, Padding = new Thickness(8) };
        panel.Children.Add(Caption("朗读语速"));
        panel.Children.Add(rates);
        var controls = new WrapPanel { Margin = new Thickness(0, 18, 0, 0) };
        panel.Children.Add(controls);
        Dictionary<string, object> Payload()
        {
            var data = fields.ToDictionary(f => f.Key, f => (object)f.Value.Text.Trim());
            data["auto_copy_gear1"] = copy.IsChecked == true;
            if (startup.IsChecked != cfg["launch_at_startup"]?.GetValue<bool>())
                data["launch_at_startup"] = startup.IsChecked == true;
            data["antigravity_enabled"] = agy.IsChecked == true;
            data["fallback_enabled"] = backup.IsChecked == true;
            data["fallback_clear_key"] = clear.IsChecked == true;
            data["fallback_key"] = secret.Password;
            return data;
        }
        controls.Children.Add(ActionButton("保存设置", async () =>
        {
            if (string.Equals(fields["hotkey_input"].Text, fields["hotkey_selection"].Text, StringComparison.OrdinalIgnoreCase))
                throw new Exception("请使用不同的快捷键");
            await Api.Request("/api/settings", Payload());
            Api.Command("reload");
            await Api.Request("/api/speech/rate", new { rate = rates.SelectedItem });
            win.Close();
        }, true));
        controls.Children.Add(ActionButton("重新预热", async () => { await Api.Request("/api/warmup", new { }); MessageBox.Show(win, "已请求预热"); }));
        controls.Children.Add(ActionButton("测试备用 API", async () =>
        {
            var test = await Api.Request("/api/settings/test-fallback", Payload());
            MessageBox.Show(win, test["message"]?.ToString() ?? test.ToString());
        }));
        controls.Children.Add(ActionButton("术语表", () => Glossary(win)));
        win.ShowDialog();
    }

    async Task Glossary(Window owner)
    {
        var data = await Api.Request("/api/glossary");
        var panel = new StackPanel { Margin = new Thickness(24) };
        var win = Dialog("术语表", Scroll(panel), 700, 660, owner);
        var terms = Field(data["terms"]!.ToJsonString(new System.Text.Json.JsonSerializerOptions
        {
            WriteIndented = true,
            Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping
        }), 300);
        var dnt = Field(string.Join("\n", data["do_not_translate"]!.AsArray()), 145);
        panel.Children.Add(Caption("固定译法 · JSON 键值对", 18));
        panel.Children.Add(terms);
        panel.Children.Add(Caption("保留原文 · 每行一条"));
        panel.Children.Add(dnt);
        panel.Children.Add(ActionButton("保存术语表", async () =>
        {
            var map = JsonNode.Parse(terms.Text)?.AsObject() ?? throw new Exception("请输入术语对象");
            if (map.Any(p => p.Value?.GetValueKind() != System.Text.Json.JsonValueKind.String)) throw new Exception("译文必须是字符串");
            await Api.Request("/api/glossary", new { terms = map, do_not_translate = dnt.Text.Split('\n', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries) });
            win.Close();
        }, true));
        win.ShowDialog();
    }

    async Task Review()
    {
        var panel = new StackPanel { Margin = new Thickness(30) };
        var win = Dialog("今日复习", Scroll(panel), 740, 680);
        var stats = await Api.Request("/api/learning");
        var goal = Field(stats["goal"]!.ToString());
        goal.Width = 85;
        var bar = new WrapPanel();
        var day = stats["days"]!.AsArray().Last()!;
        var total = Caption($"今日 {day["total"]} 项    连续 {stats["streak"]} 天    每日目标   ");
        bar.Children.Add(total);
        bar.Children.Add(goal);
        bar.Children.Add(ActionButton("更新", async () =>
        {
            var updated = await Api.Request("/api/learning", new { goal = int.Parse(goal.Text) });
            goal.Text = updated["goal"]!.ToString();
        }));
        bar.Children.Add(ActionButton("收藏复习", () => Favorites(win)));
        bar.Children.Add(ActionButton("词书中心", () => Books(win)));
        panel.Children.Add(bar);
        var view = new StackPanel { Margin = new Thickness(0, 24, 0, 0) };
        panel.Children.Add(view);
        var timer = new System.Windows.Threading.DispatcherTimer();
        DateTimeOffset? wakeAt = null;
        bool closed = false;
        using var lifetime = new CancellationTokenSource();
        int[] retrySeconds = { 5, 15, 60 };
        int retries = 0;
        void ScheduleWake(DateTimeOffset deadline)
        {
            wakeAt = deadline;
            timer.Interval = TimeSpan.FromMilliseconds(Math.Max(1, (deadline - DateTimeOffset.Now).TotalMilliseconds));
            timer.Start();
        }
        void RetryReview()
        {
            if (retries < retrySeconds.Length)
                ScheduleWake(DateTimeOffset.Now.AddSeconds(retrySeconds[retries++]));
            else
                total.ToolTip = "请重新打开今日复习";
        }
        async Task WakeReview()
        {
            if (!win.IsVisible || wakeAt is not { } deadline || DateTimeOffset.Now < deadline) return;
            timer.Stop();
            wakeAt = null;
            try
            {
                using var timeout = CancellationTokenSource.CreateLinkedTokenSource(lifetime.Token);
                timeout.CancelAfter(TimeSpan.FromSeconds(15));
                var latest = await Api.Request("/api/learning", ct: timeout.Token);
                if (closed) return;
                var daily = await DailyReview.Open(Api, timeout.Token);
                if (closed) return;
                total.ToolTip = null;
                ShowCard(daily);
                total.Text = $"今日 {latest["days"]!.AsArray().Last()!["total"]} 项    连续 {latest["streak"]} 天    每日目标   ";
            }
            catch (Exception ex)
            {
                if (win.IsVisible)
                {
                    total.Text = "刷新失败 · " + ex.Message;
                    RetryReview();
                }
            }
        }
        timer.Tick += async (_, _) => await WakeReview();
        win.Activated += async (_, _) => await WakeReview();
        win.Closed += (_, _) => { closed = true; timer.Stop(); lifetime.Cancel(); };
        void ShowCard(DailyReview queue)
        {
            if (closed) return;
            var data = queue.Data;
            view.Children.Clear();
            view.Children.Add(Caption($"已复习 {data["reviewed"]}    到期 {data["due"]}    新材料 {data["new"]}"));
            if (data["card"] is not JsonNode card)
            {
                DateTimeOffset deadline = DateTimeOffset.FromUnixTimeSeconds(data["now"]!.GetValue<long>()).LocalDateTime.Date.AddDays(1);
                if (data["upcoming"] is JsonNode next && next.GetValue<long>() < deadline.ToUnixTimeSeconds())
                    deadline = DateTimeOffset.FromUnixTimeSeconds(next.GetValue<long>());
                if (deadline <= DateTimeOffset.Now) RetryReview();
                else
                {
                    retries = 0;
                    ScheduleWake(deadline);
                }
                view.Children.Add(Caption("本轮复习已完成", 24));
                if (data["upcoming"] is JsonNode time) view.Children.Add(Caption("下次复习  " + DateTimeOffset.FromUnixTimeSeconds(time.GetValue<long>()).LocalDateTime));
                return;
            }
            retries = 0;
            view.Children.Add(Caption(card["source_text"]!.ToString(), 23));
            if (card["topic"]?.ToString() is { Length: > 0 } topic) view.Children.Add(Caption(topic));
            var answer = new StackPanel { Visibility = Visibility.Collapsed };
            view.Children.Add(ActionButton("显示答案", () => { answer.Visibility = Visibility.Visible; return Task.CompletedTask; }, true));
            view.Children.Add(answer);
            foreach (var field in new[] { "content", "explanation", "uk", "us", "context", "notes" })
                if (card[field]?.ToString() is { Length: > 0 } text) answer.Children.Add(Caption(text, 17));
            var ratings = new WrapPanel();
            answer.Children.Add(ratings);
            var message = Caption("");
            var verify = new StackPanel { Visibility = Visibility.Collapsed };
            verify.Children.Add(ActionButton("只读核对评分", async () => await Finish(await queue.Confirm(lifetime.Token))));
            answer.Children.Add(message);
            answer.Children.Add(verify);
            async Task Finish(DailyReview? next)
            {
                if (closed) return;
                if (next == null)
                {
                    message.Text = queue.Message;
                    verify.Visibility = queue.Unconfirmed ? Visibility.Visible : Visibility.Collapsed;
                    return;
                }
                verify.Visibility = Visibility.Collapsed;
                message.Text = "评分已确认";
                try
                {
                    using var timeout = CancellationTokenSource.CreateLinkedTokenSource(lifetime.Token);
                    timeout.CancelAfter(TimeSpan.FromSeconds(10));
                    var latest = await Api.Request("/api/learning", ct: timeout.Token);
                    if (!closed) total.Text = $"今日 {latest["days"]!.AsArray().Last()!["total"]} 项    连续 {latest["streak"]} 天    每日目标   ";
                }
                catch (Exception) { if (!closed) total.Text = "评分已确认，学习统计暂未刷新。"; }
                finally { ShowCard(next); }
            }
            foreach (var (key, name) in new[] { ("again", "再来"), ("hard", "较难"), ("good", "记得"), ("easy", "熟练") })
            {
                var interval = card["intervals"]![key]!.GetValue<int>();
                ratings.Children.Add(ActionButton(name + (interval == 0 ? " · 10 分钟" : $" · {interval} 天"), async () =>
                {
                    ratings.IsEnabled = false;
                    await Finish(await queue.Grade(key, lifetime.Token));
                }));
            }
        }
        try { ShowCard(await DailyReview.Open(Api, lifetime.Token)); }
        catch (Service.RequestRejected ex) when (ex.Status == System.Net.HttpStatusCode.ServiceUnavailable)
        {
            view.Children.Add(Caption("每日材料复习暂不可用，仍可打开收藏复习。"));
        }
        catch (System.IO.IOException ex) { view.Children.Add(Caption(ex.Message)); }
        win.ShowDialog();
    }

    async Task Favorites(Window owner)
    {
        using var lifetime = new CancellationTokenSource();
        var token = lifetime.Token;
        void Cancel(object? _, EventArgs __) => lifetime.Cancel();
        owner.Closed += Cancel;
        try
        {
            var round = await FavoriteReview.Open(Api, token);
            if (token.IsCancellationRequested) return;
            if (round.Cards.Count == 0)
            {
                MessageBox.Show(owner, "先在翻译历史中标星，再开始复习。");
                return;
            }
            await round.Start(token);
            if (token.IsCancellationRequested) return;
            var view = new StackPanel { Margin = new Thickness(28) };
            var win = Dialog("收藏复习", Scroll(view), 680, 520, owner);
            win.Closed += Cancel;

            async Task Update(Func<CancellationToken, Task> change)
            {
                view.IsEnabled = false;
                try
                {
                    await change(token);
                    if (!token.IsCancellationRequested) ShowRound();
                }
                finally { if (!token.IsCancellationRequested) view.IsEnabled = true; }
            }

            void ShowRound()
            {
                view.Children.Clear();
                if (round.Blocked is string blocked)
                {
                    view.Children.Add(Caption(blocked, 18));
                    return;
                }
                if (round.Unconfirmed)
                {
                    view.Children.Add(Caption("进度未确认。可核对保存结果，或关闭窗口并重新打开复习。", 18));
                    view.Children.Add(ActionButton("核对保存结果", () => Update(round.Confirm)));
                    return;
                }
                if (!round.Persistent) view.Children.Add(Caption("临时复习进度仅在此窗口有效。"));
                if (round.Current is not { } card)
                {
                    view.Children.Add(Caption("本轮完成", 22));
                    var retry = round.Cards.Count(c => c.Grade == "retry");
                    if (retry > 0) view.Children.Add(ActionButton($"重练 {retry} 条", () => Update(round.Retry)));
                    return;
                }
                view.Children.Add(Caption(card.Source, 22));
                var answer = Caption(card.Translation, 18);
                answer.Visibility = Visibility.Collapsed;
                view.Children.Add(ActionButton("查看译文", () =>
                {
                    answer.Visibility = Visibility.Visible;
                    return Task.CompletedTask;
                }));
                view.Children.Add(answer);
                foreach (var (key, label) in new[] { ("known", "记得"), ("retry", "再练") })
                    view.Children.Add(ActionButton(label, () => Update(ct => round.Grade(card, key, ct))));
            }
            ShowRound();
            win.ShowDialog();
        }
        finally { owner.Closed -= Cancel; }
    }
}
