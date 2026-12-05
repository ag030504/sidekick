/** Browser speech synthesis wrapper for coach voice feedback. */

import {
  PREFERRED_VOICES,
  SPEECH_FALLBACK_MS,
  SPEECH_PITCH,
  SPEECH_RATE,
} from "./config";

let selectedVoice: SpeechSynthesisVoice | null = null;

function pickVoice(): SpeechSynthesisVoice | null {
  if (!("speechSynthesis" in window)) return null;
  const voices = window.speechSynthesis.getVoices();
  if (voices.length === 0) return null;

  for (const preferred of PREFERRED_VOICES) {
    const match = voices.find((voice) => voice.name.includes(preferred));
    if (match) {
      selectedVoice = match;
      return match;
    }
  }

  const enUs = voices.find(
    (voice) => voice.lang.replace("_", "-").toLowerCase() === "en-us",
  );
  selectedVoice = enUs ?? null;
  return selectedVoice;
}

if (typeof window !== "undefined" && "speechSynthesis" in window) {
  pickVoice();
  window.speechSynthesis.addEventListener("voiceschanged", pickVoice);
}

export function speak(text: string): Promise<void> {
  if (!("speechSynthesis" in window) || !text.trim()) {
    return Promise.resolve();
  }
  window.speechSynthesis.cancel();

  const voice = selectedVoice ?? pickVoice();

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
    if (voice) utterance.voice = voice;
    utterance.rate = SPEECH_RATE;
    utterance.pitch = SPEECH_PITCH;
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
