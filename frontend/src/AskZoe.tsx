/** Push-to-talk "Ask Zoe": hold Space or the Ask button to ask Gemini about your current work. */

import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import "./askzoe.css";
import {
  CHECK_TIMEOUT_MS,
  FRAME_JPEG_QUALITY,
  FRAME_MAX_SIDE_PX,
} from "./config";
import { speak, stopSpeaking } from "./speech";
import type { ApiErrorBody, AskAnswer } from "./types";

type SpeechRecognitionAlternativeLike = {
  transcript: string;
};

type SpeechRecognitionResultLike = {
  isFinal: boolean;
  length: number;
  [index: number]: SpeechRecognitionAlternativeLike;
};

type SpeechRecognitionEventLike = Event & {
  results: {
    length: number;
    [index: number]: SpeechRecognitionResultLike;
  };
};

type SpeechRecognitionErrorEventLike = Event & {
  error: string;
};

type SpeechRecognitionLike = {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
};

type SpeechRecognitionCtor = new () => SpeechRecognitionLike;

type WindowWithSpeech = Window & {
  SpeechRecognition?: SpeechRecognitionCtor;
  webkitSpeechRecognition?: SpeechRecognitionCtor;
};

type Props = {
  videoId: string;
  step: number;
  stepEndSec: number;
  lastCaption: string | null;
  getRecentFrames: () => Blob[];
  videoRef: RefObject<HTMLVideoElement | null>;
  replaySegment: (startSec: number, endSec: number) => void;
  onPauseChange: (paused: boolean) => void;
};

const RECOGNITION_END_FALLBACK_MS = 400;

function getSpeechRecognitionCtor(): SpeechRecognitionCtor | null {
  if (typeof window === "undefined") return null;
  const win = window as WindowWithSpeech;
  return win.SpeechRecognition ?? win.webkitSpeechRecognition ?? null;
}

function isEditableTarget(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el) return false;
  const tag = el.tagName;
  return (
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    tag === "SELECT" ||
    el.isContentEditable
  );
}

function captureFallbackFrames(video: HTMLVideoElement | null): Promise<Blob[]> {
  if (
    !video ||
    video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA ||
    video.videoWidth === 0
  ) {
    return Promise.resolve([]);
  }
  const vw = video.videoWidth;
  const vh = video.videoHeight;
  const longest = Math.max(vw, vh);
  const scale = longest > FRAME_MAX_SIDE_PX ? FRAME_MAX_SIDE_PX / longest : 1;
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(vw * scale));
  canvas.height = Math.max(1, Math.round(vh * scale));
  const ctx = canvas.getContext("2d");
  if (!ctx) return Promise.resolve([]);
  ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

  return new Promise((resolve) => {
    canvas.toBlob(
      (blob) => resolve(blob ? [blob, blob] : []),
      "image/jpeg",
      FRAME_JPEG_QUALITY,
    );
  });
}

async function postAsk(
  frames: Blob[],
  videoId: string,
  step: number,
  question: string,
  lastMessage: string,
): Promise<AskAnswer> {
  const form = new FormData();
  form.append("video_id", videoId);
  form.append("step", String(step));
  form.append("question", question);
  if (lastMessage) form.append("last_message", lastMessage);
  frames.forEach((blob, index) => {
    form.append("frames", blob, `frame_${index + 1}.jpg`);
  });

  let response: Response;
  try {
    response = await fetch("/api/ask", {
      method: "POST",
      body: form,
      signal: AbortSignal.timeout(CHECK_TIMEOUT_MS),
    });
  } catch {
    throw new Error("Could not reach the server. Try asking again.");
  }

  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    if (
      typeof body === "object" &&
      body !== null &&
      "message" in body &&
      typeof (body as ApiErrorBody).message === "string"
    ) {
      throw new Error((body as ApiErrorBody).message);
    }
    throw new Error(`Ask failed (${response.status}). Try again.`);
  }
  return (await response.json()) as AskAnswer;
}

