"""Stage 9: gap analysis and the supplement boxes that fill gaps (phase 8)."""

from __future__ import annotations

import pytest

from tests.fakes import FakeLlmProvider
from tests.test_text_pipeline import course, make
from vid2book import asr
from vid2book.pipeline.gaps import WireGap, WireGaps, check_gaps, gap_boxes, gaps_block
from vid2book.schemas import Gap, OutlineSection, OutlineSubsection
from vid2book.workspace import Project, Workspace


@pytest.fixture(autouse=True)
def no_ffmpeg(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(asr, "find_executable", lambda name: None)


def sections(project: Project) -> list[str]:
    outline = project.load_outline()
    assert outline is not None
    return [
        project.section_path("en", item.id).read_text(encoding="utf-8") for item in outline.sections
    ]


def writer_prompts(provider: FakeLlmProvider) -> list[str]:
    return [request.user for request in provider.requests if request.schema is None]


def test_light_fills_high_gaps_and_passes_outdated_ones_to_the_writer(
    workspace: Workspace,
) -> None:
    pipeline, provider = make(workspace)
    result = pipeline.build(course())
    project = result.project

    gaps = project.load_gaps("en")
    assert gaps is not None and gaps.gap_filling == "light"
    first = gaps.sections[0].gaps
    assert [(gap.id, gap.kind, gap.filled) for gap in first] == [
        ("g1", "prerequisite", True),
        ("g2", "quick_concept", False),
        ("g3", "outdated", False),
    ]
    assert first[1].title == "" and first[1].body == ""
    assert result.gaps is not None
    assert result.gaps.found == 6 and result.gaps.filled == 2
    assert result.gaps.by_kind == {"outdated": 2, "prerequisite": 2, "quick_concept": 2}

    for body in sections(project):
        assert ":::supplement Tensors in short\nA tensor is an array" in body
        assert ":::supplement Order" not in body
    prompt = writer_prompts(provider)[0]
    gaps_part = prompt[prompt.index("<gaps>") :]
    assert "g1, prerequisite" in gaps_part and "A box titled 'Tensors in short'" in gaps_part
    assert "g3, outdated" in gaps_part and "g2" not in gaps_part


def test_thorough_also_fills_medium_gaps(workspace: Workspace) -> None:
    pipeline, _provider = make(workspace, gap_filling="thorough")
    project = pipeline.build(course()).project
    for body in sections(project):
        assert ":::supplement Tensors in short" in body
        assert ":::supplement Order" in body


def test_none_skips_the_stage(workspace: Workspace) -> None:
    pipeline, provider = make(workspace, gap_filling="none")
    project = pipeline.build(course()).project
    assert "WireGaps" not in provider.kinds()
    assert project.load_gaps("en") is None
    assert all(":::supplement" not in body for body in sections(project))
    assert "No gaps." in writer_prompts(provider)[0]


def test_gaps_are_reused_and_rerun_on_request(workspace: Workspace) -> None:
    pipeline, provider = make(workspace)
    project = pipeline.build(course()).project
    calls = len(provider.requests)

    pipeline.build(course())
    assert provider.kinds()[calls:] == []

    # A forced run analyzes every section again; the answer cache serves the same prompts.
    result = pipeline.run_stage(project, "gaps")
    assert result.detail["analyzed"] == 2 and result.detail["filled"] == 2


def test_enrichment_is_told_about_filled_gaps_only(workspace: Workspace) -> None:
    pipeline, provider = make(workspace, pedagogy="standard")
    pipeline.build(course())
    enrich = next(
        r.user for r in provider.requests if r.schema and r.schema.__name__ == "WireEnrichment"
    )
    gaps_part = enrich[enrich.index("<gaps>") :]
    assert "g1, prerequisite" in gaps_part and "outdated" not in gaps_part


# --- the checks -------------------------------------------------------------------------
SECTION = OutlineSection(
    id="basics",
    title="Basics",
    summary="",
    subsections=[OutlineSubsection(title="Shapes")],
)
REFS = frozenset({"yt:abc@10"})


def wire(**fields: object) -> WireGap:
    data: dict[str, object] = {
        "kind": "quick_concept",
        "severity": "high",
        "heading": "Shapes",
        "question": "Why?",
        "refs": ["yt:abc@10"],
        "title": "Why",
        "body": "Because.\n\n```python\n# a comment, not a heading\nx = 1\n```",
    }
    return WireGap.model_validate(data | fields)


def test_a_good_gap_passes() -> None:
    assert check_gaps(WireGaps(gaps=[wire()]), SECTION, REFS, ("high",)) == []
    # A medium gap is not filled under `light`, so it needs no box.
    medium = wire(severity="medium", title="", body="")
    assert check_gaps(WireGaps(gaps=[medium]), SECTION, REFS, ("high",)) == []


@pytest.mark.parametrize(
    ("fields", "problem"),
    [
        ({"heading": "Elsewhere"}, "neither the section title"),
        ({"refs": ["yt:zzz@1"]}, "is not the `ref` of a unit"),
        ({"body": ""}, "needs the `title` and `body`"),
        ({"body": "## Heading\ntext"}, "no headings"),
        ({"body": ":::pitfall x\ny\n:::"}, "no `:::` blocks"),
        ({"body": "See {t}`yt:abc@10`."}, "no timestamp references"),
        ({"question": " "}, "`question` is empty"),
    ],
)
def test_bad_gaps_are_rejected(fields: dict[str, object], problem: str) -> None:
    problems = check_gaps(WireGaps(gaps=[wire(**fields)]), SECTION, REFS, ("high",))
    assert any(problem in item for item in problems), problems


def test_at_most_five_gaps() -> None:
    problems = check_gaps(WireGaps(gaps=[wire()] * 6), SECTION, REFS, ("high",))
    assert any("at most 5" in item for item in problems)


def test_boxes_and_prompt_block() -> None:
    gaps = [
        Gap(
            id="g1",
            kind="prerequisite",
            severity="high",
            heading="Basics",
            question="Q?",
            title="Box",
            body="Text.",
        ),
        Gap(
            id="g2",
            kind="outdated",
            severity="medium",
            heading="Shapes",
            question="Old?",
            refs=["yt:abc@10"],
        ),
    ]
    assert gap_boxes(gaps) == [("Basics", ":::supplement Box\nText.\n:::")]
    assert "g2, outdated" in gaps_block(gaps, outdated=True)
    assert "g2" not in gaps_block(gaps, outdated=False)
    assert gaps_block([], outdated=True) == "<gaps>\nNo gaps.\n</gaps>"
