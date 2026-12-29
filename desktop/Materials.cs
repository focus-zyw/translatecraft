using System.IO;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;
using Microsoft.Win32;

namespace TranslateCraft;

public partial class Shell
{
    async Task Books(Window owner)
    {
        var panel = new DockPanel { Margin = new Thickness(20) };
        var window = Dialog("词书中心", panel, 860, 680, owner);
        var bar = new WrapPanel();
        DockPanel.SetDock(bar, Dock.Top);
        panel.Children.Add(bar);
        var list = new StackPanel();
        var scroll = Scroll(list);
        panel.Children.Add(scroll);
        var query = Field();
        query.Width = 180;
        var exam = new ComboBox { ItemsSource = new[] { "全部", "四级", "六级", "考研", "雅思", "托福" }, SelectedIndex = 0, Padding = new Thickness(10) };
        var state = new ComboBox { ItemsSource = new[] { "全部状态", "已掌握", "未掌握" }, SelectedIndex = 0, Padding = new Thickness(10) };
        var order = new ComboBox { ItemsSource = new[] { "词频", "字母" }, SelectedIndex = 0, Padding = new Thickness(10) };
        var status = Caption("", 13);
        DockPanel.SetDock(status, Dock.Top);
        panel.Children.Insert(1, status);
        WordbookPage? displayed = null;
        bool busy = false, closed = false;
        window.Closed += (_, _) => closed = true;

        void ShowPage(WordbookPage snapshot)
        {
            displayed = snapshot;
            window.Title = $"词书中心 · {snapshot.Count} 条    {snapshot.Page} / {snapshot.Pages}";
            list.Children.Clear();
            foreach (var entry in snapshot.Entries)
            {
                var row = new DockPanel { Margin = new Thickness(0, 7, 0, 7) };
                void Right(Button button) { DockPanel.SetDock(button, Dock.Right); row.Children.Add(button); }
                var mark = ActionButton(entry.Known ? "已掌握" : "标为掌握",
                    () => Write(snapshot, () => snapshot.ToggleMastery(entry)));
                mark.IsEnabled = snapshot.CanWrite;
                Right(mark);
                var save = ActionButton(entry.Saved ? "已收录" : "收录",
                    () => Write(snapshot, () => snapshot.Collect(entry)));
                save.IsEnabled = snapshot.CanWrite && !entry.Saved;
                Right(save);
                Right(ActionButton("朗读", () => { Api.Command("speak", entry.Word, "en-US"); return Task.CompletedTask; }));
                row.Children.Add(Caption(entry.Word + "   " + entry.Meaning));
                list.Children.Add(row);
            }
        }

        async Task Write(WordbookPage snapshot, Func<Task<WordbookPage>> change)
        {
            if (busy || closed || !ReferenceEquals(displayed, snapshot) || !snapshot.CanWrite) return;
            busy = true;
            bar.IsEnabled = list.IsEnabled = false;
            status.Text = "";
            try
            {
                var updated = await change();
                if (!closed) ShowPage(updated);
            }
            catch (IOException error)
            {
                if (!closed)
                {
                    ShowPage(snapshot);
                    status.Text = error.Message;
                }
            }
            finally
            {
                busy = false;
                if (!closed) bar.IsEnabled = list.IsEnabled = true;
            }
        }

        async Task Load(int page)
        {
            if (busy || closed) return;
            busy = true;
            bar.IsEnabled = list.IsEnabled = false;
            displayed = null;
            list.Children.Clear();
            status.Text = "读取词书中…";
            try
            {
                var request = new WordbookQuery(query.Text, page,
                    new[] { "all", "cet4", "cet6", "ky", "ielts", "toefl" }[exam.SelectedIndex],
                    new[] { "all", "known", "unknown" }[state.SelectedIndex],
                    order.SelectedIndex == 0 ? "frequency" : "az");
                var snapshot = await WordbookPage.Load(Api, request);
                if (closed) return;
                ShowPage(snapshot);
                status.Text = snapshot.CanWrite ? "" : "当前词书仅供查看，请更新服务后刷新。";
                scroll.ScrollToHome();
            }
            catch (Exception error) { if (!closed) status.Text = error.Message; }
            finally
            {
                busy = false;
                if (!closed) bar.IsEnabled = list.IsEnabled = true;
            }
        }
        void FiltersChanged()
        {
            displayed = null;
            list.Children.Clear();
            status.Text = "查询条件已变化，请重新查询。";
        }
        query.TextChanged += (_, _) => FiltersChanged();
        foreach (var filter in new[] { exam, state, order })
            filter.SelectionChanged += (_, _) => FiltersChanged();

        int CurrentPage() => displayed?.Page ?? 1;
        foreach (var item in new Control[]{exam,state,order,query,ActionButton("查询",()=>Load(1),true),
            ActionButton("刷新",()=>Load(CurrentPage())),
            ActionButton("上一页",()=>Load(Math.Max(1,CurrentPage()-1))),ActionButton("下一页",()=>Load(CurrentPage()+1))}) bar.Children.Add(item);
        await Load(1);
        window.ShowDialog();
    }

