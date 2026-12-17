"""Phase 5: series profile, pedagogy settings, piggyback blocks, enrichment, fact check
and objective coverage. Everything runs through the fakes; no network, no model."""

from __future__ import annotations

import json
from typing import Any

import pytest

from tests.fakes import FakeLlmProvider
from tests.test_text_pipeline import course, make
from vid2book import asr
from vid2book.config.settings import enabled_aids, forced_aids, resolve_settings
from vid2book.document import split_front_matter
from vid2book.document.blocks import Docs, parse_block
from vid2book.document.compose import fence, insert_blocks, rewrite_blocks
from vid2book.document.format import check_section, coverage_problems
from vid2book.errors import ConfigError
from vid2book.schemas import LearningReport, SeriesProfile
from vid2book.workspace import Project, Workspace
from vid2book.workspace.io import read_json


@pytest.fixture(autouse=True)
def no_ffmpeg(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(asr, "find_executable", lambda name: None)


# --- settings ---------------------------------------------------------------------------
def test_pedagogy_sets_the_aids_and_switches_override_it() -> None:
    assert enabled_aids(resolve_settings({})) == frozenset()
    standard = resolve_settings({"pedagogy": "standard"})
    assert enabled_aids(standard) == {"diagram", "compare", "stepper", "exercise"}
    full = resolve_settings({"pedagogy": "full", "aids": {"focus": False}})
    assert "pretest" in enabled_aids(full) and "focus" not in enabled_aids(full)
    lean = resolve_settings({"aids": {"diagram": True}})
    assert enabled_aids(lean) == {"diagram"} and forced_aids(lean) == {"diagram"}
    assert resolve_settings({}).fact_check == "verify"
    with pytest.raises(ConfigError):
        resolve_settings({"fact_check": "sometimes"})


# --- composing a section ----------------------------------------------------------------
DRAFT = """# Title

:::prerequisites
- Earlier
:::

```{objectives}
items: [Do one thing]
```

Intro text.

## First

First text.

## Second

Second text.

```{quiz}
questions:
  - {type: open, prompt: "Why?", answer: Because., objective: 1}
```

```{summary}
points: [Kept.]
```
"""


def test_blocks_go_under_their_heading_and_above_the_section_end() -> None:
    body, missing = insert_blocks(
        DRAFT,
        [("First", "TABLE"), ("Second", "EXERCISE"), ("Title", "WHOLE"), ("Nowhere", "LOST")],
        at_start=["PRETEST"],
    )
    assert missing == ["Nowhere"]
    lines = [line for line in body.splitlines() if line.strip()]
    order = [
        line
        for line in lines
        if line in ("PRETEST", "TABLE", "EXERCISE", "WHOLE", "Intro text.", "```{quiz}")
        or line.startswith(("## ", "items:"))
    ]
    assert order == [
        "items: [Do one thing]",
        "PRETEST",
        "Intro text.",
        "WHOLE",
        "## First",
        "TABLE",
        "## Second",
        "EXERCISE",
        "```{quiz}",
    ]
    assert "LOST" not in body and "\n\n\n" not in body


def test_fence_survives_code_and_blocks_can_be_replaced() -> None:
    text = fence("exercise", {"task": "Run it.", "solution": "```py\nx = 1\n```"})
    assert text.startswith("````{exercise}") and text.endswith("````")
    block, problems = parse_block("exercise", text.split("\n", 1)[1].rsplit("\n", 1)[0])
    assert block is not None and problems == []
    body = rewrite_blocks(DRAFT, "summary", lambda raw: None)
    assert "{summary}" not in body and "{quiz}" in body
    body = rewrite_blocks(DRAFT, "quiz", lambda raw: "REPLACED")
    assert "REPLACED" in body and "Why?" not in body


# --- objective coverage -----------------------------------------------------------------
def _blocks(*texts: tuple[str, str]) -> list[Any]:
    return [parse_block(kind, text)[0] for kind, text in texts]


def test_every_objective_is_tested_by_a_question() -> None:
    objectives = ("objectives", "items: [One, Two]")
    covered = ("quiz", "questions:\n  - {type: open, prompt: P, answer: A, objective: 1}")
    assert "Objective(s) 2 are not tested" in coverage_problems(_blocks(objectives, covered))[0]
    both = (
        "quiz",
        "questions:\n  - {type: open, prompt: P, answer: A, objective: 1}\n"
        "  - {type: open, prompt: Q, answer: B, objective: 2}",
    )
    assert coverage_problems(_blocks(objectives, both)) == []
    pretest = (
        "quiz",
        "pretest: true\nquestions:\n  - {type: open, prompt: P, answer: A, objective: 2}",
    )
    assert coverage_problems(_blocks(objectives, covered, pretest)) != []
    beyond = ("quiz", "questions:\n  - {type: open, prompt: P, answer: A, objective: 3}")
    assert any("only 2" in p for p in coverage_problems(_blocks(objectives, both, beyond)))
    assert coverage_problems(_blocks(covered)) == []


def test_the_writer_may_use_the_piggyback_blocks() -> None:
    body = DRAFT.replace(":::prerequisites\n- Earlier\n:::\n", "")
    assert check_section(body, allowed_refs=()) == []
    diagram = body + "\n```{diagram}\ntype: flow\nnodes: [{id: a, label: A}]\n```\n"
    assert "Block `{diagram}` is not available" in check_section(diagram, allowed_refs=())[0]


def test_named_documents_need_a_web_link_and_a_reference() -> None:
    block, problems = parse_block("docs", "items: [{name: Spec, url: 'javascript:alert(1)'}]")
    assert isinstance(block, Docs)
    assert any("http(s)" in p for p in problems) and any("refs" in p for p in problems)


# --- end to end -------------------------------------------------------------------------
def _section(project: Project, section_id: str = "01-basics") -> str:
    _meta, body = split_front_matter(
        project.section_path("en", section_id).read_text(encoding="utf-8")
    )
    return body


def _report(project: Project) -> LearningReport:
    return read_json(project.reports_dir / "learning.json", LearningReport)


def test_profile_is_made_once_and_lean_makes_no_enrichment_call(workspace: Workspace) -> None:
    pipeline, provider = make(workspace)
    project = pipeline.build(course()).project
    profile = project.load_profile()
    assert profile is not None and profile.content_type == "coding_tutorial"
    assert provider.kinds().count("WireProfile") == 1
    assert "WireEnrichment" not in provider.kinds() and "WireVerdict" not in provider.kinds()
    assert project.draft_path("en", "01-basics").is_file()
    # The writer is told about the series profile.
    write = next(request for request in provider.requests if request.schema is None)
    assert "<profile>\nContent type: coding_tutorial" in write.user
    calls = len(provider.requests)
    pipeline.build(course())
    assert len(provider.requests) == calls


def test_an_edited_profile_is_kept(workspace: Workspace) -> None:
    pipeline, provider = make(workspace)
    project = pipeline.build(course()).project
    data = json.loads(project.profile_path.read_text(encoding="utf-8"))
    data["subject"] = "My own words."
    data["digest"] = "changed-input"
    project.profile_path.write_text(json.dumps(data), encoding="utf-8")
    pipeline.build(course())
    kept = project.load_profile()
    assert kept is not None and kept.subject == "My own words." and kept.edited
    assert provider.kinds().count("WireProfile") == 1


def test_standard_pedagogy_adds_aids_under_their_headings(workspace: Workspace) -> None:
    pipeline, provider = make(workspace, pedagogy="standard")
    project = pipeline.build(course()).project
    assert provider.kinds().count("WireEnrichment") == 2
    enrich = next(
        r for r in provider.requests if r.schema and r.schema.__name__ == "WireEnrichment"
    )
    assert "Allowed aids: `diagram`, `compare`, `stepper`, `exercise`." in enrich.system
    body = _section(project)
    assert body.index("What the units say") < body.index("```{compare}")
    assert "```{exercise}" in body and "because: The videos give no practice." in body
    assert "pretest" not in body
    report = _report(project)
    assert report.sections[0].aids == {"compare": 1, "exercise": 1}
    # Reused on the next run; switching back to lean removes the aids without a call.
    calls = len(provider.requests)
    pipeline.build(course())
    assert len(provider.requests) == calls
    lean, again = make(workspace, provider, pedagogy="lean")
    lean.build(course())
    # Only the changed sections are validated again.
    assert again.kinds()[calls:] == ["WireReview"] * 2
    assert "{compare}" not in _section(project) and "{exercise}" not in _section(project)


def test_full_pedagogy_adds_a_pretest_a_deep_layer_and_a_focus_report(
    workspace: Workspace,
) -> None:
    pipeline, _provider = make(workspace, pedagogy="full")
    project = pipeline.build(course()).project
    body = _section(project)
    assert body.index("pretest: true") < body.index("What the units say")
    assert ":::supplement Under the hood" in body
    focus = _report(project).sections[0].focus
    assert [item.problem for item in focus] == ["repeats"]
    assert "Said before." not in body


def test_the_profile_narrows_the_aids_unless_the_user_forces_one(workspace: Workspace) -> None:
    provider = FakeLlmProvider(profile_aids=("compare",))
    pipeline, _ = make(workspace, provider, pedagogy="standard", aids={"exercise": True})
    project = pipeline.build(course()).project
    enrich = next(
        r for r in provider.requests if r.schema and r.schema.__name__ == "WireEnrichment"
    )
    assert "Allowed aids: `compare`, `exercise`." in enrich.system
    assert set(_report(project).aids) == {"compare", "exercise", "focus"} - {"focus"}


def test_an_aid_without_a_reason_is_left_out_and_reported(workspace: Workspace) -> None:
    provider = FakeLlmProvider(unreasoned=True)
    pipeline, _ = make(workspace, provider, pedagogy="standard", llm={"schema_retries": 1})
    project = pipeline.build(course()).project
    assert "{exercise}" not in _section(project)
    dropped = _report(project).sections[0].dropped
    assert len(dropped) == 1 and dropped[0].startswith("exercise: ")


FLAGS = """

```{{correction}}
type: outdated
claim: Old way. CONFIRM
correct: New way.
confidence: high
verified: false
refs: [{ref}]
```

```{{correction}}
type: error
claim: Not really wrong.
correct: Same thing.
refs: [{ref}]
```
"""


def flagging(title: str, refs: list[str]) -> str:
    cited = " ".join(f"{{t}}`{ref}`" for ref in refs)
    return f"# {title}\n\nWhat the units say. {cited}\n" + FLAGS.format(ref=refs[0])


@pytest.mark.parametrize(
    ("mode", "kept", "verdicts"),
    [("off", 0, 0), ("flag", 2, 0), ("verify", 1, 4), ("audit", 2, 4)],
)
def test_fact_check_modes(workspace: Workspace, mode: str, kept: int, verdicts: int) -> None:
    provider = FakeLlmProvider(section=flagging)
    pipeline, _ = make(workspace, provider, fact_check=mode)
    project = pipeline.build(course()).project
    body = _section(project)
    assert body.count("```{correction}") == kept
    assert provider.kinds().count("WireVerdict") == verdicts
    if mode == "flag":
        assert body.count("verified: false") == 2
    if mode in ("verify", "audit"):
        assert "Y is current." in body and "verified: false" not in body
        assert "Not really wrong." not in body
        section = _report(project).sections[0]
        assert (section.flags, section.confirmed, section.rejected) == (2, 1, 1)
    if mode == "audit":
        assert "Something risky." in body and provider.kinds().count("WireAudit") == 2


def test_a_hand_edited_section_survives_an_unchanged_rebuild(workspace: Workspace) -> None:
    pipeline, _ = make(workspace)
    project = pipeline.build(course()).project
    path = project.section_path("en", "01-basics")
    path.write_text(path.read_text(encoding="utf-8") + "\nMy note.\n", encoding="utf-8")
    pipeline.build(course())
    assert "My note." in path.read_text(encoding="utf-8")


def test_an_untested_objective_sends_the_section_back(workspace: Workspace) -> None:
    def untested(title: str, refs: list[str]) -> str:
        cited = " ".join(f"{{t}}`{ref}`" for ref in refs)
        return f"# {title}\n\n```{{objectives}}\nitems: [Know it]\n```\n\nText. {cited}\n"

    provider = FakeLlmProvider(section=untested)
    pipeline, _ = make(workspace, provider, llm={"schema_retries": 1})
    result = pipeline.build(course())
    assert result.write is not None and result.write.with_problems
    writes = [r for r in provider.requests if r.schema is None and "<problems>" not in r.user]
    assert len(writes) == 4
    retries = [r for r in writes if "<previous_answer>" in r.user]
    assert len(retries) == 2 and "not tested by any question" in retries[0].user
    # Validation tries one rewrite, which does not help, and publishes with a warning.
    assert result.validate is not None and result.validate.failed == 2


def test_named_documents_reach_the_references_page(workspace: Workspace) -> None:
    def naming(title: str, refs: list[str]) -> str:
        cited = " ".join(f"{{t}}`{ref}`" for ref in refs)
        docs = (
            "```{docs}\nitems:\n  - {name: The manual, url: 'https://docs.test/manual'}\n"
            f"refs: [{refs[0]}]\n```\n"
        )
        return f"# {title}\n\nText. {cited}\n\n{docs}"

    pipeline, _ = make(workspace, FakeLlmProvider(section=naming))
    project = pipeline.build(course()).project
    site = (project.root / "out" / "site" / "en" / "index.html").read_text(encoding="utf-8")
    # Two sections name it; each entry shows the link as href and as text.
    assert site.count("https://docs.test/manual") == 4
    assert "Documentation named in the videos" in site and "Not verified" in site
    md = (project.root / "out" / "md" / "en" / "references.md").read_text(encoding="utf-8")
    assert "<https://docs.test/manual> (Not verified)" in md
    chapter = (project.root / "out" / "md" / "en" / "01-basics.md").read_text(encoding="utf-8")
    assert "docs.test" not in chapter


def test_profile_file_round_trips() -> None:
    profile = SeriesProfile.model_validate(
        {
            "language": "en",
            "content_type": "talk",
            "audience": "a",
            "subject": "b",
            "digest": "d",
            "generated_at": "2026-11-16T00:00:00Z",
        }
    )
    assert not profile.edited
    profile.content_digest = profile.editable_digest()
    profile.notes = "changed"
    assert profile.edited