export default function AskZoe({
  videoId,
  step,
  stepEndSec,
  lastCaption,
  getRecentFrames,
  videoRef,
  replaySegment,
  onPauseChange,
}: Props) {
  const [supported] = useState(() => getSpeechRecognitionCtor() !== null);
  const [listening, setListening] = useState(false);
  const [asking, setAsking] = useState(false);
  const [questionText, setQuestionText] = useState<string | null>(null);
  const [answerText, setAnswerText] = useState<string | null>(null);
  const [errorText, setErrorText] = useState<string | null>(null);

  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const listeningRef = useRef(false);
  const askingRef = useRef(false);
  const transcriptRef = useRef("");
  const endResolverRef = useRef<(() => void) | null>(null);
  const sessionGenRef = useRef(0);

  useEffect(() => {
    onPauseChange(listening || asking);
  }, [listening, asking, onPauseChange]);

  useEffect(() => {
    sessionGenRef.current += 1;
    setQuestionText(null);
    setAnswerText(null);
    setErrorText(null);
  }, [videoId, step]);

  useEffect(() => {
    return () => {
      recognitionRef.current?.abort();
      onPauseChange(false);
    };
  }, [onPauseChange]);

  const startListening = useCallback(() => {
    if (listeningRef.current || askingRef.current) return;
    const Ctor = getSpeechRecognitionCtor();
    if (!Ctor) return;

    stopSpeaking();
    setErrorText(null);
    setAnswerText(null);
    transcriptRef.current = "";
    setQuestionText("");

    const recognition = new Ctor();
    recognition.lang = "en-US";
    recognition.interimResults = true;
    recognition.continuous = true;

    recognition.onresult = (event) => {
      const parts: string[] = [];
      for (let i = 0; i < event.results.length; i++) {
        const alt = event.results[i]?.[0];
        if (alt?.transcript) parts.push(alt.transcript);
      }
      const combined = parts.join(" ").trim();
      transcriptRef.current = combined;
      setQuestionText(combined);
    };

    recognition.onerror = (event) => {
      if (event.error !== "aborted" && event.error !== "no-speech") {
        setErrorText(`Speech recognition error: ${event.error}`);
      }
    };

    recognition.onend = () => {
      const resolve = endResolverRef.current;
      endResolverRef.current = null;
      resolve?.();
    };

    recognitionRef.current = recognition;
    listeningRef.current = true;
    setListening(true);

    try {
      recognition.start();
    } catch {
      listeningRef.current = false;
      setListening(false);
      recognitionRef.current = null;
    }
  }, []);

  const stopAndSubmit = useCallback(async () => {
    if (!listeningRef.current) return;
    listeningRef.current = false;
    setListening(false);

    const recognition = recognitionRef.current;
    recognitionRef.current = null;

    if (recognition) {
      await new Promise<void>((resolve) => {
        const timer = window.setTimeout(() => {
          endResolverRef.current = null;
          resolve();
        }, RECOGNITION_END_FALLBACK_MS);
        endResolverRef.current = () => {
          window.clearTimeout(timer);
          resolve();
        };
        try {
          recognition.stop();
        } catch {
          window.clearTimeout(timer);
          endResolverRef.current = null;
          resolve();
        }
      });
    }

    const question = transcriptRef.current.trim();
    if (!question) {
      setQuestionText(null);
      return;
    }

    const gen = sessionGenRef.current;
    askingRef.current = true;
    setAsking(true);
    setQuestionText(question);
    setErrorText(null);

    try {
      let frames = getRecentFrames();
      if (frames.length < 2) {
        frames = await captureFallbackFrames(videoRef.current);
      }
      if (frames.length < 2) {
        setErrorText("Camera not ready yet. Try again in a moment.");
        return;
      }

      const result = await postAsk(
        frames,
        videoId,
        step,
        question,
        lastCaption ?? "",
      );
      if (sessionGenRef.current !== gen) return;

      setAnswerText(result.answer);
      await speak(result.answer);
      if (sessionGenRef.current === gen && result.seek_sec !== null) {
        replaySegment(result.seek_sec, stepEndSec);
      }
    } catch (err) {
      if (sessionGenRef.current === gen) {
        setErrorText(
          err instanceof Error ? err.message : "Could not answer right now.",
        );
      }
    } finally {
      askingRef.current = false;
      setAsking(false);
    }
  }, [
    getRecentFrames,
    videoRef,
    videoId,
    step,
    stepEndSec,
    lastCaption,
    replaySegment,
  ]);

  useEffect(() => {
    if (!supported) return;

    function onKeyDown(event: KeyboardEvent) {
      if (event.code !== "Space" || event.repeat) return;
      if (isEditableTarget(event.target)) return;
      event.preventDefault();
      startListening();
    }

    function onKeyUp(event: KeyboardEvent) {
      if (event.code !== "Space") return;
      if (!listeningRef.current) return;
      event.preventDefault();
      void stopAndSubmit();
    }

    function onPointerUp() {
      if (listeningRef.current) {
        void stopAndSubmit();
      }
    }

    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("keyup", onKeyUp);
    window.addEventListener("pointerup", onPointerUp);
    window.addEventListener("pointercancel", onPointerUp);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("keyup", onKeyUp);
      window.removeEventListener("pointerup", onPointerUp);
      window.removeEventListener("pointercancel", onPointerUp);
    };
  }, [supported, startListening, stopAndSubmit]);

  if (!supported) return null;

  const showPanel =
    questionText !== null || answerText !== null || errorText !== null;

  return (
    <section className="askzoe">
      <div className="askzoe-bar">
        <button
          type="button"
          className={
            listening ? "askzoe-btn askzoe-btn-listening" : "askzoe-btn"
          }
          disabled={asking}
          onPointerDown={(event) => {
            event.preventDefault();
            startListening();
          }}
        >
          {listening
            ? "Listening… release to ask"
            : asking
              ? "Asking Zoe…"
              : "Ask Zoe"}
        </button>
        <span className="askzoe-hint">Hold Space or hold Ask Zoe</span>
      </div>

      {showPanel && (
        <div className="askzoe-captions" aria-live="polite">
          {questionText !== null && (
            <p className="askzoe-question">
              You: {questionText || "…"}
            </p>
          )}
          {answerText && <p className="askzoe-answer">{answerText}</p>}
          {errorText && <p className="askzoe-error">{errorText}</p>}
        </div>
      )}
    </section>
  );
}
