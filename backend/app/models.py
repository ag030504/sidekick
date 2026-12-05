"""The shared contract between backend and frontend. Keep in sync with frontend/src/types.ts."""

from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator

COORD_MAX = 1000

Coord = Field(ge=0, le=COORD_MAX)


class Step(BaseModel):
    """One hand action from the tutorial."""

    step: int = Field(ge=1)
    start_sec: float = Field(ge=0)
    end_sec: float = Field(ge=0)
    instruction: str = Field(min_length=1)
    check: str = Field(min_length=1)
    common_mistakes: list[str] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def end_after_start(self) -> Self:
        if self.end_sec < self.start_sec:
            raise ValueError("end_sec must not be before start_sec")
        return self


class StepScript(BaseModel):
    """The coaching script for one tutorial video."""

    video_id: str = Field(pattern=r"^[A-Za-z0-9_-]{11}$")
    title: str | None
    steps: list[Step] = Field(min_length=1)
    source: Literal["generated", "preloaded"]

    @model_validator(mode="after")
    def steps_numbered_in_order(self) -> Self:
        numbers = [s.step for s in self.steps]
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError("steps must be numbered 1, 2, 3, ... in order")
        return self


class Point(BaseModel):
    """A spot on the last frame, 0 to 1000 on each axis."""

    x: int = Coord
    y: int = Coord


class Annotation(BaseModel):
    """A drawing on the last frame sent. Only the fields for its kind are set."""

    kind: Literal["point", "box", "arrow"]
    label: str = Field(min_length=1)
    x: int | None = Field(default=None, ge=0, le=COORD_MAX)
    y: int | None = Field(default=None, ge=0, le=COORD_MAX)
    box: list[int] | None = None
    start: Point | None = None
    end: Point | None = None

    @model_validator(mode="after")
    def fields_match_kind(self) -> Self:
        if self.kind == "point" and (self.x is None or self.y is None):
            raise ValueError("a point needs x and y")
        if self.kind == "box":
            # A list, not a tuple, because Gemini response schemas handle tuples badly.
            if self.box is None or len(self.box) != 4:
                raise ValueError("a box needs exactly 4 numbers [ymin, xmin, ymax, xmax]")
            if any(not 0 <= v <= COORD_MAX for v in self.box):
                raise ValueError("box values must be 0 to 1000")
        if self.kind == "arrow" and (self.start is None or self.end is None):
            raise ValueError("an arrow needs start and end")
        return self


Verdict = Literal["ok", "mistake", "step_done", "unsure"]


class CheckVerdict(BaseModel):
    """What Gemini fills in for one frame check."""

    verdict: Verdict
    message: str
    seek_sec: float | None = Field(default=None, ge=0)
    annotations: list[Annotation] = Field(default_factory=list)


class CheckResult(CheckVerdict):
    """What /api/check returns: the verdict plus the measured latency."""

    latency_ms: int = Field(ge=0)


class AskAnswer(BaseModel):
    """What /api/ask returns when the learner asks a question about their work."""

    answer: str = Field(min_length=1)
    seek_sec: float | None = Field(default=None, ge=0)


class ErrorBody(BaseModel):
    """The JSON body of every error response."""

    error: Literal["not_youtube", "unknown_video", "bad_input", "gemini_failed", "timeout"]
    message: str
