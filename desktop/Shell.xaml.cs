using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Runtime.InteropServices;

namespace TranslateCraft;

public partial class Shell : Window
{
    readonly App app;
    readonly bool hud;
    Service Api => app.Api;
    bool pinned;
    [DllImport("user32.dll")] static extern bool GetCursorPos(out System.Drawing.Point point);
    [DllImport("user32.dll")] static extern IntPtr MonitorFromPoint(System.Drawing.Point point, uint flags);
    [StructLayout(LayoutKind.Sequential)]
    struct Monitor { public int Size; public System.Drawing.Rectangle Bounds, Work; public int Flags; }
    [DllImport("user32.dll", EntryPoint = "GetMonitorInfoW")] static extern bool GetMonitorInfo(IntPtr handle, ref Monitor monitor);
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr hwnd, IntPtr after, int x, int y, int w, int h, int flags);

    internal Shell(App application, bool compact)
    {
        app = application;
        hud = compact;
        InitializeComponent();
        Sidebar.Visibility = Header.Visibility = Study.Visibility = SourceTools.Visibility =
            Save.Visibility = hud ? Visibility.Collapsed : Visibility.Visible;
        HudHeader.Visibility = OpenDesk.Visibility = Read.Visibility = hud ? Visibility.Visible : Visibility.Collapsed;
        if (hud)
        {
            WindowStyle = WindowStyle.None;
            ResizeMode = ResizeMode.NoResize;
            WindowStartupLocation = WindowStartupLocation.Manual;
            ShowInTaskbar = false;
            AllowsTransparency = true;
            Background = Brushes.Transparent;
            Topmost = true;
            Width = 564;
            Height = double.NaN;
            SizeToContent = SizeToContent.Height;
            Frame.CornerRadius = new CornerRadius(16);
            Frame.SetResourceReference(Border.BorderBrushProperty, "Line");
            Frame.BorderThickness = new Thickness(1);
            Page.Margin = new Thickness(22, 6, 22, 10);
            Column.Width = new GridLength(0);
            Editors.RowDefinitions[0].Height = Row.Height = GridLength.Auto;
            Grid.SetColumn(Output, 0);
            Grid.SetRow(Output, 1);
            Output.BorderThickness = new Thickness(0, 1, 0, 0);
            Output.Padding = new Thickness(0, 12, 0, 0);
            Original.Margin = new Thickness(0, 4, 0, 14);
            Source.MinHeight = 44;
            Source.MaxHeight = 112;
            Target.MinHeight = 65;
            Target.MaxHeight = Choices.MaxHeight = 280;
            Source.FontFamily = Target.FontFamily = FontFamily;
            Source.FontSize = 18;
            Target.FontSize = 20;
            TextBlock.SetLineHeight(Source, 28);
            TextBlock.SetLineHeight(Target, 31);
            Source.SetResourceReference(ForegroundProperty, "Muted");
            Hint.Text = "输入原文，按 Enter 翻译";
            OutputHint.Text = "等待翻译";
            Copy.Style = (Style)FindResource("Primary");
            Copy.Content = "复制 ↵";
        }
        else
        {
            MinWidth = 974;
            MinHeight = Math.Min(716, SystemParameters.WorkArea.Height);
            Width = Math.Min(Width, SystemParameters.WorkArea.Width);
            Height = Math.Min(Height, SystemParameters.WorkArea.Height);
            SizeChanged += (_, _) =>
            {
                Editors.Height = Math.Clamp(ActualHeight * .36, 180, 420);
                Landscape.Height = Math.Clamp(ActualHeight - 594, 55, 255);
            };
            Editors.Height = 300;
            NavItem("互译工作台", "home", "\uE8C1");
            NavItem("个人资料库", "library", "\uE8F1");
            var label = new TextBlock { Text = "学习中心", Margin = new Thickness(16, 20, 0, 10), FontSize = 12 };
            label.SetResourceReference(ForegroundProperty, "Muted");
            Nav.Children.Add(label);
            NavItem("今日学习", "today", "\uE72C");
            NavItem("发音实验室", "lab", "\uE9D9");
            AllowDrop = true;
            PreviewDragOver += (_, e) => { if (e.Data.GetDataPresent(DataFormats.FileDrop)) { e.Effects = DragDropEffects.Copy; e.Handled = true; } };
            PreviewDrop += async (_, e) =>
            {
                if (e.Data.GetData(DataFormats.FileDrop) is not string[] { Length: > 0 } files) return;
                e.Handled = true;
                try { await ImportFile(files[0]); } catch (Exception ex) { Report(ex.Message); }
            };
            foreach (var (title, tag) in new[] { ("表达解析", "lookup"), ("音标与朗读", "ipa"), ("句法分析", "grammar"), ("AI 精讲", "ai"), ("语法检查", "proof"), ("追问", "ask"), ("跟读", "practice") })
                Tabs.Children.Add(new Button { Content = title, Tag = tag });
        }
        Source.GotKeyboardFocus += (_, _) => sourceLastFocused = true;
        Target.GotKeyboardFocus += (_, _) => sourceLastFocused = false;
        Source.TextChanged += (_, _) => { importedOrigin = "web"; Reset(); };
        Target.TextChanged += (_, _) => OutputHint.Visibility = Target.Text.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
        Closing += (_, e) =>
        {
            if (app.Quitting) return;
            e.Cancel = true;
            Dismiss();
        };
        Reset();
    }

    void NavItem(string text, string tag, string glyph)
    {
        var stack = new StackPanel { Orientation = Orientation.Horizontal };
        stack.Children.Add(new TextBlock { Text = glyph, FontFamily = new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets"), FontSize = 17, VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 0, 14, 0) });
        stack.Children.Add(new TextBlock { Text = text });
        var button = new Button { Content = stack, Tag = tag, HorizontalContentAlignment = HorizontalAlignment.Left, Padding = new Thickness(15, 11, 15, 11) };
        if (tag == "home")
        {
            button.SetResourceReference(BackgroundProperty, "Accent");
            button.SetResourceReference(ForegroundProperty, "Paper");
        }
        Nav.Children.Add(button);
    }

    internal void Report(string text) { Status.Text = text; Status.ToolTip = text; if (training != null) training.Text = text; }
    internal void Reveal()
    {
        Show();
        if (WindowState == WindowState.Minimized) WindowState = WindowState.Normal;
        Activate();
        Source.Focus();
    }

    void Drag(object sender, MouseButtonEventArgs e)
    {
        if (e.LeftButton == MouseButtonState.Pressed && e.Source is not Button) DragMove();
    }

    void Place()
    {
        if (!IsVisible || !GetCursorPos(out var cursor)) return;
        var monitor = new Monitor { Size = Marshal.SizeOf<Monitor>() };
        if (!GetMonitorInfo(MonitorFromPoint(cursor, 2), ref monitor)) return;
        var bounds = monitor.Work; // native RECT stores right/bottom in Width/Height
        UpdateLayout();
        var dpi = VisualTreeHelper.GetDpi(this);
        int x = Math.Max(bounds.X, Math.Min(cursor.X + 12, bounds.Width - (int)(ActualWidth * dpi.DpiScaleX) - 10));
        int y = Math.Max(bounds.Y, Math.Min(cursor.Y + 18, bounds.Height - (int)(ActualHeight * dpi.DpiScaleY) - 10));
        SetWindowPos(new System.Windows.Interop.WindowInteropHelper(this).Handle, IntPtr.Zero, x, y, 0, 0, 0x15);
    }

    internal void Pop(string text)
    {
        gear = 1;
        direction = "auto";
        Source.Text = text;
        Reset();
        Reveal();
        Place();
        if (text.Length > 0) _ = Run("translate");
        else Report("输入原文后按 Enter 翻译");
    }

    void Dismiss()
    {
        StopLab();
        Cancel();
        if (!hud && !Api.Ready) { app.Quit(); return; }
        Hide();
    }

    void Keys(object sender, KeyEventArgs e)
    {
        var key = e.Key == Key.System ? e.SystemKey : e.Key;
        if (!hud && Keyboard.Modifiers == ModifierKeys.Control && key == Key.K)
        {
            e.Handled = true;
            if (!e.IsRepeat) _ = Run("library");
            return;
        }
        if (LabHost.IsVisible)
        {
            if (!e.IsRepeat) e.Handled = lab?.Shortcut(key) == true;
            else if (key is Key.Space or Key.Enter or Key.D1 or Key.D2) e.Handled = true;
            return;
        }
        if (LibraryHost.IsVisible || TodayHost.IsVisible)
        {
            if (Keyboard.Modifiers == ModifierKeys.None && key == Key.Escape)
            {
                e.Handled = true;
                _ = Run("stop");
            }
            return;
        }
        string? action = (Keyboard.Modifiers, key) switch
        {
            (ModifierKeys.Control, Key.Enter) => "translate",
            (ModifierKeys.Control, Key.R) => "retry",
            (ModifierKeys.Control, Key.P) when hud => "pin",
            (ModifierKeys.Control, Key.K) => "history",
            (ModifierKeys.Control, Key.O) when !hud => "import",
            (ModifierKeys.Alt, Key.M) => "markdown",
            (ModifierKeys.Alt, Key.A) when !hud => "ai",
            (ModifierKeys.Control | ModifierKeys.Shift, Key.S) when !hud => "reverse",
            (ModifierKeys.None, Key.Tab) when hud => gear == 1 ? "polish" : "fast",
            (ModifierKeys.Control, Key.N) when !hud => "new",
            (ModifierKeys.Alt, Key.D) => "swap",
            (ModifierKeys.None, Key.Escape) => hud ? "hide" : "stop",
            (ModifierKeys.None, Key.Enter) when hud => result == null ? "translate" : "copy",
            (ModifierKeys.None, >= Key.D1 and <= Key.D3) when hud && gear == 2 && result != null && !Source.IsKeyboardFocused => "variant" + (key - Key.D1),
            _ => null
        };
        if (action == null) return;
        e.Handled = true;
        _ = Run(action);
    }

    void Clicked(object sender, RoutedEventArgs e)
    {
        if (e.OriginalSource is Button { Tag: string tag }) _ = Run(tag);
    }

    void CopyText(string text)
    {
        if (text.Length == 0) return;
        Clipboard.SetText(text);
        Report("已复制");
    }

    async Task Run(string action)
    {
        try
        {
            if (action == "lab") { ShowLab(true); return; }
            if (action == "stop") StopLab();
            if (action is "home" or "grammar" or "new" or "reverse" or "import" or "lookup" or "ipa" or "ai" or "proof" or "ask") ShowLab(false);
            else if (action is "settings" or "review" or "materials" or "final" or "history") StopLab();
            switch (action)
            {
                case "theme": app.Theme(!app.Dark); return;
                case "exit": app.Quit(); return;
                case "hide": Dismiss(); return;
                case "pin": pinned = !pinned; Pin.SetResourceReference(ForegroundProperty, pinned ? "Accent" : "Muted"); Report(pinned ? "已固定，复制后保留窗口" : "已取消固定"); return;
                case "home": Source.Focus(); return;
                case "ignore": ClearOffer(); return;
                case "accept": AcceptOffer(); return;
                case "new": if (!CanReplace(this)) return; direction = "auto"; gear = 1; Source.Clear(); Reset(); Source.Focus(); return;
                case "input": app.Hud.Pop(""); return;
                case "sourceCopy": CopyText(Source.Text); return;
                case "copy":
                    CopyText(Target.SelectedText.Length > 0 ? Target.SelectedText : Target.Text);
                    if (hud && !pinned && Target.Text.Length > 0) Dismiss();
                    return;
                case "desk":
                case "read":
                    if (!app.Desk.Import(this)) return;
                    if (!pinned) Dismiss();
                    if (action == "read") await app.Desk.Run("lookup");
                    return;
            }
            if (!Api.Ready) { Report("本机服务未连接"); return; }
            if (action.StartsWith("variant"))
            {
                Choose(int.Parse(action[7..]));
                if (hud) await Run("copy");
                return;
            }
            switch (action)
            {
                case "tools":
                    var menu = new ContextMenu();
                    foreach (var (label, name) in new[] { ("导入 Markdown / TXT    Ctrl+O", "import"), ("译文回填互译", "reverse"), ("术语表", "terms"), ("收录语法点", "grammarSave"), ("个人发音词典", "dictionary"), ("学习统计", "learning"), ("进阶工作台", "advanced") })
                    {
                        var item = new MenuItem { Header = label };
                        item.Click += async (_, _) => await Run(name);
                        menu.Items.Add(item);
                    }
                    menu.Placement = System.Windows.Controls.Primitives.PlacementMode.MousePoint;
                    menu.IsOpen = true;
                    break;
                case "reverse":
                    if (Target.Text.Length > 0) { direction = EnglishSource ? "zh2en" : "en2zh"; Source.Text = Target.Text; await Translate("translate"); }
                    break;
                case "import":
                    var file = new Microsoft.Win32.OpenFileDialog { Filter = "Markdown / TXT|*.md;*.txt" };
                    if (file.ShowDialog(this) == true) await ImportFile(file.FileName);
                    break;
                case "markdown": case "proof": Reader(action); break;
                case "ask": Ask(); break;
                case "grammarSave": EditMaterial(this, "grammar", null, English, Detail.Text); break;
                case "terms": await Glossary(this); break;
                case "advanced": Advanced(action); break;
                case "practice": await Training(); break;
                case "dictionary": Pronunciations(); break;
                case "learning": await Statistics(); break;
                case "settings": await Settings(); break;
                case "review": await Review(); break;
                case "library": await ShowLibrary(); break;
                case "today": await ShowToday(); break;
                case "history": case "final": case "materials": await Browse(action); break;
                case "stop": Cancel(); Api.Command("stop"); Report("已停止"); break;
                case "sourceAudio":
                case "audio":
                    var source = action == "sourceAudio";
                    Api.Command("speak", source ? Source.Text : Target.Text, source == EnglishSource ? "en-US" : "zh-CN");
                    break;
                case "save": case "collect": case "add": await SaveMaterial(action); break;
                case "lookup": case "ipa": case "grammar": case "ai": await Analyze(action); break;
                default: await Translate(action); break;
            }
        }
        catch (OperationCanceledException) { }
        catch (Exception ex) { Report(ex.Message); }
    }
}
