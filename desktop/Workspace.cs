using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Threading;
using System.Text.Json.Nodes;

namespace TranslateCraft;

public partial class Shell
{
    bool sourceLastFocused;
    string importedOrigin = "web";
    string pendingSelection = "";

    bool CanReplace(Window owner, bool editingSource = false) =>
        (Source.Text.Length == 0 && Target.Text.Length == 0 && edits.Count == 0) ||
        MessageBox.Show(owner, editingSource ? "修改原文会清空现有译文和未保存的编辑。继续吗？" :
            "这会清空当前原文和所有译文版本的未保存编辑。继续吗？",
            "替换工作台内容", MessageBoxButton.YesNo, MessageBoxImage.Warning, MessageBoxResult.No) == MessageBoxResult.Yes;

    internal void OfferSelection(string text)
    {
        pendingSelection = text;
        OfferText.Text = text.ReplaceLineEndings(" ");
        OfferText.ToolTip = text.Length > 500 ? text[..500] + "…" : text;
        Offer.Visibility = Visibility.Visible;
        if (!IsVisible || WindowState == WindowState.Minimized) Reveal();
    }

    void ClearOffer()
    {
        pendingSelection = OfferText.Text = "";
        OfferText.ToolTip = null;
        Offer.Visibility = Visibility.Collapsed;
    }

    void AcceptOffer()
    {
        var text = pendingSelection;
        if (text.Length == 0 || !CanReplace(this) || text != pendingSelection) return;
        ShowLab(false);
        direction = "auto";
        Source.Text = text;
        Reset();
        importedOrigin = "extension";
        Source.Focus();
        Source.SelectAll();
        ClearOffer();
    }

    DispatcherTimer? libraryDebounce;
    TextBox? libraryQuery;
    int libraryRevision, librarySelection;

    void LeaveLibrary()
    {
        libraryRevision++;
        librarySelection++;
        libraryDebounce?.Stop();
    }

    async Task ShowLibrary()
    {
        if (hud) return;
        if (!Api.Ready) { Report("本机服务未连接"); return; }
        if (currentView == ShellView.Library && libraryQuery != null)
        {
            libraryQuery.Focus();
            libraryQuery.SelectAll();
            return;
        }
        StopLab();
        LeaveLibrary();

        var editor = !Target.IsReadOnly && !sourceLastFocused ? Target : Source;
        var before = editor.Text;
        int start = editor.SelectionStart, length = editor.SelectionLength, caret = editor.CaretIndex;
        var destination = editor == Source ? "原文" : "译文";

        var shell = new DockPanel();
        var headerActions = new List<UIElement>
        {
            ActionButton("词书中心", () => Books(this)),
            ActionButton("定稿版本", () => Run("final")),
            ActionButton("材料管理", () => Run("materials")),
            ActionButton("历史管理", () => Run("history")),
            ActionButton("返回工作台", () => { SwitchView(ShellView.Home); Source.Focus(); return Task.CompletedTask; })
        };
        var header = ViewHeader("个人资料库", "检索与管理", headerActions.ToArray());
        DockPanel.SetDock(header, Dock.Top);
        shell.Children.Add(header);

        var root = new DockPanel { Margin = new Thickness(38, 16, 38, 14) };
        shell.Children.Add(root);
        void DockItem(UIElement child, Dock side)
        {
            DockPanel.SetDock(child, side);
            root.Children.Add(child);
        }

        var filters = new WrapPanel { Margin = new Thickness(0, 0, 0, 14), VerticalAlignment = VerticalAlignment.Center };
        DockItem(filters, Dock.Top);
        var query = Field();
        query.Width = 320;
        query.Padding = new Thickness(10, 0, 10, 0);
        query.VerticalScrollBarVisibility = ScrollBarVisibility.Disabled;
        query.TextWrapping = TextWrapping.NoWrap;
        query.MaxLength = 500;
        query.ToolTip = "搜索原文、译文或主题 · Enter 搜索";
        libraryQuery = query;
        filters.Children.Add(query);

        int typeIndex = 0, originIndex = 0, dayIndex = 0;
        string[] kinds = ["", "final", "sentence", "expression", "word", "grammar", "mistake", "history"];
        string[] typeLabels = ["全部类型", "定稿", "例句", "表达", "生词", "语法点", "错题", "历史"];
        string[] originLabels = ["全部来源", "工作台", "悬浮窗", "浏览器扩展"];
        string[] dayLabels = ["全部时间", "24 小时内", "近 7 天", "近 30 天"];

        var pages = new WrapPanel { Margin = new Thickness(0, 10, 0, 0), VerticalAlignment = VerticalAlignment.Center };
        DockItem(pages, Dock.Bottom);

        var list = new ListBox
        {
            Background = Brushes.Transparent,
            BorderThickness = new Thickness(0),
            Padding = new Thickness(4)
        };
        ScrollViewer.SetHorizontalScrollBarVisibility(list, ScrollBarVisibility.Disabled);
        var listCard = new Border
        {
            Width = 335,
            CornerRadius = new CornerRadius(10),
            BorderThickness = new Thickness(1),
            Child = list
        };
        listCard.SetResourceReference(Border.BackgroundProperty, "Side");
        listCard.SetResourceReference(Border.BorderBrushProperty, "Line");
        DockItem(listCard, Dock.Left);
        root.SizeChanged += (_, _) =>
        {
            if (root.ActualWidth > 0)
                listCard.Width = Math.Clamp(root.ActualWidth * .33, 240, 360);
        };

        var preview = new StackPanel { Margin = new Thickness(24, 0, 0, 0) };
        root.Children.Add(Scroll(preview));
        var status = Caption("", 13);
        status.SetResourceReference(ForegroundProperty, "Muted");
        status.Margin = new Thickness(10, 0, 0, 0);
        status.VerticalAlignment = VerticalAlignment.Center;

        int page = 0;
        var debounce = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(230) };
        libraryDebounce = debounce;

