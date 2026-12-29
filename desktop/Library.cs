using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;

namespace TranslateCraft;

public partial class Shell
{
    async Task SaveMaterial(string action)
    {
        var final = action == "save";
        if (action != "add" && result == null) { Report("请先完成翻译"); return; }
        var english = action == "add" ? expression : English.Trim();
        var kind = final ? "final" : Word(english) ? "word" : action == "add" ? "expression" : "sentence";
        var source_text = final ? result!["source_text"]!.ToString() : english;
        var content = final ? Target.Text : action == "add" ? meaning : Chinese;
        var dir = final ? result!["direction"]!.ToString() : "en2zh";
        var payload = new
        {
            action = final ? "save" : "capture",
            origin = hud ? "hud" : importedOrigin,
            kind,
            source_text,
            direction = dir,
            content,
            generated = Generated,
            model = result?["model"]?.ToString(),
            gear,
            us = action == "add" ? phonetic : "",
            variant = Variants is { Count: > 0 } v ? v[variant]!["label"]!.ToString() : "即译"
        };
        if (!final)
        {
            var capture = await Api.Request("/api/materials", payload);
            Report(capture["created"]!.GetValue<bool>() ? "已收录至个人材料库" : "已收录，保留原有笔记");
            return;
        }
        var response = await Api.Request("/api/materials", new { action = "get", kind, source_text, direction = dir });
        var version = response["material"]?["current_version"]?.GetValue<int>() ?? 0;
        if (version > 0 && MessageBox.Show(this, "已有定稿，是否追加新版本？", "保存定稿", MessageBoxButton.YesNo) != MessageBoxResult.Yes) return;
        var body = System.Text.Json.JsonSerializer.SerializeToNode(payload)!;
        body["base"] = version;
        await Api.Request("/api/materials", body);
        Report("已保存至个人定稿");
    }

