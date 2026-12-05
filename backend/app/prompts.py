"""Loads prompts/*.md once and fills their {placeholders} by name."""

from pathlib import Path
from string import Formatter


class MissingPromptValueError(KeyError):
    """A prompt placeholder was given no value."""


class PromptLibrary:
    """Prompt templates keyed by file name without the .md extension."""

    def __init__(self, templates: dict[str, str]) -> None:
        self._templates = templates

    @classmethod
    def load(cls, prompts_dir: Path) -> "PromptLibrary":
        templates = {path.stem: path.read_text(encoding="utf-8") for path in sorted(prompts_dir.glob("*.md"))}
        return cls(templates)

    def names(self) -> list[str]:
        return sorted(self._templates)

    def placeholders(self, name: str) -> set[str]:
        """The placeholder names used in one prompt."""
        return {field for _, field, _, _ in Formatter().parse(self._templates[name]) if field}

    def fill(self, name: str, **values: object) -> str:
        """Fill a prompt. Raises MissingPromptValueError rather than leaving a silent blank."""
        missing = self.placeholders(name) - values.keys()
        if missing:
            raise MissingPromptValueError(f"prompt '{name}' has no value for: {', '.join(sorted(missing))}")
        return self._templates[name].format(**values)
