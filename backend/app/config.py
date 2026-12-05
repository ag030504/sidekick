"""Every setting, path and model ID lives here, read from env vars with defaults."""

import os
from dataclasses import dataclass
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = BACKEND_DIR.parent

PROMPTS_DIR = REPO_DIR / "prompts"
SCRIPTS_DIR = BACKEND_DIR / "data" / "scripts"
# The Docker image copies the built frontend here. Locally it is absent and Vite serves the UI.
STATIC_DIR = BACKEND_DIR / "static"

MIN_CHECK_FRAMES = 2
MAX_CHECK_FRAMES = 6
MAX_FRAME_BYTES = 500 * 1024
ALLOWED_FRAME_MIME_TYPES = frozenset({"image/jpeg", "image/jpg"})
CHECK_PARSE_RETRIES = 1
SCRIPT_PARSE_RETRIES = 1
UNSURE_FALLBACK_MESSAGE = "I couldn't see that clearly"
MIN_QUESTION_LEN = 1
MAX_QUESTION_LEN = 300


@dataclass(frozen=True)
class Settings:
    """Runtime settings. Only the API key has no default."""

    gemini_api_key: str
    model_script: str
    model_check: str
    model_tts: str
    check_media_resolution: str
    check_thinking_level: str
    gemini_timeout_sec: float
    camera_view: str
    script_timeout_sec: float = 120.0


def load_settings() -> Settings:
    """Read settings from the environment."""
    return Settings(
        gemini_api_key=os.environ.get("GEMINI_API_KEY", ""),
        model_script=os.environ.get("MODEL_SCRIPT", "gemini-4-neon"),
        model_check=os.environ.get("MODEL_CHECK", "gemini-4-hydrogen"),
        model_tts=os.environ.get("MODEL_TTS", ""),
        check_media_resolution=os.environ.get("CHECK_MEDIA_RESOLUTION", "MEDIUM"),
        check_thinking_level=os.environ.get("CHECK_THINKING_LEVEL", "LOW"),
        gemini_timeout_sec=float(os.environ.get("GEMINI_TIMEOUT_SEC", "20")),
        script_timeout_sec=float(os.environ.get("SCRIPT_TIMEOUT_SEC") or "120"),
        camera_view=os.environ.get("CAMERA_VIEW", "from above, looking down at the paper"),
    )
