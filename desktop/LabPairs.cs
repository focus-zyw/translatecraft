using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace TranslateCraft;

internal sealed partial class PronunciationLab
{
    internal sealed record Example(string Word, string Ipa, string Meaning);
    sealed record Contrast(string A, string B, string First, string Second, string[] Rows);
    static readonly Contrast[] groups = [
        new("ɪ","iː","舌位稍低，略向后收。下颌放松，留意音色，不要只靠时长来判断。","舌头前部抬向硬腭，嘴角自然展开。保持气流通畅，不要刻意拖长。",
            ["ship ʃɪp 船 sheep ʃiːp 绵羊","sit sɪt 坐 seat siːt 座位","bit bɪt 一点 beat biːt 节拍","fill fɪl 填满 feel fiːl 感觉"]),
        new("ɛ","æ","舌身前部靠近口腔中间高度，双唇自然展开。","下颌再打开一些，舌面更低，注意和前一个元音的音色差别。",
            ["bed bɛd 床 bad bæd 糟糕","pen pɛn 笔 pan pæn 平底锅","men mɛn 男人们 man mæn 男人","said sɛd 说过 sad sæd 伤心"]),
        new("ʊ","uː","双唇稍微收圆，舌身放松。","舌身抬得更高，双唇收圆，注意保持元音音色。",
            ["full fʊl 满的 fool fuːl 傻瓜","pull pʊl 拉 pool puːl 水池","look lʊk 看 Luke luːk 卢克","could kʊd 能 cooed kuːd 咕咕叫过"]),
        new("s","θ","舌尖靠近上齿龈，气流从窄缝中通过，嘶声较集中。","舌尖轻靠上齿边缘，让气流持续通过，声带不振动。",
            ["sink sɪŋk 下沉 think θɪŋk 思考","sick sɪk 生病 thick θɪk 厚的","sum sʌm 总和 thumb θʌm 拇指","mouse maʊs 老鼠 mouth maʊθ 嘴"]),
        new("l","ɹ","舌尖碰上齿龈，气流从舌头两侧通过。","舌尖不要碰上齿龈，可稍向后收，保持连续发声。",
            ["light laɪt 光 right ɹaɪt 右边","lock lɑk 锁 rock ɹɑk 岩石","lip lɪp 嘴唇 rip ɹɪp 撕开","glass ɡlæs 玻璃 grass ɡɹæs 草"]),
        new("v","w","上齿轻触下唇，发出带振动的摩擦声。","双唇收圆向前，迅速过渡到后面的元音，上齿不咬下唇。",
            ["vine vaɪn 藤 wine waɪn 葡萄酒","vest vɛst 背心 west wɛst 西方","veil veɪl 面纱 whale weɪl 鲸","vet vɛt 兽医 wet wɛt 湿的"]),
        new("n","ŋ","舌尖贴上齿龈，气流从鼻腔出来。","用舌后部接触软腭，舌尖放松。词尾不用额外加一个爆破音。",
            ["sin sɪn 罪 sing sɪŋ 唱歌","thin θɪn 瘦的 thing θɪŋ 东西","win wɪn 赢 wing wɪŋ 翅膀","ran ɹæn 跑过 rang ɹæŋ 响过"]),
        new("ʃ","tʃ","双唇微微向前，舌面靠近齿龈后方，持续送气。","先短暂堵住气流，再松开形成摩擦声。留意开头瞬间的阻塞。",
            ["ship ʃɪp 船 chip tʃɪp 芯片","shop ʃɑp 商店 chop tʃɑp 砍","share ʃɛɹ 分享 chair tʃɛɹ 椅子","wash wɑʃ 洗 watch wɑtʃ 手表"])
    ];
    int group, pair, chosen, answer, correct, attempts;
    bool quiz, answered, heard, alternating;
    internal Example[] CurrentPair
    {
        get
        {
            var parts = groups[group].Rows[pair].Split(' ');
            return [new(parts[0], parts[1], parts[2]), new(parts[3], parts[4], parts[5])];
        }
    }
    void ChangePair(int g, int p)
    {
        reviewing = false; retry.Clear();
        group = (g + groups.Length) % groups.Length; pair = p; chosen = 0; quiz = false; answered = false; alternating = false;
        Reload();
    }
    void BuildPairs()
    {
        ClearPage();
        var set = groups[group];
        var heading = Row(Text("最小对立词", 15), Text($"     ·     {(group < 3 ? "元音" : "辅音")}组    {group + 1:00} / {groups.Length:00}", 14, "Muted"));
        page.Children.Add(Split(heading, Row(Icon("\uE76B", "上一组", () => ChangePair(group - 1, 0)), Icon("\uE76C", "下一组", () => ChangePair(group + 1, 0))), new Thickness(0, 0, 0, 6)));
        var name = Row(Text($"/{set.A}/", 34, "Ink", "Segoe UI"), Text("   vs.   ", 20, "Muted", "Georgia"), Text($"/{set.B}/", 34, "Ink", "Segoe UI"),
            Text(quiz ? $"     盲听   {correct} / {attempts} 正确" : "     听出两个音的差别", 17));
        page.Children.Add(Split(name, Btn("练习记录", ShowHistory), new Thickness(0, 0, 0, 18)));
        page.Children.Add(Split(Card(0), Card(1), new Thickness(0), true));
        if (!quiz) page.Children.Add(tracks);
        if (quiz)
        {
            var controls = Row(Btn("再听一次", Replay), Btn("结束盲听", () => ChangePair(group, pair)));
            if (answered) controls.Children.Add(Btn(reviewing && retry.Count == 0 ? "完成重练" : "下一题", StartQuestion, true));
            page.Children.Add(Split(controls, Text(answered ? "Enter 继续    空格重听" : "按 1 / 2 作答    空格重听", 14, "Muted"), new Thickness(0, 13, 0, 8)));
        }
        else
        {
            RecordControls();
            page.Children.Add(Split(Row(Btn(alternating ? "停止交替" : "交替播放", Alternate), Btn("开始盲听", StartQuestion, true)), recordingBar, new Thickness(0, 13, 0, 8)));
        }
        note.Margin = new Thickness(0, 4, 0, 16); page.Children.Add(note);
        if (!quiz) page.Children.Add(report);
        Tell(quiz ? (answered ? "正确读音 · " + CurrentPair[answer].Word : "准备盲听…") : "点击卡片听单词。音标采用美式教学标注，朗读口音可切换。");
        page.Children.Add(Rule());
        var how = Text("发音要领", 17); how.FontWeight = FontWeights.SemiBold; how.Margin = new Thickness(0, 19, 0, 14);
        page.Children.Add(how);
        Border Hint(string ipa, string hint, string color)
        {
            var stack = new StackPanel(); stack.Children.Add(Text("/" + ipa + "/", 20, color, "Segoe UI"));
            var description = Text(hint, 15, "Muted"); description.LineHeight = 25; description.Margin = new Thickness(0, 7, 0, 0);
            stack.Children.Add(description);
            var b = new Border { Child = stack, Padding = new Thickness(15, 0, 0, 0), Margin = new Thickness(0, 0, 22, 0), BorderThickness = new Thickness(3, 0, 0, 0) };
            b.SetResourceReference(Border.BorderBrushProperty, color); return b;
        }
        page.Children.Add(Split(Hint(set.A, set.First, "Accent"), Hint(set.B, set.Second, "Pitch"), new Thickness(0, 0, 0, 20), true));
        page.Children.Add(Rule());
        var more = new WrapPanel { Margin = new Thickness(0, 12, 0, 0) };
        more.Children.Add(Text("同组练习     "));
        for (int i = 0; i < set.Rows.Length; i++)
        {
            var index = i;
            var row = set.Rows[i].Split(' ');
            var b = Tab(row[0] + "  /  " + row[3], i == pair, () => ChangePair(group, index));
            b.FontFamily = new FontFamily("Georgia"); b.FontSize = 17;
            more.Children.Add(b);
        }
        page.Children.Add(more);
    }
    Button Card(int i)
    {
        var example = CurrentPair[i];
        var grid = new Grid { Height = 187 };
        var accent = i == 0 ? "Accent" : "Pitch";
        if (group == 0 && pair == 0)
        {
            string asset = example.Word + "-" + (((App)Application.Current).Dark ? "night" : "day");
            grid.Background = new ImageBrush(new BitmapImage(new Uri("pack://application:,,,/Assets/" + asset + ".png"))) { Stretch = Stretch.Fill };
        }
        else
        {
            grid.SetResourceReference(Panel.BackgroundProperty, "Tint");
            var letter = Text(i == 0 ? groups[group].A : groups[group].B, 88, accent, "Georgia");
            letter.HorizontalAlignment = HorizontalAlignment.Right; letter.Opacity = .25; letter.Margin = new Thickness(0, 0, 34, 0);
            grid.Children.Add(letter);
        }
        var lex = new StackPanel { Margin = new Thickness(26, 22, 10, 0) };
        lex.Children.Add(Text(example.Word, 35, "Ink", "Georgia"));
        lex.Children.Add(Text($"/{example.Ipa}/    {example.Meaning}", 17));
        var action = Text(quiz ? (answered ? (answer == i ? "✓ 正确答案" : chosen == i ? "× 你的选择" : "") : "选择 " + (i == 0 ? "A" : "B")) : "▶  听发音", 14, accent);
        action.Margin = new Thickness(0, 22, 0, 0); lex.Children.Add(action);
        grid.Children.Add(lex);
        var button = Btn(grid, () => Pick(i));
        button.Padding = new Thickness(0); button.HorizontalContentAlignment = HorizontalAlignment.Stretch;
        button.Margin = i == 0 ? new Thickness(0, 0, 10, 0) : new Thickness(10, 0, 0, 0);
        button.SizeChanged += (_, _) => grid.Clip = new RectangleGeometry(new Rect(grid.RenderSize), 14, 14);
        return button;
    }
    void Pick(int index)
    {
        if (!quiz || answered)
        {
            if (!quiz && chosen != index) { chosen = index; ForgetRecording(); RecordControls(); }
            Listen(CurrentPair[index].Word); return;
        }
        if (!heard) { Tell("请先听完本题发音"); return; }
        Stop();
        chosen = index; answered = true; attempts++;
        if (index == answer) correct++;
        string message = index == answer ? "答对了" : "听到的是 " + CurrentPair[answer].Word + "，你选了 " + CurrentPair[index].Word;
        history.Append(new PairAttempt(DateTimeOffset.Now, CurrentPair[0].Word, CurrentPair[1].Word, answer, index));
        _ = Complete(CurrentPair[0].Word + "|" + CurrentPair[1].Word, "listening", index == answer ? "known" : "retry");
        BuildPairs(); Tell(message + (history.Error == null ? "" : "  ·  " + history.Error));
    }
    void StartQuestion()
    {
        Stop(); ForgetRecording(); alternating = false;
        if (reviewing)
        {
            if (!retry.TryDequeue(out var next))
            {
                ChangePair(group, pair);
                Tell($"本轮重练完成，还有 {Mistakes().Count} 对词可以重练。");
                return;
            }
            (group, pair) = next;
        }
        else if (quiz) pair = (pair + 1) % groups[group].Rows.Length;
        quiz = true; answered = heard = false; answer = Random.Shared.Next(2);
        BuildPairs(); Replay();
    }
    void Replay() => Execute(async ct =>
    {
        Tell("正在准备盲听…");
        var sample = await Fetch(CurrentPair[answer].Word, ct);
        Tell("请听发音…");
        await player.Play(sample, ct);
        ct.ThrowIfCancellationRequested();
        if (!answered) { heard = true; Tell("你听到了哪一个词？"); }
    });
    void Alternate()
    {
        if (alternating) { Stop(); alternating = false; BuildPairs(); return; }
        Execute(async ct =>
        {
            alternating = true; BuildPairs();
            try
            {
                for (int step = 0; step < 4; step++)
                {
                    var word = CurrentPair[step % 2].Word;
                    Tell($"交替播放   {step + 1} / 4   ·   {word}");
                    await player.Play(await Fetch(word, ct), ct);
                    await Task.Delay(400, ct);
                }
            }
            finally
            {
                if (!ct.IsCancellationRequested) { alternating = false; BuildPairs(); }
            }
        });
    }
}
