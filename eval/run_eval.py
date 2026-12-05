"""Evaluate Sidekick vs baseline on recorded clips using the backend's check_frames()."""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

if TYPE_CHECKING:
    from app.models import CheckResult, StepScript

EVAL_DIR = Path(__file__).resolve().parent
REPO_DIR = EVAL_DIR.parent
BACKEND_DIR = REPO_DIR / "backend"

DEFAULT_ANSWERS_CSV = EVAL_DIR / "answers.csv"
DEFAULT_CLIPS_DIR = EVAL_DIR / "clips"
DEFAULT_RESULTS_DIR = EVAL_DIR / "results"

FRAMES_PER_CLIP = 4
SAMPLE_FPS = 2.0
MAX_FRAME_SIDE_PX = 768
JPEG_QUALITY = 85

ExpectedVerdict = Literal["ok", "mistake", "step_done"]
ActualVerdict = Literal["ok", "mistake", "step_done", "unsure"]
VALID_EXPECTED_VERDICTS: frozenset[str] = frozenset({"ok", "mistake", "step_done"})

EVAL_CONFIGS: tuple[tuple[str, str], ...] = (
    ("sidekick", "check"),
    ("baseline", "check_baseline"),
)

RESULTS_CSV_COLUMNS = (
    "config",
    "clip_file",
    "video_id",
    "step",
    "expected",
    "verdict",
    "latency_ms",
    "seek_sec",
    "annotations_count",
    "message",
    "notes",
)


@dataclass(frozen=True)
class ClipCase:
    """One labeled evaluation clip from eval/answers.csv."""

    clip_file: str
    video_id: str
    step: int
    expected: ExpectedVerdict
    mistake_second: float | None
    notes: str


@dataclass(frozen=True)
class EvalRecord:
    """One model evaluation outcome for a clip and config."""

    config: str
    clip_file: str
    video_id: str
    step: int
    expected: ExpectedVerdict
    verdict: ActualVerdict
    latency_ms: int
    message: str = ""
    seek_sec: float | None = None
    annotations_count: int = 0
    notes: str = ""


@dataclass(frozen=True)
class ConfigMetrics:
    """Aggregated evaluation metrics for a single config."""

    config: str
    total_clips: int
    mistakes_caught: int
    mistakes_total: int
    false_alarms: int
    correct_total: int
    unsure_count: int
    median_latency_ms: float | None
    p90_latency_ms: float | None


def load_answer_sheet(csv_path: Path) -> list[ClipCase]:
    """Read and validate eval/answers.csv into a list of ClipCase rows."""
    cases: list[ClipCase] = []
    with csv_path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row_num, row in enumerate(reader, start=2):
            clip_file = (row.get("clip_file") or "").strip()
            video_id = (row.get("video_id") or "").strip()
            expected_raw = (row.get("expected") or "").strip()
            if not clip_file or not video_id:
                raise ValueError(f"Row {row_num}: clip_file and video_id are required")
            if expected_raw not in VALID_EXPECTED_VERDICTS:
                raise ValueError(
                    f"Row {row_num}: expected must be one of {sorted(VALID_EXPECTED_VERDICTS)}, "
                    f"got '{expected_raw}'"
                )
            step = int((row.get("step") or "").strip())
            if step < 1:
                raise ValueError(f"Row {row_num}: step must be >= 1, got {step}")

            mistake_raw = (row.get("mistake_second") or "").strip()
            mistake_second = float(mistake_raw) if mistake_raw else None
            if mistake_second is not None and mistake_second < 0:
                raise ValueError(f"Row {row_num}: mistake_second must be >= 0")

            cases.append(
                ClipCase(
                    clip_file=clip_file,
                    video_id=video_id,
                    step=step,
                    expected=cast(ExpectedVerdict, expected_raw),
                    mistake_second=mistake_second,
                    notes=(row.get("notes") or "").strip(),
                )
            )
    return cases


def compute_sample_timestamps(
    duration_sec: float,
    mistake_second: float | None,
    count: int = FRAMES_PER_CLIP,
    fps: float = SAMPLE_FPS,
) -> list[float]:
    """Return oldest-first timestamps (seconds) for count frames ending at mistake_second or clip end."""
    if duration_sec < 0:
        raise ValueError("duration_sec must be non-negative")
    if count < 1:
        raise ValueError("count must be >= 1")
    if fps <= 0:
        raise ValueError("fps must be > 0")

    end_sec = duration_sec if mistake_second is None else min(max(mistake_second, 0.0), duration_sec)
    interval = 1.0 / fps
    return [max(0.0, end_sec - (count - 1 - idx) * interval) for idx in range(count)]


