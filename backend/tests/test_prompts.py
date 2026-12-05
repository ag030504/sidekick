from pathlib import Path

import pytest

from app.prompts import MissingPromptValueError, PromptLibrary


@pytest.fixture
def library(tmp_path: Path) -> PromptLibrary:
    (tmp_path / "check.md").write_text("Step {step}: {instruction}", encoding="utf-8")
    return PromptLibrary.load(tmp_path)


def test_fill_replaces_named_placeholders(library: PromptLibrary) -> None:
    assert library.fill("check", step=2, instruction="Draw the hook") == "Step 2: Draw the hook"


def test_fill_raises_on_missing_value(library: PromptLibrary) -> None:
    with pytest.raises(MissingPromptValueError, match="instruction"):
        library.fill("check", step=2)


def test_real_prompt_files_load() -> None:
    from app import config

    names = PromptLibrary.load(config.PROMPTS_DIR).names()
    assert {"step_script", "check", "check_baseline"} <= set(names)
