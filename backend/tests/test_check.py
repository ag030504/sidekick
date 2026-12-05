"""Tests for check_frames() and POST /api/check with Gemini mocked."""

import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import types

from app import config, gemini
from app.main import app
from app.models import CheckResult, CheckVerdict, Step, StepScript
from app.prompts import PromptLibrary

client = TestClient(app)

SAMPLE_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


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
                common_mistakes=["Drawing the dot straight down", "Making it too long"],
            ),
            Step(
                step=2,
                start_sec=10,
                end_sec=13,
                instruction="Draw the horizontal-turn-hook stroke below the dot.",
                check="Straight central stem ending in a crisp upward-left hook.",
                common_mistakes=["Slanting the vertical stem"],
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
    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        nxt = self._responses.pop(0)
        if isinstance(nxt, BaseException):
            raise nxt
        return nxt


class _FakeClient:
    def __init__(self, responses: list[Any]) -> None:
        self.models = _FakeModels(responses)


def _fake_response(text: str | None) -> Any:
    usage = SimpleNamespace(
        prompt_token_count=120,
        candidates_token_count=45,
        thoughts_token_count=0,
        total_token_count=165,
    )
    return SimpleNamespace(text=text, usage_metadata=usage)


def test_check_frames_valid_mistake_and_config() -> None:
    payload = {
        "verdict": "mistake",
        "message": "Angle the top dot slightly to the right.",
        "seek_sec": 8.5,
        "annotations": [
            {
                "kind": "arrow",
                "label": "angle right",
                "start": {"x": 500, "y": 200},
                "end": {"x": 560, "y": 250},
            },
        ],
    }
    fake_client = _FakeClient([_fake_response(json.dumps(payload))])
    prompts = PromptLibrary.load(config.PROMPTS_DIR)

    result = gemini.check_frames(
        frames=[SAMPLE_JPEG, SAMPLE_JPEG, SAMPLE_JPEG, SAMPLE_JPEG],
        script=_make_script(),
        step=1,
        prompt_name="check",
        settings=_make_settings(),
        prompts=prompts,
        client=fake_client,  # type: ignore[arg-type]
    )

    assert result.verdict == "mistake"
    assert result.seek_sec == 8.5
    assert len(result.annotations) == 1
    assert result.annotations[0].kind == "arrow"
    assert result.latency_ms >= 0

    assert len(fake_client.models.calls) == 1
    call = fake_client.models.calls[0]
    assert call["model"] == "gemini-4-hydrogen"
    # 4 inline JPEG parts + 1 prompt string
    assert len(call["contents"]) == 5
    gen_config: types.GenerateContentConfig = call["config"]
    assert gen_config.media_resolution == types.MediaResolution.MEDIA_RESOLUTION_MEDIUM
    assert gen_config.thinking_config is not None
    assert gen_config.thinking_config.thinking_level == types.ThinkingLevel.LOW
    assert gen_config.response_schema is CheckVerdict


def test_check_frames_supports_baseline_prompt() -> None:
    payload = {"verdict": "ok", "message": "Looking good so far.", "seek_sec": None, "annotations": []}
    fake_client = _FakeClient([_fake_response(json.dumps(payload))])
    prompts = PromptLibrary.load(config.PROMPTS_DIR)

    result = gemini.check_frames(
        frames=[SAMPLE_JPEG, SAMPLE_JPEG],
        script=_make_script(),
        step=1,
        prompt_name="check_baseline",
        settings=_make_settings(),
        prompts=prompts,
        client=fake_client,  # type: ignore[arg-type]
    )

    assert result.verdict == "ok"
    assert result.latency_ms >= 0
    prompt_sent = fake_client.models.calls[0]["contents"][-1]
    assert "How to write 永 (yǒng)" in prompt_sent


def test_check_frames_drops_invalid_annotations_without_failing() -> None:
    payload = {
        "verdict": "mistake",
        "message": "Keep the dot compact.",
        "seek_sec": 9,
        "annotations": [
            {"kind": "point", "label": "good spot", "x": 400, "y": 300},
            {"kind": "point", "label": "out of range", "x": 1500, "y": 300},
            {"kind": "box", "label": "bad box", "box": [10, 20, 30]},
            {"kind": "arrow", "label": "missing end", "start": {"x": 100, "y": 100}},
        ],
    }
    fake_client = _FakeClient([_fake_response(json.dumps(payload))])
    prompts = PromptLibrary.load(config.PROMPTS_DIR)

    result = gemini.check_frames(
        frames=[SAMPLE_JPEG, SAMPLE_JPEG],
        script=_make_script(),
        step=1,
        prompt_name="check",
        settings=_make_settings(),
        prompts=prompts,
        client=fake_client,  # type: ignore[arg-type]
    )

    assert result.verdict == "mistake"
    assert len(result.annotations) == 1
    assert result.annotations[0].label == "good spot"


def test_check_frames_retries_once_and_succeeds() -> None:
    valid_payload = {"verdict": "step_done", "message": "Nice top dot!", "seek_sec": None, "annotations": []}
    fake_client = _FakeClient([_fake_response("not json"), _fake_response(json.dumps(valid_payload))])
    prompts = PromptLibrary.load(config.PROMPTS_DIR)

    result = gemini.check_frames(
        frames=[SAMPLE_JPEG, SAMPLE_JPEG],
        script=_make_script(),
        step=1,
        prompt_name="check",
        settings=_make_settings(),
        prompts=prompts,
        client=fake_client,  # type: ignore[arg-type]
    )

    assert len(fake_client.models.calls) == 2
    assert result.verdict == "step_done"
    assert result.latency_ms >= 0


def test_check_frames_retries_once_then_returns_unsure() -> None:
    fake_client = _FakeClient([_fake_response(""), _fake_response("{bad json")])
    prompts = PromptLibrary.load(config.PROMPTS_DIR)

    result = gemini.check_frames(
        frames=[SAMPLE_JPEG, SAMPLE_JPEG],
        script=_make_script(),
        step=1,
        prompt_name="check",
        settings=_make_settings(),
        prompts=prompts,
        client=fake_client,  # type: ignore[arg-type]
    )

    assert len(fake_client.models.calls) == 2
    assert result.verdict == "unsure"
    assert result.message == config.UNSURE_FALLBACK_MESSAGE
    assert result.seek_sec is None
    assert result.annotations == []
    assert result.latency_ms >= 0


def test_check_frames_raises_timeout_error() -> None:
    fake_client = _FakeClient([httpx.ReadTimeout("timed out")])
    prompts = PromptLibrary.load(config.PROMPTS_DIR)

    with pytest.raises(gemini.GeminiTimeoutError):
        gemini.check_frames(
            frames=[SAMPLE_JPEG, SAMPLE_JPEG],
            script=_make_script(),
            step=1,
            prompt_name="check",
            settings=_make_settings(),
            prompts=prompts,
            client=fake_client,  # type: ignore[arg-type]
        )


def _jpeg_files(
    count: int, data: bytes = SAMPLE_JPEG, mime: str = "image/jpeg"
) -> list[tuple[str, tuple[str, bytes, str]]]:
    return [("frames", (f"frame_{i}.jpg", data, mime)) for i in range(count)]


def test_api_check_happy_path() -> None:
    expected = CheckResult(
        verdict="ok",
        message="Keep going.",
        seek_sec=None,
        annotations=[],
        latency_ms=412,
    )
    with patch("app.gemini.check_frames", return_value=expected) as mock_check:
        response = client.post(
            "/api/check",
            data={"video_id": "O6IE5-T_oZg", "step": "1"},
            files=_jpeg_files(4),
        )

    assert response.status_code == 200
    body = response.json()
    assert body["verdict"] == "ok"
    assert body["latency_ms"] == 412
    assert mock_check.call_count == 1


def test_api_check_unknown_video_returns_400() -> None:
    response = client.post(
        "/api/check",
        data={"video_id": "unknown1234", "step": "1"},
        files=_jpeg_files(2),
    )
    assert response.status_code == 400
    assert response.json()["error"] == "unknown_video"


@pytest.mark.parametrize("bad_step", ["0", "99", "-1"])
def test_api_check_step_out_of_range_returns_400(bad_step: str) -> None:
    response = client.post(
        "/api/check",
        data={"video_id": "O6IE5-T_oZg", "step": bad_step},
        files=_jpeg_files(2),
    )
    assert response.status_code == 400
    assert response.json()["error"] == "bad_input"


@pytest.mark.parametrize("frame_count", [1, 7])
def test_api_check_frame_count_out_of_range_returns_400(frame_count: int) -> None:
    response = client.post(
        "/api/check",
        data={"video_id": "O6IE5-T_oZg", "step": "1"},
        files=_jpeg_files(frame_count),
    )
    assert response.status_code == 400
    assert response.json()["error"] == "bad_input"


def test_api_check_wrong_mime_type_returns_400() -> None:
    response = client.post(
        "/api/check",
        data={"video_id": "O6IE5-T_oZg", "step": "1"},
        files=_jpeg_files(2, mime="image/png"),
    )
    assert response.status_code == 400
    assert response.json()["error"] == "bad_input"


def test_api_check_empty_frame_returns_400() -> None:
    response = client.post(
        "/api/check",
        data={"video_id": "O6IE5-T_oZg", "step": "1"},
        files=_jpeg_files(2, data=b""),
    )
    assert response.status_code == 400
    assert response.json()["error"] == "bad_input"


def test_api_check_oversized_frame_returns_400() -> None:
    too_big = b"\xff\xd8" + (b"\x00" * config.MAX_FRAME_BYTES)
    response = client.post(
        "/api/check",
        data={"video_id": "O6IE5-T_oZg", "step": "1"},
        files=_jpeg_files(2, data=too_big),
    )
    assert response.status_code == 400
    assert response.json()["error"] == "bad_input"


def test_api_check_timeout_returns_504() -> None:
    with patch("app.gemini.check_frames", side_effect=gemini.GeminiTimeoutError("timed out")):
        response = client.post(
            "/api/check",
            data={"video_id": "O6IE5-T_oZg", "step": "1"},
            files=_jpeg_files(2),
        )
    assert response.status_code == 504
    assert response.json()["error"] == "timeout"


def test_api_check_gemini_failure_returns_502() -> None:
    with patch("app.gemini.check_frames", side_effect=gemini.GeminiError("upstream failed")):
        response = client.post(
            "/api/check",
            data={"video_id": "O6IE5-T_oZg", "step": "1"},
            files=_jpeg_files(2),
        )
    assert response.status_code == 502
    assert response.json()["error"] == "gemini_failed"
