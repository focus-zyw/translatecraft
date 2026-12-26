namespace TranslateCraft;

internal enum PairMode { Compare, Blind, Abx, Context, DualSpeak }
internal enum QuizPhase { Idle, Playing, Ready, Answered, Canceled }

internal sealed class PairQuizState
{
    internal PairMode Mode { get; private set; } = PairMode.Compare;
    internal QuizPhase Phase { get; private set; } = QuizPhase.Idle;
    internal int SessionId { get; private set; }
    internal bool Swapped { get; private set; }
    internal int AnswerSlot { get; private set; }
    internal int ChosenSlot { get; set; }
    internal int Correct { get; private set; }
    internal int Attempts { get; private set; }
    internal int AbxStep { get; private set; } = -1;
    internal string? FrameId { get; private set; }
    internal string? AudioBasis { get; private set; }

    internal bool IsQuiz => Mode is PairMode.Blind or PairMode.Abx or PairMode.Context;
    internal bool IsAnswered => Phase == QuizPhase.Answered;
    internal bool IsReady => Phase == QuizPhase.Ready;

    internal int CanonicalSide(int visualSlot) => Swapped ? 1 - visualSlot : visualSlot;
    internal int VisualSlot(int canonicalSide) => Swapped ? 1 - canonicalSide : canonicalSide;

    internal static string ModeKey(PairMode mode) => mode switch
    {
        PairMode.Blind => "blind",
        PairMode.Abx => "abx",
        PairMode.Context => "context",
        PairMode.DualSpeak => "dual-speak",
        _ => "compare"
    };

    internal static PairMode ParseMode(string? key) => key switch
    {
        "blind" => PairMode.Blind,
        "abx" => PairMode.Abx,
        "context" => PairMode.Context,
        "dual-speak" => PairMode.DualSpeak,
        _ => PairMode.Compare
    };

    internal static string ModeLabelZh(string? key) => key switch
    {
        "abx" => "ABX",
        "context" => "句中",
        "blind" => "盲听",
        "dual-speak" => "双词挑战",
        _ => "对照"
    };

    internal void EnterDualSpeak()
    {
        SessionId++;
        Mode = PairMode.DualSpeak;
        Phase = QuizPhase.Idle;
        Swapped = false;
        AbxStep = -1;
        FrameId = null;
        AudioBasis = null;
    }

    internal void ResetToCompare(int chosenSlot = 0)
    {
        SessionId++;
        Mode = PairMode.Compare;
        Phase = QuizPhase.Idle;
        Swapped = false;
        ChosenSlot = Math.Clamp(chosenSlot, 0, 1);
        AbxStep = -1;
        FrameId = null;
        AudioBasis = null;
    }

    internal void InvalidateSession()
    {
        SessionId++;
        AbxStep = -1;
        if (Phase == QuizPhase.Playing) Phase = QuizPhase.Canceled;
    }

    internal void StartQuestion(PairMode mode, bool swap, int answerSlot, string? frameId = null, string? audioBasis = null)
    {
        if (mode == PairMode.Compare) throw new ArgumentException("Quiz mode required", nameof(mode));
        SessionId++;
        Mode = mode;
        Phase = QuizPhase.Idle;
        Swapped = swap;
        AnswerSlot = Math.Clamp(answerSlot, 0, 1);
        ChosenSlot = 0;
        AbxStep = -1;
        FrameId = mode == PairMode.Context ? frameId : null;
        AudioBasis = mode == PairMode.Abx ? audioBasis : null;
    }

    internal int BeginPlayback()
    {
        SessionId++;
        if (Phase != QuizPhase.Answered) Phase = QuizPhase.Playing;
        AbxStep = -1;
        return SessionId;
    }

    internal bool SetAbxStep(int session, int step)
    {
        if (session != SessionId) return false;
        AbxStep = step;
        return true;
    }

    internal bool MarkHeard(int session)
    {
        if (session != SessionId) return false;
        AbxStep = -1;
        if (Phase == QuizPhase.Playing)
        {
            Phase = QuizPhase.Ready;
            return true;
        }
        return false;
    }

    internal bool TryGrade(int uiSlot, out int canonicalAnswer, out int canonicalChoice, out bool isCorrect)
    {
        canonicalAnswer = CanonicalSide(AnswerSlot);
        canonicalChoice = CanonicalSide(uiSlot);
        isCorrect = false;
        if (!IsQuiz || Phase != QuizPhase.Ready || uiSlot is not (0 or 1))
            return false;
        SessionId++;
        Phase = QuizPhase.Answered;
        ChosenSlot = uiSlot;
        Attempts++;
        isCorrect = uiSlot == AnswerSlot;
        if (isCorrect) Correct++;
        return true;
    }

    internal static string FillSentence(ContrastFrame frame, string word)
    {
        int idx = frame.Sentence.IndexOf("___", StringComparison.Ordinal);
        if (idx < 0) return frame.Sentence;
        string replacement = idx == 0 && word.Length > 0 ? char.ToUpperInvariant(word[0]) + word[1..] : word;
        return frame.Sentence[..idx] + replacement + frame.Sentence[(idx + 3)..];
    }

    internal static IReadOnlyList<ContrastGroup> FilterGroups(ContrastBank bank, string categoryFilter, string query)
    {
        var q = (query ?? "").Trim();
        return bank.Groups.Where(g =>
        {
            if (categoryFilter != "all" && !string.Equals(g.Category, categoryFilter, StringComparison.Ordinal))
                return false;
            if (q.Length == 0) return true;
            if (g.TitleZh.Contains(q, StringComparison.OrdinalIgnoreCase)
                || g.Id.Contains(q, StringComparison.OrdinalIgnoreCase)
                || g.Labels.Any(l => l.Contains(q, StringComparison.OrdinalIgnoreCase)))
                return true;
            return g.Pairs.Any(p => p.Words.Any(w =>
                w.Text.Contains(q, StringComparison.OrdinalIgnoreCase)
                || w.MeaningZh.Contains(q, StringComparison.OrdinalIgnoreCase)));
        }).ToArray();
    }

    internal static ContrastFrame? PickFrame(ContrastPair pair, string locale, string? preferredFrameId = null)
    {
        var frames = (pair.Frames ?? []).Where(f => f.Locales == null || f.Locales.Length == 0 || f.Locales.Contains(locale, StringComparer.Ordinal)).ToArray();
        if (frames.Length == 0) return null;
        if (!string.IsNullOrEmpty(preferredFrameId))
        {
            var exact = frames.FirstOrDefault(f => f.Id == preferredFrameId);
            if (exact != null) return exact;
        }
        return frames[0];
    }
}