    async Task Browse(string mode)
    {
        bool history = mode == "history";
        string kind = mode == "materials" ? "word" : "final";
        var window = new Window
        {
            Owner = this,
            Width = 700,
            Height = 590,
            WindowStartupLocation = WindowStartupLocation.CenterOwner,
            Title = history ? "翻译历史" : mode == "final" ? "个人定稿" : "个人材料库",
            Background = Background,
            Foreground = Foreground,
            FontFamily = FontFamily,
            FontSize = 14
        };
        var panel = new DockPanel { Margin = new Thickness(24) };
        window.Content = panel;
        var search = new TextBox { Background = (System.Windows.Media.Brush)FindResource("Side"), Padding = new Thickness(10), AcceptsReturn = false, MaxLength = 500 };
        var bar = new DockPanel();
        var go = new Button { Content = "搜索" };
        DockPanel.SetDock(go, Dock.Right);
        bar.Children.Add(go);
        bar.Children.Add(search);
        DockPanel.SetDock(bar, Dock.Top);
        panel.Children.Add(bar);
        var types = new WrapPanel { Margin = new Thickness(0, 10, 0, 10) };
        DockPanel.SetDock(types, Dock.Top);
        panel.Children.Add(types);
        var historyNotice = new TextBlock { TextWrapping = TextWrapping.Wrap };
        if (history)
        {
            DockPanel.SetDock(historyNotice, Dock.Bottom);
            panel.Children.Add(historyNotice);
        }
        var list = new StackPanel();
        panel.Children.Add(new ScrollViewer { Content = list, VerticalScrollBarVisibility = ScrollBarVisibility.Auto });
        using var lifetime = new CancellationTokenSource();
        var token = lifetime.Token;
        window.Closed += (_, _) => lifetime.Cancel();
        int revision = 0;
        bool starredOnly = false;
        bool historyWriting = false;
        Button? clearHistory = null;
        HistoryPage? displayedHistory = null;
        string requestedHistoryQuery = "";
        int requestedHistoryPage = 1;

        void UpdateHistoryControls()
        {
            if (clearHistory != null) clearHistory.IsEnabled = !historyWriting && displayedHistory?.CanChange == true;
            if (history) list.IsEnabled = !historyWriting;
        }

        bool CanChange(HistoryPage snapshot) => !token.IsCancellationRequested && window.IsVisible &&
            !historyWriting && snapshot.CanChange && ReferenceEquals(displayedHistory, snapshot);

        async Task ChangeHistory(HistoryPage snapshot, int page, Func<Task<HistoryChange>> mutate)
        {
            if (!CanChange(snapshot)) return;
            historyWriting = true;
            historyNotice.Text = "正在修改历史记录…";
            UpdateHistoryControls();
            try
            {
                var outcome = await mutate();
                if (token.IsCancellationRequested) return;
                // A search made during a save may have read before the commit.
                // Refresh the latest requested view before enabling writes again.
                var refreshPage = requestedHistoryPage;
                if (ReferenceEquals(displayedHistory, snapshot))
                    refreshPage = outcome == HistoryChange.Stale ? 1 : page;
                await Load(refreshPage, requestedHistoryQuery);
                if (!token.IsCancellationRequested) historyNotice.Text = outcome switch
                {
                    HistoryChange.Applied => "历史记录已更新。",
                    HistoryChange.Missing => "该条记录已不存在。",
                    HistoryChange.Stale => "本机服务已重启，未修改记录。请核对当前列表后重试。",
                    HistoryChange.Unsupported => "本机服务版本不支持安全修改历史记录，请更新服务。",
                    _ => "历史操作结果未确认。请核对列表后再决定是否操作。"
                };
            }
            catch (OperationCanceledException) when (token.IsCancellationRequested) { }
            finally
            {
                historyWriting = false;
                if (!token.IsCancellationRequested) UpdateHistoryControls();
            }
        }

        async Task Load(int page = 1, string? previousQuery = null)
        {
            if (token.IsCancellationRequested) return;
            int id = ++revision;
            displayedHistory = null;
            UpdateHistoryControls();
            list.Children.Clear();
            var query = previousQuery ?? search.Text.Trim();
            if (history)
            {
                requestedHistoryQuery = query;
                requestedHistoryPage = page;
            }
            try
            {
                var snapshot = history ? await HistoryPage.Load(Api, query, page, starredOnly, token) : null;
                var data = history ? null :
                    await Api.Request("/api/materials", new { action = "search", kind, query, offset = (page - 1) * 20 }, token);
                if (id != revision || token.IsCancellationRequested) return;
                foreach (var item in snapshot?.Items ?? data!["items"]!.AsArray())
                {
                    var title = item!["source_text"] + "\n" + (history ? item["translation"] : item["content"]);
                    var row = new Button
                    {
                        HorizontalContentAlignment = HorizontalAlignment.Stretch,
                        Padding = new Thickness(10),
                        Content = new TextBlock { Text = title, TextWrapping = TextWrapping.Wrap, MaxHeight = 80, TextTrimming = TextTrimming.CharacterEllipsis }
                    };
                    row.Click += async (_, _) =>
                    {
                        try
                        {
                            if (history)
                            {
                                if (!CanReplace(window)) return;
                                window.Close();
                                SwitchView(ShellView.Home);
                                direction = "auto";
                                Source.Text = item["source_text"]!.ToString();
                                Reset();
                                Present(item);
                            }
                            else
                            {
                                var detail = await Api.Request("/api/materials", new { action = "get", kind, id = item["id"]!.GetValue<int>() });
                                var material = detail["material"]!;
                                if (id != revision || !window.IsVisible) return;
                                EditMaterial(window, kind, material);
                                await Load(page);
                            }
                        }
                        catch (Exception ex) { Report(ex.Message); }
                    };
                    if (snapshot != null)
                    {
                        var box = new DockPanel();
                        bool marked = item["starred"]!.GetValue<bool>();
                        var star = ActionButton(marked ? "★" : "☆", () => ChangeHistory(snapshot, page,
                            () => snapshot.Star(item, !marked, token)));
                        var remove = ActionButton("删除", async () =>
                        {
                            if (!CanChange(snapshot)) return;
                            if (MessageBox.Show(window, "删除此条翻译记录？", "删除", MessageBoxButton.YesNo) != MessageBoxResult.Yes) return;
                            await ChangeHistory(snapshot, page, () => snapshot.Delete(item, token));
                        });
                        star.IsEnabled = remove.IsEnabled = snapshot.CanChange;
                        DockPanel.SetDock(remove, Dock.Right);
                        box.Children.Add(remove); box.Children.Add(star); box.Children.Add(row);
                        list.Children.Add(box);
                    }
                    else list.Children.Add(row);
                }
                if (list.Children.Count == 0) list.Children.Add(new TextBlock { Text = "暂无匹配记录" });
                if (page > 1) PageButton("上一页", page - 1);
                if ((snapshot?.HasMore ?? data?["has_more"]?.GetValue<bool>()) == true) PageButton("下一页", page + 1);
                displayedHistory = snapshot;
                if (snapshot is { CanChange: false }) historyNotice.Text = "请更新本机服务以修改历史记录。";
                UpdateHistoryControls();
            }
            catch (Exception ex)
            {
                if (id == revision && !token.IsCancellationRequested)
                    list.Children.Add(new TextBlock { Text = ex.Message, TextWrapping = TextWrapping.Wrap });
            }
        }
        void PageButton(string label, int page)
        {
            var button = new Button { Content = label };
            button.Click += async (_, _) => await Load(page);
            list.Children.Add(button);
        }
        if (mode == "materials")
        {
            foreach (var (label, key) in new[] { ("生词", "word"), ("例句", "sentence"), ("表达", "expression"), ("语法", "grammar"), ("错题", "mistake") })
            {
                var b = new Button { Content = label };
                b.Click += async (_, _) => { kind = key; window.Title = "个人材料库 · " + label; await Load(); };
                types.Children.Add(b);
            }
            types.Children.Add(ActionButton("＋ 新建", async () => { EditMaterial(window, kind, null); await Load(); }));
            types.Children.Add(ActionButton("词书中心", async () => { await Books(window); await Load(); }));
        }
        if (history)
        {
            var filter = new CheckBox { Content = "仅看收藏", Foreground = Foreground, Margin = new Thickness(6, 10, 16, 0) };
            filter.Click += async (_, _) => { starredOnly = filter.IsChecked == true; await Load(); };
            types.Children.Add(filter);
            clearHistory = new Button { Content = "清空未收藏", IsEnabled = false };
            clearHistory.Click += async (_, _) =>
            {
                if (displayedHistory is not { } snapshot || !CanChange(snapshot)) return;
                if (MessageBox.Show(window, "将删除所有页的未收藏记录，包括未显示的条目。继续吗？", "清空未收藏", MessageBoxButton.YesNo, MessageBoxImage.Warning, MessageBoxResult.No) != MessageBoxResult.Yes) return;
                await ChangeHistory(snapshot, 1, () => snapshot.ClearUnstarred(token));
            };
            types.Children.Add(clearHistory);
        }
        go.Click += async (_, _) => await Load();
        search.KeyDown += async (_, e) => { if (e.Key == Key.Enter) await Load(); };
        window.Loaded += async (_, _) => { search.Focus(); await Load(); };
        window.ShowDialog();
    }
}
