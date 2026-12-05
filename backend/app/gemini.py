"""All Gemini API calls go through this module."""

import json
import logging
import time
from itertools import pairwise
from typing import Any, Self

import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field, ValidationError, model_validator

from app import config
from app.models import Annotation, AskAnswer, CheckResult, CheckVerdict, Step, StepScript
from app.prompts import PromptLibrary

logger = logging.getLogger(__name__)

_MEDIA_RESOLUTION_MAP: dict[str, types.MediaResolution] = {
    "LOW": types.MediaResolution.MEDIA_RESOLUTION_LOW,
    "MEDIUM": types.MediaResolution.MEDIA_RESOLUTION_MEDIUM,
    "HIGH": types.MediaResolution.MEDIA_RESOLUTION_HIGH,
    "UNSPECIFIED": types.MediaResolution.MEDIA_RESOLUTION_UNSPECIFIED,
    "MEDIA_RESOLUTION_LOW": types.MediaResolution.MEDIA_RESOLUTION_LOW,
    "MEDIA_RESOLUTION_MEDIUM": types.MediaResolution.MEDIA_RESOLUTION_MEDIUM,
    "MEDIA_RESOLUTION_HIGH": types.MediaResolution.MEDIA_RESOLUTION_HIGH,
    "MEDIA_RESOLUTION_UNSPECIFIED": types.MediaResolution.MEDIA_RESOLUTION_UNSPECIFIED,
}

_THINKING_LEVEL_MAP: dict[str, types.ThinkingLevel] = {
    "MINIMAL": types.ThinkingLevel.MINIMAL,
    "LOW": types.ThinkingLevel.LOW,
    "MEDIUM": types.ThinkingLevel.MEDIUM,
    "HIGH": types.ThinkingLevel.HIGH,
    "XHIGH": types.ThinkingLevel.XHIGH,
    "UNSPECIFIED": types.ThinkingLevel.THINKING_LEVEL_UNSPECIFIED,
    "THINKING_LEVEL_UNSPECIFIED": types.ThinkingLevel.THINKING_LEVEL_UNSPECIFIED,
}

_VALID_CHECK_PROMPTS = frozenset({"check", "check_baseline"})
_YOUTUBE_WATCH_URL_TEMPLATE = "https://www.youtube.com/watch?v={video_id}"

_cached_client: tuple[str, genai.Client] | None = None
_default_prompts: PromptLibrary | None = None


class GeminiError(Exception):
    """Raised when a Gemini API call fails."""


class GeminiTimeoutError(GeminiError):
    """Raised when a Gemini API call times out."""


def _resolve_media_resolution(value: str) -> types.MediaResolution:
    key = value.strip().upper()
    if key not in _MEDIA_RESOLUTION_MAP:
        raise ValueError(f"Unknown media resolution: {value!r}")
    return _MEDIA_RESOLUTION_MAP[key]


def _resolve_thinking_level(value: str) -> types.ThinkingLevel:
    key = value.strip().upper()
    if key not in _THINKING_LEVEL_MAP:
        raise ValueError(f"Unknown thinking level: {value!r}")
    return _THINKING_LEVEL_MAP[key]


def _get_default_prompts() -> PromptLibrary:
    global _default_prompts
    if _default_prompts is None:
        _default_prompts = PromptLibrary.load(config.PROMPTS_DIR)
    return _default_prompts


def get_client(settings: config.Settings) -> genai.Client:
    """Return a cached Gemini client for the configured API key."""
    global _cached_client
    if not settings.gemini_api_key:
        raise GeminiError("GEMINI_API_KEY is not set")
    if _cached_client is None or _cached_client[0] != settings.gemini_api_key:
        _cached_client = (settings.gemini_api_key, genai.Client(api_key=settings.gemini_api_key))
    return _cached_client[1]


def _log_usage(model: str, latency_ms: int, response: Any) -> None:
    usage = getattr(response, "usage_metadata", None)
    prompt_tokens = getattr(usage, "prompt_token_count", None)
    output_tokens = getattr(usage, "candidates_token_count", None)
    thought_tokens = getattr(usage, "thoughts_token_count", None)
    total_tokens = getattr(usage, "total_token_count", None)
    logger.info(
        "Gemini call model=%s latency_ms=%d prompt_tokens=%s output_tokens=%s "
        "thought_tokens=%s total_tokens=%s",
        model,
        latency_ms,
        prompt_tokens,
        output_tokens,
        thought_tokens,
        total_tokens,
    )


def _filter_annotations(raw_annotations: object) -> list[Annotation]:
    """Validate each annotation individually, dropping invalid ones instead of failing the verdict."""
    if not isinstance(raw_annotations, list):
        if raw_annotations is not None:
            logger.warning("Dropping non-list annotations payload from model")
        return []

    valid: list[Annotation] = []
    for item in raw_annotations:
        try:
            valid.append(Annotation.model_validate(item))
        except ValidationError as exc:
            logger.warning("Dropping invalid annotation %r: %s", item, exc.errors()[0].get("msg"))
    return valid


