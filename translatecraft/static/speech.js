"use strict";

// Skip fenced code and link destinations. Keep inline identifiers and readable link text.
function speechChunks(input) {
  const text = input.replace(/^\s*(```|~~~)[^\n]*\n[\s\S]*?^\s*\1\s*$/gm, "\n")
    .replace(/!?\[([^\]]*)\]\([^)]+\)/g, "$1")
    .replace(/^ *(?:#{1,6}|[-+*>]) +/gm, "")
    .replace(/[\x60*|]/g, " ").replace(/\s+/g, " ").trim();
  const chunks = [];
  let start = 0;
  while (start < text.length) {
    const first = /[\u4e00-\u9fff]/.test(text.slice(0, 80)) ? 48 : 105;
    let end = Math.min(start + (start ? (first === 48 ? 95 : 205) : first), text.length);
    if (end < text.length) {
      const part = text.slice(start, end);
      const cuts = [...part.matchAll(/[。！？；]|[.!?;]\s/g)];
      const cut = cuts.length ? cuts[cuts.length - 1].index : part.lastIndexOf(" ");
      if (cut >= 20) end = start + cut + 1;
      if (/[\uD800-\uDBFF]/.test(text[end - 1])) end--;
    }
    const piece = text.slice(start, end).trim();
    if (piece) chunks.push(piece);
    start = end;
  }
  return chunks;
}

function createSpeechPlayer(getText, nextCard = () => null) {
  const byId = id => document.getElementById(id);
  const bar = byId("speech-bar");
  const source = byId("speak-source");
  const target = byId("speak-target");
  const speed = byId("speech-speed");
  const provider = byId("speech-provider");
  const pause = byId("speech-pause");
  const stopBtn = byId("speech-stop");
  const info = byId("speech-info");
  const offline = byId("speech-offline");
  const order = byId("practice-order");
  const rounds = byId("practice-rounds");
  const gap = byId("practice-gap");
  const practice = byId("practice-start");
  const skip = byId("practice-skip");
  const hint = byId("practice-hint");
  const panel = byId("practice");
  const resume = byId("practice-resume");
  const progress = byId("practice-saved");
  let practiceRevision = 0;
  let latestPracticeWrite = 0;
  // Keep failed choices local until a save or matching read confirms them.
  const unsavedPrefs = new Map();
  let practiceWrites = Promise.resolve();
  let resumeAt = 0;
  let resumeKey = "";
  let resumeSession;

  async function materialKey() {
    const a = getText(false), b = getText(true);
    if (!a || !window.crypto?.subtle) return null;
    const clean = s => s.trim().replace(/\r\n/g, "\n");
    const data = JSON.stringify([a.lang, clean(a.text), clean(b?.text || "")]);
    const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(data));
    return Array.from(new Uint8Array(bytes), x => x.toString(16).padStart(2, "0")).join("");
  }

  async function exchange(body) {
    const response = await fetch("/api/practice", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body), keepalive: true, signal: AbortSignal.timeout(3000),
    });
    if (!response.ok) throw Object.assign(new Error(), { status: response.status });
    return response.json();
  }

  function writePractice(body, plan) {
    const version = ++practiceRevision;
    latestPracticeWrite = version;
    practiceWrites = practiceWrites.then(async () => {
      if (plan?.blocked) return;
      const payload = await body;
      if (plan && payload.progress.done) payload.session = plan.session;
      else if (plan) payload.stage = true;
      const saved = await exchange(payload);
      if (plan) plan.session = saved.session;
      else for (const name of Object.keys(payload.prefs)) unsavedPrefs.delete(name);
    }).catch(error => {
      if (plan) {
        plan.blocked = true;
        plan.conflict = error.status === 409;
      }
      else for (const [name, value] of Object.entries(body.prefs)) unsavedPrefs.set(name, value);
      if (plan ? (!current?.plan || current.plan === plan) : version === latestPracticeWrite) {
        progress.textContent = error.status === 409 ? "其他窗口已更新进度，本次训练不再保存" :
          "训练设置或进度未能保存到本机";
      }
    });
  }

  function checkpoint(plan, done) {
    if (!plan.key || plan.blocked) return;
    const item = { order: plan.order, rounds: plan.rounds, done };
    writePractice(plan.key.then(key => ({ key, progress: item })), plan);
    progress.textContent = `已练 ${done}/${plan.sides.length * plan.rounds} 项`;
  }

  async function refreshPractice() {
    if (!panel.open || current?.plan) return;
    const revision = ++practiceRevision;
    await practiceWrites;
    try {
      const key = await materialKey();
      const data = await exchange({ key });
      if (revision !== practiceRevision || current?.plan) return;
      for (const [name, field] of [["order", order], ["rounds", rounds], ["gap", gap]]) {
        if (data.prefs[name] == null) continue;
        if (unsavedPrefs.has(name) && data.prefs[name] !== unsavedPrefs.get(name)) continue;
        unsavedPrefs.delete(name);
        const value = String(data.prefs[name]);
        if (field === order && savedOrder !== null) savedOrder = value;
        else field.value = value;
      }
      const p = data.progress;
      const total = Number(rounds.value) * (["both", "reverse"].includes(order.value) ? 2 : 1);
      const done = p && p.order === order.value && p.rounds === Number(rounds.value) ? p.done : 0;
      resumeAt = done < total ? done : 0;
      resumeKey = key;
      resumeSession = data.session;
      resume.hidden = !resumeAt;
      progress.textContent = done ? (done === total ? "上次训练已完成" : `已练 ${done}/${total} 项，继续时从下一项开始`) : "";
      if (unsavedPrefs.size) progress.textContent += " 训练设置未保存";
      return { revision, key, data };
    } catch {
      if (revision === practiceRevision) progress.textContent = "本机训练记录暂不可用";
    }
  }
  panel.addEventListener("toggle", refreshPractice);
  window.addEventListener("focus", refreshPractice);
  window.setInterval?.(() => { if (!document.hidden) refreshPractice(); }, 4000);
  const cache = new Map();
  let bytes = 0;
  let current = null;
  let inReview = false;
  let savedOrder = null;

  let statusRevision = 0;
  function status(message, error = false) {
    ++statusRevision;
    info.textContent = message;
    info.classList.toggle("is-error", error);
  }

  function sync() {
    source.disabled = !getText(false);
    target.disabled = !getText(true);
    source.classList.toggle("is-playing", current?.translated === false);
    target.classList.toggle("is-playing", current?.translated === true);
    pause.disabled = !current?.audio && !current?.rest;
    pause.textContent = current?.paused ? "继续" : "暂停";
    stopBtn.disabled = !current;
    skip.hidden = !current?.rest;
    const running = !!current?.plan;
    if (!running && target.disabled && savedOrder === null) {
      savedOrder = order.value;
      order.value = "source";
    } else if (!running && !target.disabled && savedOrder !== null) {
      order.value = savedOrder;
      savedOrder = null;
    }
    order.disabled = running || target.disabled;
    rounds.disabled = gap.disabled = running;
    practice.disabled = source.disabled || running;
    let refresh;
    if (running) resume.hidden = true;
    else if (panel.open) {
      resume.hidden = true;
      refresh = refreshPractice();
    }
    hint.textContent = target.disabled ? "当前只能练习原文。译文显示后可双语跟读。" :
      "每段播完后留出时间跟读，不录音。可用暂停和停止控制训练。";
    return refresh;
  }

  function release(track) {
    if (!track.audio) return;
    const audio = track.audio;
    track.audio = null;
    audio.onended = audio.onerror = audio.onwaiting = audio.onplaying = null;
    audio.pause();
    URL.revokeObjectURL(audio.src);
    audio.removeAttribute("src");
    audio.load();
  }

  function stop(message, error = false) {
    const old = current;
    current = null;
    if (old) {
      clearWait(old);
      if (old.rest) clearTimeout(old.rest.timer);
      old.abort.abort();
      release(old);
    }
    const refresh = sync();
    offline.hidden = true;
    status(message || (provider.value === "azure" ? "云端朗读会发送文本并使用 Azure 额度" : "中英自动选音"), error);
    return refresh;
  }

  function clearWait(track) {
    if (track.notice) clearTimeout(track.notice);
    if (track.deadline) clearTimeout(track.deadline);
    track.notice = track.deadline = null;
    offline.hidden = true;
  }

  function useLocal(track, reason) {
    if (!track || current !== track || track.provider !== "azure") return;
    if (track.paused) {
      track.resumeLocal = reason;
      status("云端中断，继续时将用本机重读本段");
      return;
    }
    const local = { ...track, audio: null, paused: false, provider: "local", reason,
      abort: new AbortController(), notice: null, deadline: null };
    current = local;
    clearWait(track);
    track.abort.abort();
    release(track);
    provider.value = "local";
    playChunk(local, track.index);
  }

  function watchCloud(track) {
    if (current !== track || track.provider !== "azure" || track.deadline || track.paused) return;
    track.notice = setTimeout(() => {
      if (current !== track) return;
      offline.hidden = false;
      status("Azure 响应较慢，等待超过 6 秒将改用本机");
    }, 1800);
    track.deadline = setTimeout(() => useLocal(track, "云端超时"), 6000);
  }
  offline.addEventListener("click", () => useLocal(current, "已切换"));

  function remember(track, body, blob) {
    if (current !== track || blob.size > 12 * 1024 * 1024 || cache.has(body)) return;
    cache.set(body, blob);
    bytes += blob.size;
    while (bytes > 12 * 1024 * 1024 || cache.size > 32) {
      const key = cache.keys().next().value;
      bytes -= cache.get(key).size;
      cache.delete(key);
    }
  }

  async function synth(track, text, lang = track.lang) {
    const short = text.length <= (/[\u4e00-\u9fff]/.test(text) ? 24 : 55);
    const stream = !short && track.provider === "azure" && !!window.MediaSource?.isTypeSupported("audio/mpeg");
    const body = JSON.stringify({ provider: track.provider, lang, text, stream });
    if (cache.has(body)) {
      const blob = cache.get(body);
      cache.delete(body);
      cache.set(body, blob);
      return blob;
    }
    const resp = await fetch("/api/speech", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body, signal: track.abort.signal,
    });
    if (!resp.ok) {
      const data = await resp.json().catch(() => ({}));
      throw new Error(data.error || "朗读请求失败");
    }
    if (stream && resp.body) return { body, reader: resp.body.getReader() };
    const blob = await resp.blob();
    remember(track, body, blob);
    return blob;
  }

  async function pump(track, media, input, ready) {
    const signal = track.abort.signal;
    function waitFor(target, name) {
      return new Promise((resolve, reject) => {
        const cleanup = () => {
          target.removeEventListener(name, done);
          target.removeEventListener("error", fail);
          signal.removeEventListener("abort", fail);
        };
        const done = () => { cleanup(); resolve(); };
        const fail = () => { cleanup(); reject(new Error("语音流已中断")); };
        target.addEventListener(name, done);
        target.addEventListener("error", fail);
        signal.addEventListener("abort", fail);
      });
    }
    await waitFor(media, "sourceopen");
    const buffer = media.addSourceBuffer("audio/mpeg");
    const chunks = [];
    while (current === track) {
      const { value, done } = await input.reader.read();
      if (current !== track) return;
      if (done) {
        media.endOfStream();
        remember(track, input.body, new Blob(chunks, { type: "audio/mpeg" }));
        ready();
        return;
      }
      chunks.push(value);
      buffer.appendBuffer(value);
      await waitFor(buffer, "updateend");
      // Small first packets may contain just a handful of MP3 frames.
      if (buffer.buffered.length && buffer.buffered.end(0) >= 4 * Number(speed.value)) ready();
    }
  }

  function tickRest(track) {
    const rest = track.rest;
    if (current !== track || !rest || track.paused) return;
    const left = rest.until - Date.now();
    if (left <= 0) return finishRest(track);
    status(`第 ${track.round}/${track.plan.rounds} 轮 · 请跟读 · ${Math.ceil(left / 1000)} 秒`);
    rest.timer = setTimeout(() => tickRest(track), Math.min(250, left));
  }

  function finishRest(track) {
    if (!track?.rest || current !== track) return;
    const rest = track.rest;
    clearTimeout(rest.timer);
    track.rest = null;
    track.paused = false;
    rest.advance();
  }

  function afterChunk(track, audio, advance) {
    if (current !== track || track.audio !== audio) return;
    clearWait(track);
    if (!track.plan || track.plan.gap === "0") return advance();
    const duration = audio.duration / audio.playbackRate;
    const seconds = track.plan.gap === "auto" ? Math.min(20, Math.max(2, Math.ceil(duration || 2))) :
      Number(track.plan.gap);
    release(track);
    track.rest = { advance, until: Date.now() + seconds * 1000 };
    sync();
    tickRest(track);
  }

  function advanceSide(track) {
    if (!track.plan) return stop("朗读完成");
    const { sides, rounds } = track.plan;
    checkpoint(track.plan, (track.round - 1) * sides.length + track.side + 1);
    if (++track.side === sides.length) {
      if (track.round === rounds) {
        const completed = `训练完成 · 共 ${rounds} 轮`;
        if (!track.plan.key) return stop(completed);
        const refresh = stop("播放结束 · 正在确认训练进度");
        const revision = statusRevision;
        return practiceWrites.then(async () => {
          const plan = track.plan;
          if (statusRevision !== revision) return;
          if (!plan.blocked) return status(completed);
          // A lost reply can follow a commit. Reuse the panel read without replaying a write.
          const snapshot = await refresh;
          const saved = snapshot?.data;
          const confirmed = !plan.conflict && plan.session != null && saved?.session === plan.session &&
            saved.progress?.order === plan.order && saved.progress.rounds === rounds &&
            saved.progress.done === sides.length * rounds && snapshot.key === await plan.key;
          if (statusRevision !== revision) return;
          if (confirmed) status(completed);
          else status("播放结束 · 训练进度未确认，请核对续练位置", true);
        });
      }
      track.round++;
      track.side = 0;
    }
    Object.assign(track, sides[track.side]);
    playChunk(track, 0);
  }

  async function playChunk(track, i, prepared) {
    if (current !== track) return;
    release(track);
    if (i === track.parts.length) return advanceSide(track);
    track.index = i;
    watchCloud(track);
    const prefix = track.plan ? `第 ${track.round}/${track.plan.rounds} 轮 · ${track.translated ? "译文" : "原文"} · ` : "";
    const label = (track.reason ? track.reason + "，本机 · " : "") + prefix +
      (track.lang === "zh-CN" ? "中文" : "英文") + " " + (i + 1) + "/" + track.parts.length;
    status("正在合成 · " + label);
    sync();
    try {
      const input = await (prepared || synth(track, track.parts[i]));
      if (current !== track) return;
      if (input instanceof Error) throw input;
      const media = input.reader ? new MediaSource() : input;
      const audio = track.audio = new Audio(URL.createObjectURL(media));
      audio.onerror = () => {
        if (track.provider === "azure") return useLocal(track, "云端音频不可用");
        if (current === track) stop("音频无法播放，请重试", true);
      };
      audio.onwaiting = () => watchCloud(track);
      audio.onplaying = () => {
        if (current !== track) return;
        clearWait(track);
        status("正在朗读 · " + label);
      };
      if (input.reader) {
        await new Promise(resolve => {
          pump(track, media, input, resolve).catch(() => {
            if (current === track && track.audio === audio) useLocal(track, "云端传输中断");
          }).finally(resolve);
        });
        if (current !== track) return;
      }
      audio.defaultPlaybackRate = Number(speed.value);
      audio.playbackRate = Number(speed.value);
      let next;
      audio.onended = () => afterChunk(track, audio, () => playChunk(track, i + 1, next));
      await audio.play();
      if (current !== track || track.audio !== audio) return;
      clearWait(track);
      status("正在朗读 · " + label);
      sync();
      // One segment ahead, only within the text the user chose to play.
      if (i + 1 < track.parts.length) {
        next = synth(track, track.parts[i + 1]).catch(err => err);
      } else if (!track.plan && inReview && !track.translated && track.provider === "local") {
        const card = nextCard();
        const first = card && speechChunks(card.text)[0];
        if (first) synth(track, first, card.lang).catch(() => {});
      }
    } catch (err) {
      if (track.paused) return;
      if (track.provider === "azure" && err.name !== "NotAllowedError") {
        return useLocal(track, err.message || "云端不可用");
      }
      if (current === track) stop(err.name === "NotAllowedError" ? "请点击朗读按钮开始播放" : err.message, true);
    }
  }

  function train(offset = 0) {
    stop();
    const choices = { both: [false, true], reverse: [true, false], target: [true], source: [false] };
    const sequence = getText(true) ? choices[order.value] : [false];
    const sides = sequence.map(translated => {
      const item = getText(translated);
      return { translated, lang: item.lang, parts: speechChunks(item.text) };
    });
    if (sides.some(side => !side.parts.length)) return status("没有可朗读的正文", true);
    const plan = { sides, order: order.value, rounds: Number(rounds.value), gap: gap.value,
      session: offset ? resumeSession : undefined, key: window.crypto?.subtle ? materialKey() : null };
    const side = offset % sides.length;
    current = { ...sides[side], plan, round: Math.floor(offset / sides.length) + 1, side,
      provider: provider.value, abort: new AbortController() };
    // Starting explicitly resets progress. A resume only writes on completion of a side.
    if (offset === 0) checkpoint(plan, 0);
    playChunk(current, 0);
  }
  practice.addEventListener("click", () => train());
  resume.addEventListener("click", async () => {
    const key = resumeKey, offset = resumeAt, session = resumeSession;
    const previousOrder = order.value, previousRounds = rounds.value;
    const snapshot = await refreshPractice();
    if (snapshot?.revision !== practiceRevision || !panel.open || current?.plan || !resumeAt) return;
    if (session !== resumeSession || key !== resumeKey || offset !== resumeAt ||
        previousOrder !== order.value || previousRounds !== rounds.value) {
      progress.textContent += " · 进度已更新，请确认后继续";
      return;
    }
    train(resumeAt);
  });
  skip.addEventListener("click", () => finishRest(current));
  for (const field of [order, rounds, gap]) {
    try {
      const saved = localStorage.getItem(field.id);
      if ([...field.options].some(option => option.value === saved)) field.value = saved;
    } catch {}
    field.addEventListener("change", () => {
      try { localStorage.setItem(field.id, field.value); } catch {}
      resume.hidden = true;
      const value = field === order || field.value === "auto" ? field.value : Number(field.value);
      writePractice({ prefs: { [field.id.slice(9)]: value } });
      refreshPractice();
    });
  }

  function speakWord(word, lang = "en-US") {
    stop();
    current = { lang, parts: [word], provider: provider.value, abort: new AbortController() };
    playChunk(current, 0);
  }

  function speak(translated = false) {
    stop();
    const item = getText(translated);
    if (!item) return;
    const parts = speechChunks(item.text);
    if (!parts.length) return status("没有可朗读的正文", true);
    const track = { translated, lang: item.lang, parts, provider: provider.value, abort: new AbortController() };
    current = track;
    playChunk(track, 0);
  }

  source.addEventListener("click", () => speak(false));
  target.addEventListener("click", () => speak(true));
  stopBtn.addEventListener("click", () => stop("已停止"));
  pause.addEventListener("click", async () => {
    const track = current;
    if (track?.rest) {
      const rest = track.rest;
      track.paused = !track.paused;
      if (track.paused) {
        clearTimeout(rest.timer);
        rest.left = rest.until - Date.now();
        status("跟读已暂停");
      } else {
        rest.until = Date.now() + rest.left;
        tickRest(track);
      }
      sync();
      return;
    }
    if (!track?.audio) return;
    if (!track.paused) {
      clearWait(track);
      track.audio.pause();
      track.paused = true;
      status("已暂停");
    } else {
      try {
        track.paused = false;
        if (track.resumeLocal) return useLocal(track, track.resumeLocal);
        watchCloud(track);
        await track.audio.play();
        if (current !== track) return;
        clearWait(track);
        status("正在朗读");
      } catch {
        if (current === track) stop("无法继续播放，请重新朗读", true);
      }
    }
    sync();
  });
  try {
    const saved = localStorage.getItem("tc-speech-speed");
    if ([...speed.options].some(o => o.value === saved)) speed.value = saved;
  } catch {}
  let revision = 0;
  let writes = 0;
  let saving = Promise.resolve();
  function applyRate() {
    if (current?.audio) current.audio.playbackRate = Number(speed.value);
    try { localStorage.setItem("tc-speech-speed", speed.value); } catch {}
  }
  function rateListener() {
    const id = writes ? -1 : ++revision;
    return rate => {
      if (revision !== id || speed.value === String(rate)) return;
      if (![...speed.options].some(o => o.value === String(rate))) return;
      speed.value = String(rate);
      applyRate();
    };
  }
  async function refreshRate() {
    const update = rateListener();
    try {
      const { rate } = await (await fetch("/api/speech/rate")).json();
      update(rate);
    } catch {}
  }
  window.addEventListener("focus", refreshRate);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refreshRate();
  });
  speed.addEventListener("change", () => {
    ++revision;
    ++writes;
    applyRate();
    const rate = Number(speed.value);
    saving = saving.then(async () => {
      const response = await fetch("/api/speech/rate", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ rate }),
      });
      if (!response.ok) throw new Error();
    }).catch(() => status("语速仅保存在此浏览器，未同步到本机", true))
      .finally(() => { --writes; });
  });

  provider.value = "local";
  provider.title = "配置 Azure 请运行项目目录中的 setup_azure_speech.cmd";
  fetch("/api/speech").then(r => r.json()).then(data => {
    if (data.azure) {
      provider.title = "本机语音离线合成，Azure 朗读会发送文字到云端";
      provider.options[1].disabled = false;
      provider.options[1].textContent = "Azure · 云端";
    }
  }).catch(() => {});
  provider.addEventListener("change", () => {
    if (provider.value === "azure" && !window.confirm(
      "朗读内容将发送到 Azure Speech，并可能产生费用。长文会提前合成下一段，听力模式会自动朗读每张卡的原文。本次页面使用云端语音？"
    )) provider.value = "local";
    stop();
    if (provider.value === "azure") {
      fetch("/api/speech/warm", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
      }).catch(() => {});
    }
  });
  window.addEventListener("pagehide", () => {
    stop();
    cache.clear();
    bytes = 0;
  });

  return {
    sync, stop, speak, speakWord, rateListener,
    move(reviewing) {
      if (reviewing !== inReview) {
        inReview = reviewing;
        byId(reviewing ? "review-audio" : "speech-home").append(bar);
      }
      stop();
    },
  };
}
