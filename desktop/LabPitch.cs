using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace TranslateCraft;

internal sealed class PitchOverlay(PitchMatch match, double[] divisions) : FrameworkElement
{
    protected override void OnRender(DrawingContext dc)
    {
        double w = ActualWidth, h = ActualHeight;
        Brush Color(string key) => (Brush)FindResource(key);
        var line = new Pen(Color("Line"), 1);
        dc.DrawRectangle(Brushes.Transparent, null, new Rect(RenderSize));
        foreach (double y in new[] { .2, .5, .8 }) dc.DrawLine(line, new Point(0, h * y), new Point(w, h * y));
        foreach (double time in divisions)
        {
            double x = w * time / (PitchMatch.Hop * match.Seconds.Length);
            dc.DrawLine(line, new Point(x, 0), new Point(x, h));
        }
        Plot(match.Model, new Pen(Color("Accent"), 2.4));
        Plot(match.Voice, new Pen(Color("Pitch"), 2.2) { DashStyle = DashStyles.Dash });
        void Plot(double[] contour, Pen pen)
        {
            Point? prior = null;
            var path = new StreamGeometry();
            using (var draw = path.Open())
            {
                for (int i = 0; i < contour.Length; i++)
                {
                    double v = contour[i];
                    if (!double.IsFinite(v)) { prior = null; continue; }
                    var pt = new Point(i * w / contour.Length, h * (.5 - Math.Clamp(v, -10, 10) * .047));
                    if (prior is Point p && Math.Abs(pt.Y - p.Y) < h * .4) draw.LineTo(pt, true, false);
                    else draw.BeginFigure(pt, false, false);
                    prior = pt;
                }
            }
            dc.DrawGeometry(null, pen, path);
        }
    }
}

internal sealed partial class PronunciationLab
{
    Task? alignmentTask;
    PitchMatch? alignment;
    async Task AddAlignment(Clip sample, Clip mine, StackPanel host)
    {
        host.Children.Add(Text("正在对齐两段语音…", 13, "Muted"));
        var match = await Task.Run(() => PitchMatch.Align(sample, mine));
        if (!tracks.Children.Contains(host) || recording != mine) return;
        host.Children.Clear();
        alignment = match;
        if (match == null)
        {
            host.Children.Add(Text("未能可靠对齐。请确认两次朗读内容相同、音量清晰，并减少环境噪声。", 13, "Muted"));
            return;
        }
        var legend = Row(Text("━ 参考   ", 14, "Accent"), Text("┅ 跟读   ", 14, "Pitch"), Text("相对音高 · 半音", 12, "Muted"));
        var timing = Text("移入查看时间，点击对比片段", 12, "Muted");
        host.Children.Add(Split(legend, timing, new Thickness(0, 7, 0, 3)));
        bool byWord = !pairs && timed && starts.Length > 1 && reference == sample;
        var plot = new PitchOverlay(match, byWord ? starts : []) { Height = 105, Cursor = System.Windows.Input.Cursors.Hand };
        var row = new DockPanel();
        var scale = new StackPanel { Width = 38 };
        foreach (string s in new[] { "+6", "0", "−6" }) { var label = Text(s, 11, "Muted"); label.Height = 35; scale.Children.Add(label); }
        row.Children.Add(scale); row.Children.Add(plot); host.Children.Add(row);
        double At(double x) => Math.Clamp(x / Math.Max(1, plot.ActualWidth) * sample.Duration, 0, sample.Duration);
        plot.MouseMove += (_, e) =>
        {
            var t = At(e.GetPosition(plot).X); var user = match.Map(t);
            int i = byWord ? BeatAt(t) : -1;
            var label = i < 0 ? "" : analysis!["words"]![i]!["text"] + "    ";
            timing.Text = $"{label}参考 {t:F2} s    跟读 {user:F2} s    差 {1000 * (user - t):+0;-0;0} ms";
        };
        plot.MouseLeftButtonDown += (_, e) =>
        {
            double t = At(e.GetPosition(plot).X);
            int i = byWord ? BeatAt(t) : -1;
            double a = i >= 0 ? starts[i] : t - .32, b = i >= 0 ? starts[i + 1] : t + .32;
            Execute(async ct =>
            {
                await player.Play(Slice(sample, a, b), ct);
                await Task.Delay(260, ct);
                await player.Play(Slice(mine, match.Map(a), match.Map(b)), ct);
            });
        };
        host.Children.Add(Text("按声学特征估算时间对应，各自中位音高为 0。无声区留空，时间差含起读延迟。", 12, "Muted"));
    }
    static Clip Slice(Clip clip, double a, double b)
    {
        int Index(double s) => Math.Min(clip.Samples.Length, (int)(Math.Max(0, s) * clip.Format.SampleRate) * clip.Format.BlockAlign);
        return clip with { Samples = clip.Samples[Index(a - .09)..Index(b + .09)] };
    }
}
