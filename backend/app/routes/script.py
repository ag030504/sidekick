"""POST /api/script: return a preloaded step script or generate one from a YouTube URL."""

import json
import logging
import re
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app import config, gemini
from app.errors import ApiError
from app.models import ErrorBody, StepScript
from app.prompts import PromptLibrary
from app.script_store import ScriptStore

logger = logging.getLogger(__name__)

router = APIRouter()

YOUTUBE_OEMBED_URL = "https://www.youtube.com/oembed"
OEMBED_TIMEOUT_SEC = 5.0

YOUTUBE_WATCH_URL_TEMPLATE = "https://www.youtube.com/watch?v={video_id}"
VIDEO_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")
YOUTUBE_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"})
SHORT_YOUTUBE_HOSTS = frozenset({"youtu.be", "www.youtu.be"})
YOUTUBE_PATH_PREFIXES = ("shorts", "embed", "live", "v")
SCHEMELESS_PREFIXES = (
    "youtube.com/",
    "www.youtube.com/",
    "m.youtube.com/",
    "music.youtube.com/",
    "youtu.be/",
    "www.youtu.be/",
)


class ScriptRequest(BaseModel):
    """Request body for POST /api/script."""

    url: str


def _not_youtube_error() -> ApiError:
    return ApiError(
        status_code=400,
        body=ErrorBody(error="not_youtube", message="Please enter a valid public YouTube video URL."),
    )


def parse_youtube_video_id(raw_url: str) -> str:
    """Extract the 11-character YouTube video ID from common URL forms, or raise 400 not_youtube."""
    cleaned = raw_url.strip()
    if not cleaned:
        raise _not_youtube_error()
    if "://" not in cleaned and cleaned.lower().startswith(SCHEMELESS_PREFIXES):
        cleaned = f"https://{cleaned}"

    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise _not_youtube_error()

    host = (parsed.hostname or "").lower()
    segments = [segment for segment in parsed.path.split("/") if segment]
    candidate: str | None = None

    if host in SHORT_YOUTUBE_HOSTS:
        if len(segments) == 1:
            candidate = segments[0]
    elif host in YOUTUBE_HOSTS:
        if segments == ["watch"]:
            values = parse_qs(parsed.query).get("v")
            if values:
                candidate = values[0]
        elif len(segments) == 2 and segments[0] in YOUTUBE_PATH_PREFIXES:
            candidate = segments[1]

    if candidate is None or not VIDEO_ID_PATTERN.fullmatch(candidate):
        raise _not_youtube_error()
    return candidate


def fetch_youtube_title(video_id: str) -> str | None:
    """Fetch the video title via YouTube oEmbed, returning None on any failure."""
    watch_url = YOUTUBE_WATCH_URL_TEMPLATE.format(video_id=video_id)
    oembed_url = f"{YOUTUBE_OEMBED_URL}?{urlencode({'url': watch_url, 'format': 'json'})}"
    try:
        with urlopen(oembed_url, timeout=OEMBED_TIMEOUT_SEC) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("YouTube oEmbed lookup failed for %s: %s", video_id, exc)
        return None

    if not isinstance(payload, dict):
        return None
    title = payload.get("title")
    if isinstance(title, str) and title.strip():
        return title.strip()
    return None


@router.post("/api/script", response_model=StepScript)
def create_script(payload: ScriptRequest, request: Request) -> StepScript:
    """Return a preloaded/cached step script or generate and store a new one."""
    video_id = parse_youtube_video_id(payload.url)
    store: ScriptStore = request.app.state.scripts
    cached = store.get(video_id)
    if cached is not None:
        return cached

    settings: config.Settings = request.app.state.settings
    prompts: PromptLibrary = request.app.state.prompts
    try:
        steps = gemini.generate_step_script(video_id, settings=settings, prompts=prompts)
    except gemini.GeminiTimeoutError as exc:
        raise ApiError(504, ErrorBody(error="timeout", message=str(exc))) from exc
    except gemini.GeminiError as exc:
        raise ApiError(502, ErrorBody(error="gemini_failed", message=str(exc))) from exc

    title = fetch_youtube_title(video_id)
    script = StepScript(video_id=video_id, title=title, steps=steps, source="generated")
    store.put(script)
    return script
