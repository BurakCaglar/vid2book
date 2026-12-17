"""The evaluation set (spec section 14).

The synthetic set runs in every test run: two fake videos, the fake provider, the full
pipeline, then the quality metrics and the judge's grades are compared with a stored
baseline. A metric may get better, never worse; after a deliberate change, rewrite the
baseline with ``VID2BOOK_UPDATE_SNAPSHOTS=1``.

The real set runs by hand and costs money:

    uv run pytest -m eval

It builds the videos listed in ``docs/evaluation/set.yaml`` with the Anthropic
provider, grades every section with the LLM judge and stores the metrics and grades in
``docs/evaluation/results/`` (no transcripts or other video data), so releases can be
compared. Afterwards, go through ``docs/evaluation/checklist.md`` by hand.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.conftest import SESSION_KEYS
from tests.fakes import FakeLlmProvider, fake_llm
from tests.test_text_pipeline import course, make
from vid2book import asr
from vid2book.llm import make_llm_client
from vid2book.pipeline import BuildRequest, Pipeline
from vid2book.pipeline.evaluate import (
    CRITERIA,
    WireJudgement,
    average,
    evaluation_record,
    judge_sections,
    judgement_problems,
    save_record,
)
from vid2book.schemas import EvaluationRecord, InputSpec
from vid2book.workspace import Workspace

ROOT = Path(__file__).resolve().parent.parent
BASELINE = Path(__file__).parent / "fixtures" / "evaluation" / "baseline.json"
REAL_SET = ROOT / "docs" / "evaluation" / "set.yaml"
RESULTS = ROOT / "docs" / "evaluation" / "results"
KEY_VARIABLE = "ANTHROPIC_API_KEY"

# Direction of each compared metric.
LOWER_IS_BETTER = (
    "failed",
    "units_left_out",
    "unlinked_ratio",
    "code_errors",
    "forbidden_patterns",
    "unjustified_additions",
)
HIGHER_IS_BETTER = ("passed", "focus_ratio", "code_success", "objective_coverage")


@pytest.fixture(autouse=True)
def no_ffmpeg(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(asr, "find_executable", lambda name: None)


def with_code(title: str, refs: list[str]) -> str:
    """A section with prose, a code block of each checked kind and learning blocks."""
    cited = " ".join(f"{{t}}`{ref}`" for ref in refs)
    return (
        f"# {title}\n\n```{{objectives}}\nitems: [Create a tensor]\n```\n\n"
        f"What the units say. {cited}\n\n"
        "```python\nimport torch\nx = torch.tensor([1, 2])\n```\n\n"
        '```json\n{"shape": [2]}\n```\n\n'
        "```{quiz}\nquestions:\n  - {type: open, prompt: 'How?', answer: With torch.tensor., "
        "objective: 1}\n```\n"
    )


def scores(record: EvaluationRecord) -> dict[str, Any]:
    values: dict[str, Any] = {
        name: getattr(record.metrics, name) for name in (*LOWER_IS_BETTER, *HIGHER_IS_BETTER)
    }
    for criterion in CRITERIA:
        values[f"judge_{criterion}"] = average(record.judgements, criterion)
    return values


def worse(name: str, value: Any, baseline: Any) -> bool:
    if baseline is None:
        return False
    if value is None:
        return True
    if name in LOWER_IS_BETTER:
        return bool(value > baseline)
    return bool(value < baseline)


def test_the_judge_grades_from_one_to_five() -> None:
    assert judgement_problems(WireJudgement(clarity=0, depth=3, accuracy=6, notes="")) == [
        "`clarity` must be a whole number from 1 to 5.",
        "`accuracy` must be a whole number from 1 to 5.",
    ]


def test_the_synthetic_set_meets_its_baseline(workspace: Workspace, tmp_path: Path) -> None:
    provider = FakeLlmProvider(section=with_code, contradict=True)
    pipeline, _ = make(workspace, provider, pedagogy="standard")
    result = pipeline.build(course())
    assert result.quality is not None
    llm = fake_llm(provider)(result.settings, result.project)
    judgements = judge_sections(result.project, llm, result.settings, result.language)
    assert [item.section for item in judgements] == ["01-basics", "02-going-further"]
    record = evaluation_record("synthetic", result.quality, judgements, llm)
    assert record.models == {"strong": "fake-large"} and "judge" in record.prompts
    path = save_record(record, tmp_path)
    assert EvaluationRecord.model_validate_json(path.read_text(encoding="utf-8")) == record

    current = scores(record)
    if os.environ.get("VID2BOOK_UPDATE_SNAPSHOTS"):
        BASELINE.parent.mkdir(parents=True, exist_ok=True)
        BASELINE.write_text(json.dumps(current, indent=2) + "\n", encoding="utf-8")
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert set(baseline) == set(current)
    regressions = {
        name: (current[name], baseline[name])
        for name in baseline
        if worse(name, current[name], baseline[name])
    }
    assert regressions == {}, f"metrics got worse (now, baseline): {regressions}"


@pytest.mark.eval
def test_the_real_set(workspace: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    if KEY_VARIABLE not in SESSION_KEYS:
        pytest.skip(f"Set {KEY_VARIABLE} to run the evaluation set.")
    monkeypatch.setenv(KEY_VARIABLE, SESSION_KEYS[KEY_VARIABLE])
    real_set = yaml.safe_load(REAL_SET.read_text(encoding="utf-8"))
    settings = {
        "transcript": {"asr_backend": "none"},
        "provider": {"name": "anthropic"},
        "outline_pause": False,
        **(real_set.get("settings") or {}),
    }
    pipeline = Pipeline(workspace, user_settings=settings)
    request = BuildRequest(
        inputs=[InputSpec(raw=url) for url in real_set["videos"]], name=real_set["name"]
    )
    result = pipeline.build(request)
    assert result.quality is not None
    llm = make_llm_client(result.settings, result.project.cache_dir)
    judgements = judge_sections(result.project, llm, result.settings, result.language)
    record = evaluation_record(real_set["name"], result.quality, judgements, llm)
    path = save_record(record, RESULTS)
    print(f"\nEvaluation stored in {path}")
