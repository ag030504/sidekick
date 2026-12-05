"""Step scripts by video ID: the checked ones from data/scripts plus any generated this run."""

import json
import logging
from pathlib import Path

from app.models import StepScript

logger = logging.getLogger(__name__)


class ScriptStore:
    """In-memory step scripts. Generated scripts are lost on restart, which is fine for a demo."""

    def __init__(self) -> None:
        self._scripts: dict[str, StepScript] = {}

    @classmethod
    def load(cls, scripts_dir: Path) -> "ScriptStore":
        """Load every preloaded script. A bad file stops startup so it is noticed at once."""
        store = cls()
        for path in sorted(scripts_dir.glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            data["source"] = "preloaded"
            store.put(StepScript.model_validate(data))
            logger.info("Loaded preloaded script %s", path.name)
        return store

    def get(self, video_id: str) -> StepScript | None:
        return self._scripts.get(video_id)

    def put(self, script: StepScript) -> None:
        self._scripts[script.video_id] = script
