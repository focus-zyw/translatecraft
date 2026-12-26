using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;
using NAudio.Wave;

namespace TranslateCraft;

internal sealed partial class PronunciationLab
{
    readonly StackPanel tracks = new();
    readonly DispatcherTimer trackClock = new() { Interval = TimeSpan.FromMilliseconds(45) };
    readonly List<SoundTrace> waves = new();
    void AdvanceTracks()
    {
        foreach (var wave in waves)
        {
            if (wave.Audio != player.Playing) continue;
            wave.Fraction = player.Progress;
            wave.InvalidateVisual();
        }
    }
    readonly ProgressBar level = new() { Height = 6, Width = 118, Maximum = 60, Margin = new Thickness(10, 0, 10, 0) };
    readonly TextBlock elapsed = Text("", 13, "Muted");
    readonly DispatcherTimer meter = new() { Interval = TimeSpan.FromMilliseconds(70) };
    string deviceName = "系统默认";
    string Target => pairs ? CurrentPair[chosen].Spoken : Current.Text;

    void MeterTick()
    {
        int peak = player.Level;
        double db = 20 * Math.Log10(Math.Max(1, peak) / 32768.0);
        level.Value = Math.Clamp(60 + db, 0, 60);
        elapsed.Text = $"{player.Captured / 32000.0:F1} / 20 s    " + (peak >= 32600 ? "过载" : peak < 200 ? "偏低" : $"{db:F0} dBFS");
    }
    Button DeviceMenu()
    {
        var button = Btn("麦克风 ⌄");
        button.ToolTip = deviceName;
        button.Click += (_, _) =>
        {
            if (player.Recording) { Tell("请先结束录音再切换麦克风"); return; }
            var menu = new ContextMenu { PlacementTarget = button, Placement = System.Windows.Controls.Primitives.PlacementMode.Bottom };
            try
            {
                for (int i = -1; i < WaveInEvent.DeviceCount; i++)
                {
                    int index = i;
                    string name = i < 0 ? "系统默认" : WaveInEvent.GetCapabilities(i).ProductName;
                    var entry = new MenuItem { Header = name, IsChecked = player.Device == i };
                    entry.Click += (_, _) => { player.Device = index; deviceName = name; button.ToolTip = name; Tell("录音设备 · " + name); };
                    menu.Items.Add(entry);
                }
                menu.IsOpen = true;
            }
            catch (Exception e) { Tell("读取麦克风失败 · " + e.Message); }
        };
        return button;
    }
    void DrawTracks(Clip mine, Clip? sample)
    {
        waves.Clear();
        tracks.Children.Clear();
        if (sample != null)
        {
            AddTrack("参考", sample);
            trace.Visibility = Visibility.Collapsed;
        }
        AddTrack("我的录音", mine);
        alignment = null;
        if (sample != null)
        {
            var host = new StackPanel();
            tracks.Children.Add(host);
            alignmentTask = AddAlignment(sample, mine, host);
        }
        tracks.Children.Add(Text("横轴按各自时长等比显示   ·   绿色为估算音高   ·   点击波形从该处试听", 12, "Muted"));
        void AddTrack(string label, Clip audio)
        {
            var wave = new SoundTrace { Audio = audio, Height = 51, Cursor = System.Windows.Input.Cursors.Hand };
            waves.Add(wave);
            wave.MouseLeftButtonDown += (_, e) =>
            {
                double fraction = Math.Clamp(e.GetPosition(wave).X / wave.ActualWidth, 0, .99);
                wave.Fraction = fraction; wave.InvalidateVisual();
                Execute(ct => player.Play(audio, ct, fraction));
            };
            var caption = Text($"{label}\n{audio.Duration:F2} s", 13, "Muted");
            caption.Width = 84;
            var line = new DockPanel();
            line.Children.Add(caption); line.Children.Add(wave);
            tracks.Children.Add(line);
        }
    }
    void UpdateTracks()
    {
        if (recording is not Clip mine) return;
        if (!pairs && reference != null) { DrawTracks(mine, reference); return; }
        if (cache.TryGetValue((Target, Lang, api.Provider, Rate), out var sample)) { DrawTracks(mine, sample); return; }
        DrawTracks(mine, null);
        tracks.Children.Add(Btn("载入参考波形", () => Execute(async ct =>
        {
            var sample = await Fetch(Target, ct);
            ct.ThrowIfCancellationRequested();
            DrawTracks(mine, sample);
        })));
    }
}
