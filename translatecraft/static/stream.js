"use strict";

// A transport EOF alone does not mean the model completed its turn.
async function readTranslationStream(response, signal, onDelta) {
  if (!response.ok || !response.body) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.error || `HTTP ${response.status}`);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      signal.throwIfAborted();
      buffer += decoder.decode(value, { stream: !done });
      const lines = buffer.split("\n");
      buffer = done ? "" : lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        const event = JSON.parse(line);
        if (event.type === "error") throw new Error(event.error);
        if (event.type === "delta") onDelta(event);
        if (event.type === "result" && event.result) return event.result;
      }
      if (done) throw new Error("连接提前结束，未收到完整结果，请重试");
    }
  } finally {
    reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