def _parse_verdict(raw_text: str | None) -> CheckVerdict | None:
    """Parse and validate a model JSON response into CheckVerdict, or None if invalid."""
    if not raw_text or not raw_text.strip():
        return None
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None

    valid_annotations = _filter_annotations(payload.get("annotations"))
    cleaned = {**payload, "annotations": [a.model_dump() for a in valid_annotations]}
    try:
        verdict = CheckVerdict.model_validate(cleaned)
    except ValidationError:
        return None

    if verdict.verdict != "mistake" and verdict.annotations:
        return verdict.model_copy(update={"annotations": []})
    return verdict


def _build_check_prompt(
    prompts: PromptLibrary,
    prompt_name: str,
    script: StepScript,
    step: int,
    camera_view: str,
) -> str:
    step_obj = script.steps[step - 1]
    return prompts.fill(
        prompt_name,
        task=script.title or "this tutorial",
        camera_view=camera_view,
        step=step_obj.step,
        instruction=step_obj.instruction,
        check=step_obj.check,
        common_mistakes="; ".join(step_obj.common_mistakes),
        start_sec=f"{step_obj.start_sec:g}",
        end_sec=f"{step_obj.end_sec:g}",
    )


def check_frames(
    frames: list[bytes],
    script: StepScript,
    step: int,
    prompt_name: str = "check",
    *,
    settings: config.Settings | None = None,
    prompts: PromptLibrary | None = None,
    client: genai.Client | None = None,
) -> CheckResult:
    """Compare learner camera frames against a tutorial step and return a coaching verdict.

    Plain function with no FastAPI dependency so eval/run_eval.py can import and call it directly.
    """
    if prompt_name not in _VALID_CHECK_PROMPTS:
        raise ValueError(f"Unsupported check prompt: {prompt_name!r}")
    if not config.MIN_CHECK_FRAMES <= len(frames) <= config.MAX_CHECK_FRAMES:
        raise ValueError(f"Expected {config.MIN_CHECK_FRAMES} to {config.MAX_CHECK_FRAMES} frames")
    if not 1 <= step <= len(script.steps):
        raise ValueError(f"Step {step} is out of range (1 to {len(script.steps)})")

    active_settings = settings or config.load_settings()
    active_prompts = prompts or _get_default_prompts()
    gemini_client = client or get_client(active_settings)

    prompt_text = _build_check_prompt(
        prompts=active_prompts,
        prompt_name=prompt_name,
        script=script,
        step=step,
        camera_view=active_settings.camera_view,
    )
    contents: list[Any] = [
        *[types.Part.from_bytes(data=frame, mime_type="image/jpeg") for frame in frames],
        prompt_text,
    ]
    gen_config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=CheckVerdict,
        media_resolution=_resolve_media_resolution(active_settings.check_media_resolution),
        thinking_config=types.ThinkingConfig(
            thinking_level=_resolve_thinking_level(active_settings.check_thinking_level),
        ),
        http_options=types.HttpOptions(timeout=int(active_settings.gemini_timeout_sec * 1000)),
    )

    total_start = time.perf_counter()
    attempts = 1 + config.CHECK_PARSE_RETRIES

    for attempt in range(1, attempts + 1):
        attempt_start = time.perf_counter()
        try:
            response = gemini_client.models.generate_content(
                model=active_settings.model_check,
                contents=contents,
                config=gen_config,
            )
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise GeminiTimeoutError("Gemini check request timed out") from exc
        except genai_errors.APIError as exc:
            if exc.code in (408, 504):
                raise GeminiTimeoutError("Gemini check request timed out") from exc
            raise GeminiError(f"Gemini API error ({exc.code}): {exc.message}") from exc
        except httpx.HTTPError as exc:
            raise GeminiError(f"Gemini HTTP error: {exc}") from exc

        attempt_ms = round((time.perf_counter() - attempt_start) * 1000)
        _log_usage(active_settings.model_check, attempt_ms, response)

        verdict = _parse_verdict(getattr(response, "text", None))
        if verdict is not None:
            total_ms = round((time.perf_counter() - total_start) * 1000)
            return CheckResult(**verdict.model_dump(), latency_ms=total_ms)

        logger.warning(
            "Invalid or empty check verdict from %s (attempt %d/%d)",
            active_settings.model_check,
            attempt,
            attempts,
        )

    total_ms = round((time.perf_counter() - total_start) * 1000)
    return CheckResult(
        verdict="unsure",
        message=config.UNSURE_FALLBACK_MESSAGE,
        seek_sec=None,
        annotations=[],
        latency_ms=total_ms,
    )


class StepList(BaseModel):
    """Structured output schema Gemini fills for step script generation."""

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


