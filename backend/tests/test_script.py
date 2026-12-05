"""Tests for POST /api/script: URL parsing, preloaded cache, Gemini generation and validation."""

import json
import logging
from collections.abc import Iterator
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import config, gemini
from app.gemini import StepList
from app.main import app
from app.routes.script import parse_youtube_video_id
from app.script_store import ScriptStore

client = TestClient(app)

VALID_STEPS = [
    {
        "step": 1,
        "start_sec": 4,
        "end_sec": 9,
        "instruction": "Fold the paper in half lengthwise.",
        "check": "A crisp vertical crease runs down the center of the sheet.",
        "common_mistakes": ["Edges do not line up before creasing"],
    },
    {
        "step": 2,
        "start_sec": 9,
        "end_sec": 15,
        "instruction": "Fold the top two corners inward to meet the center crease.",
        "check": "Two symmetrical triangles meet cleanly along the center line.",
        "common_mistakes": ["Overlapping the center crease", "Leaving a wide gap between flaps"],
    },
]


@pytest.fixture(autouse=True)
def isolated_app_state() -> Iterator[None]:
    """Give every test a fresh ScriptStore and deterministic test settings with no live key."""
    original_scripts = app.state.scripts
    original_settings = app.state.settings
    app.state.scripts = ScriptStore.load(config.SCRIPTS_DIR)
    app.state.settings = config.Settings(
        gemini_api_key="test-key-never-sent",
        model_script="gemini-4-neon",
        model_check="gemini-4-hydrogen",
        model_tts="",
        check_media_resolution="MEDIUM",
        check_thinking_level="MINIMAL",
        gemini_timeout_sec=20.0,
        script_timeout_sec=120.0,
        camera_view="from above, looking down at the paper",
    )
    try:
        yield
    finally:
        app.state.scripts = original_scripts
        app.state.settings = original_settings


def _fake_gemini_response(payload: object) -> SimpleNamespace:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    usage = SimpleNamespace(
        prompt_token_count=1200,
        candidates_token_count=180,
        thoughts_token_count=0,
        total_token_count=1380,
    )
    return SimpleNamespace(text=text, usage_metadata=usage)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=O6IE5-T_oZg",
        "https://www.youtube.com/watch?list=PL12345&v=O6IE5-T_oZg&t=42s",
        "https://youtu.be/O6IE5-T_oZg?si=abc123&t=8",
        "https://www.youtube.com/shorts/O6IE5-T_oZg?feature=share",
        "https://m.youtube.com/watch?v=O6IE5-T_oZg",
        "https://www.youtube.com/embed/O6IE5-T_oZg?start=10",
    ],
)
def test_parse_youtube_video_id_accepts_six_common_shapes(url: str) -> None:
    assert parse_youtube_video_id(url) == "O6IE5-T_oZg"


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://vimeo.com/12345678901",
        "https://evil-youtube.com/watch?v=O6IE5-T_oZg",
        "https://www.youtube.com/playlist?list=PL12345",
        "https://www.youtube.com/watch?v=too_short",
        "not a url at all",
        "",
    ],
)
def test_post_script_rejects_non_youtube_urls(bad_url: str) -> None:
    response = client.post("/api/script", json={"url": bad_url})
    assert response.status_code == 400
    assert response.json()["error"] == "not_youtube"


def test_preloaded_script_returns_without_calling_gemini() -> None:
    with (
        patch("app.gemini.generate_step_script") as mock_generate,
        patch("app.routes.script.urlopen") as mock_urlopen,
    ):
        response = client.post("/api/script", json={"url": "https://youtu.be/O6IE5-T_oZg?t=5"})

    assert response.status_code == 200
    body = response.json()
    assert body["video_id"] == "O6IE5-T_oZg"
    assert body["source"] == "preloaded"
    assert len(body["steps"]) == 5
    mock_generate.assert_not_called()
    mock_urlopen.assert_not_called()


def test_step_list_schema_excludes_video_metadata() -> None:
    schema = StepList.model_json_schema()
    assert set(schema["properties"].keys()) == {"steps"}


