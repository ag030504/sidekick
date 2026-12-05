import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.script_store import ScriptStore

STEP = {
    "step": 1,
    "start_sec": 3,
    "end_sec": 9,
    "instruction": "Draw the dot",
    "check": "A short dot at the top",
    "common_mistakes": ["Dot too long"],
}


def write_script(folder: Path, steps: list[dict[str, object]]) -> None:
    script = {"video_id": "O6IE5-T_oZg", "title": "永", "source": "generated", "steps": steps}
    (folder / "O6IE5-T_oZg.json").write_text(json.dumps(script), encoding="utf-8")


def test_load_marks_scripts_preloaded(tmp_path: Path) -> None:
    write_script(tmp_path, [STEP])
    script = ScriptStore.load(tmp_path).get("O6IE5-T_oZg")
    assert script is not None
    assert script.source == "preloaded"


def test_load_rejects_bad_step_numbers(tmp_path: Path) -> None:
    write_script(tmp_path, [{**STEP, "step": 2}])
    with pytest.raises(ValidationError):
        ScriptStore.load(tmp_path)
