using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Threading;

namespace TranslateCraft;

internal sealed partial class PronunciationLab
{
    readonly StackPanel rhythm = new();
    readonly List<Border> beats = new();
    readonly TextBlock followText = Text("", 13, "Pitch");
    readonly TextBlock beatInfo = Text("", 12, "Muted");
    double[] starts = [];
    bool timed, shadowing;
    int delayMs = 450;
    Button shadowButton = null!, shadowRecord = null!, delayButton = null!;
    FrameworkElement ShadowControls()
    {
        Free(beatInfo); Free(followText);
        shadowButton = Btn("影子跟读", () => BeginShadow(false));
        shadowButton.ToolTip = "只播放参考音，跟着绿色标记开口，不录音";
        shadowRecord = Btn("跟读并录音", () => BeginShadow(true));
        shadowRecord.ToolTip = "请戴耳机，倒计时后播放并开启麦克风，最长 20 秒";
        delayButton = Btn($"延迟 {delayMs} ms");
        delayButton.Click += (_, _) =>
        {
            delayMs = delayMs switch { 450 => 700, 700 => 1000, 1000 => 250, _ => 450 };
            delayButton.Content = $"延迟 {delayMs} ms";
        };
        var labels = Row(Text("● 重读   ", 12, "Accent"), Text("○ 轻读    ", 12, "Muted"), beatInfo);
        var info = new StackPanel(); info.Children.Add(labels); info.Children.Add(followText);
        return Split(info, Row(delayButton, shadowButton, shadowRecord), new Thickness(0, 0, 0, 0));
    }
    void BuildRhythm()
    {
        beats.Clear(); rhythm.Children.Clear();
        if (analysis == null) return;
        var data = analysis["words"]!.AsArray();
        int count = data.Count;
        starts = new double[count + 1];
        double length = reference?.Duration ?? 1;
        starts[count] = length;
        timed = reference != null;
        for (int i = 0; i < count && timed; i++)
        {
            int offset = data[i]!["offset"]!.GetValue<int>();
            var mark = reference!.Marks.FirstOrDefault(m => m.Length >= 2 && m[0] == offset);
            if (mark == null || mark[1] < 0 || mark[1] >= length * 1000 || (i > 0 && mark[1] <= starts[i - 1] * 1000)) { timed = false; break; }
            starts[i] = mark[1] / 1000.0;
        }
        if (!timed)
        {
            for (int i = 0; i < count; i++) starts[i + 1] = starts[i] + Math.Max(2, data[i]!["text"]!.ToString().Length);
            for (int i = 0; i <= count; i++) starts[i] *= length / starts[count];
        }
        beatInfo.Text = timed ? "建议节拍 · 逐词时间（声学参考）" : "建议节拍 · 估算词边界（非声学对齐）";
        var grid = new Grid();
        var strip = new WrapPanel();
        bool wrap = count > 12;
        for (int i = 0; i < count; i++)
        {
            int index = i;
            var word = data[i]!["text"]!.ToString();
            string beat = data[i]!["beat"]?.ToString() ?? "light";
            bool strong = beat is "strong" or "focus";
            var label = Text((strong ? "● " : "○ ") + word, beat == "focus" ? 16 : 13, strong ? "Accent" : "Muted");
            label.TextWrapping = TextWrapping.NoWrap; label.TextTrimming = TextTrimming.CharacterEllipsis;
            label.HorizontalAlignment = HorizontalAlignment.Center;
            if (beat == "focus") label.FontWeight = FontWeights.Bold;
            var bar = new Border { Height = beat switch { "focus" => 7, "strong" => 5, "weak" => 1, _ => 2 }, CornerRadius = new CornerRadius(3) };
            bar.SetResourceReference(BackgroundProperty, strong ? "Accent" : "Line");
            var stack = new StackPanel { VerticalAlignment = VerticalAlignment.Bottom };
            stack.Children.Add(label); stack.Children.Add(bar);
            var box = new Border
            {
                Child = stack,
                Margin = new Thickness(2),
                Padding = new Thickness(3, 3, 3, 5),
                CornerRadius = new CornerRadius(6),
                Height = 40,
                Background = Brushes.Transparent,
                Cursor = System.Windows.Input.Cursors.Hand
            };
            box.ToolTip = word + " · " + (beat switch { "focus" => "信息焦点", "strong" => "建议重读", "weak" => "可弱读", _ => "轻读" }) +
                (timed ? $" · {starts[i]:F2} – {starts[i + 1]:F2} 秒" : "") + " · 从这里播放";
            box.MouseLeftButtonDown += (_, _) => Execute(async ct =>
            {
                if (reference == null) await PrepareClip(ct);
                ct.ThrowIfCancellationRequested();
                seek = starts[index] / reference!.Duration;
                clock.Start(); await player.Play(reference, ct, seek);
                Timeline(0);
            });
            beats.Add(box);
            if (wrap) strip.Children.Add(box);
            else
            {
                grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(starts[i + 1] - starts[i], GridUnitType.Star), MinWidth = 36 });
                Grid.SetColumn(box, i); grid.Children.Add(box);
            }
        }
        rhythm.Children.Add(wrap ? strip : grid);
        followText.Text = "";
    }
    int BeatAt(double t)
    {
        if (starts.Length < 2 || t < starts[0] || t >= starts[^1]) return -1;
        return Array.FindLastIndex(starts, x => x <= t);
    }
    void Follow(double t)
    {
        if (pairs || principles || analysis == null) return;
        int now = BeatAt(t), echo = shadowing ? BeatAt(t - delayMs / 1000.0) : -1;
        for (int i = 0; i < beats.Count; i++)
        {
            var box = beats[i];
            if (i == now || i == echo) box.SetResourceReference(BackgroundProperty, "Tint");
            else box.Background = Brushes.Transparent;
            box.BorderThickness = new Thickness(0, 0, 0, i == echo ? 3 : 0);
            box.SetResourceReference(Border.BorderBrushProperty, "Pitch");
        }
        string Word(int i) => i < 0 ? "…" : analysis["words"]![i]!["text"]!.ToString();
        if (shadowing) followText.Text = $"参考  {Word(now)}     跟读  {Word(echo)}";
    }
    void EndShadow()
    {
        if (!shadowing) return;
        shadowing = false;
        shadowButton.IsEnabled = shadowRecord.IsEnabled = delayButton.IsEnabled = true;
        followText.Text = "";
        Follow(-1);
        RecordControls();
    }
    void BeginShadow(bool record)
    {
        if (analysis == null) { Tell("请等待语流分析完成"); return; }
        if (shadowing) return;
        Execute(async ct =>
        {
            shadowing = true;
            shadowButton.IsEnabled = shadowRecord.IsEnabled = delayButton.IsEnabled = false;
            RecordControls();
            if (reference == null) await PrepareClip(ct);
            ct.ThrowIfCancellationRequested();
            var sample = reference!;
            int tail = delayMs + 850;
            if (record && sample.Duration + tail / 1000.0 > 19.8)
            { Tell("录音最长 20 秒，请缩短练习句或选择不录音跟读。"); return; }
            scroll.ScrollToTop();
            for (int i = 3; i > 0; i--)
            {
                followText.Text = $"准备   {i}";
                Tell((record ? "请戴耳机 · 即将开启麦克风" : "本轮不录音") + $" · 参考音开始后约 {delayMs} 毫秒跟读");
                await Task.Delay(1000, ct);
            }
            Task<Clip>? pending = null;
            try
            {
                if (record)
                {
                    ForgetRecording();
                    pending = player.Capture(ct);
                    if (pending.IsCompleted) await pending;
                    MeterTick(); meter.Start(); RecordControls();
                }
                Tell(record ? "跟读中 · 正在录音，结束后自动停止" : "跟读中 · 按绿色下划线提示开口");
                Timeline(0); clock.Start();
                var playback = player.Play(sample, ct);
                if (pending != null && await Task.WhenAny(playback, pending) == pending && pending.IsFaulted)
                { player.Dispose(); await pending; }
                await playback;
                clock.Stop();
                var watch = System.Diagnostics.Stopwatch.StartNew();
                while (watch.ElapsedMilliseconds < tail)
                {
                    Follow(sample.Duration + watch.Elapsed.TotalSeconds);
                    await Task.Delay(35, ct);
                }
                if (pending != null)
                {
                    player.Finish();
                    var mine = await pending;
                    ct.ThrowIfCancellationRequested();
                    recording = mine; UpdateTracks();
                    Tell(mine.Quiet || mine.Pitch.All(p => p == 0) ? "录音较弱，未取得稳定音高，请检查耳机与麦克风。" : "跟读完成 · 点击对比或查看音高对齐");
                }
                else Tell("影子跟读完成 · 未开启麦克风");
                Timeline(0);
                if (!record || recording is { Quiet: false })
                {
                    var id = Guid.NewGuid().ToString("N");
                    if (record) recordingAttempt = id;
                    await Complete(Target, "shadow", "complete", id);
                }
            }
            finally
            {
                if (!ct.IsCancellationRequested)
                {
                    meter.Stop();
                    if (pending is { IsCompleted: false }) { player.Finish(); try { await pending; } catch (Exception) { /* Preserve playback error. */ } }
                }
                else if (pending != null) { try { await pending; } catch (OperationCanceledException) { } }
            }
        });
    }
}
