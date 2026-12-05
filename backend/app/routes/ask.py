"""POST /api/ask: answer a learner's push-to-talk question about their current work."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, File, Form, Request, UploadFile

from app import config, gemini
from app.errors import ApiError
from app.models import AskAnswer, ErrorBody
from app.prompts import PromptLibrary
from app.routes.check import read_validated_frames
from app.script_store import ScriptStore

router = APIRouter()


@router.post("/api/ask", response_model=AskAnswer)
async def ask_step(
    request: Request,
    frames: Annotated[list[UploadFile], File()],
    video_id: Annotated[str, Form()],
    step: Annotated[int, Form()],
    question: Annotated[str, Form()],
    last_message: Annotated[str, Form()] = "",
) -> AskAnswer:
    """Validate uploaded frames and question, then ask Gemini to answer about the last frame."""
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

    cleaned_question = question.strip()
    if not config.MIN_QUESTION_LEN <= len(cleaned_question) <= config.MAX_QUESTION_LEN:
        raise ApiError(
            400,
            ErrorBody(
                error="bad_input",
                message=(
                    f"Question must be {config.MIN_QUESTION_LEN} to {config.MAX_QUESTION_LEN} characters"
                ),
            ),
        )

    frame_bytes = await read_validated_frames(frames)

    try:
        return await asyncio.to_thread(
            gemini.ask_question,
            frame_bytes,
            script,
            step,
            cleaned_question,
            last_message,
            settings=settings,
            prompts=prompts,
        )
    except gemini.GeminiTimeoutError as exc:
        raise ApiError(504, ErrorBody(error="timeout", message=str(exc))) from exc
    except gemini.GeminiError as exc:
        raise ApiError(502, ErrorBody(error="gemini_failed", message=str(exc))) from exc
