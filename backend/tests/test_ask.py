"""Tests for ask_question() and POST /api/ask with Gemini mocked."""

import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient
from google.genai import types

from app import config, gemini
from app.main import app
from app.models import AskAnswer, Step, StepScript
from app.prompts import PromptLibrary

client = TestClient(app)

SAMPLE_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


def _jpeg_files(count: int) -> list[tuple[str, tuple[str, bytes, str]]]:
    return [("frames", (f"frame_{i}.jpg", SAMPLE_JPEG, "image/jpeg")) for i in range(count)]


def _make_script() -> StepScript:
    return StepScript(
        video_id="O6IE5-T_oZg",
        title="How to write 永 (yǒng)",
        source="preloaded",
        steps=[
            Step(
                step=1,
                start_sec=8,
                end_sec=10,
                instruction="Draw a short downward-right dot stroke at the top.",
                check="A small slanted dot sits at the top center.",
                common_mistakes=["Drawing the dot straight down"],
            ),
        ],
    )


def _make_settings() -> config.Settings:
    return config.Settings(
        gemini_api_key="test-key",
        model_script="gemini-4-neon",
        model_check="gemini-4-hydrogen",
        model_tts="",
        check_media_resolution="MEDIUM",
        check_thinking_level="LOW",
        gemini_timeout_sec=15.0,
        camera_view="from above, looking down at the paper",
    )


class _FakeModels:
    def __init__(self, response: Any) -> None:
        self._response = response
        self.calls: list[dict[str, Any]] = []

    def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self._response


class _FakeClient:
    def __init__(self, response: Any) -> None:
        self.models = _FakeModels(response)


def test_ask_question_returns_structured_answer() -> None:
    payload = {
        "answer": "Your dot is a bit too vertical. Tilt it slightly down to the right.",
        "seek_sec": 8.5,
    }
    usage = SimpleNamespace(
        prompt_token_count=100,
        candidates_token_count=25,
        thoughts_token_count=0,
        total_token_count=125,
    )
    fake_client = _FakeClient(SimpleNamespace(text=json.dumps(payload), usage_metadata=usage))
    prompts = PromptLibrary.load(config.PROMPTS_DIR)

    result = gemini.ask_question(
        frames=[SAMPLE_JPEG, SAMPLE_JPEG],
        script=_make_script(),
        step=1,
        question="Is my angle right?",
        last_message="Tilt the dot slightly right.",
        settings=_make_settings(),
        prompts=prompts,
        client=fake_client,  # type: ignore[arg-type]
    )

    assert result == AskAnswer(
        answer="Your dot is a bit too vertical. Tilt it slightly down to the right.",
        seek_sec=8.5,
    )
    call = fake_client.models.calls[0]
    assert call["model"] == "gemini-4-hydrogen"
    gen_config: types.GenerateContentConfig = call["config"]
    assert gen_config.response_schema is AskAnswer
    assert gen_config.media_resolution == types.MediaResolution.MEDIA_RESOLUTION_MEDIUM
    assert gen_config.thinking_config is not None
    assert gen_config.thinking_config.thinking_level == types.ThinkingLevel.LOW


def test_api_ask_happy_path_and_failure() -> None:
    expected = AskAnswer(answer="Try starting a little higher.", seek_sec=9.0)
    with patch("app.gemini.ask_question", return_value=expected):
        response = client.post(
            "/api/ask",
            data={
                "video_id": "O6IE5-T_oZg",
                "step": "1",
                "question": "Where should I start?",
                "last_message": "Angle the dot right.",
            },
            files=_jpeg_files(4),
        )
    assert response.status_code == 200
    assert response.json() == {"answer": "Try starting a little higher.", "seek_sec": 9.0}

    with patch("app.gemini.ask_question", side_effect=gemini.GeminiError("upstream failed")):
        failed = client.post(
            "/api/ask",
            data={"video_id": "O6IE5-T_oZg", "step": "1", "question": "Is this right?"},
            files=_jpeg_files(2),
        )
    assert failed.status_code == 502
    assert failed.json()["error"] == "gemini_failed"


def test_api_ask_rejects_empty_or_too_long_question() -> None:
    empty = client.post(
        "/api/ask",
        data={"video_id": "O6IE5-T_oZg", "step": "1", "question": "   "},
        files=_jpeg_files(2),
    )
    assert empty.status_code == 400
    assert empty.json()["error"] == "bad_input"

    too_long = client.post(
        "/api/ask",
        data={"video_id": "O6IE5-T_oZg", "step": "1", "question": "a" * (config.MAX_QUESTION_LEN + 1)},
        files=_jpeg_files(2),
    )
    assert too_long.status_code == 400
    assert too_long.json()["error"] == "bad_input"