        void Insert(string value, bool replace)
        {
            if (before != editor.Text || editor.IsReadOnly)
                throw new InvalidOperationException("编辑区已变化，请重新打开资料库。");
            if (editor == Source && (Target.Text.Length > 0 || edits.Count > 0 || result != null) && !CanReplace(this, true)) return;
            SwitchView(ShellView.Home);
            editor.Focus();
            int pos = replace ? start : caret;
            editor.Select(pos, replace ? length : 0);
            editor.SelectedText = value;
            editor.Select(pos + value.Length, 0);
        }

        void AddText(string label, string value)
        {
            if (value.Length == 0) return;
            preview.Children.Add(Caption(label, 15));
            var box = Field(value, 86);
            box.IsReadOnly = true;
            box.TextWrapping = TextWrapping.Wrap;
            box.VerticalScrollBarVisibility = ScrollBarVisibility.Auto;
            box.VerticalContentAlignment = VerticalAlignment.Top;
            preview.Children.Add(box);
            var actions = new WrapPanel { Margin = new Thickness(0, 4, 0, 6) };
            preview.Children.Add(actions);
            actions.Children.Add(ActionButton("复制", () => { CopyText(value); return Task.CompletedTask; }));
            actions.Children.Add(ActionButton("插入" + destination + "光标处", () => { Insert(value, false); return Task.CompletedTask; }, label == "译文 / 内容"));
            if (length > 0) actions.Children.Add(ActionButton("替换" + destination + "选区", () => { Insert(value, true); return Task.CompletedTask; }));
        }

        string Label(string kind) => typeLabels[Array.IndexOf(kinds, kind)];

        async Task Preview(int token)
        {
            preview.Children.Clear();
            if (list.SelectedItem is not ListBoxItem { Tag: JsonNode row }) return;
            var kind = row["kind"]!.ToString();
            var id = row["id"]!.GetValue<long>();
            bool Visible() => token == librarySelection && currentView == ShellView.Library;
            var (item, enrollment) = await MaterialEditor.Preview(Api, kind, id);
            if (!Visible()) return;
            if (item == null) { preview.Children.Add(Caption("此条目已删除，请刷新。")); return; }
            var channels = item["channels"]!.ToString().Replace("extension", "浏览器扩展").Replace("web", "工作台").Replace("hud", "悬浮窗");
            var date = DateTimeOffset.FromUnixTimeMilliseconds(item["updated_at"]!.GetValue<long>()).LocalDateTime;
            preview.Children.Add(Caption($"{Label(kind)}   ·   {date:yyyy.MM.dd HH:mm}   {channels}", 18));
            AddText("原文", item["source_text"]!.ToString());
            AddText("译文 / 内容", item["content"]!.ToString());
            if (kind == "history") return;
            var tools = new WrapPanel { Margin = new Thickness(0, 10, 0, 0) };
            preview.Children.Add(tools);
            tools.Children.Add(ActionButton("编辑与版本", async () =>
            {
                var material = await MaterialEditor.Open(Api, kind, id);
                if (token != librarySelection || currentView != ShellView.Library) return;
                EditMaterial(this, kind, material);
                if (currentView == ShellView.Library) await Load(page);
            }));
            var english = item["direction"]!.ToString() == "zh2en" ? item["content"]!.ToString() : item["source_text"]!.ToString();
            if (english.Length is > 0 and <= 500)
                tools.Children.Add(ActionButton("跟读", () =>
                {
                    StartLesson(english, item["id"]?.GetValue<int>(), kind, item["current_version"]?.GetValue<int>());
                    return Task.CompletedTask;
                }));
            var enrollmentActions = new WrapPanel { IsEnabled = enrollment != null };
            var feedback = Caption(enrollment == null ? "无法确认材料版本。刷新资料库后可重新尝试加入练习。" : "", 13);
            preview.Children.Add(enrollmentActions);
            preview.Children.Add(feedback);
            foreach (var (title, mode) in new[] { ("加入听写", "dictation"), ("加入复述", "recall") })
                enrollmentActions.Children.Add(ActionButton(title, async () =>
                {
                    if (!Visible() || enrollment == null || enrollment.Blocked) return;
                    enrollmentActions.IsEnabled = false;
                    feedback.Text = "";
                    try
                    {
                        await enrollment.Enroll(mode);
                        if (Visible()) feedback.Text = "已" + title + " · 可切换到今日学习开始练习";
                    }
                    catch (IOException error) { if (Visible()) feedback.Text = error.Message; }
                    finally { enrollmentActions.IsEnabled = !enrollment.Blocked; }
                }));
        }

