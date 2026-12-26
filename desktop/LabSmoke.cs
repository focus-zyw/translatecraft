#if DEBUG
using System.IO;
namespace TranslateCraft;

internal sealed partial class PronunciationLab
{
    internal async Task TestLab(Action<string> snapshot, App app)
    {
        async Task Idle()
        {
            for (int i = 0; i < 250 && operation != null; i++) await Task.Delay(60);
            if (operation != null) throw new Exception("Timed out: " + note.Text);
            await Task.Delay(120);
        }
        await Idle();
        if (analysis == null || reference == null || reference.Pitch.All(h => h == 0) || tokens.Count != 7)
            throw new Exception("Flow: " + note.Text);
        snapshot("lab-flow");
        if (Environment.GetEnvironmentVariable("TC_TEST_SHADOW_HUMAN") == "1")
        {
            var owner = System.Windows.Window.GetWindow(this);
            owner.Activate();
            if (System.Windows.MessageBox.Show(owner, "戴好耳机，点击确定。倒计时 3 秒后，慢半拍跟着读：\n\nI can meet you at the station.\n\n播放时本机录音，随后自动对比回放。不会上传或保存声音。", "山岚 · 影子跟读测试", System.Windows.MessageBoxButton.OKCancel) != System.Windows.MessageBoxResult.OK) return;
            BeginShadow(true); await Idle();
            var take = recording ?? throw new Exception(note.Text);
            var compare = recordingBar.Children.OfType<System.Windows.Controls.Button>().Single(b => Equals(b.Content, "对比"));
            compare.RaiseEvent(new System.Windows.RoutedEventArgs(System.Windows.Controls.Button.ClickEvent)); await Idle();
            if (note.Text != "对比完成" || player.Recording || shadowing) throw new Exception(note.Text);
            if (alignmentTask != null) await alignmentTask;
            File.WriteAllText("shadow-check.txt", $"{take.Duration:F2}s | voiced {take.Pitch.Count(p => p > 0)} | peak {LabAudio.Peak(take.Samples)} | comparison passed | aligned {alignment != null}");
            System.Windows.MessageBox.Show(owner, $"完成 {take.Duration:F1} 秒影子跟读与回放。关闭后丢弃录音。", "本机测试完成");
            return;
        }
        if (Environment.GetEnvironmentVariable("TC_TEST_SCORE") == "1")
        {
            if (!timed || beats.Count != 7 || BeatAt(starts[4]) != 4) throw new Exception("Rhythm timing failed");
            int delay = reference.Format.SampleRate / 5 * reference.Format.BlockAlign;
            int split = reference.Samples.Length / 2 / reference.Format.BlockAlign * reference.Format.BlockAlign;
            byte[] shifted = [.. new byte[delay], .. reference.Samples[..split], .. new byte[delay], .. reference.Samples[split..]];
            var testTake = TranslateCraft.Clip.Analyze(shifted, reference.Format);
            var testMatch = PitchMatch.Align(reference, testTake) ?? throw new Exception("No alignment");
            if (Math.Abs(testMatch.Map(.45) - .65) > .08 || Math.Abs(testMatch.Map(1.65) - 2.05) > .08
                || testMatch.Seconds.Zip(testMatch.Seconds.Skip(1)).Any(x => x.First > x.Second)
                || PitchMatch.Align(reference, TranslateCraft.Clip.Analyze(new byte[delay], reference.Format)) != null)
                throw new Exception($"Alignment mismatch: {testMatch.Map(.45)} {testMatch.Map(1.65)}");
            recording = testTake; UpdateTracks(); await alignmentTask!; RecordControls(); await Idle();
            snapshot("lab-pitch"); ForgetRecording();
            BeginShadow(false);
            for (int wait = 0; wait < 120 && shadowing && (player.Progress < .43 || !beats.Any(b => b.BorderThickness.Bottom > 0)); wait++) await Task.Delay(50);
            if (!shadowing || player.Recording || !beats.Any(b => b.BorderThickness.Bottom > 0)) throw new Exception("Shadow mode");
            snapshot("lab-shadow"); await Idle();
            if (shadowing || recording != null || !note.Text.Contains("未开启麦克风")) throw new Exception("Shadow cleanup");
            var persisted=await RefreshPlan();
            if(!persisted["completed"]!.AsArray().Any(x=>x!.ToString()==TaskKey(Target)))throw new Exception("Shadow progress lost");
            var sample = System.Text.Json.Nodes.JsonNode.Parse(File.ReadAllText(Path.Combine("..", "..", "tests", "wpf_score.json")))!;
            recording = reference;
            UpdateTracks();
            if (tracks.Children.Count != 4 || LabAudio.Peak([0, 128]) != 32768) throw new Exception("Track or meter error");
            RecordControls();
            RenderScore(sample, reference, "en-US");
            var fixture = Take.Parse(Target, Lang, sample);
            var path = Path.Combine(Environment.CurrentDirectory, "test-training.json");
            training.Clear();
            shadowDone.Clear();
            training.Add(fixture with { At = DateTimeOffset.Now.AddDays(-2), Total = 68, Phones = [new SoundGrade("meet", "i", 60)] });
            var plan = DailyPlan(DateTime.Today);
            if (plan.Count != 3 || plan[0].Text != "meet" || plan[1].Text != Target || plan.Any(l => l.Done)) throw new Exception("Daily selection failed");
            shadowDone.Add((DateTime.Today, Lang, "meet"));
            if (!DailyPlan(DateTime.Today)[0].Done) throw new Exception("Daily progress failed");
            shadowDone.Clear(); training.Clear();
            training.Add(fixture with { Total = 70, Phones = [new SoundGrade("ship", "ɪ", 50)] });
            SaveTake(Target, Lang, sample);
            var savedLog = new TrainingLog(path);
            if (savedLog.Matches(Target, Lang).Count() != 2 || savedLog.Weak(Lang).First().Sound != "ɪ"
               || savedLog.Weak("en-GB").Any() || savedLog.Items[0].Phones.Length != 18 || savedLog.Items[0].Words.Length != 7)
                throw new Exception("Progress log error");
            savedLog.Add(fixture with { Phones = [new SoundGrade("ship", "ɪ", 100), new SoundGrade("ship", "ɪ", 100)] });
            if (savedLog.Weak(Lang).Any()) throw new Exception("Weak phone did not recover");
            training.Clear();
            if (new TrainingLog(path).Items.Count != 0) throw new Exception("History clear failed");
            RenderScore(sample, reference, "en-US");
            RecordControls();
            await Idle();
            snapshot("lab-score");
            var tiles = (System.Windows.Controls.WrapPanel)report.Children[3];
            if (tiles.Children.Count != 7) throw new Exception("Missing word scores");
            var tile = (System.Windows.Controls.StackPanel)((System.Windows.Controls.Border)tiles.Children[0]).Child;
            var phones = (System.Windows.Controls.WrapPanel)tile.Children[1];
            var first = (System.Windows.Controls.Button)phones.Children[0];
            first.RaiseEvent(new System.Windows.RoutedEventArgs(System.Windows.Controls.Button.ClickEvent));
            if (operation == null) throw new Exception("Missing phone playback");
            await Idle();
            var guidanceGrid = (System.Windows.Controls.Grid)report.Children[2];
            if (!((System.Windows.Controls.TextBlock)guidanceGrid.Children[0]).Text.Contains("/aɪ/"))
                throw new Exception("Missing phone feedback");
            ForgetRecording(); RecordControls();
        }
        if (Environment.GetEnvironmentVariable("TC_TEST_MIC") == "1")
        {
            void Click(string label)
            {
                var button = recordingBar.Children.OfType<System.Windows.Controls.Button>()
                    .Single(b => Equals(b.Content, label));
                button.RaiseEvent(new System.Windows.RoutedEventArgs(System.Windows.Controls.Button.ClickEvent));
            }
            bool human = Environment.GetEnvironmentVariable("TC_TEST_HUMAN") == "1";
            if (human)
            {
                var owner = System.Windows.Window.GetWindow(this);
                owner.Activate();
                if (System.Windows.MessageBox.Show(owner, "点击确定后倒计时 3 秒，随后请读：\n\nI can meet you at the station.\n\n录音 7 秒后自动对比回放。仅在本机处理，不保存录音、不上传。", "山岚 · 真人跟读测试", System.Windows.MessageBoxButton.OKCancel) != System.Windows.MessageBoxResult.OK) return;
                var prompt = Text("", 28, "Accent");
                page.Children.Insert(0, prompt);
                for (int i = 3; i > 0; i--) { prompt.Text = $"准备跟读   {i}"; await Task.Delay(1000); }
                prompt.Text = "请朗读   I can meet you at the station.";
            }
            Click("录音对比");
            await Task.Delay(350);
            if (Environment.GetEnvironmentVariable("TC_TEST_MIC_REFERENCE") == "1")
            {
                using var speaker = new LabAudio();
                await speaker.Play(reference, CancellationToken.None);
            }
            else await Task.Delay(human ? 6000 : 2200);
            await Task.Delay(650);
            if (player.Recording) Click("结束录音");
            else if (!human || recording == null) throw new Exception("Microphone: " + note.Text);
            await Idle();
            var audio = recording ?? throw new Exception(note.Text);
            var peak = audio.Samples.Chunk(2).Max(b => Math.Abs((int)BitConverter.ToInt16(b)));
            File.WriteAllText("mic-check.txt", $"{audio.Duration:F2}s | peak {peak}/32768 | voiced {audio.Pitch.Count(p => p > 0)} | quiet {audio.Quiet}");
            if (audio.Quiet != (peak < 200)) throw new Exception("Incorrect volume warning");
            if (peak == 0 || audio.Duration < 2) throw new Exception("Missing microphone signal");
            Click("对比"); await Idle();
            if (note.Text != "对比完成") throw new Exception(note.Text);
            File.AppendAllText("mic-check.txt", " | comparison passed");
            if (human)
            {
                var message = audio.Pitch.Any(h => h > 0) ? "已检测到人声基频。" : "未检测到稳定音高，请检查麦克风。";
                System.Windows.MessageBox.Show(System.Windows.Window.GetWindow(this), $"已完成 {audio.Duration:F1} 秒跟读与回放。{message}\n关闭后丢弃录音，本次不进行云端评分。", "本机测试完成");
            }
            return;
        }
        if (trace.End <= trace.Start) throw new Exception("No word timing: " + System.Text.Json.JsonSerializer.Serialize(reference.Marks));
        PlayFragment(); await Idle();
        if (note.Text != "片段播放完成") throw new Exception(note.Text);
        SelectCue(1);
        PlayFragment(); await Idle();
        if (note.Text != "片段播放完成") throw new Exception(note.Text);
        if (cue != 1 || prompts.Count < 3) throw new Exception("Missing cues");
        TogglePlay();
        await Idle();
        if (note.Text != "播放完成") throw new Exception("Play: " + note.Text);
        SelectMode(true);
        await Idle();
        snapshot("lab-pairs");
        app.Theme(true);
        await Idle();
        snapshot("lab-pairs-night");
        app.Theme(false);
        Alternate();
        await Idle();
        if (cache.Count < 3 || !note.Text.StartsWith("点击卡片")) throw new Exception("Compare: " + note.Text);
        StartQuestion(); await Idle();
        if (!heard) throw new Exception("Blind listen: " + note.Text);
        Pick(answer); Pick(answer);
        if (attempts != 1 || correct != 1) throw new Exception("Duplicate grade");
        StartQuestion(); await Idle(); Pick(1 - answer);
        if (attempts != 2 || correct != 1) throw new Exception("Grade mismatch");
        var saved = new LabHistory(HistoryPath);
        if (saved.Error != null || saved.Items.Count < 2 || saved.Items[0].Correct || !saved.Items[1].Correct)
            throw new Exception("History reload failed");
        var failed = new MistakeItem(CurrentGroup.Id, CurrentPairData.Id, "blind");
        if (!Mistakes().Contains(failed)) throw new Exception("Missing mistake");
        ReviewPairs([failed]); await Idle();
        if (!heard || !reviewing || CurrentGroup.Id != failed.GroupId || CurrentPairData.Id != failed.PairId) throw new Exception("Review failed");
        snapshot("lab-quiz");
        Shortcut(answer == 0 ? System.Windows.Input.Key.D1 : System.Windows.Input.Key.D2);
        if (!answered || Mistakes().Contains(failed) || attempts != 3 || correct != 2)
            throw new Exception("Keyboard grading failed");
        Shortcut(System.Windows.Input.Key.Enter);
        if (quiz || reviewing) throw new Exception("Review did not end");
        // Batch B verification: >= 12 groups, >= 48 pairs, ABX + Sentence-in-Context + cross-mode mistake review
        if (bank.Groups.Count < 12 || bank.VerifiedPairCount < 48) throw new Exception("Incomplete Batch B contrast bank");
        foreach (var gid in new[] { "cons-theta-f", "cons-eth-d", "cons-v-f", "cons-n-l" })
            if (bank.FindGroup(gid)?.Pairs.Any(p => (p.Frames?.Length ?? 0) > 0) != true)
                throw new Exception("Missing Batch B group/frames: " + gid);

        // ABX mode flow + screenshot + mistake review
        SelectPairById("cons-theta-f", "pair-three-free");
        SwitchPairMode(PairMode.Abx); await Idle();
        if (!heard || quizState.Mode != PairMode.Abx || quizState.AudioBasis != "same-tts-basic")
            throw new Exception("ABX mode failed: " + note.Text);
        snapshot("lab-abx");
        Pick(1 - answer); // intentional mistake in ABX
        var abxMistake = new MistakeItem("cons-theta-f", "pair-three-free", "abx");
        if (!Mistakes().Contains(abxMistake)) throw new Exception("Missing ABX mistake");
        ReviewPairs([abxMistake]); await Idle();
        if (!heard || !reviewing || quizState.Mode != PairMode.Abx) throw new Exception("ABX mistake review failed");
        Pick(answer);
        if (Mistakes().Contains(abxMistake)) throw new Exception("ABX mistake did not clear");
        Shortcut(System.Windows.Input.Key.Enter);

        // Sentence-in-context mode flow + cloze screenshot + revealed screenshot
        SelectPairById("cons-n-l", "pair-need-lead");
        SwitchPairMode(PairMode.Context); await Idle();
        if (!heard || quizState.Mode != PairMode.Context || quizState.FrameId != "frame-need-lead-1")
            throw new Exception("Context mode failed: " + note.Text);
        snapshot("lab-context");
        Pick(answer);
        if (!answered) throw new Exception("Context grading failed");
        snapshot("lab-context-revealed");
        SwitchPairMode(PairMode.Compare);

        // Batch C verification: >= 30 groups, >= 400 pairs, 7 special drills, Dual-Word Speaking Challenge
        if (bank.Groups.Count < 30 || bank.VerifiedPairCount < 400) throw new Exception("Incomplete Batch C contrast bank");
        SelectPairById("special-word-stress", bank.FindGroup("special-word-stress")!.Pairs[0].Id);
        await Idle();
        snapshot("lab-special");
        SelectPairById("vowel-kit-fleece", "pair-ship-sheep");
        SwitchPairMode(PairMode.DualSpeak);
        var shipClip = await Fetch("ship", CancellationToken.None);
        var sheepClip = await Fetch("sheep", CancellationToken.None);
        int mistakesBeforeDual = Mistakes().Count;
        // Inject quiet clip first — must never count as mistake
        var quietClip = TranslateCraft.Clip.Analyze(new byte[shipClip.Format.AverageBytesPerSecond / 2], shipClip.Format);
        InjectDualClipsForTest(quietClip, null);
        if (Mistakes().Count != mistakesBeforeDual) throw new Exception("Quiet dual clip recorded as mistake");
        // Inject valid clips and capture Dual-Word Speaking Challenge view
        InjectDualClipsForTest(shipClip, sheepClip);
        await Idle();
        snapshot("lab-dual");
        SwitchPairMode(PairMode.Compare);

        // Verify disk persistence of multi-mode history
        var reloadedHist = new LabHistory(HistoryPath);
        if (reloadedHist.Error != null
            || !reloadedHist.Items.Any(i => i.EffectiveMode == "abx" && i.AudioBasis == "same-tts-basic")
            || !reloadedHist.Items.Any(i => i.EffectiveMode == "context" && i.FrameId == "frame-need-lead-1"))
            throw new Exception("Multi-mode history persistence failed");

        foreach (var item in bank.Groups)
            foreach (var p in item.Pairs)
                if (p.Words.Length != 2 || p.Words.Any(w => string.IsNullOrWhiteSpace(w.Text) || string.IsNullOrWhiteSpace(w.Ipa) || string.IsNullOrWhiteSpace(w.MeaningZh)))
                    throw new Exception("Invalid pair: " + p.Id);
        // Verify behavior remains invariant when group and pair order are reversed
        var asm = typeof(ContrastBank).Assembly;
        using (var st = asm.GetManifestResourceStream("TranslateCraft.Data.contrast-bank.json")!)
        using (var sr = new StreamReader(st))
        {
            var doc = System.Text.Json.Nodes.JsonNode.Parse(sr.ReadToEnd())!.AsObject();
            var gs = doc["groups"]!.AsArray();
            var revG = new System.Text.Json.Nodes.JsonArray();
            for (int gi = gs.Count - 1; gi >= 0; gi--)
            {
                var gObj = gs[gi]!.DeepClone().AsObject();
                var ps = gObj["pairs"]!.AsArray();
                var revP = new System.Text.Json.Nodes.JsonArray();
                for (int pi = ps.Count - 1; pi >= 0; pi--) revP.Add(ps[pi]!.DeepClone());
                gObj["pairs"] = revP;
                revG.Add(gObj);
            }
            doc["groups"] = revG;
            UseBank(ContrastBank.LoadJson(doc.ToJsonString()));
        }
        if (bank.FindPairForSoundAndWord("ng", "sing", Lang)?.Pair.Id != "pair-sin-sing")
            throw new Exception("Shuffled bank sound mapping failed");
        UseBank(ContrastBank.Default);
        SelectPairById("cons-esh-ch", "pair-share-chair");
        ((System.Windows.Controls.Button)tabs.Children[2]).RaiseEvent(new System.Windows.RoutedEventArgs(System.Windows.Controls.Button.ClickEvent));
        if (!principles) throw new Exception("Map navigation failed");
        if (Order.Distinct().Count() != Sounds.Length || Sounds.Select(s => s.Ipa).Distinct().Count() != Sounds.Length
            || Sounds.Any(s => PhonemeCatalog.Default.FindById(s.Id) == null)) throw new Exception("Incomplete chart");
        foreach (int i in Order)
        {
            SwitchSound(i);
            if (Other < 0 || Sounds[i].Words.Length != 4 || Sounds[i].Pitfall.Length < 10) throw new Exception(Symbol(i));
            var demo = Tract(Symbol(i));
            var bar = (System.Windows.Controls.DockPanel)demo.Children[1];
            var slider = (System.Windows.Controls.Slider)bar.Children[3];
            foreach (double t in new[] { 0, .28, .55, .75, 1 }) slider.Value = t;
        }
        SwitchSoundById("price"); await Idle();
        var mapGrid = (System.Windows.Controls.Grid)page.Children[0];
        var mapRight = (System.Windows.Controls.StackPanel)((System.Windows.Controls.Border)mapGrid.Children[1]).Child;
        var animation = (System.Windows.Controls.StackPanel)mapRight.Children[1];
        var controls = (System.Windows.Controls.DockPanel)animation.Children[1];
        var progress = (System.Windows.Controls.Slider)controls.Children[3];
        var animate = (System.Windows.Controls.Button)controls.Children[0];
        void ToggleDemo() => animate.RaiseEvent(new System.Windows.RoutedEventArgs(System.Windows.Controls.Button.ClickEvent));
        ToggleDemo(); await Task.Delay(430);
        double pos = progress.Value;
        await Task.Delay(240);
        if (progress.Value <= pos) throw new Exception("Tongue animation did not move");
        ToggleDemo(); pos = progress.Value;
        await Task.Delay(150);
        if (progress.Value != pos) throw new Exception("Pause failed");
        progress.Value = .65; await Idle(); snapshot("lab-glide");
        PracticeSound(0); await Idle();
        if (principles || Current.Text != "eye" || analysis == null) throw new Exception("Single word practice failed");
        ((System.Windows.Controls.Button)tabs.Children[2]).RaiseEvent(new System.Windows.RoutedEventArgs(System.Windows.Controls.Button.ClickEvent));
        SwitchSoundById("kit"); await Idle(); snapshot("lab-map");
        SwitchSoundById("ng"); await Idle(); snapshot("lab-nasal");
        PracticeSound(0); await Idle();
        if (!pairs || CurrentPair[chosen].Word != "sing" || CurrentPairData.Id != "pair-sin-sing") throw new Exception("Map practice failed");
        SelectMode(false); await Idle();
        Enter("We can try it. Listen again.", "");
        await Idle();
        if (lines.Count != 2 || analysis == null) throw new Exception("Import failed");
        var flowHeader = (System.Windows.Controls.Grid)page.Children[0];
        var headerRight = (System.Windows.Controls.StackPanel)flowHeader.Children[1];
        var drill = (System.Windows.Controls.Button)headerRight.Children[1];
        drill.RaiseEvent(new System.Windows.RoutedEventArgs(System.Windows.Controls.Button.ClickEvent));
        if (!drill.ContextMenu.IsOpen) throw new Exception("Drill menu did not open");
        drill.ContextMenu.IsOpen = false;
        var itemDrill = (System.Windows.Controls.MenuItem)drill.ContextMenu.Items[3];
        itemDrill.RaiseEvent(new System.Windows.RoutedEventArgs(System.Windows.Controls.MenuItem.ClickEvent));
        await Idle();
        if (analysis?["cues"]?[cue]?["kind"]?.ToString() != "同化" || trace.End <= trace.Start) throw new Exception("Drill failed");
        snapshot("lab-drill");
        RunFragment(3); await Idle();
        if (note.Text != "片段播放完成") throw new Exception("Practice gap failed");

        // Batch D verification: interactive focus shift on "I didn't say he stole the money." + thought groups + rapid switch safety
        StartDrill("对比焦点", 10); await Idle();
        if (analysis?["focusIndex"]?.GetValue<int>() != 3 || analysis?["focusChanged"]?.GetValue<bool>() != true
            || !(analysis?["focusExplanation"]?.ToString().Contains("不是他") == true))
            throw new Exception("Focus drill failed");
        snapshot("lab-focus");
        SelectFocusWord(4); await Idle();
        if (analysis?["focusIndex"]?.GetValue<int>() != 4 || !(analysis?["focusExplanation"]?.ToString().Contains("不是偷") == true))
            throw new Exception("Focus shift failed");

        // Thought group segmentation & rapid switch cancellation safety
        StartDrill("意群", 11);
        StartDrill("意群", 11); // rapid re-trigger must cancel old request cleanly
        await Idle();
        if ((analysis?["thoughtGroups"]?.AsArray().Count ?? 0) < 2)
            throw new Exception("Thought groups missing");
        snapshot("lab-thought");

        // Batch E verification: Full Origin-Sentence Return Loop ("I need to leave early." -> /iː/ -> live/leave -> back to sentence)
        Enter("I need to leave early.", "我需要早点离开。");
        await Idle();
        StartSoundLoop("leave", "fleece");
        await Idle();
        if (!principles || ActiveOrigin?.Sentence != "I need to leave early." || ActiveOrigin.TargetSoundId != "fleece")
            throw new Exception("Origin loop start failed");
        snapshot("lab-loop-map");
        JumpLoopToContrast();
        await Idle();
        if (!pairs || CurrentPairData.Id != "pair-live-leave")
            throw new Exception("Origin loop failed to jump to live/leave: " + CurrentPairData.Id);
        snapshot("lab-loop-pairs");
        ReturnToOriginSentence();
        await Idle();
        if (pairs || principles || Current.Text != "I need to leave early." || ActiveOrigin?.ReturnedFromDrill != true)
            throw new Exception("Origin loop return failed");
        snapshot("lab-loop-return");

        // Verify dark-mode + 150% DPI layout scaling gracefully renders without exception
        app.Theme(true);
        LayoutTransform = new System.Windows.Media.ScaleTransform(1.5, 1.5);
        await Idle();
        snapshot("lab-loop-night-150");
        LayoutTransform = System.Windows.Media.Transform.Identity;
        app.Theme(false);
        await Idle();

        // Populate 14-day listening + speaking evidence and verify personalized coach diagnosis + Today integration
        var kitGroup = bank.FindGroup("vowel-kit-fleece")!;
        for (int k = 0; k < 6; k++)
            history.Append(new PairAttempt(DateTimeOffset.Now.AddDays(-1).AddMinutes(k),
                kitGroup.Pairs[k].Words[0].Text, kitGroup.Pairs[k].Words[1].Text, 1, k < 4 ? 0 : 1,
                kitGroup.Pairs[k].Id, kitGroup.Id, "blind", "en-US"));
        training.Add(new Take(DateTimeOffset.Now.AddDays(-3), "I need to leave early.", "en-US", 72, 70, 82, 100, [new("leave", "i", 62)]));
        training.Add(new Take(DateTimeOffset.Now.AddDays(-2), "I can meet you at the station.", "en-US", 74, 72, 85, 100, [new("meet", "i", 66)]));
        training.Add(new Take(DateTimeOffset.Now.AddDays(-1), "Please feel the beat.", "en-US", 75, 73, 84, 100, [new("feel", "i", 65), new("beat", "i", 68)]));
        var lDiag = DiagnoseListening();
        var sDiag = DiagnoseSpeaking();
        if (lDiag.Recommendations.Count == 0 || sDiag.Recommendations.Count == 0)
            throw new Exception("Coach recommendations failed to trigger on valid 14-day data");

        File.WriteAllText("lab-check.txt", $"{correct}/{attempts} | {cache.Count} cached | {reference?.Duration:F2}s | coach L={lDiag.Recommendations.Count} S={sDiag.Recommendations.Count}");
    }
}
#endif
