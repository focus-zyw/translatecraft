"use strict";

// A transport EOF alone does not mean the model completed its turn.
async function readTranslationStream(response, signal, onDelta, request) {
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
        let event;
        try {
          event = JSON.parse(line);
        } catch {
          // Browser syntax errors may include fragments of the response.
          throw new Error("响应格式错误，请重试");
        }
        if (!event || typeof event.type !== "string") throw new Error("响应格式错误，请重试");
        if (event.type === "error") throw new Error(event.error);
        if (event.type === "delta") {
          if (typeof event.text !== "string" || (request && request.gear !== event.gear))
            throw new Error("响应格式错误，请重试");
          onDelta(event);
        }
        if (event.type === "result" && event.result) {
          const result = event.result;
          // Tutor streams use a different result schema and omit the translation request.
          if (request && (result.source_text !== request.text || result.gear !== request.gear ||
              !["zh2en", "en2zh"].includes(result.direction) ||
              (request.direction !== "auto" && result.direction !== request.direction) ||
              typeof result.translation !== "string" || !result.translation.trim() ||
              (request.gear === 2 && (!Array.isArray(result.variants) || !result.variants.length ||
                result.variants.some(v => typeof v?.text !== "string" || !v.text.trim()))))) {
            throw new Error("译文不完整或与请求不匹配，请重试");
          }
          return result;
        }
      }
      if (done) throw new Error("连接提前结束，未收到完整结果，请重试");
    }
  } finally {
    reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