        var prev = new Button { Content = "上一页" };
        var next = new Button { Content = "下一页" };
        pages.Children.Add(prev); pages.Children.Add(next); pages.Children.Add(status);

        async Task Load(int number)
        {
            debounce.Stop();
            int token = ++libraryRevision;
            list.Items.Clear();
            preview.Children.Clear();
            status.Text = "搜索中…";
            prev.Visibility = next.Visibility = Visibility.Collapsed;
            try
            {
                var data = await Api.Request("/api/materials", new
                {
                    action = "library",
                    query = query.Text,
                    kind = kinds[typeIndex],
                    origin = new[] { "", "web", "hud", "extension" }[originIndex],
                    days = new[] { 0, 1, 7, 30 }[dayIndex],
                    offset = number * 20
                });
                if (token != libraryRevision || currentView != ShellView.Library) return;
                page = number;
                foreach (var item in data["items"]!.AsArray())
                {
                    string Short(string key) => item![key]!.ToString().ReplaceLineEndings(" ");
                    var lines = new StackPanel { Margin = new Thickness(6, 5, 6, 5) };
                    lines.Width = Math.Max(140, listCard.Width - 42);
                    var title = new TextBlock { Text = Label(Short("kind")) + "    " + Short("source_text"), FontSize = 14, FontWeight = FontWeights.Medium, TextTrimming = TextTrimming.CharacterEllipsis };
                    title.SetResourceReference(ForegroundProperty, "Ink");
                    var sub = new TextBlock { Text = Short("content"), FontSize = 13, TextTrimming = TextTrimming.CharacterEllipsis, Margin = new Thickness(0, 4, 0, 0) };
                    sub.SetResourceReference(ForegroundProperty, "Muted");
                    lines.Children.Add(title);
                    lines.Children.Add(sub);
                    var row = new ListBoxItem { Tag = item, Content = lines };
                    row.SetResourceReference(ForegroundProperty, "Ink");
                    list.Items.Add(row);
                }
                prev.Visibility = page > 0 ? Visibility.Visible : Visibility.Collapsed;
                next.Visibility = data["more"]!.GetValue<bool>() ? Visibility.Visible : Visibility.Collapsed;
                status.Text = list.Items.Count == 0 ? "没有匹配资料，试试其他关键词或筛选范围" : $"第 {page + 1} 页    ·    定稿优先    ·    插入位置为{destination}";
                if (list.Items.Count > 0) list.SelectedIndex = 0;
            }
            catch (Exception ex) { if (token == libraryRevision) status.Text = ex.Message; }
        }

        Button FilterMenu(string[] labels, Func<int> getIndex, Action<int> setIndex)
        {
            var btn = new Button
            {
                Content = labels[getIndex()] + "  ⌄",
                Margin = new Thickness(8, 2, 0, 2),
                Padding = new Thickness(12, 8, 12, 8)
            };
            btn.SetResourceReference(BackgroundProperty, "Side");
            var menu = new ContextMenu { PlacementTarget = btn, Placement = System.Windows.Controls.Primitives.PlacementMode.Bottom };
            for (int i = 0; i < labels.Length; i++)
            {
                int idx = i;
                var mi = new MenuItem { Header = labels[i] };
                mi.Click += async (_, _) =>
                {
                    setIndex(idx);
                    btn.Content = labels[idx] + "  ⌄";
                    await Load(0);
                };
                menu.Items.Add(mi);
            }
            btn.Click += (_, _) => menu.IsOpen = true;
            filters.Children.Add(btn);
            return btn;
        }

        FilterMenu(typeLabels, () => typeIndex, i => typeIndex = i);
        FilterMenu(originLabels, () => originIndex, i => originIndex = i);
        FilterMenu(dayLabels, () => dayIndex, i => dayIndex = i);
        var searchBtn = ActionButton("搜索", () => Load(0), true);
        searchBtn.Margin = new Thickness(8, 2, 0, 2);
        filters.Children.Add(searchBtn);

        prev.Click += async (_, _) => await Load(page - 1);
        next.Click += async (_, _) => await Load(page + 1);
        list.SelectionChanged += async (_, _) =>
        {
            int token = ++librarySelection;
            try { await Preview(token); }
            catch (Exception ex)
            {
                if (token == librarySelection && currentView == ShellView.Library) status.Text = ex.Message;
            }
        };
        debounce.Tick += async (_, _) => await Load(0);
        query.TextChanged += (_, _) => { libraryRevision++; list.Items.Clear(); debounce.Stop(); debounce.Start(); };
        query.KeyDown += async (_, e) => { if (e.Key == Key.Enter) { e.Handled = true; await Load(0); } };

        LibraryHost.Content = shell;
        SwitchView(ShellView.Library);
        query.Focus();
        await Load(0);
    }
}
