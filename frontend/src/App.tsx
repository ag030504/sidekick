import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { AnimatePresence, motion, useAnimate } from "motion/react";
import { ApiError, fetchScript } from "./api";
import AskZoe from "./AskZoe";
import {
  DEMO_TUTORIAL_URL,
  MISTAKE_REPEAT_COOLDOWN_MS,
  REPLAY_POLL_MS,
} from "./config";
import { speak, stopSpeaking } from "./speech";
import StepList from "./StepList";
import TutorialPlayer from "./TutorialPlayer";
import type { Annotation, CheckResult, StepScript, Verdict } from "./types";
import { useCoachLoop } from "./useCoachLoop";
import Webcam from "./Webcam";
import type { YouTubePlayer } from "./youtube";

type CoachCaption = {
  id: number;
  text: string;
  verdict: Verdict;
};

const EMPTY_CAPTION_TEXT = "Pause after each stroke and I'll check it.";

export default function App() {
  const [url, setUrl] = useState(DEMO_TUTORIAL_URL);
  const [script, setScript] = useState<StepScript | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [stepIndex, setStepIndex] = useState(0);
  const [coaching, setCoaching] = useState(false);
  const [completedSteps, setCompletedSteps] = useState<Set<number>>(
    () => new Set(),
  );
  const [caption, setCaption] = useState<CoachCaption | null>(null);
  const [stepDonePulse, setStepDonePulse] = useState(0);
  const [annotations, setAnnotations] = useState<Annotation[]>([]);
  const [lastVerdict, setLastVerdict] = useState<Verdict | null>(null);
  const [lastLatencyMs, setLastLatencyMs] = useState<number | null>(null);
  const [showDebug, setShowDebug] = useState(false);
  const [askPaused, setAskPaused] = useState(false);

  const playerRef = useRef<YouTubePlayer | null>(null);
  const cameraRef = useRef<HTMLVideoElement>(null);
  const replayTimerRef = useRef<number | null>(null);
  const replayGenRef = useRef(0);
  const captionIdRef = useRef(0);
  const lastMistakeRef = useRef<{ step: number; at: number } | null>(null);
  const [cardScope, animateCard] = useAnimate<HTMLDivElement>();

  const clearReplayTimer = useCallback(() => {
    replayGenRef.current += 1;
    if (replayTimerRef.current !== null) {
      window.clearInterval(replayTimerRef.current);
      replayTimerRef.current = null;
    }
  }, []);

  const replaySegment = useCallback(
    (startSec: number, endSec: number) => {
      const player = playerRef.current;
      if (!player) return;
      clearReplayTimer();
      player.seekTo(startSec, true);
      player.playVideo();
      replayTimerRef.current = window.setInterval(() => {
        const current = playerRef.current;
        if (!current) {
          clearReplayTimer();
          return;
        }
        if (current.getCurrentTime() >= endSec) {
          current.pauseVideo();
          clearReplayTimer();
        }
      }, REPLAY_POLL_MS);
    },
    [clearReplayTimer],
  );

  useEffect(() => {
    return () => {
      clearReplayTimer();
      stopSpeaking();
    };
  }, [clearReplayTimer]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      const tag = (event.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (event.key === "d" || event.key === "D") {
        setShowDebug((prev) => !prev);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    if (stepDonePulse === 0 || !cardScope.current) return;
    void animateCard(
      cardScope.current,
      {
        borderColor: ["#e4dccb", "#2f6b4f", "#2f6b4f", "#e4dccb"],
        boxShadow: [
          "0 8px 24px rgba(29, 27, 25, 0.07)",
          "0 0 0 6px rgba(47, 107, 79, 0.35)",
          "0 0 0 10px rgba(47, 107, 79, 0)",
          "0 8px 24px rgba(29, 27, 25, 0.07)",
        ],
      },
      { duration: 0.75, ease: "easeOut" },
    );
  }, [stepDonePulse, animateCard, cardScope]);

  async function loadTutorial(event: FormEvent) {
    event.preventDefault();
    clearReplayTimer();
    stopSpeaking();
    setCoaching(false);
    setLoading(true);
    setError(null);
    setCaption(null);
    setStepDonePulse(0);
    setAnnotations([]);
    setLastVerdict(null);
    setCompletedSteps(new Set());
    try {
      const loaded = await fetchScript(url.trim());
      setScript(loaded);
      setStepIndex(0);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Something went wrong. Try again.",
      );
    } finally {
      setLoading(false);
    }
  }

  function goToStep(index: number) {
    if (!script) return;
    clearReplayTimer();
    setStepIndex(index);
    setCaption(null);
    setAnnotations([]);
    lastMistakeRef.current = null;
    playerRef.current?.seekTo(script.steps[index].start_sec, true);
    playerRef.current?.playVideo();
  }

  function toggleCoaching() {
    if (coaching) {
      clearReplayTimer();
      stopSpeaking();
      setAnnotations([]);
      setCoaching(false);
      return;
    }
    setError(null);
    setCaption(null);
    setAnnotations([]);
    lastMistakeRef.current = null;
    setCoaching(true);
  }

  const currentStep = script?.steps[stepIndex];

  const handleCheckResult = useCallback(
    (result: CheckResult) => {
      setLastLatencyMs(result.latency_ms);
      setLastVerdict(result.verdict);
      setError(null);
      setAnnotations(result.verdict === "mistake" ? result.annotations : []);

      if (!script || !currentStep) return;

      if (result.verdict === "mistake") {
        const now = Date.now();
        const prev = lastMistakeRef.current;
        if (
          prev &&
          prev.step === currentStep.step &&
          now - prev.at < MISTAKE_REPEAT_COOLDOWN_MS
        ) {
          return;
        }
        lastMistakeRef.current = { step: currentStep.step, at: now };
        captionIdRef.current += 1;
        setCaption({
          id: captionIdRef.current,
          text: result.message,
          verdict: "mistake",
        });
        clearReplayTimer();
        const gen = replayGenRef.current;
        const startSec = result.seek_sec ?? currentStep.start_sec;
        const endSec = currentStep.end_sec;
        void speak(result.message).then(() => {
          if (replayGenRef.current === gen) {
            replaySegment(startSec, endSec);
          }
        });
        return;
      }

      if (result.verdict === "step_done") {
        clearReplayTimer();
        lastMistakeRef.current = null;
        captionIdRef.current += 1;
        setCaption({
          id: captionIdRef.current,
          text: result.message,
          verdict: "step_done",
        });
        setStepDonePulse((count) => count + 1);
        void speak(result.message);
        setCompletedSteps((prev) => {
          const next = new Set(prev);
          next.add(currentStep.step);
          return next;
        });

        const nextIndex = stepIndex + 1;
        if (nextIndex < script.steps.length) {
          const nextStep = script.steps[nextIndex];
          setStepIndex(nextIndex);
          replaySegment(nextStep.start_sec, nextStep.end_sec);
        } else {
          setCoaching(false);
        }
      }
      // On "ok" or "unsure": stay quiet, status dot only.
    },
    [script, currentStep, stepIndex, replaySegment, clearReplayTimer],
  );

  const handleCheckError = useCallback((message: string) => {
    setError(message);
  }, []);

  const {
    motion: motionLevel,
    looking,
    bufferedFrames,
    getRecentFrames,
  } = useCoachLoop({
    active: coaching && script !== null && currentStep !== undefined,
    paused: askPaused,
    videoRef: cameraRef,
    videoId: script?.video_id ?? null,
    step: currentStep?.step ?? 1,
    onResult: handleCheckResult,
    onError: handleCheckError,
  });

  const statusDotClass = !coaching
    ? "status-dot status-dot-idle"
    : looking
      ? "status-dot status-dot-looking"
      : "status-dot status-dot-ok";

  const captionClass =
    caption?.verdict === "mistake"
      ? "coach-caption coach-caption-mistake"
      : caption?.verdict === "step_done"
        ? "coach-caption coach-caption-done"
        : "coach-caption coach-caption-empty";

  return (
    <main className="app">
      <header className="header">
        <h1>Sidekick</h1>
        <form className="url-form" onSubmit={loadTutorial}>
          <input
            type="url"
            value={url}
            onChange={(event) => setUrl(event.target.value)}
            placeholder="Paste a YouTube tutorial link"
            aria-label="YouTube tutorial link"
            required
          />
          <button type="submit" disabled={loading}>
            {loading ? "Watching the tutorial..." : "Load"}
          </button>
        </form>
        {script && (
          <div className="coach-controls">
            <button
              type="button"
              className={coaching ? "coach-btn coach-btn-stop" : "coach-btn"}
              onClick={toggleCoaching}
            >
              {coaching ? "Stop" : "Start coaching"}
            </button>
            <span
              className={
                coaching
                  ? "status-pill status-pill-watching"
                  : "status-pill status-pill-idle"
              }
              title={
                coaching
                  ? looking
                    ? "Looking closely..."
                    : lastVerdict
                      ? `Last verdict: ${lastVerdict}`
                      : "Watching"
                  : "Idle"
              }
              aria-label={
                coaching
                  ? looking
                    ? "Watching, looking closely"
                    : "Watching"
                  : "Idle"
              }
            >
              <span className={statusDotClass} aria-hidden="true" />
              {coaching ? "Watching" : "Idle"}
            </span>
          </div>
        )}
      </header>

      {loading && (
        <p className="status">
          Gemini is watching the tutorial and writing the steps. This can take
          30 seconds or more.
        </p>
      )}
      {error && <p className="error">{error}</p>}

      {script && currentStep && (
        <AskZoe
          videoId={script.video_id}
          step={currentStep.step}
          stepEndSec={currentStep.end_sec}
          lastCaption={caption?.text ?? null}
          getRecentFrames={getRecentFrames}
          videoRef={cameraRef}
          replaySegment={replaySegment}
          onPauseChange={setAskPaused}
        />
      )}

      <section className="stage">
        {script ? (
          <TutorialPlayer videoId={script.video_id} playerRef={playerRef} />
        ) : (
          <div className="panel panel-empty">
            Load a tutorial to see it here.
          </div>
        )}
        <Webcam videoRef={cameraRef} annotations={annotations} />
      </section>

      {script && currentStep && (
        <section className="steps">
          <div ref={cardScope} className="current-step">
            <div className="current-step-label">
              Step {currentStep.step} of {script.steps.length}
              {completedSteps.has(currentStep.step) && (
                <span className="step-done-badge">Done</span>
              )}
            </div>
            <p className="current-step-text">{currentStep.instruction}</p>
            <div className="step-nav">
              <button
                type="button"
                onClick={() => goToStep(stepIndex - 1)}
                disabled={stepIndex === 0}
              >
                Previous step
              </button>
              <button
                type="button"
                onClick={() => goToStep(stepIndex + 1)}
                disabled={stepIndex === script.steps.length - 1}
              >
                Next step
              </button>
            </div>
            <div className={captionClass} aria-live="polite">
              <AnimatePresence mode="wait">
                <motion.p
                  key={caption ? caption.id : "empty"}
                  className="coach-caption-text"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -6 }}
                  transition={{ duration: 0.22, ease: "easeOut" }}
                >
                  {caption ? caption.text : EMPTY_CAPTION_TEXT}
                </motion.p>
              </AnimatePresence>
            </div>
          </div>
          <StepList
            steps={script.steps}
            currentIndex={stepIndex}
            completedSteps={completedSteps}
            onSelect={goToStep}
          />
        </section>
      )}

      {(lastLatencyMs !== null || showDebug) && (
        <div className="corner-hud">
          {showDebug && (
            <span className="debug-readout">
              motion: {motionLevel.toFixed(1)} | frames: {bufferedFrames}
              {looking ? " | looking..." : ""}
            </span>
          )}
          {lastLatencyMs !== null && (
            <span className="latency-badge">{lastLatencyMs} ms</span>
          )}
        </div>
      )}
    </main>
  );
}