def extract_frames(
    clip_path: Path,
    mistake_second: float | None,
    count: int = FRAMES_PER_CLIP,
    fps: float = SAMPLE_FPS,
    max_side_px: int = MAX_FRAME_SIDE_PX,
) -> list[bytes]:
    """Extract JPEG-encoded frames matching the frontend's 4-frame, 2 FPS, 768 px format."""
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError(
            "opencv-python-headless is required to extract clip frames. "
            "Install it with: pip install -r eval/requirements.txt"
        ) from exc

    if not clip_path.is_file():
        raise FileNotFoundError(f"Clip not found: {clip_path}")

    capture = cv2.VideoCapture(str(clip_path))
    if not capture.isOpened():
        raise ValueError(f"Could not open video clip: {clip_path}")

    try:
        video_fps = float(capture.get(cv2.CAP_PROP_FPS))
        frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if video_fps <= 0 or frame_count <= 0:
            raise ValueError(
                f"Clip has invalid FPS ({video_fps}) or frame count ({frame_count}): {clip_path}"
            )

        duration_sec = (frame_count - 1) / video_fps
        timestamps = compute_sample_timestamps(duration_sec, mistake_second, count=count, fps=fps)

        frames: list[bytes] = []
        for ts in timestamps:
            frame_idx = min(max(int(round(ts * video_fps)), 0), frame_count - 1)
            capture.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
            ok, frame = capture.read()
            if not ok or frame is None:
                raise RuntimeError(f"Failed to read frame {frame_idx} from {clip_path}")

            height, width = frame.shape[:2]
            longest = max(height, width)
            if longest > max_side_px:
                scale = max_side_px / longest
                new_width = max(1, round(width * scale))
                new_height = max(1, round(height * scale))
                frame = cv2.resize(frame, (new_width, new_height), interpolation=cv2.INTER_AREA)

            encoded_ok, buffer = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
            if not encoded_ok:
                raise RuntimeError(f"Failed to JPEG-encode frame {frame_idx} from {clip_path}")
            frames.append(buffer.tobytes())
        return frames
    finally:
        capture.release()


def percentile(values: Sequence[int | float], pct: float) -> float | None:
    """Compute a linear-interpolated percentile (0 to 100), returning None for an empty sequence."""
    if not 0.0 <= pct <= 100.0:
        raise ValueError(f"pct must be between 0 and 100, got {pct}")
    if not values:
        return None
    ordered = sorted(float(v) for v in values)
    pos = (len(ordered) - 1) * (pct / 100.0)
    low = math.floor(pos)
    high = math.ceil(pos)
    if low == high:
        return ordered[low]
    return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)


def compute_config_metrics(config: str, records: Sequence[EvalRecord]) -> ConfigMetrics:
    """Compute catch rate, false alarms, unsure count, and latency stats for one config."""
    matching = [record for record in records if record.config == config]
    mistake_cases = [record for record in matching if record.expected == "mistake"]
    correct_cases = [record for record in matching if record.expected != "mistake"]

    mistakes_caught = sum(1 for record in mistake_cases if record.verdict == "mistake")
    false_alarms = sum(1 for record in correct_cases if record.verdict == "mistake")
    unsure_count = sum(1 for record in matching if record.verdict == "unsure")
    latencies = [record.latency_ms for record in matching]

    return ConfigMetrics(
        config=config,
        total_clips=len(matching),
        mistakes_caught=mistakes_caught,
        mistakes_total=len(mistake_cases),
        false_alarms=false_alarms,
        correct_total=len(correct_cases),
        unsure_count=unsure_count,
        median_latency_ms=percentile(latencies, 50.0),
        p90_latency_ms=percentile(latencies, 90.0),
    )


def summarize_by_config(
    records: Sequence[EvalRecord],
    configs: Sequence[str] | None = None,
) -> list[ConfigMetrics]:
    """Compute ConfigMetrics for each config in order."""
    if configs is None:
        seen: list[str] = []
        for record in records:
            if record.config not in seen:
                seen.append(record.config)
        target_configs: Sequence[str] = seen
    else:
        target_configs = configs
    return [compute_config_metrics(config, records) for config in target_configs]


def _format_ratio(count: int, total: int) -> str:
    if total == 0:
        return "0 / 0 (n/a)"
    pct = round(100.0 * count / total)
    return f"{count} / {total} ({pct}%)"


