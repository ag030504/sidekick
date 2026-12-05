"""Pure unit tests for eval/run_eval.py metrics, sampling, CSV loading and summary formatting."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import pytest

EVAL_DIR = Path(__file__).resolve().parent
if str(EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(EVAL_DIR))

from run_eval import (  # noqa: E402
    ActualVerdict,
    EvalRecord,
    ExpectedVerdict,
    compute_config_metrics,
    compute_sample_timestamps,
    format_summary_markdown,
    load_answer_sheet,
    percentile,
    summarize_by_config,
    write_results_csv,
)


def _record(
    config: str,
    expected: ExpectedVerdict,
    verdict: ActualVerdict,
    latency_ms: int,
    clip_file: str = "clip.mp4",
) -> EvalRecord:
    return EvalRecord(
        config=config,
        clip_file=clip_file,
        video_id="O6IE5-T_oZg",
        step=2,
        expected=expected,
        verdict=verdict,
        latency_ms=latency_ms,
    )


def test_percentile_handles_empty_single_and_interpolated_values() -> None:
    assert percentile([], 50.0) is None
    assert percentile([420], 50.0) == 420.0
    assert percentile([420], 90.0) == 420.0
    assert percentile([100, 300, 200], 50.0) == 200.0
    assert percentile([100, 200, 300, 400], 50.0) == 250.0
    assert percentile([100, 200, 300, 400, 500, 600, 700, 800, 900, 1000], 90.0) == pytest.approx(910.0)

    with pytest.raises(ValueError):
        percentile([100], 101.0)


def test_compute_config_metrics_separates_catches_false_alarms_and_unsure() -> None:
    records = [
        _record("sidekick", "mistake", "mistake", 400, "m1.mp4"),
        _record("sidekick", "mistake", "mistake", 500, "m2.mp4"),
        _record("sidekick", "mistake", "unsure", 600, "m3.mp4"),
        _record("sidekick", "ok", "ok", 300, "ok1.mp4"),
        _record("sidekick", "step_done", "mistake", 900, "ok2.mp4"),
        # Records from another config must be ignored.
        _record("baseline", "mistake", "ok", 100, "m1.mp4"),
    ]

    metrics = compute_config_metrics("sidekick", records)

    assert metrics.config == "sidekick"
    assert metrics.total_clips == 5
    assert metrics.mistakes_caught == 2
    assert metrics.mistakes_total == 3
    assert metrics.false_alarms == 1
    assert metrics.correct_total == 2
    assert metrics.unsure_count == 1
    assert metrics.median_latency_ms == 500.0
    assert metrics.p90_latency_ms == pytest.approx(780.0)


def test_compute_config_metrics_on_empty_records() -> None:
    metrics = compute_config_metrics("sidekick", [])
    assert metrics.total_clips == 0
    assert metrics.mistakes_caught == 0
    assert metrics.mistakes_total == 0
    assert metrics.false_alarms == 0
    assert metrics.correct_total == 0
    assert metrics.unsure_count == 0
    assert metrics.median_latency_ms is None
    assert metrics.p90_latency_ms is None


def test_summarize_and_format_markdown_table() -> None:
    records = [
        _record("sidekick", "mistake", "mistake", 420),
        _record("sidekick", "ok", "ok", 380),
        _record("baseline", "mistake", "ok", 450),
        _record("baseline", "ok", "mistake", 550),
    ]

    summary = summarize_by_config(records, ["sidekick", "baseline"])
    markdown = format_summary_markdown(summary)

    lines = markdown.splitlines()
    assert lines[0] == (
        "| Config | Mistakes caught | False alarms | Unsure | Median latency (ms) | p90 latency (ms) |"
    )
    assert "| sidekick | 1 / 1 (100%) | 0 / 1 (0%) | 0 | 400 | 416 |" in markdown
    assert "| baseline | 0 / 1 (0%) | 1 / 1 (100%) | 0 | 500 | 540 |" in markdown


def test_format_markdown_handles_zero_totals() -> None:
    markdown = format_summary_markdown([compute_config_metrics("sidekick", [])])
    assert "| sidekick | 0 / 0 (n/a) | 0 / 0 (n/a) | 0 | n/a | n/a |" in markdown


def test_compute_sample_timestamps_for_mistake_clip_end_and_short_clip() -> None:
    assert compute_sample_timestamps(10.0, 5.0) == [3.5, 4.0, 4.5, 5.0]
    assert compute_sample_timestamps(4.0, None) == [2.5, 3.0, 3.5, 4.0]
    assert compute_sample_timestamps(1.0, None) == [0.0, 0.0, 0.5, 1.0]
    assert compute_sample_timestamps(3.0, 8.0) == [1.5, 2.0, 2.5, 3.0]


def test_load_answer_sheet_parses_and_validates(tmp_path: Path) -> None:
    csv_path = tmp_path / "answers.csv"
    csv_path.write_text(
        "clip_file,video_id,step,expected,mistake_second,notes\n"
        "clip1.mp4,O6IE5-T_oZg,2,mistake,4.5,missing hook\n"
        "clip2.mp4,O6IE5-T_oZg,2,step_done,,clean stroke\n",
        encoding="utf-8",
    )

    cases = load_answer_sheet(csv_path)
    assert len(cases) == 2
    assert cases[0].mistake_second == 4.5
    assert cases[0].expected == "mistake"
    assert cases[1].mistake_second is None
    assert cases[1].expected == "step_done"


def test_load_answer_sheet_rejects_invalid_expected(tmp_path: Path) -> None:
    csv_path = tmp_path / "answers.csv"
    csv_path.write_text(
        "clip_file,video_id,step,expected,mistake_second,notes\n"
        "clip1.mp4,O6IE5-T_oZg,2,unsure,,invalid label\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="expected"):
        load_answer_sheet(csv_path)


def test_write_results_csv_writes_all_rows(tmp_path: Path) -> None:
    out = tmp_path / "results" / "results-test.csv"
    write_results_csv([_record("sidekick", "mistake", "mistake", 412, "m1.mp4")], out)

    with out.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))

    assert len(rows) == 1
    assert rows[0]["config"] == "sidekick"
    assert rows[0]["clip_file"] == "m1.mp4"
    assert rows[0]["verdict"] == "mistake"
    assert rows[0]["latency_ms"] == "412"
    assert rows[0]["seek_sec"] == ""