def test_generated_script_stores_result_and_logs_usage(caplog: pytest.LogCaptureFixture) -> None:
    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = _fake_gemini_response({"steps": VALID_STEPS})
    mock_oembed_resp = MagicMock()
    mock_oembed_resp.__enter__.return_value.read.return_value = json.dumps(
        {"title": "Paper Airplane Basics"}
    ).encode("utf-8")

    with (
        caplog.at_level(logging.INFO, logger="app.gemini"),
        patch("app.gemini.get_client", return_value=mock_client),
        patch("app.routes.script.urlopen", return_value=mock_oembed_resp) as mock_urlopen,
    ):
        first = client.post("/api/script", json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=3s"})
        second = client.post("/api/script", json={"url": "https://youtu.be/dQw4w9WgXcQ"})

    assert first.status_code == 200
    body = first.json()
    assert body["video_id"] == "dQw4w9WgXcQ"
    assert body["title"] == "Paper Airplane Basics"
    assert body["source"] == "generated"
    assert len(body["steps"]) == 2
    assert second.json() == body

    # Second request hit script_store, so Gemini and oEmbed ran only once.
    assert mock_client.models.generate_content.call_count == 1
    assert mock_urlopen.call_count == 1

    call_kwargs = mock_client.models.generate_content.call_args.kwargs
    assert call_kwargs["model"] == "gemini-4-neon"
    assert call_kwargs["config"].response_schema is StepList
    assert call_kwargs["config"].http_options.timeout == 120_000
    assert call_kwargs["contents"][0].file_data.file_uri == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert any(
        "model=gemini-4-neon" in rec.message and "total_tokens=1380" in rec.message for rec in caplog.records
    )


def test_oembed_failure_sets_title_to_null() -> None:
    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = _fake_gemini_response({"steps": VALID_STEPS})

    with (
        patch("app.gemini.get_client", return_value=mock_client),
        patch("app.routes.script.urlopen", side_effect=OSError("network down")),
    ):
        response = client.post("/api/script", json={"url": "https://www.youtube.com/watch?v=1234567890A"})

    assert response.status_code == 200
    assert response.json()["title"] is None


@pytest.mark.parametrize(
    "bad_steps",
    [
        [],
        [{**VALID_STEPS[0], "step": 2}, {**VALID_STEPS[1], "step": 1}],
        [
            {**VALID_STEPS[0], "start_sec": 20, "end_sec": 25},
            {**VALID_STEPS[1], "start_sec": 5, "end_sec": 10},
        ],
        [{**VALID_STEPS[0], "start_sec": 10, "end_sec": 10}],
    ],
)
def test_step_list_rejects_empty_equal_bounds_and_out_of_order_steps(
    bad_steps: list[dict[str, object]],
) -> None:
    with pytest.raises(ValidationError):
        StepList.model_validate({"steps": bad_steps})


def test_endpoint_rejects_out_of_order_steps_from_gemini_after_retry() -> None:
    out_of_order = {
        "steps": [
            {**VALID_STEPS[0], "start_sec": 20, "end_sec": 25},
            {**VALID_STEPS[1], "start_sec": 5, "end_sec": 10},
        ]
    }
    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = _fake_gemini_response(out_of_order)

    with patch("app.gemini.get_client", return_value=mock_client):
        response = client.post("/api/script", json={"url": "https://www.youtube.com/watch?v=abcdefghijk"})

    assert response.status_code == 502
    assert response.json()["error"] == "gemini_failed"
    assert mock_client.models.generate_content.call_count == 2


def test_endpoint_maps_gemini_timeout_to_504() -> None:
    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = TimeoutError("timed out")

    with patch("app.gemini.get_client", return_value=mock_client):
        response = client.post("/api/script", json={"url": "https://www.youtube.com/watch?v=abcdefghijk"})

    assert response.status_code == 504
    assert response.json()["error"] == "timeout"


def test_script_timeout_env_default_and_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SCRIPT_TIMEOUT_SEC", raising=False)
    assert config.load_settings().script_timeout_sec == 120.0

    monkeypatch.setenv("SCRIPT_TIMEOUT_SEC", "90")
    assert config.load_settings().script_timeout_sec == 90.0


def test_generate_step_script_uses_script_timeout_not_check_timeout() -> None:
    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = _fake_gemini_response({"steps": VALID_STEPS})
    custom_settings = config.Settings(
        gemini_api_key="test-key",
        model_script="gemini-4-neon",
        model_check="gemini-4-hydrogen",
        model_tts="",
        check_media_resolution="MEDIUM",
        check_thinking_level="LOW",
        gemini_timeout_sec=15.0,
        script_timeout_sec=95.0,
        camera_view="from above, looking down at the paper",
    )

    steps = gemini.generate_step_script(
        "dQw4w9WgXcQ",
        settings=custom_settings,
        client=mock_client,
    )

    assert len(steps) == 2
    call_config = mock_client.models.generate_content.call_args.kwargs["config"]
    assert call_config.http_options.timeout == 95_000