def _format_latency(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{round(value)}"


def format_summary_markdown(metrics_list: Sequence[ConfigMetrics]) -> str:
    """Render per-config evaluation metrics as a Markdown table."""
    lines = [
        "| Config | Mistakes caught | False alarms | Unsure | Median latency (ms) | p90 latency (ms) |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for item in metrics_list:
        lines.append(
            f"| {item.config} "
            f"| {_format_ratio(item.mistakes_caught, item.mistakes_total)} "
            f"| {_format_ratio(item.false_alarms, item.correct_total)} "
            f"| {item.unsure_count} "
            f"| {_format_latency(item.median_latency_ms)} "
            f"| {_format_latency(item.p90_latency_ms)} |"
        )
    return "\n".join(lines)


def write_results_csv(records: Sequence[EvalRecord], output_path: Path) -> None:
    """Write every per-clip, per-config verdict row to CSV."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=RESULTS_CSV_COLUMNS)
        writer.writeheader()
        for record in records:
            writer.writerow(
                {
                    "config": record.config,
                    "clip_file": record.clip_file,
                    "video_id": record.video_id,
                    "step": record.step,
                    "expected": record.expected,
                    "verdict": record.verdict,
                    "latency_ms": record.latency_ms,
                    "seek_sec": "" if record.seek_sec is None else record.seek_sec,
                    "annotations_count": record.annotations_count,
                    "message": record.message,
                    "notes": record.notes,
                }
            )


def _import_check_frames() -> Callable[[list[bytes], StepScript, int, str], CheckResult]:
    """Import Jonathan's backend check_frames() without creating or stubbing it."""
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))

    try:
        from app.gemini import check_frames

        return check_frames
    except ImportError:
        pass

    try:
        from app.routes.check import check_frames

        return check_frames
    except ImportError as exc:
        raise ImportError(
            "Could not import check_frames from backend app.gemini or app.routes.check. "
            "Pull Jonathan's B3 changes before running eval/run_eval.py."
        ) from exc


def run_eval(
    answers_csv: Path = DEFAULT_ANSWERS_CSV,
    clips_dir: Path = DEFAULT_CLIPS_DIR,
    results_dir: Path = DEFAULT_RESULTS_DIR,
) -> tuple[Path, Path, str]:
    """Run both sidekick and baseline configs across all clips in answers_csv and write results."""
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))

    from app import config as backend_config
    from app.script_store import ScriptStore

    check_frames = _import_check_frames()
    store = ScriptStore.load(backend_config.SCRIPTS_DIR)
    cases = load_answer_sheet(answers_csv)
    if not cases:
        raise ValueError(f"No clip rows found in {answers_csv}")

    records: list[EvalRecord] = []
    for case in cases:
        script = store.get(case.video_id)
        if script is None:
            raise KeyError(
                f"No step script loaded for video_id '{case.video_id}' (referenced by {case.clip_file})"
            )
        frames = extract_frames(clips_dir / case.clip_file, case.mistake_second)
        for config_name, prompt_name in EVAL_CONFIGS:
            result = check_frames(frames, script, case.step, prompt_name)
            records.append(
                EvalRecord(
                    config=config_name,
                    clip_file=case.clip_file,
                    video_id=case.video_id,
                    step=case.step,
                    expected=case.expected,
                    verdict=result.verdict,
                    latency_ms=result.latency_ms,
                    message=result.message,
                    seek_sec=result.seek_sec,
                    annotations_count=len(result.annotations),
                    notes=case.notes,
                )
            )

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    csv_path = results_dir / f"results-{timestamp}.csv"
    summary_path = results_dir / f"summary-{timestamp}.md"

    write_results_csv(records, csv_path)
    metrics = summarize_by_config(records, [name for name, _ in EVAL_CONFIGS])
    summary_md = format_summary_markdown(metrics)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(summary_md + "\n", encoding="utf-8")
    return csv_path, summary_path, summary_md


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate Sidekick vs baseline on recorded clips.")
    parser.add_argument("--answers", type=Path, default=DEFAULT_ANSWERS_CSV, help="Path to answers.csv")
    parser.add_argument("--clips-dir", type=Path, default=DEFAULT_CLIPS_DIR, help="Folder with clip files")
    parser.add_argument(
        "--results-dir", type=Path, default=DEFAULT_RESULTS_DIR, help="Folder for CSV and summary output"
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = _parse_args(argv)
    csv_path, summary_path, summary_md = run_eval(
        answers_csv=args.answers,
        clips_dir=args.clips_dir,
        results_dir=args.results_dir,
    )
    print(summary_md)
    print(f"\nWrote raw results to {csv_path}")
    print(f"Wrote summary table to {summary_path}")


if __name__ == "__main__":
    main()
