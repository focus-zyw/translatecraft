using NAudio.Dsp;

namespace TranslateCraft;

// Match the spectral envelope rather than matching F0 itself: a pitch error
// should remain visible after time registration.
internal sealed record PitchMatch(double[] Seconds, double[] Model, double[] Voice)
{
    internal const double Hop = .02;
    internal double Map(double seconds)
    {
        double at = Math.Clamp(seconds / Hop, 0, Seconds.Length - 1);
        int i = (int)at;
        return Seconds[i] + (at - i) * (Seconds[Math.Min(i + 1, Seconds.Length - 1)] - Seconds[i]);
    }
    sealed record Frame(double[] Bands, double Level, double Pitch);
    static Frame[] Features(Clip clip)
    {
        int rate = clip.Format.SampleRate;
        int width = Math.Min(1024, (int)(rate * .032));
        var fft = new Complex[1024];
        var window = Enumerable.Range(0, width).Select(i => FastFourierTransform.HannWindow(i, width)).ToArray();
        var frames = new Frame[(int)Math.Ceiling(clip.Duration / Hop)];
        int[] edges = [80, 250, 420, 620, 850, 1100, 1450, 1850, 2350, 3000, 3800, 4800, 6000, 7600];
        var samples = System.Runtime.InteropServices.MemoryMarshal.Cast<byte, short>(clip.Samples.AsSpan());
        for (int f = 0; f < frames.Length; f++)
        {
            Array.Clear(fft);
            int start = (int)(f * Hop * rate) - width / 2;
            for (int k = 0; k < width; k++)
            {
                int idx = (start + k) * clip.Format.Channels;
                if (idx >= 0 && idx < samples.Length) fft[k].X = (float)(samples[idx] * window[k]);
            }
            FastFourierTransform.FFT(true, 10, fft);
            var bands = new double[edges.Length - 1];
            for (int i = 0; i < bands.Length; i++)
                for (int k = edges[i] * 1024 / rate; k < Math.Min(512, edges[i + 1] * 1024 / rate); k++)
                    bands[i] += fft[k].X * fft[k].X + fft[k].Y * fft[k].Y;
            var total = bands.Sum();
            for (int i = 0; i < bands.Length; i++) bands[i] = Math.Log(1 + 500 * bands[i] / (total + 1e-8));
            double norm = Math.Sqrt(bands.Sum(v => v * v) + 1e-9);
            for (int i = 0; i < bands.Length; i++) bands[i] /= norm;
            int p = (int)Math.Round(f * Hop / clip.PitchStep);
            frames[f] = new(bands, total, p < clip.Pitch.Length ? clip.Pitch[p] : 0);
        }
        double peak = frames.Max(f => f.Level);
        for (int i = 0; i < frames.Length; i++)
            frames[i] = frames[i] with { Level = Math.Clamp(1 + Math.Log10((frames[i].Level + 1e-8) / (peak + 1e-8)) / 4, 0, 1) };
        return frames;
    }
    static (int First, int Last) Bounds(Frame[] frames)
    {
        int a = Array.FindIndex(frames, x => x.Level > .25 || x.Pitch > 0);
        int b = Array.FindLastIndex(frames, x => x.Level > .25 || x.Pitch > 0);
        return (Math.Max(0, a - 2), Math.Min(frames.Length - 1, b + 2));
    }
    static double Distance(Frame a, Frame b)
    {
        double d = 0;
        for (int k = 0; k < a.Bands.Length; k++)
        {
            double delta = a.Bands[k] - b.Bands[k];
            d += delta * delta;
        }
        return d * Math.Min(a.Level, b.Level) + .6 * Math.Abs(a.Level - b.Level) + ((a.Pitch > 0) == (b.Pitch > 0) ? 0 : .15);
    }
    static double[] Contour(Frame[] frames)
    {
        var hz = frames.Where(f => f.Pitch > 0).Select(f => f.Pitch).Order().ToArray();
        double mid = hz[hz.Length / 2];
        var values = new double[frames.Length];
        for (int i = 0; i < values.Length; i++)
        {
            var h = frames[i].Pitch;
            if (h <= 0) { values[i] = double.NaN; continue; }
            if (i > 0 && i + 1 < values.Length && frames[i - 1].Pitch > 0 && frames[i + 1].Pitch > 0)
            {
                double a = frames[i - 1].Pitch, b = frames[i + 1].Pitch;
                h = Math.Clamp(h, Math.Min(a, b), Math.Max(a, b));
            }
            values[i] = 12 * Math.Log2(h / mid);
        }
        return values;
    }
    internal static PitchMatch? Align(Clip model, Clip take)
    {
        if (model.Duration > 45 || take.Duration > 21 || model.Pitch.Count(h => h > 0) < 6 || take.Pitch.Count(h => h > 0) < 6) return null;
        var a = Features(model); var b = Features(take);
        if (a.Count(f => f.Pitch > 0) < 3 || b.Count(f => f.Pitch > 0) < 3) return null;
        var (af, al) = Bounds(a); var (bf, bl) = Bounds(b);
        int n = al - af + 1, m = bl - bf + 1;
        if (m < .35 * n || m > 2.8 * n) return null;
        var cost = new double[n + 1, m + 1]; var path = new byte[n + 1, m + 1];
        for (int i = 0; i <= n; i++) for (int j = 0; j <= m; j++) cost[i, j] = double.PositiveInfinity;
        cost[0, 0] = 0;
        for (int i = 1; i <= n; i++)
        {
            int radius = Math.Max(9, m / 4);
            for (int j = Math.Max(1, i * m / n - radius); j <= Math.Min(m, i * m / n + radius); j++)
            {
                var best = cost[i - 1, j - 1];
                if (cost[i - 1, j] + .085 < best) { best = cost[i - 1, j] + .085; path[i, j] = 1; }
                if (cost[i, j - 1] + .085 < best) { best = cost[i, j - 1] + .085; path[i, j] = 2; }
                cost[i, j] = best + Distance(a[af + i - 1], b[bf + j - 1]);
            }
        }
        if (!double.IsFinite(cost[n, m]) || cost[n, m] / Math.Max(n, m) > .55) return null;
        var times = new double[a.Length]; var counts = new int[a.Length];
        int x = n, y = m;
        while (x > 0 && y > 0)
        {
            times[af + x - 1] += bf + y - 1; counts[af + x - 1]++;
            byte dir = path[x, y];
            if (dir != 2) x--;
            if (dir != 1) y--;
        }
        var modelPitch = Contour(a); var voicePitch = Contour(b);
        var aligned = new double[a.Length];
        for (int i = 0; i < a.Length; i++)
        {
            double frame = i < af ? Math.Max(0, bf + i - af) : i > al ? Math.Min(b.Length - 1, bl + i - al) : times[i] / counts[i];
            times[i] = frame * Hop;
            aligned[i] = voicePitch[(int)Math.Round(frame)];
        }
        int overlap = aligned.Zip(modelPitch).Count(p => double.IsFinite(p.First) && double.IsFinite(p.Second));
        if (overlap < Math.Max(3, modelPitch.Count(double.IsFinite) / 4)) return null;
        return new(times, modelPitch, aligned);
    }
}
