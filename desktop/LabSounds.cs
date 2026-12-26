namespace TranslateCraft;

internal sealed partial class PronunciationLab
{
    sealed record Sound(string Id, string Ipa, string Place, string Compare, string Examples, string Action, string Pitfall)
    {
        public string[] Words { get; } = Examples.Split(' ');
    }
    static readonly Sound[] Sounds = [
        new("kit","ɪ","近高前 · 展唇","iː","ship sit bit fill","舌前部略高，舌身放松，下颌稍开。","把 ship 读成缩短的 sheep。先放松舌面，再比较两个元音的音色。"),
        new("fleece","iː","高前 · 展唇","ɪ","sheep seat beat feel","舌前部向硬腭抬起，嘴角自然展开。","只靠拖长来区分。交替读 seat 和 sit，留意前者舌位更高。"),
        new("dress","ɛ","半低前 · 展唇","æ","bed pen men said","舌前部稍抬，下颌半开。有些英式词典写作 /e/。","把 bed 滑成类似拼音 ei 的音。保持开口稳定，直接收尾。"),
        new("trap","æ","近低前 · 展唇","ɛ","bad pan man sad","下颌打开，舌身放低靠前，双唇不收圆。","把 bad 读成 bed 或把舌头缩得太靠后。对镜比较下颌开度。"),
        new("foot","ʊ","近高后 · 圆唇","uː","full pull look could","舌后部略抬，唇部轻收，保持放松。","把 full 读成 fool。放松双唇，避免一直向前噘。"),
        new("goose","uː","高后 · 圆唇","ʊ","fool pool Luke cooed","舌身抬高，双唇收圆。部分口音的舌位较靠前。","只改变时长。交替读 pool 和 pull，感受唇形与舌位一起变。"),
        new("s","s","齿龈 · 擦音","θ","sink sick sum mouse","舌尖靠近上齿龈，让气流从舌中间的窄缝穿过。","把词尾 s 读成带元音的“丝”。嘶声结束就停。"),
        new("theta","θ","齿间 · 擦音","s","think thick thumb mouth","舌尖轻靠上齿边缘，气流持续通过。","用 /s/ 或 /f/ 代替。对镜读 think，确认下唇没有咬住上齿。"),
        new("l","l","齿龈 · 边近音","ɹ","light lock lip glass","舌尖接触上齿龈，气流沿舌侧通过。词尾常伴舌后部抬起。","把词尾 l 读成独立的“了”。读 feel 时保留舌尖接触，不另起音节。"),
        new("r","ɹ","齿龈后 · 近音","l","right rock rip grass","舌身略收，舌尖不碰上齿龈，双唇可略圆。词典也写 /r/。","用拼音 r 的摩擦声代替。轻读 right，减少舌面摩擦。"),
        new("v","v","唇齿 · 擦音","w","vine vest veil vet","上齿轻触下唇，气流擦过时保持发声。","把 vest 读成 west。用镜子检查下唇与上齿是否接触。"),
        new("w","w","唇软腭 · 近音","v","wine west whale wet","抬高舌后部，双唇收圆，再快速打开接元音。","先读出一个完整的“乌”。把 wet 连成一个音节。"),
        new("n","n","齿龈 · 鼻音","ŋ","sin thin win ran","舌尖抵住上齿龈，让气流通过鼻腔。","把前鼻音变成后鼻音。停在 sin 结尾，检查舌尖是否仍接触齿龈。"),
        new("ng","ŋ","软腭 · 鼻音","n","sing thing wing rang","舌后部贴住软腭，舌尖放松，气流从鼻腔通过。","在 sing 末尾多读 /ɡ/。保持鼻音后直接停止发声。"),
        new("esh","ʃ","齿龈后 · 擦音","tʃ","ship shop share wash","舌面靠近齿龈后部，双唇略向前，持续送气。","把 ship 读成 chip。试着拉长开头的摩擦声，不先堵气。"),
        new("ch","tʃ","齿龈后 · 塞擦音","ʃ","chip chop chair watch","先封住气流，再松开一条窄缝产生摩擦。","照拼音 ch 把舌尖卷得过高。读 chip 时先闭塞，再就地释放。"),
        new("palm","ɑː","低后 · 展唇","ʌ","car park calm start","下颌充分打开，舌身放低靠后。美式常写 /ɑ/，car 等保留 r 音。","照字母 a 读成 /eɪ/。先持续发开口元音，再接其余音。"),
        new("lot","ɒ","低后 · 圆唇","ɔː","hot lot clock shop","下颌打开，舌后部放低，双唇略圆。美式常对应 /ɑ/。","把 hot 读成带滑动的 /oʊ/。英式读法保持唇形稳定。"),
        new("thought","ɔː","半低后 · 圆唇","ɒ","law saw talk thought","舌后部略抬，双唇收圆。部分美音与 /ɑ/ 合流。","把 law 滑向 /ʊ/。保持圆唇，不在末尾加滑音。"),
        new("strut","ʌ","中低央 · 展唇","ɑː","cup luck sun bus","舌身放松居中，下颌自然打开，常出现在重读音节。","把 cup 读成很靠后的开口音。缩小开口，舌身回到中间。"),
        new("nurse","ɜː","中央 · 展唇","ə","bird nurse word turn","舌身居中，唇形放松，保持重读。美式通常为 /ɝ/。","英式读 bird 时额外卷舌。先保持稳定的中央元音。"),
        new("schwa","ə","中央 · 弱元音","ɜː","about ago sofa banana","舌身和嘴唇放松，快速带过非重读音节。","把 about 的首音节读得和第二个一样重。先读 bout，再轻轻带上开头。"),
        new("face","eɪ","前中 → 前高","aɪ","day face rain late","舌前部逐渐抬高，开口逐渐变小。","把 day 断成两拍。保持一股气，平滑向 /ɪ/ 移动。"),
        new("price","aɪ","低前 → 前高","eɪ","eye time light night","从大开口开始，舌前部抬高，下颌收起。","把 time 的元音分成两个音节。一次滑动后直接合唇发 /m/。"),
        new("choice","ɔɪ","后圆 → 前展","aɪ","boy toy coin voice","从较圆的后元音滑向前部，同时放松圆唇。","把 boy 读成单元音。对镜观察双唇由圆到展。"),
        new("goat","əʊ","中央 → 后圆","oʊ","go home boat nose","从放松的中央位置起音，再收圆双唇。美式常用 /oʊ/。","把 go 读成固定的“哦”。起音先放松，再逐渐圆唇。"),
        new("mouth","aʊ","低开 → 后圆","əʊ","now house mouth loud","下颌打开，舌身向后上方移动，双唇逐渐收圆。","把 now 的尾音拖成独立的“乌”。让圆唇动作在同一拍结束。"),
        new("near","ɪə","前高 → 中央","ɛə","ear near here clear","从 /ɪ/ 放松滑向中央。现代英音也可单元音化，美式常保留 r。","把 near 拆成两个重音。后半段放轻，整词保持一拍。"),
        new("square","ɛə","前中 → 中央","ɪə","air hair chair bear","从较开前元音滑向中央。也写 /eə/，现代英音可读长单元音。","把 hair 读成 here。先对比起点的开口大小。"),
        new("cure","ʊə","后圆 → 中央","ɔː","tour cure pure poor","传统英音从 /ʊ/ 滑向中央。现代常与 /ɔː/ 合流，美式常保留 r。","照拼写强读两个音节。听所选口音，接受合流读法。"),
        new("p","p","双唇 · 塞音","b","pin pen cap stop","双唇闭合蓄气，再打开。重读音节开头常送气。","把 stop 的结尾读成“坡”。合唇收尾，不补元音。"),
        new("b","b","双唇 · 塞音","p","bin big cab job","双唇短暂闭合再释放，起音少送气。","把 cab 的末尾读成 cap。保留前面元音的时长，不要刻意喷气。"),
        new("t","t","齿龈 · 塞音","d","ten tea cat seat","舌尖或舌叶在上齿龈闭塞，再释放。","给 cat 追加“特”。舌尖收住后直接结束。"),
        new("d","d","齿龈 · 塞音","t","den day bad road","舌尖贴上齿龈，短暂闭塞，少送气释放。","把 bad 读成 bat。对比前一个元音的长短，词尾不补“的”。"),
        new("k","k","软腭 · 塞音","ɡ","key coat back sky","舌后部接触软腭，随后放开。","在 back 结尾追加“克”。收住舌后部，不另发元音。"),
        new("g","ɡ","软腭 · 塞音","k","go gate bag dog","舌后部封住口腔通路，再轻轻释放。","把 bag 读成 back。保留前面的元音，结尾少送气。"),
        new("f","f","唇齿 · 擦音","v","fan fine leaf safe","上齿轻触下唇，持续送气，声带不振动。","把 leaf 读成带“夫”的两拍。摩擦结束即停。"),
        new("eth","ð","齿间 · 擦音","θ","this that they mother","舌尖轻靠上齿边缘，保持发声与摩擦。","用 /d/ 或 /z/ 代替。读 they 时让气流持续穿过齿间。"),
        new("z","z","齿龈 · 擦音","s","zoo zip nose buzz","舌尖靠近上齿龈，在持续摩擦中加入嗓音。","用拼音 z 的塞擦起音。先发 /s/，再加入振动，避免闭塞。"),
        new("ezh","ʒ","齿龈后 · 擦音","ʃ","vision measure usual beige","舌面靠近齿龈后部，发出连续有声摩擦。","把 vision 中间读成 /dʒ/。先延长摩擦，不要先封口。"),
        new("h","h","声门 · 擦音","f","hat home heat hand","舌头提前准备后面的元音，轻轻呼气。","照拼音 h 用舌根强烈摩擦。像给镜子哈气一样放松。"),
        new("jh","dʒ","齿龈后 · 塞擦音","tʃ","job jump judge age","先在齿龈后闭塞，再释放为有声摩擦。","用拼音 j 代替。舌面接触点稍后移，留意 job 的起音。"),
        new("m","m","双唇 · 鼻音","n","map moon team room","双唇合拢，软腭下降，气流从鼻腔通过。","把 team 收成 /n/。用镜子确认结尾双唇闭合。"),
        new("j","j","硬腭 · 近音","w","yes yet year young","舌前部靠近硬腭，迅速滑向后面的元音。","把 yes 读成“衣”加第二拍。起音不单独停留。"),
        new("nurse_r","ɝ","美式 · 重读卷舌","ɚ","bird nurse word turn","舌身聚拢或舌尖略抬，保持中央元音的重音。","把 bird 拆成元音再加“儿”。让 r 色彩贯穿元音。"),
        new("schwa_r","ɚ","美式 · 弱读卷舌","ɝ","teacher water better sister","在轻短的中央元音中保留 r 色彩，舌尖不触腭。","把 teacher 尾音节读得过重。读完重音后迅速收尾。"),
        new("goat_us","oʊ","美式 · 后中 → 后高","əʊ","go home boat nose","从较圆的后元音起音，舌后部抬高，唇口收小。","把 boat 读成固定单元音。保持一拍，同时让唇口变小。")
    ];
    static readonly int[][] Chart = [
        [1,0,4,5],[2,21,20,18],[3,19,16,17],
        [27,28,29,22],[25,24,23,26],
        [30,31,32,33,34,35],[36,10,7,37,6,38],[14,39,40,15,41],[42,12,13,8,9,43,11],
        [44,45,46]
    ];
    static readonly int[] Order = Chart.SelectMany(row => row).ToArray();
    static string Symbol(int n) => Sounds[n].Ipa;
    static string ExampleWord(int n, int row) => Sounds[n].Words[row];
    static Sound? FindSoundById(string id) => Array.Find(Sounds, s => s.Id == id);
    static int FindSoundIndexById(string id) => Array.FindIndex(Sounds, s => s.Id == id);
}
