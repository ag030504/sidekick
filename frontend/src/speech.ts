/** Browser speech synthesis wrapper for coach voice feedback. */

import { SPEECH_FALLBACK_MS } from "./config";

export function speak(text: string): Promise<void> {
  if (!("speechSynthesis" in window) || !text.trim()) {
    return Promise.resolve();
  }
  window.speechSynthesis.cancel();

  return new Promise((resolve) => {
    let settled = false;
    const finish = () => {
      if (settled) return;
      settled = true;
      window.clearTimeout(fallbackTimer);
      resolve();
    };

    const fallbackTimer = window.setTimeout(finish, SPEECH_FALLBACK_MS);
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.onend = finish;
    utterance.onerror = finish;
    window.speechSynthesis.speak(utterance);
  });
}

export function stopSpeaking(): void {
  if ("speechSynthesis" in window) {
    window.speechSynthesis.cancel();
  }
}
