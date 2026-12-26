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

    void Library()
    {
        var editor = !Target.IsReadOnly && !sourceLastFocused ? Target : Source;
        var before = editor.Text;
        int start = editor.SelectionStart, length = editor.SelectionLength, caret = editor.CaretIndex;
        var destination = editor == Source ? "原文" : "译文";
        var root = new DockPanel { Margin = new Thickness(24) };
        var frame = new Border { Background = (Brush)FindResource("Paper"), Child = root };
        var win = Dialog("个人资料库", frame, 990, 700);
        win.MinWidth = Math.Min(700, SystemParameters.WorkArea.Width);
        win.MinHeight = Math.Min(480, SystemParameters.WorkArea.Height);
        void DockItem(UIElement child, Dock side)
        {
            DockPanel.SetDock(child, side);
            root.Children.Add(child);
        }
        var footer = new WrapPanel();
        DockItem(footer, Dock.Bottom);
        foreach (var (name, cmd) in new[] { ("定稿版本", "final"), ("材料管理", "materials"), ("历史管理", "history") })
            footer.Children.Add(ActionButton(name, () => { win.Close(); return Run(cmd); }));
        footer.Children.Add(ActionButton("词书中心", () => Books(win)));
        DockItem(Caption("个人资料库    /    搜索原文、译文或主题", 18), Dock.Top);
        var filters = new WrapPanel { Margin = new Thickness(0, 0, 0, 14) };
        DockItem(filters, Dock.Top);
        var query = Field();
        query.Width = 310;
        query.Padding = new Thickness(6, 0, 6, 0);
        query.VerticalScrollBarVisibility = ScrollBarVisibility.Disabled;
        query.TextWrapping = TextWrapping.NoWrap;
        query.MaxLength = 500;
        query.ToolTip = "搜索原文、译文或主题 · Enter 搜索";
        filters.Children.Add(query);
        ComboBox Filter(params string[] labels)
        {
            var box = new ComboBox { ItemsSource = labels, SelectedIndex = 0, Padding = new Thickness(10), Margin = new Thickness(8, 0, 0, 0) };
            filters.Children.Add(box);
            return box;
        }
        string[] kinds = ["", "final", "sentence", "expression", "word", "grammar", "mistake", "history"];
        var types = Filter("全部类型", "定稿", "例句", "表达", "生词", "语法点", "错题", "历史");
        var origins = Filter("全部来源", "工作台", "悬浮窗", "浏览器扩展");
        var days = Filter("全部时间", "24 小时内", "近 7 天", "近 30 天");
        var pages = new WrapPanel();
        DockItem(pages, Dock.Bottom);
        var list = new ListBox { Width = 335, Background = Brushes.Transparent, BorderThickness = new Thickness(0) };
        ScrollViewer.SetHorizontalScrollBarVisibility(list, ScrollBarVisibility.Disabled);
        DockItem(list, Dock.Left);
        win.SizeChanged += (_, _) => list.Width = Math.Clamp(win.ActualWidth * .34, 200, 335);
        var preview = new StackPanel { Margin = new Thickness(22, 0, 0, 0) };
        root.Children.Add(Scroll(preview));
        var status = Caption("");
        int revision = 0, page = 0, selection = 0;
        var debounce = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(230) };
        void Insert(string value, bool replace)
        {
            if (before != editor.Text || editor.IsReadOnly)
                throw new InvalidOperationException("编辑区已变化，请重新打开资料库。");
            if (editor == Source && (Target.Text.Length > 0 || edits.Count > 0 || result != null) && !CanReplace(win, true)) return;
            win.Close();
            ShowLab(false);
            editor.Focus();
            int pos = replace ? start : caret;
            editor.Select(pos, replace ? length : 0);
            editor.SelectedText = value;
            editor.Select(pos + value.Length, 0);
        }
        void AddText(string label, string value)
        {
            if (value.Length == 0) return;
            preview.Children.Add(Caption(label, 16));
            var box = Field(value, 86);
            box.IsReadOnly = true;
            box.TextWrapping = TextWrapping.Wrap;
            box.VerticalScrollBarVisibility = ScrollBarVisibility.Auto;
            box.VerticalContentAlignment = VerticalAlignment.Top;
            preview.Children.Add(box);
            var actions = new WrapPanel();
            preview.Children.Add(actions);
            actions.Children.Add(ActionButton("复制", () => { CopyText(value); return Task.CompletedTask; }));
            actions.Children.Add(ActionButton("插入" + destination + "光标处", () => { Insert(value, false); return Task.CompletedTask; }, label == "译文 / 内容"));
            if (length > 0) actions.Children.Add(ActionButton("替换" + destination + "选区", () => { Insert(value, true); return Task.CompletedTask; }));
        }
        string Label(string kind) => types.Items[Array.IndexOf(kinds, kind)].ToString()!;
        async Task Preview()
        {
            int token = ++selection;
            preview.Children.Clear();
            if (list.SelectedItem is not ListBoxItem { Tag: JsonNode row }) return;
            var kind = row["kind"]!.ToString();
            var id = row["id"];
            var data = await Api.Request("/api/materials", new { action = "library", kind, id });
            if (token != selection || !win.IsVisible) return;
            if (data["items"]!.AsArray().Count == 0) { preview.Children.Add(Caption("此条目已删除，请刷新。")); return; }
            var item = data["items"]![0]!;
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
                var detail = await Api.Request("/api/materials", new { action = "get", kind, id });
                if (token != selection || !win.IsVisible) return;
                if (detail["material"] is JsonNode material) EditMaterial(win, kind, material);
                if (win.IsVisible) await Load(page);
            }));
            var english = item["direction"]!.ToString() == "zh2en" ? item["content"]!.ToString() : item["source_text"]!.ToString();
            if (english.Length is > 0 and <= 500)
                tools.Children.Add(ActionButton("跟读", () =>
                {
                    win.Close();
                    StartLesson(english, item["id"]?.GetValue<int>(), kind, item["current_version"]?.GetValue<int>());
                    return Task.CompletedTask;
                }));
            foreach (var (title, mode) in new[] { ("加入听写", "dictation"), ("加入复述", "recall") })
                tools.Children.Add(ActionButton(title, async () =>
                {
                    await Api.Request("/api/materials", new { action = "enroll", id, @base = item["current_version"], mode });
                    status.Text = "已" + title + " · 在今日学习中开始";
                }));
        }
        var prev = new Button { Content = "上一页" };
        var next = new Button { Content = "下一页" };
        prev.Click += async (_, _) => await Load(page - 1);
        next.Click += async (_, _) => await Load(page + 1);
        pages.Children.Add(prev); pages.Children.Add(next); pages.Children.Add(status);
        async Task Load(int number)
        {
            debounce.Stop();
            int token = ++revision;
            list.Items.Clear();
            status.Text = "搜索中…";
            prev.Visibility = next.Visibility = Visibility.Collapsed;
            try
            {
                var data = await Api.Request("/api/materials", new
                {
                    action = "library",
                    query = query.Text,
                    kind = kinds[types.SelectedIndex],
                    origin = new[] { "", "web", "hud", "extension" }[origins.SelectedIndex],
                    days = new[] { 0, 1, 7, 30 }[days.SelectedIndex],
                    offset = number * 20
                });
                if (token != revision || !win.IsVisible) return;
                page = number;
                foreach (var item in data["items"]!.AsArray())
                {
                    string Short(string key) => item![key]!.ToString().ReplaceLineEndings(" ");
                    var lines = new StackPanel { Margin = new Thickness(6) };
                    lines.Width = Math.Max(140, list.Width - 58);
                    var title = new TextBlock { Text = Label(Short("kind")) + "    " + Short("source_text"), FontSize = 15, TextTrimming = TextTrimming.CharacterEllipsis };
                    lines.Children.Add(title);
                    lines.Children.Add(new TextBlock { Text = Short("content"), TextTrimming = TextTrimming.CharacterEllipsis, Margin = new Thickness(0, 5, 0, 0), Opacity = .76 });
                    list.Items.Add(new ListBoxItem { Tag = item, Content = lines, Foreground = win.Foreground });
                }
                prev.Visibility = page > 0 ? Visibility.Visible : Visibility.Collapsed;
                next.Visibility = data["more"]!.GetValue<bool>() ? Visibility.Visible : Visibility.Collapsed;
                status.Text = list.Items.Count == 0 ? "没有匹配资料，试试其他关键词或筛选范围" : $"第 {page + 1} 页    ·    定稿优先    ·    插入位置为{destination}";
                if (list.Items.Count > 0) list.SelectedIndex = 0;
            }
            catch (Exception ex) { if (token == revision) status.Text = ex.Message; }
        }
        list.SelectionChanged += async (_, _) => { try { await Preview(); } catch (Exception ex) { status.Text = ex.Message; } };
        filters.Children.Add(ActionButton("搜索", () => Load(0), true));
        debounce.Tick += async (_, _) => await Load(0);
        query.TextChanged += (_, _) => { revision++; list.Items.Clear(); debounce.Stop(); debounce.Start(); };
        query.KeyDown += async (_, e) => { if (e.Key == Key.Enter) { e.Handled = true; await Load(0); } };
        foreach (var box in new[] { types, origins, days }) box.SelectionChanged += async (_, _) => await Load(0);
        win.Loaded += async (_, _) => { query.Focus(); await Load(0); };
        win.Closed += (_, _) => { revision++; selection++; debounce.Stop(); };
        win.ShowDialog();
    }
}