def generate_step_script(
    video_id: str,
    *,
    settings: config.Settings | None = None,
    prompts: PromptLibrary | None = None,
    client: genai.Client | None = None,
) -> list[Step]:
    """Call Gemini with a public YouTube URL and return the validated list of tutorial steps."""
    active_settings = settings or config.load_settings()
    active_prompts = prompts or _get_default_prompts()
    gemini_client = client or get_client(active_settings)

    prompt_text = active_prompts.fill("step_script")
    watch_url = _YOUTUBE_WATCH_URL_TEMPLATE.format(video_id=video_id)
    contents: list[Any] = [
        types.Part(file_data=types.FileData(file_uri=watch_url)),
        types.Part.from_text(text=prompt_text),
    ]
    gen_config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=StepList,
        http_options=types.HttpOptions(timeout=int(active_settings.script_timeout_sec * 1000)),
    )

    attempts = 1 + config.SCRIPT_PARSE_RETRIES

    for attempt in range(1, attempts + 1):
        attempt_start = time.perf_counter()
        try:
            response = gemini_client.models.generate_content(
                model=active_settings.model_script,
                contents=contents,
                config=gen_config,
            )
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise GeminiTimeoutError("Gemini step script request timed out") from exc
        except genai_errors.APIError as exc:
            if exc.code in (408, 504) or exc.status == "DEADLINE_EXCEEDED":
                raise GeminiTimeoutError("Gemini step script request timed out") from exc
            raise GeminiError(f"Gemini API error ({exc.code}): {exc.message}") from exc
        except httpx.HTTPError as exc:
            raise GeminiError(f"Gemini HTTP error: {exc}") from exc

        attempt_ms = round((time.perf_counter() - attempt_start) * 1000)
        _log_usage(active_settings.model_script, attempt_ms, response)

        raw_text = getattr(response, "text", None)
        try:
            if not raw_text or not raw_text.strip():
                raise ValueError("empty response text")
            return StepList.model_validate_json(raw_text).steps
        except (ValidationError, ValueError) as exc:
            logger.warning(
                "Invalid step_script JSON from %s (attempt %d/%d) for %s: %s",
                active_settings.model_script,
                attempt,
                attempts,
                video_id,
                exc,
            )

    raise GeminiError("Gemini returned an invalid step script")


def ask_question(
    frames: list[bytes],
    script: StepScript,
    step: int,
    question: str,
    last_message: str = "",
    *,
    settings: config.Settings | None = None,
    prompts: PromptLibrary | None = None,
    client: genai.Client | None = None,
) -> AskAnswer:
    """Answer a learner's spoken question about the last frame using MODEL_CHECK."""
    if not config.MIN_CHECK_FRAMES <= len(frames) <= config.MAX_CHECK_FRAMES:
        raise ValueError(f"Expected {config.MIN_CHECK_FRAMES} to {config.MAX_CHECK_FRAMES} frames")
    if not 1 <= step <= len(script.steps):
        raise ValueError(f"Step {step} is out of range (1 to {len(script.steps)})")

    active_settings = settings or config.load_settings()
    active_prompts = prompts or _get_default_prompts()
    gemini_client = client or get_client(active_settings)

    step_obj = script.steps[step - 1]
    prompt_text = active_prompts.fill(
        "ask",
        step=step_obj.step,
        instruction=step_obj.instruction,
        check=step_obj.check,
        last_message=last_message.strip() or "(nothing yet)",
        question=question.strip(),
        start_sec=f"{step_obj.start_sec:g}",
        end_sec=f"{step_obj.end_sec:g}",
    )
    contents: list[Any] = [
        *[types.Part.from_bytes(data=frame, mime_type="image/jpeg") for frame in frames],
        prompt_text,
    ]
    gen_config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=AskAnswer,
        media_resolution=_resolve_media_resolution(active_settings.check_media_resolution),
        thinking_config=types.ThinkingConfig(
            thinking_level=_resolve_thinking_level(active_settings.check_thinking_level),
        ),
        http_options=types.HttpOptions(timeout=int(active_settings.gemini_timeout_sec * 1000)),
    )

    call_start = time.perf_counter()
    try:
        response = gemini_client.models.generate_content(
            model=active_settings.model_check,
            contents=contents,
            config=gen_config,
        )
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise GeminiTimeoutError("Gemini ask request timed out") from exc
    except genai_errors.APIError as exc:
        if exc.code in (408, 504):
            raise GeminiTimeoutError("Gemini ask request timed out") from exc
        raise GeminiError(f"Gemini API error ({exc.code}): {exc.message}") from exc
    except httpx.HTTPError as exc:
        raise GeminiError(f"Gemini HTTP error: {exc}") from exc

    latency_ms = round((time.perf_counter() - call_start) * 1000)
    _log_usage(active_settings.model_check, latency_ms, response)

    raw_text = getattr(response, "text", None)
    if not raw_text or not raw_text.strip():
        raise GeminiError("Gemini returned an empty answer")
    try:
        return AskAnswer.model_validate_json(raw_text)
    except ValidationError as exc:
        raise GeminiError("Gemini returned an invalid answer") from exc
