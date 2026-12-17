"""Phase 3: playlist synthesis.

Topics per video, concept-based merging across videos, the outline pause, the
glossary, the concept map and the `per-video` mode. No network, no model.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import typer

from tests.fakes import FakeLlmProvider, FakeSource, FakeVideo, _block, fake_llm, segments
from vid2book import asr
from vid2book.cli.review import CliOutlineReview
from vid2book.document import load_book
from vid2book.document.terms import concept_map_mermaid
from vid2book.errors import ConfigError, WorkspaceError
from vid2book.pipeline import BuildRequest, Pipeline
from vid2book.pipeline.runner import OutlineReview
from vid2book.schemas import InputSpec, Outline
from vid2book.sources import SourceRegistry
from vid2book.workspace import Project, Workspace


@pytest.fixture(autouse=True)
def no_ffmpeg(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(asr, "find_executable", lambda name: None)


def series(*extra: str) -> FakeSource:
    videos = {
        "one": FakeVideo(
            "Tensors, part 1",
            language="en",
            manual={
                "en": segments("a tensor is an array with a shape", "tensors live on a device")
            },
        ),
        "two": FakeVideo(
            "Tensors, part 2",
            language="en",
            manual={"en": segments("move a tensor to the GPU", "reshape a tensor with view")},
        ),
        "three": FakeVideo(
            "Autograd",
            language="en",
            manual={"en": segments("gradients are tracked", "call backward on the loss")},
        ),
    }
    order = ["one", "two", *extra]
    return FakeSource(videos, {"Series": order})


def make(
    workspace: Workspace,
    *,
    provider: FakeLlmProvider | None = None,
    source: FakeSource | None = None,
    review: OutlineReview | None = None,
    **settings: Any,
) -> tuple[Pipeline, FakeLlmProvider]:
    provider = provider or FakeLlmProvider()
    shared = source or series()
    pipeline = Pipeline(
        workspace,
        user_settings={"acquisition": {"sleep_seconds": 0}, **settings},
        registry_factory=lambda _settings: SourceRegistry([shared]),
        asr_factory=lambda _settings: None,
        llm_factory=fake_llm(provider),
        outline_review=review,
    )
    return pipeline, provider


def request(**options: Any) -> BuildRequest:
    return BuildRequest(inputs=[InputSpec(raw="fake://list/Series")], **options)


class MergingProvider(FakeLlmProvider):
    """Puts the last topic of video 1 and the first of video 2 into one subsection."""

    def _WireOutline(self, user: str, system: str) -> str:
        found = re.findall(r"^T(\d+) \(video (\d+),", _block("topics", user), re.M)
        by_video: dict[int, list[int]] = {}
        for number, video in found:
            by_video.setdefault(int(video), []).append(int(number))
        first, second = by_video[1], by_video[2]
        sections = [
            {
                "title": "What a tensor is",
                "summary": "Shape and storage.",
                "topics": first[:1],
                "subsections": [{"title": "Devices", "topics": [first[-1], second[0]]}],
                "prerequisites": [],
            },
            {
                "title": "Changing a tensor",
                "summary": "Reshaping.",
                "topics": [],
                "subsections": [{"title": "Views", "topics": second[1:]}],
                "prerequisites": [1],
            },
        ]
        return json.dumps({"title": "Tensors", "sections": sections})


# --- concept-based merging -----------------------------------------------------------


def test_a_subject_split_across_videos_meets_in_one_section(workspace: Workspace) -> None:
    pipeline, provider = make(workspace, provider=MergingProvider(), outline_pause=False)
    result = pipeline.build(request())
    project = result.project

    topics = project.load_topics()
    assert topics is not None and [v.video_id for v in topics.videos] == ["fake:one", "fake:two"]
    assert topics.videos[0].title == "About Tensors, part 1"
    assert result.outline.topics.topics == 4 and provider.kinds().count("WireTopics") == 2

    outline = project.load_outline()
    assert outline is not None and outline.mode == "book" and outline.approved
    devices = outline.sections[0].subsections[0]
    assert devices.units == ["fake-one-u002", "fake-two-u001"]
    # The writer saw units of both videos together and cites both.
    book = load_book(project, SourceRegistry([series()]), "en")
    assert book.sections[0].cited == ("fake:one", "fake:two")
    assert book.sections[0].video is None


def test_the_writer_is_told_how_to_handle_repeated_units(workspace: Workspace) -> None:
    pipeline, provider = make(workspace, outline_pause=False)
    pipeline.build(request(overrides={"languages": ["tr"]}))
    write = next(r for r in provider.requests if r.schema is None)
    assert "explain it once" in write.system
    # The glossary fixes the rendering of a term and says where it is introduced.
    assert "term: tensor; write as: tensör; introduced here" in _block("glossary", write.user)


# --- per-video mode ------------------------------------------------------------------


def test_per_video_mode_makes_one_page_per_video(workspace: Workspace) -> None:
    pipeline, _ = make(workspace, source=series("three"), outline_pause=False)
    result = pipeline.build(request(overrides={"mode": "per-video", "languages": ["en"]}))
    project = result.project
    outline = project.load_outline()
    assert outline is not None and outline.mode == "per-video"
    assert [s.video for s in outline.sections] == ["fake:one", "fake:two", "fake:three"]
    assert [s.title for s in outline.sections] == ["Video 1", "Video 2", "Video 3"]
    assert outline.sections[2].prerequisites == [outline.sections[1].id]
    for section in outline.sections:
        assert {unit.split("-u")[0] for unit in section.unit_ids()} == {
            "fake-" + (section.video or "").split(":")[1]
        }

    # The series-wide glossary and concept map exist in this mode too.
    assert project.load_glossary("en") is not None
    assert project.load_concept_map() is not None
    page = (project.out_dir("site", "en") / "index.html").read_text("utf-8")
    assert "Tensors, part 1" in page
    markdown = (project.out_dir("md", "en") / f"{outline.sections[0].id}.md").read_text("utf-8")
    assert "**Source video:** [Tensors, part 1]" in markdown


def test_changing_the_mode_does_not_silently_drop_an_edited_outline(
    workspace: Workspace,
) -> None:
    pipeline, _ = make(workspace, outline_pause=False)
    result = pipeline.build(request())
    with pytest.raises(ConfigError, match="made for the 'book' mode") as error:
        pipeline.build(request(overrides={"mode": "per-video"}))
    assert "run outline" in (error.value.hint or "")
    detail = pipeline.run_stage(result.project, "outline", {"mode": "per-video"}).detail
    assert detail["sections"] == 2


# --- the outline pause ---------------------------------------------------------------


def test_build_stops_at_the_outline_without_a_reviewer(workspace: Workspace) -> None:
    pipeline, provider = make(workspace)
    result = pipeline.build(request())
    assert result.paused and result.write is None and result.export is None
    outline = result.project.load_outline()
    assert outline is not None and not outline.approved
    assert "text" not in provider.kinds() and "WireGlossary" not in provider.kinds()
    assert not result.project.sections_dir("en").exists()


def test_approval_goes_on_and_is_remembered(workspace: Workspace) -> None:
    seen: list[str] = []

    def approve(project: Project, outline: Outline) -> bool:
        seen.append(outline.title)
        return True

    pipeline, _ = make(workspace, review=approve)
    result = pipeline.build(request())
    assert not result.paused and result.write is not None and result.write.written == 2
    assert seen == ["Fake Book"]
    outline = result.project.load_outline()
    assert outline is not None and outline.approved
    # An approved outline does not pause again.
    again = pipeline.build(request())
    assert not again.paused and seen == ["Fake Book"]


def test_a_stopped_build_asks_again_and_uses_the_edits(workspace: Workspace) -> None:
    stopper, _ = make(workspace, review=lambda project, outline: False)
    assert stopper.build(request()).paused

    def edit_and_approve(project: Project, outline: Outline) -> bool:
        outline.sections[1].title = "Advanced tensors"
        project.save_outline(outline)
        return True

    pipeline, _ = make(workspace, review=edit_and_approve)
    result = pipeline.build(request())
    assert not result.paused
    book = load_book(result.project, SourceRegistry([series()]), "en")
    assert book.sections[1].title == "Advanced tensors"


def test_an_invalid_edit_is_refused(workspace: Workspace) -> None:
    def break_it(project: Project, outline: Outline) -> bool:
        outline.sections[0].units.append("fake-nope-u001")
        outline.sections[1].prerequisites = ["99-missing"]
        project.save_outline(outline)
        return True

    pipeline, _ = make(workspace, review=break_it)
    with pytest.raises(WorkspaceError, match="unknown units: fake-nope-u001") as error:
        pipeline.build(request())
    assert "Fix the file" in (error.value.hint or "")


def test_cli_review_shows_edits_and_continues(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipeline, _ = make(workspace)
    project = pipeline.build(request()).project
    outline = project.load_outline()
    assert outline is not None
    answers = iter(["e", "c", "e", "c"])
    monkeypatch.setattr(typer, "prompt", lambda *a, **k: next(answers))
    edits: list[str] = []

    def editor(path: Path) -> None:
        # The first edit breaks a section id, the second one repairs it.
        text = path.read_text(encoding="utf-8")
        old, new = ("01-basics", "01 Basics!") if not edits else ("01 Basics!", "01-basics")
        edits.append(new)
        path.write_text(text.replace(old, new), encoding="utf-8")

    review = CliOutlineReview(interactive=lambda: True, editor=editor)
    # Edit (broken), continue (refused), edit (fixed), continue (accepted).
    assert review(project, outline) is True
    assert edits == ["01 Basics!", "01-basics"] and next(answers, None) is None
    assert CliOutlineReview(interactive=lambda: False)(project, outline) is False


# --- glossary and concept map --------------------------------------------------------


def test_glossary_and_concept_map_are_built_and_exported(workspace: Workspace) -> None:
    provider = FakeLlmProvider(glossary={"tensor": "tensör", "gradients": "gradyan"})
    pipeline, _ = make(workspace, provider=provider, source=series("three"), outline_pause=False)
    result = pipeline.build(request(overrides={"languages": ["tr"]}))
    project = result.project
    assert result.glossary is not None and result.glossary.terms == 2

    glossary = project.load_glossary("tr")
    assert glossary is not None
    assert [entry.rendering for entry in glossary.entries] == ["gradyan", "tensör"]
    tensor = glossary.entries[1]
    assert tensor.units[0] == "fake-one-u001" and tensor.definition == "What tensör means."

    concept_map = project.load_concept_map()
    assert concept_map is not None and concept_map.language == "tr"
    first, second = concept_map.nodes
    assert first.terms == ["tensör"] and second.terms == ["gradyan"]
    kinds = {(edge.source, edge.target, edge.kind) for edge in concept_map.edges}
    assert (first.section, second.section, "prerequisite") in kinds
    # The second section mentions "tensor" too, so it uses a term of the first.
    uses = [edge for edge in concept_map.edges if edge.kind == "uses"]
    assert [(e.source, e.target, e.terms) for e in uses] == [
        (first.section, second.section, ["tensör"])
    ]
    mermaid = concept_map_mermaid(concept_map)
    assert mermaid.splitlines()[0] == "flowchart TD" and "s1 --> s2" in mermaid

    site = project.out_dir("site", "tr")
    page = (site / "index.html").read_text("utf-8")
    assert "tensör" in page and "(tensor)" in page and "Tanıtıldığı bölüm" in page
    assert 'href="#/~concept-map"' in page and "Kavram haritası" in page
    md = project.out_dir("md", "tr")
    assert "```mermaid" in (md / "concept-map.md").read_text("utf-8")
    assert "**tensör** (tensor): What tensör means." in (md / "glossary.md").read_text("utf-8")
    assert "(glossary.md)" in (md / "README.md").read_text("utf-8")


def test_glossary_is_reused_until_its_units_change(workspace: Workspace) -> None:
    pipeline, provider = make(workspace, outline_pause=False)
    result = pipeline.build(request())
    again = pipeline.build(request())
    assert again.glossary is not None and again.glossary.reused
    assert provider.kinds().count("WireGlossary") == 1
    # An outline edit that leaves the units alone keeps the glossary too.
    outline = result.project.load_outline()
    assert outline is not None
    outline.sections[0].title = "Renamed"
    result.project.save_outline(outline)
    third = pipeline.build(request())
    assert third.glossary is not None and third.glossary.reused


def test_untrusted_term_text_cannot_break_the_mermaid_source(workspace: Workspace) -> None:
    pipeline, _ = make(workspace, outline_pause=False)
    project = pipeline.build(request()).project
    outline = project.load_outline()
    assert outline is not None
    outline.sections[0].title = 'Evil"] --> x[<script>'
    project.save_outline(outline)
    concept_map = project.load_concept_map()
    assert concept_map is not None
    concept_map.nodes[0].title = outline.sections[0].title
    source = concept_map_mermaid(concept_map)
    assert '"Evil#quot;] --#gt; x[#lt;script#gt;"' in source


# --- incremental topics --------------------------------------------------------------


def test_a_new_video_only_adds_its_own_topics(workspace: Workspace) -> None:
    pipeline, provider = make(workspace, outline_pause=False)
    project = pipeline.build(request()).project
    assert provider.kinds().count("WireTopics") == 2

    grown, _ = make(workspace, provider=provider, source=series("three"), outline_pause=False)
    for stage in ("resolve", "acquire", "transcript", "units"):
        grown.run_stage(project, stage)
    grown.run_stage(project, "outline")
    assert provider.kinds().count("WireTopics") == 3
    topics = project.load_topics()
    assert topics is not None and len(topics.videos) == 3
