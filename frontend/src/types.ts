/** The shared contract. Keep in sync with backend/app/models.py and AGENTS.md. */

export type Step = {
  step: number;
  start_sec: number;
  end_sec: number;
  instruction: string;
  check: string;
  common_mistakes: string[];
};

export type StepScript = {
  video_id: string;
  title: string | null;
  steps: Step[];
  source: "generated" | "preloaded";
};

export type Verdict = "ok" | "mistake" | "step_done" | "unsure";

export type Point = { x: number; y: number };

/** Coordinates are integers 0 to 1000 on the last frame sent (x across, y down). */
export type Annotation = {
  kind: "point" | "box" | "arrow";
  label: string;
  x: number | null;
  y: number | null;
  box: number[] | null;
  start: Point | null;
  end: Point | null;
};

export type CheckResult = {
  verdict: Verdict;
  message: string;
  seek_sec: number | null;
  annotations: Annotation[];
  latency_ms: number;
};

export type AskAnswer = {
  answer: string;
  seek_sec: number | null;
};

export type ApiErrorBody = {
  error:
    "not_youtube" | "unknown_video" | "bad_input" | "gemini_failed" | "timeout";
  message: string;
};
