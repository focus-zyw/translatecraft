using System.IO;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;
using Microsoft.Web.WebView2.Wpf;
using Microsoft.Win32;

namespace TranslateCraft;

public partial class Shell
{
    // Only the local renderer receives document data. No host objects are exposed.
    WebView2 Surface(Window win, string path, Action send, Action<JsonNode> handle)
    {
        var uri = new Uri(Api.Address, path);
        var web = new WebView2
        {
            CreationProperties = new CoreWebView2CreationProperties
            {
                UserDataFolder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "TranslateCraft", "Reader")
            }
        };
        win.Closed += (_, _) => web.Dispose();
        win.Loaded += async (_, _) =>
        {
            try
            {
                await web.EnsureCoreWebView2Async();
                if (!win.IsVisible) return;
                var core = web.CoreWebView2;
                core.Settings.AreHostObjectsAllowed = false;
                core.Settings.IsStatusBarEnabled = false;
                core.NavigationStarting += (_, e) => e.Cancel = new Uri(e.Uri).GetLeftPart(UriPartial.Path) != uri.GetLeftPart(UriPartial.Path);
                core.NewWindowRequested += (_, e) => e.Handled = true;
                core.WebMessageReceived += (_, e) =>
                {
                    if (new Uri(e.Source).GetLeftPart(UriPartial.Path) != uri.GetLeftPart(UriPartial.Path)) return;
                    try { handle(JsonNode.Parse(e.WebMessageAsJson)!); }
                    catch (Exception ex) { Report(ex.Message); }
                };
                core.NavigationCompleted += (_, e) =>
                {
                    if (e.IsSuccess) send();
                    else win.Title = "加载失败 · " + e.WebErrorStatus;
                };
                core.Navigate(uri.AbsoluteUri);
            }
            catch (Exception ex) { if (win.IsVisible) { win.Close(); Report("WebView2 · " + ex.Message); } }
        };
        return web;
    }

    JsonNode? WorkspaceAnswer()
    {
        var answer = result?.DeepClone();
        if (answer == null) return null;
        if (answer["variants"] is JsonArray variants && variants.Count > 0)
        {
            foreach (var (index, text) in edits)
                if (index < variants.Count) variants[index]!["text"] = text;
            variants[variant]!["text"] = Target.Text;
            answer["translation"] = variants[0]!["text"]!.ToString();
        }
        else answer["translation"] = Target.Text;
        return answer;
    }

    void Advanced(string mode)
    {
        var host = Dialog("TranslateCraft · 学习工具", new Grid(), 1220, 860);
        WebView2? web = null;
        var source = Source.Text;
        var answer = WorkspaceAnswer();
        host.Content = web = Surface(host, "/", () => web!.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(
            new { mode, source, answer })), _ => { });
        host.ShowDialog();
    }

    void Reader(string mode)
    {
        var panel = new DockPanel { Margin = new Thickness(14) };
        var win = Dialog(mode == "proof" ? "Harper · 英文校对" : "Markdown · 阅读", panel, 1060, 740);
        var bar = new WrapPanel();
        DockPanel.SetDock(bar, Dock.Top);
        panel.Children.Add(bar);
        var issues = new StackPanel { Margin = new Thickness(12) };
        var side = Scroll(issues);
        side.Width = 345;
        DockPanel.SetDock(side, Dock.Right);
        if (mode == "proof") panel.Children.Add(side);
        WebView2? web = null;
        bool source = EnglishSource;
        var input = source ? Source : Target;
        string full = input.Text;
        int offset = input.SelectionLength > 0 ? input.SelectionStart : 0;
        string original = input.SelectionLength > 0 ? input.SelectedText : full, draft = original;
        if (mode == "proof" && input.SelectionLength > 0) win.Title += " · 当前选区";
        string text = Target.SelectionLength > 0 ? Target.SelectedText :
            Source.SelectionLength > 0 ? Source.SelectedText : Target.Text.Length > 0 ? Target.Text : Source.Text;
        int revision = 0;
        string dialect = "us";
        void Send()
        {
            if (web?.CoreWebView2 == null) return;
            if (mode == "proof")
            {
                issues.Children.Clear();
                issues.Children.Add(Caption("Harper 正在本地检查…"));
            }
            web.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(new
            {
                mode,
                dark = app.Dark,
                text = mode == "proof" ? draft : text,
                dialect,
                id = ++revision
            }));
        }
        void Receive(JsonNode data)
        {
            if (data["id"] != null && data["id"]!.GetValue<int>() != revision) return;
            if (data["error"] is JsonNode error) { win.Title = error.ToString(); issues.Children.Clear(); issues.Children.Add(Caption(error.ToString())); return; }
            if (mode != "proof") return;
            var rows = data["issues"]!.AsArray();
            issues.Children.Clear();
            issues.Children.Add(Caption($"发现 {rows.Count} 处建议", 19));
            foreach (var issue in rows)
            {
                int start = issue!["start"]!.GetValue<int>(), end = issue["end"]!.GetValue<int>();
                string problem = draft[start..end];
                issues.Children.Add(Caption(problem, 19));
                issues.Children.Add(Caption(issue["message"]!.ToString()));
                var fixes = new WrapPanel();
                foreach (var fix in issue["fixes"]!.AsArray())
                {
                    string value = fix!.ToString();
                    fixes.Children.Add(ActionButton(value.Length == 0 ? "删除" : value, () =>
                    {
                        draft = draft[..start] + value + draft[end..]; Send(); return Task.CompletedTask;
                    }, true));
                }
                fixes.Children.Add(ActionButton("收录错题", () =>
                {
                    EditMaterial(win, "mistake", null, draft, issue["message"]!.ToString()); return Task.CompletedTask;
                }));
                issues.Children.Add(fixes);
            }
        }
        void Switch(string label, Action act) => bar.Children.Add(ActionButton(label, () => { act(); Send(); return Task.CompletedTask; }));
        if (mode == "proof")
        {
            if (string.IsNullOrWhiteSpace(original)) { Report("请先输入英文或完成中译英"); return; }
            Switch("美式", () => dialect = "us");
            Switch("英式", () => dialect = "uk");
            Switch("还原", () => draft = original);
            bar.Children.Add(ActionButton("应用修改", () =>
            {
                if (English != full || EnglishSource != source) throw new Exception("正文已变化，请重新校对。");
                if (draft != original)
                {
                    if (source && result != null && !CanReplace(win, true)) return Task.CompletedTask;
                    input.Select(offset, original.Length);
                    input.SelectedText = draft;
                    input.Select(offset, draft.Length);
                }
                win.Close(); return Task.CompletedTask;
            }, true));
        }
        else
        {
            Switch("原文", () => text = Source.Text);
            Switch("译文", () => text = Target.Text);
            if (!hud) Switch("精读内容", () => text = Detail.Text);
            bar.Children.Add(ActionButton("导出 .md", async () =>
            {
                var file = new SaveFileDialog { Filter = "Markdown|*.md", FileName = "TranslateCraft.md" };
                if (file.ShowDialog(win) == true) await File.WriteAllTextAsync(file.FileName, text);
            }));
        }
        web = Surface(win, "/static/desktop.html", Send, Receive);
        panel.Children.Add(web);
        win.ShowDialog();
    }

    async Task ImportFile(string path)
    {
        if (Path.GetExtension(path).ToLowerInvariant() is not (".txt" or ".md")) throw new IOException("请选择 .md 或 .txt 文件");
        if (new FileInfo(path).Length > 512000) throw new IOException("文件过大，请拆分后导入");
        var text = await File.ReadAllTextAsync(path);
        if (Source.Text.Length > 0 && MessageBox.Show(this, "替换当前原文与译文？", "导入", MessageBoxButton.YesNo) != MessageBoxResult.Yes) return;
        SwitchView(ShellView.Home);
        direction = "auto";
        Source.Text = text;
    }

    void Ask()
    {
        string context = English, translation = Chinese;
        if (context.Trim() == "") { Report("请先输入英文或完成中译英"); return; }
        var panel = new DockPanel { Margin = new Thickness(20) };
        var win = Dialog("AI 追问", panel, 780, 700);
        using var stop = new CancellationTokenSource();
        win.Closed += (_, _) => stop.Cancel();
        var conversation = new List<object>();
        var chat = new StackPanel();
        var scroll = Scroll(chat);
        var question = Field("", 80);
        var bar = new DockPanel();
        var send = ActionButton("发送", async () =>
        {
            var q = question.Text.Trim();
            if (q.Length == 0) return;
            var a = Field("", 185);
            a.IsReadOnly = true;
            chat.Children.Add(Caption(q, 18)); chat.Children.Add(a); scroll.ScrollToBottom();
            var response = await Api.Stream("/api/ask/stream", new { context, translation, question = q, history = conversation },
                s => a.Text = s, stop.Token);
            a.Text = response["answer"]!.ToString();
            conversation.Add(new { q, a = a.Text });
            if (question.Text.Trim() == q) question.Clear();
            chat.Children.Add(ActionButton("收录语法点", () => { EditMaterial(win, "grammar", null, context, a.Text); return Task.CompletedTask; }));
        }, true);
        DockPanel.SetDock(send, Dock.Right); bar.Children.Add(send); bar.Children.Add(question);
        DockPanel.SetDock(bar, Dock.Bottom); panel.Children.Add(bar);
        chat.Children.Add(Caption(context, 18));
        if (Topic.Text == "AI 精讲") chat.Children.Add(Caption(Detail.Text));
        panel.Children.Add(scroll); win.ShowDialog();
    }
}
