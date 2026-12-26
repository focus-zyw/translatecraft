using System.IO;
using System.Windows;
using System.Windows.Media;
using NAudio.Wave;

namespace TranslateCraft;

internal sealed record Clip(byte[] Samples, WaveFormat Format, double[] Peaks, double[] Pitch)
{
    public double Duration => Samples.Length / (double)Format.AverageBytesPerSecond;
    public bool Quiet => !System.Runtime.InteropServices.MemoryMarshal.Cast<byte, short>(Samples.AsSpan()).ContainsAnyExceptInRange((short)-199, (short)199);
    public int[][] Marks { get; init; } = [];
    internal double PitchStep { get; init; } = .01;
    internal static Clip Read(byte[] bytes)
    {
        using var reader = new WaveFileReader(new MemoryStream(bytes));
        var pcm = new byte[reader.Length];
        reader.ReadExactly(pcm);
        return Analyze(pcm, reader.WaveFormat);
    }

    internal static Clip Analyze(byte[] data, WaveFormat format)
    {
        if (format.Encoding != WaveFormatEncoding.Pcm || format.BitsPerSample != 16 || data.Length < 2)
            throw new InvalidDataException("需要 16 位 PCM 语音");
        int stride = Math.Max(1, format.SampleRate / 8000), step = stride * format.BlockAlign;
        var signal = new double[data.Length / step];
        for (int i = 0; i < signal.Length; i++)
        {
            for (int j = 0; j < stride; j++) signal[i] += BitConverter.ToInt16(data, i * step + j * format.BlockAlign);
            signal[i] /= 32768.0 * stride;
        }
        double rate = format.SampleRate / (double)stride;
        var peaks = new double[260];
        for (int i = 0; i < signal.Length; i++)
        {
            int x = (int)((long)i * peaks.Length / signal.Length);
            peaks[x] = Math.Max(peaks[x], Math.Abs(signal[i]));
        }
        var max = Math.Max(.001, peaks.Max());
        for (int i = 0; i < peaks.Length; i++) peaks[i] = Math.Sqrt(peaks[i] / max);
        // Normalized autocorrelation over 40 ms frames. Unvoiced regions stay blank.
        int window = (int)(rate * .04), hop = Math.Max((int)(rate * .01), signal.Length / 900);
        var pitch = new double[signal.Length / hop + 1];
        // Remove low-frequency drift before estimating the local noise floor.
        double baseline = 0;
        double alpha = 1 - Math.Exp(-2 * Math.PI * 55 / rate);
        for (int i = 0; i < signal.Length; i++)
        {
            baseline += alpha * (signal[i] - baseline);
            signal[i] -= baseline;
        }
        var energy = new double[pitch.Length];
        for (int frame = 0; frame < pitch.Length; frame++)
        {
            int start = frame * hop - window / 2;
            if (start < 0 || start + window >= signal.Length) continue;
            for (int j = start; j < start + window; j++) energy[frame] += signal[j] * signal[j] / window;
        }
        var sorted = energy.Order().ToArray();
        var high = sorted[sorted.Length * 9 / 10];
        double gate = Math.Max(4e-7, Math.Max(high * .005, Math.Min(high * .15, sorted[sorted.Length / 5] * 5)));
        for (int frame = 0; frame < pitch.Length; frame++)
        {
            int start = frame * hop - window / 2;
            if (start < 0 || start + window >= signal.Length) continue;
            if (energy[frame] < gate) continue;
            double best = .58, prev = 0, prior = 0;
            for (int lag = (int)(rate / 430); lag <= rate / 65; lag++)
            {
                double ab = 0, aa = 0, bb = 0;
                for (int j = start; j < start + window - lag; j++)
                {
                    double a = signal[j], b = signal[j + lag];
                    ab += a * b; aa += a * a; bb += b * b;
                }
                double corr = ab / Math.Sqrt(aa * bb + 1e-16);
                if (prev > prior && prev >= corr && prev > best)
                {
                    double shift = .5 * (prior - corr) / (prior - 2 * prev + corr);
                    pitch[frame] = rate / (lag - 1 + shift);
                    best = prev + .06;
                }
                prior = prev; prev = corr;
            }
        }
        return new Clip(data, format, peaks, pitch) { PitchStep = hop / rate };
    }
}

