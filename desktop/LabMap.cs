using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using Path = System.Windows.Shapes.Path;

namespace TranslateCraft;

internal sealed partial class PronunciationLab
{
    bool principles;
    int soundIndex;
    void SwitchSound(int n)
    {
        Stop(); soundIndex = (n + Sounds.Length) % Sounds.Length; BuildMap();
    }
    internal void SwitchSoundById(string soundId)
    {
        int idx = FindSoundIndexById(soundId);
        if (idx >= 0) SwitchSound(idx);
    }
    void PracticeSound(int row)
    {
        var sound = Sounds[soundIndex];
        var word = ExampleWord(soundIndex, row);
        var match = bank.FindPairForSoundAndWord(sound.Id, word, Lang);
        if (match == null)
        {
            Enter(word, "");
            return;
        }
        OpenContrastPair(match.Group.Id, match.Pair.Id, match.Side);
    }
    void OpenContrastGroup(string groupId, int preferredSide = 0)
    {
        var g = bank.FindGroup(groupId);
        if (g == null) return;
        var active = bank.PairsForLocale(g, Lang);
        var first = active.FirstOrDefault() ?? g.Pairs[0];
        OpenContrastPair(g.Id, first.Id, preferredSide);
    }
    void OpenContrastPair(string groupId, string pairId, int preferredSide = 0)
    {
        reviewing = false; retry.Clear();
        principles = false; pairs = true;
        currentGroupId = groupId;
        currentPairId = pairId;
        pairListPage = CurrentPairIndex / PairsPerPage;
        alternating = false;
        quizState.ResetToCompare(preferredSide);
        Reload();
    }
    static void Put(Canvas canvas, FrameworkElement child, double x, double y)
    {
        Canvas.SetLeft(child, x); Canvas.SetTop(child, y); canvas.Children.Add(child);
    }
    static Path Stroke(Canvas canvas, string data, string color, double width = 1.5, string? fill = null)
    {
        var path = new Path
        {
            Data = Geometry.Parse(data),
            StrokeThickness = width,
            StrokeLineJoin = PenLineJoin.Round,
            StrokeStartLineCap = PenLineCap.Round,
            StrokeEndLineCap = PenLineCap.Round
        };
        path.SetResourceReference(Path.StrokeProperty, color);
        if (fill != null) path.SetResourceReference(Path.FillProperty, fill);
        canvas.Children.Add(path); return path;
    }
    static Border MapCard(UIElement content)
    {
        var box = new Border { Child = content, Padding = new Thickness(18), BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(14) };
        box.SetResourceReference(Border.BorderBrushProperty, "Line"); return box;
    }

