const root = document.querySelector("main");
const bridge = window.chrome?.webview;
let worker;
let latest;
bridge?.addEventListener("message", async ({data}) => {
  latest = data.id;
  const {mode, text, dark} = data;
  document.body.classList.toggle("dark", dark);
  try {
    if (mode === "markdown") {
      TranslateCraftMarkdown.renderMarkdown(root, text, {
        onCopyCode: code => navigator.clipboard.writeText(code)
      });
      bridge.postMessage({rendered: root.textContent});
      return;
    }
    const prefs = JSON.parse(localStorage.getItem("tc_proof_preferences") || "{}");
    const {terms, do_not_translate} = await (await fetch("/api/glossary")).json();
    if (latest !== data.id) return;
    const protectedTerms = [...Object.keys(terms), ...Object.values(terms), ...do_not_translate];
    worker ??= new Worker("proof-worker.js", {type: "module"});
    worker.onerror = () => bridge.postMessage({error: "Harper 加载失败"});
    worker.onmessage = ({data: reply}) => {
      if (reply.id !== latest) return;
      root.replaceChildren();
      root.style.whiteSpace = "pre-wrap";
      let last = 0;
      for (const {start, end} of reply.issues || []) {
        if (start < last) continue;
        root.append(text.slice(last, start));
        const mark = document.createElement("mark");
        mark.textContent = text.slice(start, end);
        root.append(mark);
        last = end;
      }
      root.append(text.slice(last));
      bridge.postMessage(reply);
    };
    worker.postMessage({id: data.id, text, terms: protectedTerms, dialect:data.dialect, words:prefs.words || []});
  } catch (e) {
    bridge.postMessage({error:String(e)});
  }
});