internal sealed class SoundTrace : FrameworkElement
{
    internal Clip? Audio;
    internal double Fraction;
    internal double Start, End;
    protected override void OnRender(DrawingContext d)
    {
        double w = ActualWidth, h = ActualHeight;
        var accent = (Brush)FindResource("Accent");
        var faint = (Brush)FindResource("Line");
        var cursor = new Pen(accent, 1.5);
        d.DrawRectangle(Brushes.Transparent, null, new Rect(RenderSize));
        d.DrawLine(new Pen(faint, 1), new Point(0, h / 2), new Point(w, h / 2));
        if (Audio == null || w < 2) return;
        if (End > Start) d.DrawRoundedRectangle((Brush)FindResource("Tint"), null, new Rect(Start * w, 0, (End - Start) * w, h), 6, 6);
        var peaks = Audio.Peaks;
        var pen = new Pen(accent, Math.Max(1, w / peaks.Length * .63));
        for (int i = 0; i < peaks.Length; i++)
        {
            double x = i * w / peaks.Length, v = Math.Max(.8, peaks[i] * h * .43);
            d.PushOpacity(x <= w * Fraction || x >= w * Start && x < w * End ? .96 : .39);
            d.DrawLine(pen, new Point(x, h / 2 - v), new Point(x, h / 2 + v));
            d.Pop();
        }
        var pitchPen = new Pen((Brush)FindResource("Pitch"), 2);
        Point? last = null;
        for (int i = 0; i < Audio.Pitch.Length; i++)
        {
            double hz = Audio.Pitch[i];
            if (hz == 0) { last = null; continue; }
            var point = new Point(i * w / Audio.Pitch.Length, h * (.94 - .88 * Math.Clamp(Math.Log(hz / 65) / Math.Log(430 / 65.0), 0, 1)));
            if (last is Point p && Math.Abs(p.Y - point.Y) < h * .22) d.DrawLine(pitchPen, p, point);
            last = point;
        }
        for (int i = 0; i <= 50; i++)
        {
            double x = i * w / 50;
            d.DrawLine(new Pen(faint, 1), new Point(x, h), new Point(x, h - (i % 5 == 0 ? 9 : 4)));
        }
        d.DrawLine(cursor, new Point(Fraction * w, 4), new Point(Fraction * w, h));
        d.DrawEllipse(accent, null, new Point(Fraction * w, 5), 4, 4);
    }
}

internal sealed class LabAudio : IDisposable
{
    WaveOutEvent? output;
    WaveInEvent? mic;
    int offset;
    Clip? playing;
    public Clip? Playing => playing;
    public bool Recording => mic != null;
    public double Progress => output == null || playing == null ? 0 : Math.Min(1, (offset + output.GetPosition()) / (double)playing.Samples.Length);
    public async Task Play(Clip clip, CancellationToken ct, double fraction = 0)
    {
        ct.ThrowIfCancellationRequested();
        using var device = new WaveOutEvent { DesiredLatency = 100 };
        using var stream = new RawSourceWaveStream(new MemoryStream(clip.Samples), clip.Format);
        offset = (int)(fraction * clip.Samples.Length) / clip.Format.BlockAlign * clip.Format.BlockAlign;
        stream.Position = offset;
        var done = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        device.PlaybackStopped += (_, e) => { if (e.Exception != null) done.TrySetException(e.Exception); else done.TrySetResult(); };
        device.Init(stream);
        output = device; playing = clip;
        try
        {
            device.Play();
            using var cancel = ct.Register(device.Stop);
            await done.Task.WaitAsync(ct);
        }
        finally { if (output == device) { output = null; playing = null; } }
    }

    public int Device = -1;
    public volatile int Level;
    public volatile int Captured;
    internal static int Peak(ReadOnlySpan<byte> samples)
    {
        int peak = 0;
        foreach (var value in System.Runtime.InteropServices.MemoryMarshal.Cast<byte, short>(samples))
            peak = Math.Max(peak, Math.Abs((int)value));
        return peak;
    }
    public async Task<Clip> Capture(CancellationToken ct)
    {
        Level = Captured = 0;
        using var input = new WaveInEvent { DeviceNumber = Device, WaveFormat = new WaveFormat(16000, 16, 1), BufferMilliseconds = 60 };
        using var buffer = new MemoryStream();
        var done = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        input.DataAvailable += (_, e) =>
        {
            buffer.Write(e.Buffer, 0, Math.Min(e.BytesRecorded, 640000 - (int)buffer.Length));
            Captured = (int)buffer.Length;
            Level = Peak(e.Buffer.AsSpan(0, e.BytesRecorded));
        };
        input.RecordingStopped += (_, e) => { if (e.Exception != null) done.TrySetException(e.Exception); else done.TrySetResult(); };
        mic = input;
        try
        {
            input.StartRecording();
            using var stop = ct.Register(input.StopRecording);
            using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(20));
            using var timer = limit.Token.Register(input.StopRecording);
            await done.Task;
            ct.ThrowIfCancellationRequested();
            if (buffer.Length < 6400) throw new IOException("录音过短，请重试");
            var samples = buffer.ToArray();
            return await Task.Run(() => Clip.Analyze(samples, input.WaveFormat), ct);
        }
        finally { if (mic == input) mic = null; }
    }
    public void Finish() => mic?.StopRecording();
    public void Dispose()
    {
        var oldOutput = output;
        var oldMic = mic;
        output = null; playing = null; mic = null;
        oldOutput?.Stop(); oldMic?.StopRecording();
    }
}
