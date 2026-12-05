"""POST /api/script: return a preloaded step script or generate one from a YouTube URL."""

import json
import logging
import re
import time
from itertools import pairwise
from typing import Self
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

from fastapi import APIRouter, Request
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field, ValidationError, model_validator

from app.config import Settings
from app.errors import ApiError
from app.models import ErrorBody, Step, StepScript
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

MAX_GEMINI_ATTEMPTS = 2
MS_PER_SECOND = 1000
TIMEOUT_STATUS_CODES = frozenset({408, 504})


class ScriptRequest(BaseModel):
    """Request body for POST /api/script."""

    url: str


class StepList(BaseModel):
    """Structured output schema Gemini fills: only the list of steps."""

    steps: list[Step] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_step_order_and_bounds(self) -> Self:
        expected_numbers = list(range(1, len(self.steps) + 1))
        if [step.step for step in self.steps] != expected_numbers:
            raise ValueError("steps must be numbered 1, 2, 3, ... in order")
        for step in self.steps:
            if step.start_sec >= step.end_sec:
                raise ValueError("each step must have start_sec < end_sec")
        for prev, curr in pairwise(self.steps):
            if curr.start_sec < prev.start_sec or curr.end_sec < prev.end_sec:
                raise ValueError("steps must be in chronological order")
        return self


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


def _is_timeout_exception(exc: BaseException) -> bool:
    """Check built-in and HTTP client timeout exceptions without requiring optional packages."""
    if isinstance(exc, TimeoutError):
        return True
    if isinstance(exc, genai_errors.APIError):
        return exc.code in TIMEOUT_STATUS_CODES or exc.status == "DEADLINE_EXCEEDED"
    return any(cls.__name__.endswith("TimeoutException") for cls in type(exc).__mro__)


def generate_steps(settings: Settings, prompt: str, video_id: str) -> list[Step]:
    """Call Gemini with the YouTube URL as file_data and validate the returned StepList."""
    if not settings.gemini_api_key:
        raise ApiError(
            status_code=502,
            body=ErrorBody(error="gemini_failed", message="Gemini API key is not configured."),
        )

    watch_url = YOUTUBE_WATCH_URL_TEMPLATE.format(video_id=video_id)
    client = genai.Client(api_key=settings.gemini_api_key)
    contents = [
        types.Part(file_data=types.FileData(file_uri=watch_url)),
        types.Part.from_text(text=prompt),
    ]
    gen_config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=StepList,
        http_options=types.HttpOptions(timeout=int(settings.gemini_timeout_sec * MS_PER_SECOND)),
    )

    for attempt in range(1, MAX_GEMINI_ATTEMPTS + 1):
        started = time.perf_counter()
        try:
            response = client.models.generate_content(
                model=settings.model_script,
                contents=contents,
                config=gen_config,
            )
        except Exception as exc:
            if _is_timeout_exception(exc):
                logger.warning("Gemini step_script timed out for %s: %s", video_id, exc)
                raise ApiError(
                    status_code=504,
                    body=ErrorBody(error="timeout", message="Gemini timed out while reading the video."),
                ) from exc
            logger.warning("Gemini step_script failed for %s: %s", video_id, exc)
            raise ApiError(
                status_code=502,
                body=ErrorBody(error="gemini_failed", message="Gemini failed to generate a step script."),
            ) from exc

        latency_ms = round((time.perf_counter() - started) * MS_PER_SECOND)
        usage = response.usage_metadata
        logger.info(
            "Gemini step_script model=%s attempt=%d latency_ms=%d "
            "prompt_tokens=%s output_tokens=%s total_tokens=%s",
            settings.model_script,
            attempt,
            latency_ms,
            usage.prompt_token_count if usage else None,
            usage.candidates_token_count if usage else None,
            usage.total_token_count if usage else None,
        )

        raw_text = response.text
        try:
            if not raw_text:
                raise ValueError("empty response text")
            return StepList.model_validate_json(raw_text).steps
        except (ValidationError, ValueError) as exc:
            logger.warning(
                "Invalid step_script JSON on attempt %d/%d for %s: %s",
                attempt,
                MAX_GEMINI_ATTEMPTS,
                video_id,
                exc,
            )

    raise ApiError(
        status_code=502,
        body=ErrorBody(error="gemini_failed", message="Gemini returned an invalid step script."),
    )


@router.post("/api/script", response_model=StepScript)
def create_script(payload: ScriptRequest, request: Request) -> StepScript:
    """Return a preloaded/cached step script or generate and store a new one."""
    video_id = parse_youtube_video_id(payload.url)
    store: ScriptStore = request.app.state.scripts
    cached = store.get(video_id)
    if cached is not None:
        return cached

    settings: Settings = request.app.state.settings
    prompts: PromptLibrary = request.app.state.prompts
    prompt = prompts.fill("step_script")
    steps = generate_steps(settings, prompt, video_id)
    title = fetch_youtube_title(video_id)
    script = StepScript(video_id=video_id, title=title, steps=steps, source="generated")
    store.put(script)
    return script