    int Other => Array.FindIndex(Sounds, s => s.Ipa == Sounds[soundIndex].Compare);
    Button SoundKey(int n)
    {
        var b = Btn(Symbol(n), () => SwitchSound(n), n == soundIndex);
        b.FontSize = 18; b.Padding = new Thickness(5, 3, 5, 3);
        b.Margin = new Thickness(2); b.MinWidth = 39;
        b.ToolTip = ExampleWord(n, 0) + " · " + Sounds[n].Place;
        if (n == Other) b.SetResourceReference(BackgroundProperty, "Tint");
        else if (n != soundIndex) b.SetResourceReference(BackgroundProperty, "Paper");
        return b;
    }
    void BuildMap()
    {
        ClearPage();
        int n = soundIndex, other = Other;
        var sound = Sounds[n];
        var left = new StackPanel();
        void Label(string name, string detail)
        {
            left.Children.Add(Split(Text(name, 15), Text(detail, 12, "Muted"), new Thickness(0, 6, 0, 6)));
        }
        void Keys(int start, int end)
        {
            for (int i = start; i < end; i++)
            {
                var grid = new System.Windows.Controls.Primitives.UniformGrid { Rows = 1 };
                foreach (var index in Chart[i]) grid.Children.Add(SoundKey(index));
                left.Children.Add(grid);
            }
        }
        Label("单元音   12", "前    ·    央    ·    后");
        var map = new Canvas { Width = 390, Height = 152 };
        Stroke(map, "M49,21 L352,21 352,132 147,132 Z M98,76 H352 M201,21 L250,132", "Line");
        Put(map, Text("高", 12, "Muted"), 0, 10); Put(map, Text("低", 12, "Muted"), 0, 123);
        (int x, int y)[] coords = [(49, 21), (112, 43), (283, 39), (352, 21), (101, 84), (177, 66), (232, 67), (352, 77), (147, 132), (217, 111), (288, 132), (352, 128)];
        for (int i = 0; i < 12; i++) Put(map, SoundKey(Order[i]), coords[i].x - 22, coords[i].y - 18);
        left.Children.Add(new Viewbox { Child = map, MaxHeight = 152 });
        left.Children.Add(Rule()); Label("双元音   08", "跟随舌位滑动"); Keys(3, 5);
        left.Children.Add(Rule()); Label("辅音   24", "浅蓝为对照音"); Keys(5, 9);
        left.Children.Add(Rule()); Label("美式补充   03", "单独列出，不计入 44 音素"); Keys(9, 10);
        var right = new StackPanel();
        right.Children.Add(Split(Row(Text("/" + sound.Ipa + "/   ", 29, "Accent", "Segoe UI"), Text(sound.Place, 14)),
            Btn("对照 /" + Symbol(other) + "/", () => SwitchSound(other)), new Thickness(0)));
        right.Children.Add(Tract(sound.Ipa));
        var tip = Text(sound.Action, 14); tip.LineHeight = 22; tip.Margin = new Thickness(0, 8, 0, 10); right.Children.Add(tip);
        var help = new StackPanel(); help.Children.Add(Text("中文母语者常见误区与自查", 13, "Accent"));
        var check = Text(sound.Pitfall, 14); check.LineHeight = 22; check.Margin = new Thickness(0, 5, 0, 0); help.Children.Add(check);
        var callout = new Border { Child = help, Padding = new Thickness(12, 9, 12, 9), CornerRadius = new CornerRadius(10) };
        callout.SetResourceReference(BackgroundProperty, "Tint"); right.Children.Add(callout);
        var examples = new WrapPanel { Margin = new Thickness(0, 6, 0, 6) };
        int selected = 0;
        var selectedWord = Text("练习  " + sound.Words[0], 14, "Muted");
        string PracticeLabel(int row) => bank.FindPairForSoundAndWord(sound.Id, sound.Words[row], Lang) != null
            ? "进入辨析与跟读" : "进入单词跟读";
        var actionBtn = Btn(PracticeLabel(0), () => PracticeSound(selected), true);
        for (int i = 0; i < sound.Words.Length; i++)
        {
            int index = i;
            string word = sound.Words[i];
            examples.Children.Add(Btn("▶ " + word, () =>
            {
                selected = index;
                selectedWord.Text = "练习  " + word;
                actionBtn.Content = PracticeLabel(index);
                Listen(word);
            }));
        }
        right.Children.Add(examples);
        right.Children.Add(Split(selectedWord, actionBtn, new Thickness(0)));
        var linkedGroups = bank.GroupsForSound(sound.Id);
        if (linkedGroups.Count > 1)
        {
            var links = new WrapPanel { Margin = new Thickness(0, 8, 0, 0) };
            links.Children.Add(Text("关联辨音组   ", 13, "Muted"));
            foreach (var link in linkedGroups)
            {
                var g = link.Group;
                int side = link.Side;
                var chip = Btn($"/{g.Labels[0]}–{g.Labels[1]}/", () => OpenContrastGroup(g.Id, side));
                chip.FontSize = 13; chip.Padding = new Thickness(8, 4, 8, 4);
                links.Children.Add(chip);
            }
            right.Children.Add(links);
        }
        var first = MapCard(left); first.Margin = new Thickness(0, 0, 8, 0);
        var second = MapCard(right); second.Margin = new Thickness(8, 0, 0, 0);
        page.Children.Add(Split(first, second, new Thickness(0), true));
        note.Margin = new Thickness(0, 10, 0, 0); page.Children.Add(note);
        MapNote();
    }
    void MapNote()
    {
        string accent = Lang == "en-US" ? "美式" : "英式";
        Tell($"英式 44 音素教学表   ·   例词采用{accent}朗读，实际读音可能与图示不同。左右键切换，空格试听。");
    }
}
