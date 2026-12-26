using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Controls.Primitives;
using System.Windows.Input;

namespace TranslateCraft;

internal sealed partial class PronunciationLab
{
    // The points are in the coordinate system of the sagittal teaching diagram.
    readonly record struct Pose(double TipX, double TipY, double Front, double Back, double Gap, double Lip = 76)
    {
        public static Pose Blend(Pose a, Pose b, double t)
        {
            t = Math.Clamp(t, 0, 1); t = t * t * (3 - 2 * t);
            double L(double x, double y) => x + (y - x) * t;
            return new(L(a.TipX, b.TipX), L(a.TipY, b.TipY), L(a.Front, b.Front), L(a.Back, b.Back), L(a.Gap, b.Gap), L(a.Lip, b.Lip));
        }
    }
    static Pose Shape(string ipa) => ipa switch
    {
        "ɪ" => new(110, 126, 85, 103, 22),
        "iː" or "j" => new(110, 123, 74, 95, 16),
        "ɛ" => new(109, 133, 106, 120, 31),
        "æ" => new(110, 145, 126, 134, 41),
        "a" => new(110, 147, 132, 140, 46),
        "ɑː" => new(110, 146, 146, 121, 44),
        "ɒ" => new(110, 144, 145, 118, 37, 64),
        "ɔː" => new(110, 134, 137, 100, 28, 61),
        "ʌ" => new(110, 135, 119, 123, 31),
        "ɜː" or "ə" => new(110, 129, 108, 112, 24),
        "ʊ" => new(110, 129, 129, 92, 20, 66),
        "uː" or "w" => new(110, 128, 127, 81, 13, 55),
        "o" => new(110, 133, 133, 94, 22, 62),
        "s" or "z" => new(115, 89, 101, 111, 15),
        "θ" or "ð" => new(71, 107, 105, 111, 19),
        "l" or "n" or "t" or "d" => new(114, 82, 108, 112, 21),
        "ɹ" or "ɝ" or "ɚ" => new(126, 95, 92, 113, 19, 67),
        "v" or "f" => new(109, 133, 116, 121, 7, 83),
        "ŋ" or "k" or "ɡ" => new(110, 128, 125, 72, 21),
        "ʃ" or "ʒ" => new(112, 114, 79, 107, 15, 65),
        "tʃ" or "dʒ" => new(111, 102, 68, 104, 16, 65),
        "p" or "b" or "m" => new(110, 132, 118, 121, 1),
        "h" => new(110, 134, 116, 121, 32),
        _ => throw new ArgumentException(ipa)
    };
    static (string Start, string End) Glide(string ipa) => ipa switch
    {
        "eɪ" => ("ɛ", "ɪ"),
        "aɪ" => ("a", "ɪ"),
        "ɔɪ" => ("ɔː", "ɪ"),
        "əʊ" => ("ə", "ʊ"),
        "oʊ" => ("o", "ʊ"),
        "aʊ" => ("a", "ʊ"),
        "ɪə" => ("ɪ", "ə"),
        "ɛə" => ("ɛ", "ə"),
        "ʊə" => ("ʊ", "ə"),
        _ => (ipa, ipa)
    };
    static StackPanel Tract(string ipa)
    {
        var panel = new StackPanel();
        var c = new Canvas { Width = 380, Height = 218 };
        bool nasal = ipa is "n" or "ŋ" or "m";
        bool voiced = ipa is not ("p" or "t" or "k" or "s" or "θ" or "f" or "ʃ" or "h" or "tʃ");
        bool affricate = ipa is "tʃ" or "dʒ";
        bool stop = affricate || ipa is "p" or "b" or "t" or "d" or "k" or "ɡ";
        var (a, b) = Glide(ipa);
        var start = Shape(a); var end = Shape(b); var neutral = Shape("ə");
        Stroke(c, "M129,8 Q105,28 65,57 Q55,68 88,73 L91,90 M129,8 Q253,-1 279,62 L283,207", "Muted", 2);
        Stroke(c, "M87,65 Q153,29 236,54 L257,78 M108,86 Q136,51 206,68 Q225,71 242,88", "Line", 2);
        var palate = Stroke(c, "M0,0", "Muted", 3);
        Stroke(c, "M96,84 L97,103 109,101 109,86 Z", "Muted", 1.5, "Paper");
        var lips = Stroke(c, "M0,0", "Muted", 3);
        var tongue = Stroke(c, "M0,0", "Accent", 2, "Tint");
        var air = Stroke(c, "M0,0", "Pitch", 2.3); air.StrokeDashArray = new DoubleCollection { 3, 4 };
        var arrow = Stroke(c, "M0,0", "Pitch", 2);
        Put(c, Text("鼻腔", 13, "Muted"), 156, 23); Put(c, Text("舌", 14, "Accent"), 161, 147);
        Put(c, Text("声带", 13, "Muted"), 305, 166);
        var cords = Stroke(c, "M0,0", "Pitch", 2);
        Put(c, Text(voiced ? "振动" : "清音", 12, "Pitch"), 305, 188);
        panel.Children.Add(new Viewbox { Child = c, MaxHeight = 191 });
        var stage = Text("", 13, "Pitch"); stage.Width = 75;
        var slider = new Slider { Minimum = 0, Maximum = 1, Value = .45, IsMoveToPointEnabled = true, VerticalAlignment = VerticalAlignment.Center };
        slider.SetResourceReference(Control.ForegroundProperty, "Accent");
        var play = Btn("演示");
        var slow = new CheckBox { Content = "慢放", VerticalAlignment = VerticalAlignment.Center, FontSize = 13 };
        slow.SetResourceReference(Control.ForegroundProperty, "Muted");
        var bar = new DockPanel(); bar.Children.Add(play); bar.Children.Add(stage);
        DockPanel.SetDock(slow, Dock.Right); bar.Children.Add(slow); slider.Margin = new Thickness(2, 0, 12, 0); bar.Children.Add(slider);
        panel.Children.Add(bar);
        var legend = Text((nasal ? "鼻腔出气" : ipa == "l" ? "沿舌侧出气" : stop ? "闭塞后释放" : "口腔出气") + "   ·   蓝色为舌面，绿色为气流与声带示意", 12, "Muted");
        panel.Children.Add(legend);
        void Draw(double t)
        {
            var p = Pose.Blend(neutral, start, t / .28);
            string phase = t < .28 ? "准备" : "保持";
            if (a != b)
            {
                if (t > .28) p = Pose.Blend(start, end, (t - .28) / .62);
                phase = t < .28 ? "起音" : t < .88 ? "滑动" : "收音";
            }
            else if (stop)
            {
                phase = t < .28 ? "成阻" : t < .55 ? "闭塞" : affricate ? "摩擦释放" : "释放";
                if (t > .55) p = Pose.Blend(start, affricate ? Shape("ʃ") : neutral, (t - .55) / .23);
            }
            else if (t > .76) { p = Pose.Blend(start, neutral, (t - .76) / .24); phase = "放松"; }
            stage.Text = phase;
            static Geometry G(FormattableString f) => Geometry.Parse(FormattableString.Invariant(f));
            double gap = p.Gap, lip = p.Lip;
            lips.Data = G($"M92,85 Q{lip},88 {lip},96 L95,98 M{lip},{96 + gap} Q94,{96 + gap} 99,{111 + gap} Q99,174 163,179 L202,207");
            tongue.Data = G($"M{p.TipX},{p.TipY} Q133,{p.Front} 151,{p.Front} C179,{p.Front} 197,{p.Back} 215,{p.Back} Q248,113 237,191 L208,191 Q173,169 136,164 Q111,161 {p.TipX},{p.TipY} Z");
            double open = nasal ? Math.Clamp(Math.Min(t, 1 - t) * 5, 0, 1) : 0;
            palate.Data = G($"M109,86 Q166,40 224,79 L{275 - 52 * open},{86 + 14 * open}");
            double y = 96 + gap * .5;
            air.Data = nasal ? Geometry.Parse("M258,191 L258,88 Q239,35 76,62") :
                G($"M258,191 Q264,100 222,{(p.Back + 78) / 2} Q175,{(p.Front + 64) / 2} 126,{Math.Max(84, (p.TipY + 82) / 2)} L83,{y} 35,{y}");
            arrow.Data = nasal ? Geometry.Parse("M86,54 L75,62 89,67") : G($"M45,{y - 7} L34,{y} 45,{y + 7}");
            air.StrokeDashOffset = -t * 56;
            air.Opacity = arrow.Opacity = (stop && t < .56 || t < .16 || nasal && open < .6) ? 0 : 1;
            double v = voiced ? 3 + 2 * Math.Sin(t * 88) : 9;
            cords.Data = G($"M245,174 L{258 - v},180 245,186 M271,174 L{258 + v},180 271,186");
        }
        slider.ValueChanged += (_, _) => Draw(slider.Value);
        Draw(slider.Value);
        bool running = false;
        void Pause()
        {
            double at = slider.Value;
            running = false; slider.BeginAnimation(RangeBase.ValueProperty, null); slider.Value = at; play.Content = "演示";
        }
        slider.PreviewMouseDown += (_, _) => Pause();
        slider.PreviewKeyDown += (_, _) => Pause();
        play.Click += (_, _) =>
        {
            if (running) { Pause(); return; }
            double from = slider.Value is >= .999 or .45 ? 0 : slider.Value;
            var motion = new DoubleAnimation(from, 1, TimeSpan.FromSeconds((1 - from) * (slow.IsChecked == true ? 6 : 3)));
            motion.Completed += (_, _) => Pause();
            running = true; play.Content = "暂停"; slider.BeginAnimation(RangeBase.ValueProperty, motion);
        };
        panel.Unloaded += (_, _) => Pause();
        return panel;
    }
}