    void EditMaterial(Window owner, string kind, MaterialEditor? editor, string english = "", string note = "")
    {
        var item = editor?.Material;
        var panel = new StackPanel { Margin = new Thickness(22) };
        var win = Dialog(item == null ? "新建材料" : "材料与版本", Scroll(panel), 800, 740, owner);
        var versions = item?["versions"]?.AsArray();
        var latest = versions?.First();
        var src = Field(item?["source_text"]?.ToString() ?? english, 85);
        src.IsReadOnly = item != null;
        var content = Field(latest?["content"]?.ToString() ?? note, 142);
        var topic = Field(item?["topic"]?.ToString() ?? "");
        topic.IsReadOnly = item != null;
        panel.Children.Add(Caption("原文", 18)); panel.Children.Add(src);
        if (kind is "grammar" or "mistake") { panel.Children.Add(Caption("主题")); panel.Children.Add(topic); }
        var attributes = new Dictionary<string, TextBox>();
        var status = Caption("");
        bool busy = false;
        win.Closing += (_, e) => { if (busy) e.Cancel = true; };
        var mutations = new List<UIElement>();
        bool saved = false;
        async Task<bool> RunWrite(Func<Task> write, TextBlock? feedback = null)
        {
            if (busy || editor!.Blocked) return false;
            busy = true;
            panel.IsEnabled = false;
            status.Text = "";
            if (feedback != null) feedback.Text = "";
            try { await write(); }
            catch (IOException error)
            {
                (feedback ?? status).Text = error.Message;
                return false;
            }
            finally
            {
                busy = false;
                panel.IsEnabled = true;
                if (editor.Blocked)
                    foreach (var button in mutations) button.Visibility = Visibility.Collapsed;
            }
            return true;
        }
        async Task Change(string action, JsonObject? fields = null, long? restoreVersion = null)
        {
            if (!await RunWrite(() => editor!.Change(action, fields, restoreVersion))) return;
            saved = true;
            win.Close();
        }
        if (versions != null)
        {
            var pick = new ComboBox { ItemsSource = versions.Select(v => $"版本 {v!["version"]}  ·  {v["variant"]}  {v["model"]}").ToArray(), SelectedIndex = 0, Padding = new Thickness(7) };
            panel.Children.Add(Caption("历史版本"));
            panel.Children.Add(pick);
            var old = Field("", 115); old.IsReadOnly = true;
            void View()
            {
                var v = versions[pick.SelectedIndex]!;
                old.Text = string.Join("\n", new[] { "content", "notes", "context", "us", "uk" }.Select(k => v[k]?.ToString()).Where(s => !string.IsNullOrEmpty(s)));
            }
            pick.SelectionChanged += (_, _) => View();
            View();
            panel.Children.Add(old);
            var actions = new WrapPanel();
            if (kind is "word" or "sentence" or "expression" or "final")
            {
                var feedback = Caption("使用最近一次保存的版本，可在今日学习中移出。", 13);
                var practice = new WrapPanel();
                foreach (var (mode, name) in new[] { ("dictation", "加入听写"), ("recall", "加入复述") })
                    practice.Children.Add(ActionButton(name, async () =>
                    {
                        if (await RunWrite(() => editor!.Enroll(mode), feedback))
                            feedback.Text = "已加入今日学习 · " + name[2..];
                    }));
                practice.Children.Add(ActionButton("跟读英文", () =>
                {
                    var target = item!["direction"]!.ToString() == "zh2en" ? latest!["content"]!.ToString() : src.Text;
                    win.Close(); if (owner != this) owner.Close();
                    StartLesson(target, item["id"]?.GetValue<int>(), kind, item["current_version"]?.GetValue<int>());
                    return Task.CompletedTask;
                }));
                mutations.Add(practice);
                panel.Children.Add(Caption("加入练习", 17)); panel.Children.Add(practice); panel.Children.Add(feedback);
            }
            actions.Children.Add(ActionButton("查看生成稿", () => { old.Text = versions[pick.SelectedIndex]!["generated"]?.ToString() ?? ""; return Task.CompletedTask; }));
            var restore = ActionButton("恢复所选版本", async () =>
            {
                var version = versions[pick.SelectedIndex]!["version"]!.GetValue<long>();
                if (MessageBox.Show(win, "恢复为新版本？当前未保存的修改将丢失。", "版本恢复", MessageBoxButton.YesNo) != MessageBoxResult.Yes) return;
                await Change("restore", restoreVersion: version);
            });
            mutations.Add(restore);
            actions.Children.Add(restore);
            actions.Children.Add(ActionButton("导出全部版本", async () =>
            {
                var file = new SaveFileDialog { Filter = "JSON|*.json", FileName = "TranslateCraft.json" };
                if (file.ShowDialog(win) == true) await File.WriteAllTextAsync(file.FileName, item!.ToJsonString(new System.Text.Json.JsonSerializerOptions { WriteIndented = true }));
            }));
            panel.Children.Add(actions);
        }
        panel.Children.Add(Caption("当前内容", 17));
        panel.Children.Add(content);
        if (kind != "final")
        {
            foreach (var (key, label) in new[] { ("notes", "个人笔记"), ("context", "来源与语境"), ("us", "美式音标"), ("uk", "英式音标") })
            {
                if (kind != "word" && key is "us" or "uk") continue;
                panel.Children.Add(Caption(label));
                attributes[key] = Field(latest?[key]?.ToString() ?? "", key is "notes" or "context" ? 72 : 40);
                panel.Children.Add(attributes[key]);
            }
        }
        var footer = new WrapPanel { Margin = new Thickness(0, 16, 0, 0) };
        JsonObject Draft()
        {
            var draft = new JsonObject { ["content"] = content.Text };
            foreach (var pair in attributes) draft[pair.Key] = pair.Value.Text;
            return draft;
        }
        var save = ActionButton("保存", async () =>
        {
            var draft = Draft();
            if (editor != null) { await Change("save", draft); return; }
            draft["action"] = "save";
            draft["kind"] = kind;
            draft["source_text"] = src.Text;
            draft["topic"] = topic.Text;
            draft["base"] = 0;
            await Api.Request("/api/materials", draft);
            win.Close();
        }, true);
        mutations.Add(save);
        footer.Children.Add(save);
        if (editor != null)
        {
            var delete = ActionButton("删除材料", async () =>
            {
                if (MessageBox.Show(win, "将永久删除这份材料及其所有版本，继续吗？", "删除材料", MessageBoxButton.YesNo, MessageBoxImage.Warning, MessageBoxResult.No) != MessageBoxResult.Yes) return;
                await Change("delete");
            });
            mutations.Add(delete);
            footer.Children.Add(delete);
            footer.Children.Add(ActionButton("复制草稿", () =>
            {
                var draft = Draft();
                draft["source_text"] = src.Text;
                draft["topic"] = topic.Text;
                CopyText(string.Join("\n\n", draft.Select(pair => $"{pair.Key}\n{pair.Value}")));
                return Task.CompletedTask;
            }));
            var checkedVersion = Field("", 100);
            checkedVersion.IsReadOnly = true;
            checkedVersion.Visibility = Visibility.Collapsed;
            footer.Children.Add(ActionButton("只读核对", async () =>
            {
                if (busy) return;
                busy = true;
                panel.IsEnabled = false;
                try
                {
                    var current = await editor.Inspect();
                    status.Text = current == null ? "材料已不存在。" : $"当前版本 V{current["current_version"]}。请核对内容后重新打开材料。";
                    var latestSaved = current?["versions"]?[0];
                    checkedVersion.Text = latestSaved == null ? "" : string.Join("\n", Draft()
                        .Select(pair => $"{pair.Key}: {latestSaved[pair.Key]?.ToString()}"));
                    checkedVersion.Visibility = latestSaved == null ? Visibility.Collapsed : Visibility.Visible;
                }
                catch (IOException error) { status.Text = error.Message; checkedVersion.Visibility = Visibility.Collapsed; }
                finally { busy = false; panel.IsEnabled = true; }
            }));
            panel.Children.Add(checkedVersion);
            var originalDraft = Draft().ToJsonString();
            win.Closing += (_, e) =>
            {
                if (e.Cancel || saved || Draft().ToJsonString() == originalDraft) return;
                e.Cancel = MessageBox.Show(win, "关闭并放弃窗口内未确认的草稿？", "材料草稿",
                    MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) != MessageBoxResult.Yes;
            };
        }
        panel.Children.Add(footer);
        panel.Children.Add(status);
        win.ShowDialog();
    }
}
