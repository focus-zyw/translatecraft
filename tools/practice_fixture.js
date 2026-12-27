// Only loaded on the local Playwright fixture page. No installed extension needed.
(() => {
  let timer;
  const synth = window.speechSynthesis;
  synth.getVoices = () => ["en-US", "zh-CN"].map(lang => ({ lang, localService: true }));
  window.SpeechSynthesisUtterance = class {};
  synth.speak = line => {
    delete document.documentElement.dataset.cancelled;
    if (document.documentElement.dataset.hold) return;
    timer = setTimeout(() => {
      line.onend?.();
    }, 500);
  };
  synth.cancel = () => {
    clearTimeout(timer);
    document.documentElement.dataset.cancelled = "yes";
  };

  const post = (url, body) => fetch(url, { method: "POST", body: JSON.stringify(body) });
  window.chrome.runtime = {
    onMessage: { addListener() {} },
    async sendMessage({ type, material, body }) {
      if (type === "TC_PRACTICE_KEY") return window.practiceKey(...material);
      if (type === "TC_PRACTICE") return (await post("/api/practice", body)).json();
      if (type === "TC_SPEECH_RATE") return (await fetch("/api/speech/rate")).json();
      return null;
    },
    connect() {
      let receive;
      return {
        onMessage: { addListener(fn) { receive = fn; } },
        onDisconnect: { addListener() {} },
        disconnect() { receive = null; },
        async postMessage(body) {
          const response = await post("/api/translate/batch", body);
          for (const line of (await response.text()).trim().split("\n")) receive?.(JSON.parse(line));
        },
      };
    },
  };
})();
