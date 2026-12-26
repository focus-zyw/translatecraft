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
        int page = 1, revision = 0;
        async Task Load(int number, string action = "wordbooks", string word = "", bool known = false)
        {
            int id = ++revision;
            var data = await Api.Request("/api/materials", new
            {
                action,
                word,
                known,
                query = query.Text,
                page = number,
                exam = new[] { "all", "cet4", "cet6", "ky", "ielts", "toefl" }[exam.SelectedIndex],
                state = new[] { "all", "known", "unknown" }[state.SelectedIndex],
                order = order.SelectedIndex == 0 ? "frequency" : "az"
            });
            if (id != revision) return;
            page = data["page"]!.GetValue<int>();
            window.Title = $"词书中心 · {data["count"]} 条    {page} / {data["pages"]}";
            list.Children.Clear();
            foreach (var entry in data["items"]!.AsArray())
            {
                var name = entry!["word"]!.ToString();
                bool ready = entry["known"]!.GetValue<bool>();
                var row = new DockPanel { Margin = new Thickness(0, 7, 0, 7) };
                void Right(Button b) { DockPanel.SetDock(b, Dock.Right); row.Children.Add(b); }
                Right(ActionButton(ready ? "已掌握" : "标为掌握", () => Load(page, "mastery", name, !ready)));
                var save = ActionButton("收录", () => Load(page, "book_save", name));
                if (entry["saved"]!.GetValue<bool>()) { save.Content = "已收录"; save.IsEnabled = false; }
                Right(save);
                Right(ActionButton("朗读", () => { Api.Command("speak", name, "en-US"); return Task.CompletedTask; }));
                row.Children.Add(Caption(name + "   " + entry["meaning"]));
                list.Children.Add(row);
            }
            if (action == "wordbooks") scroll.ScrollToHome();
        }
        foreach (var item in new Control[]{exam,state,order,query,ActionButton("查询",()=>Load(1),true),
            ActionButton("上一页",()=>Load(Math.Max(1,page-1))),ActionButton("下一页",()=>Load(page+1))}) bar.Children.Add(item);
        await Load(1);
        window.ShowDialog();
    }

    void EditMaterial(Window owner, string kind, JsonNode? item, string english = "", string note = "")
    {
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
                        await Api.Request("/api/materials", new { action = "enroll", id = item!["id"], @base = item["current_version"], mode });
                        feedback.Text = "已加入今日学习 · " + name[2..];
                    }));
                practice.Children.Add(ActionButton("跟读英文", () =>
                {
                    var target = item!["direction"]!.ToString() == "zh2en" ? latest!["content"]!.ToString() : src.Text;
                    win.Close(); if (owner != this) owner.Close();
                    StartLesson(target, item["id"]?.GetValue<int>(), kind, item["current_version"]?.GetValue<int>());
                    return Task.CompletedTask;
                }));
                panel.Children.Add(Caption("加入练习", 17)); panel.Children.Add(practice); panel.Children.Add(feedback);
            }
            actions.Children.Add(ActionButton("查看生成稿", () => { old.Text = versions[pick.SelectedIndex]!["generated"]?.ToString() ?? ""; return Task.CompletedTask; }));
            actions.Children.Add(ActionButton("恢复所选版本", async () =>
            {
                if (MessageBox.Show(win, "恢复为新版本？当前未保存的修改将丢失。", "版本恢复", MessageBoxButton.YesNo) != MessageBoxResult.Yes) return;
                await Api.Request("/api/materials", new { action = "restore", kind, id = item!["id"], @base = item["current_version"], version = versions[pick.SelectedIndex]!["version"] });
                win.Close();
            }));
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
        footer.Children.Add(ActionButton("保存", async () =>
        {
            var data = new JsonObject
            {
                ["action"] = "save",
                ["kind"] = kind,
                ["source_text"] = src.Text,
                ["content"] = content.Text,
                ["topic"] = topic.Text,
                ["base"] = item?["current_version"]?.GetValue<int>() ?? 0
            };
            if (item != null) data["id"] = item["id"]!.DeepClone();
            foreach (var pair in attributes) data[pair.Key] = pair.Value.Text;
            await Api.Request("/api/materials", data);
            win.Close();
        }, true));
        if (item != null) footer.Children.Add(ActionButton("删除材料", async () =>
        {
            if (MessageBox.Show(win, "将永久删除这份材料及其所有版本，继续吗？", "删除材料", MessageBoxButton.YesNo, MessageBoxImage.Warning, MessageBoxResult.No) != MessageBoxResult.Yes) return;
            await Api.Request("/api/materials", new { action = "delete", kind, id = item["id"], @base = item["current_version"] });
            win.Close();
        }));
        panel.Children.Add(footer);
        win.ShowDialog();
    }
}
