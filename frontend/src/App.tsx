import { useRef, useState, type FormEvent } from "react";
import { ApiError, fetchScript } from "./api";
import { DEMO_TUTORIAL_URL } from "./config";
import StepList from "./StepList";
import TutorialPlayer from "./TutorialPlayer";
import type { StepScript } from "./types";
import Webcam from "./Webcam";
import type { YouTubePlayer } from "./youtube";

export default function App() {
  const [url, setUrl] = useState(DEMO_TUTORIAL_URL);
  const [script, setScript] = useState<StepScript | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [stepIndex, setStepIndex] = useState(0);
  const playerRef = useRef<YouTubePlayer | null>(null);
  const cameraRef = useRef<HTMLVideoElement>(null);

  async function loadTutorial(event: FormEvent) {
    event.preventDefault();
    setLoading(true);
    setError(null);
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
    setStepIndex(index);
    playerRef.current?.seekTo(script.steps[index].start_sec, true);
    playerRef.current?.playVideo();
  }

  const currentStep = script?.steps[stepIndex];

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
      </header>

      {loading && (
        <p className="status">
          Gemini is watching the tutorial and writing the steps. This can take
          30 seconds or more.
        </p>
      )}
      {error && <p className="error">{error}</p>}

      <section className="stage">
        {script ? (
          <TutorialPlayer videoId={script.video_id} playerRef={playerRef} />
        ) : (
          <div className="panel panel-empty">
            Load a tutorial to see it here.
          </div>
        )}
        <Webcam videoRef={cameraRef} />
      </section>

      {script && currentStep && (
        <section className="steps">
          <div className="current-step">
            <div className="current-step-label">
              Step {currentStep.step} of {script.steps.length}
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
          </div>
          <StepList
            steps={script.steps}
            currentIndex={stepIndex}
            onSelect={goToStep}
          />
        </section>
      )}
    </main>
  );
}
