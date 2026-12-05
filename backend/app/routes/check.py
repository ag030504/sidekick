"""POST /api/check: validate uploaded webcam frames and return a coaching verdict."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, File, Form, Request, UploadFile

from app import config, gemini
from app.errors import ApiError
from app.models import CheckResult, ErrorBody
from app.prompts import PromptLibrary
from app.script_store import ScriptStore

router = APIRouter()


async def _read_validated_frames(uploads: list[UploadFile]) -> list[bytes]:
    if not config.MIN_CHECK_FRAMES <= len(uploads) <= config.MAX_CHECK_FRAMES:
        raise ApiError(
            400,
            ErrorBody(
                error="bad_input",
                message=(
                    f"Expected between {config.MIN_CHECK_FRAMES} and {config.MAX_CHECK_FRAMES} "
                    f"JPEG frames, got {len(uploads)}"
                ),
            ),
        )

    frames: list[bytes] = []
    for index, upload in enumerate(uploads, start=1):
        content_type = (upload.content_type or "").lower()
        if content_type not in config.ALLOWED_FRAME_MIME_TYPES:
            raise ApiError(
                400,
                ErrorBody(
                    error="bad_input",
                    message=f"Frame {index} must be image/jpeg, got '{upload.content_type or 'unknown'}'",
                ),
            )
        data = await upload.read(config.MAX_FRAME_BYTES + 1)
        if not data:
            raise ApiError(
                400,
                ErrorBody(error="bad_input", message=f"Frame {index} is empty"),
            )
        if len(data) > config.MAX_FRAME_BYTES:
            raise ApiError(
                400,
                ErrorBody(
                    error="bad_input",
                    message=f"Frame {index} exceeds the {config.MAX_FRAME_BYTES // 1024} KB limit",
                ),
            )
        frames.append(data)
    return frames


@router.post("/api/check", response_model=CheckResult)
async def check_step(
    request: Request,
    frames: Annotated[list[UploadFile], File()],
    video_id: Annotated[str, Form()],
    step: Annotated[int, Form()],
) -> CheckResult:
    """Validate uploaded frames and ask Gemini to compare them to the current tutorial step."""
    script_store: ScriptStore = request.app.state.scripts
    settings: config.Settings = request.app.state.settings
    prompts: PromptLibrary = request.app.state.prompts

    script = script_store.get(video_id)
    if script is None:
        raise ApiError(
            400,
            ErrorBody(error="unknown_video", message=f"No step script loaded for video '{video_id}'"),
        )

    if not 1 <= step <= len(script.steps):
        raise ApiError(
            400,
            ErrorBody(
                error="bad_input",
                message=f"Step {step} is out of range (1 to {len(script.steps)})",
            ),
        )

    frame_bytes = await _read_validated_frames(frames)

    try:
        return await asyncio.to_thread(
            gemini.check_frames,
            frame_bytes,
            script,
            step,
            "check",
            settings=settings,
            prompts=prompts,
        )
    except gemini.GeminiTimeoutError as exc:
        raise ApiError(504, ErrorBody(error="timeout", message=str(exc))) from exc
    except gemini.GeminiError as exc:
        raise ApiError(502, ErrorBody(error="gemini_failed", message=str(exc))) from exc
