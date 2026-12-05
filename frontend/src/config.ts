/** Frontend constants. */

export const DEMO_TUTORIAL_URL = "https://www.youtube.com/watch?v=O6IE5-T_oZg";

// Gemini watches the whole video when no preloaded script exists, which can take a while.
export const SCRIPT_TIMEOUT_MS = 120_000;
export const CHECK_TIMEOUT_MS = 25_000;

export const CAMERA_STORAGE_KEY = "sidekick.cameraId";

export const CAMERA_IDEAL_WIDTH = 1280;
export const CAMERA_IDEAL_HEIGHT = 720;

// Live feed capture & motion-detection thresholds (B4).
export const CAPTURE_INTERVAL_MS = 500;
export const FRAME_BUFFER_SIZE = 6;
export const CHECK_FRAME_COUNT = 4;
export const FRAME_MAX_SIDE_PX = 768;
export const FRAME_JPEG_QUALITY = 0.8;

export const MOTION_WIDTH = 64;
export const MOTION_HEIGHT = 48;
export const MOTION_HIGH_THRESHOLD = 10;
export const STILL_THRESHOLD = 6;
export const STILL_MS = 800;
export const MAX_GAP_MS = 6_000;

export const MISTAKE_REPEAT_COOLDOWN_MS = 10_000;
export const SPEECH_FALLBACK_MS = 4_000;
export const SPEECH_RATE = 1.0;
export const SPEECH_PITCH = 1.05;
export const PREFERRED_VOICES = [
  "Zoe (Premium)",
  "Ava (Premium)",
  "Samantha (Enhanced)",
  "Google US English",
] as const;
export const REPLAY_POLL_MS = 200;
